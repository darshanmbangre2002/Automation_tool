from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session, sessionmaker

from packages.core.db.engine import session_scope, utcnow
from packages.core.db.models import Job, Run, Stage

STAGE_ORDER: tuple[str, ...] = (
    "crawl",
    "extract",
    "design",
    "compile",
    "execute",
    "report",
)


def compute_backoff_seconds(attempt: int, base_seconds: float = 2.0) -> float:
    """Calculate exponential retry backoff delay in seconds."""
    exponent = max(0, attempt - 1)
    return float(base_seconds * (2**exponent))


def ensure_run_stages(session: Session, run_id: str) -> list[Stage]:
    """Ensure all 6 pipeline stage rows exist for a run (idempotent)."""
    existing = {
        row.stage_name: row
        for row in session.query(Stage).filter(Stage.run_id == run_id).all()
    }
    ordered: list[Stage] = []
    for stage_name in STAGE_ORDER:
        stage = existing.get(stage_name)
        if stage is None:
            stage = Stage(
                run_id=run_id,
                stage_name=stage_name,
                status="pending",
                attempt=0,
                artifact_version=0,
                summary_json={},
            )
            session.add(stage)
        ordered.append(stage)
    session.flush()
    return ordered


def enqueue_run_job(
    session: Session,
    run_id: str,
    *,
    start_stage: str | None = None,
    single_stage_only: bool = False,
    max_attempts: int = 3,
    payload: dict[str, Any] | None = None,
) -> Job:
    """Create a queued job row for a run."""
    if start_stage is not None and start_stage not in STAGE_ORDER:
        raise ValueError(f"Unknown stage '{start_stage}'. Expected one of {STAGE_ORDER}.")
    ensure_run_stages(session, run_id)
    job = Job(
        run_id=run_id,
        start_stage=start_stage,
        single_stage_only=single_stage_only,
        status="queued",
        max_attempts=max_attempts,
        available_at=utcnow(),
        payload_json=payload or {},
    )
    session.add(job)
    session.flush()
    return job


def claim_next_job(
    session_factory: sessionmaker[Session],
    worker_id: str,
    *,
    max_candidates: int = 10,
) -> Job | None:
    """Atomically claim one eligible queued job via UPDATE ... WHERE status = 'queued'."""
    now = utcnow()
    with session_scope(session_factory) as session:
        candidate_ids = list(
            session.scalars(
                select(Job.id)
                .where(
                    Job.status == "queued",
                    Job.cancel_requested.is_(False),
                    Job.available_at <= now,
                )
                .order_by(Job.available_at.asc(), Job.created_at.asc())
                .limit(max_candidates)
            ).all()
        )
        for job_id in candidate_ids:
            stmt = (
                update(Job)
                .where(
                    Job.id == job_id,
                    Job.status == "queued",
                    Job.cancel_requested.is_(False),
                )
                .values(
                    status="running",
                    worker_id=worker_id,
                    claimed_at=now,
                    heartbeat_at=now,
                    started_at=now,
                    attempt=Job.attempt + 1,
                    updated_at=now,
                )
            )
            res = session.execute(stmt)
            if int(getattr(res, "rowcount", 0) or 0) == 1:
                claimed = session.get(Job, job_id)
                if claimed is not None:
                    run = session.get(Run, claimed.run_id)
                    if run is not None and run.status in ("queued", "failed"):
                        run.status = "running"
                        if run.started_at is None:
                            run.started_at = now
                    return claimed
    return None


def heartbeat_job(
    session_factory: sessionmaker[Session],
    job_id: str,
    worker_id: str,
) -> bool:
    """Refresh job heartbeat and return False if cancellation was requested."""
    now = utcnow()
    with session_scope(session_factory) as session:
        session.execute(
            update(Job)
            .where(
                Job.id == job_id,
                Job.worker_id == worker_id,
                Job.status == "running",
            )
            .values(heartbeat_at=now, updated_at=now)
        )
        job = session.get(Job, job_id)
        if job is None:
            return False
        run = session.get(Run, job.run_id)
        if job.cancel_requested or (run is not None and run.cancel_requested):
            return False
        return True


