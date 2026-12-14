from __future__ import annotations

import os
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from alembic.config import Config as AlembicConfig
from sqlalchemy import select

from alembic import command
from packages.core.config import BASE_DIR, load_settings
from packages.core.db.engine import build_session_factory, create_db_engine, session_scope, utcnow
from packages.core.db.models import Artifact, Job, Project, Run, Stage
from packages.core.queue.job_queue import (
    STAGE_ORDER,
    claim_next_job,
    enqueue_run_job,
    fail_or_retry_job,
    heartbeat_job,
    request_cancel_run,
    requeue_stale_jobs,
)
from packages.core.queue.worker import Worker
from packages.core.storage import LocalArtifactStorage


def _prepare_test_db() -> tuple[Any, Any]:
    settings = load_settings()
    assert settings.test_database_url, "TEST_DATABASE_URL required for db tests"
    alembic_cfg = AlembicConfig(str(BASE_DIR / "alembic.ini"))
    prev = os.environ.get("AUTOTESTAI_ALEMBIC_URL")
    os.environ["AUTOTESTAI_ALEMBIC_URL"] = settings.test_database_url
    try:
        command.upgrade(alembic_cfg, "head")
    finally:
        if prev is None:
            os.environ.pop("AUTOTESTAI_ALEMBIC_URL", None)
        else:
            os.environ["AUTOTESTAI_ALEMBIC_URL"] = prev

    engine = create_db_engine(settings.test_database_url)
    return settings, engine


def _seed_project_and_run(session_factory: Any, project_name: str, run_id: str) -> str:
    with session_scope(session_factory) as session:
        existing = session.scalar(select(Project).where(Project.name == project_name))
        if existing is not None:
            session.delete(existing)
            session.flush()
        proj = Project(name=project_name, base_url="https://example.com")
        session.add(proj)
        session.flush()
        run = Run(
            id=run_id,
            project_id=proj.id,
            target_url="https://example.com",
            status="queued",
            current_stage="queued",
        )
        session.add(run)
        session.flush()
        return proj.id


def _cleanup_project(session_factory: Any, project_name: str) -> None:
    with session_scope(session_factory) as session:
        existing = session.scalar(select(Project).where(Project.name == project_name))
        if existing is not None:
            session.delete(existing)


@pytest.mark.db
def test_atomic_claim_and_stale_requeue_and_backoff(tmp_path: Path) -> None:
    """Verify atomic single-winner claim, heartbeats, backoff, and stale worker requeue."""
    settings, engine = _prepare_test_db()
    session_factory = build_session_factory(engine)
    proj_name = "queue_test_proj_1"
    run_id = "run_queue_atomic_01"

    try:
        _seed_project_and_run(session_factory, proj_name, run_id)
        with session_scope(session_factory) as session:
            job = enqueue_run_job(session, run_id, max_attempts=2)
            job_id = job.id

        # 1. Contention: two threads attempt atomic claim on 1 queued job
        barrier = threading.Barrier(2)
        claimed_by: list[str] = []
        lock = threading.Lock()

        def _try_claim(w_id: str) -> None:
            barrier.wait(timeout=5)
            claimed = claim_next_job(session_factory, w_id)
            if claimed is not None:
                with lock:
                    claimed_by.append(claimed.worker_id or "")

        t1 = threading.Thread(target=_try_claim, args=("worker-a",))
        t2 = threading.Thread(target=_try_claim, args=("worker-b",))
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        assert len(claimed_by) == 1

        # 2. Heartbeat refreshes heartbeat_at and honors cancel=False
        assert heartbeat_job(session_factory, job_id, claimed_by[0]) is True

        # 3. Stale heartbeat requeues the job
        with session_scope(session_factory) as session:
            row = session.get(Job, job_id)
            assert row is not None
            row.heartbeat_at = utcnow() - timedelta(seconds=120)

        requeued_count = requeue_stale_jobs(session_factory, stale_seconds=30.0)
        assert requeued_count == 1

        reclaimed = claim_next_job(session_factory, "worker-recovery")
        assert reclaimed is not None
        assert reclaimed.attempt == 2
        assert reclaimed.worker_id == "worker-recovery"

        # 4. Failing beyond max_attempts transitions job & run to failed
        status = fail_or_retry_job(session_factory, job_id, "boom", backoff_base_seconds=1.0)
        assert status == "failed"

        with session_scope(session_factory) as session:
            final_job = session.get(Job, job_id)
            final_run = session.get(Run, run_id)
            assert final_job is not None and final_job.status == "failed"
            assert final_run is not None and final_run.status == "failed"
    finally:
        _cleanup_project(session_factory, proj_name)
        engine.dispose()


