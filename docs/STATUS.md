# AutoTestAI Project Status (`docs/STATUS.md`)

**Current Phase:** Phase 2 — Persistent Multi-Run Backend (`phase-2-complete`)  
**Last Updated:** 2026-12-14

## Done (Phase 2)

- **T1 Database & Migrations:**
  - SQLAlchemy 2 models (`Project`, `Environment`, `Credential`, `Run`, `Stage`, `Page`, `Element`, `TestCase`, `Result`, `Artifact`, plus `Job` in T2) using `PyMySQL`, `InnoDB`, `utf8mb4`, `UTCDateTime`, `pool_pre_ping`, and short transactions.
  - Verified `SELECT VERSION()` (`10.4.32-MariaDB`) and native `JSON` column round-trip; Alembic migrations (`7c959b3ac914`, `a0337a5b75c8`) apply cleanly to `autotestai` and `autotestai_test`.
  - Fernet credential encryption (`packages/core/crypto.py`), `scripts/init_db.sql`, and `autotestai doctor` CLI.
- **T2 DB Job Queue & Worker:**
  - `jobs` table, atomic `UPDATE ... WHERE status = 'queued'` claim (`claim_next_job`), background heartbeats, exponential backoff retries, cancellation flag, stale worker requeue (`requeue_stale_jobs`), and `autotestai worker`.
  - Idempotent, resumable stages (`crawl`, `extract`, `design`, `compile`, `execute`, `report`) keyed by `(run_id, stage_name)` storing versioned JSON outputs as `Artifact` records.
- **T3 Artifact Storage:** `ArtifactStorage` interface and `LocalArtifactStorage` (`packages/core/storage.py`) storing screenshots, traces, videos, code, and reports under `<run_id>/`.
- **T4 REST API `/api/v1`:** FastAPI factory (`apps/api/app.py`), OpenAPI `/api/v1/openapi.json`, Pydantic schemas, pagination, consistent `{error: {code, message, details}}` envelope, projects, environments (credentials never returned), runs (create, list, get, cancel, resume, retry stage), pages, test cases (list/filter/get), results, and artifact download.
- **T5 Live Progress (SSE):** `/api/v1/runs/{id}/events` via `sse-starlette`, updated `static/app.js` to `EventSource`, and completely removed global `execution_state` and `state_lock`.
- **T6 Config & Logging:** `pydantic-settings` (`packages/core/config.py`) and `structlog` JSON logs (`run_id` and `stage` on every line) written to `output/logs/autotestai.jsonl` and console.
- **T7 Concurrency & Resilience Tests:** Full 32/32 test suite green (`ruff`, `mypy packages/core`, `pytest` including `@pytest.mark.db` API, 3-target concurrency, and mid-run server+worker crash/restart recovery tests).

## Done (Phase 0)

- Git baseline (`v0.1-prototype`), `AGENTS.md`, `scripts/ship.py`, `.pre-commit-config.yaml`, `pyproject.toml`, pinned `requirements.txt`, and all P0/P1 prototype blocker fixes verified on SauceDemo and `the-internet.herokuapp.com/login` (`phase-0-complete`).

## Not Done (Upcoming Phases)

- **Phase 1 (Deferred Core Engine Enhancements):** Canonical Test IR v1 formal schema validator, multi-candidate ranked locator engine (replacing single XPath strings), Crawler v2 (SPAs/iframes/modals), `autotestai run` standalone CLI, and seeded-bug fixture app.
- **Phase 3:** Ollama default LLM provider + optional free-tier cloud adapters, DOM repair loop, review workflow, self-healing locators.
- **Phase 4:** React + TypeScript UI, Playwright-Chromium PDF reporting, HTML dashboard.
- **Phase 5:** Auth/RBAC, SSRF/allowlist enforcement, Docker packaging.

## Known Issues

1. **Brittle `//button[text()="..."]` XPath on nested-icon buttons:** `crawler/xpath_generator.py` uses `textContent.trim()` to detect unique button text and emits `//button[text()="Login"]`. On pages where `<button>` contains a child element like `<i> Login</i>` (observed on `https://the-internet.herokuapp.com/login`), XPath `text()` fails to match at click time (`TimeoutError`). Scheduled for replacement by the multi-candidate ranked locator engine in Phase 1.
2. **`fpdf2` deprecation warning:** `reports/pdf_report.py` still passes `ln=True/False` to `FPDF.cell()`, emitting `DeprecationWarning` under `fpdf2==2.9.0`. Will be superseded by Playwright Chromium HTML-to-PDF in Phase 4.
