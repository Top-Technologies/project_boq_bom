from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    Certificate = env['project.payment.certificate']
    certificates = Certificate.search(
        [('certificate_type', '=', 'interim')], order='date, id')

    for certificate in certificates:
        previous = certificate._previous_ipc_certificates()
        previous_by_boq = {}
        previous_by_item = {}
        previous_amount_by_boq = {}
        previous_amount_by_item = {}
        for old_line in previous.mapped('execution_line_ids'):
            if old_line.boq_id:
                boq_id = old_line.boq_id.id
                previous_by_boq[boq_id] = max(
                    previous_by_boq.get(boq_id, 0.0), old_line.executed_quantity)
                previous_amount_by_boq[boq_id] = max(
                    previous_amount_by_boq.get(boq_id, 0.0), old_line.executed_amount)
            item_no = (old_line.item_no or '').strip()
            if item_no:
                previous_by_item[item_no] = max(
                    previous_by_item.get(item_no, 0.0), old_line.executed_quantity)
                previous_amount_by_item[item_no] = max(
                    previous_amount_by_item.get(item_no, 0.0), old_line.executed_amount)

        for line in certificate.execution_line_ids:
            item_no = (line.item_no or '').strip()
            line.write({
                'previous_executed_quantity': previous_by_boq.get(
                    line.boq_id.id, previous_by_item.get(item_no, 0.0)),
                'previous_executed_amount': previous_amount_by_boq.get(
                    line.boq_id.id, previous_amount_by_item.get(item_no, 0.0)),
            })

        # Use the approved advance requisitions as the actual advance paid. Keep
        # the project contract setting as the fallback for projects with none yet.
        if certificate.project_id.advance_paid_amount:
            certificate.advance_taken = certificate.project_id.advance_paid_amount
        certificate._compute_ipc_amounts()

    certificates.flush_recordset()
