# AutoTestAI Project Status (`docs/STATUS.md`)

**Current Phase:** Phase 0 — Stabilize the Prototype (`phase-0-complete`)  
**Last Updated:** 2026-12-14

## Done (Phase 0)

- Git repository initialized on `main`, connected to `origin`, prototype tagged `v0.1-prototype`.
- `.gitignore`, `.env.example`, `AGENTS.md`, `README.md`, `.pre-commit-config.yaml`, and `scripts/ship.py` in place and verified.
- `pyproject.toml` configured (`ruff`, `pytest`, `mypy`) and `requirements.txt` pinned and verified on Python 3.14.2.
- All Phase 0 prototype blockers fixed with regression tests (15/15 passing):
  - `conftest.py` `pytest_runtest_makereport` evidence capture (screenshot, error text, trace named by `<run_id>_<tc_id>`).
  - Authenticated `storage_state` persistence and reuse + final redirect URL recording.
  - Crawl depth analyzes every visited page (`max_depth` limits link following only).
  - Vacuous assertions removed; `inline_validation`, `no_5xx`, and `no_console_errors` oracles active.
  - `radio`, `checkbox`, and `select` code generation implemented.
  - Safe mode (`config/safety.py`) blocks destructive controls and reports them as `Skipped` with reason.
  - Fixed 500 ms sleeps replaced with Playwright auto-wait.
  - Default test-design provider set to `'rules'`.
  - Per-run output isolation under `output/runs/<run_id>/`.
- Verified live pipeline runs on `https://the-internet.herokuapp.com/login` and `https://www.saucedemo.com/` with real pass/fail reporting and zero `NameError`; sample reports saved in `docs/samples/`.

## Not Done (Upcoming Phases)

- **Phase 1:** Canonical Test IR v1, multi-candidate ranked locator engine (replacing single XPath strings), Crawler v2 (SPAs/iframes/modals), CLI entry point (`autotestai run`), and seeded-bug fixture app.
- **Phase 2:** MySQL/MariaDB (XAMPP) persistence via SQLAlchemy 2 + PyMySQL + Alembic, DB-backed job queue + worker processes, SSE live progress, `structlog` integration across pipeline.
- **Phase 3:** Ollama default LLM provider + optional free-tier cloud adapters, DOM repair loop, review workflow, self-healing locators.
- **Phase 4:** React + TypeScript UI, Playwright-Chromium PDF reporting, HTML dashboard.
- **Phase 5:** Auth/RBAC, encrypted secrets, SSRF/allowlist enforcement, Docker packaging.

## Known Issues

1. **Brittle `//button[text()="..."]` XPath on nested-icon buttons:** `crawler/xpath_generator.py` uses `textContent.trim()` to detect unique button text and emits `//button[text()="Login"]`. On pages where `<button>` contains a child element like `<i> Login</i>` (observed on `https://the-internet.herokuapp.com/login`), XPath `text()` fails to match at click time (`TimeoutError`). Scheduled for replacement by the multi-candidate ranked locator engine (`get_by_role`, `normalize-space(.)`, etc.) in Phase 1.
2. **`fpdf2` deprecation warning:** `reports/pdf_report.py` still passes `ln=True/False` to `FPDF.cell()`, emitting `DeprecationWarning` under `fpdf2==2.9.0`. Will be superseded when PDF generation moves to Playwright Chromium HTML-to-PDF in Phase 4 (or cleaned up if touched earlier).
3. **Database tests:** No MySQL/MariaDB `autotestai_test` database is provisioned yet in Phase 0, so `scripts/ship.py` runs `pytest -m "not db"` with a warning.
