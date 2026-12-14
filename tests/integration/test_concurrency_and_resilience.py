from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic.config import Config as AlembicConfig
from sqlalchemy import select

from alembic import command
from packages.core.config import BASE_DIR, load_settings
from packages.core.db.engine import build_session_factory, create_db_engine, session_scope
from packages.core.db.models import Project, Run, Stage


class _MultiTargetHandler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        if self.path == "/target-a":
            body = (
                b"<html><head><title>Target Alpha</title></head><body>"
                b"<form>"
                b'<input id="alpha_name" name="name" type="text" placeholder="Name" />'
                b'<button id="alpha_btn" type="button">Save Alpha</button>'
                b"</form></body></html>"
            )
        elif self.path == "/target-b":
            body = (
                b"<html><head><title>Target Beta</title></head><body>"
                b"<form>"
                b'<input id="beta_search" name="q" type="text" placeholder="Search" />'
                b'<button id="beta_btn" type="button">Find Beta</button>'
                b"</form></body></html>"
            )
        elif self.path == "/target-c":
            body = (
                b"<html><head><title>Target Gamma</title></head><body>"
                b"<form>"
                b'<input id="gamma_title" name="title" type="text" placeholder="Title" />'
                b'<button id="gamma_btn" type="button">Create Gamma</button>'
                b"</form></body></html>"
            )
        else:
            self.send_response(404)
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture()
def target_server_url() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MultiTargetHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _prepare_test_env(tmp_path: Path) -> tuple[Any, dict[str, str], Path]:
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

    env_file = tmp_path / "test_worker.env"
    env_file.write_text(
        f"DATABASE_URL={settings.test_database_url}\n"
        f"FERNET_KEY={settings.fernet_key}\n"
        f"ARTIFACT_ROOT={(tmp_path / 'runs').as_posix()}\n"
        f"OUTPUT_DIR={tmp_path.as_posix()}\n"
        f"LOG_DIR={(tmp_path / 'logs').as_posix()}\n"
        "WORKER_HEARTBEAT_SECONDS=1.0\n"
        "WORKER_STALE_SECONDS=2.5\n"
        "WORKER_POLL_SECONDS=0.25\n",
        encoding="utf-8",
    )

    proc_env = os.environ.copy()
    proc_env["DATABASE_URL"] = settings.test_database_url
    proc_env["FERNET_KEY"] = settings.fernet_key
    proc_env["ARTIFACT_ROOT"] = str(tmp_path / "runs")
    proc_env["OUTPUT_DIR"] = str(tmp_path)
    proc_env["LOG_DIR"] = str(tmp_path / "logs")
    proc_env["WORKER_HEARTBEAT_SECONDS"] = "1.0"
    proc_env["WORKER_STALE_SECONDS"] = "2.5"
    proc_env["WORKER_POLL_SECONDS"] = "0.25"
    return settings, proc_env, env_file


def _start_api_server(port: int, proc_env: dict[str, str]) -> subprocess.Popen[str]:
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        cwd=str(BASE_DIR),
        env=proc_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    deadline = time.monotonic() + 20.0
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"http://127.0.0.1:{port}/api/v1/health", timeout=1.0)
            if resp.status_code == 200:
                return proc
        except httpx.HTTPError:
            pass
        time.sleep(0.2)
    proc.kill()
    raise RuntimeError(f"API server on port {port} failed to become healthy.")


def _start_worker(env_file: Path, proc_env: dict[str, str], worker_id: str) -> subprocess.Popen[str]:
    return subprocess.Popen(
        [
            sys.executable,
            "-m",
            "packages.core.cli",
            "worker",
            "--env-file",
            str(env_file),
            "--worker-id",
            worker_id,
        ],
        cwd=str(BASE_DIR),
        env=proc_env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        text=True,
    )


