from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools.float_utils import float_compare


class ResCompany(models.Model):
    _inherit = 'res.company'

    project_incentive_operations_user_ids = fields.Many2many(
        'res.users', 'project_incentive_operations_rel', 'company_id', 'user_id',
        string='Project Incentive Operations Approvers')
    project_incentive_finance_user_ids = fields.Many2many(
        'res.users', 'project_incentive_finance_rel', 'company_id', 'user_id',
        string='Project Incentive Finance Users')
    project_incentive_department_head_user_ids = fields.Many2many(
        'res.users', 'project_incentive_dept_head_rel', 'company_id', 'user_id',
        string='Project Incentive Department / Service Heads')


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    incentive_operations_user_ids = fields.Many2many(
        related='company_id.project_incentive_operations_user_ids', readonly=False)
    incentive_finance_user_ids = fields.Many2many(
        related='company_id.project_incentive_finance_user_ids', readonly=False)
    incentive_department_head_user_ids = fields.Many2many(
        related='company_id.project_incentive_department_head_user_ids', readonly=False)
    incentive_gm_user_ids = fields.Many2many(
        related='company_id.payment_certificate_gm_user_ids', readonly=False)


class ProjectProject(models.Model):
    _inherit = 'project.project'

    project_incentive_ids = fields.One2many(
        'project.incentive', 'project_id', string='Project Incentives')


