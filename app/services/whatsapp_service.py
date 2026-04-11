"""
WhatsApp Service
Supports two providers:
  - Twilio WhatsApp Sandbox / Business
  - Meta (Facebook) Cloud API

Handles message receiving, reply sending, and conversation persistence.
"""
import hashlib
import hmac
import logging
from typing import Optional

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.config import settings
from app.models.models import WhatsAppConversation, WhatsAppMessage, MessageStatus
from app.services.claude_service import generate_whatsapp_reply

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
#  Conversation helpers
# ─────────────────────────────────────────────────────────────

async def get_or_create_conversation(
    db: AsyncSession, phone: str, name: Optional[str] = None
) -> WhatsAppConversation:
    result = await db.execute(
        select(WhatsAppConversation).where(WhatsAppConversation.contact_phone == phone)
    )
    conv = result.scalar_one_or_none()
    if not conv:
        conv = WhatsAppConversation(contact_phone=phone, contact_name=name)
        db.add(conv)
        await db.flush()
    elif name and not conv.contact_name:
        conv.contact_name = name
    return conv


async def store_message(
    db: AsyncSession,
    conv: WhatsAppConversation,
    direction: str,
    body: str,
    wa_id: Optional[str] = None,
    status: MessageStatus = MessageStatus.received,
):
    msg = WhatsAppMessage(
        conversation_id=conv.id,
        direction=direction,
        body=body,
        wa_message_id=wa_id,
        status=status,
    )
    db.add(msg)
    # Append to conversation history for Claude
    role = "user" if direction == "inbound" else "assistant"
    conv.history = (conv.history or []) + [{"role": role, "content": body}]
    return msg


# ─────────────────────────────────────────────────────────────
#  Core processor (platform-agnostic)
# ─────────────────────────────────────────────────────────────

async def process_inbound_message(
    db: AsyncSession,
    from_phone: str,
    body: str,
    contact_name: Optional[str] = None,
    wa_message_id: Optional[str] = None,
    provider: str = "twilio",
) -> str:
    """Process an inbound WhatsApp message and return the AI reply."""
    conv = await get_or_create_conversation(db, from_phone, contact_name)

    if not conv.auto_reply_enabled:
        logger.info(f"Auto-reply disabled for {from_phone}")
        return ""

    # Store inbound
    await store_message(db, conv, "inbound", body, wa_message_id)

    # Generate reply
    reply = await generate_whatsapp_reply(
        incoming_message=body,
        conversation_history=conv.history[:-1],  # exclude the just-added message
        contact_name=conv.contact_name,
        custom_system_prompt=conv.system_prompt,
    )

    # Store outbound
    await store_message(db, conv, "outbound", reply, status=MessageStatus.replied)

    # Send
    if provider == "twilio":
        await _send_twilio(from_phone, reply)
    else:
        await _send_meta(from_phone, reply)

    return reply


# ─────────────────────────────────────────────────────────────
#  Twilio Sender
# ─────────────────────────────────────────────────────────────

async def _send_twilio(to_phone: str, body: str):
    """Send a WhatsApp message via Twilio."""
    if not settings.twilio_account_sid:
        logger.warning("Twilio not configured – skipping send")
        return
    url = f"https://api.twilio.com/2010-04-01/Accounts/{settings.twilio_account_sid}/Messages.json"
    to = to_phone if to_phone.startswith("whatsapp:") else f"whatsapp:{to_phone}"
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            url,
            data={"From": settings.twilio_whatsapp_number, "To": to, "Body": body},
            auth=(settings.twilio_account_sid, settings.twilio_auth_token),
        )
    if resp.status_code not in (200, 201):
        logger.error(f"Twilio send failed: {resp.status_code} {resp.text}")
    else:
        logger.info(f"Twilio message sent to {to}")


def verify_twilio_signature(signature: str, url: str, params: dict) -> bool:
    """Validate Twilio request signature."""
    import urllib.parse
    sorted_params = "".join(f"{k}{v}" for k, v in sorted(params.items()))
    expected = hmac.new(
        settings.twilio_auth_token.encode(),
        (url + sorted_params).encode(),
        hashlib.sha1,
    ).digest()
    import base64
    return base64.b64encode(expected).decode() == signature


# ─────────────────────────────────────────────────────────────
#  Meta Cloud API Sender
# ─────────────────────────────────────────────────────────────

async def _send_meta(to_phone: str, body: str):
    """Send a WhatsApp message via Meta Cloud API."""
    if not settings.meta_whatsapp_token:
        logger.warning("Meta WhatsApp token not configured – skipping send")
        return
    url = f"https://graph.facebook.com/v18.0/{settings.meta_phone_number_id}/messages"
    payload = {
        "messaging_product": "whatsapp",
        "to": to_phone.replace("whatsapp:", ""),
        "type": "text",
        "text": {"body": body},
    }
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            url,
            json=payload,
            headers={"Authorization": f"Bearer {settings.meta_whatsapp_token}"},
        )
    if resp.status_code != 200:
        logger.error(f"Meta send failed: {resp.status_code} {resp.text}")
    else:
        logger.info(f"Meta message sent to {to_phone}")
