from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class ProjectTakeoffSheet(models.Model):
    _name = 'project.takeoff.sheet'
    _description = 'Project Take-off Sheet'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string='Take-off No.', required=True, default='New', copy=False, tracking=True)
    project_id = fields.Many2one('project.project', string='Project', required=True, ondelete='restrict', tracking=True)
    company_id = fields.Many2one('res.company', related='project_id.company_id', store=True, readonly=True)
    date = fields.Date(required=True, default=fields.Date.context_today, tracking=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Pending DM Approval'),
        ('approved', 'DM Approved'),
    ], default='draft', required=True, copy=False, tracking=True)
    prepared_by = fields.Many2one('res.users', string='Prepared By', default=lambda self: self.env.user, readonly=True)
    submitted_by = fields.Many2one('res.users', string='Submitted By', readonly=True, copy=False)
    approved_by = fields.Many2one('res.users', string='DM Approved By', readonly=True, copy=False)
    approved_date = fields.Datetime(string='Approval Date', readonly=True, copy=False)
    line_ids = fields.One2many('project.takeoff.sheet.line', 'sheet_id', string='Take-off Lines', copy=True)
    can_approve = fields.Boolean(compute='_compute_can_approve')

    @api.depends_context('uid')
    @api.depends('state', 'project_id.company_id.payment_certificate_dm_user_ids')
    def _compute_can_approve(self):
        user = self.env.user
        is_admin = user.has_group('base.group_system')
        for sheet in self:
            company = sheet.project_id.company_id or self.env.company
            sheet.can_approve = sheet.state == 'submitted' and (
                is_admin or user in company.payment_certificate_dm_user_ids)

    @api.model
    def default_get(self, fields_list):
        values = super().default_get(fields_list)
        project_id = values.get('project_id') or self.env.context.get('default_project_id')
        if project_id and 'line_ids' in fields_list:
            project = self.env['project.project'].browse(project_id).exists()
            if project:
                values['line_ids'] = [
                    (0, 0, self._line_values_from_boq(boq))
                    for boq in project.tender_boq_ids.sorted(lambda line: (line.sequence, line.id))
                ]
        return values

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('state', 'draft') != 'draft':
                raise UserError(_('A take-off sheet must be created in Draft.'))
            vals['state'] = 'draft'
            vals['prepared_by'] = self.env.user.id
            vals.pop('submitted_by', None)
            vals.pop('approved_by', None)
            vals.pop('approved_date', None)
            project = self.env['project.project'].browse(vals.get('project_id')).exists()
            if project and not vals.get('line_ids'):
                vals['line_ids'] = [
                    (0, 0, self._line_values_from_boq(boq))
                    for boq in project.tender_boq_ids.sorted(lambda line: (line.sequence, line.id))
                ]
        sheets = super().create(vals_list)
        for sheet in sheets.filtered(lambda record: record.name in (False, 'New')):
            sheet.name = 'TO/%s/%05d' % (sheet.date.year, sheet.id)
        return sheets

    def write(self, vals):
        if 'state' in vals:
            raise UserError(_('Use the take-off approval buttons to change its status.'))
        if any(sheet.state != 'draft' for sheet in self):
            raise UserError(_('A submitted or approved take-off sheet cannot be edited.'))
        if 'project_id' in vals and any(sheet.line_ids for sheet in self):
            raise UserError(_('The project cannot be changed after its BOQ lines are copied.'))
        return super().write(vals)

    def unlink(self):
        if any(sheet.state != 'draft' for sheet in self):
            raise UserError(_('Only draft take-off sheets can be deleted.'))
        return super().unlink()

    @api.model
    def _line_values_from_boq(self, boq):
        return {
            'boq_id': boq.id,
            'item_no': boq.item_no,
            'description': boq.name,
            'uom': boq.executed_uom or boq.uom or (boq.uom_id.name if boq.uom_id else ''),
            'contract_quantity': boq.quantity,
            'contract_amount_etb': boq.contract_amount_etb,
            'contract_amount_foreign': boq.contract_amount_foreign,
            'unit_rate_etb': boq.unit_rate_etb,
            'unit_rate_foreign': boq.unit_rate_foreign,
            'previous_executed_quantity': boq.executed_quantity,
            'previous_executed_amount_etb': boq.executed_amount_etb,
            'previous_executed_amount_foreign': boq.executed_amount_foreign,
        }

    def action_submit(self):
        for sheet in self:
            if sheet.state != 'draft':
                raise UserError(_('Only a draft take-off sheet can be submitted.'))
            if not sheet.line_ids:
                raise UserError(_('The project has no BOQ lines to measure on this take-off sheet.'))
            if not any(line.current_executed_quantity or line.current_executed_amount_etb
                       or line.current_executed_amount_foreign for line in sheet.line_ids):
                raise UserError(_('Enter executed quantity or amount before submitting the take-off sheet.'))
            company = sheet.project_id.company_id or sheet.env.company
            dm_users = company.payment_certificate_dm_user_ids
            if not dm_users:
                dm_users = self.env.ref('base.group_system').user_ids
            if not dm_users:
                raise UserError(_('Configure a Department Manager or Settings administrator before submitting.'))
            super(ProjectTakeoffSheet, sheet).write({
                'state': 'submitted', 'submitted_by': self.env.user.id,
            })
            for user in dm_users:
                sheet.activity_schedule(
                    act_type_xmlid='project_boq_bom.mail_activity_type_takeoff_dm_approval',
                    date_deadline=fields.Date.context_today(sheet),
                    summary=_('Approve take-off sheet'),
                    note=_('Review the measured work and approve the take-off sheet for this project.'),
                    user_id=user.id,
                )
        return True

    def action_approve(self):
        for sheet in self:
            if sheet.state != 'submitted':
                raise UserError(_('Only a submitted take-off sheet can be approved.'))
            company = sheet.project_id.company_id or sheet.env.company
            if not self.env.user.has_group('base.group_system') and self.env.user not in company.payment_certificate_dm_user_ids:
                raise AccessError(_('Only a configured Department Manager or Settings administrator can approve this take-off sheet.'))

            # Refresh the prior-to-date values at approval time so intervening manual
            # BOQ edits are preserved and this sheet adds only its own current period.
            for line in sheet.line_ids:
                super(ProjectTakeoffSheetLine, line).write({
                    'previous_executed_quantity': line.boq_id.executed_quantity,
                    'previous_executed_amount_etb': line.boq_id.executed_amount_etb,
                    'previous_executed_amount_foreign': line.boq_id.executed_amount_foreign,
                })
                line.flush_recordset([
                    'to_date_executed_quantity', 'to_date_executed_amount_etb',
                    'to_date_executed_amount_foreign',
                ])
                line.boq_id.sudo().write({
                    'executed_quantity': line.to_date_executed_quantity,
                    'executed_amount_etb': line.to_date_executed_amount_etb,
                    'executed_amount_foreign': line.to_date_executed_amount_foreign,
                })

            super(ProjectTakeoffSheet, sheet).write({
                'state': 'approved',
                'approved_by': self.env.user.id,
                'approved_date': fields.Datetime.now(),
            })
            sheet.message_post(body=_('Take-off sheet approved by %s.', self.env.user.name))
            activity_type = self.env.ref('project_boq_bom.mail_activity_type_takeoff_dm_approval')
            self.env['mail.activity'].sudo().search([
                ('res_model', '=', 'project.takeoff.sheet'),
                ('res_id', '=', sheet.id),
                ('activity_type_id', '=', activity_type.id),
                ('active', '=', True),
            ]).unlink()
        return True

    def action_reset_to_draft(self):
        for sheet in self:
            if sheet.state == 'draft':
                continue
            company = sheet.project_id.company_id or sheet.env.company
            if (not self.env.user.has_group('base.group_system')
                    and self.env.user != sheet.prepared_by
                    and self.env.user not in company.payment_certificate_dm_user_ids):
                raise AccessError(_('Only the preparer, configured Department Manager, or Settings administrator can reset this take-off sheet.'))

            if sheet.state == 'approved':
                # Undo only the current-period contribution. This preserves any
                # later/manual changes already made to the BOQ.
                for line in sheet.line_ids.filtered('boq_id'):
                    boq = line.boq_id
                    etb = boq.currency_etb_id or sheet.env.company.currency_id
                    foreign = boq.currency_foreign_id or sheet.env.company.currency_id
                    boq.sudo().write({
                        'executed_quantity': boq.executed_quantity - line.current_executed_quantity,
                        'executed_amount_etb': etb.round(
                            boq.executed_amount_etb - line.current_executed_amount_etb),
                        'executed_amount_foreign': foreign.round(
                            boq.executed_amount_foreign - line.current_executed_amount_foreign),
                    })

            for line in sheet.line_ids.filtered('boq_id'):
                boq = line.boq_id
                super(ProjectTakeoffSheetLine, line).write({
                    'previous_executed_quantity': boq.executed_quantity,
                    'previous_executed_amount_etb': boq.executed_amount_etb,
                    'previous_executed_amount_foreign': boq.executed_amount_foreign,
                })

            super(ProjectTakeoffSheet, sheet).write({
                'state': 'draft',
                'submitted_by': False,
                'approved_by': False,
                'approved_date': False,
            })
            activity_type = self.env.ref('project_boq_bom.mail_activity_type_takeoff_dm_approval')
            self.env['mail.activity'].sudo().search([
                ('res_model', '=', 'project.takeoff.sheet'),
                ('res_id', '=', sheet.id),
                ('activity_type_id', '=', activity_type.id),
                ('active', '=', True),
            ]).unlink()
            sheet.message_post(body=_('Take-off sheet reset to Draft for revision by %s.', self.env.user.name))
        return True

    def action_open(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.name,
            'res_model': 'project.takeoff.sheet',
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
        }


class ProjectTakeoffSheetLine(models.Model):
    _name = 'project.takeoff.sheet.line'
    _description = 'Project Take-off Sheet Line'
    _order = 'sequence, id'

    sheet_id = fields.Many2one('project.takeoff.sheet', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    boq_id = fields.Many2one(
        'project.tender.boq', string='BOQ Item', required=True, ondelete='restrict',
        domain="[('project_id', '=', sheet_id.project_id)]")
    item_no = fields.Char(string='Item No.', readonly=True)
    description = fields.Text(readonly=True)
    uom = fields.Char(string='Unit', readonly=True)
    contract_quantity = fields.Float(string='Contract Quantity', readonly=True)
    contract_amount_etb = fields.Monetary(
        string='Contract Amount (ETB)', currency_field='currency_etb_id', readonly=True)
    contract_amount_foreign = fields.Monetary(
        string='Contract Amount (Foreign)', currency_field='currency_foreign_id', readonly=True)
    unit_rate_etb = fields.Monetary(string='Unit Rate (ETB)', currency_field='currency_etb_id', readonly=True)
    unit_rate_foreign = fields.Monetary(string='Unit Rate (Foreign)', currency_field='currency_foreign_id', readonly=True)
    previous_executed_quantity = fields.Float(string='Previous To-date Qty', readonly=True)
    current_executed_quantity = fields.Float(string='Current Executed Qty')
    to_date_executed_quantity = fields.Float(
        string='To-date Executed Qty', compute='_compute_to_date', store=True)
    previous_executed_amount_etb = fields.Monetary(
        string='Previous To-date Amount (ETB)', currency_field='currency_etb_id', readonly=True)
    current_executed_amount_etb = fields.Monetary(
        string='Current Executed Amount (ETB)', currency_field='currency_etb_id')
    to_date_executed_amount_etb = fields.Monetary(
        string='To-date Executed Amount (ETB)', currency_field='currency_etb_id',
        compute='_compute_to_date', store=True)
    previous_executed_amount_foreign = fields.Monetary(
        string='Previous To-date Amount (Foreign)', currency_field='currency_foreign_id', readonly=True)
    current_executed_amount_foreign = fields.Monetary(
        string='Current Executed Amount (Foreign)', currency_field='currency_foreign_id')
    to_date_executed_amount_foreign = fields.Monetary(
        string='To-date Executed Amount (Foreign)', currency_field='currency_foreign_id',
        compute='_compute_to_date', store=True)
    currency_etb_id = fields.Many2one(related='boq_id.currency_etb_id', store=True, readonly=True)
    currency_foreign_id = fields.Many2one(related='boq_id.currency_foreign_id', store=True, readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        sheet_ids = [vals.get('sheet_id') for vals in vals_list if vals.get('sheet_id')]
        sheets = self.env['project.takeoff.sheet'].browse(sheet_ids)
        if any(sheet.state != 'draft' for sheet in sheets):
            raise UserError(_('Take-off lines can only be added while the sheet is in Draft.'))
        for vals in vals_list:
            boq = self.env['project.tender.boq'].browse(vals.get('boq_id')).exists()
            if boq and not vals.get('item_no'):
                copied = self.env['project.takeoff.sheet']._line_values_from_boq(boq)
                for field_name, value in copied.items():
                    vals.setdefault(field_name, value)
            if boq and 'current_executed_quantity' in vals:
                qty = vals.get('current_executed_quantity') or 0.0
                if 'current_executed_amount_etb' not in vals:
                    vals['current_executed_amount_etb'] = boq.currency_etb_id.round(qty * boq.unit_rate_etb)
                if 'current_executed_amount_foreign' not in vals:
                    vals['current_executed_amount_foreign'] = boq.currency_foreign_id.round(qty * boq.unit_rate_foreign)
        return super().create(vals_list)

    def write(self, vals):
        if any(line.sheet_id.state != 'draft' for line in self):
            raise UserError(_('Take-off lines can only be edited while the sheet is in Draft.'))
        vals = dict(vals)
        if 'current_executed_quantity' in vals:
            for line in self:
                line_vals = dict(vals)
                qty = vals.get('current_executed_quantity') or 0.0
                if 'current_executed_amount_etb' not in vals:
                    line_vals['current_executed_amount_etb'] = line.currency_etb_id.round(qty * line.unit_rate_etb)
                if 'current_executed_amount_foreign' not in vals:
                    line_vals['current_executed_amount_foreign'] = line.currency_foreign_id.round(qty * line.unit_rate_foreign)
                super(ProjectTakeoffSheetLine, line).write(line_vals)
            return True
        return super().write(vals)

    def unlink(self):
        if any(line.sheet_id.state != 'draft' for line in self):
            raise UserError(_('Take-off lines can only be deleted while the sheet is in Draft.'))
        return super().unlink()

    @api.onchange('current_executed_quantity')
    def _onchange_current_executed_quantity(self):
        for line in self:
            line.current_executed_amount_etb = line.currency_etb_id.round(
                line.current_executed_quantity * line.unit_rate_etb)
            line.current_executed_amount_foreign = line.currency_foreign_id.round(
                line.current_executed_quantity * line.unit_rate_foreign)

    @api.onchange('boq_id')
    def _onchange_boq_id(self):
        for line in self.filtered('boq_id'):
            values = self.env['project.takeoff.sheet']._line_values_from_boq(line.boq_id)
            for field_name, value in values.items():
                if field_name != 'boq_id':
                    line[field_name] = value
            line.current_executed_quantity = 0.0
            line.current_executed_amount_etb = 0.0
            line.current_executed_amount_foreign = 0.0

    @api.depends('previous_executed_quantity', 'current_executed_quantity',
                 'previous_executed_amount_etb', 'current_executed_amount_etb',
                 'previous_executed_amount_foreign', 'current_executed_amount_foreign',
                 'currency_etb_id', 'currency_foreign_id')
    def _compute_to_date(self):
        for line in self:
            etb = line.currency_etb_id or line.env.company.currency_id
            foreign = line.currency_foreign_id or line.env.company.currency_id
            line.to_date_executed_quantity = line.previous_executed_quantity + line.current_executed_quantity
            line.to_date_executed_amount_etb = etb.round(
                line.previous_executed_amount_etb + line.current_executed_amount_etb)
            line.to_date_executed_amount_foreign = foreign.round(
                line.previous_executed_amount_foreign + line.current_executed_amount_foreign)

    @api.constrains('current_executed_quantity', 'current_executed_amount_etb',
                    'current_executed_amount_foreign')
    def _check_current_execution_nonnegative(self):
        for line in self:
            if line.current_executed_quantity < 0 or line.current_executed_amount_etb < 0 \
                    or line.current_executed_amount_foreign < 0:
                raise ValidationError(_('Current executed quantities and amounts cannot be negative.'))

    @api.constrains('boq_id', 'sheet_id')
    def _check_unique_boq_per_sheet(self):
        for line in self:
            duplicates = self.search_count([
                ('id', '!=', line.id), ('sheet_id', '=', line.sheet_id.id), ('boq_id', '=', line.boq_id.id),
            ])
            if duplicates:
                raise ValidationError(_('A BOQ item can appear only once on a take-off sheet.'))
