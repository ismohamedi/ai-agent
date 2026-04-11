"""
Claude AI Service
The central brain: handles message generation, meeting summarization,
reminder drafting, and conversation memory management.
"""
import json
import logging
from typing import Optional

import anthropic

from app.config import settings

logger = logging.getLogger(__name__)

client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)

# ─────────────────────────────────────────────────────────────
#  Default agent persona
# ─────────────────────────────────────────────────────────────

DEFAULT_WHATSAPP_SYSTEM = """You are a helpful personal AI assistant responding on behalf of the user via WhatsApp.

Guidelines:
- Keep replies concise and conversational (WhatsApp style, not email style).
- Be professional yet friendly.
- If you don't know something specific, say so honestly and offer to help another way.
- If someone asks to speak to the real person, say: "I'll let them know you'd like to connect personally."
- Never pretend to be human — if directly asked, confirm you are an AI assistant.
- Always respond in the same language as the incoming message.
- Remember context from the conversation history."""


# ─────────────────────────────────────────────────────────────
#  WhatsApp Auto-Reply
# ─────────────────────────────────────────────────────────────

async def generate_whatsapp_reply(
    incoming_message: str,
    conversation_history: list[dict],
    contact_name: Optional[str] = None,
    custom_system_prompt: Optional[str] = None,
) -> str:
    """Generate a contextual WhatsApp reply using Claude."""
    system = custom_system_prompt or DEFAULT_WHATSAPP_SYSTEM
    if contact_name:
        system += f"\n\nYou are talking with: {contact_name}"

    # Build messages: history + new user message
    messages = list(conversation_history[-20:])  # keep last 20 turns
    messages.append({"role": "user", "content": incoming_message})

    try:
        response = await client.messages.create(
            model=settings.claude_model,
            max_tokens=500,
            system=system,
            messages=messages,
        )
        return response.content[0].text
    except Exception as e:
        logger.error(f"Claude WhatsApp reply error: {e}")
        return "I'm having trouble responding right now. Please try again shortly."


# ─────────────────────────────────────────────────────────────
#  Meeting Notes & Summarization
# ─────────────────────────────────────────────────────────────

MEETING_NOTES_SYSTEM = """You are an expert meeting analyst. You will be given a meeting transcript or raw notes.
Your job is to produce a structured meeting summary in JSON format.

Respond ONLY with valid JSON, no markdown fences, no extra text. Use this exact schema:
{
  "summary": "2-4 sentence executive summary",
  "key_decisions": ["decision 1", "decision 2"],
  "action_items": [
    {"owner": "person name or 'TBD'", "task": "what to do", "due": "date or 'ASAP' or null"}
  ],
  "follow_ups": ["topic needing follow-up 1"],
  "attendee_notes": {"Person Name": "their key contributions or commitments"},
  "sentiment": "positive|neutral|negative|mixed"
}"""


async def summarize_meeting(
    transcript: str,
    meeting_title: Optional[str] = None,
    attendees: Optional[list[str]] = None,
) -> dict:
    """Summarize a meeting transcript into structured notes."""
    context = ""
    if meeting_title:
        context += f"Meeting title: {meeting_title}\n"
    if attendees:
        context += f"Attendees: {', '.join(attendees)}\n"
    if context:
        context += "\n"

    prompt = f"{context}Transcript/Notes:\n{transcript}"

    try:
        response = await client.messages.create(
            model=settings.claude_model,
            max_tokens=2000,
            system=MEETING_NOTES_SYSTEM,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = response.content[0].text.strip()
        return json.loads(raw)
    except json.JSONDecodeError:
        logger.error("Claude returned non-JSON meeting notes")
        return {
            "summary": "Could not parse structured notes.",
            "key_decisions": [],
            "action_items": [],
            "follow_ups": [],
            "attendee_notes": {},
            "sentiment": "neutral",
        }
    except Exception as e:
        logger.error(f"Claude meeting summary error: {e}")
        raise


# ─────────────────────────────────────────────────────────────
#  Live Meeting Note-Taking (incremental)
# ─────────────────────────────────────────────────────────────

async def take_incremental_notes(
    new_transcript_chunk: str,
    existing_notes: str = "",
) -> str:
    """Append new chunk to rolling meeting notes."""
    system = (
        "You are a real-time meeting note-taker. "
        "Given existing notes and a new transcript chunk, update the notes concisely. "
        "Output only the updated running notes (bullet points). "
        "Mark action items with '→ ACTION:' and decisions with '✓ DECISION:'."
    )
    messages = [
        {
            "role": "user",
            "content": (
                f"Existing notes:\n{existing_notes or '(none yet)'}\n\n"
                f"New transcript chunk:\n{new_transcript_chunk}\n\n"
                "Update the notes:"
            ),
        }
    ]
    response = await client.messages.create(
        model=settings.claude_model,
        max_tokens=1000,
        system=system,
        messages=messages,
    )
    return response.content[0].text


# ─────────────────────────────────────────────────────────────
#  CRM Reminder Drafting
# ─────────────────────────────────────────────────────────────

async def draft_reminder_message(
    contact_name: str,
    reminder_title: str,
    contact_notes: Optional[str] = None,
    channel: str = "whatsapp",
) -> str:
    """Draft a personalized reminder message for a customer call."""
    system = (
        "You are a helpful business assistant. Draft a short, professional, "
        "friendly reminder message. "
        f"Channel: {channel}. "
        "Keep it brief and action-oriented. Do not add subject lines or greetings beyond what's natural."
    )
    context = f"Contact: {contact_name}\nReminder: {reminder_title}"
    if contact_notes:
        context += f"\nContext about contact: {contact_notes}"

    response = await client.messages.create(
        model=settings.claude_model,
        max_tokens=200,
        system=system,
        messages=[{"role": "user", "content": context}],
    )
    return response.content[0].text


# ─────────────────────────────────────────────────────────────
#  Generic Q&A (for webhooks / internal use)
# ─────────────────────────────────────────────────────────────

async def answer_question(question: str, context: str = "") -> str:
    """General-purpose Claude call."""
    messages = [{"role": "user", "content": f"{context}\n\n{question}".strip()}]
    response = await client.messages.create(
        model=settings.claude_model,
        max_tokens=1000,
        messages=messages,
    )
    return response.content[0].text
