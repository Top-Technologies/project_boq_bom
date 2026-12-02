import base64
import io
import re

from odoo import fields, models
from odoo.exceptions import UserError


class ProjectBoqImport(models.TransientModel):
    _name = 'project.boq.import'
    _description = 'Import Construction BOQ from Excel'

    project_id = fields.Many2one(
        'project.project', string='Project', required=True)
    excel_file = fields.Binary(string='Excel File', required=True)
    filename = fields.Char(string='Filename')

    def action_import(self):
        self.ensure_one()
        if not self.excel_file:
            raise UserError('Please select an Excel workbook.')
        try:
            import openpyxl
        except ImportError:
            raise UserError('The openpyxl library is not installed.')

        try:
            binary_data = self.excel_file
            if hasattr(binary_data, 'content'):  # Odoo 19/20 BinaryValue
                binary_data = binary_data.content
            if isinstance(binary_data, str):
                binary_data = binary_data.encode()
            try:
                workbook = openpyxl.load_workbook(
                    io.BytesIO(binary_data),
                    data_only=True,
                )
            except Exception:
                workbook = openpyxl.load_workbook(
                    io.BytesIO(base64.b64decode(binary_data)),
                    data_only=True,
                )
        except Exception as exc:
            raise UserError('Could not read the Excel workbook: %s' % exc)

        summary_sheet = self._find_sheet(workbook, (
            'summary of bills', 'summary', 'summary sheet', 'bills summary',
        ))
        boq_sheet = self._find_sheet(workbook, (
            'tender boq', 'boq', 'tender bill',
        ))
        if not summary_sheet and not boq_sheet:
            raise UserError(
                'The workbook must contain at least one of these sheets: '
                '"Summary of Bills" and/or "Tender BOQ". '
                'Found sheets: %s' % ', '.join(workbook.sheetnames)
            )

        Summary = self.env['project.boq.summary']
        Boq = self.env['project.tender.boq']
        # Reuse bills that already exist (e.g. Summary imported earlier, BOQ received later)
        summaries = {}
        for existing_summary in Summary.search(
                [('project_id', '=', self.project_id.id)], order='sequence, id'):
            if existing_summary.code:
                summaries.setdefault(existing_summary.code, existing_summary)

        if summary_sheet:
            for row_number in range(1, summary_sheet.max_row + 1):
                bill_no = summary_sheet.cell(row_number, 1).value
                description = summary_sheet.cell(row_number, 2).value
                if not self._is_item_number(bill_no) or not description:
                    continue
                if self._is_total_row(description):
                    continue
                bill_code = self._bill_code(bill_no)
                name = str(description).strip()
                # Summary columns: 1 Bill No | 2 Description | 3 Total Foreign | 4 Total ETB
                amounts = {
                    'tender_amount_foreign': self._float(summary_sheet.cell(row_number, 3).value),
                    'tender_amount_etb': self._float(summary_sheet.cell(row_number, 4).value),
                }
                existing = Summary.search([
                    ('project_id', '=', self.project_id.id),
                    ('code', '=', bill_code),
                ], limit=1)
                if existing:
                    summary = existing
                    summary.write({'name': name, **amounts})
                else:
                    summary = Summary.create({
                        'project_id': self.project_id.id,
                        'code': bill_code,
                        'name': name,
                        'sequence': int(float(bill_no)) if self._is_item_number(bill_no) else row_number,
                        **amounts,
                    })
                summaries[bill_code] = summary

        if boq_sheet:
            for row_number in range(1, boq_sheet.max_row + 1):
                item_no_value = boq_sheet.cell(row_number, 1).value
                description = boq_sheet.cell(row_number, 2).value
                bill_text = self._bill_header_text(item_no_value, description)
                if bill_text:
                    bill_no = self._extract_bill_no(bill_text)
                    if bill_no:
                        summary = summaries.get(bill_no)
                        if not summary:
                            summary = Summary.create({
                                'project_id': self.project_id.id,
                                'code': bill_no,
                                'name': bill_text,
                                'sequence': int(bill_no) if bill_no.isdigit() else row_number,
                            })
                            summaries[bill_no] = summary
                        elif summary.name.startswith('BILL ') and bill_text:
                            summary.name = bill_text
                    continue

                if item_no_value not in (None, '') and not self._is_item_number(item_no_value):
                    continue
                if item_no_value in (None, '') or not description:
                    continue
                if self._is_total_row(description):
                    continue

                item_no = self._format_item_no(item_no_value)
                first = item_no.split('.')[0]
                summary = summaries.get(first)
                if not summary:
                    summary = Summary.create({
                        'project_id': self.project_id.id,
                        'code': first,
                        'name': 'BILL %s' % first,
                        'sequence': int(first) if first.isdigit() else row_number,
                    })
                    summaries[first] = summary

                existing = Boq.search([
                    ('project_id', '=', self.project_id.id),
                    ('item_no', '=', item_no),
                ], limit=1)
                # Tender BOQ columns:
                # 1 Item | 2 Description | 3 Unit | 4 Contract Qty
                # 5 Unit Rate Foreign | 6 Total Amount Foreign
                # 7 Unit Rate ETB | 8 Total Amount ETB
                # 9 Executed Qty | 10 Executed Amount Foreign | 11 Executed Amount ETB
                # Executed amounts are computed in Odoo (qty × unit rates).
                values = {
                    'project_id': self.project_id.id,
                    'summary_id': summary.id,
                    'item_no': item_no,
                    'name': str(description).strip(),
                    'uom': self._text(boq_sheet.cell(row_number, 3).value),
                    'quantity': self._float(boq_sheet.cell(row_number, 4).value),
                    'unit_rate_foreign': self._float(boq_sheet.cell(row_number, 5).value),
                    'contract_amount_foreign': self._float(boq_sheet.cell(row_number, 6).value),
                    'executed_quantity': self._float(boq_sheet.cell(row_number, 9).value),
                }
                if existing:
                    existing.write(values)
                else:
                    Boq.create(values)

        bom_sheet = self._find_sheet(workbook, (
            'bom(cost build up sheet)', 'bom', 'cost build up', 'cost build-up',
        ))
        if bom_sheet and not boq_sheet:
            raise UserError(
                'BOM sheet found but no Tender BOQ sheet. '
                'Import Tender BOQ first, or include both sheets.'
            )
        if bom_sheet:
            for row_number in range(2, bom_sheet.max_row + 1):
                item_no_value = bom_sheet.cell(row_number, 1).value
                additional = bom_sheet.cell(row_number, 3).value
                product_name = bom_sheet.cell(row_number, 4).value
                if not self._is_item_number(item_no_value):
                    continue
                if additional in (None, '') and product_name in (None, ''):
                    continue
                item_no = self._format_item_no(item_no_value)
                boq = Boq.search([
                    ('project_id', '=', self.project_id.id),
                    ('item_no', '=', item_no),
                ], limit=1)
                if not boq:
                    continue
                bom = boq.bom_id
                if not bom:
                    bom = self.env['project.boq.bom'].create({
                        'project_id': self.project_id.id,
                        'boq_id': boq.id,
                        'name': '%s - %s' % (boq.item_no or '', boq.name or ''),
                    })
                    boq.bom_id = bom

                product = None
                description = self._text(additional)
                cost_type = 'other'
                if product_name not in (None, ''):
                    product_text = str(product_name).strip()
                    product = self.env['product.product'].search(
                        [('name', 'ilike', product_text)], limit=1)
                    description = product_text if not description else description
                    cost_type = 'product'

                if not description:
                    continue
                quantity = self._float(bom_sheet.cell(row_number, 6).value)
                uom_text = self._text(bom_sheet.cell(row_number, 5).value)
                uom = self.env['uom.uom'].search(
                    [('name', 'ilike', uom_text)], limit=1) if uom_text else False
                existing_line = bom.line_ids.filtered(
                    lambda line: line.name == description
                    and ((line.product_id == product) if product else True)
                )
                line_values = {
                    'cost_type': cost_type,
                    'product_id': product.id if product else False,
                    'name': description,
                    'uom_id': uom.id if uom else (product.uom_id.id if product else False),
                    'quantity': quantity or 1.0,
                    'unit_cost_foreign': self._float(bom_sheet.cell(row_number, 7).value),
                    'unit_cost_etb': self._float(bom_sheet.cell(row_number, 9).value),
                }
                if existing_line:
                    existing_line[0].write(line_values)
                else:
                    self.env['project.boq.bom.line'].create({
                        'bom_id': bom.id,
                        **line_values,
                    })

        if boq_sheet:
            return {
                'type': 'ir.actions.act_window',
                'name': 'Tender BOQ',
                'res_model': 'project.tender.boq',
                'view_mode': 'list,form',
                'domain': [('project_id', '=', self.project_id.id)],
                'target': 'current',
            }
        return {
            'type': 'ir.actions.act_window',
            'name': 'BOQ Summaries',
            'res_model': 'project.boq.summary',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.project_id.id)],
            'target': 'current',
        }

    @staticmethod
    def _find_sheet(workbook, aliases):
        normalized = {
            re.sub(r'\s+', ' ', name.strip().lower()): name
            for name in workbook.sheetnames
        }
        for alias in aliases:
            if alias in normalized:
                return workbook[normalized[alias]]
        for key, original in normalized.items():
            for alias in aliases:
                if alias in key:
                    return workbook[original]
        return None

    @classmethod
    def _bill_header_text(cls, item_no_value, description):
        for value in (item_no_value, description):
            if value in (None, ''):
                continue
            text = str(value).strip()
            if re.match(r'(?i)^bill\b', text):
                return text
        return None

    @staticmethod
    def _extract_bill_no(text):
        match = re.search(r'(?i)\bbill\s*(\d+)\b', text) or re.search(r'\b(\d+)\b', text)
        return match.group(1) if match else None

    @staticmethod
    def _bill_code(value):
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        if isinstance(value, int):
            return str(value)
        return str(value).strip()

    @staticmethod
    def _format_item_no(value):
        if isinstance(value, float):
            text = ('%f' % value).rstrip('0').rstrip('.')
            return text
        return re.sub(r'\s+', '', str(value).strip())

    @staticmethod
    def _is_total_row(value):
        text = str(value or '').strip().lower()
        if re.match(r'(?i)^bill\b', text):
            return False
        return any(token in text for token in (
            'grand total', 'total with vat', 'total cost carried',
            'carried to summary',
        )) or bool(re.match(r'(?i)^\d+%\s*vat\b', text))

    @staticmethod
    def _float(value):
        if value in (None, '', '-'):
            return 0.0
        try:
            return float(value)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _is_item_number(value):
        if isinstance(value, (int, float)):
            return value > 0
        text = str(value or '').strip().replace('\xa0', '')
        return bool(text and re.fullmatch(r'\d+(?:\.\d+)*', text))

    @staticmethod
    def _text(value):
        return '' if value in (None, '-') else str(value).strip()
