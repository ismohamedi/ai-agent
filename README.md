# 🤖 AI Agent Hub

A full-stack AI agent that:
- **Answers your WhatsApp messages** automatically using Claude
- **Attends Zoom / Teams / Google Meet meetings** and generates structured notes
- **Reminds you to call customers** via WhatsApp, email, or Slack

Built with **FastAPI**, **SQLAlchemy (async)**, **APScheduler**, and **Anthropic Claude**.

---

## Architecture

```
┌─────────────┐    ┌──────────────────┐    ┌──────────────┐
│  WhatsApp   │◄──►│                  │◄──►│  Claude API  │
│ (Twilio /   │    │   AI Agent Hub   │    │  (Claude     │
│  Meta API)  │    │   (FastAPI)      │    │   Sonnet)    │
└─────────────┘    │                  │    └──────────────┘
                   │  ┌────────────┐  │
┌─────────────┐    │  │ APScheduler│  │    ┌──────────────┐
│  Zoom /     │◄──►│  │ (Reminders)│  │◄──►│  PostgreSQL  │
│  Teams /    │    │  └────────────┘  │    │  + Redis     │
│  Meet       │    │                  │    └──────────────┘
└─────────────┘    └──────────────────┘
```

---

## Quick Start

### 1. Clone and configure

```bash
git clone <repo>
cd ai-agent
cp .env.example .env
# Edit .env with your API keys
```

### 2. Start with Docker Compose

```bash
docker compose up -d
```

This starts:
- FastAPI agent on `http://localhost:8000`
- PostgreSQL on port 5432
- Redis on port 6379
- ngrok tunnel (set `NGROK_AUTHTOKEN` in `.env`)

### 3. Get your webhook URLs

```bash
python scripts/setup_webhooks.py
```

This prints all the webhook URLs to paste into each platform.

### 4. Open the API docs

```
http://localhost:8000/docs
```

---

## Manual Setup (without Docker)

```bash
# Create virtualenv
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate

# Install deps
pip install -r requirements.txt

# Start Postgres + Redis (or use Docker for just those)
docker compose up -d db redis

# Run migrations
alembic upgrade head

# Start the server
uvicorn app.main:app --reload
```

---

## Platform Configuration

### WhatsApp via Twilio

