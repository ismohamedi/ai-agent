"""
Scheduler module — re-exported so app/main.py can import cleanly.
The actual scheduler instance lives in reminder_service to avoid circular imports.
"""
from app.services.reminder_service import start_scheduler, stop_scheduler

__all__ = ["start_scheduler", "stop_scheduler"]
