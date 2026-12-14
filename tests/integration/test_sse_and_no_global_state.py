from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic.config import Config as AlembicConfig
from sqlalchemy import select

from alembic import command
from apps.api.app import create_app
from packages.core.config import BASE_DIR, load_settings
from packages.core.db.engine import (
    build_session_factory,
    create_db_engine,
    session_scope,
    utcnow,
)
from packages.core.db.models import Project, Run, Stage
from packages.core.storage import LocalArtifactStorage


def test_no_global_execution_state_and_ui_uses_sse() -> None:
    """Verify global execution_state is removed and static UI uses EventSource SSE."""
    app_py = (BASE_DIR / "app.py").read_text(encoding="utf-8")
    assert "execution_state" not in app_py
    assert "state_lock" not in app_py

    app_js = (BASE_DIR / "static" / "app.js").read_text(encoding="utf-8")
    assert "EventSource" in app_js
    assert "/api/v1/runs/" in app_js
    assert "/events" in app_js
    assert "/api/status" not in app_js
    assert "setInterval" not in app_js


@pytest.mark.db
def test_sse_streams_live_progress_and_done_events(tmp_path: Path) -> None:
    """SSE endpoint streams stage updates and terminates cleanly with 'done' event."""
    settings = load_settings()
    assert settings.test_database_url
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

    test_settings = settings.model_copy(
        update={
            "database_url": settings.test_database_url,
            "artifact_root": tmp_path / "runs",
            "output_dir": tmp_path,
            "log_dir": tmp_path / "logs",
        }
    )
    engine = create_db_engine(settings.test_database_url)
    session_factory = build_session_factory(engine)
    storage = LocalArtifactStorage(test_settings.artifact_root)
    fastapi_app = create_app(test_settings, engine=engine, storage=storage)
    proj_name = "sse_test_project"

    with session_scope(session_factory) as session:
        old = session.scalar(select(Project).where(Project.name == proj_name))
        if old is not None:
            session.delete(old)

    async def _run_sse_check() -> list[tuple[str, dict[str, Any]]]:
        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            p_resp = await client.post(
                "/api/v1/projects",
                json={"name": proj_name, "base_url": "https://example.com"},
            )
            assert p_resp.status_code == 201
            proj_id = p_resp.json()["id"]

            r_resp = await client.post(
                "/api/v1/runs",
                json={
                    "project_id": proj_id,
                    "target_url": "https://example.com",
                    "crawl_depth": 1,
                    "max_pages": 1,
                },
            )
            assert r_resp.status_code == 201
            run_id = r_resp.json()["id"]

            async def _advance_run() -> None:
                await asyncio.sleep(0.15)
                with session_scope(session_factory) as session:
                    run = session.get(Run, run_id)
                    assert run is not None
                    run.status = "running"
                    run.current_stage = "crawl"
                    st = session.scalar(
                        select(Stage).where(
                            Stage.run_id == run_id, Stage.stage_name == "crawl"
                        )
                    )
                    if st is not None:
                        st.status = "completed"
                await asyncio.sleep(0.15)
                with session_scope(session_factory) as session:
                    run = session.get(Run, run_id)
                    assert run is not None
                    run.status = "completed"
                    run.current_stage = "completed"
                    run.finished_at = utcnow()

            updater = asyncio.create_task(_advance_run())
            events: list[tuple[str, dict[str, Any]]] = []
            async with client.stream(
                "GET", f"/api/v1/runs/{run_id}/events?poll_interval=0.05"
            ) as resp:
                assert resp.status_code == 200
                assert "text/event-stream" in resp.headers["content-type"]
                current_event = "message"
                async for line in resp.aiter_lines():
                    if line.startswith("event:"):
                        current_event = line.split(":", 1)[1].strip()
                    elif line.startswith("data:"):
                        payload = json.loads(line.split(":", 1)[1].strip())
                        events.append((current_event, payload))
            await updater
            return events

    try:
        events = asyncio.run(_run_sse_check())
        names = [name for name, _ in events]
        assert "progress" in names
        assert names[-1] == "done"
        assert events[-1][1]["status"] == "completed"
    finally:
        with session_scope(session_factory) as session:
            old = session.scalar(select(Project).where(Project.name == proj_name))
            if old is not None:
                session.delete(old)
        engine.dispose()
