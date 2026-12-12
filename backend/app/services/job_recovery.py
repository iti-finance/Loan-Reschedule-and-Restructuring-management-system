"""Mark in-process jobs abandoned by a previous backend process."""
import logging
from datetime import datetime, timezone

from sqlalchemy import update

from app.core.database import SessionLocal
from app.models import BulkUploadHistory, SimulationBatch

log = logging.getLogger("lrrms.jobs")


def fail_abandoned_jobs() -> None:
    """FastAPI BackgroundTasks do not survive process restarts; expose that state clearly on next startup."""
    now = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        batches = db.execute(
            update(SimulationBatch)
            .where(SimulationBatch.status.in_(["QUEUED", "RUNNING"]))
            .values(status="FAILED", error_message="Backend restarted before this job completed.", finished_at=now)
        ).rowcount or 0
        uploads = db.execute(
            update(BulkUploadHistory)
            .where(BulkUploadHistory.status == "PROCESSING")
            .values(status="FAILED", error_message="Backend restarted before this upload completed.")
        ).rowcount or 0
        db.commit()
        if batches or uploads:
            log.warning("Marked interrupted jobs failed: %s simulation batches, %s uploads", batches, uploads)
    except Exception:
        db.rollback()
        log.exception("Could not recover interrupted background jobs")
        raise
    finally:
        db.close()
