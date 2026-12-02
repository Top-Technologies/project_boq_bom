from odoo import api, fields, models


class ProjectBoqSummary(models.Model):
    _name = 'project.boq.summary'
    _description = 'Construction BOQ Summary'
    _order = 'sequence, id'

    project_id = fields.Many2one(
        'project.project', string='Project', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    code = fields.Char(string='Bill No')
    name = fields.Char(string='Description', required=True)
    boq_ids = fields.One2many('project.tender.boq', 'summary_id', string='BOQ Items')
    boq_count = fields.Integer(string='BOQ Items Count', compute='_compute_boq_count')
    tender_amount_foreign = fields.Monetary(
        string='Tender Bill Amount (Foreign)', currency_field='currency_foreign_id',
        help='Bill total given in the tender Summary sheet. Used as the target when '
             'the BOQ is designed from the summary.')
    tender_amount_etb = fields.Monetary(
        string='Tender Bill Amount (ETB)', currency_field='currency_etb_id')
    contract_amount_foreign = fields.Monetary(
        compute='_compute_totals', currency_field='currency_foreign_id')
    contract_amount_etb = fields.Monetary(
        compute='_compute_totals', currency_field='currency_etb_id')
    build_up_amount_foreign = fields.Monetary(
        compute='_compute_totals', currency_field='currency_foreign_id')
    build_up_amount_etb = fields.Monetary(
        compute='_compute_totals', currency_field='currency_etb_id')
    executed_amount_foreign = fields.Monetary(
        compute='_compute_totals', currency_field='currency_foreign_id')
    executed_amount_etb = fields.Monetary(
        compute='_compute_totals', currency_field='currency_etb_id')
    currency_foreign_id = fields.Many2one(
        'res.currency', default=lambda self: self.env.company.currency_id)
    currency_etb_id = fields.Many2one(
        'res.currency', default=lambda self: self.env.company.currency_id)

    @api.depends('boq_ids')
    def _compute_boq_count(self):
        for summary in self:
            summary.boq_count = len(summary.boq_ids)

    @api.depends('boq_ids.contract_amount_foreign', 'boq_ids.contract_amount_etb',
                 'boq_ids.build_up_amount_foreign', 'boq_ids.build_up_amount_etb',
                 'boq_ids.executed_amount_foreign', 'boq_ids.executed_amount_etb')
    def _compute_totals(self):
        for summary in self:
            summary.contract_amount_foreign = sum(summary.boq_ids.mapped('contract_amount_foreign'))
            summary.contract_amount_etb = sum(summary.boq_ids.mapped('contract_amount_etb'))
            summary.build_up_amount_foreign = sum(summary.boq_ids.mapped('build_up_amount_foreign'))
            summary.build_up_amount_etb = sum(summary.boq_ids.mapped('build_up_amount_etb'))
            summary.executed_amount_foreign = sum(summary.boq_ids.mapped('executed_amount_foreign'))
            summary.executed_amount_etb = sum(summary.boq_ids.mapped('executed_amount_etb'))

    def _ensure_code(self):
        """Return the Bill No of the summary, assigning the next free one if empty."""
        self.ensure_one()
        if not self.code:
            used = set(self.project_id.boq_summary_ids.mapped('code'))
            number = 1
            while str(number) in used:
                number += 1
            self.code = str(number)
        return self.code

    def _next_boq_number(self):
        """Next free sequence number for BOQ items 'code.N' of this bill."""
        self.ensure_one()
        prefix = '%s.' % self._ensure_code()
        highest = 0
        for item_no in self.project_id.tender_boq_ids.mapped('item_no'):
            if item_no and item_no.startswith(prefix):
                tail = item_no[len(prefix):]
                if tail.isdigit():
                    highest = max(highest, int(tail))
        return highest + 1

    def action_design_boq(self):
        """Open the 'Design BOQ from Summary' wizard for this bill only."""
        self.ensure_one()
        return self.env['project.boq.design']._open_summary_to_boq(
            self.project_id, self, default_count=1)


class ProjectTenderBoq(models.Model):
    _name = 'project.tender.boq'
    _description = 'Tender BOQ Item'
    _order = 'sequence, id'

    project_id = fields.Many2one(
        'project.project', string='Project', required=True, ondelete='cascade')
    summary_id = fields.Many2one(
        'project.boq.summary', string='Summary',
        domain="[('project_id', '=', project_id)]", ondelete='restrict',
        help='Leave empty when only the BOQ was received. Use "Generate Summary from '
             'BOQ" on the project to build the summary automatically.')
    sequence = fields.Integer(default=10)
    item_no = fields.Char(string='BOQ Item', required=True)
    name = fields.Text(string='Description', required=True)
    uom = fields.Char(string='Unit')
    uom_id = fields.Many2one('uom.uom', string='Unit of Measure')
    quantity = fields.Float(string='Contract Quantity', default=1.0)
    unit_rate_foreign = fields.Monetary(currency_field='currency_foreign_id')
    contract_amount_foreign = fields.Monetary(
        compute='_compute_contract_amount_foreign', store=True, readonly=False,
        currency_field='currency_foreign_id')
    unit_rate_etb = fields.Monetary(
        currency_field='currency_etb_id', compute='_compute_etb_amounts', store=True)
    contract_amount_etb = fields.Monetary(
        currency_field='currency_etb_id', compute='_compute_etb_amounts', store=True)
    executed_uom = fields.Char(string='Executed Unit')
    executed_quantity = fields.Float(string='Executed Qty')
    executed_unit_rate_foreign = fields.Monetary(currency_field='currency_foreign_id')
    executed_amount_foreign = fields.Monetary(
        string='Executed Amount Foreign', currency_field='currency_foreign_id')
    executed_unit_rate_etb = fields.Monetary(currency_field='currency_etb_id')
    executed_amount_etb = fields.Monetary(
        string='Executed Amount ETB', currency_field='currency_etb_id')
    bom_id = fields.Many2one(
        'project.boq.bom', string='BOM / Cost Build-Up',
        ondelete='restrict', copy=False)
    build_up_amount_foreign = fields.Monetary(
        string='BOM Total Foreign', compute='_compute_build_up', currency_field='currency_foreign_id',
        store=True)
    build_up_amount_etb = fields.Monetary(
        string='BOM Total ETB', compute='_compute_build_up', currency_field='currency_etb_id',
        store=True)
    currency_foreign_id = fields.Many2one(
        'res.currency', default=lambda self: self.env.company.currency_id)
    currency_etb_id = fields.Many2one(
        'res.currency', default=lambda self: self.env.company.currency_id)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for record in records:
            if not record.bom_id:
                bom = self.env['project.boq.bom'].create({
                    'project_id': record.project_id.id,
                    'boq_id': record.id,
                    'name': '%s - %s' % (record.item_no or '', record.name or ''),
                })
                record.bom_id = bom
        for record, vals in zip(records, vals_list):
            record._fill_missing_executed_amounts(vals)
        return records

    def _fill_missing_executed_amounts(self, explicit_values=None):
        explicit_values = explicit_values or {}
        for boq in self:
            updates = {}
            if 'executed_amount_foreign' not in explicit_values:
                updates['executed_amount_foreign'] = boq.currency_foreign_id.round(
                    boq.executed_quantity * boq.unit_rate_foreign)
            if 'executed_amount_etb' not in explicit_values:
                updates['executed_amount_etb'] = boq.currency_etb_id.round(
                    boq.executed_quantity * boq.unit_rate_etb)
            if updates:
                boq.write(updates)

    def write(self, vals):
        result = super().write(vals)
        source_fields = {'executed_quantity', 'unit_rate_foreign', 'unit_rate_etb', 'bom_id'}
        if source_fields.intersection(vals):
            for boq in self:
                boq._fill_missing_executed_amounts(vals)
        return result

    @api.depends('quantity', 'unit_rate_foreign')
    def _compute_contract_amount_foreign(self):
        for boq in self:
            boq.contract_amount_foreign = boq.currency_foreign_id.round(
                boq.quantity * boq.unit_rate_foreign
            ) if boq.currency_foreign_id else boq.quantity * boq.unit_rate_foreign

    @api.depends('bom_id.total_amount_foreign', 'bom_id.total_amount_etb')
    def _compute_build_up(self):
        for boq in self:
            boq.build_up_amount_foreign = boq.bom_id.total_amount_foreign if boq.bom_id else 0.0
            boq.build_up_amount_etb = boq.bom_id.total_amount_etb if boq.bom_id else 0.0

    @api.depends('quantity', 'bom_id.total_amount_etb')
    def _compute_etb_amounts(self):
        for boq in self:
            bom_total = boq.bom_id.total_amount_etb if boq.bom_id else 0.0
            boq.unit_rate_etb = bom_total / boq.quantity if boq.quantity else 0.0
            boq.contract_amount_etb = boq.currency_etb_id.round(
                boq.quantity * boq.unit_rate_etb
            )

    def _compute_executed_amounts(self):
        for boq in self:
            boq.executed_amount_foreign = boq.currency_foreign_id.round(
                boq.executed_quantity * boq.unit_rate_foreign
            )
            boq.executed_amount_etb = boq.currency_etb_id.round(
                boq.executed_quantity * boq.unit_rate_etb
            )

    @api.onchange('quantity')
    def _onchange_quantity(self):
        self._compute_etb_amounts()

    @api.onchange('executed_quantity', 'unit_rate_foreign', 'unit_rate_etb')
    def _onchange_executed_quantity(self):
        self._compute_executed_amounts()

    def action_open_bom(self):
        if not self.bom_id:
            bom = self.env['project.boq.bom'].create({
                'project_id': self.project_id.id,
                'boq_id': self.id,
                'name': '%s - %s' % (self.item_no or '', self.name or ''),
            })
            self.bom_id = bom
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'project.boq.bom',
            'res_id': self.bom_id.id,
            'view_mode': 'form',
            'target': 'current',
        }


