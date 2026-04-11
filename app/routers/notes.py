"""
Notes Router
Query, search, and export meeting notes.
"""
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc

from app.models.models import MeetingNote, Meeting
from app.utils.database import get_db

router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/")
async def list_notes(
    limit: int = Query(20, le=100),
    db: AsyncSession = Depends(get_db),
):
    """List all meeting notes, most recent first."""
    result = await db.execute(
        select(MeetingNote)
        .order_by(desc(MeetingNote.generated_at))
        .limit(limit)
    )
    notes = result.scalars().all()
    return [
        {
            "id": str(n.id),
            "meeting_id": str(n.meeting_id),
            "summary": n.summary,
            "action_items": n.action_items,
            "key_decisions": n.key_decisions,
            "follow_ups": n.follow_ups,
            "generated_at": n.generated_at,
        }
        for n in notes
    ]


@router.get("/{note_id}")
async def get_note(note_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    """Get full note details."""
    result = await db.execute(select(MeetingNote).where(MeetingNote.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(404, "Note not found")
    return {
        "id": str(note.id),
        "meeting_id": str(note.meeting_id),
        "summary": note.summary,
        "action_items": note.action_items,
        "key_decisions": note.key_decisions,
        "follow_ups": note.follow_ups,
        "attendee_notes": note.attendee_notes,
        "raw_notes": note.raw_notes,
        "generated_at": note.generated_at,
    }


@router.get("/{note_id}/export/markdown", response_class=PlainTextResponse)
async def export_note_markdown(
    note_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    """Export meeting notes as Markdown."""
    result = await db.execute(select(MeetingNote).where(MeetingNote.id == note_id))
    note = result.scalar_one_or_none()
    if not note:
        raise HTTPException(404, "Note not found")

    # Get meeting title
    mr = await db.execute(select(Meeting).where(Meeting.id == note.meeting_id))
    meeting = mr.scalar_one_or_none()
    title = meeting.title or "Meeting" if meeting else "Meeting"

    lines = [
        f"# {title}",
        f"*Generated: {note.generated_at.strftime('%Y-%m-%d %H:%M UTC')}*",
        "",
        "## Summary",
        note.summary or "",
        "",
    ]

    if note.key_decisions:
        lines += ["## Key Decisions", ""]
        for d in note.key_decisions:
            lines.append(f"- ✓ {d}")
        lines.append("")

    if note.action_items:
        lines += ["## Action Items", ""]
        for a in note.action_items:
            owner = a.get("owner", "TBD")
            task = a.get("task", "")
            due = a.get("due", "")
            due_str = f" *(due: {due})*" if due else ""
            lines.append(f"- [ ] **{owner}**: {task}{due_str}")
        lines.append("")

    if note.follow_ups:
        lines += ["## Follow-ups", ""]
        for f in note.follow_ups:
            lines.append(f"- {f}")
        lines.append("")

    if note.attendee_notes:
        lines += ["## Attendee Notes", ""]
        for person, contrib in note.attendee_notes.items():
            lines.append(f"**{person}**: {contrib}")
        lines.append("")

    return "\n".join(lines)
