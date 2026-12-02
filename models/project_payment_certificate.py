import io
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError
from odoo.tools.float_utils import float_compare
from openpyxl import load_workbook


class ResCompany(models.Model):
    _inherit = 'res.company'

    payment_certificate_odm_user_ids = fields.Many2many(
        'res.users', 'project_payment_cert_odm_rel', 'company_id', 'user_id',
        string='Operation Division Managers')
    payment_certificate_dm_user_ids = fields.Many2many(
        'res.users', 'project_payment_cert_dm_rel', 'company_id', 'user_id',
        string='Department Managers')
    payment_certificate_dgm_user_ids = fields.Many2many(
        'res.users', 'project_payment_cert_dgm_rel', 'company_id', 'user_id',
        string='Deputy General Managers')
    payment_certificate_gm_user_ids = fields.Many2many(
        'res.users', 'project_payment_cert_gm_rel', 'company_id', 'user_id',
        string='General Managers')
    payment_certificate_dgm_limit = fields.Monetary(
        string='DGM Approval Limit', currency_field='currency_id', default=0.0,
        help='Certificates at or below this total are approved by a DGM; higher totals require a GM.')
    performance_bond_dgm_ops_user_ids = fields.Many2many(
        'res.users', 'project_perf_bond_dgm_ops_rel', 'company_id', 'user_id',
        string='Performance Bond DGM Operations Approvers')
    performance_bond_dgm_ops_limit = fields.Monetary(
        string='Performance Bond DGM Operations Limit', currency_field='currency_id', default=0.0,
        help='Bond requests at or below this amount are authorized by DGM Operations; higher amounts require a GM.')


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    certificate_odm_user_ids = fields.Many2many(
        related='company_id.payment_certificate_odm_user_ids', readonly=False,
        string='Operation Division Managers')
    certificate_dm_user_ids = fields.Many2many(
        related='company_id.payment_certificate_dm_user_ids', readonly=False,
        string='Department Managers')
    certificate_dgm_user_ids = fields.Many2many(
        related='company_id.payment_certificate_dgm_user_ids', readonly=False,
        string='Deputy General Managers')
    certificate_gm_user_ids = fields.Many2many(
        related='company_id.payment_certificate_gm_user_ids', readonly=False,
        string='General Managers')
    certificate_dgm_limit = fields.Monetary(
        related='company_id.payment_certificate_dgm_limit', readonly=False,
        string='DGM Approval Limit', currency_field='certificate_currency_id')
    certificate_currency_id = fields.Many2one(
        related='company_id.currency_id', readonly=True)
    performance_bond_dgm_ops_user_ids = fields.Many2many(
        related='company_id.performance_bond_dgm_ops_user_ids', readonly=False,
        string='DGM Operations Approvers')
    performance_bond_dgm_ops_limit = fields.Monetary(
        related='company_id.performance_bond_dgm_ops_limit', readonly=False,
        string='DGM Operations Authorization Limit', currency_field='certificate_currency_id')


