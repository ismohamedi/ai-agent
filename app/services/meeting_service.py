"""
Meeting Service
Integrates with Zoom, Microsoft Teams, and Google Meet.
Handles meeting lifecycle, transcript collection, and AI note-taking.
"""
import logging
from datetime import datetime
from typing import Optional
import uuid

import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.config import settings
from app.models.models import Meeting, MeetingNote, MeetingStatus
from app.services.claude_service import summarize_meeting, take_incremental_notes

logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
#  Meeting CRUD
# ─────────────────────────────────────────────────────────────

async def create_meeting(
    db: AsyncSession,
    platform: str,
    title: Optional[str] = None,
    join_url: Optional[str] = None,
    external_id: Optional[str] = None,
    host_email: Optional[str] = None,
    attendees: Optional[list] = None,
    scheduled_at: Optional[datetime] = None,
) -> Meeting:
    meeting = Meeting(
        platform=platform,
        title=title,
        join_url=join_url,
        external_id=external_id,
        host_email=host_email,
        attendees=attendees or [],
        scheduled_at=scheduled_at,
    )
    db.add(meeting)
    await db.flush()
    logger.info(f"Meeting created: {meeting.id} [{platform}]")
    return meeting


async def get_meeting(db: AsyncSession, meeting_id: uuid.UUID) -> Optional[Meeting]:
    result = await db.execute(select(Meeting).where(Meeting.id == meeting_id))
    return result.scalar_one_or_none()


async def list_meetings(db: AsyncSession, limit: int = 50) -> list[Meeting]:
    result = await db.execute(
        select(Meeting).order_by(Meeting.created_at.desc()).limit(limit)
    )
    return result.scalars().all()


# ─────────────────────────────────────────────────────────────
#  Transcript processing
# ─────────────────────────────────────────────────────────────

async def process_transcript(
    db: AsyncSession,
    meeting_id: uuid.UUID,
    transcript: str,
) -> MeetingNote:
    """Run Claude summarization on a meeting transcript and save notes."""
    meeting = await get_meeting(db, meeting_id)
    if not meeting:
        raise ValueError(f"Meeting {meeting_id} not found")

    meeting.raw_transcript = transcript
    meeting.status = MeetingStatus.completed
    meeting.ended_at = datetime.utcnow()

    structured = await summarize_meeting(
        transcript=transcript,
        meeting_title=meeting.title,
        attendees=[a.get("name", a.get("email", "")) for a in (meeting.attendees or [])],
    )

    note = MeetingNote(
        meeting_id=meeting.id,
        summary=structured.get("summary", ""),
        action_items=structured.get("action_items", []),
        key_decisions=structured.get("key_decisions", []),
        follow_ups=structured.get("follow_ups", []),
        attendee_notes=structured.get("attendee_notes", {}),
        raw_notes=transcript,
    )
    db.add(note)
    await db.flush()
    logger.info(f"Meeting notes saved for {meeting_id}")
    return note


async def append_live_notes(
    db: AsyncSession,
    meeting_id: uuid.UUID,
    new_chunk: str,
) -> str:
    """Update rolling live notes for an in-progress meeting."""
    meeting = await get_meeting(db, meeting_id)
    if not meeting:
        raise ValueError(f"Meeting {meeting_id} not found")

    existing = meeting.raw_transcript or ""
    updated = await take_incremental_notes(new_chunk, existing)
    meeting.raw_transcript = updated
    meeting.status = MeetingStatus.in_progress
    if not meeting.started_at:
        meeting.started_at = datetime.utcnow()
    return updated


# ─────────────────────────────────────────────────────────────
#  Zoom API helpers
# ─────────────────────────────────────────────────────────────

async def _get_zoom_token() -> str:
    """Get Zoom Server-to-Server OAuth token."""
    url = "https://zoom.us/oauth/token?grant_type=account_credentials"
    url += f"&account_id={settings.zoom_account_id}"
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            url,
            auth=(settings.zoom_client_id, settings.zoom_client_secret),
        )
    resp.raise_for_status()
    return resp.json()["access_token"]


