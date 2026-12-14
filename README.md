# AutoTestAI

AI-powered autonomous web test automation platform.

AutoTestAI crawls a target web application (optionally behind login), extracts interactive DOM elements and locators, designs test scenarios (rule-based by default, with local Ollama or free-tier cloud LLM adapters planned), compiles runnable Playwright `pytest` suites, executes them in parallel, and generates structured execution reports.

## Setup (Windows / macOS / Linux)

1. Create and activate a virtual environment:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```
2. Install dependencies and Playwright browsers:
   ```powershell
   pip install -r requirements.txt
   playwright install chromium
   ```
3. Configure environment variables:
   ```powershell
   Copy-Item .env.example .env
   ```
   Fill in any needed values in `.env` (never commit `.env`).
4. Install pre-commit hooks:
   ```powershell
   pre-commit install
   ```

## Running the App

1. Initialize MySQL/MariaDB in XAMPP using `scripts/init_db.sql` (replace the placeholder password first) and configure `DATABASE_URL`, `TEST_DATABASE_URL`, and `FERNET_KEY` in `.env`.
2. Apply migrations and verify environment health:
   ```powershell
   alembic upgrade head
   autotestai doctor
   ```
3. Start the API server and a background worker in separate terminals:
   ```powershell
   python app.py
   ```
   ```powershell
   autotestai worker
   ```

Then open `http://127.0.0.1:8000` for the web UI or `http://127.0.0.1:8000/docs` for the `/api/v1` OpenAPI documentation.

## Shipping Changes (`scripts/ship.py`)

All commits to `main` should go through `scripts/ship.py` (pure Python, cross-platform):

```powershell
python scripts/ship.py "type(scope): concise summary"
```

What `scripts/ship.py` enforces before pushing:
1. Verifies the current branch is `main` and `origin` points to `https://github.com/darshanmbangre2002/Automation_tool.git`.
2. Runs configured quality gates (`ruff`, `mypy` on `packages/core` when present, and `pytest`; if the MySQL database is unreachable, runs `pytest -m "not db"` and prints a loud warning that `db` tests did not run).
3. Stages changes (`git add -A`) and scans staged filenames and diffs for secrets (`.env`, `storage_state*`, `output/`, `*.db`, private keys, and API key patterns). Refuses to commit if any are found.
4. Commits using the Conventional Commit message, runs `git pull --rebase origin main`, pushes to `origin/main` (retrying once after `pull --rebase` if needed), and prints the short commit SHA.

## Documentation

- [AGENTS.md](AGENTS.md) — Permanent engineering and safety rules
- [docs/BUILD_PLAN.md](docs/BUILD_PLAN.md) — End-to-end architecture and roadmap
- [docs/TARGETS.md](docs/TARGETS.md) — Approved public demo test targets
- [docs/STATUS.md](docs/STATUS.md) — Current phase progress and known issues
- [docs/DECISIONS.md](docs/DECISIONS.md) — Architecture and engineering decision log
