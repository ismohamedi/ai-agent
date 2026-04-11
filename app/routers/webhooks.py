"""
Webhooks Router
Handles platform event callbacks:
  - Zoom: meeting.ended → auto-fetch transcript and generate notes
  - Teams: call ended → auto-fetch transcript
  - Google Calendar: push notifications for new meetings
"""
import hashlib
import hmac
import logging
from datetime import datetime

from fastapi import APIRouter, Request, HTTPException, Depends, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.services.meeting_service import (
    create_meeting, process_transcript, fetch_zoom_transcript,
    fetch_teams_transcripts,
)
from app.utils.database import get_db

router = APIRouter()
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
#  Zoom Event Webhook
# ─────────────────────────────────────────────────────────────

@router.post("/zoom")
async def zoom_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    Zoom sends events here. Configure in Zoom App Marketplace:
      POST https://your-domain.com/webhooks/zoom
    Subscribe to: meeting.ended, recording.completed
    """
    # Validate Zoom signature
    body_bytes = await request.body()
    ts = request.headers.get("x-zm-request-timestamp", "")
    sig = request.headers.get("x-zm-signature", "")
    if settings.zoom_webhook_secret_token and ts and sig:
        message = f"v0:{ts}:{body_bytes.decode()}"
        expected = "v0=" + hmac.new(
            settings.zoom_webhook_secret_token.encode(),
            message.encode(),
            hashlib.sha256,
        ).hexdigest()
        if not hmac.compare_digest(expected, sig):
            raise HTTPException(403, "Invalid Zoom signature")

    payload = await request.json()
    event = payload.get("event", "")
    logger.info(f"Zoom event: {event}")

    # URL validation challenge
    if event == "endpoint.url_validation":
        token = payload["payload"]["plainToken"]
        encrypted = hmac.new(
            settings.zoom_webhook_secret_token.encode(),
            token.encode(),
            hashlib.sha256,
        ).hexdigest()
        return {"plainToken": token, "encryptedToken": encrypted}

    if event == "meeting.ended":
        meeting_obj = payload.get("payload", {}).get("object", {})
        zoom_meeting_id = str(meeting_obj.get("id", ""))
        topic = meeting_obj.get("topic")
        host_email = meeting_obj.get("host_email")

        # Create a meeting record
        meeting = await create_meeting(
            db=db,
            platform="zoom",
            title=topic,
            external_id=zoom_meeting_id,
            host_email=host_email,
        )

        # Schedule background transcript fetch (recordings may take a few mins)
        background_tasks.add_task(
            _deferred_zoom_transcript, str(meeting.id), zoom_meeting_id
        )

    if event == "recording.completed":
        meeting_obj = payload.get("payload", {}).get("object", {})
        zoom_meeting_id = str(meeting_obj.get("id", ""))
        background_tasks.add_task(
            _deferred_zoom_transcript, None, zoom_meeting_id, db
        )

    return {"status": "received"}


async def _deferred_zoom_transcript(meeting_id_str, zoom_meeting_id: str, db=None):
    """Background task: wait and then fetch Zoom transcript."""
    import asyncio
    await asyncio.sleep(60)  # Zoom recordings take ~1 min to process
    from app.utils.database import AsyncSessionLocal
    from sqlalchemy import select
    from app.models.models import Meeting as MeetingModel

    async with AsyncSessionLocal() as session:
        if meeting_id_str:
            import uuid
            mid = uuid.UUID(meeting_id_str)
        else:
            result = await session.execute(
                select(MeetingModel).where(MeetingModel.external_id == zoom_meeting_id)
            )
            m = result.scalar_one_or_none()
            if not m:
                logger.warning(f"No meeting record for Zoom ID {zoom_meeting_id}")
                return
            mid = m.id

        transcript = await fetch_zoom_transcript(zoom_meeting_id)
        if transcript:
            await process_transcript(session, mid, transcript)
            await session.commit()
            logger.info(f"Auto-processed Zoom transcript for meeting {mid}")
        else:
            logger.warning(f"No transcript yet for Zoom meeting {zoom_meeting_id}")


# ─────────────────────────────────────────────────────────────
#  Microsoft Teams Webhook
# ─────────────────────────────────────────────────────────────

@router.post("/teams")
async def teams_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    Microsoft Teams change notification webhook.
    Register via Microsoft Graph subscriptions API.
    """
    # Handle validation token (Graph API sends this on subscription creation)
    params = request.query_params
    if "validationToken" in params:
        return params["validationToken"]

    payload = await request.json()
    for notification in payload.get("value", []):
        resource = notification.get("resource", "")
        change_type = notification.get("changeType", "")
        logger.info(f"Teams notification: {change_type} {resource}")

        if change_type == "updated" and "onlineMeetings" in resource:
            # Extract meeting and user IDs from resource path
            parts = resource.split("/")
            try:
                user_id = parts[parts.index("users") + 1]
                meeting_id = parts[parts.index("onlineMeetings") + 1]
                background_tasks.add_task(
                    _process_teams_transcript, user_id, meeting_id
                )
            except (ValueError, IndexError):
                pass

    return {"status": "received"}


async def _process_teams_transcript(user_id: str, meeting_id: str):
    """Background: fetch and process Teams transcript."""
    from app.utils.database import AsyncSessionLocal
    from sqlalchemy import select
    from app.models.models import Meeting as MeetingModel

    async with AsyncSessionLocal() as session:
        transcript = await fetch_teams_transcripts(meeting_id, user_id)
        if not transcript:
            return
        result = await session.execute(
            select(MeetingModel).where(MeetingModel.external_id == meeting_id)
        )
        meeting = result.scalar_one_or_none()
        if not meeting:
            meeting = await create_meeting(
                session, platform="teams", external_id=meeting_id
            )
        await process_transcript(session, meeting.id, transcript)
        await session.commit()


# ─────────────────────────────────────────────────────────────
#  Google Calendar Push Notifications
# ─────────────────────────────────────────────────────────────

@router.post("/google/calendar")
async def google_calendar_push(
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    """
    Google Calendar push notifications.
    Set up via Google Calendar API watch() call.
    """
    channel_id = request.headers.get("X-Goog-Channel-ID")
    resource_state = request.headers.get("X-Goog-Resource-State")
    logger.info(f"Google Calendar push: channel={channel_id} state={resource_state}")

    if resource_state == "sync":
        return {"status": "sync_ack"}

    # For a full implementation, fetch the calendar event here
    # and create a meeting record if it's a new Google Meet event.
    return {"status": "received"}


@router.get("/google/callback")
async def google_oauth_callback(code: str, state: str = ""):
    """Google OAuth2 callback – exchanges code for tokens."""
    # In production, exchange code for credentials and store securely.
    return {"status": "oauth_callback_received", "code": code[:20] + "..."}
