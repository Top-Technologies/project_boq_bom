from odoo import Command, api, fields, models
from odoo.exceptions import UserError, ValidationError


class ProjectBoqDesign(models.TransientModel):
    """Two-way design helper.

    * boq_to_summary : only the BOQ was received -> build the Summary (bills).
    * summary_to_boq : only the Summary was received -> design the BOQ items.
    """
    _name = 'project.boq.design'
    _description = 'Design Summary from BOQ / BOQ from Summary'

    project_id = fields.Many2one('project.project', string='Project', required=True)
    mode = fields.Selection([
        ('boq_to_summary', 'Generate Summary from BOQ'),
        ('summary_to_boq', 'Design BOQ from Summary'),
    ], required=True)

    # --- BOQ -> Summary
    boq_count = fields.Integer(string='BOQ Items', compute='_compute_counts')
    unassigned_count = fields.Integer(string='Items Without Summary', compute='_compute_counts')
    regroup_all = fields.Boolean(
        string='Re-assign All Items',
        help='Also move BOQ items that already have a summary, grouping every item by the '
             'first part of its item number (e.g. 2.3 -> Bill 2).')

    # --- Summary -> BOQ
    use_summary_name = fields.Boolean(
        string='Use Summary Description', default=True,
        help='Use the bill description as the description of the new BOQ items. '
             'Otherwise the items are named "New BOQ item".')
    carry_amount = fields.Boolean(
        string='Carry Tender Bill Amount', default=True,
        help='When exactly one item is created in an empty bill, set its unit rate to the '
             'tender bill amount so the BOQ total matches the tender summary.')
    line_ids = fields.One2many('project.boq.design.line', 'design_id', string='Bills')

    @api.depends('project_id')
    def _compute_counts(self):
        for wizard in self:
            items = wizard.project_id.tender_boq_ids
            wizard.boq_count = len(items)
            wizard.unassigned_count = len(items.filtered(lambda b: not b.summary_id))

    # ------------------------------------------------------------------
    # Opening helpers
    # ------------------------------------------------------------------
    def _action_open(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': dict(self._fields['mode'].selection)[self.mode],
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    @api.model
    def _open_summary_to_boq(self, project, summaries, default_count=None):
        """Open the wizard with one line per bill.

        default_count None -> 1 item for bills that have no BOQ yet, 0 for the others.
        """
        lines = []
        for summary in summaries.sorted(key=lambda s: (s.sequence, s.id)):
            if default_count is not None:
                count = default_count
            else:
                count = 0 if summary.boq_ids else 1
            lines.append(Command.create({
                'summary_id': summary.id,
                'items_to_create': count,
            }))
        wizard = self.create({
            'project_id': project.id,
            'mode': 'summary_to_boq',
            'line_ids': lines,
        })
        return wizard._action_open()

    def _boq_list_action(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Tender BOQ',
            'res_model': 'project.tender.boq',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.project_id.id)],
            'context': {
                'default_project_id': self.project_id.id,
                'search_default_group_summary': 1,
            },
            'target': 'current',
        }

    def _summary_list_action(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'BOQ Summaries',
            'res_model': 'project.boq.summary',
            'view_mode': 'list,form',
            'domain': [('project_id', '=', self.project_id.id)],
            'context': {'default_project_id': self.project_id.id},
            'target': 'current',
        }

    # ------------------------------------------------------------------
    # Confirm
    # ------------------------------------------------------------------
    def action_confirm(self):
        self.ensure_one()
        if self.mode == 'boq_to_summary':
            return self._generate_summary_from_boq()
        return self._design_boq_from_summary()

    @staticmethod
    def _bill_key(item_no):
        return (item_no or '').strip().split('.')[0]

    def _generate_summary_from_boq(self):
        project = self.project_id
        Summary = self.env['project.boq.summary']
        items = project.tender_boq_ids
        if not self.regroup_all:
            items = items.filtered(lambda b: not b.summary_id)
        if not items:
            raise UserError(
                'Every BOQ item already belongs to a summary. Tick "Re-assign All Items" '
                'if you want to regroup them by item number.')

        by_code = {}
        for summary in project.boq_summary_ids.sorted(key=lambda s: (s.sequence, s.id)):
            if summary.code:
                by_code.setdefault(summary.code, summary)

        created = Summary
        assigned = 0
        for item in items.sorted(key=lambda b: (b.sequence, b.id)):
            key = self._bill_key(item.item_no)
            if not key:
                continue
            summary = by_code.get(key)
            if not summary:
                summary = Summary.create({
                    'project_id': project.id,
                    'code': key,
                    'name': 'BILL %s' % key,
                    'sequence': int(key) if key.isdigit() else 10 + len(by_code),
                })
                by_code[key] = summary
                created |= summary
            if item.summary_id != summary:
                item.summary_id = summary
                assigned += 1

        project.message_post(body='Summary generated from BOQ: %d bill(s) created, %d BOQ item(s) assigned.'
                             % (len(created), assigned))
        return self._summary_list_action()

    def _design_boq_from_summary(self):
        project = self.project_id
        Boq = self.env['project.tender.boq']
        lines = self.line_ids.filtered(lambda l: l.items_to_create > 0)
        if not lines:
            raise UserError(
                'Set "BOQ Items to Create" to at least 1 on one of the bills.')

        total = 0
        for line in lines:
            summary = line.summary_id
            was_empty = not summary.boq_ids
            number = summary._next_boq_number()
            code = summary.code
            for index in range(line.items_to_create):
                values = {
                    'project_id': project.id,
                    'summary_id': summary.id,
                    'item_no': '%s.%d' % (code, number + index),
                    'name': (summary.name if self.use_summary_name else 'New BOQ item'),
                    'quantity': 1.0,
                }
                if (self.carry_amount and was_empty and line.items_to_create == 1
                        and summary.tender_amount_foreign):
                    values['unit_rate_foreign'] = summary.tender_amount_foreign
                Boq.create(values)
                total += 1

        project.message_post(body='BOQ designed from Summary: %d BOQ item(s) created.' % total)
        return self._boq_list_action()


class ProjectBoqDesignLine(models.TransientModel):
    _name = 'project.boq.design.line'
    _description = 'Design BOQ from Summary Line'
    _order = 'sequence, id'

    design_id = fields.Many2one('project.boq.design', required=True, ondelete='cascade')
    sequence = fields.Integer(related='summary_id.sequence')
    summary_id = fields.Many2one('project.boq.summary', string='Bill', required=True)
    code = fields.Char(related='summary_id.code', string='Bill No')
    name = fields.Char(related='summary_id.name', string='Description')
    existing_count = fields.Integer(
        string='Existing BOQ Items', compute='_compute_existing_count')
    items_to_create = fields.Integer(string='BOQ Items to Create', default=1)

    @api.depends('summary_id')
    def _compute_existing_count(self):
        for line in self:
            line.existing_count = len(line.summary_id.boq_ids)

    @api.constrains('items_to_create')
    def _check_items_to_create(self):
        for line in self:
            if line.items_to_create < 0 or line.items_to_create > 200:
                raise ValidationError('BOQ Items to Create must be between 0 and 200.')
