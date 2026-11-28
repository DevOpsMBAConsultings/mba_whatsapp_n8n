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
        if not channel.exists() or (channel.company_id and channel.company_id != account.company_id):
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
        if payload.get("channel_id"):
            atts = request.env["ir.attachment"].sudo().search([
                ("res_model", "=", "discuss.channel"),
                ("res_id", "=", int(payload["channel_id"])),
            ])
            for att in atts:
                att.copy({"res_model": "crm.lead", "res_id": lead.id})
        return request.make_response(
            json.dumps({"status": "created", "lead_id": lead.id}),
            headers=[("Content-Type", "application/json")],
        )

    @http.route(
        "/whatsapp/n8n/products",
        type="http",
        auth="public",
        methods=["GET"],
        csrf=False,
        save_session=False,
    )
    def whatsapp_n8n_products(self, account_id=None, q="", limit=10, **kwargs):
        """Consulta productos vendibles en Odoo (nombre, precio, stock) para el AI Agent de n8n."""
        token_hdr = request.httprequest.headers.get("X-N8N-Token") or ""
        if not account_id:
            return request.make_response("Missing account_id", status=400)

        account = request.env["whatsapp.account"].sudo().browse(int(account_id))
        if not account.exists() or not account.n8n_api_token or not consteq(account.n8n_api_token, token_hdr):
            return request.make_response("Forbidden", status=403)

        domain = [("sale_ok", "=", True), ("active", "=", True)]
        query = (q or "").strip()
        if query:
            domain.append(("name", "ilike", query))

        products = request.env["product.template"].sudo().search(domain, limit=min(int(limit or 10), 20))
        result = [
            {
                "id": p.id,
                "name": p.name,
                "price": p.list_price,
                "qty_available": p.qty_available,
                "uom": p.uom_id.name if p.uom_id else "",
            }
            for p in products
        ]
        return request.make_response(
            json.dumps({"products": result}),
            headers=[("Content-Type", "application/json")],
        )

    @http.route(
        "/whatsapp/n8n/quote",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def whatsapp_n8n_quote(self, **kwargs):
        """Crea un borrador de cotización (sale.order) en Odoo desde n8n."""
        raw_body = request.httprequest.get_data() or b""
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except Exception:
            return request.make_response("Bad Request", status=400)

        account_id = payload.get("account_id")
        partner_id = payload.get("partner_id")
        lines = payload.get("lines") or []
        token_hdr = request.httprequest.headers.get("X-N8N-Token") or ""

        if not account_id or not partner_id or not lines:
            return request.make_response("Missing parameters", status=400)

        account = request.env["whatsapp.account"].sudo().browse(int(account_id))
        if not account.exists() or not account.n8n_api_token or not consteq(account.n8n_api_token, token_hdr):
            return request.make_response("Forbidden", status=403)

        order_lines = []
        Template = request.env["product.template"].sudo()
        for item in lines:
            tmpl = Template.browse(int(item.get("product_id", 0)))
            if tmpl.exists() and tmpl.product_variant_id:
                order_lines.append((0, 0, {
                    "product_id": tmpl.product_variant_id.id,
                    "product_uom_qty": float(item.get("qty") or 1),
                }))

        if not order_lines:
            return request.make_response("No valid products", status=400)

        order = request.env["sale.order"].sudo().create({
            "partner_id": int(partner_id),
            "company_id": account.company_id.id,
            "order_line": order_lines,
        })

        pdf_sent = False
        channel_id = payload.get("channel_id")
        if channel_id and payload.get("send_pdf"):
            pdf_sent = self._send_order_pdf(account, int(channel_id), order)

        return request.make_response(
            json.dumps({
                "status": "created",
                "order_id": order.id,
                "order_name": order.name,
                "amount_total": order.amount_total,
                "pdf_sent": pdf_sent,
            }),
            headers=[("Content-Type", "application/json")],
        )

    def _send_order_pdf(self, account, channel_id, order):
        channel = request.env["discuss.channel"].sudo().browse(int(channel_id))
        if not channel.exists() or not channel.whatsapp_number:
            return False
        try:
            pdf_bytes, _ = request.env["ir.actions.report"].sudo()._render_qweb_pdf(
                "sale.action_report_saleorder", [order.id]
            )
            if pdf_bytes:
                media_id = account.upload_media(pdf_bytes, f"{order.name}.pdf", "application/pdf")
                if media_id:
                    account.send_media_to_phone(
                        channel.whatsapp_number,
                        media_id,
                        media_type="document",
                        filename=f"{order.name}.pdf",
                        caption=f"Cotización {order.name}",
                    )
                    return True
        except Exception as ex_pdf:
            _logger.warning("No se pudo enviar PDF de cotización %s por WhatsApp: %s", order.name, ex_pdf)
        return False

    @http.route(
        "/whatsapp/n8n/send_quote_pdf",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def whatsapp_n8n_send_quote_pdf(self, **kwargs):
        """Envía por WhatsApp el PDF de una cotización existente."""
        raw_body = request.httprequest.get_data() or b""
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except Exception:
            return request.make_response("Bad Request", status=400)

        account_id = payload.get("account_id")
        channel_id = payload.get("channel_id")
        order_id = payload.get("order_id")
        partner_id = payload.get("partner_id")
        token_hdr = request.httprequest.headers.get("X-N8N-Token") or ""

        if not account_id or not channel_id or (not order_id and not partner_id):
            return request.make_response("Missing parameters", status=400)

        account = request.env["whatsapp.account"].sudo().browse(int(account_id))
        if not account.exists() or not account.n8n_api_token or not consteq(account.n8n_api_token, token_hdr):
            return request.make_response("Forbidden", status=403)

        SaleOrder = request.env["sale.order"].sudo()
        order = SaleOrder.browse(int(order_id)) if order_id else SaleOrder.search(
            [("partner_id", "=", int(partner_id)), ("company_id", "=", account.company_id.id)],
            order="id desc",
            limit=1,
        )
        if not order.exists() or order.company_id != account.company_id:
            return request.make_response("Order not found", status=404)

        sent = self._send_order_pdf(account, int(channel_id), order)
        return request.make_response(
            json.dumps({"status": "sent" if sent else "failed", "pdf_sent": sent}),
            headers=[("Content-Type", "application/json")],
        )

    @http.route(
        "/whatsapp/n8n/sizing",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def whatsapp_n8n_sizing(self, **kwargs):
        """Crea un dimensionamiento solar rápido desde el recibo adjunto del canal o kWh."""
        raw_body = request.httprequest.get_data() or b""
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except Exception:
            return request.make_response("Bad Request", status=400)

        account_id = payload.get("account_id")
        partner_id = payload.get("partner_id")
        channel_id = payload.get("channel_id")
        token_hdr = request.httprequest.headers.get("X-N8N-Token") or ""

        if not account_id or not partner_id:
            return request.make_response("Missing parameters", status=400)

        account = request.env["whatsapp.account"].sudo().browse(int(account_id))
        if not account.exists() or not account.n8n_api_token or not consteq(account.n8n_api_token, token_hdr):
            return request.make_response("Forbidden", status=403)

        if "solar.sizing" not in request.env:
            return request.make_response(
                json.dumps({"error": "Módulo solar.sizing no instalado"}),
                status=400,
                headers=[("Content-Type", "application/json")],
            )

        vals = {
            "partner_id": int(partner_id),
            "calc_mode": "quick",
        }

        att = False
        if payload.get("attachment_id"):
            att = request.env["ir.attachment"].sudo().browse(int(payload["attachment_id"]))
        elif channel_id:
            att = request.env["ir.attachment"].sudo().search(
                [("res_model", "=", "discuss.channel"), ("res_id", "=", int(channel_id))],
                order="id desc",
                limit=1,
            )

        if att and att.exists() and att.datas:
            vals["invoice_file"] = att.datas
            vals["invoice_file_name"] = att.name or "recibo.pdf"

        try:
            sizing = request.env["solar.sizing"].sudo().create(vals)
        except Exception as ex:
            _logger.error("Error creando solar.sizing desde n8n: %s", ex)
            return request.make_response(
                json.dumps({"error": str(ex)}),
                status=400,
                headers=[("Content-Type", "application/json")],
            )
        if vals.get("invoice_file") and hasattr(sizing, "action_analyze_invoice"):
            try:
                sizing.action_analyze_invoice()
            except Exception as ex:
                _logger.warning("Error analizando recibo en solar.sizing %s: %s", sizing.id, ex)

        order = False
        if hasattr(sizing, "action_generate_quotation"):
            try:
                sizing.action_generate_quotation()
                order = getattr(sizing, "sale_order_id", False) or getattr(sizing, "quotation_id", False)
            except Exception as ex_q:
                _logger.warning("Error generando cotización en solar.sizing %s: %s", sizing.id, ex_q)

        yearly_kwh = getattr(sizing, "total_yearly_consumption", 0) or 0
        avg_monthly = round(yearly_kwh / 12.0, 1) if yearly_kwh else 0
        kwp = getattr(sizing, "plant_size_installed_kwp", 0) or getattr(sizing, "plant_size_kwp", 0) or 0
        panels = getattr(sizing, "panel_count", 0) or getattr(sizing, "panel_count_suggested", 0) or 0
        gen_monthly = getattr(sizing, "generation_monthly_kwh", 0) or 0
        _logger.info("n8n sizing %s: yearly_kwh=%s, kwp=%s, panels=%s, order=%s", sizing.name, yearly_kwh, kwp, panels, order.name if order else None)

        return request.make_response(
            json.dumps({
                "status": "created",
                "sizing_id": sizing.id,
                "sizing_name": sizing.name,
                "avg_monthly_kwh": avg_monthly,
                "total_yearly_kwh": yearly_kwh,
                "system_power_kwp": round(kwp, 2),
                "panel_count": panels,
                "generation_monthly_kwh": round(gen_monthly, 1),
                "order_id": order.id if order else False,
                "order_name": order.name if order else False,
                "amount_total": order.amount_total if order else 0,
            }),
            headers=[("Content-Type", "application/json")],
        )

    @http.route(
        "/whatsapp/n8n/partner",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def whatsapp_n8n_partner(self, **kwargs):
        """Actualiza un contacto de WhatsApp (personal o empresa + contacto) en Odoo."""
        raw_body = request.httprequest.get_data() or b""
        try:
            payload = json.loads(raw_body.decode("utf-8") or "{}")
        except Exception:
            return request.make_response("Bad Request", status=400)

        account_id = payload.get("account_id")
        partner_id = payload.get("partner_id")
        name = (payload.get("name") or "").strip()
        email = (payload.get("email") or "").strip()
        company_name = (payload.get("company_name") or "").strip()
        is_company = bool(payload.get("is_company"))
        token_hdr = request.httprequest.headers.get("X-N8N-Token") or ""

        if not account_id or not partner_id or not name:
            return request.make_response("Missing parameters", status=400)

        account = request.env["whatsapp.account"].sudo().browse(int(account_id))
        if not account.exists() or not account.n8n_api_token or not consteq(account.n8n_api_token, token_hdr):
            return request.make_response("Forbidden", status=403)

        Partner = request.env["res.partner"].sudo()
        partner = Partner.browse(int(partner_id))
        if not partner.exists() or (partner.company_id and partner.company_id != account.company_id):
            return request.make_response("Partner not found", status=404)

        vals = {"name": name, "company_type": "person"}
        if email:
            vals["email"] = email
        if is_company and company_name:
            company_rec = Partner.search(
                [("name", "=ilike", company_name), ("is_company", "=", True)], limit=1
            )
            if not company_rec:
                company_rec = Partner.create({
                    "name": company_name,
                    "company_type": "company",
                    "company_id": account.company_id.id,
                })
            vals["parent_id"] = company_rec.id

        partner.write(vals)
        return request.make_response(
            json.dumps({
                "status": "updated",
                "partner_id": partner.id,
                "partner_name": partner.name,
                "company_id": partner.parent_id.id if partner.parent_id else False,
            }),
            headers=[("Content-Type", "application/json")],
        )
