"""
Meetings Router
REST endpoints for meeting management, transcript ingestion, and AI notes.
"""
import logging
from datetime import datetime
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.meeting_service import (
    create_meeting, get_meeting, list_meetings,
    process_transcript, append_live_notes,
    fetch_zoom_meetings, fetch_zoom_transcript,
    fetch_teams_transcripts,
)
from app.utils.database import get_db

router = APIRouter()
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
#  Pydantic schemas
# ─────────────────────────────────────────────────────────────

class MeetingCreate(BaseModel):
    platform: str                       # zoom | teams | google_meet
    title: Optional[str] = None
    join_url: Optional[str] = None
    external_id: Optional[str] = None
    host_email: Optional[str] = None
    attendees: Optional[list] = None
    scheduled_at: Optional[datetime] = None


class TranscriptUpload(BaseModel):
    transcript: str


class LiveChunk(BaseModel):
    chunk: str


class MeetingResponse(BaseModel):
    id: str
    platform: str
    title: Optional[str]
    join_url: Optional[str]
    status: str
    scheduled_at: Optional[datetime]
    created_at: datetime

    class Config:
        from_attributes = True


# ─────────────────────────────────────────────────────────────
#  Endpoints
# ─────────────────────────────────────────────────────────────

@router.post("/", response_model=MeetingResponse, status_code=201)
async def create_meeting_endpoint(
    body: MeetingCreate,
    db: AsyncSession = Depends(get_db),
):
    """Register a meeting so the agent can track and take notes."""
    meeting = await create_meeting(
        db=db,
        platform=body.platform,
        title=body.title,
        join_url=body.join_url,
        external_id=body.external_id,
        host_email=body.host_email,
        attendees=body.attendees,
        scheduled_at=body.scheduled_at,
    )
    return meeting


@router.get("/")
async def list_meetings_endpoint(db: AsyncSession = Depends(get_db)):
    """List all tracked meetings."""
    meetings = await list_meetings(db)
    return [
        {
            "id": str(m.id),
            "platform": m.platform,
            "title": m.title,
            "status": m.status,
            "scheduled_at": m.scheduled_at,
        }
        for m in meetings
    ]


@router.get("/{meeting_id}")
async def get_meeting_endpoint(
    meeting_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Get a meeting with its notes."""
    meeting = await get_meeting(db, meeting_id)
    if not meeting:
        raise HTTPException(404, "Meeting not found")
    return {
        "id": str(meeting.id),
        "platform": meeting.platform,
        "title": meeting.title,
        "status": meeting.status,
        "join_url": meeting.join_url,
        "attendees": meeting.attendees,
        "scheduled_at": meeting.scheduled_at,
        "started_at": meeting.started_at,
        "ended_at": meeting.ended_at,
        "notes": [
            {
                "summary": n.summary,
                "action_items": n.action_items,
                "key_decisions": n.key_decisions,
                "follow_ups": n.follow_ups,
                "attendee_notes": n.attendee_notes,
            }
            for n in meeting.notes
        ],
    }


@router.post("/{meeting_id}/transcript")
async def upload_transcript(
    meeting_id: uuid.UUID,
    body: TranscriptUpload,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
):
    """
    Upload a full meeting transcript.
    Claude will summarize it and generate structured notes.
    """
    note = await process_transcript(db, meeting_id, body.transcript)
    return {
        "status": "notes_generated",
        "summary": note.summary,
        "action_items": note.action_items,
        "key_decisions": note.key_decisions,
    }


@router.post("/{meeting_id}/live-notes")
async def live_notes(
    meeting_id: uuid.UUID,
    body: LiveChunk,
    db: AsyncSession = Depends(get_db),
):
    """
    Append a live transcript chunk to the rolling meeting notes.
    Call this every 30-60 seconds during a meeting.
    """
    updated = await append_live_notes(db, meeting_id, body.chunk)
    return {"status": "updated", "notes_preview": updated[:500]}


# ─────────────────────────────────────────────────────────────
#  Platform-specific sync endpoints
# ─────────────────────────────────────────────────────────────

@router.get("/zoom/upcoming")
async def zoom_upcoming():
    """Fetch upcoming Zoom meetings from the Zoom API."""
    meetings = await fetch_zoom_meetings()
    return {"meetings": meetings}


@router.post("/zoom/{zoom_meeting_id}/fetch-transcript")
async def zoom_fetch_and_process(
    zoom_meeting_id: str,
    db: AsyncSession = Depends(get_db),
):
    """
    Fetch the cloud recording transcript from Zoom and process it.
    You must first create a meeting record with the zoom external_id.
    """
    transcript = await fetch_zoom_transcript(zoom_meeting_id)
    if not transcript:
        raise HTTPException(404, "Transcript not available yet")

    # Find meeting by external_id
    from sqlalchemy import select
    from app.models.models import Meeting
    result = await db.execute(
        select(Meeting).where(Meeting.external_id == zoom_meeting_id)
    )
    meeting = result.scalar_one_or_none()
    if not meeting:
        raise HTTPException(404, "Meeting record not found. Create it first via POST /meetings/")

    note = await process_transcript(db, meeting.id, transcript)
    return {"status": "processed", "summary": note.summary}


@router.post("/teams/{meeting_id}/fetch-transcript")
async def teams_fetch_transcript(
    meeting_id: str,
    user_id: str,
    db: AsyncSession = Depends(get_db),
):
    """Fetch and process a Teams meeting transcript."""
    transcript = await fetch_teams_transcripts(meeting_id, user_id)
    if not transcript:
        raise HTTPException(404, "Teams transcript not available")

    from sqlalchemy import select
    from app.models.models import Meeting
    result = await db.execute(
        select(Meeting).where(Meeting.external_id == meeting_id)
    )
    meeting = result.scalar_one_or_none()
    if not meeting:
        raise HTTPException(404, "Meeting record not found")

    note = await process_transcript(db, meeting.id, transcript)
    return {"status": "processed", "summary": note.summary}
