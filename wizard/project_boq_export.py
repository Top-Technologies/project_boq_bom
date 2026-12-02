import base64

from odoo import fields, models


class ProjectBoqExport(models.TransientModel):
    _name = 'project.boq.export'
    _description = 'Export Construction BOQ to Excel'

    project_id = fields.Many2one(
        'project.project', string='Project', required=True)
    excel_file = fields.Binary(string='Excel File', readonly=True)
    filename = fields.Char(string='Filename', readonly=True)

    def action_prepare(self):
        self.ensure_one()
        content, filename = self.project_id._prepare_boq_excel_export()
        self.write({
            'excel_file': base64.b64encode(content).decode(),
            'filename': filename,
        })
        return {
            'type': 'ir.actions.act_window',
            'name': 'Export BOQ Excel',
            'res_model': 'project.boq.export',
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }
