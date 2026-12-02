from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class ProjectPerformanceBondRequest(models.Model):
    _name = 'project.performance.bond.request'
    _description = 'Project Performance Bond Request'
    _order = 'request_date desc, id desc'

    name = fields.Char(string='Request No.', required=True, default='New', copy=False)
    project_id = fields.Many2one('project.project', required=True, ondelete='restrict')
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company)
    request_date = fields.Date(string='Request Date', required=True, default=fields.Date.context_today)
    guarantee_type = fields.Selection([
        ('bank', 'Bank Guarantee'),
        ('insurance', 'Insurance Guarantee'),
        ('other', 'Other'),
    ], string='Guarantee Type', required=True, default='bank')
    bank_id = fields.Many2one('res.partner.bank', string='Guarantee Bank Account')
    bond_percent = fields.Float(string='Performance Bond (%)', default=10.0)
    amount = fields.Monetary(string='Bond Amount', required=True, currency_field='currency_id')
    currency_id = fields.Many2one(related='project_id.currency_id', store=True, readonly=True)
    issue_date = fields.Date(string='Issue Date')
    expiry_date = fields.Date(string='Expiry Date')
    state = fields.Selection([
        ('draft', 'Draft'),
        ('submitted', 'Submitted'),
        ('dm_approved', 'DM Approved'),
        ('authorized', 'Authorized'),
    ], default='draft', required=True, copy=False)
    requested_by = fields.Many2one('res.users', default=lambda self: self.env.user, readonly=True)
    dm_approved_by = fields.Many2one('res.users', readonly=True, copy=False)
    authorized_by = fields.Many2one('res.users', readonly=True, copy=False)
    authorized_role = fields.Selection([
        ('dgm_ops', 'DGM Operations'), ('gm', 'GM'),
    ], readonly=True, copy=False)
    can_submit = fields.Boolean(compute='_compute_approval_controls')
    can_approve_dm = fields.Boolean(compute='_compute_approval_controls')
    can_authorize = fields.Boolean(compute='_compute_approval_controls')

    @api.depends_context('uid')
    @api.depends('state', 'amount', 'company_id.payment_certificate_dm_user_ids',
                 'company_id.performance_bond_dgm_ops_user_ids',
                 'company_id.payment_certificate_gm_user_ids',
                 'company_id.performance_bond_dgm_ops_limit')
    def _compute_approval_controls(self):
        for request in self:
            request.can_submit = request.state == 'draft' and request._user_can('submit')
            request.can_approve_dm = request.state == 'submitted' and request._user_can('approve_dm')
            request.can_authorize = request.state == 'dm_approved' and request._user_can('authorize')

    def _is_admin_approver(self):
        return self.env.user.has_group('base.group_system')

    def _user_can(self, stage):
        self.ensure_one()
        if self._is_admin_approver():
            return True
        user = self.env.user
        company = self.company_id
        if stage == 'submit':
            return True
        if stage == 'approve_dm':
            return user in company.payment_certificate_dm_user_ids
        if stage == 'authorize':
            if self.amount <= company.performance_bond_dgm_ops_limit:
                return user in company.performance_bond_dgm_ops_user_ids
            return user in company.payment_certificate_gm_user_ids
        return False

    @api.constrains('issue_date', 'expiry_date')
    def _check_bond_dates(self):
        for request in self:
            if request.issue_date and request.expiry_date and request.expiry_date < request.issue_date:
                raise ValidationError(_('The expiry date must be on or after the issue date.'))

    @api.onchange('project_id')
    def _onchange_project_id(self):
        for request in self:
            if request.project_id:
                request.company_id = request.project_id.company_id or request.env.company
                request.bond_percent = request.project_id.contract_performance_bond_percent or 10.0
                currency = request.project_id.currency_id or request.env.company.currency_id
                request.amount = currency.round(
                    request.project_id.contract_sum * request.bond_percent / 100.0)

    @api.onchange('bond_percent')
    def _onchange_bond_percent(self):
        for request in self:
            if request.project_id:
                currency = request.project_id.currency_id or request.env.company.currency_id
                request.amount = currency.round(
                    request.project_id.contract_sum * request.bond_percent / 100.0)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            project = self.env['project.project'].browse(vals.get('project_id')).exists()
            if project:
                if not vals.get('company_id'):
                    vals['company_id'] = (project.company_id or self.env.company).id
                vals.setdefault('bond_percent', project.contract_performance_bond_percent or 10.0)
                if 'amount' not in vals:
                    vals['amount'] = (project.currency_id or self.env.company.currency_id).round(
                        project.contract_sum * vals['bond_percent'] / 100.0)
        requests = super().create(vals_list)
        for request in requests.filtered(lambda item: item.name in (False, 'New')):
            request.name = 'PBR/%s/%05d' % (request.request_date.year, request.id)
        return requests

    def _transition(self, stage, next_state):
        self.ensure_one()
        expected = {'submit': 'draft', 'approve_dm': 'submitted', 'authorize': 'dm_approved'}[stage]
        if self.state != expected:
            raise UserError(_('This request is not at the required approval stage.'))
        if not self._user_can(stage):
            role = {
                'submit': _('a project user'),
                'approve_dm': _('a configured Department Manager'),
                'authorize': _('the configured DGM Operations or GM'),
            }[stage]
            raise AccessError(_('Only %s or a Settings administrator can perform this action.') % role)
        values = {'state': next_state}
        if stage == 'approve_dm':
            values['dm_approved_by'] = self.env.user.id
        elif stage == 'authorize':
            values['authorized_by'] = self.env.user.id
            values['authorized_role'] = (
                'dgm_ops' if self.amount <= self.company_id.performance_bond_dgm_ops_limit else 'gm')
        result = self.write(values)
        if stage == 'authorize':
            self.project_id.write({
                'performance_bond_type': self.guarantee_type,
                'performance_bond_bank_id': self.bank_id.id,
                'performance_bond_amount': self.amount,
                'performance_bond_issue_date': self.issue_date,
                'performance_bond_expiry_date': self.expiry_date,
            })
        return result

    def action_submit(self):
        for request in self:
            if request.amount <= 0:
                raise UserError(_('Enter a positive performance bond amount before submitting.'))
            if request.guarantee_type == 'bank' and not request.bank_id:
                raise UserError(_('Select the bank issuing the guarantee before submitting.'))
            request._transition('submit', 'submitted')
        return True

    def action_approve_dm(self):
        for request in self:
            request._transition('approve_dm', 'dm_approved')
        return True

    def action_authorize(self):
        for request in self:
            request._transition('authorize', 'authorized')
        return True

    def write(self, vals):
        request_fields = {
            'project_id', 'company_id', 'request_date', 'guarantee_type', 'bank_id',
            'bond_percent', 'amount', 'issue_date', 'expiry_date',
        }
        if request_fields.intersection(vals) and any(request.state != 'draft' for request in self):
            raise UserError(_('Submitted bond requests cannot be edited; create a new request for changes.'))
        if 'state' in vals:
            for request in self:
                stage = {
                    'submitted': 'submit', 'dm_approved': 'approve_dm', 'authorized': 'authorize',
                }.get(vals['state'])
                allowed_from = {
                    'submitted': 'draft', 'dm_approved': 'submitted', 'authorized': 'dm_approved',
                }
                if not stage or request.state != allowed_from.get(vals['state']):
                    raise AccessError(_('Performance bond requests must pass through the approval stages in order.'))
                if not request._user_can(stage):
                    raise AccessError(_('You are not assigned to this approval stage.'))
                if stage == 'approve_dm' and vals.get('dm_approved_by') != self.env.user.id:
                    raise AccessError(_('The DM approver must be the logged-in user.'))
                if stage == 'authorize':
                    if vals.get('authorized_by') != self.env.user.id:
                        raise AccessError(_('The authorizer must be the logged-in user.'))
                    expected_role = (
                        'dgm_ops' if request.amount <= request.company_id.performance_bond_dgm_ops_limit else 'gm')
                    if vals.get('authorized_role') != expected_role:
                        raise AccessError(_('The authorization role does not match the configured bond limit.'))
        elif any(key in vals for key in ('dm_approved_by', 'authorized_by', 'authorized_role')):
            raise AccessError(_('Approval details can only be set by the approval actions.'))
        return super().write(vals)
