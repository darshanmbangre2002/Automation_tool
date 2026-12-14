from __future__ import annotations

import os
import socket
import threading
from uuid import uuid4

from sqlalchemy.orm import Session, sessionmaker

from packages.core.config import Settings
from packages.core.logging import bind_run_context, clear_run_context, get_logger
from packages.core.pipeline.executor import PipelineExecutor, StageHandler
from packages.core.queue.job_queue import (
    claim_next_job,
    complete_job,
    fail_or_retry_job,
    heartbeat_job,
    requeue_stale_jobs,
)
from packages.core.storage import ArtifactStorage

logger = get_logger("autotestai.worker")


def default_worker_id() -> str:
    return f"{socket.gethostname()}-{os.getpid()}-{uuid4().hex[:6]}"


class Worker:
    """Polls the MySQL jobs table, claims jobs atomically, and runs pipeline stages."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        storage: ArtifactStorage,
        settings: Settings,
        *,
        worker_id: str | None = None,
        stage_overrides: dict[str, StageHandler] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.storage = storage
        self.settings = settings
        self.worker_id = worker_id or default_worker_id()
        self.executor = PipelineExecutor(
            session_factory=session_factory,
            storage=storage,
            settings=settings,
            stage_overrides=stage_overrides,
        )

    def run_once(self) -> bool:
        """Requeue stale jobs, claim at most one queued job, and process it."""
        requeued = requeue_stale_jobs(
            self.session_factory, self.settings.worker_stale_seconds
        )
        if requeued:
            logger.warning("requeued_stale_jobs", count=requeued, worker_id=self.worker_id)

        job = claim_next_job(self.session_factory, self.worker_id)
        if job is None:
            return False

        bind_run_context(run_id=job.run_id, stage=job.start_stage or "worker")
        logger.info(
            "job_claimed",
            job_id=job.id,
            worker_id=self.worker_id,
            attempt=job.attempt,
        )

        stop_hb = threading.Event()

        def _hb_loop() -> None:
            interval = max(0.1, self.settings.worker_heartbeat_seconds)
            while not stop_hb.wait(interval):
                try:
                    heartbeat_job(self.session_factory, job.id, self.worker_id)
                except Exception as exc:  # noqa: BLE001 — background heartbeat logs errors
                    logger.warning("heartbeat_error", job_id=job.id, error=str(exc))

        hb_thread = threading.Thread(target=_hb_loop, daemon=True)
        hb_thread.start()
        try:
            outcome = self.executor.execute_run(
                job.run_id,
                job_id=job.id,
                start_stage=job.start_stage,
                single_stage_only=job.single_stage_only,
            )
            if outcome == "cancelled":
                fail_or_retry_job(
                    self.session_factory, job.id, "Cancelled by user request"
                )
            else:
                complete_job(self.session_factory, job.id)
                logger.info("job_completed", job_id=job.id, worker_id=self.worker_id)
        except Exception as exc:  # noqa: BLE001 — job failure triggers retry/backoff
            next_status = fail_or_retry_job(
                self.session_factory,
                job.id,
                str(exc),
                backoff_base_seconds=2.0,
            )
            logger.error(
                "job_failed",
                job_id=job.id,
                worker_id=self.worker_id,
                next_status=next_status,
                error=str(exc),
            )
        finally:
            stop_hb.set()
            hb_thread.join(timeout=2.0)
            clear_run_context()
        return True

    def run_forever(self, stop_event: threading.Event | None = None) -> None:
        """Continuously poll for jobs until stop_event is set or KeyboardInterrupt."""
        stopper = stop_event or threading.Event()
        logger.info("worker_started", worker_id=self.worker_id)
        try:
            while not stopper.is_set():
                processed = False
                try:
                    processed = self.run_once()
                except Exception as exc:  # noqa: BLE001 — keep worker alive on transient DB errors
                    logger.error("worker_loop_error", worker_id=self.worker_id, error=str(exc))
                if not processed:
                    stopper.wait(self.settings.worker_poll_seconds)
        except KeyboardInterrupt:
            logger.info("worker_interrupted", worker_id=self.worker_id)
        finally:
            logger.info("worker_stopped", worker_id=self.worker_id)
