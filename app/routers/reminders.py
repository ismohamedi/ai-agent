"""
Reminders & CRM Router
Manage contacts and call reminders.
"""
import logging
from datetime import datetime
from typing import Optional
import uuid

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.models import Contact, Reminder
from app.services.reminder_service import (
    create_reminder, list_reminders, dismiss_reminder
)
from app.utils.database import get_db

router = APIRouter()
logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────
#  Contacts
# ─────────────────────────────────────────────────────────────

class ContactCreate(BaseModel):
    name: str
    phone: Optional[str] = None
    email: Optional[str] = None
    company: Optional[str] = None
    notes: Optional[str] = None


@router.post("/contacts", status_code=201)
async def create_contact(body: ContactCreate, db: AsyncSession = Depends(get_db)):
    contact = Contact(**body.model_dump())
    db.add(contact)
    await db.flush()
    return {"id": str(contact.id), "name": contact.name}


@router.get("/contacts")
async def list_contacts(db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Contact).order_by(Contact.name))
    contacts = result.scalars().all()
    return [
        {
            "id": str(c.id),
            "name": c.name,
            "phone": c.phone,
            "email": c.email,
            "company": c.company,
            "last_contacted_at": c.last_contacted_at,
        }
        for c in contacts
    ]


@router.get("/contacts/{contact_id}")
async def get_contact(contact_id: uuid.UUID, db: AsyncSession = Depends(get_db)):
    result = await db.execute(select(Contact).where(Contact.id == contact_id))
    c = result.scalar_one_or_none()
    if not c:
        raise HTTPException(404, "Contact not found")
    return {
        "id": str(c.id), "name": c.name, "phone": c.phone,
        "email": c.email, "company": c.company, "notes": c.notes,
        "last_contacted_at": c.last_contacted_at,
    }


# ─────────────────────────────────────────────────────────────
#  Reminders
# ─────────────────────────────────────────────────────────────

class ReminderCreate(BaseModel):
    title: str
    remind_at: datetime
    message: Optional[str] = None
    channels: Optional[list[str]] = ["whatsapp"]
    contact_id: Optional[uuid.UUID] = None
    recurrence: Optional[str] = None   # daily | weekly | monthly | None


@router.post("/", status_code=201)
async def create_reminder_endpoint(
    body: ReminderCreate,
    db: AsyncSession = Depends(get_db),
):
    """
    Create a reminder. Will be delivered automatically at remind_at.

    Example: remind to call John every Monday at 9am via WhatsApp.
    """
    reminder = await create_reminder(
        db=db,
        title=body.title,
        remind_at=body.remind_at,
        message=body.message,
        channels=body.channels,
        contact_id=body.contact_id,
        recurrence=body.recurrence,
    )
    return {
        "id": str(reminder.id),
        "title": reminder.title,
        "remind_at": reminder.remind_at,
        "status": reminder.status,
        "channels": reminder.channels,
    }


@router.get("/")
async def list_reminders_endpoint(
    status: Optional[str] = None,
    db: AsyncSession = Depends(get_db),
):
    reminders = await list_reminders(db, status=status)
    return [
        {
            "id": str(r.id),
            "title": r.title,
            "remind_at": r.remind_at,
            "status": r.status,
            "channels": r.channels,
            "recurrence": r.recurrence,
        }
        for r in reminders
    ]


@router.delete("/{reminder_id}")
async def dismiss_reminder_endpoint(
    reminder_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
):
    success = await dismiss_reminder(db, reminder_id)
    if not success:
        raise HTTPException(404, "Reminder not found")
    return {"status": "dismissed"}


@router.post("/{reminder_id}/test-fire")
async def test_fire_reminder(reminder_id: uuid.UUID):
    """Immediately fire a reminder for testing purposes."""
    from app.services.reminder_service import _fire_reminder
    await _fire_reminder(str(reminder_id))
    return {"status": "fired"}