1. Create a Twilio account at [twilio.com](https://twilio.com)
2. Enable the WhatsApp Sandbox under **Messaging → Try it out → Send a WhatsApp message**
3. Set the webhook URL to: `https://YOUR_DOMAIN/webhooks/whatsapp/twilio`
4. Add to `.env`:
   ```
   TWILIO_ACCOUNT_SID=ACxxxx
   TWILIO_AUTH_TOKEN=xxxx
   TWILIO_WHATSAPP_NUMBER=whatsapp:+14155238886
   ```

### WhatsApp via Meta Cloud API (production)

1. Create a Meta App at [developers.facebook.com](https://developers.facebook.com)
2. Add the **WhatsApp** product
3. Set webhook URL: `https://YOUR_DOMAIN/webhooks/whatsapp/meta`
4. Set Verify Token to match `META_VERIFY_TOKEN` in `.env`
5. Subscribe to the `messages` webhook field

### Zoom

1. Create a Server-to-Server OAuth app at [marketplace.zoom.us](https://marketplace.zoom.us)
2. Add scopes: `meeting:read`, `recording:read`
3. Enable **Event Subscriptions** → add webhook: `https://YOUR_DOMAIN/webhooks/zoom`
4. Subscribe to: `meeting.ended`, `recording.completed`
5. Add credentials to `.env`

### Microsoft Teams

1. Register an app in [Azure AD](https://portal.azure.com)
2. Add Graph API permissions: `OnlineMeetings.Read.All`, `CallRecords.Read.All`
3. Create a Graph subscription pointing to: `https://YOUR_DOMAIN/webhooks/teams`
4. Add credentials to `.env`

### Google Meet

1. Create a project in [Google Cloud Console](https://console.cloud.google.com)
2. Enable **Google Meet API** and **Google Calendar API**
3. Create OAuth2 credentials, set redirect to: `https://YOUR_DOMAIN/webhooks/google/callback`
4. For server-side access, create a **Service Account** and download the JSON
5. Add credentials to `.env`

---

## API Reference

### WhatsApp

| Method | Path | Description |
|--------|------|-------------|
| POST | `/webhooks/whatsapp/twilio` | Twilio inbound messages |
| GET/POST | `/webhooks/whatsapp/meta` | Meta Cloud API webhook |
| POST | `/webhooks/whatsapp/send` | Manually send a message |

### Meetings

| Method | Path | Description |
|--------|------|-------------|
| POST | `/meetings/` | Register a meeting |
| GET | `/meetings/` | List all meetings |
| GET | `/meetings/{id}` | Get meeting + notes |
| POST | `/meetings/{id}/transcript` | Upload transcript for AI summarization |
| POST | `/meetings/{id}/live-notes` | Append live transcript chunk |
| GET | `/meetings/zoom/upcoming` | Fetch upcoming Zoom meetings |
| POST | `/meetings/zoom/{zoom_id}/fetch-transcript` | Auto-fetch Zoom transcript |

### Reminders & CRM

| Method | Path | Description |
|--------|------|-------------|
| POST | `/reminders/contacts` | Create a contact |
| GET | `/reminders/contacts` | List contacts |
| POST | `/reminders/` | Create a reminder |
| GET | `/reminders/` | List reminders |
| DELETE | `/reminders/{id}` | Dismiss a reminder |
| POST | `/reminders/{id}/test-fire` | Immediately fire a reminder |

### Notes

| Method | Path | Description |
|--------|------|-------------|
| GET | `/notes/` | List all meeting notes |
| GET | `/notes/{id}` | Get a specific note |
| GET | `/notes/{id}/export/markdown` | Export note as Markdown |

---

## Usage Examples

### Create a customer call reminder

```bash
# First create a contact
curl -X POST http://localhost:8000/reminders/contacts \
  -H "Content-Type: application/json" \
  -d '{"name": "John Doe", "phone": "+255712345678", "email": "john@example.com", "company": "Acme Ltd"}'

# Then create a reminder (recurring every Monday)
curl -X POST http://localhost:8000/reminders/ \
  -H "Content-Type: application/json" \
  -d '{
    "title": "Follow up on Q1 contract renewal",
    "remind_at": "2026-04-14T09:00:00",
    "channels": ["whatsapp", "email"],
    "contact_id": "<contact-id-from-above>",
    "recurrence": "weekly"
  }'
```

### Register and process a Zoom meeting

```bash
# Register meeting
curl -X POST http://localhost:8000/meetings/ \
  -H "Content-Type: application/json" \
  -d '{"platform": "zoom", "title": "Q1 Review", "external_id": "123456789"}'

# After the meeting ends, fetch transcript and generate notes
curl -X POST http://localhost:8000/meetings/zoom/123456789/fetch-transcript
```

### Upload a transcript manually

```bash
curl -X POST http://localhost:8000/meetings/<meeting-id>/transcript \
  -H "Content-Type: application/json" \
  -d '{"transcript": "Alice: Good morning everyone. Bob: Thanks for joining. Alice: Let us review Q1 numbers..."}'
```

### Export meeting notes as Markdown

```bash
curl http://localhost:8000/notes/<note-id>/export/markdown
```

---

## Running Tests

```bash
pip install pytest pytest-asyncio
pytest tests/ -v
```

---

## Project Structure

```
ai-agent/
├── app/
│   ├── main.py                  # FastAPI app + lifespan
│   ├── config.py                # Settings (pydantic-settings)
│   ├── models/
│   │   └── models.py            # SQLAlchemy ORM models
│   ├── routers/
│   │   ├── whatsapp.py          # WhatsApp webhook endpoints
│   │   ├── meetings.py          # Meeting management endpoints
│   │   ├── reminders.py         # CRM & reminder endpoints
│   │   ├── notes.py             # Notes query & export
│   │   └── webhooks.py          # Platform event webhooks
│   ├── services/
│   │   ├── claude_service.py    # All Claude AI calls
│   │   ├── whatsapp_service.py  # WhatsApp send/receive logic
│   │   ├── meeting_service.py   # Meeting + transcript logic
│   │   ├── reminder_service.py  # Scheduling + delivery
│   │   └── scheduler.py        # APScheduler lifecycle
│   └── utils/
│       └── database.py          # Async SQLAlchemy engine
├── tests/
│   └── test_agent.py
├── scripts/
│   └── setup_webhooks.py        # Print webhook URLs
├── alembic/
│   └── env.py
├── alembic.ini
├── docker-compose.yml
├── Dockerfile
├── requirements.txt
└── .env.example
```

---

## Customising the WhatsApp Persona

Update the system prompt per contact via the database, or extend the API with a PATCH endpoint:

```python
# In your custom code:
conv = await get_or_create_conversation(db, "+255712345678")
conv.system_prompt = """You are a sales assistant for Acme Ltd.
Always be professional. Mention our current promotion when relevant."""
```

---

## Notes on Live Meeting Attendance

The agent currently works via **post-meeting transcript ingestion** (Zoom cloud recordings, Teams transcripts). For truly real-time attendance:

- **Zoom**: Use the [Zoom Real-Time Transcription](https://developers.zoom.us/docs/api/rest/reference/zoom-api/methods/#operation/listMeetingTemplates) feature with a WebSocket connection — call `POST /meetings/{id}/live-notes` from your WebSocket handler every 30 seconds.
- **Teams**: Use the [Azure Communication Services](https://learn.microsoft.com/en-us/azure/communication-services/) calling SDK to join and capture audio/transcript streams.
- **Google Meet**: Use the [Meet Media API](https://developers.google.com/meet/api) (currently in limited preview).
