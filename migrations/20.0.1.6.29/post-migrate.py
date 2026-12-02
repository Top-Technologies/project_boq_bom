from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    certificates = env['project.payment.certificate'].search(
        [('certificate_type', '=', 'interim')], order='date, id')
    for certificate in certificates:
        certificate._compute_ipc_amounts()
    certificates.flush_recordset()
