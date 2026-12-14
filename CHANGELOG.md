# Changelog

All notable changes to AutoTestAI are documented in this file.

## [phase-0-complete] - 2026-12-14

### Added
- Permanent project rules in `AGENTS.md`, approved target list in `docs/TARGETS.md`, decision log in `docs/DECISIONS.md`, and status tracking in `docs/STATUS.md`.
- Cross-platform ship script (`scripts/ship.py`), `.pre-commit-config.yaml` (`ruff`, `detect-secrets`), `.env.example`, `.gitignore`, and `README.md`.
- `pyproject.toml` with `ruff`, `pytest`, and `mypy` configuration, plus pinned dependencies in `requirements.txt` verified on Python 3.14.2.
- `config/safety.py` destructive-control matcher for safe mode.
- Run-scoped directory helper `create_run_paths()` in `config/settings.py` (`output/runs/<run_id>/`).
- Regression unit test suite under `tests/unit/` (15 tests covering failure capture, login session `storage_state` + redirect URLs, crawl depth, assertion oracles, form controls, safe mode, auto-wait, dependencies/defaults, and run isolation).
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
