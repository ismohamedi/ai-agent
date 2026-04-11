"""
WhatsApp Webhook Router
Handles inbound messages from:
  - Twilio (POST /webhooks/whatsapp/twilio)
  - Meta Cloud API (GET + POST /webhooks/whatsapp/meta)
"""
import logging
from typing import Optional

from fastapi import APIRouter, Request, Response, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services.whatsapp_service import process_inbound_message
from app.utils.database import get_db

router = APIRouter()
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
#  Twilio webhook (form-encoded)
# ─────────────────────────────────────────────────────────────

@router.post("/twilio")
async def twilio_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Twilio posts form-encoded data.
    Configure your Twilio sandbox webhook URL to:
      POST https://your-domain.com/webhooks/whatsapp/twilio
    """
    form = await request.form()
    from_phone = form.get("From", "")
    body = form.get("Body", "")
    profile_name = form.get("ProfileName")

    if not from_phone or not body:
        return Response(content="<Response/>", media_type="text/xml")

    logger.info(f"Twilio inbound from {from_phone}: {body[:80]}")

    reply = await process_inbound_message(
        db=db,
        from_phone=from_phone.replace("whatsapp:", ""),
        body=body,
        contact_name=profile_name,
        wa_message_id=form.get("MessageSid"),
        provider="twilio",
    )

    # Twilio expects TwiML response (or empty to suppress auto-reply)
    # We already sent via API, so return empty TwiML
    return Response(content="<Response/>", media_type="text/xml")


# ─────────────────────────────────────────────────────────────
#  Meta Cloud API webhook
# ─────────────────────────────────────────────────────────────

@router.get("/meta")
async def meta_verify(
    hub_mode: str = Query(alias="hub.mode", default=""),
    hub_challenge: str = Query(alias="hub.challenge", default=""),
    hub_verify_token: str = Query(alias="hub.verify_token", default=""),
):
    """
    Meta webhook verification endpoint.
    Add webhook URL in Meta Developer Console:
      GET https://your-domain.com/webhooks/whatsapp/meta
    """
    if hub_mode == "subscribe" and hub_verify_token == settings.meta_verify_token:
        logger.info("Meta webhook verified")
        return Response(content=hub_challenge, media_type="text/plain")
    raise HTTPException(status_code=403, detail="Verification failed")


@router.post("/meta")
async def meta_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """Handle incoming Meta WhatsApp messages."""
    payload = await request.json()
    try:
        entry = payload["entry"][0]
        changes = entry["changes"][0]
        value = changes["value"]

        if "messages" not in value:
            return {"status": "no_message"}

        msg = value["messages"][0]
        from_phone = msg["from"]
        body = msg.get("text", {}).get("body", "")
        wa_message_id = msg.get("id")

        # Extract contact name from contacts array
        contact_name: Optional[str] = None
        contacts = value.get("contacts", [])
        if contacts:
            contact_name = contacts[0].get("profile", {}).get("name")

        if not body:
            return {"status": "non_text_message"}

        logger.info(f"Meta inbound from {from_phone}: {body[:80]}")

        await process_inbound_message(
            db=db,
            from_phone=from_phone,
            body=body,
            contact_name=contact_name,
            wa_message_id=wa_message_id,
            provider="meta",
        )
        return {"status": "processed"}

    except (KeyError, IndexError) as e:
        logger.warning(f"Meta payload parse error: {e}")
        return {"status": "ignored"}


# ─────────────────────────────────────────────────────────────
#  Manual send (for testing)
# ─────────────────────────────────────────────────────────────

class SendMessageRequest(BaseModel):
    to: str
    body: str
    provider: str = "twilio"


@router.post("/send")
async def send_message(req: SendMessageRequest):
    """Manually send a WhatsApp message (for testing)."""
    if req.provider == "twilio":
        from app.services.whatsapp_service import _send_twilio
        await _send_twilio(req.to, req.body)
    else:
        from app.services.whatsapp_service import _send_meta
        await _send_meta(req.to, req.body)
    return {"status": "sent", "to": req.to}
