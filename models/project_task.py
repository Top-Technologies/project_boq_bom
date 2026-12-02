from odoo import api, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError


class ProjectTask(models.Model):
    _inherit = 'project.task'

    boq_id = fields.Many2one(
        'project.tender.boq', string='BOQ Item',
        domain="[('project_id', '=', project_id)]",
        help='Optional BOQ item this task or sub-task belongs to.')
    planned_start_date = fields.Date(string='Start Date')
    planned_end_date = fields.Date(string='End Date')
    delayed_reason = fields.Selection([
        ('client', 'Client'),
        ('weather', 'Weather'),
        ('materials', 'Materials'),
        ('design', 'Design'),
        ('crew', 'Crew'),
        ('other', 'Other'),
    ], string='Delayed Reason', copy=False)
    delayed_reason_description = fields.Char(string='Other Delay Description', copy=False)
    wbs_baseline_state = fields.Selection([
        ('draft', 'Draft'),
        ('odm_review', 'Pending ODM Approval'),
        ('dm_authorization', 'Pending DM Authorization'),
        ('authorized', 'Authorized'),
    ], string='WBS Baseline Status', default='draft', copy=False, tracking=True, readonly=True)
    wbs_odm_approved_by = fields.Many2one('res.users', string='ODM Approved By', readonly=True, copy=False)
    wbs_dm_authorized_by = fields.Many2one('res.users', string='DM Authorized By', readonly=True, copy=False)

    @api.constrains('planned_start_date', 'planned_end_date')
    def _check_planned_dates(self):
        for task in self:
            if task.planned_start_date and task.planned_end_date and task.planned_end_date < task.planned_start_date:
                raise ValidationError(_('The task end date must be on or after its start date.'))


class MailActivity(models.Model):
    _inherit = 'mail.activity'

    def action_feedback(self, feedback=False, attachment_ids=None):
        odm_type = self.env.ref('project_boq_bom.mail_activity_type_wbs_odm_approval')
        dm_type = self.env.ref('project_boq_bom.mail_activity_type_wbs_dm_authorization')
        takeoff_type = self.env.ref('project_boq_bom.mail_activity_type_takeoff_dm_approval')
        approval_activities = self.filtered(
            lambda activity: activity.activity_type_id in (odm_type, dm_type, takeoff_type))
        data = [(activity.res_model, activity.res_id, activity.user_id.id,
                 'odm' if activity.activity_type_id == odm_type else
                 'takeoff_dm' if activity.activity_type_id == takeoff_type else 'dm')
                for activity in approval_activities]
        for _, _, assigned_user_id, _ in data:
            if not self.env.user.has_group('base.group_system') and assigned_user_id != self.env.user.id:
                raise AccessError(_('Only the assigned approver or a Settings administrator can complete this approval activity.'))
        result = super().action_feedback(feedback=feedback, attachment_ids=attachment_ids)
        processed = set()
        for res_model, res_id, _, stage in data:
            key = (res_model, res_id, stage)
            if key in processed:
                continue
            processed.add(key)
            if stage == 'takeoff_dm':
                if res_model != 'project.takeoff.sheet':
                    raise UserError(_('Take-off approval activities must be attached to a take-off sheet.'))
                sheet = self.env['project.takeoff.sheet'].sudo().browse(res_id).exists()
                if sheet:
                    sheet.action_approve()
                continue
            if res_model != 'project.project':
                raise UserError(_('WBS approval activities must be attached to a project.'))
            project = self.env['project.project'].sudo().browse(res_id).exists()
            if project:
                project._complete_wbs_baseline_activity(stage, self.env.user)
        return result
