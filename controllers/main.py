import json
import logging
from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class WhatsAppN8nController(http.Controller):
    """Controlador base agnóstico para comunicación segura Odoo <-> n8n."""

    def _parse_json_body(self):
        raw_body = request.httprequest.get_data() or b""
        try:
            data = json.loads(raw_body.decode("utf-8") or "{}")
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    def _json_response(self, data, status=200):
        return request.make_response(
            json.dumps(data),
            status=status,
            headers=[("Content-Type", "application/json")],
        )

    def _authenticate_account(self, account_id):
        """Valida account_id y header X-N8N-Token en tiempo constante."""
        token_hdr = request.httprequest.headers.get("X-N8N-Token") or ""
        try:
            aid = int(account_id)
        except (TypeError, ValueError):
            return request.env["whatsapp.account"].browse()
        account = request.env["whatsapp.account"].sudo().browse(aid)
        if not account.exists() or not account._verify_n8n_token(token_hdr):
            return request.env["whatsapp.account"].browse()
        return account

    @http.route(
        "/whatsapp/n8n/reply",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def whatsapp_n8n_reply(self, **kwargs):
        """Recibe una respuesta desde n8n, la envía por WhatsApp y la registra en Discuss."""
        payload = self._parse_json_body()
        if payload is None:
            return self._json_response({"error": "Bad Request"}, status=400)

        account_id = payload.get("account_id")
        channel_id = payload.get("channel_id")
        message_text = (payload.get("message") or "").strip()

        if not account_id or not channel_id or not message_text:
            return self._json_response({"error": "Missing parameters"}, status=400)

        account = self._authenticate_account(account_id)
        if not account:
            return self._json_response({"error": "Forbidden"}, status=403)

        channel = account._resolve_n8n_channel(channel_id)
        if not channel:
            return self._json_response({"error": "Channel not found"}, status=404)

        agent_user = (account.notify_user_ids[:1] or request.env.ref("base.user_admin").sudo()).sudo()
        channel.with_user(agent_user).sudo().with_context(whatsapp_n8n_reply=True).message_post(
            body=message_text,
            message_type="comment",
            subtype_xmlid="mail.mt_comment",
        )
        return self._json_response({"status": "sent"})
