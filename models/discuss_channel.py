import logging
import re
import threading
import requests
from odoo import fields, models

_logger = logging.getLogger(__name__)


def _dispatch_n8n_webhook_async(url, token, payload, channel_id):
    """Envía el evento a n8n en hilo en segundo plano para no bloquear el webhook de Meta."""
    def _worker():
        try:
            res = requests.post(
                url,
                headers={"X-N8N-Token": token},
                json=payload,
                timeout=8,
            )
            if res.status_code >= 400:
                _logger.warning(
                    "n8n respondió %s para canal %s: %s",
                    res.status_code,
                    channel_id,
                    res.text[:200],
                )
        except Exception as ex:
            _logger.warning("Error reenviando mensaje a n8n (canal %s): %s", channel_id, ex)

    threading.Thread(target=_worker, name=f"n8n-wa-{channel_id}", daemon=True).start()


class DiscussChannel(models.Model):
    _inherit = "discuss.channel"

    whatsapp_bot_paused = fields.Boolean(
        string="Bot n8n Pausado",
        default=False,
        help="Se activa automáticamente cuando un vendedor responde manualmente en Discuss.",
    )

    def message_post(self, **kwargs):
        raw_cmd = re.sub(r"<[^>]+>", " ", str(kwargs.get("body") or "")).strip().lower()
        if raw_cmd in ("/bot on", "/bot off") and not self.env.context.get("whatsapp_no_dispatch"):
            paused = raw_cmd == "/bot off"
            for channel in self:
                if channel.whatsapp_number or channel.whatsapp_bsuid:
                    channel.sudo().write({"whatsapp_bot_paused": paused})
            return super(DiscussChannel, self.with_context(whatsapp_no_dispatch=True)).message_post(
                body=f"Bot n8n {'pausado' if paused else 'reactivado'} por {self.env.user.name}.",
                message_type="notification",
                subtype_xmlid="mail.mt_note",
            )

        msg = super().message_post(**kwargs)
        for channel in self:
            if not (channel.whatsapp_number or channel.whatsapp_bsuid) or not channel.whatsapp_account_id:
                continue

            # Mensaje entrante desde Meta: el core lo marca con whatsapp_inbound_message
            if self.env.context.get("whatsapp_inbound_message") and not self.env.context.get("whatsapp_n8n_reply"):
                account = channel.whatsapp_account_id.sudo()
                webhook_url = (account.n8n_webhook_url or "").strip()
                if webhook_url.lower().startswith("https://") and not channel.whatsapp_bot_paused:
                    raw_body = kwargs.get("body") or ""
                    clean_text = re.sub(r"<[^>]+>", " ", str(raw_body)).strip()
                    atts = [
                        {"id": att.id, "name": att.name, "mimetype": att.mimetype}
                        for att in msg.attachment_ids
                    ]
                    if atts:
                        att_note = f"[Archivo adjunto recibido: {', '.join(a['name'] or 'archivo' for a in atts)}]"
                        clean_text = f"{clean_text}\n{att_note}" if clean_text else att_note
                    payload = {
                        "account_id": account.id,
                        "channel_id": channel.id,
                        "partner_id": channel.whatsapp_partner_id.id if channel.whatsapp_partner_id else False,
                        "partner_name": channel.whatsapp_partner_id.name if channel.whatsapp_partner_id else "",
                        "phone": channel.whatsapp_number,
                        "message": clean_text,
                        "has_attachment": bool(atts),
                        "attachment_count": len(atts),
                        "attachments": atts,
                    }
                    token = account.n8n_api_token or ""
                    cid = channel.id
                    # Despachar post-commit en hilo aparte para garantizar que adjuntos/mensaje ya existan en BD
                    # y sin bloquear la respuesta 200 OK a Meta.
                    self.env.cr.postcommit.add(
                        lambda u=webhook_url, t=token, p=payload, c=cid: _dispatch_n8n_webhook_async(u, t, p, c)
                    )
            # Respuesta manual de un vendedor humano (ni inbound ni post automatizado) -> pausar bot
            elif (
                not self.env.context.get("whatsapp_n8n_reply")
                and not self.env.context.get("whatsapp_automated_post")
                and not channel.whatsapp_bot_paused
            ):
                channel.sudo().write({"whatsapp_bot_paused": True})

        return msg