class ProjectBoqBom(models.Model):
    _name = 'project.boq.bom'
    _description = 'BOQ BOM Cost Build-Up'
    _order = 'id'

    project_id = fields.Many2one(
        'project.project', string='Project', required=True, ondelete='cascade')
    boq_id = fields.Many2one(
        'project.tender.boq', string='Tender BOQ Item', required=True,
        ondelete='cascade')
    name = fields.Char(string='Reference', required=True)
    line_ids = fields.One2many('project.boq.bom.line', 'bom_id', string='Cost Components')
    total_amount_foreign = fields.Monetary(
        string='Total Foreign', compute='_compute_totals',
        currency_field='currency_foreign_id', store=True)
    total_amount_etb = fields.Monetary(
        string='Total ETB', compute='_compute_totals',
        currency_field='currency_etb_id', store=True)
    currency_foreign_id = fields.Many2one(
        'res.currency', default=lambda self: self.env.company.currency_id)
    currency_etb_id = fields.Many2one(
        'res.currency', default=lambda self: self.env.company.currency_id)

    @api.depends('line_ids.total_amount_foreign', 'line_ids.total_amount_etb')
    def _compute_totals(self):
        for bom in self:
            bom.total_amount_foreign = sum(bom.line_ids.mapped('total_amount_foreign'))
            bom.total_amount_etb = sum(bom.line_ids.mapped('total_amount_etb'))


