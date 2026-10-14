"""Dedicated durable-job worker entry point for deployments that scale web separately."""
import asyncio
import logging
import signal

from . import models  # noqa: F401
from .db import Base, SessionLocal, engine, migrate_schema
from .seed import seed
from .sheets_sync import enqueue_existing_tickets, run_sync_worker, sheets_configured
from .workflow import run_notification_worker, run_workflow_worker


async def run() -> None:
    Base.metadata.create_all(engine)
    migrate_schema()
    with SessionLocal() as db:
        seed(db)
        if sheets_configured():
            enqueue_existing_tickets(db)
    jobs = [asyncio.create_task(run_workflow_worker(), name="ticket-workflow")]
    jobs.append(asyncio.create_task(run_notification_worker(), name="notification-outbox"))
    if sheets_configured():
        jobs.append(asyncio.create_task(run_sync_worker(), name="google-sheets-sync"))
    try:
        await asyncio.gather(*jobs)
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