class ProjectPaymentCertificate(models.Model):
    _name = 'project.payment.certificate'
    _description = 'Project Payment Certificate'
    _order = 'date desc, id desc'

    name = fields.Char(string='Certificate No.', required=True, default='New')
    company_id = fields.Many2one(
        'res.company', required=True, default=lambda self: self.env.company,
        string='Company')
    bank_journal_id = fields.Many2one(
        'account.journal', string='Company Bank Journal',
        domain="[('type', '=', 'bank'), ('company_id', '=', company_id)]")
    project_id = fields.Many2one('project.project', required=True, ondelete='restrict')
    date = fields.Date(required=True, default=fields.Date.context_today)
    reference = fields.Char(string='Reference No.')
    subject = fields.Char(default='Payment Certificate')
    certificate_type = fields.Selection(
        [('interim', 'Interim Payment Certificate'), ('advance', 'Advance Payment Request')],
        default='interim', required=True, string='Certificate Type')
    contract_name = fields.Char(related='project_id.name', store=True, readonly=False)
    contract_amount = fields.Monetary(string='Contract Total (incl. VAT)', currency_field='currency_id')
    contract_no = fields.Char(string='Contract No.')
    contract_code = fields.Char(string='Contract Code')
    contract_base_amount = fields.Monetary(string='Contract Sum', currency_field='currency_id')
    advance_type = fields.Selection(
        [('percentage', 'Percentage'), ('fixed', 'Fixed Amount')],
        string='Advance Calculation', default='percentage', required=True)
    advance_percent = fields.Float(string='Advance Payment (%)')
    advance_fixed_amount = fields.Monetary(string='Fixed Advance Amount', currency_field='currency_id')
    advance_amount = fields.Monetary(
        compute='_compute_advance_amount', store=True, currency_field='currency_id')
    recipient = fields.Char(string='To')
    recipient_address = fields.Text(string='Recipient Address')
    currency_id = fields.Many2one(related='project_id.currency_id', store=True, readonly=True)
    line_ids = fields.One2many('project.payment.certificate.line', 'certificate_id', string='Certificate Lines')
    execution_line_ids = fields.One2many(
        'project.payment.certificate.execution.line', 'certificate_id', string='Executed BOQ Items')
    executed_to_date = fields.Monetary(string='Executed Amount to Date', currency_field='currency_id',
                                       compute='_compute_ipc_amounts', store=True)
    current_executed_amount = fields.Monetary(
        string='Executed This Certificate', currency_field='currency_id',
        compute='_compute_ipc_amounts', store=True)
    previous_executed_amount = fields.Monetary(string='Previously Certified Execution', currency_field='currency_id',
                                               compute='_compute_ipc_amounts', store=True)
    previous_payment_amount = fields.Monetary(string='Previous Net Payments', currency_field='currency_id',
                                              compute='_compute_ipc_amounts', store=True)
    rebate_percent = fields.Float(string='Rebate (%)')
    rebate_amount = fields.Monetary(currency_field='currency_id', compute='_compute_ipc_amounts', store=True)
    retention_percent = fields.Float(string='Retention (%)')
    retention_amount = fields.Monetary(currency_field='currency_id', compute='_compute_ipc_amounts', store=True)
    retention_previous_amount = fields.Monetary(
        string='Retention Previously Deducted', currency_field='currency_id',
        compute='_compute_ipc_amounts', store=True)
    retention_this_certificate = fields.Monetary(
        string='Retention Deduction This Certificate', currency_field='currency_id',
        compute='_compute_ipc_amounts', store=True)
    advance_recovery_percent = fields.Float(string='Advance Recovery (%)')
    advance_taken = fields.Monetary(string='Advance Taken', currency_field='currency_id')
    advance_repayment_amount = fields.Monetary(currency_field='currency_id', compute='_compute_ipc_amounts', store=True)
    advance_repayment_this_certificate = fields.Monetary(
        string='Advance Repayment This Certificate', currency_field='currency_id',
        compute='_compute_ipc_amounts', store=True)
    vat_7_5_enabled = fields.Boolean(string='Apply 7.5% VAT Voucher Deduction')
    vat_7_5_amount = fields.Monetary(
        string='7.5% VAT Voucher This Certificate', currency_field='currency_id',
        compute='_compute_ipc_amounts', store=True, recursive=True)
    vat_7_5_cumulative_amount = fields.Monetary(
        string='7.5% VAT Voucher Cumulative', currency_field='currency_id',
        compute='_compute_ipc_amounts', store=True, recursive=True)
    penalty_amount = fields.Monetary(string='Penalty', currency_field='currency_id')
    other_deduction = fields.Monetary(string='Other Deduction', currency_field='currency_id')
    net_payable_excl_vat = fields.Monetary(string='Net Payable This Certificate (excl. VAT)',
                                          currency_field='currency_id', compute='_compute_ipc_amounts', store=True,
                                          recursive=True)
    vat_on_work_executed = fields.Monetary(currency_field='currency_id', compute='_compute_ipc_amounts', store=True)
    vat_deduction_amount = fields.Monetary(
        string='Total VAT Already Collected', currency_field='currency_id',
        compute='_compute_ipc_amounts', store=True, recursive=True)
    vat_collected_advance = fields.Monetary(
        string='VAT Collected on Advance', currency_field='currency_id',
        compute='_compute_ipc_amounts', store=True,
        help='Calculated as (previous net payment + cumulative advance repayment) multiplied by the VAT rate, following the IPC workbook.')
    vat_collected_previous_certificates = fields.Monetary(
        string='VAT Collected on Previous Certificates', currency_field='currency_id',
        compute='_compute_ipc_amounts', store=True, recursive=True)
    vat_payable_this_payment = fields.Monetary(
        currency_field='currency_id', compute='_compute_ipc_amounts', store=True, recursive=True)
    wht_amount = fields.Monetary(currency_field='currency_id', compute='_compute_ipc_amounts', store=True)
    wht_percent = fields.Float(string='Withholding Tax (WHT) Rate (%)')
    net_cash_payable = fields.Monetary(currency_field='currency_id', compute='_compute_ipc_amounts', store=True)
    previous_certificate_ids = fields.Many2many(
        'project.payment.certificate', compute='_compute_previous_certificate_ids',
        string='Previous Approved Certificates')
    pull_from_boq = fields.Boolean(compute='_compute_pull_from_boq')
    amount_untaxed = fields.Monetary(compute='_compute_amounts', store=True, currency_field='currency_id')
    vat_percent = fields.Float(string='VAT (%)', default=15.0)
    vat_amount = fields.Monetary(compute='_compute_amounts', store=True, currency_field='currency_id')
    amount_total = fields.Monetary(compute='_compute_amounts', store=True, currency_field='currency_id')
    amount_in_words = fields.Char(compute='_compute_amounts')
    remarks = fields.Text(string='Special Remarks')
    payable_to = fields.Char(
        string='Payable To', compute='_compute_payable_to', inverse='_inverse_payable_to', store=True)
    account_no = fields.Char(string='Account No.')
    branch = fields.Char()
    city = fields.Char()
    prepared_by = fields.Char()
    checked_by = fields.Char(string='Certified By')
    approved_by = fields.Char()
    state = fields.Selection([
        ('draft', 'Draft'), ('prepared', 'Prepared'), ('checked', 'Certified'),
        ('approved', 'Approved'),
    ], default='draft', required=True)
    prepared_by_user_id = fields.Many2one('res.users', readonly=True, copy=False)
    checked_by_user_id = fields.Many2one('res.users', readonly=True, copy=False)
    approved_by_user_id = fields.Many2one('res.users', readonly=True, copy=False)
    approved_role = fields.Selection([
        ('dgm', 'DGM'), ('gm', 'GM'),
    ], string='Approved By Role', readonly=True, copy=False)
    can_prepare = fields.Boolean(compute='_compute_approval_controls')
    can_check = fields.Boolean(compute='_compute_approval_controls')
    can_approve = fields.Boolean(compute='_compute_approval_controls')

    def init(self):
        self.env.cr.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_name = 'project_payment_certificate_line'"
        )
        if not self.env.cr.fetchone():
            return
        # Keep existing advance-request records in their original mode after adding certificate types.
        self.env.cr.execute("""
            UPDATE project_payment_certificate AS certificate
               SET certificate_type = 'advance'
             WHERE certificate.certificate_type = 'interim'
               AND (certificate.subject = 'Request for Advance Payment'
                    OR EXISTS (
                        SELECT 1 FROM project_payment_certificate_line AS line
                         WHERE line.certificate_id = certificate.id
                           AND line.is_advance_line = TRUE
                    ))
        """)
        self.env.cr.execute("""
            UPDATE project_payment_certificate AS certificate
               SET name = (CASE WHEN certificate_type = 'advance' THEN 'ADV/' ELSE 'IPC/' END)
                          || to_char(COALESCE(date, CURRENT_DATE), 'YYYY') || '/'
                          || lpad(id::text, 5, '0')
             WHERE name IS NULL OR name = 'New'
        """)

    @api.depends_context('uid')
    @api.depends('state', 'project_id.user_id', 'company_id.payment_certificate_odm_user_ids',
                 'company_id.payment_certificate_dm_user_ids',
                 'company_id.payment_certificate_dgm_user_ids',
                 'company_id.payment_certificate_gm_user_ids',
                 'company_id.payment_certificate_dgm_limit', 'amount_total')
    def _compute_approval_controls(self):
        for certificate in self:
            certificate.can_prepare = certificate.state == 'draft' and certificate._user_can('prepare')
            certificate.can_check = certificate.state == 'prepared' and certificate._user_can('check')
            certificate.can_approve = certificate.state == 'checked' and certificate._user_can('approve')

    def _is_admin_approver(self):
        return self.env.user.has_group('base.group_system')

    def _user_can(self, stage):
        self.ensure_one()
        if self._is_admin_approver():
            return True
        user = self.env.user
        company = self.company_id
        if stage == 'prepare':
            return (self.project_id.user_id == user
                    or user in company.payment_certificate_odm_user_ids)
        if stage == 'check':
            return (user in company.payment_certificate_dm_user_ids
                    or user in company.payment_certificate_odm_user_ids)
        if stage == 'approve':
            approvers = (company.payment_certificate_dgm_user_ids
                         if self.amount_total <= company.payment_certificate_dgm_limit
                         else company.payment_certificate_gm_user_ids)
            return user in approvers
        return False

    def _transition(self, stage, next_state):
        self.ensure_one()
        expected_state = {'prepare': 'draft', 'check': 'prepared', 'approve': 'checked'}[stage]
        if self.state != expected_state:
            raise UserError(_('This certificate is not at the required approval stage.'))
        if not self._user_can(stage):
            role = {
                'prepare': _('the project manager or a configured ODM'),
                'check': _('a configured department manager or operation division manager'),
                'approve': _('the configured DGM or GM for this approval amount'),
            }[stage]
            raise AccessError(_('Only %s or an administrator can perform this approval.') % role)
        actor_values = {
            'prepare': ('prepared_by_user_id', 'prepared_by'),
            'check': ('checked_by_user_id', 'checked_by'),
            'approve': ('approved_by_user_id', 'approved_by'),
        }
        user_field, name_field = actor_values[stage]
        values = {
            'state': next_state,
            user_field: self.env.user.id,
            name_field: self.env.user.name,
        }
        if stage == 'approve':
            values['approved_role'] = (
                'dgm' if self.amount_total <= self.company_id.payment_certificate_dgm_limit else 'gm')
        return self.write(values)

    def action_prepare(self):
        for certificate in self:
            if certificate.certificate_type == 'interim' and (
                    not certificate.execution_line_ids
                    or not any(line.current_amount > 0 for line in certificate.execution_line_ids)):
                raise UserError(_('Pull the executed BOQ and make sure there is a positive current executed amount before preparing this interim certificate.'))
            stale_lines = certificate.execution_line_ids.filtered(lambda line: line.boq_id and (
                float_compare(line.executed_quantity, line.boq_id.executed_quantity, precision_digits=6)
                or float_compare(line.unit_rate, line.boq_id.unit_rate_etb, precision_digits=2)
                or float_compare(line.executed_amount, line.boq_id.executed_amount_etb,
                                 precision_rounding=(certificate.currency_id or certificate.env.company.currency_id).rounding)))
            if certificate.certificate_type == 'interim' and stale_lines:
                raise UserError(_('BOQ execution or unit rates changed after this certificate was filled. Pull Executed BOQ again before preparing it.'))
            certificate._transition('prepare', 'prepared')
        return True

    def action_check(self):
        for certificate in self:
            certificate._transition('check', 'checked')
        return True

    def action_approve(self):
        for certificate in self:
            certificate._transition('approve', 'approved')
        return True

    @api.model_create_multi
    def create(self, vals_list):
        approval_fields = {
            'state', 'prepared_by', 'checked_by', 'approved_by',
            'prepared_by_user_id', 'checked_by_user_id', 'approved_by_user_id', 'approved_role',
        }
        for vals in vals_list:
            if vals.get('state', 'draft') != 'draft' or any(vals.get(field) for field in approval_fields - {'state'}):
                raise AccessError(_('Payment certificates must be created in Draft and advanced through approvals.'))
            project = self.env['project.project'].browse(vals.get('project_id')).exists()
            if project:
                vals.setdefault('company_id', project.company_id.id)
                vals.setdefault('recipient', project.partner_id.name)
                vals.setdefault('recipient_address', '\n'.join(filter(None, [
                    project.partner_id.street, project.partner_id.street2,
                    project.partner_id.city, project.partner_id.country_id.name,
                ])))
                vals.setdefault('contract_name', project.name)
                vals.setdefault('contract_amount', project.contract_total_incl_vat)
                vals.setdefault('contract_no', project.contract_no)
                vals.setdefault('contract_code', project.contract_code)
                vals.setdefault('contract_base_amount', project.contract_sum)
                vals.setdefault('advance_type', project.contract_advance_type)
                vals.setdefault('advance_percent', project.contract_advance_percent)
                vals.setdefault('advance_fixed_amount', project.contract_advance_fixed_amount)
                vals.setdefault('vat_percent', project.contract_vat_tax_id.amount or 0.0)
                vals.setdefault('wht_percent', project.contract_wht_percent)
                if vals.get('certificate_type', 'interim') == 'interim':
                    vals.setdefault('subject', 'Interim Payment Certificate')
                    vals.setdefault('rebate_percent', project.contract_rebate_percent)
                    vals.setdefault('retention_percent', project.contract_retention_percent)
                    vals.setdefault('advance_recovery_percent', project.contract_advance_recovery_percent)
                    vals.setdefault('advance_taken', project.advance_paid_amount or project.contract_advance_amount)
                else:
                    vals.setdefault('subject', 'Request for Advance Payment')
        records = super().create(vals_list)
        for certificate, vals in zip(records, vals_list):
            if certificate.certificate_type == 'interim' and certificate.project_id:
                # Rebuild from BOQ after creating the record so virtual onchange rows cannot be lost on save.
                certificate.action_pull_executed_boq()
            if certificate.name in (False, 'New'):
                prefix = 'IPC' if certificate.certificate_type == 'interim' else 'ADV'
                certificate.name = '%s/%s/%05d' % (
                    prefix, certificate.date.year if certificate.date else fields.Date.today().year,
                    certificate.id)
        return records

    def write(self, vals):
        if 'state' in vals:
            allowed = {'draft': 'prepared', 'prepared': 'checked', 'checked': 'approved'}
            for certificate in self:
                target = vals['state']
                stage = {'prepared': 'prepare', 'checked': 'check', 'approved': 'approve'}.get(target)
                if allowed.get(certificate.state) != target or not stage:
                    raise AccessError(_('Approval stages must be completed in order.'))
                if not certificate._user_can(stage):
                    raise AccessError(_('You are not assigned to this approval stage.'))
                actor_field = {
                    'prepare': 'prepared_by_user_id', 'check': 'checked_by_user_id',
                    'approve': 'approved_by_user_id',
                }[stage]
                if vals.get(actor_field) != self.env.user.id:
                    raise AccessError(_('Approval records must identify the user performing the action.'))
                name_field = {
                    'prepare': 'prepared_by', 'check': 'checked_by', 'approve': 'approved_by',
                }[stage]
                if vals.get(name_field) != self.env.user.name:
                    raise AccessError(_('The approver name must match the logged-in user.'))
                if stage == 'approve':
                    expected_role = (
                        'dgm' if certificate.amount_total <= certificate.company_id.payment_certificate_dgm_limit
                        else 'gm')
                    if vals.get('approved_role') != expected_role:
                        raise AccessError(_('The approval role does not match the configured approval limit.'))
        elif any(field in vals for field in (
                'prepared_by', 'checked_by', 'approved_by', 'prepared_by_user_id',
                'checked_by_user_id', 'approved_by_user_id', 'approved_role')):
            raise AccessError(_('Approval records can only be set through the approval actions.'))
        result = super().write(vals)
        if 'execution_line_ids' not in vals:
            for certificate in self:
                if (certificate.state == 'draft' and certificate.certificate_type == 'interim'
                    and certificate.project_id and (
                        not certificate.execution_line_ids
                        or any(not line.boq_id or not line.item_no or not line.description
                               for line in certificate.execution_line_ids))):
                    certificate.action_pull_executed_boq()
        return result

    @api.depends('company_id')
    def _compute_payable_to(self):
        for certificate in self:
            certificate.payable_to = certificate.company_id.name or ''

    @api.depends('project_id')
    def _compute_pull_from_boq(self):
        for certificate in self:
            certificate.pull_from_boq = bool(certificate.project_id and certificate.certificate_type == 'interim')

    @api.depends('certificate_type', 'execution_line_ids.executed_quantity', 'execution_line_ids.unit_rate',
                 'execution_line_ids.previous_executed_quantity', 'execution_line_ids.previous_executed_amount',
                 'execution_line_ids.executed_amount', 'execution_line_ids.current_amount',
                 'vat_percent', 'rebate_percent', 'retention_percent', 'advance_recovery_percent',
                 'wht_percent',
                 'advance_taken', 'penalty_amount', 'other_deduction', 'vat_7_5_enabled', 'project_id',
                 'project_id.contract_rebate_percent', 'project_id.contract_retention_percent',
                 'project_id.contract_advance_percent', 'project_id.contract_advance_amount',
                 'project_id.contract_advance_recovery_percent',
                 'project_id.tender_boq_ids.executed_quantity',
                 'project_id.tender_boq_ids.executed_amount_etb', 'project_id.contract_advance_type',
                 'project_id.contract_advance_fixed_amount', 'project_id.contract_advance_percent',
                 'state', 'project_id.payment_certificate_ids.state',
                 'date', 'project_id.payment_certificate_ids.date',
                 'project_id.payment_certificate_ids.certificate_type',
                 'project_id.payment_certificate_ids.net_payable_excl_vat',
                 'project_id.payment_certificate_ids.penalty_amount',
                 'project_id.payment_certificate_ids.other_deduction',
                 'project_id.payment_certificate_ids.retention_amount',
                 'project_id.payment_certificate_ids.advance_repayment_amount',
                 'project_id.payment_certificate_ids.vat_payable_this_payment',
                 'project_id.payment_certificate_ids.vat_7_5_amount',
                 'project_id.payment_certificate_ids.executed_to_date',
                 'project_id.payment_certificate_ids.execution_line_ids.executed_amount',
                 'project_id.payment_certificate_ids.execution_line_ids.boq_id')
    def _compute_ipc_amounts(self):
        for certificate in self:
            currency = certificate.currency_id or certificate.env.company.currency_id
            if certificate.certificate_type != 'interim':
                certificate.executed_to_date = 0.0
                certificate.current_executed_amount = 0.0
                certificate.previous_executed_amount = 0.0
                certificate.previous_payment_amount = 0.0
                certificate.rebate_amount = 0.0
                certificate.retention_amount = 0.0
                certificate.retention_previous_amount = 0.0
                certificate.retention_this_certificate = 0.0
                certificate.advance_repayment_amount = 0.0
                certificate.advance_repayment_this_certificate = 0.0
                certificate.vat_7_5_amount = 0.0
                certificate.vat_7_5_cumulative_amount = 0.0
                certificate.net_payable_excl_vat = 0.0
                certificate.vat_on_work_executed = 0.0
                certificate.vat_deduction_amount = 0.0
                certificate.vat_collected_advance = 0.0
                certificate.vat_collected_previous_certificates = 0.0
                certificate.vat_payable_this_payment = 0.0
                certificate.wht_amount = 0.0
                certificate.net_cash_payable = 0.0
                continue
            previous = certificate._previous_ipc_certificates()
            certificate.executed_to_date = currency.round(sum(certificate.execution_line_ids.mapped('executed_amount')))
            # These totals are the period movement per BOQ item. Cumulative BOQ
            # amounts remain available separately in executed_to_date.
            certificate.previous_executed_amount = currency.round(sum(
                certificate.execution_line_ids.mapped('previous_executed_amount')))
            certificate.current_executed_amount = currency.round(sum(
                certificate.execution_line_ids.mapped('current_amount')))
            certificate.previous_payment_amount = currency.round(sum(previous.mapped('net_payable_excl_vat')))
            prior_retention = max(previous.mapped('retention_amount'), default=0.0)
            rebate_pct = certificate.rebate_percent
            retention_pct = certificate.retention_percent
            recovery_pct = certificate.advance_recovery_percent
            gross = certificate.executed_to_date
            certificate.rebate_amount = currency.round(gross * rebate_pct / 100.0)
            after_rebate = gross - certificate.rebate_amount
            certificate.retention_amount = currency.round(after_rebate * retention_pct / 100.0)
            certificate.retention_previous_amount = prior_retention
            certificate.retention_this_certificate = currency.round(
                certificate.retention_amount - prior_retention)
            approved_advances = certificate.project_id.payment_certificate_ids.filtered(
                lambda cert: cert.certificate_type == 'advance' and cert.state == 'approved')
            actual_advance_paid = sum(approved_advances.mapped('line_ids.amount'))
            advance_taken = actual_advance_paid or certificate.advance_taken
            prior_penalty = sum(previous.mapped('penalty_amount'))
            prior_other = sum(previous.mapped('other_deduction'))
            prior_recovery = min(
                max(previous.mapped('advance_repayment_amount'), default=0.0),
                advance_taken,
            )
            remaining_advance = max(advance_taken - prior_recovery, 0.0)
            repayment_this_certificate = min(
                certificate.current_executed_amount * recovery_pct / 100.0,
                remaining_advance,
            )
            certificate.advance_repayment_this_certificate = currency.round(repayment_this_certificate)
            recovery = currency.round(prior_recovery + repayment_this_certificate)
            certificate.advance_repayment_amount = recovery
            prior_voucher = sum(previous.mapped('vat_7_5_amount'))
            prior_execution_eligible = max(certificate.previous_executed_amount - advance_taken, 0.0)
            advance_offset_left = max(advance_taken - certificate.previous_executed_amount, 0.0)
            current_execution_eligible = max(
                certificate.current_executed_amount - advance_offset_left, 0.0)
            cumulative_voucher_target = currency.round(prior_execution_eligible * 0.075) + currency.round(
                current_execution_eligible * 0.075)
            certificate.vat_7_5_amount = (
                max(cumulative_voucher_target - prior_voucher, 0.0)
                if certificate.vat_7_5_enabled else 0.0)
            certificate.vat_7_5_cumulative_amount = currency.round(
                prior_voucher + certificate.vat_7_5_amount)
            cumulative_net_due = (
                after_rebate - certificate.retention_amount - recovery
                - prior_penalty - prior_other - certificate.penalty_amount - certificate.other_deduction
                - certificate.vat_7_5_cumulative_amount)
            certificate.net_payable_excl_vat = currency.round(
                cumulative_net_due - certificate.previous_payment_amount)
            vat_rate = certificate.vat_percent / 100.0
            # VAT is calculated on cumulative executed work, before rebate and advance
            # recovery. Subtract the advance VAT and prior approved IPC VAT in sequence.
            vat_work = currency.round(certificate.executed_to_date * vat_rate)
            # The advance VAT is collected once; VAT from prior IPCs is tracked
            # separately below, following the supplied PC1/PC2/PC3 workbook.
            advance_vat_collected = currency.round(advance_taken * vat_rate)
            prior_vat = currency.round(sum(previous.mapped('vat_payable_this_payment')))
            certificate.vat_on_work_executed = vat_work
            certificate.vat_collected_advance = advance_vat_collected
            certificate.vat_collected_previous_certificates = prior_vat
            certificate.vat_deduction_amount = currency.round(advance_vat_collected + prior_vat)
            certificate.vat_payable_this_payment = currency.round(vat_work - certificate.vat_deduction_amount)
            certificate.wht_amount = currency.round(
                certificate.current_executed_amount * certificate.wht_percent / 100.0)
            certificate.net_cash_payable = currency.round(
                certificate.net_payable_excl_vat + certificate.vat_payable_this_payment - certificate.wht_amount)

    def _previous_ipc_certificates(self):
        self.ensure_one()
        if not self.project_id:
            return self.browse()
        current_id = self._origin.id
        return self.project_id.payment_certificate_ids.filtered(
            lambda cert: cert.id != current_id and cert.certificate_type == 'interim'
            and cert.state == 'approved' and (
                cert.date < self.date or (cert.date == self.date and (not current_id or cert.id < current_id))))

    @api.depends('project_id.payment_certificate_ids.state', 'project_id.payment_certificate_ids.date',
                 'project_id.payment_certificate_ids.certificate_type', 'date', 'state')
    def _compute_previous_certificate_ids(self):
        for certificate in self:
            certificate.previous_certificate_ids = certificate._previous_ipc_certificates()

    def action_pull_executed_boq(self):
        for certificate in self:
            if not certificate.project_id or certificate.certificate_type != 'interim':
                continue
            if certificate.state != 'draft':
                raise UserError(_('Executed BOQ can only be refreshed on a draft certificate.'))
            previous = certificate._previous_ipc_certificates()
            previous_by_boq = {}
            previous_by_item = {}
            previous_amount_by_boq = {}
            previous_amount_by_item = {}
            for old_line in previous.mapped('execution_line_ids'):
                if old_line.boq_id:
                    previous_by_boq[old_line.boq_id.id] = max(
                        previous_by_boq.get(old_line.boq_id.id, 0.0), old_line.executed_quantity)
                    previous_amount_by_boq[old_line.boq_id.id] = max(
                        previous_amount_by_boq.get(old_line.boq_id.id, 0.0), old_line.executed_amount)
                item_key = (old_line.item_no or '').strip()
                if item_key:
                    previous_by_item[item_key] = max(
                        previous_by_item.get(item_key, 0.0), old_line.executed_quantity)
                    previous_amount_by_item[item_key] = max(
                        previous_amount_by_item.get(item_key, 0.0), old_line.executed_amount)
            values = [(5, 0, 0)]
            for boq in certificate.project_id.tender_boq_ids.sorted(lambda b: (b.sequence, b.id)):
                item_key = (boq.item_no or '').strip()
                values.append((0, 0, {
                    'boq_id': boq.id, 'item_no': boq.item_no, 'description': boq.name,
                    'uom': boq.executed_uom or boq.uom,
                    'previous_executed_quantity': previous_by_boq.get(
                        boq.id, previous_by_item.get(item_key, 0.0)),
                    'executed_quantity': boq.executed_quantity, 'unit_rate': boq.unit_rate_etb,
                    'previous_executed_amount': previous_amount_by_boq.get(
                        boq.id, previous_amount_by_item.get(item_key, 0.0)),
                    'executed_amount': boq.executed_amount_etb,
                }))
            certificate.execution_line_ids = values

    @api.onchange('certificate_type')
    def _onchange_certificate_type(self):
        for certificate in self:
            if certificate.certificate_type == 'advance':
                certificate.subject = 'Request for Advance Payment'
                certificate._sync_advance_line()
            elif certificate.project_id:
                certificate.subject = 'Interim Payment Certificate'

    def _inverse_payable_to(self):
        # Keep the company name as the default while allowing manual edits.
        pass

    @api.onchange('company_id')
    def _onchange_company_id(self):
        for certificate in self:
            if certificate.company_id:
                if certificate.bank_journal_id.company_id != certificate.company_id:
                    certificate.bank_journal_id = False

    @api.onchange('bank_journal_id')
    def _onchange_bank_journal_id(self):
        for certificate in self:
            journal = certificate.bank_journal_id
            if journal:
                certificate.account_no = journal.bank_account_id.acc_number or ''
                certificate.branch = journal.bank_name or journal.name
                certificate.city = journal.bank_account_id.city or ''

    @api.onchange('project_id')
    def _onchange_project_id(self):
        for certificate in self:
            project = certificate.project_id
            if not project:
                continue
            certificate.company_id = project.company_id
            if certificate.bank_journal_id.company_id != project.company_id:
                certificate.bank_journal_id = False
            certificate.recipient = project.partner_id.name
            certificate.recipient_address = '\n'.join(filter(None, [
                project.partner_id.street, project.partner_id.street2,
                project.partner_id.city, project.partner_id.country_id.name,
            ]))
            certificate.contract_name = project.name
            certificate.contract_amount = project.contract_total_incl_vat
            certificate.contract_no = project.contract_no
            certificate.contract_code = project.contract_code
            certificate.contract_base_amount = project.contract_sum
            certificate.advance_type = project.contract_advance_type
            certificate.advance_percent = project.contract_advance_percent
            certificate.advance_fixed_amount = project.contract_advance_fixed_amount
            certificate.vat_percent = project.contract_vat_tax_id.amount or 0.0
            certificate.wht_percent = project.contract_wht_percent
            if certificate.certificate_type == 'advance':
                certificate.subject = 'Request for Advance Payment'
                certificate._sync_advance_line()
            else:
                certificate.subject = 'Interim Payment Certificate'
                certificate.rebate_percent = project.contract_rebate_percent
                certificate.retention_percent = project.contract_retention_percent
                certificate.advance_recovery_percent = project.contract_advance_recovery_percent
                certificate.advance_taken = project.advance_paid_amount or project.contract_advance_amount
                certificate.action_pull_executed_boq()

    @api.depends('advance_type', 'advance_percent', 'advance_fixed_amount',
                 'contract_base_amount', 'currency_id')
    def _compute_advance_amount(self):
        for certificate in self:
            currency = certificate.currency_id or certificate.env.company.currency_id
            if certificate.advance_type == 'fixed':
                certificate.advance_amount = certificate.advance_fixed_amount
            else:
                certificate.advance_amount = currency.round(
                    certificate.contract_base_amount * certificate.advance_percent / 100.0)

    @api.onchange('advance_type', 'advance_percent', 'advance_fixed_amount')
    def _onchange_advance_terms(self):
        self._sync_advance_line()

    def _sync_advance_line(self):
        for certificate in self:
            if not certificate.project_id or certificate.certificate_type != 'advance':
                continue
            auto_line = certificate.line_ids.filtered('is_advance_line')[:1]
            if auto_line:
                auto_line.unit_price = certificate.advance_amount
                auto_line.description = 'Advance payment for %s' % certificate.project_id.name
            elif certificate.advance_amount:
                certificate.line_ids = [(0, 0, {
                    'item_no': '1',
                    'description': 'Advance payment for %s' % certificate.project_id.name,
                    'quantity': 1.0,
                    'unit_price': certificate.advance_amount,
                    'is_advance_line': True,
                })]

    @api.depends('line_ids.amount', 'vat_percent', 'currency_id', 'certificate_type',
                 'net_payable_excl_vat', 'vat_payable_this_payment', 'net_cash_payable')
    def _compute_amounts(self):
        for certificate in self:
            currency = certificate.currency_id or certificate.env.company.currency_id
            if certificate.certificate_type == 'interim':
                certificate.amount_untaxed = certificate.net_payable_excl_vat
                certificate.vat_amount = certificate.vat_payable_this_payment
                certificate.amount_total = certificate.net_cash_payable
            else:
                certificate.amount_untaxed = sum(certificate.line_ids.mapped('amount'))
                certificate.vat_amount = currency.round(
                    certificate.amount_untaxed * certificate.vat_percent / 100.0)
                certificate.amount_total = certificate.amount_untaxed + certificate.vat_amount
            certificate.amount_in_words = currency.amount_to_text(certificate.amount_total)

    def action_print_certificate(self):
        return self.env.ref('project_boq_bom.action_report_payment_certificate').report_action(self)

    def action_export_ipc_excel(self):
        self.ensure_one()
        if self.certificate_type != 'interim':
            raise UserError(_('The IPC Excel template is only available for interim certificates.'))
        template_path = Path(__file__).resolve().parent.parent / 'static' / 'interim_payment_certificate_template.xlsx'
        if not template_path.exists():
            raise UserError(_('The interim payment certificate Excel template is missing.'))
        workbook = load_workbook(io.BytesIO(template_path.read_bytes()))
        sheet = workbook.active
        project = self.project_id
        partner = project.partner_id

        def set_value(ref, value):
            sheet[ref] = value if value is not None else ''

        # Remove the unused order rows in the source workbook and write calculated values directly.
        for row_no in range(18, 26):
            set_value('F%s' % row_no, '')
            set_value('G%s' % row_no, '')
        excel_date = fields.Date.to_date(self.date or fields.Date.context_today(self))
        set_value('C13', self.name or '')
        set_value('C14', self.contract_no or '')
        set_value('C15', self.contract_code or '')
        set_value('G12', excel_date)
        set_value('G13', self.reference or '')
        set_value('A17', 'Project: %s' % (project.name or ''))
        set_value('A20', 'Location: %s' % (partner.city or ''))
        set_value('A23', 'Investor: %s' % (self.recipient or partner.name or ''))
        set_value('G17', project.contract_amount_main or 0.0)
        set_value('G27', project.contract_amount_supplementary or 0.0)
        set_value('G30', self.contract_base_amount or 0.0)
        set_value('G36', 'Prior: %s' % (self.previous_executed_amount or 0.0))
        set_value('G37', self.executed_to_date or 0.0)
        set_value('C41', self.advance_taken or 0.0)
        previous_ipcs = self._previous_ipc_certificates().sorted(lambda cert: (cert.date, cert.id))

        def payment_label(index):
            number = index + 1
            suffix = 'th' if 10 <= number % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(number % 10, 'th')
            return '%s%s Payment' % (number, suffix)

        # The payment-effects section lists each prior IPC's executed amount;
        # previous net cash remains separately shown in the deductions section.
        set_value('C43', '')
        for index, row_no in enumerate(range(44, 48)):
            prior_certificate = previous_ipcs[index] if index < len(previous_ipcs) else False
            set_value('B%s' % row_no, payment_label(index) if prior_certificate else '')
            set_value('C%s' % row_no,
                      prior_certificate.current_executed_amount if prior_certificate else '')
        set_value('C53', self.executed_to_date or 0.0)
        set_value('C54', self.vat_on_work_executed or 0.0)
        set_value('G41', self.previous_payment_amount or 0.0)
        set_value('G43', self.rebate_amount or 0.0)
        set_value('F42', 'Retention This Certificate')
        set_value('G42', self.retention_this_certificate or 0.0)
        set_value('F45', 'Retention (Cumulative)')
        set_value('G45', self.retention_amount or 0.0)
        cumulative_extra_deductions = self.penalty_amount + self.other_deduction
        for old_cert in self._previous_ipc_certificates():
            cumulative_extra_deductions += old_cert.penalty_amount + old_cert.other_deduction
        set_value('F47', 'Penalty / Other Deductions')
        set_value('G47', cumulative_extra_deductions)
        set_value('G49', self.advance_repayment_amount or 0.0)
        set_value('F51', '7.5%% VAT Voucher (%s)' % ('Applied' if self.vat_7_5_enabled else 'Not Applied'))
        set_value('G51', self.vat_7_5_cumulative_amount or 0.0)
        total_deductions = (self.previous_payment_amount + self.rebate_amount
                            + self.retention_amount + cumulative_extra_deductions
                            + self.advance_repayment_amount + self.vat_7_5_cumulative_amount)
        set_value('G53', total_deductions)
        set_value('G55', self.net_payable_excl_vat or 0.0)
        set_value('G57', self.vat_payable_this_payment or 0.0)
        set_value('G59', (self.net_payable_excl_vat or 0.0)
                  + (self.vat_payable_this_payment or 0.0))
        set_value('G61', self.wht_amount or 0.0)
        set_value('F61', 'Withhold (%.2f%% of current executed amount)' % (self.wht_percent or 0.0))
        set_value('G63', self.net_cash_payable or 0.0)
        set_value('C56', self.vat_collected_advance or 0.0)
        for index, row_no in enumerate(range(57, 62)):
            prior_certificate = previous_ipcs[index] if index < len(previous_ipcs) else False
            set_value('B%s' % row_no, payment_label(index) if prior_certificate else '')
            set_value('C%s' % row_no,
                      prior_certificate.vat_payable_this_payment if prior_certificate else '')
        set_value('C62', self.vat_deduction_amount or 0.0)
        set_value('C65', self.vat_payable_this_payment or 0.0)
        workbook.calculation.fullCalcOnLoad = True
        workbook.calculation.forceFullCalc = True
        workbook.calculation.calcMode = 'auto'
        output_buffer = io.BytesIO()
        workbook.save(output_buffer)
        filename = 'Interim Payment Certificate %s.xlsx' % (self.name or self.id)
        attachment = self.env['ir.attachment'].create({
            'name': filename, 'type': 'binary', 'raw': output_buffer.getvalue(),
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'res_model': self._name, 'res_id': self.id,
        })
        return {'type': 'ir.actions.act_url', 'url': '/web/content/%s?download=true' % attachment.id,
                'target': 'download'}

    def action_export_excel(self):
        self.ensure_one()
        template_path = Path(__file__).resolve().parent.parent / 'static' / 'payment_certificate_template.xlsx'
        if not template_path.exists():
            from odoo.exceptions import UserError
            raise UserError('The payment certificate Excel template is missing.')

        source = template_path.read_bytes()
        input_buffer = io.BytesIO(source)
        output_buffer = io.BytesIO()
        namespace = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        ns = {'m': namespace}
        ET.register_namespace('', namespace)
        ET.register_namespace('r', 'http://schemas.openxmlformats.org/officeDocument/2006/relationships')
        ET.register_namespace('mc', 'http://schemas.openxmlformats.org/markup-compatibility/2006')
        ET.register_namespace('x14ac', 'http://schemas.microsoft.com/office/spreadsheetml/2009/9/ac')
        ET.register_namespace('x15', 'http://schemas.microsoft.com/office/spreadsheetml/2010/11/main')
        ET.register_namespace('x15ac', 'http://schemas.microsoft.com/office/spreadsheetml/2010/11/ac')
        with zipfile.ZipFile(input_buffer, 'r') as source_zip:
            with zipfile.ZipFile(output_buffer, 'w', zipfile.ZIP_DEFLATED) as output_zip:
                for item in source_zip.infolist():
                    if item.filename == 'xl/calcChain.xml':
                        continue
                    content = source_zip.read(item.filename)
                    if item.filename == 'xl/worksheets/sheet1.xml':
                        root = ET.fromstring(content)
                        sheet_data = root.find('m:sheetData', ns)
                        cells = {
                            cell.attrib['r']: cell
                            for cell in root.findall('.//m:sheetData/m:row/m:c', ns)
                        }

                        def set_cell(reference, value, formula=None, cached_value=None):
                            cell = cells.get(reference)
                            if cell is None:
                                row_number = ''.join(ch for ch in reference if ch.isdigit())
                                row = sheet_data.find("m:row[@r='%s']" % row_number, ns)
                                if row is None:
                                    row = ET.SubElement(sheet_data, '{%s}row' % namespace,
                                                        {'r': row_number})
                                cell = ET.SubElement(row, '{%s}c' % namespace, {'r': reference})
                                cells[reference] = cell
                            for child in list(cell):
                                cell.remove(child)
                            cell.attrib.pop('t', None)
                            if formula:
                                ET.SubElement(cell, '{%s}f' % namespace).text = formula
                                ET.SubElement(cell, '{%s}v' % namespace).text = str(cached_value or 0.0)
                            elif value is None or value == '':
                                ET.SubElement(cell, '{%s}v' % namespace)
                            elif isinstance(value, (int, float)):
                                ET.SubElement(cell, '{%s}v' % namespace).text = str(value)
                            else:
                                cell.set('t', 'inlineStr')
                                inline = ET.SubElement(cell, '{%s}is' % namespace)
                                text = ET.SubElement(inline, '{%s}t' % namespace)
                                text.set('{http://www.w3.org/XML/1998/namespace}space', 'preserve')
                                text.text = str(value)

                        project = self.project_id
                        partner = project.partner_id
                        lines = self.line_ids
                        if len(lines) <= 2:
                            excel_lines = [{
                                'item_no': line.item_no or str(index + 1),
                                'description': line.description or '',
                                'uom': line.uom or '',
                                'quantity': line.quantity or 0.0,
                                'unit_price': line.unit_price or 0.0,
                                'amount': line.amount or 0.0,
                            } for index, line in enumerate(lines)]
                        else:
                            remaining_amount = sum(lines[1:].mapped('amount'))
                            excel_lines = [{
                                'item_no': lines[0].item_no or '1',
                                'description': lines[0].description or '',
                                'uom': lines[0].uom or '',
                                'quantity': lines[0].quantity or 0.0,
                                'unit_price': lines[0].unit_price or 0.0,
                                'amount': lines[0].amount or 0.0,
                            }, {
                                'item_no': '2',
                                'description': 'Additional certified items (%s lines)' % (len(lines) - 1),
                                'uom': '',
                                'quantity': 1.0,
                                'unit_price': remaining_amount,
                                'amount': remaining_amount,
                            }]
                        for row_number in (18, 19):
                            line_index = row_number - 18
                            line = excel_lines[line_index] if line_index < len(excel_lines) else None
                            if line:
                                set_cell('A%s' % row_number, line['item_no'])
                                set_cell('B%s' % row_number, line['description'])
                                set_cell('C%s' % row_number, line['uom'])
                                set_cell('D%s' % row_number, line['quantity'])
                                set_cell('E%s' % row_number, line['unit_price'])
                                set_cell('F%s' % row_number, line['amount'])
                            else:
                                for column in 'ABCDEF':
                                    set_cell('%s%s' % (column, row_number), None)

                        excel_date = self.date or fields.Date.context_today(self)
                        if not isinstance(excel_date, date):
                            excel_date = fields.Date.to_date(excel_date)
                        date_serial = (excel_date - date(1899, 12, 30)).days
                        vat_text = 'VAT (%s%%)' % (self.vat_percent or 0.0)
                        set_cell('F7', date_serial)
                        set_cell('F8', self.reference or '')
                        set_cell('B8', self.recipient or partner.name or '')
                        set_cell('B9', partner.city or '')
                        set_cell('B10', partner.country_id.name or '')
                        set_cell('B11', 'Contract Name: %s' % (self.contract_name or project.name or ''))
                        set_cell('B12', 'Contract No: %s' % (self.contract_no or ''))
                        set_cell('B13', 'Contract Code: %s' % (self.contract_code or ''))
                        set_cell('A15', 'Subject:  %s' % (self.subject or 'Payment Certificate'))
                        set_cell('A20', 'Total')
                        set_cell('F20', None, 'SUM(F18:F19)', self.amount_untaxed)
                        set_cell('A21', vat_text)
                        set_cell('F21', None, 'F20*%s/100' % (self.vat_percent or 0.0), self.vat_amount)
                        set_cell('A22', 'Grand Total')
                        set_cell('F22', None, 'F20+F21', self.amount_total)
                        set_cell('A24', 'Amount In Words: (%s)' % (self.amount_in_words or ''))
                        set_cell('B26', self.remarks or '')
                        set_cell('B27', self.payable_to or '')
                        set_cell('B28', self.account_no or '')
                        set_cell('B29', self.branch or '')
                        set_cell('B30', self.city or '')
                        set_cell('E26', self.prepared_by or '')
                        set_cell('E29', self.checked_by or '')
                        set_cell('E32', self.approved_by or '')
                        sheet_pr = root.find('m:sheetPr', ns)
                        if sheet_pr is None:
                            sheet_pr = ET.Element('{%s}sheetPr' % namespace)
                            root.insert(0, sheet_pr)
                        setup_pr = sheet_pr.find('m:pageSetUpPr', ns)
                        if setup_pr is None:
                            setup_pr = ET.SubElement(sheet_pr, '{%s}pageSetUpPr' % namespace)
                        setup_pr.set('fitToPage', '1')
                        page_margins = root.find('m:pageMargins', ns)
                        print_options = root.find('m:printOptions', ns)
                        if print_options is None:
                            print_options = ET.Element('{%s}printOptions' % namespace,
                                                        {'horizontalCentered': '1'})
                            insert_at = list(root).index(page_margins) if page_margins is not None else len(root)
                            root.insert(insert_at, print_options)
                        page_setup = root.find('m:pageSetup', ns)
                        if page_setup is None:
                            page_setup = ET.Element('{%s}pageSetup' % namespace)
                            insert_at = list(root).index(page_margins) + 1 if page_margins is not None else len(root)
                            root.insert(insert_at, page_setup)
                        page_setup.attrib.update({
                            'paperSize': '9', 'orientation': 'portrait',
                            'fitToWidth': '1', 'fitToHeight': '1',
                        })
                        content = ET.tostring(root, encoding='utf-8', xml_declaration=True)
                    elif item.filename == 'xl/workbook.xml':
                        root = ET.fromstring(content)
                        defined_names = root.find('m:definedNames', ns)
                        if defined_names is None:
                            defined_names = ET.Element('{%s}definedNames' % namespace)
                            calc_pr = root.find('m:calcPr', ns)
                            root.insert(list(root).index(calc_pr), defined_names)
                        for name in list(defined_names):
                            if name.get('name') == '_xlnm.Print_Area' and name.get('localSheetId') == '0':
                                defined_names.remove(name)
                        print_area = ET.SubElement(defined_names, '{%s}definedName' % namespace, {
                            'name': '_xlnm.Print_Area', 'localSheetId': '0'})
                        print_area.text = "'Sheet1'!$A$1:$F$34"
                        calc = root.find('m:calcPr', ns)
                        if calc is None:
                            calc = ET.SubElement(root, '{%s}calcPr' % namespace)
                        calc.set('calcMode', 'auto')
                        calc.set('fullCalcOnLoad', '1')
                        calc.set('forceFullCalc', '1')
                        content = ET.tostring(root, encoding='utf-8', xml_declaration=True)
                    elif item.filename == 'xl/_rels/workbook.xml.rels':
                        rel_ns = 'http://schemas.openxmlformats.org/package/2006/relationships'
                        root = ET.fromstring(content)
                        for relation in list(root):
                            if relation.get('Type', '').endswith('/calcChain'):
                                root.remove(relation)
                        content = ET.tostring(root, encoding='utf-8', xml_declaration=True)
                    elif item.filename == '[Content_Types].xml':
                        content_ns = 'http://schemas.openxmlformats.org/package/2006/content-types'
                        root = ET.fromstring(content)
                        for override in list(root):
                            if override.get('PartName') == '/xl/calcChain.xml':
                                root.remove(override)
                        content = ET.tostring(root, encoding='utf-8', xml_declaration=True)
                    output_zip.writestr(item, content)

        filename = 'Advance Request.xlsx'
        attachment = self.env['ir.attachment'].create({
            'name': filename,
            'type': 'binary',
            'raw': output_buffer.getvalue(),
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'res_model': self._name,
            'res_id': self.id,
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'download',
        }


class ProjectPaymentCertificateLine(models.Model):
    _name = 'project.payment.certificate.line'
    _description = 'Project Payment Certificate Line'
    _order = 'sequence, id'

    certificate_id = fields.Many2one('project.payment.certificate', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    is_advance_line = fields.Boolean(default=False)
    item_no = fields.Char(string='Item No.')
    description = fields.Text(required=True)
    uom = fields.Char(string='Unit')
    quantity = fields.Float(default=1.0)
    unit_price = fields.Monetary(currency_field='currency_id')
    amount = fields.Monetary(compute='_compute_amount', store=True, currency_field='currency_id')
    currency_id = fields.Many2one(related='certificate_id.currency_id', store=True, readonly=True)

    @api.depends('quantity', 'unit_price', 'currency_id')
    def _compute_amount(self):
        for line in self:
            currency = line.currency_id or line.env.company.currency_id
            line.amount = currency.round(line.quantity * line.unit_price)


class ProjectPaymentCertificateExecutionLine(models.Model):
    _name = 'project.payment.certificate.execution.line'
    _description = 'Payment Certificate Executed BOQ Line'
    _order = 'sequence, id'

    certificate_id = fields.Many2one(
        'project.payment.certificate', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    boq_id = fields.Many2one('project.tender.boq', string='BOQ Item', readonly=True, ondelete='restrict')
    item_no = fields.Char(string='Item No.', readonly=True)
    description = fields.Text(readonly=True)
    uom = fields.Char(string='Unit', readonly=True)
    previous_executed_quantity = fields.Float(string='Previous Certified Qty', readonly=True)
    executed_quantity = fields.Float(string='Cumulative Executed Qty', readonly=True)
    current_quantity = fields.Float(
        string='Current Certificate Qty', compute='_compute_current_quantity', store=True)
    unit_rate = fields.Monetary(string='Unit Rate', currency_field='currency_id', readonly=True)
    previous_executed_amount = fields.Monetary(
        string='Previous Executed Amount', currency_field='currency_id', readonly=True,
        help='Cumulative amount already certified for this BOQ item.')
    executed_amount = fields.Monetary(
        string='Cumulative Executed Amount', currency_field='currency_id',
        readonly=True, help='Value copied from the editable executed amount on the project BOQ line.')
    current_amount = fields.Monetary(
        string='Current Certified Amount', currency_field='currency_id',
        compute='_compute_current_amount', store=True)
    currency_id = fields.Many2one(related='certificate_id.currency_id', store=True, readonly=True)

    @api.depends('previous_executed_quantity', 'executed_quantity')
    def _compute_current_quantity(self):
        for line in self:
            line.current_quantity = max(line.executed_quantity - line.previous_executed_quantity, 0.0)

    @api.depends('executed_amount', 'previous_executed_amount', 'currency_id')
    def _compute_current_amount(self):
        for line in self:
            currency = line.currency_id or line.env.company.currency_id
            line.current_amount = currency.round(line.executed_amount - line.previous_executed_amount)

