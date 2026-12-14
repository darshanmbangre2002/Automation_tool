from __future__ import annotations

import asyncio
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
from packages.core.db.engine import build_session_factory, create_db_engine, session_scope
from packages.core.db.models import Artifact, Job, Project, Result, TestCase
from packages.core.storage import LocalArtifactStorage


def _setup_test_app(tmp_path: Path) -> tuple[Any, Any, str]:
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

    test_settings = settings.model_copy(
        update={
            "database_url": settings.test_database_url,
            "artifact_root": tmp_path / "runs",
            "output_dir": tmp_path,
            "log_dir": tmp_path / "logs",
        }
    )
    engine = create_db_engine(settings.test_database_url)
    storage = LocalArtifactStorage(test_settings.artifact_root)
    fastapi_app = create_app(test_settings, engine=engine, storage=storage)
    return fastapi_app, engine, "api_v1_test_project"


@pytest.mark.db
def test_api_v1_crud_pagination_errors_and_credentials_never_leaked(
    tmp_path: Path,
) -> None:
    """Exercise /api/v1 OpenAPI, projects, environments, runs, test cases, results, artifacts."""
    fastapi_app, engine, project_name = _setup_test_app(tmp_path)
    session_factory = build_session_factory(engine)

    with session_scope(session_factory) as session:
        old = session.scalar(select(Project).where(Project.name == project_name))
        if old is not None:
            session.delete(old)

    async def _exercise() -> None:
        transport = httpx.ASGITransport(app=fastapi_app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            openapi = await client.get("/api/v1/openapi.json")
            assert openapi.status_code == 200
            assert "/api/v1/runs" in openapi.json()["paths"]

            resp = await client.post(
                "/api/v1/projects",
                json={
                    "name": project_name,
                    "description": "API integration test",
                    "base_url": "https://example.com",
                },
            )
            assert resp.status_code == 201
            proj_id = resp.json()["id"]

            dup = await client.post(
                "/api/v1/projects",
                json={"name": project_name, "base_url": "https://example.com"},
            )
            assert dup.status_code == 409
            assert dup.json()["error"]["code"] == "conflict"

            env_resp = await client.post(
                f"/api/v1/projects/{proj_id}/environments",
                json={
                    "name": "qa",
                    "base_url": "https://qa.example.com",
                    "credential": {
                        "label": "qa-login",
                        "login_url": "https://qa.example.com/login",
                        "username": "secret_user",
                        "password": "SuperSecretPassword!",  # pragma: allowlist secret
                    },
                },
            )
            assert env_resp.status_code == 201
            env_body = env_resp.json()
            assert env_body["has_credential"] is True
            assert "secret_user" not in env_resp.text
            assert "SuperSecretPassword" not in env_resp.text

            env_list = await client.get(f"/api/v1/projects/{proj_id}/environments")
            assert env_list.status_code == 200
            assert "SuperSecretPassword" not in env_list.text

            run_resp = await client.post(
                "/api/v1/runs",
                json={
                    "project_id": proj_id,
                    "environment_id": env_body["id"],
                    "crawl_depth": 1,
                    "max_pages": 2,
                },
            )
            assert run_resp.status_code == 201
            run_data = run_resp.json()
            run_id = run_data["id"]
            assert run_data["status"] == "queued"
            assert len(run_data["stages"]) == 6
            assert run_data["job_id"] is not None

            storage: LocalArtifactStorage = fastapi_app.state.storage
            stored = storage.put_bytes(
                run_id,
                "reports/ExecutionReport.xlsx",
                b"EXCEL_DATA",
                "application/octet-stream",
            )
            with session_scope(session_factory) as session:
                tc = TestCase(
                    project_id=proj_id,
                    run_id=run_id,
                    tc_code="TC001",
                    name="sample_api_case",
                    description="Sample",
                    ir_json={"schema_version": "1.0", "id": "TC001"},
                    status="draft",
                    version=1,
                    source="rules",
                )
                session.add(tc)
                session.flush()
                session.add(
                    Result(
                        run_id=run_id,
                        test_case_id=tc.id,
                        tc_code="TC001",
                        name="Sample API Case",
                        status="Pass",
                        duration_seconds=0.5,
                        evidence_json={},
                    )
                )
                art = Artifact(
                    run_id=run_id,
                    stage_name="report",
                    kind="report",
                    version=1,
                    storage_key=stored.key,
                    content_type=stored.content_type,
                    size_bytes=stored.size_bytes,
                    checksum_sha256=stored.checksum_sha256,
                    metadata_json={},
                )
                session.add(art)
                session.flush()
                tc_id = tc.id
                art_id = art.id

            runs_page = await client.get(
                f"/api/v1/runs?project_id={proj_id}&limit=10&offset=0"
            )
            assert runs_page.status_code == 200
            assert runs_page.json()["total"] == 1

            tcs = await client.get(f"/api/v1/test-cases?run_id={run_id}&status=draft")
            assert tcs.status_code == 200
            assert tcs.json()["total"] == 1
            assert (await client.get(f"/api/v1/test-cases/{tc_id}")).status_code == 200

            results = await client.get(f"/api/v1/runs/{run_id}/results")
            assert results.status_code == 200
            assert results.json()["items"][0]["status"] == "Pass"

            arts = await client.get(f"/api/v1/runs/{run_id}/artifacts?kind=report")
            assert arts.status_code == 200
            assert arts.json()["total"] == 1

            dl = await client.get(f"/api/v1/artifacts/{art_id}/download")
            assert dl.status_code == 200
            assert dl.content == b"EXCEL_DATA"

            retry_resp = await client.post(
                f"/api/v1/runs/{run_id}/stages/design/retry",
                json={"single_stage_only": True},
            )
            assert retry_resp.status_code == 200
            with session_scope(session_factory) as session:
                jobs = list(
                    session.scalars(select(Job).where(Job.run_id == run_id)).all()
                )
                assert len(jobs) == 2

            cancel_resp = await client.post(f"/api/v1/runs/{run_id}/cancel")
            assert cancel_resp.status_code == 200
            assert cancel_resp.json()["cancel_requested"] is True
            assert cancel_resp.json()["status"] == "cancelled"

            missing = await client.get("/api/v1/runs/nonexistent_run")
            assert missing.status_code == 404
            assert missing.json()["error"]["code"] == "not_found"

    try:
        asyncio.run(_exercise())
    finally:
        with session_scope(session_factory) as session:
            old = session.scalar(select(Project).where(Project.name == project_name))
            if old is not None:
                session.delete(old)
        engine.dispose()