@pytest.mark.db
def test_idempotent_resumable_stages_cancel_and_versioned_artifacts(tmp_path: Path) -> None:
    """Verify stages resume from last finished stage, store versioned artifacts, and honor cancel."""
    settings, engine = _prepare_test_db()
    session_factory = build_session_factory(engine)
    storage = LocalArtifactStorage(tmp_path / "artifacts")
    proj_name = "queue_test_proj_2"
    run_id = "run_resume_01"

    try:
        _seed_project_and_run(session_factory, proj_name, run_id)
        with session_scope(session_factory) as session:
            enqueue_run_job(session, run_id, max_attempts=3)

        call_counts: dict[str, int] = {name: 0 for name in STAGE_ORDER}
        fail_design = True

        def _make_handler(stage: str) -> Any:
            def _handler(_rid: str, _inputs: dict[str, Any]) -> dict[str, Any]:
                call_counts[stage] += 1
                if stage == "design" and fail_design:
                    raise RuntimeError("transient design error")
                return {"stage": stage, "run": call_counts[stage]}

            return _handler

        overrides = {s: _make_handler(s) for s in STAGE_ORDER}
        worker = Worker(
            session_factory=session_factory,
            storage=storage,
            settings=settings,
            worker_id="w-resilient",
            stage_overrides=overrides,
        )

        # First attempt fails at 'design', leaving 'crawl' and 'extract' completed
        assert worker.run_once() is True
        assert call_counts["crawl"] == 1
        assert call_counts["extract"] == 1
        assert call_counts["design"] == 1
        assert call_counts["compile"] == 0

        # Make retry job immediately available and let 'design' succeed
        fail_design = False
        with session_scope(session_factory) as session:
            job = session.scalar(select(Job).where(Job.run_id == run_id))
            assert job is not None
            assert job.status == "queued"
            assert job.available_at > utcnow() - timedelta(seconds=1)
            job.available_at = utcnow() - timedelta(seconds=1)

        assert worker.run_once() is True
        # crawl & extract were already completed -> NOT re-executed
        assert call_counts["crawl"] == 1
        assert call_counts["extract"] == 1
        assert call_counts["design"] == 2
        assert call_counts["compile"] == 1
        assert call_counts["execute"] == 1
        assert call_counts["report"] == 1

        # Retry single stage 'report' -> increments artifact_version to 2
        with session_scope(session_factory) as session:
            enqueue_run_job(session, run_id, start_stage="report", single_stage_only=True)
        assert worker.run_once() is True
        assert call_counts["report"] == 2

        with session_scope(session_factory) as session:
            report_stage = session.scalar(
                select(Stage).where(Stage.run_id == run_id, Stage.stage_name == "report")
            )
            assert report_stage is not None
            assert report_stage.artifact_version == 2
            report_arts = list(
                session.scalars(
                    select(Artifact).where(
                        Artifact.run_id == run_id, Artifact.stage_name == "report"
                    )
                ).all()
            )
            assert sorted(a.version for a in report_arts) == [1, 2]

        # Cancel flag test on a second run
        cancel_run_id = "run_cancel_02"
        with session_scope(session_factory) as session:
            proj = session.scalar(select(Project).where(Project.name == proj_name))
            assert proj is not None
            session.add(
                Run(
                    id=cancel_run_id,
                    project_id=proj.id,
                    target_url="https://example.com",
                    status="queued",
                    current_stage="queued",
                )
            )
            session.flush()
            enqueue_run_job(session, cancel_run_id)

        request_cancel_run(session_factory, cancel_run_id)
        assert claim_next_job(session_factory, "w-skip") is None
        with session_scope(session_factory) as session:
            cancelled_run = session.get(Run, cancel_run_id)
            assert cancelled_run is not None and cancelled_run.status == "cancelled"
    finally:
        _cleanup_project(session_factory, proj_name)
        engine.dispose()
