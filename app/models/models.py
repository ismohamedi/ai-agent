"""
SQLAlchemy ORM models for the AI Agent Hub.
"""
from datetime import datetime
from typing import Optional
import uuid

from sqlalchemy import (
    String, Text, DateTime, Boolean, ForeignKey, Enum as SAEnum
)
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
import enum



from sqlalchemy.ext.declarative import declared_attr

class Base(DeclarativeBase):
    pass

class BaseModel(Base):
    __abstract__ = True
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class MessageStatus(str, enum.Enum):
    received = "received"
    processing = "processing"
    replied = "replied"
    failed = "failed"


class MeetingStatus(str, enum.Enum):
    scheduled = "scheduled"
    in_progress = "in_progress"
    completed = "completed"
    cancelled = "cancelled"


class ReminderStatus(str, enum.Enum):
    pending = "pending"
    sent = "sent"
    dismissed = "dismissed"


# ─────────────────────────────────────────────────────────────
#  WhatsApp Conversations
# ─────────────────────────────────────────────────────────────

class WhatsAppConversation(BaseModel):
    """Tracks per-contact conversation state and history."""
    __tablename__ = "whatsapp_conversations"

    # id, created_at, updated_at from BaseModel
    contact_phone: Mapped[str] = mapped_column(String(30), unique=True, index=True)
    contact_name: Mapped[Optional[str]] = mapped_column(String(200))
    system_prompt: Mapped[Optional[str]] = mapped_column(Text)           # custom persona
    history: Mapped[list] = mapped_column(JSONB, default=list)           # [{role, content}]
    auto_reply_enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    messages: Mapped[list["WhatsAppMessage"]] = relationship(back_populates="conversation")


class WhatsAppMessage(BaseModel):
    __tablename__ = "whatsapp_messages"

    # id, created_at, updated_at from BaseModel
    conversation_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("whatsapp_conversations.id"))
    direction: Mapped[str] = mapped_column(String(10))   # "inbound" | "outbound"
    body: Mapped[str] = mapped_column(Text)
    wa_message_id: Mapped[Optional[str]] = mapped_column(String(100))
    status: Mapped[MessageStatus] = mapped_column(SAEnum(MessageStatus), default=MessageStatus.received)

    conversation: Mapped["WhatsAppConversation"] = relationship(back_populates="messages")


# ─────────────────────────────────────────────────────────────
#  Meetings
# ─────────────────────────────────────────────────────────────

class Meeting(BaseModel):
    __tablename__ = "meetings"

    # id, created_at, updated_at from BaseModel
    platform: Mapped[str] = mapped_column(String(20))   # zoom | teams | google_meet
    external_id: Mapped[Optional[str]] = mapped_column(String(200))
    title: Mapped[Optional[str]] = mapped_column(String(500))
    join_url: Mapped[Optional[str]] = mapped_column(Text)
    host_email: Mapped[Optional[str]] = mapped_column(String(200))
    attendees: Mapped[list] = mapped_column(JSONB, default=list)
    scheduled_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    ended_at: Mapped[Optional[datetime]] = mapped_column(DateTime)
    status: Mapped[MeetingStatus] = mapped_column(SAEnum(MeetingStatus), default=MeetingStatus.scheduled)
    raw_transcript: Mapped[Optional[str]] = mapped_column(Text)

    notes: Mapped[list["MeetingNote"]] = relationship(back_populates="meeting")


class MeetingNote(BaseModel):
    __tablename__ = "meeting_notes"

    # id, created_at, updated_at from BaseModel
    meeting_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("meetings.id"))
    summary: Mapped[Optional[str]] = mapped_column(Text)
    action_items: Mapped[list] = mapped_column(JSONB, default=list)
    key_decisions: Mapped[list] = mapped_column(JSONB, default=list)
    attendee_notes: Mapped[dict] = mapped_column(JSONB, default=dict)
    follow_ups: Mapped[list] = mapped_column(JSONB, default=list)
    raw_notes: Mapped[Optional[str]] = mapped_column(Text)
    generated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    meeting: Mapped["Meeting"] = relationship(back_populates="notes")


# ─────────────────────────────────────────────────────────────
#  CRM – Contacts & Reminders
# ─────────────────────────────────────────────────────────────

class Contact(BaseModel):
    __tablename__ = "contacts"

    # id, created_at, updated_at from BaseModel
    name: Mapped[str] = mapped_column(String(200))
    phone: Mapped[Optional[str]] = mapped_column(String(30))
    email: Mapped[Optional[str]] = mapped_column(String(200))
    company: Mapped[Optional[str]] = mapped_column(String(200))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    last_contacted_at: Mapped[Optional[datetime]] = mapped_column(DateTime)

    reminders: Mapped[list["Reminder"]] = relationship(back_populates="contact")


class Reminder(BaseModel):
    __tablename__ = "reminders"

    # id, created_at, updated_at from BaseModel
    contact_id: Mapped[Optional[uuid.UUID]] = mapped_column(ForeignKey("contacts.id"), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    message: Mapped[Optional[str]] = mapped_column(Text)
    remind_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    channels: Mapped[list] = mapped_column(JSONB, default=list)   # ["whatsapp","email","slack"]
    status: Mapped[ReminderStatus] = mapped_column(SAEnum(ReminderStatus), default=ReminderStatus.pending)
    recurrence: Mapped[Optional[str]] = mapped_column(String(50))  # "daily"|"weekly"|"monthly"|None

    contact: Mapped[Optional["Contact"]] = relationship(back_populates="reminders")
