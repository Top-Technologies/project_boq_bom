import base64
import io

import openpyxl

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged('post_install', '-at_install', 'project_boq_bom')
class TestBoqWorkflows(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.project = cls.env['project.project'].create({'name': 'Tender Project'})
        cls.Import = cls.env['project.boq.import']
        cls.Design = cls.env['project.boq.design']

    # ---- helpers -------------------------------------------------------
    def _xlsx(self, summary_rows=None, boq_rows=None):
        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        if summary_rows is not None:
            ws = wb.create_sheet('Summary of Bills')
            ws.append(['BILL NO', 'DESCRIPTION', 'Total (Foreign)', 'Total (ETB)'])
            for row in summary_rows:
                ws.append(row)
        if boq_rows is not None:
            ws = wb.create_sheet('Tender BOQ')
            ws.append(['Item', 'Item Description', 'Unit', 'Qty', 'Rate', 'Total'])
            for row in boq_rows:
                ws.append(row)
        buffer = io.BytesIO()
        wb.save(buffer)
        return base64.b64encode(buffer.getvalue()).decode()

    def _import(self, **sheets):
        self.Import.create({
            'project_id': self.project.id,
            'excel_file': self._xlsx(**sheets),
            'filename': 'tender.xlsx',
        }).action_import()

    def _summary(self, code):
        return self.project.boq_summary_ids.filtered(lambda s: s.code == code)

    # ---- Summary only -> design BOQ ----------------------------------
    def test_01_summary_only_import_keeps_tender_amounts(self):
        self._import(summary_rows=[[1, 'Cameras', 1000, 56000], [2, 'Cabling', 500, 28000]])
        self.assertEqual(len(self.project.boq_summary_ids), 2)
        self.assertFalse(self.project.tender_boq_ids)
        bill1 = self._summary('1')
        self.assertEqual(bill1.name, 'Cameras')
        self.assertEqual(bill1.tender_amount_foreign, 1000)
        self.assertEqual(bill1.tender_amount_etb, 56000)

    def test_02_design_boq_from_summary(self):
        self._import(summary_rows=[[1, 'Cameras', 1000, 0], [2, 'Cabling', 500, 0]])
        action = self.project.action_design_boq_from_summary()
        wizard = self.Design.browse(action['res_id'])
        self.assertEqual(wizard.mode, 'summary_to_boq')
        # both bills are empty -> 1 item proposed on each
        self.assertEqual(wizard.line_ids.mapped('items_to_create'), [1, 1])
        wizard.line_ids.filtered(lambda l: l.code == '2').items_to_create = 3
        result = wizard.action_confirm()
        self.assertEqual(result['res_model'], 'project.tender.boq')

        items = self.project.tender_boq_ids
        self.assertEqual(sorted(items.mapped('item_no')), ['1.1', '2.1', '2.2', '2.3'])
        first = items.filtered(lambda b: b.item_no == '1.1')
        # single item in an empty bill carries the tender amount
        self.assertEqual(first.unit_rate_foreign, 1000)
        self.assertEqual(first.contract_amount_foreign, 1000)
        self.assertEqual(self._summary('1').contract_amount_foreign, 1000)
        # every BOQ item still gets its BOM automatically
        self.assertTrue(all(items.mapped('bom_id')))
        # items are attached to the right bills
        self.assertEqual(len(self._summary('2').boq_ids), 3)

    def test_03_design_continues_numbering(self):
        self._import(summary_rows=[[1, 'Cameras', 0, 0]])
        summary = self._summary('1')
        for _ in range(2):
            action = summary.action_design_boq()
            wizard = self.Design.browse(action['res_id'])
            self.assertEqual(wizard.line_ids.items_to_create, 1)
            wizard.action_confirm()
        self.assertEqual(sorted(summary.boq_ids.mapped('item_no')), ['1.1', '1.2'])

    def test_04_design_requires_at_least_one_item(self):
        self._import(summary_rows=[[1, 'Cameras', 0, 0]])
        wizard = self.Design.browse(self.project.action_design_boq_from_summary()['res_id'])
        wizard.line_ids.items_to_create = 0
        with self.assertRaises(UserError):
            wizard.action_confirm()

    def test_05_design_without_summary_raises(self):
        with self.assertRaises(UserError):
            self.project.action_design_boq_from_summary()

    def test_06_summary_without_code_gets_one(self):
        summary = self.env['project.boq.summary'].create({
            'project_id': self.project.id, 'name': 'No code bill'})
        wizard = self.Design.browse(summary.action_design_boq()['res_id'])
        wizard.action_confirm()
        self.assertTrue(summary.code)
        self.assertEqual(summary.boq_ids.item_no, '%s.1' % summary.code)

    # ---- BOQ only -> generate summary --------------------------------
    def test_10_boq_only_import_builds_summaries(self):
        self._import(boq_rows=[
            [1.1, 'PTZ camera', 'No', 10, 100, 1000],
            [1.2, 'Fixed camera', 'No', 5, 50, 250],
            [2.1, 'Cable', 'm', 100, 2, 200],
        ])
        self.assertEqual(sorted(self.project.boq_summary_ids.mapped('code')), ['1', '2'])
        self.assertFalse(self.project.boq_summary_ids.filtered(lambda s: not s.boq_ids))
        self.assertEqual(self._summary('1').contract_amount_foreign, 1250)

    def test_11_manual_boq_without_summary_then_generate(self):
        Boq = self.env['project.tender.boq']
        for item_no, qty, rate in (('1.1', 2, 10), ('1.2', 1, 5), ('3.1', 4, 25), ('A.1', 1, 1)):
            Boq.create({
                'project_id': self.project.id, 'item_no': item_no,
                'name': 'Item %s' % item_no, 'quantity': qty, 'unit_rate_foreign': rate})
        self.assertFalse(self.project.boq_summary_ids)
        self.assertTrue(all(self.project.tender_boq_ids.mapped('bom_id')))

        wizard = self.Design.browse(self.project.action_generate_summary_from_boq()['res_id'])
        self.assertEqual(wizard.unassigned_count, 4)
        wizard.action_confirm()
        self.assertEqual(sorted(self.project.boq_summary_ids.mapped('code')), ['1', '3', 'A'])
        self.assertFalse(self.project.tender_boq_ids.filtered(lambda b: not b.summary_id))
        self.assertEqual(self._summary('1').contract_amount_foreign, 25)
        self.assertEqual(self._summary('3').contract_amount_foreign, 100)

    def test_12_generate_reuses_existing_summary_and_regroups(self):
        Boq = self.env['project.tender.boq']
        bill = self.env['project.boq.summary'].create({
            'project_id': self.project.id, 'code': '1', 'name': 'Cameras'})
        wrong = self.env['project.boq.summary'].create({
            'project_id': self.project.id, 'code': '9', 'name': 'Wrong'})
        loose = Boq.create({'project_id': self.project.id, 'item_no': '1.1', 'name': 'x'})
        misplaced = Boq.create({
            'project_id': self.project.id, 'item_no': '1.2', 'name': 'y', 'summary_id': wrong.id})

        wizard = self.Design.browse(self.project.action_generate_summary_from_boq()['res_id'])
        wizard.action_confirm()
        self.assertEqual(loose.summary_id, bill)
        self.assertEqual(misplaced.summary_id, wrong)          # untouched by default
        self.assertEqual(len(self.project.boq_summary_ids), 2)  # no duplicate bill

        wizard = self.Design.browse(self.project.action_generate_summary_from_boq()['res_id'])
        wizard.regroup_all = True
        wizard.action_confirm()
        self.assertEqual(misplaced.summary_id, bill)

    def test_13_generate_nothing_to_do_raises(self):
        with self.assertRaises(UserError):                      # no BOQ at all
            self.project.action_generate_summary_from_boq()
        bill = self.env['project.boq.summary'].create({
            'project_id': self.project.id, 'code': '1', 'name': 'Bill'})
        self.env['project.tender.boq'].create({
            'project_id': self.project.id, 'item_no': '1.1', 'name': 'x', 'summary_id': bill.id})
        wizard = self.Design.browse(self.project.action_generate_summary_from_boq()['res_id'])
        with self.assertRaises(UserError):                      # all already assigned
            wizard.action_confirm()

    # ---- Summary first, BOQ later (and the reverse) -------------------
    def test_20_summary_then_boq_import_has_no_duplicate_bills(self):
        self._import(summary_rows=[[1, 'Cameras', 1000, 0], [2, 'Cabling', 500, 0]])
        self._import(boq_rows=[
            [1.1, 'PTZ camera', 'No', 10, 100, 1000],
            [2.1, 'Cable', 'm', 100, 5, 500],
        ])
        self.assertEqual(len(self.project.boq_summary_ids), 2)
        self.assertEqual(self._summary('1').name, 'Cameras')
        self.assertEqual(self._summary('1').boq_ids.item_no, '1.1')
        self.assertEqual(self._summary('1').tender_amount_foreign, 1000)

    def test_21_boq_then_summary_import_names_the_bills(self):
        self._import(boq_rows=[[1.1, 'PTZ camera', 'No', 10, 100, 1000]])
        self.assertEqual(self._summary('1').name, 'BILL 1')
        self._import(summary_rows=[[1, 'Cameras', 1000, 0]])
        self.assertEqual(len(self.project.boq_summary_ids), 1)
        self.assertEqual(self._summary('1').name, 'Cameras')

    def test_22_both_sheets_in_one_workbook(self):
        self._import(
            summary_rows=[[1, 'Cameras', 1000, 0]],
            boq_rows=[[1.1, 'PTZ camera', 'No', 10, 100, 1000]])
        self.assertEqual(len(self.project.boq_summary_ids), 1)
        self.assertEqual(len(self.project.tender_boq_ids), 1)

    # ---- Export -------------------------------------------------------
    def _export_rows(self):
        content, _name = self.project._prepare_boq_excel_export()
        wb = openpyxl.load_workbook(io.BytesIO(content))
        return wb

    def test_30_export_summary_only_uses_tender_amount(self):
        self._import(summary_rows=[[1, 'Cameras', 1000, 56000]])
        ws = self._export_rows()['Summary of Bills']
        self.assertEqual(ws.cell(2, 3).value, 1000)
        self.assertEqual(ws.cell(2, 4).value, 56000)

    def test_31_export_boq_without_summary(self):
        self.env['project.tender.boq'].create({
            'project_id': self.project.id, 'item_no': '1.1', 'name': 'Loose',
            'quantity': 1, 'unit_rate_foreign': 10})
        ws = self._export_rows()['Tender BOQ']
        self.assertEqual(ws.cell(2, 2).value, 'BILL (No Summary)')
        self.assertEqual(ws.cell(3, 1).value, '1.1')

    # ---- Computation --------------------------------------------------
    def test_40_contract_amount_foreign_is_computed(self):
        bill = self.env['project.boq.summary'].create({
            'project_id': self.project.id, 'code': '1', 'name': 'Bill'})
        item = self.env['project.tender.boq'].create({
            'project_id': self.project.id, 'summary_id': bill.id, 'item_no': '1.1',
            'name': 'x', 'quantity': 3, 'unit_rate_foreign': 7})
        self.assertEqual(item.contract_amount_foreign, 21)
        item.quantity = 4
        self.assertEqual(item.contract_amount_foreign, 28)
        self.assertEqual(bill.contract_amount_foreign, 28)

    # ---- Screens ------------------------------------------------------
    def test_50_screens_and_buttons(self):
        from odoo.tests import Form
        self._import(summary_rows=[[1, 'Cameras', 1000, 0], [2, 'Cabling', 500, 0]])

        # Project form renders and exposes the two new buttons
        view = self.project.get_view(view_type='form')
        self.assertIn('action_generate_summary_from_boq', view['arch'])
        self.assertIn('action_design_boq_from_summary', view['arch'])

        # Wizard form: edit the number of items on one bill through the real view
        action = self.project.action_design_boq_from_summary()
        wizard = self.Design.browse(action['res_id'])
        with Form(wizard) as form:
            with form.line_ids.edit(1) as line:
                line.items_to_create = 2
        wizard.action_confirm()
        self.assertEqual(len(self._summary('1').boq_ids), 1)
        self.assertEqual(len(self._summary('2').boq_ids), 2)

        # Summary form shows the per-bill button
        summary_view = self.env['project.boq.summary'].get_view(view_type='form')
        self.assertIn('action_design_boq', summary_view['arch'])

        # BOQ-only direction through the form
        loose = self.env['project.tender.boq'].create({
            'project_id': self.project.id, 'item_no': '7.1', 'name': 'Loose item'})
        wizard = self.Design.browse(self.project.action_generate_summary_from_boq()['res_id'])
        with Form(wizard) as form:
            self.assertEqual(form.unassigned_count, 1)
        wizard.action_confirm()
        self.assertEqual(loose.summary_id.code, '7')

    def test_51_export_button_wizard(self):
        """The Export BOQ Excel button writes the file into the wizard (Odoo 20 Binary)."""
        self._import(
            summary_rows=[[1, 'Cameras', 1000, 0]],
            boq_rows=[[1.1, 'PTZ camera', 'No', 10, 100, 1000]])
        action = self.project.action_export_boq_excel()
        wizard = self.env['project.boq.export'].browse(action['res_id'])
        self.assertTrue(wizard.excel_file)
        self.assertTrue(wizard.filename.endswith('.xlsx'))
        wb = openpyxl.load_workbook(io.BytesIO(wizard.excel_file.content))
        self.assertEqual(wb.sheetnames[:2], ['Summary of Bills', 'Tender BOQ'])

    # ---- Contract page ------------------------------------------------
    def test_60_contract_page(self):
        Tax = self.env['account.tax']
        vat15 = Tax.search([('amount', '=', 15), ('amount_type', '=', 'percent')], limit=1) \
            or Tax.create({'name': 'VAT 15% test', 'amount': 15, 'amount_type': 'percent',
                           'type_tax_use': 'sale'})
        project = self.env['project.project'].create({'name': 'Contract Project'})
        self.assertEqual(project.contract_vat_tax_id.amount, 15)   # 15% by default

        # Main contract amount = total of the summary Contract Amount (ETB) only
        bill1 = self.env['project.boq.summary'].create({
            'project_id': project.id, 'code': '1', 'name': 'B1'})
        bill2 = self.env['project.boq.summary'].create({
            'project_id': project.id, 'code': '2', 'name': 'B2'})
        for bill, etb in ((bill1, 1000000.0), (bill2, 1089565.22)):
            item = self.env['project.tender.boq'].create({
                'project_id': project.id, 'summary_id': bill.id,
                'item_no': '%s.1' % bill.code, 'name': 'x', 'quantity': 1})
            self.env['project.boq.bom.line'].create({
                'bom_id': item.bom_id.id, 'cost_type': 'other', 'name': 'cost',
                'quantity': 1, 'unit_cost_etb': etb})
        self.assertAlmostEqual(project.contract_amount_main, 2089565.22, places=2)

        project.write({'contract_vat_tax_id': vat15.id, 'contract_advance_percent': 30,
                       'contract_performance_bond_percent': 10})
        self.assertAlmostEqual(project.contract_sum, 2089565.22, places=2)
        self.assertAlmostEqual(project.contract_vat_amount, 313434.78, places=2)
        self.assertAlmostEqual(project.contract_total_incl_vat, 2403000.00, places=2)
        self.assertAlmostEqual(project.contract_advance_amount, 626869.57, places=2)

        self.assertIn('contract_performance_bond_percent',
                      project.get_view(view_type='form')['arch'])
