# Changelog

All notable changes to AutoTestAI are documented in this file.

## [phase-2-complete] - 2026-12-14

### Added
- **T1 Database & Migrations:** SQLAlchemy 2 ORM models (`Project`, `Environment`, `Credential`, `Run`, `Stage`, `Page`, `Element`, `TestCase`, `Result`, `Artifact`) in `packages/core/db/models.py`, MySQL/MariaDB PyMySQL engine + `UTCDateTime` in `packages/core/db/engine.py`, Fernet credential crypto in `packages/core/crypto.py`, `scripts/init_db.sql`, Alembic migrations (`7c959b3ac914`, `a0337a5b75c8`), and `autotestai doctor` CLI (`packages/core/cli.py`).
- **T2 DB Job Queue & Worker:** `jobs` table and atomic queue operations (`packages/core/queue/job_queue.py`), `Worker` with heartbeats, exponential backoff, cancel handling, and stale-job requeue (`packages/core/queue/worker.py`), idempotent resumable 6-stage `PipelineExecutor` (`packages/core/pipeline/executor.py`), and `autotestai worker` CLI.
- **T3 Artifact Storage:** `ArtifactStorage` abstract interface and `LocalArtifactStorage` implementation (`packages/core/storage.py`) storing run-scoped screenshots, traces, videos, code, stage outputs, and reports.
- **T4 REST API `/api/v1`:** Modular FastAPI app factory (`apps/api/app.py`, `router.py`, `schemas.py`, `errors.py`, `deps.py`) with OpenAPI, pagination, consistent error responses, encrypted-only credential storage, stage retry, run resume, and artifact download.
- **T5 Live Progress (SSE):** `/api/v1/runs/{id}/events` Server-Sent Events stream via `sse-starlette` and `EventSource` UI integration in `static/app.js`.
- **T6 Config & Logging:** `pydantic-settings` configuration (`packages/core/config.py`) and `structlog` JSON logging (`packages/core/logging.py`) emitting `run_id` and `stage` to console and `output/logs/autotestai.jsonl`.
- **T7 Integration Tests:** `@pytest.mark.db` tests for migrations/models, atomic queue/backoff/requeue, `/api/v1`, SSE live progress, 3-target concurrency via real uvicorn + worker processes, and mid-run crash/restart recovery (`tests/integration/`).

### Removed
- Eliminated global `execution_state`, `state_lock`, and `/api/status` polling from `app.py` and `static/app.js`.

## [phase-0-complete] - 2026-12-14

### Added
- Permanent project rules in `AGENTS.md`, approved target list in `docs/TARGETS.md`, decision log in `docs/DECISIONS.md`, and status tracking in `docs/STATUS.md`.
- Cross-platform ship script (`scripts/ship.py`), `.pre-commit-config.yaml` (`ruff`, `detect-secrets`), `.env.example`, `.gitignore`, and `README.md`.
- `pyproject.toml` with `ruff`, `pytest`, and `mypy` configuration, plus pinned dependencies in `requirements.txt` verified on Python 3.14.2.
- `config/safety.py` destructive-control matcher for safe mode.
- Run-scoped directory helper `create_run_paths()` in `config/settings.py` (`output/runs/<run_id>/`).
- Regression unit test suite under `tests/unit/` (15 tests).
- Sample verification reports in `docs/samples/` from live runs against SauceDemo and `the-internet.herokuapp.com/login`.

### Fixed
- Removed inline `try/except` and undefined `tc_id` from generated Playwright tests; moved screenshot, error text, and trace capture into generated `conftest.py` (`pytest_runtest_makereport`).
- Saved Playwright `storage_state` after login in `SiteMapper`, reused it in `PageAnalyzer` and generated `conftest.py`, and recorded final post-redirect URLs.
- Fixed crawl depth off-by-one so every visited page is analyzed and `max_depth` limits link-following only.
- Removed vacuous assertions (empty `url_contains` and loose body text checks) and implemented `inline_validation`, `no_5xx`, and `no_console_errors` oracles.
- Implemented `radio`, `checkbox` (`check`/`uncheck`), and `select` code generation in `PlaywrightGenerator`.
- Replaced fixed 500 ms action sleeps with Playwright auto-wait (and `networkidle` state wait in crawler).
- Set default test-design provider to `'rules'` until Prompt 3.
- Isolated run outputs into `output/runs/<run_id>/` across `app.py`, `TestRunner`, `ExcelReportGenerator`, and `PDFReportGenerator`.

## [v0.1-prototype] - 2026-12-14

### Added
- Imported initial prototype (`app.py`, `crawler/`, `ai_engine/`, `automation/`, `reports/`, `static/`, `docs/BUILD_PLAN.md`) without `.env` or `output/`.