def _stop_proc(proc: subprocess.Popen[str] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def _cleanup_project(database_url: str, project_name: str) -> None:
    engine = create_db_engine(database_url)
    session_factory = build_session_factory(engine)
    try:
        with session_scope(session_factory) as session:
            old = session.scalar(select(Project).where(Project.name == project_name))
            if old is not None:
                session.delete(old)
    finally:
        engine.dispose()


@pytest.mark.db
def test_three_concurrent_runs_on_three_targets_via_api_and_workers(
    target_server_url: str, tmp_path: Path
) -> None:
    """Three concurrent runs across three targets execute via workers and are queryable."""
    settings, proc_env, env_file = _prepare_test_env(tmp_path)
    proj_name = "t7_concurrency_project"
    _cleanup_project(settings.test_database_url, proj_name)

    port = _free_port()
    api_proc: subprocess.Popen[str] | None = None
    workers: list[subprocess.Popen[str]] = []

    try:
        api_proc = _start_api_server(port, proc_env)
        for idx in range(3):
            workers.append(_start_worker(env_file, proc_env, f"conc-worker-{idx}"))

        base = f"http://127.0.0.1:{port}"
        with httpx.Client(base_url=base, timeout=10.0) as client:
            p_resp = client.post(
                "/api/v1/projects",
                json={"name": proj_name, "base_url": target_server_url},
            )
            assert p_resp.status_code == 201
            proj_id = p_resp.json()["id"]

            run_ids: list[str] = []
            for path in ("/target-a", "/target-b", "/target-c"):
                r = client.post(
                    "/api/v1/runs",
                    json={
                        "project_id": proj_id,
                        "target_url": f"{target_server_url}{path}",
                        "crawl_depth": 0,
                        "max_pages": 1,
                        "ai_provider": "rules",
                    },
                )
                assert r.status_code == 201
                run_ids.append(r.json()["id"])

            deadline = time.monotonic() + 180.0
            final_states: dict[str, dict[str, Any]] = {}
            while time.monotonic() < deadline and len(final_states) < 3:
                for rid in run_ids:
                    if rid in final_states:
                        continue
                    detail = client.get(f"/api/v1/runs/{rid}").json()
                    if detail["status"] in ("completed", "failed", "cancelled"):
                        final_states[rid] = detail
                if len(final_states) < 3:
                    time.sleep(0.5)

            assert len(final_states) == 3, f"Timed out waiting for runs: {final_states}"
            for rid, detail in final_states.items():
                assert detail["status"] == "completed", f"Run {rid} failed: {detail}"
                assert all(s["status"] == "completed" for s in detail["stages"])

                tcs = client.get(f"/api/v1/test-cases?run_id={rid}").json()
                assert tcs["total"] >= 1
                results = client.get(f"/api/v1/runs/{rid}/results").json()
                assert results["total"] >= 1
                arts = client.get(f"/api/v1/runs/{rid}/artifacts?kind=report").json()
                assert arts["total"] >= 2

            history = client.get(f"/api/v1/runs?project_id={proj_id}").json()
            assert history["total"] == 3
    finally:
        for w in workers:
            _stop_proc(w)
        _stop_proc(api_proc)
        _cleanup_project(settings.test_database_url, proj_name)


@pytest.mark.db
def test_three_runs_survive_mid_run_server_and_worker_restart(
    target_server_url: str, tmp_path: Path
) -> None:
    """Kill server & worker mid-run, restart both, and verify runs resume & finish."""
    settings, proc_env, env_file = _prepare_test_env(tmp_path)
    proj_name = "t7_resilience_project"
    _cleanup_project(settings.test_database_url, proj_name)

    port1 = _free_port()
    api_proc: subprocess.Popen[str] | None = None
    worker_proc: subprocess.Popen[str] | None = None

    engine = create_db_engine(settings.test_database_url)
    session_factory = build_session_factory(engine)

    try:
        api_proc = _start_api_server(port1, proc_env)
        worker_proc = _start_worker(env_file, proc_env, "resilience-worker-1")

        run_ids: list[str] = []
        with httpx.Client(base_url=f"http://127.0.0.1:{port1}", timeout=10.0) as client:
            p_resp = client.post(
                "/api/v1/projects",
                json={"name": proj_name, "base_url": target_server_url},
            )
            assert p_resp.status_code == 201
            proj_id = p_resp.json()["id"]

            for path in ("/target-a", "/target-b", "/target-c"):
                r = client.post(
                    "/api/v1/runs",
                    json={
                        "project_id": proj_id,
                        "target_url": f"{target_server_url}{path}",
                        "crawl_depth": 0,
                        "max_pages": 1,
                        "ai_provider": "rules",
                    },
                )
                assert r.status_code == 201
                run_ids.append(r.json()["id"])

            # Wait until at least one stage has completed across the active runs, then crash!
            crash_deadline = time.monotonic() + 60.0
            saw_mid_run_progress = False
            while time.monotonic() < crash_deadline:
                with session_scope(session_factory) as session:
                    completed_stages = session.query(Stage).filter(
                        Stage.run_id.in_(run_ids),
                        Stage.status == "completed",
                    ).count()
                    if completed_stages >= 1:
                        saw_mid_run_progress = True
                        break
                time.sleep(0.2)
            assert saw_mid_run_progress, "Expected at least one stage to finish before crash"

        # Abruptly kill both API server and worker mid-run
        if worker_proc is not None and worker_proc.poll() is None:
            worker_proc.kill()
            worker_proc.wait(timeout=5)
        if api_proc is not None and api_proc.poll() is None:
            api_proc.kill()
            api_proc.wait(timeout=5)

        # Restart fresh API server and fresh worker
        port2 = _free_port()
        api_proc = _start_api_server(port2, proc_env)
        worker_proc = _start_worker(env_file, proc_env, "resilience-worker-2")

        with httpx.Client(base_url=f"http://127.0.0.1:{port2}", timeout=10.0) as client:
            deadline = time.monotonic() + 180.0
            resumed_called: set[str] = set()
            final_states: dict[str, dict[str, Any]] = {}
            while time.monotonic() < deadline and len(final_states) < 3:
                for rid in run_ids:
                    if rid in final_states:
                        continue
                    detail = client.get(f"/api/v1/runs/{rid}").json()
                    if detail["status"] == "failed" and rid not in resumed_called:
                        resumed_called.add(rid)
                        res_resp = client.post(f"/api/v1/runs/{rid}/resume")
                        assert res_resp.status_code == 200
                    elif detail["status"] in ("completed", "cancelled"):
                        final_states[rid] = detail
                if len(final_states) < 3:
                    time.sleep(0.5)

            assert len(final_states) == 3, f"Runs did not recover: {final_states}"
            for rid, detail in final_states.items():
                assert detail["status"] == "completed", f"Run {rid} failed after restart: {detail}"
                assert all(s["status"] == "completed" for s in detail["stages"])

            # Verify one-call /resume also works explicitly on a failed run
            with session_scope(session_factory) as session:
                r_check = session.get(Run, run_ids[0])
                assert r_check is not None
                r_check.status = "failed"
            resume_resp = client.post(f"/api/v1/runs/{run_ids[0]}/resume")
            assert resume_resp.status_code == 200
            assert resume_resp.json()["status"] == "queued"

            # Wait briefly for that no-op resume job to finish all completed stages
            end_wait = time.monotonic() + 30.0
            while time.monotonic() < end_wait:
                st = client.get(f"/api/v1/runs/{run_ids[0]}").json()
                if st["status"] == "completed":
                    break
                time.sleep(0.25)
            assert client.get(f"/api/v1/runs/{run_ids[0]}").json()["status"] == "completed"
    finally:
        _stop_proc(worker_proc)
        _stop_proc(api_proc)
        engine.dispose()
        _cleanup_project(settings.test_database_url, proj_name)
