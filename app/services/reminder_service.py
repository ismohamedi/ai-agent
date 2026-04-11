"""
Reminder & CRM Service
Uses APScheduler for background jobs.
Sends reminders via WhatsApp, email, and Slack.
"""
import logging
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional
import uuid

import httpx
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models.models import Reminder, Contact, ReminderStatus
from app.services.claude_service import draft_reminder_message
from app.utils.database import AsyncSessionLocal

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone="UTC")


# ─────────────────────────────────────────────────────────────
#  Scheduler lifecycle
# ─────────────────────────────────────────────────────────────

async def start_scheduler():
    scheduler.start()
    # Re-schedule any pending reminders from DB on startup
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Reminder).where(
                Reminder.status == ReminderStatus.pending,
                Reminder.remind_at > datetime.utcnow(),
            )
        )
        reminders = result.scalars().all()
        for r in reminders:
            _schedule_reminder_job(r)
    logger.info(f"Scheduler started, {len(reminders) if 'reminders' in dir() else 0} reminders loaded")


async def stop_scheduler():
    scheduler.shutdown(wait=False)
    logger.info("Scheduler stopped")


# ─────────────────────────────────────────────────────────────
#  Reminder CRUD
# ─────────────────────────────────────────────────────────────

async def create_reminder(
    db: AsyncSession,
    title: str,
    remind_at: datetime,
    message: Optional[str] = None,
    channels: Optional[list[str]] = None,
    contact_id: Optional[uuid.UUID] = None,
    recurrence: Optional[str] = None,
) -> Reminder:
    reminder = Reminder(
        title=title,
        message=message,
        remind_at=remind_at,
        channels=channels or ["whatsapp"],
        contact_id=contact_id,
        recurrence=recurrence,
    )
    db.add(reminder)
    await db.flush()
    _schedule_reminder_job(reminder)
    logger.info(f"Reminder {reminder.id} created for {remind_at}")
    return reminder


async def list_reminders(db: AsyncSession, status: Optional[str] = None) -> list[Reminder]:
    q = select(Reminder).order_by(Reminder.remind_at)
    if status:
        q = q.where(Reminder.status == status)
    result = await db.execute(q)
    return result.scalars().all()


async def dismiss_reminder(db: AsyncSession, reminder_id: uuid.UUID) -> bool:
    result = await db.execute(select(Reminder).where(Reminder.id == reminder_id))
    r = result.scalar_one_or_none()
    if not r:
        return False
    r.status = ReminderStatus.dismissed
    scheduler.remove_job(str(reminder_id), ignore_exceptions=True)
    return True


# ─────────────────────────────────────────────────────────────
#  Scheduler jobs
# ─────────────────────────────────────────────────────────────

def _schedule_reminder_job(reminder: Reminder):
    """Add a one-time (or recurring) job to APScheduler."""
    job_id = str(reminder.id)
    if reminder.recurrence == "daily":
        trigger = CronTrigger(
            hour=reminder.remind_at.hour,
            minute=reminder.remind_at.minute,
        )
    elif reminder.recurrence == "weekly":
        trigger = CronTrigger(
            day_of_week=reminder.remind_at.weekday(),
            hour=reminder.remind_at.hour,
            minute=reminder.remind_at.minute,
        )
    elif reminder.recurrence == "monthly":
        trigger = CronTrigger(
            day=reminder.remind_at.day,
            hour=reminder.remind_at.hour,
            minute=reminder.remind_at.minute,
        )
    else:
        trigger = DateTrigger(run_date=reminder.remind_at)

    scheduler.add_job(
        _fire_reminder,
        trigger=trigger,
        id=job_id,
        args=[str(reminder.id)],
        replace_existing=True,
        misfire_grace_time=300,
    )


async def _fire_reminder(reminder_id: str):
    """Execute when a reminder fires."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Reminder).where(Reminder.id == uuid.UUID(reminder_id))
        )
        reminder = result.scalar_one_or_none()
        if not reminder or reminder.status != ReminderStatus.pending:
            return

        # Fetch contact info if linked
        contact = None
        if reminder.contact_id:
            cr = await db.execute(select(Contact).where(Contact.id == reminder.contact_id))
            contact = cr.scalar_one_or_none()

        # Draft AI message
        contact_name = contact.name if contact else "Customer"
        draft = await draft_reminder_message(
            contact_name=contact_name,
            reminder_title=reminder.title,
            contact_notes=contact.notes if contact else None,
            channel=reminder.channels[0] if reminder.channels else "whatsapp",
        )

        # Deliver on each channel
        for channel in reminder.channels:
            try:
                if channel == "whatsapp" and contact and contact.phone:
                    from app.services.whatsapp_service import _send_meta, _send_twilio
                    await _send_twilio(contact.phone, draft)
                elif channel == "email" and contact and contact.email:
                    await _send_email(
                        to=contact.email,
                        subject=f"Reminder: {reminder.title}",
                        body=draft,
                    )
                elif channel == "slack":
                    await _send_slack(f"*Reminder: {reminder.title}*\n{draft}")
            except Exception as e:
                logger.error(f"Reminder delivery failed on {channel}: {e}")

        # Mark sent (non-recurring) or keep pending (recurring)
        if not reminder.recurrence:
            reminder.status = ReminderStatus.sent

        # Update last_contacted_at on contact
        if contact:
            contact.last_contacted_at = datetime.utcnow()

        await db.commit()
        logger.info(f"Reminder {reminder_id} fired for {contact_name}")


# ─────────────────────────────────────────────────────────────
#  Delivery channels
# ─────────────────────────────────────────────────────────────

async def _send_email(to: str, subject: str, body: str):
    """Send reminder via SMTP."""
    if not settings.smtp_user:
        logger.warning("SMTP not configured")
        return
    msg = MIMEMultipart()
    msg["From"] = settings.smtp_user
    msg["To"] = to
    msg["Subject"] = subject
    msg.attach(MIMEText(body, "plain"))
    try:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port) as server:
            server.starttls()
            server.login(settings.smtp_user, settings.smtp_password)
            server.sendmail(settings.smtp_user, to, msg.as_string())
        logger.info(f"Email sent to {to}")
    except Exception as e:
        logger.error(f"SMTP error: {e}")


async def _send_slack(text: str):
    """Post reminder to Slack webhook."""
    if not settings.slack_webhook_url:
        return
    async with httpx.AsyncClient() as client:
        await client.post(settings.slack_webhook_url, json={"text": text})
    logger.info("Slack reminder sent")