class ProjectIncentive(models.Model):
    _name = 'project.incentive'
    _description = 'Project Incentive Distribution'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char(string='Form Reference', required=True, default='New', copy=False, tracking=True)
    state = fields.Selection([
        ('draft', 'Draft'),
        ('operations_submitted', 'Operations Submitted'),
        ('finance_submitted', 'Finance Submitted'),
        ('overhead_approved', 'Overhead Approved'),
        ('distribution_submitted', 'Distribution Submitted'),
        ('approved', 'Approved'),
    ], default='draft', required=True, copy=False, tracking=True)
    project_id = fields.Many2one('project.project', string='Project', required=True,
                                 ondelete='restrict', tracking=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id', readonly=True)
    project_code = fields.Char(string='Project Code', related='project_id.contract_code', readonly=True)
    project_manager_id = fields.Many2one('res.users', string='Project Manager',
                                         related='project_id.user_id', readonly=True)
    department_id = fields.Many2one('hr.department', string='Department')
    date_start = fields.Date(string='Project Start Date')
    completion_date = fields.Date(string='Completion Date')
    date = fields.Date(string='Request Date', default=fields.Date.context_today, required=True)

    completion_report = fields.Text(string='Project Completion Report')
    actual_cost = fields.Monetary(string='Actual Project Cost', currency_field='currency_id', default=0.0)
    revenue = fields.Monetary(string='Total Project Revenue', currency_field='currency_id', default=0.0)
    gross_profit = fields.Monetary(string='Gross Project Profit', currency_field='currency_id',
                                   compute='_compute_financials', store=True)
    overhead_cost = fields.Monetary(string='GM Approved Overhead Cost', currency_field='currency_id', default=0.0)
    net_profit = fields.Monetary(string='Net Profit for Incentive', currency_field='currency_id',
                                 compute='_compute_financials', store=True)
    incentive_percent = fields.Float(string='Incentive Percentage (%)', default=0.0)
    incentive_pool = fields.Monetary(string='Total Incentive Pool', currency_field='currency_id',
                                     compute='_compute_financials', store=True)
    line_ids = fields.One2many('project.incentive.line', 'incentive_id', string='Distribution')
    remarks = fields.Text(string='Remarks / Justification')

    operations_user_id = fields.Many2one('res.users', string='Operations Submitted By', readonly=True, copy=False)
    operations_date = fields.Datetime(readonly=True, copy=False)
    finance_user_id = fields.Many2one('res.users', string='Finance Submitted By', readonly=True, copy=False)
    finance_date = fields.Datetime(readonly=True, copy=False)
    overhead_user_id = fields.Many2one('res.users', string='Overhead Approved By', readonly=True, copy=False)
    overhead_date = fields.Datetime(readonly=True, copy=False)
    distribution_user_id = fields.Many2one('res.users', string='Distribution Submitted By', readonly=True, copy=False)
    distribution_date = fields.Datetime(readonly=True, copy=False)
    final_approver_id = fields.Many2one('res.users', string='Final Approved By', readonly=True, copy=False)
    final_approval_date = fields.Datetime(readonly=True, copy=False)

    can_submit_operations = fields.Boolean(compute='_compute_controls')
    can_submit_finance = fields.Boolean(compute='_compute_controls')
    can_approve_overhead = fields.Boolean(compute='_compute_controls')
    can_submit_distribution = fields.Boolean(compute='_compute_controls')
    can_final_approve = fields.Boolean(compute='_compute_controls')

    @api.depends('revenue', 'actual_cost', 'overhead_cost', 'incentive_percent')
    def _compute_financials(self):
        for record in self:
            record.gross_profit = record.revenue - record.actual_cost
            record.net_profit = record.gross_profit - record.overhead_cost
            record.incentive_pool = max(record.net_profit, 0.0) * record.incentive_percent / 100.0

    @api.depends_context('uid')
    @api.depends('state', 'company_id.project_incentive_operations_user_ids',
                 'company_id.project_incentive_finance_user_ids',
                 'company_id.project_incentive_department_head_user_ids',
                 'company_id.payment_certificate_gm_user_ids')
    def _compute_controls(self):
        for record in self:
            record.can_submit_operations = record.state == 'draft' and record._user_can('operations')
            record.can_submit_finance = record.state == 'operations_submitted' and record._user_can('finance')
            record.can_approve_overhead = record.state == 'finance_submitted' and record._user_can('gm')
            record.can_submit_distribution = record.state == 'overhead_approved' and record._user_can('distribution')
            record.can_final_approve = record.state == 'distribution_submitted' and record._user_can('gm')

    def _is_admin(self):
        return self.env.user.has_group('base.group_system')

    def _user_can(self, role):
        self.ensure_one()
        if self._is_admin():
            return True
        user, company = self.env.user, self.company_id
        if role == 'operations':
            return user in company.project_incentive_operations_user_ids
        if role == 'finance':
            return user in company.project_incentive_finance_user_ids or user.has_group('account.group_account_user')
        if role == 'gm':
            return user in company.payment_certificate_gm_user_ids
        if role == 'distribution':
            return (user == self.project_manager_id
                    or user in company.project_incentive_department_head_user_ids)
        return False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            project = self.env['project.project'].browse(vals.get('project_id')).exists()
            if project:
                vals.setdefault('company_id', (project.company_id or self.env.company).id)
                vals.setdefault('date_start', project.date_start if 'date_start' in project._fields else False)
        records = super().create(vals_list)
        for record in records.filtered(lambda item: item.name in (False, 'New')):
            record.name = 'PI-%04d' % record.id
        return records

    @api.onchange('project_id')
    def _onchange_project(self):
        for record in self:
            if record.project_id:
                record.company_id = record.project_id.company_id or self.env.company
                record.date_start = (record.project_id.date_start
                                     if 'date_start' in record.project_id._fields else False)

    @api.constrains('incentive_percent', 'revenue', 'actual_cost', 'overhead_cost')
    def _check_amounts(self):
        for record in self:
            if record.incentive_percent < 0 or record.incentive_percent > 100:
                raise ValidationError(_('Incentive percentage must be between 0 and 100.'))
            if min(record.revenue, record.actual_cost, record.overhead_cost) < 0:
                raise ValidationError(_('Financial amounts cannot be negative.'))

    @api.constrains('date_start', 'completion_date')
    def _check_dates(self):
        for record in self:
            if record.date_start and record.completion_date and record.completion_date < record.date_start:
                raise ValidationError(_('Completion date must be on or after the project start date.'))

    def _check_role(self, role):
        if not self._user_can(role):
            raise AccessError(_('You are not configured to perform this approval step.'))

    def action_submit_operations(self):
        for record in self:
            record._check_role('operations')
            if record.state != 'draft':
                raise UserError(_('Only a draft incentive can be submitted by Operations.'))
            if not record.completion_report:
                raise UserError(_('Enter the project completion report before submitting.'))
            record.write({'state': 'operations_submitted', 'operations_user_id': self.env.user.id,
                          'operations_date': fields.Datetime.now()})
        return True

    def action_submit_finance(self):
        for record in self:
            record._check_role('finance')
            if record.state != 'operations_submitted':
                raise UserError(_('Operations must submit the completion report first.'))
            record.write({'state': 'finance_submitted', 'finance_user_id': self.env.user.id,
                          'finance_date': fields.Datetime.now()})
        return True

    def action_refresh_financials(self):
        for record in self:
            record._check_role('finance')
            if record.state != 'operations_submitted':
                raise UserError(_('Financial balances can be refreshed after Operations submits the completion report.'))
            record._update_financials_from_analytic_account()
        return True

    def _update_financials_from_analytic_account(self):
        """Read posted income and expense balances assigned to the project's analytic account."""
        self.ensure_one()
        project = self.project_id
        analytic_field = next((name for name in ('analytic_account_id', 'account_id')
                               if name in project._fields
                               and project._fields[name].comodel_name == 'account.analytic.account'), None)
        analytic_account = project[analytic_field] if analytic_field else False
        if not analytic_account:
            raise UserError(_('Set an analytic account on the project before calculating incentive income and costs.'))

        move_lines = self.env['account.move.line']
        if 'analytic_distribution' not in move_lines._fields:
            raise UserError(_('The accounting journal items do not provide analytic distributions.'))
        domain = [('company_id', '=', self.company_id.id),
                  ('parent_state', '=', 'posted') if 'parent_state' in move_lines._fields
                  else ('move_id.state', '=', 'posted')]
        if self.date_start:
            domain.append(('date', '>=', self.date_start))
        if self.completion_date:
            domain.append(('date', '<=', self.completion_date))

        income_types = ('income', 'income_other')
        expense_types = ('expense', 'expense_depreciation', 'expense_direct_cost', 'expense_other')
        lines = move_lines.search(domain + [
            ('account_id.account_type', 'in', income_types + expense_types),
            ('analytic_distribution', '!=', False),
        ])
        income = expense = 0.0
        account_key = str(analytic_account.id)
        for line in lines:
            distribution = line.analytic_distribution or {}
            percentage = distribution.get(account_key, distribution.get(analytic_account.id, 0.0))
            if not percentage:
                continue
            allocated_balance = line.balance * float(percentage) / 100.0
            if line.account_id.account_type in income_types:
                # Income accounts normally carry credit balances.
                income -= allocated_balance
            elif line.account_id.account_type in expense_types:
                expense += allocated_balance
        self.write({'revenue': max(income, 0.0), 'actual_cost': max(expense, 0.0)})

    def action_approve_overhead(self):
        for record in self:
            record._check_role('gm')
            if record.state != 'finance_submitted':
                raise UserError(_('Finance must submit actual costs before GM overhead approval.'))
            record.write({'state': 'overhead_approved', 'overhead_user_id': self.env.user.id,
                          'overhead_date': fields.Datetime.now()})
        return True

    def action_refresh_timesheet_hours(self):
        for record in self:
            if record.state != 'overhead_approved':
                raise UserError(_('Approved timesheets can be loaded after overhead approval.'))
            record._load_approved_timesheets()
        return True

    def _load_approved_timesheets(self):
        self.ensure_one()
        line_model = self.env['account.analytic.line']
        if not {'project_id', 'employee_id', 'unit_amount', 'date'} <= set(line_model._fields):
            raise UserError(_('The installed timesheet model does not expose project, employee, hours and date fields.'))
        state_domain = self._approved_timesheet_domain(line_model)
        if not state_domain:
            raise UserError(_('No approved-timesheet status is available. Configure an approved timesheet workflow before loading hours.'))
        domain = [('project_id', '=', self.project_id.id), ('employee_id', '!=', False)] + state_domain
        if self.date_start:
            domain.append(('date', '>=', self.date_start))
        if self.completion_date:
            domain.append(('date', '<=', self.completion_date))
        grouped = {}
        for line in line_model.search(domain):
            grouped[line.employee_id] = grouped.get(line.employee_id, 0.0) + line.unit_amount
        if not grouped:
            raise UserError(_('No approved timesheet hours were found for this project and date range.'))
        total_hours = sum(grouped.values())
        self.line_ids.unlink()
        self.line_ids = [(0, 0, {
            'employee_id': employee.id,
            'role': _('Project Manager') if employee.user_id == self.project_manager_id else _('Team Member'),
            'timesheet_hours': hours,
            'allocation_percent': 100.0 * hours / total_hours if total_hours else 0.0,
        }) for employee, hours in grouped.items()]

    @staticmethod
    def _approved_timesheet_domain(line_model):
        """Use the installed timesheet approval field and only include approved states."""
        def approved_values(field):
            selection = getattr(field, 'selection', None)
            try:
                choices = selection(line_model.env) if callable(selection) else selection
            except Exception:
                choices = []
            values = [value for value, label in (choices or [])
                      if any(word in (str(value) + ' ' + str(label)).lower()
                             for word in ('approv', 'validat', 'done', 'accepted'))]
            return values

        for field_name in ('approval_state', 'state'):
            if field_name in line_model._fields:
                values = approved_values(line_model._fields[field_name])
                if values:
                    return [(field_name, 'in', values)]
        if 'sheet_id' in line_model._fields:
            sheet_model = line_model.env[line_model._fields['sheet_id'].comodel_name]
            if 'state' in sheet_model._fields:
                values = approved_values(sheet_model._fields['state'])
                if values:
                    return [('sheet_id.state', 'in', values)]
        return []

    def action_submit_distribution(self):
        for record in self:
            record._check_role('distribution')
            if record.state != 'overhead_approved':
                raise UserError(_('GM must approve overhead before distribution is proposed.'))
            if not record.line_ids:
                raise UserError(_('Load approved timesheet hours and prepare the employee distribution first.'))
            total = sum(record.line_ids.mapped('allocation_percent'))
            if float_compare(total, 100.0, precision_digits=2) != 0:
                raise ValidationError(_('Distribution allocation percentages must total 100%.'))
            if sum(record.line_ids.mapped('incentive_amount')) > record.incentive_pool + record.currency_id.rounding:
                raise ValidationError(_('The distribution cannot exceed the incentive pool.'))
            record.write({'state': 'distribution_submitted', 'distribution_user_id': self.env.user.id,
                          'distribution_date': fields.Datetime.now()})
        return True

    def action_final_approve(self):
        for record in self:
            record._check_role('gm')
            if record.state != 'distribution_submitted':
                raise UserError(_('Only a submitted distribution can receive final GM approval.'))
            record.write({'state': 'approved', 'final_approver_id': self.env.user.id,
                          'final_approval_date': fields.Datetime.now()})
            record.message_post(body=_('Project incentive distribution approved by %s.', self.env.user.name))
        return True

    def action_open_project_incentives(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Project Incentives'),
            'res_model': 'project.incentive', 'view_mode': 'list,form',
            'domain': [('project_id', '=', self.id)],
            'context': {'default_project_id': self.id},
        }


class ProjectIncentiveLine(models.Model):
    _name = 'project.incentive.line'
    _description = 'Project Incentive Distribution Line'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    incentive_id = fields.Many2one('project.incentive', required=True, ondelete='cascade')
    currency_id = fields.Many2one(related='incentive_id.currency_id', readonly=True)
    employee_id = fields.Many2one('hr.employee', string='Beneficiary', required=True)
    role = fields.Char(string='Role')
    timesheet_hours = fields.Float(string='Approved Timesheet Hours', digits=(16, 2), readonly=True)
    allocation_percent = fields.Float(string='Allocation (%)', digits=(16, 2))
    incentive_amount = fields.Monetary(string='Incentive (ETB)', currency_field='currency_id',
                                       compute='_compute_incentive_amount', store=True)

    @api.depends('allocation_percent', 'incentive_id.incentive_pool')
    def _compute_incentive_amount(self):
        for line in self:
            line.incentive_amount = line.incentive_id.incentive_pool * line.allocation_percent / 100.0