class ProjectBoqBomLine(models.Model):
    _name = 'project.boq.bom.line'
    _description = 'BOQ BOM Cost Component'
    _order = 'sequence, id'

    bom_id = fields.Many2one(
        'project.boq.bom', string='BOM', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    cost_type = fields.Selection([
        ('product', 'Inventory Product'),
        ('labor', 'Labor'),
        ('transport', 'Transportation'),
        ('equipment', 'Equipment'),
        ('service', 'Service'),
        ('other', 'Other Expense'),
    ], string='Cost Type', default='product', required=True)
    product_id = fields.Many2one(
        'product.product', string='Product',
        domain="[('active', '=', True)]")
    name = fields.Char(string='Description', required=True)
    uom_id = fields.Many2one('uom.uom', string='Unit of Measure')
    quantity = fields.Float(string='Quantity', default=1.0, required=True)
    unit_cost_foreign = fields.Monetary(string='Unit Cost Foreign', currency_field='currency_foreign_id')
    unit_cost_etb = fields.Monetary(string='Unit Cost ETB', currency_field='currency_etb_id')
    total_amount_foreign = fields.Monetary(
        string='Total Foreign', compute='_compute_totals',
        currency_field='currency_foreign_id', store=True)
    total_amount_etb = fields.Monetary(
        string='Total ETB', compute='_compute_totals',
        currency_field='currency_etb_id', store=True)
    currency_foreign_id = fields.Many2one(
        'res.currency', default=lambda self: self.env.company.currency_id)
    currency_etb_id = fields.Many2one(
        'res.currency', default=lambda self: self.env.company.currency_id)

    @api.depends('quantity', 'unit_cost_foreign', 'unit_cost_etb')
    def _compute_totals(self):
        for line in self:
            line.total_amount_foreign = line.quantity * line.unit_cost_foreign
            line.total_amount_etb = line.quantity * line.unit_cost_etb

    @api.onchange('product_id')
    def _onchange_product_id(self):
        if self.product_id:
            self.name = self.product_id.display_name
            self.uom_id = self.product_id.uom_id
            self.unit_cost_etb = self.product_id.standard_price

