# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl).
import secrets

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    accounts = env["whatsapp.account"].sudo().search([])
    for account in accounts:
        if not (account.n8n_api_token or "").strip():
            account.write({"n8n_api_token": secrets.token_hex(16)})
