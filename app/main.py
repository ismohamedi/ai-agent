"""
AI Agent Hub - Main FastAPI Application
Handles WhatsApp messages, meeting bots, note-taking, and CRM reminders.
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.routers import whatsapp, meetings, reminders, notes, webhooks
from app.services.scheduler import start_scheduler, stop_scheduler
from app.utils.database import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown events."""
    logger.info("🚀 Starting AI Agent Hub...")
    await init_db()
    await start_scheduler()
    yield
    logger.info("🛑 Shutting down AI Agent Hub...")
    await stop_scheduler()


app = FastAPI(
    title="AI Agent Hub",
    description="Your personal AI agent: WhatsApp auto-replies, meeting notes, CRM reminders.",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Routers
app.include_router(whatsapp.router,   prefix="/webhooks/whatsapp",  tags=["WhatsApp"])
app.include_router(meetings.router,   prefix="/meetings",            tags=["Meetings"])
app.include_router(reminders.router,  prefix="/reminders",           tags=["Reminders"])
app.include_router(notes.router,      prefix="/notes",               tags=["Notes"])
app.include_router(webhooks.router,   prefix="/webhooks",            tags=["Webhooks"])


@app.get("/", tags=["Health"])
async def root():
    return {"status": "online", "agent": "AI Agent Hub v1.0"}


@app.get("/health", tags=["Health"])
async def health():
    return {"status": "healthy"}
