import io
import re

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError


class ProjectProject(models.Model):
    _inherit = 'project.project'

    boq_summary_ids = fields.One2many(
        'project.boq.summary', 'project_id', string='BOQ Summaries')
    tender_boq_ids = fields.One2many(
        'project.tender.boq', 'project_id', string='Tender BOQ Items')
    boq_bom_ids = fields.One2many(
        'project.boq.bom', 'project_id', string='BOQ BOMs')
    payment_certificate_ids = fields.One2many(
        'project.payment.certificate', 'project_id', string='Payment Certificates')
    performance_bond_request_ids = fields.One2many(
        'project.performance.bond.request', 'project_id', string='Performance Bond Requests')
    takeoff_sheet_ids = fields.One2many(
        'project.takeoff.sheet', 'project_id', string='Take-off Sheets')
    performance_bond_type = fields.Selection([
        ('bank', 'Bank Guarantee'), ('insurance', 'Insurance Guarantee'), ('other', 'Other'),
    ], string='Performance Bond Type', readonly=True)
    performance_bond_bank_id = fields.Many2one(
        'res.partner.bank', string='Guarantee Bank Account', readonly=True)
    performance_bond_amount = fields.Monetary(
        string='Performance Bond Amount', currency_field='currency_id', readonly=True)
    performance_bond_issue_date = fields.Date(string='Bond Issue Date', readonly=True)
    performance_bond_expiry_date = fields.Date(string='Bond Expiry Date', readonly=True)
    wbs_baseline_state = fields.Selection([
        ('draft', 'Draft'),
        ('odm_review', 'Pending ODM Approval'),
        ('dm_authorization', 'Pending DM Authorization'),
        ('authorized', 'Authorized'),
    ], string='WBS Baseline Approval Status', default='draft', copy=False, tracking=True, readonly=True)
    wbs_odm_approved_by = fields.Many2one('res.users', string='ODM Approved By', readonly=True, copy=False)
    wbs_dm_authorized_by = fields.Many2one('res.users', string='DM Authorized By', readonly=True, copy=False)
    wbs_baseline_task_ids = fields.Many2many(
        'project.task', 'project_wbs_baseline_task_rel', 'project_id', 'task_id',
        string='Tasks in Current WBS Approval', readonly=True, copy=False)
    wbs_can_approve = fields.Boolean(compute='_compute_wbs_approval_access')
    wbs_can_authorize = fields.Boolean(compute='_compute_wbs_approval_access')
    advance_paid_amount = fields.Monetary(
        string='Approved Advance Paid', compute='_compute_advance_summary', store=True,
        currency_field='currency_id',
        help='Total base amount of approved advance payment requests. This module does not track bank disbursement separately.')
    advance_repaid_amount = fields.Monetary(
        string='Advance Repaid to Date', compute='_compute_advance_summary', store=True,
        currency_field='currency_id')
    advance_balance_amount = fields.Monetary(
        string='Advance Balance', compute='_compute_advance_summary', store=True,
        currency_field='currency_id')
    # ---- Contract page -------------------------------------------------
    contract_amount_main = fields.Monetary(
        string='Main Contract Amount', compute='_compute_contract_main', store=True,
        currency_field='currency_id',
        help='Total of the Contract Amount (ETB) of all summary bills.')
    contract_amount_supplementary = fields.Monetary(
        string='Supplementary Agreements', currency_field='currency_id')
    contract_sum = fields.Monetary(
        string='Sum', compute='_compute_contract_sum', store=True,
        currency_field='currency_id')
    contract_vat_amount = fields.Monetary(
        string='VAT on Sum', compute='_compute_contract_sum', store=True,
        currency_field='currency_id')
    contract_total_incl_vat = fields.Monetary(
        string='Total Sum (incl. VAT)', compute='_compute_contract_sum', store=True,
        currency_field='currency_id')
    contract_vat_tax_id = fields.Many2one(
        'account.tax', string='VAT Rate',
        domain=[('amount_type', '=', 'percent')],
        default=lambda self: self._default_contract_vat_tax(),
        help='Select the VAT from the accounting taxes (15% by default).')
    contract_rebate_percent = fields.Float(string='Contractor Rebate / Discount (%)')
    contract_retention_percent = fields.Float(string='Retention (%)')
    contract_advance_type = fields.Selection(
        [('percentage', 'Percentage'), ('fixed', 'Fixed Amount')],
        string='Advance Calculation', default='percentage', required=True)
    contract_advance_percent = fields.Float(string='Advance Payment (%)')
    contract_advance_fixed_amount = fields.Monetary(
        string='Fixed Advance Amount', currency_field='currency_id')
    contract_advance_amount = fields.Monetary(
        string='Advance Payment Amount', compute='_compute_contract_advance_amount', store=True,
        currency_field='currency_id')
    contract_advance_recovery_percent = fields.Float(
        string='Advance Repayment (%)', default=0.0,
        help='Default percentage of each IPC executed amount to repay the advance. The certificate rate can be changed per IPC; repayments are capped at the remaining advance balance.')
    contract_wht_percent = fields.Float(string='Withholding Tax (WHT) Rate')
    contract_performance_bond_percent = fields.Float(string='Performance Bond (%)')
    contract_no = fields.Char(string='Contract No.')
    contract_code = fields.Char(string='Contract Code')

    boq_summary_count = fields.Integer(compute='_compute_boq_counts')
    tender_boq_count = fields.Integer(compute='_compute_boq_counts')
    boq_bom_count = fields.Integer(compute='_compute_boq_counts')

    @api.depends('payment_certificate_ids.state', 'payment_certificate_ids.certificate_type',
                 'payment_certificate_ids.amount_untaxed',
                 'payment_certificate_ids.advance_repayment_amount')
    def _compute_advance_summary(self):
        for project in self:
            certificates = project.payment_certificate_ids
            approved_advances = certificates.filtered(
                lambda certificate: certificate.certificate_type == 'advance'
                and certificate.state == 'approved')
            approved_ipcs = certificates.filtered(
                lambda certificate: certificate.certificate_type == 'interim'
                and certificate.state == 'approved')
            paid = sum(approved_advances.mapped('amount_untaxed'))
            repaid = max(approved_ipcs.mapped('advance_repayment_amount'), default=0.0)
            project.advance_paid_amount = paid
            project.advance_repaid_amount = repaid
            project.advance_balance_amount = max(paid - repaid, 0.0)

    @api.model
    def _default_contract_vat_tax(self):
        Tax = self.env['account.tax']
        domain = [('amount', '=', 15), ('amount_type', '=', 'percent')]
        return (Tax.search(domain + [('type_tax_use', '=', 'sale')], limit=1)
                or Tax.search(domain, limit=1))

    @api.depends('boq_summary_ids.contract_amount_etb')
    def _compute_contract_main(self):
        for project in self:
            project.contract_amount_main = sum(
                project.boq_summary_ids.mapped('contract_amount_etb'))

    @api.depends('contract_amount_main', 'contract_amount_supplementary',
                 'contract_vat_tax_id.amount')
    def _compute_contract_sum(self):
        for project in self:
            currency = project.currency_id or project.env.company.currency_id
            total = project.contract_amount_main + project.contract_amount_supplementary
            vat = currency.round(total * (project.contract_vat_tax_id.amount or 0.0) / 100.0)
            project.contract_sum = total
            project.contract_vat_amount = vat
            project.contract_total_incl_vat = total + vat

    @api.depends('contract_advance_type', 'contract_advance_percent',
                 'contract_advance_fixed_amount', 'contract_sum')
    def _compute_contract_advance_amount(self):
        for project in self:
            currency = project.currency_id or project.env.company.currency_id
            if project.contract_advance_type == 'fixed':
                project.contract_advance_amount = project.contract_advance_fixed_amount
            else:
                project.contract_advance_amount = currency.round(
                    project.contract_sum * project.contract_advance_percent / 100.0)

    def _compute_boq_counts(self):
        for project in self:
            project.boq_summary_count = len(project.boq_summary_ids)
            project.tender_boq_count = len(project.tender_boq_ids)
            project.boq_bom_count = len(project.boq_bom_ids)

    def action_open_boq_summaries(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'BOQ Summaries',
            'res_model': 'project.boq.summary',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
        }

    def action_open_tender_boq(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Tender BOQ',
            'res_model': 'project.tender.boq',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
        }

    def action_open_boq_boms(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'BOQ BOMs',
            'res_model': 'project.boq.bom',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
        }

    def action_create_ipc(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Create IPC',
            'res_model': 'project.payment.certificate',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_project_id': self.id,
                'default_certificate_type': 'interim',
            },
        }

    def action_create_performance_bond_request(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Performance Bond Request',
            'res_model': 'project.performance.bond.request',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_project_id': self.id,
                'default_company_id': self.company_id.id or self.env.company.id,
                'default_bond_percent': self.contract_performance_bond_percent or 10.0,
            },
        }

    def action_submit_task(self):
        self.ensure_one()
        if self.wbs_baseline_state in ('odm_review', 'dm_authorization'):
            raise UserError('This project WBS is already waiting for approval.')
        tasks = self.env['project.task'].sudo().search([
            ('project_id', '=', self.id),
            ('active', '=', True),
            ('is_template', '=', False),
            ('wbs_baseline_state', '!=', 'authorized'),
        ])
        if not tasks:
            raise UserError('All active project tasks are already authorized.')
        company = self.company_id or self.env.company
        odm_users = company.payment_certificate_odm_user_ids
        if not odm_users:
            raise UserError('Configure at least one ODM in Project settings before submitting the WBS.')
        tasks.sudo().write({
            'wbs_baseline_state': 'odm_review',
            'wbs_odm_approved_by': False,
            'wbs_dm_authorized_by': False,
        })
        self.sudo().write({
            'wbs_baseline_state': 'odm_review',
            'wbs_odm_approved_by': False,
            'wbs_dm_authorized_by': False,
            'wbs_baseline_task_ids': [(6, 0, tasks.ids)],
        })
        for user in odm_users:
            self.sudo().activity_schedule(
                act_type_xmlid='project_boq_bom.mail_activity_type_wbs_odm_approval',
                date_deadline=fields.Date.context_today(self),
                summary='Approve project WBS baseline',
                note='Review and approve all pending tasks in this project WBS baseline.',
                user_id=user.id,
            )
        return True

    def action_create_takeoff_sheet(self):
        self.ensure_one()
        if not self.tender_boq_ids:
            raise UserError('Create or import the project BOQ before preparing a take-off sheet.')
        return {
            'type': 'ir.actions.act_window',
            'name': 'New Take-off Sheet',
            'res_model': 'project.takeoff.sheet',
            'view_mode': 'form',
            'target': 'current',
            'context': {
                'default_project_id': self.id,
            },
        }

    @api.depends('wbs_baseline_state', 'company_id',
                 'company_id.payment_certificate_odm_user_ids',
                 'company_id.payment_certificate_dm_user_ids')
    @api.depends_context('uid')
    def _compute_wbs_approval_access(self):
        user = self.env.user
        is_admin = user.has_group('base.group_system')
        for project in self:
            company = project.company_id or self.env.company
            project.wbs_can_approve = (
                project.wbs_baseline_state == 'odm_review'
                and (is_admin or user in company.payment_certificate_odm_user_ids)
            )
            project.wbs_can_authorize = (
                project.wbs_baseline_state == 'dm_authorization'
                and (is_admin or user in company.payment_certificate_dm_user_ids)
            )

    def action_approve_wbs_baseline(self):
        return self._complete_wbs_approval_activity('odm')

    def action_authorize_wbs_baseline(self):
        return self._complete_wbs_approval_activity('dm')

    def _complete_wbs_approval_activity(self, stage):
        self.ensure_one()
        if stage == 'odm' and not self.wbs_can_approve:
            raise AccessError('Only a configured ODM or Settings administrator can approve this project WBS.')
        if stage == 'dm' and not self.wbs_can_authorize:
            raise AccessError('Only a configured DM or Settings administrator can authorize this project WBS.')
        activity_type = self.env.ref(
            'project_boq_bom.mail_activity_type_wbs_odm_approval'
            if stage == 'odm'
            else 'project_boq_bom.mail_activity_type_wbs_dm_authorization'
        )
        domain = [
            ('res_model', '=', 'project.project'),
            ('res_id', '=', self.id),
            ('activity_type_id', '=', activity_type.id),
            ('active', '=', True),
        ]
        if not self.env.user.has_group('base.group_system'):
            domain.append(('user_id', '=', self.env.user.id))
        activity = self.env['mail.activity'].sudo().search(domain, limit=1)
        if not activity:
            raise UserError('There is no pending approval activity for your user on this project.')
        return activity.action_feedback()

    def _complete_wbs_baseline_activity(self, stage, user):
        self.ensure_one()
        project = self.sudo()
        company = project.company_id or self.env.company
        tasks = project.wbs_baseline_task_ids.filtered(lambda task: task.project_id == project)
        if stage == 'odm':
            if project.wbs_baseline_state != 'odm_review':
                raise UserError('This project WBS is not waiting for ODM approval.')
            if not self.env.user.has_group('base.group_system') and user not in company.payment_certificate_odm_user_ids:
                raise AccessError('Only a configured ODM or Settings administrator can approve this project WBS.')
            dm_users = company.payment_certificate_dm_user_ids
            if not dm_users:
                raise UserError('Configure at least one DM in Project settings before approving the WBS baseline.')
            tasks.write({'wbs_baseline_state': 'dm_authorization', 'wbs_odm_approved_by': user.id})
            project.write({'wbs_baseline_state': 'dm_authorization', 'wbs_odm_approved_by': user.id})
            project.message_post(body='Project WBS baseline approved by ODM: %s' % user.name)
            odm_type = self.env.ref('project_boq_bom.mail_activity_type_wbs_odm_approval')
            self.env['mail.activity'].sudo().search([
                ('res_model', '=', 'project.project'), ('res_id', '=', project.id),
                ('activity_type_id', '=', odm_type.id), ('active', '=', True),
            ]).unlink()
            for dm_user in dm_users:
                project.activity_schedule(
                    act_type_xmlid='project_boq_bom.mail_activity_type_wbs_dm_authorization',
                    date_deadline=fields.Date.context_today(project),
                    summary='Authorize project WBS baseline',
                    note='Review and authorize all ODM-approved tasks in this project WBS baseline.',
                    user_id=dm_user.id,
                )
        elif stage == 'dm':
            if project.wbs_baseline_state != 'dm_authorization':
                raise UserError('This project WBS is not waiting for DM authorization.')
            if not self.env.user.has_group('base.group_system') and user not in company.payment_certificate_dm_user_ids:
                raise AccessError('Only a configured DM or Settings administrator can authorize this project WBS.')
            tasks.write({'wbs_baseline_state': 'authorized', 'wbs_dm_authorized_by': user.id})
            project.write({'wbs_baseline_state': 'authorized', 'wbs_dm_authorized_by': user.id})
            project.message_post(body='Project WBS baseline authorized by DM: %s' % user.name)
            dm_type = self.env.ref('project_boq_bom.mail_activity_type_wbs_dm_authorization')
            self.env['mail.activity'].sudo().search([
                ('res_model', '=', 'project.project'), ('res_id', '=', project.id),
                ('activity_type_id', '=', dm_type.id), ('active', '=', True),
            ]).unlink()

    def action_generate_summary_from_boq(self):
        """Button: build the Summary (bills) from the BOQ items when no summary was received."""
        self.ensure_one()
        if not self.tender_boq_ids:
            raise UserError('This project has no BOQ items yet. Import or enter the BOQ first.')
        wizard = self.env['project.boq.design'].create({
            'project_id': self.id,
            'mode': 'boq_to_summary',
        })
        return wizard._action_open()

    def action_design_boq_from_summary(self):
        """Button: design the BOQ items from the Summary when no BOQ was received."""
        self.ensure_one()
        if not self.boq_summary_ids:
            raise UserError('This project has no summary yet. Import or enter the Summary first.')
        return self.env['project.boq.design']._open_summary_to_boq(self, self.boq_summary_ids)

    def action_import_boq_excel(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Import BOQ Excel',
            'res_model': 'project.boq.import',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_project_id': self.id},
        }

    def action_export_boq_excel(self):
        self.ensure_one()
        wizard = self.env['project.boq.export'].create({
            'project_id': self.id,
        })
        return wizard.action_prepare()

    def _prepare_boq_excel_export(self):
        self.ensure_one()
        try:
            import openpyxl
            from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        except ImportError:
            raise UserError('The openpyxl library is not installed.')

        if not self.boq_summary_ids and not self.tender_boq_ids:
            raise UserError('No BOQ / Summary data to export on this project.')

        wb = openpyxl.Workbook()
        header_font = Font(bold=True)
        header_fill = PatternFill('solid', fgColor='D9E2F3')
        section_fill = PatternFill('solid', fgColor='FFF2CC')
        thin = Border(
            left=Side(style='thin'),
            right=Side(style='thin'),
            top=Side(style='thin'),
            bottom=Side(style='thin'),
        )

        def write_header(ws, headers):
            for col, title in enumerate(headers, start=1):
                cell = ws.cell(1, col, title)
                cell.font = header_font
                cell.fill = header_fill
                cell.border = thin
                cell.alignment = Alignment(wrap_text=True, vertical='center')

        # Summary of Bills
        ws_summary = wb.active
        ws_summary.title = 'Summary of Bills'
        write_header(ws_summary, [
            'BILL NO',
            'DESCRIPTION',
            'Total Amount (Foreign)',
            'Total Amount (ETB)',
            'Executed Amount (Foreign)',
            'Executed Amount (ETB)',
        ])
        row = 2
        for summary in self.boq_summary_ids.sorted(key=lambda s: (s.sequence, s.id)):
            values = [
                summary.code or '',
                summary.name or '',
                summary.contract_amount_foreign or summary.tender_amount_foreign or 0.0,
                summary.contract_amount_etb or summary.tender_amount_etb or 0.0,
                summary.executed_amount_foreign or 0.0,
                summary.executed_amount_etb or 0.0,
            ]
            for col, value in enumerate(values, start=1):
                cell = ws_summary.cell(row, col, value)
                cell.border = thin
            row += 1
        if row > 2:
            ws_summary.cell(row, 2, 'Grand Total').font = header_font
            for col, letter in ((3, 'C'), (4, 'D'), (5, 'E'), (6, 'F')):
                cell = ws_summary.cell(row, col, f'=SUM({letter}2:{letter}{row - 1})')
                cell.font = header_font
                cell.border = thin

        for idx, width in enumerate([12, 55, 22, 20, 24, 22], start=1):
            ws_summary.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = width

        # Tender BOQ
        ws_boq = wb.create_sheet('Tender BOQ')
        write_header(ws_boq, [
            'Item',
            'Item Description',
            'Unit',
            'Contract Qty',
            'Unit Rate (Foreign)',
            'Total Amount (Foreign)',
            'Unit Rate (ETB)',
            'Total Amount (ETB)',
            'Executed Qty',
            'Executed Amount (Foreign)',
            'Executed Amount (ETB)',
        ])
        row = 2
        current_summary = False
        for boq in self.tender_boq_ids.sorted(
                key=lambda b: (b.summary_id.sequence, b.summary_id.id, b.sequence, b.id)):
            if boq.summary_id != current_summary:
                current_summary = boq.summary_id
                if current_summary:
                    bill_label = 'BILL %s-%s' % (
                        current_summary.code or '',
                        current_summary.name or '',
                    )
                else:
                    bill_label = 'BILL (No Summary)'
                cell = ws_boq.cell(row, 2, bill_label)
                cell.fill = section_fill
                cell.font = header_font
                row += 1
            values = [
                boq.item_no or '',
                boq.name or '',
                boq.uom or (boq.uom_id.name if boq.uom_id else ''),
                boq.quantity or 0.0,
                boq.unit_rate_foreign or 0.0,
                boq.contract_amount_foreign or 0.0,
                boq.unit_rate_etb or 0.0,
                boq.contract_amount_etb or 0.0,
                boq.executed_quantity or 0.0,
                boq.executed_amount_foreign or 0.0,
                boq.executed_amount_etb or 0.0,
            ]
            for col, value in enumerate(values, start=1):
                cell = ws_boq.cell(row, col, value)
                cell.border = thin
                if col == 2:
                    cell.alignment = Alignment(wrap_text=True, vertical='top')
            row += 1

        for idx, width in enumerate(
                [12, 55, 10, 14, 18, 22, 16, 20, 14, 24, 22], start=1):
            ws_boq.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = width

        # BOM / Cost Build-Up
        ws_bom = wb.create_sheet('BOM(cost build up sheet)')
        write_header(ws_bom, [
            'Item',
            'BOQ Description',
            'Additional Description',
            'Product',
            'Unit',
            'Quantity',
            'Unit Cost (Foreign)',
            'Total (Foreign)',
            'Unit Cost (ETB)',
            'Total (ETB)',
            'Cost Type',
        ])
        row = 2
        for bom in self.boq_bom_ids.sorted(key=lambda b: (b.boq_id.sequence, b.boq_id.id, b.id)):
            boq = bom.boq_id
            lines = bom.line_ids.sorted(key=lambda line: (line.sequence, line.id))
            if not lines:
                values = [
                    boq.item_no or '',
                    boq.name or '',
                    '',
                    '',
                    '',
                    '',
                    '',
                    bom.total_amount_foreign or 0.0,
                    '',
                    bom.total_amount_etb or 0.0,
                    '',
                ]
                for col, value in enumerate(values, start=1):
                    cell = ws_bom.cell(row, col, value)
                    cell.border = thin
                row += 1
                continue
            for line in lines:
                values = [
                    boq.item_no or '',
                    boq.name or '',
                    line.name or '',
                    line.product_id.display_name if line.product_id else '',
                    line.uom_id.name if line.uom_id else '',
                    line.quantity or 0.0,
                    line.unit_cost_foreign or 0.0,
                    line.total_amount_foreign or 0.0,
                    line.unit_cost_etb or 0.0,
                    line.total_amount_etb or 0.0,
                    dict(line._fields['cost_type'].selection).get(line.cost_type, line.cost_type),
                ]
                for col, value in enumerate(values, start=1):
                    cell = ws_bom.cell(row, col, value)
                    cell.border = thin
                    if col in (2, 3):
                        cell.alignment = Alignment(wrap_text=True, vertical='top')
                row += 1

        for idx, width in enumerate(
                [12, 40, 35, 25, 10, 12, 18, 16, 16, 14, 16], start=1):
            ws_bom.column_dimensions[openpyxl.utils.get_column_letter(idx)].width = width

        buffer = io.BytesIO()
        wb.save(buffer)
        content = buffer.getvalue()
        safe_name = re.sub(r'[\\/:*?"<>|]+', '_', self.name or 'Project')
        filename = 'BOQ_BOM_%s.xlsx' % safe_name
        return content, filename

