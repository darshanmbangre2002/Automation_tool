# Architecture & Engineering Decisions (`docs/DECISIONS.md`)

## 2026-12-14 — Phase 0 Decisions

1. **Preserve Existing `origin/main` History & Untrack Runtime Artifacts**
   - `origin/main` already contained initial commits (`fa3823c`, `b61e490`, `ced7336`) that accidentally tracked `output/`, `__pycache__/`, and stray git artifacts (`Automation_tool`, `et --hard HEAD~1`).
   - Decision: Rebased local `main` on top of `origin/main` without rewriting history, removed runtime/cache files from git tracking (`git rm -r --cached`) while preserving `output/` on disk, and tagged `v0.1-prototype`.

2. **Ignore Chromium `debug.log` Artifacts on Windows**
   - Running headless Chromium on Windows creates `debug.log` in the working directory.
   - Decision: Added `*.log` and `debug.log` to `.gitignore` so browser runs never pollute git commits.

3. **Self-Contained `conftest.py` Playwright Fixtures Instead of `pytest-playwright`**
   - The prototype's `requirements.txt` includes `playwright` and `pytest` (not `pytest-playwright`).
   - Decision: `PlaywrightGenerator` writes a standalone `conftest.py` providing `browser`, `context`, and `page` fixtures via `playwright.sync_api.sync_playwright`, loading `storage_state` when present, attaching response/console listeners, and capturing `<run_id>_<tc_id>.png`, `<run_id>_<tc_id>_error.txt`, and `<run_id>_<tc_id>_trace.zip` inside `pytest_runtest_makereport`.

4. **Safe Mode Skipped Controls via `@pytest.mark.skip` + JUnit XML**
   - Destructive controls (`delete`, `remove`, `logout`, `sign out`, `pay`, `purchase`, `confirm order`) must never be clicked and must appear as skipped with their reason in execution results.
   - Decision: Centralized matching in `config/safety.py`, excluded destructive buttons from submit selection, emitted `@pytest.mark.skip(reason=...)` without any `.click()` call, and parsed JUnit `<skipped>` nodes in `TestRunner` as `status="Skipped"` with `reason`.

5. **Run-Isolated Directory Layout (`output/runs/<run_id>/`)**
   - Decision: Added `RunPaths` and `create_run_paths()` in `config/settings.py` so every run writes `tests/`, `screenshots/`, `traces/`, `reports/`, and `storage_state.json` under `output/runs/<run_id>/`. `/download/excel` and `/download/pdf` resolve by optional `run_id` or active run.

6. **Database-Optional Gate Behavior in `scripts/ship.py`**
   - MySQL/MariaDB persistence starts in Phase 2, so `DATABASE_URL` is not configured in Phase 0.
   - Decision: `scripts/ship.py` checks TCP reachability of `TEST_DATABASE_URL` / `DATABASE_URL` and, when unreachable/unconfigured, runs `pytest -m "not db"` while printing a loud warning that `db` tests did not run.