def is_run_cancelled(
    session_factory: sessionmaker[Session],
    run_id: str,
    job_id: str | None = None,
) -> bool:
    """Return True if cancel_requested is set on the run or job."""
    with session_scope(session_factory) as session:
        run = session.get(Run, run_id)
        if run is not None and run.cancel_requested:
            return True
        if job_id is not None:
            job = session.get(Job, job_id)
            if job is not None and job.cancel_requested:
                return True
        return False


def requeue_stale_jobs(
    session_factory: sessionmaker[Session],
    stale_seconds: float,
) -> int:
    """Requeue jobs whose workers stopped heartbeating, or fail them if attempts exhausted."""
    now = utcnow()
    cutoff = now - timedelta(seconds=stale_seconds)
    handled = 0

    with session_scope(session_factory) as session:
        stale_jobs = list(
            session.scalars(
                select(Job).where(
                    Job.status.in_(("claimed", "running")),
                    (Job.heartbeat_at.is_(None) | (Job.heartbeat_at < cutoff)),
                )
            ).all()
        )
        for job in stale_jobs:
            run = session.get(Run, job.run_id)
            if job.cancel_requested or (run is not None and run.cancel_requested):
                job.status = "cancelled"
                job.finished_at = now
                if run is not None:
                    run.status = "cancelled"
                    run.finished_at = now
                handled += 1
                continue

            if job.attempt < job.max_attempts:
                job.status = "queued"
                job.worker_id = None
                job.available_at = now
                job.error_message = "Requeued after stale worker heartbeat"
                if run is not None and run.status == "running":
                    run.status = "queued"
            else:
                job.status = "failed"
                job.finished_at = now
                job.error_message = "Worker heartbeat timed out and max_attempts reached"
                if run is not None:
                    run.status = "failed"
                    run.finished_at = now
                    run.error_message = job.error_message
            handled += 1
    return handled


def complete_job(session_factory: sessionmaker[Session], job_id: str) -> None:
    """Mark a claimed job completed."""
    now = utcnow()
    with session_scope(session_factory) as session:
        job = session.get(Job, job_id)
        if job is not None:
            job.status = "completed"
            job.finished_at = now
            job.error_message = None


def fail_or_retry_job(
    session_factory: sessionmaker[Session],
    job_id: str,
    error_message: str,
    *,
    backoff_base_seconds: float = 2.0,
) -> str:
    """Requeue job with exponential backoff if attempts remain, otherwise mark failed."""
    now = utcnow()
    with session_scope(session_factory) as session:
        job = session.get(Job, job_id)
        if job is None:
            return "failed"
        run = session.get(Run, job.run_id)
        if job.cancel_requested or (run is not None and run.cancel_requested):
            job.status = "cancelled"
            job.finished_at = now
            if run is not None:
                run.status = "cancelled"
                run.finished_at = now
            return "cancelled"

        if job.attempt < job.max_attempts:
            delay = compute_backoff_seconds(job.attempt, base_seconds=backoff_base_seconds)
            job.status = "queued"
            job.worker_id = None
            job.available_at = now + timedelta(seconds=delay)
            job.error_message = error_message
            if run is not None:
                run.status = "queued"
                run.error_message = error_message
            return "queued"

        job.status = "failed"
        job.finished_at = now
        job.error_message = error_message
        if run is not None:
            run.status = "failed"
            run.finished_at = now
            run.error_message = error_message
        return "failed"


def request_cancel_run(session_factory: sessionmaker[Session], run_id: str) -> Run | None:
    """Set cancel_requested on a run and cancel any queued jobs immediately."""
    now = utcnow()
    with session_scope(session_factory) as session:
        run = session.get(Run, run_id)
        if run is None:
            return None
        run.cancel_requested = True
        jobs = list(session.scalars(select(Job).where(Job.run_id == run_id)).all())
        any_running = False
        for job in jobs:
            job.cancel_requested = True
            if job.status == "queued":
                job.status = "cancelled"
                job.finished_at = now
            elif job.status in ("claimed", "running"):
                any_running = True
        if not any_running and run.status in ("queued", "failed"):
            run.status = "cancelled"
            run.finished_at = now
            for stage in session.scalars(select(Stage).where(Stage.run_id == run_id)).all():
                if stage.status in ("pending", "running"):
                    stage.status = "cancelled"
                    stage.finished_at = now
        return run