async def fetch_zoom_transcript(zoom_meeting_id: str) -> Optional[str]:
    """
    Fetch cloud recording transcript from Zoom.
    Returns the VTT transcript text or None if not available.
    """
    try:
        token = await _get_zoom_token()
        async with httpx.AsyncClient() as client:
            # Get recordings list
            resp = await client.get(
                f"https://api.zoom.us/v2/meetings/{zoom_meeting_id}/recordings",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            # Find transcript file
            for f in data.get("recording_files", []):
                if f.get("file_type") == "TRANSCRIPT":
                    dl_url = f["download_url"] + f"?access_token={token}"
                    tr = await client.get(dl_url)
                    return tr.text
    except Exception as e:
        logger.error(f"Zoom transcript fetch error: {e}")
    return None


async def fetch_zoom_meetings(page_size: int = 10) -> list[dict]:
    """List upcoming Zoom meetings."""
    try:
        token = await _get_zoom_token()
        async with httpx.AsyncClient() as client:
            resp = await client.get(
                "https://api.zoom.us/v2/users/me/meetings",
                params={"type": "upcoming", "page_size": page_size},
                headers={"Authorization": f"Bearer {token}"},
            )
            resp.raise_for_status()
            return resp.json().get("meetings", [])
    except Exception as e:
        logger.error(f"Zoom meetings fetch error: {e}")
        return []


# ─────────────────────────────────────────────────────────────
#  Microsoft Teams API helpers
# ─────────────────────────────────────────────────────────────

async def _get_ms_token() -> str:
    """Get Microsoft Graph API token via client credentials."""
    url = f"https://login.microsoftonline.com/{settings.ms_tenant_id}/oauth2/v2.0/token"
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            url,
            data={
                "grant_type": "client_credentials",
                "client_id": settings.ms_client_id,
                "client_secret": settings.ms_client_secret,
                "scope": "https://graph.microsoft.com/.default",
            },
        )
    resp.raise_for_status()
    return resp.json()["access_token"]


async def fetch_teams_transcripts(meeting_id: str, user_id: str) -> Optional[str]:
    """Fetch Teams meeting transcript via Microsoft Graph."""
    try:
        token = await _get_ms_token()
        async with httpx.AsyncClient() as client:
            # List transcripts
            resp = await client.get(
                f"https://graph.microsoft.com/v1.0/users/{user_id}/onlineMeetings/{meeting_id}/transcripts",
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code != 200:
                return None
            items = resp.json().get("value", [])
            if not items:
                return None
            transcript_id = items[0]["id"]
            # Download transcript content
            tr_resp = await client.get(
                f"https://graph.microsoft.com/v1.0/users/{user_id}/onlineMeetings/{meeting_id}/transcripts/{transcript_id}/content?$format=text/vtt",
                headers={"Authorization": f"Bearer {token}"},
            )
            return tr_resp.text
    except Exception as e:
        logger.error(f"Teams transcript fetch error: {e}")
        return None


# ─────────────────────────────────────────────────────────────
#  Google Meet (via Workspace API / Transcript)
# ─────────────────────────────────────────────────────────────

async def fetch_google_meet_transcript(meeting_space_id: str, access_token: str) -> Optional[str]:
    """
    Fetch Google Meet transcript. Requires Google Workspace with transcription enabled.
    access_token: OAuth2 token with Meet API scope.
    """
    try:
        async with httpx.AsyncClient() as client:
            # List transcripts for the meeting space
            resp = await client.get(
                f"https://meet.googleapis.com/v2/conferenceRecords/{meeting_space_id}/transcripts",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if resp.status_code != 200:
                logger.warning(f"Google Meet transcript not available: {resp.status_code}")
                return None
            items = resp.json().get("transcripts", [])
            if not items:
                return None
            # Collect entries from the first transcript
            transcript_name = items[0]["name"]
            entries_resp = await client.get(
                f"https://meet.googleapis.com/v2/{transcript_name}/entries",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if entries_resp.status_code != 200:
                return None
            entries = entries_resp.json().get("transcriptEntries", [])
            lines = []
            for e in entries:
                speaker = e.get("participant", {}).get("displayName", "Unknown")
                text = e.get("text", "")
                lines.append(f"{speaker}: {text}")
            return "\n".join(lines)
    except Exception as e:
        logger.error(f"Google Meet transcript error: {e}")
        return None
