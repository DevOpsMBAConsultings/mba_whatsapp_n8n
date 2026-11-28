import json
import logging
from odoo import http
from odoo.http import request
from odoo.tools import consteq

_logger = logging.getLogger(__name__)


class WhatsAppN8nController(http.Controller):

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
        raw_body = request.httprequest.get_data() or b""
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except Exception:
            return request.make_response("Bad Request", status=400)

        account_id = payload.get("account_id")
        channel_id = payload.get("channel_id")
        message_text = (payload.get("message") or "").strip()
        token_hdr = request.httprequest.headers.get("X-N8N-Token") or ""

        if not account_id or not channel_id or not message_text:
            return request.make_response("Missing parameters", status=400)

        account = request.env["whatsapp.account"].sudo().browse(int(account_id))
        if not account.exists() or not account.n8n_api_token or not consteq(account.n8n_api_token, token_hdr):
            return request.make_response("Forbidden", status=403)

        channel = request.env["discuss.channel"].sudo().browse(int(channel_id))
        if not channel.exists():
            return request.make_response("Channel not found", status=404)

        agent_user = (account.notify_user_ids[:1] or request.env.ref("base.user_admin").sudo()).sudo()
        channel.with_user(agent_user).sudo().with_context(whatsapp_n8n_reply=True).message_post(
            body=message_text,
            message_type="comment",
            subtype_xmlid="mail.mt_comment",
        )
        return request.make_response(
            json.dumps({"status": "sent"}), headers=[("Content-Type", "application/json")]
        )

    @http.route(
        "/whatsapp/n8n/lead",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def whatsapp_n8n_lead(self, **kwargs):
        """Crea una oportunidad (crm.lead) en Odoo desde n8n."""
        raw_body = request.httprequest.get_data() or b""
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except Exception:
            return request.make_response("Bad Request", status=400)

        account_id = payload.get("account_id")
        name = (payload.get("name") or "").strip()
        token_hdr = request.httprequest.headers.get("X-N8N-Token") or ""

        if not account_id or not name:
            return request.make_response("Missing parameters", status=400)

        account = request.env["whatsapp.account"].sudo().browse(int(account_id))
        if not account.exists() or not account.n8n_api_token or not consteq(account.n8n_api_token, token_hdr):
            return request.make_response("Forbidden", status=403)

        vals = {
            "name": name,
            "type": "opportunity",
            "description": payload.get("description") or "",
            "company_id": account.company_id.id,
        }
        if payload.get("partner_id"):
            vals["partner_id"] = int(payload["partner_id"])
        if payload.get("expected_revenue"):
            try:
                vals["expected_revenue"] = float(payload["expected_revenue"])
            except Exception:
                pass

        lead = request.env["crm.lead"].sudo().create(vals)
        return request.make_response(
            json.dumps({"status": "created", "lead_id": lead.id}),
            headers=[("Content-Type", "application/json")],
        )
