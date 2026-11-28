import secrets
from odoo import fields, models


class WhatsAppAccount(models.Model):
    _inherit = "whatsapp.account"

    n8n_webhook_url = fields.Char(
        string="n8n Webhook URL",
        help="URL del Webhook en n8n donde se reenviarán los mensajes entrantes de WhatsApp.",
    )
    n8n_api_token = fields.Char(
        string="n8n API Token",
        default=lambda self: secrets.token_hex(16),
        groups="mba_whatsapp_meta.group_whatsapp_admin",
        help="Token secreto (header X-N8N-Token) para autenticar respuestas desde n8n hacia Odoo.",
    )
