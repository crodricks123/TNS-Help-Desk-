"""Dedicated durable-job worker entry point for deployments that scale web separately."""
import asyncio
import logging

from . import models  # noqa: F401
from .db import Base, SessionLocal, engine, migrate_schema
from .seed import seed
from .workflow import run_notification_worker, run_workflow_worker


async def run() -> None:
    Base.metadata.create_all(engine)
    migrate_schema()
    with SessionLocal() as db:
        seed(db)
    jobs = [asyncio.create_task(run_workflow_worker(), name="ticket-workflow")]
    jobs.append(asyncio.create_task(run_notification_worker(), name="notification-outbox"))
    try:
        await asyncio.gather(*jobs)
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
