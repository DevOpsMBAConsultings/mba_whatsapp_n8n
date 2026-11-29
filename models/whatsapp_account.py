import secrets
from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools import consteq


class WhatsAppAccount(models.Model):
    _inherit = "whatsapp.account"

    n8n_webhook_url = fields.Char(
        string="n8n Webhook URL",
        help="URL HTTPS del Webhook en n8n donde se reenviarán los mensajes entrantes de WhatsApp.",
    )
    n8n_api_token = fields.Char(
        string="n8n API Token",
        default=lambda self: secrets.token_hex(16),
        groups="mba_whatsapp_meta.group_whatsapp_admin",
        help="Token secreto (header X-N8N-Token) para autenticar comunicación con n8n.",
    )

    @api.constrains("n8n_webhook_url")
    def _check_n8n_webhook_url(self):
        for rec in self:
            url = (rec.n8n_webhook_url or "").strip()
            if url and not url.lower().startswith("https://"):
                raise ValidationError(_("La URL del Webhook de n8n debe usar HTTPS (https://...)."))

    def _verify_n8n_token(self, token_hdr):
        self.ensure_one()
        expected = self.sudo().n8n_api_token or ""
        return bool(expected and token_hdr and consteq(expected, str(token_hdr)))

    def _resolve_n8n_channel(self, channel_id):
        """Resuelve un discuss.channel verificando vínculo estricto con esta cuenta y compañía."""
        self.ensure_one()
        if not channel_id:
            return self.env["discuss.channel"].browse()
        try:
            cid = int(channel_id)
        except (TypeError, ValueError):
            return self.env["discuss.channel"].browse()
        channel = self.env["discuss.channel"].sudo().browse(cid)
        if not channel.exists():
            return self.env["discuss.channel"].browse()
        if channel.whatsapp_account_id != self:
            return self.env["discuss.channel"].browse()
        if channel.company_id and channel.company_id != self.company_id:
            return self.env["discuss.channel"].browse()
        return channel

    def _resolve_n8n_partner(self, partner_id, channel=None):
        """Resuelve un res.partner verificando que pertenezca al canal/cuenta y compañía."""
        self.ensure_one()
        if not partner_id:
            return self.env["res.partner"].browse()
        try:
            pid = int(partner_id)
        except (TypeError, ValueError):
            return self.env["res.partner"].browse()
        partner = self.env["res.partner"].sudo().browse(pid)
        if not partner.exists():
            return self.env["res.partner"].browse()
        if partner.company_id and partner.company_id != self.company_id:
            return self.env["res.partner"].browse()
        if channel:
            if channel.whatsapp_partner_id != partner:
                return self.env["res.partner"].browse()
        else:
            linked = self.env["discuss.channel"].sudo().search_count([
                ("whatsapp_account_id", "=", self.id),
                ("whatsapp_partner_id", "=", partner.id),
            ])
            if not linked:
                return self.env["res.partner"].browse()
        return partner
