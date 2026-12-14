# AGENTS.md — Permanent Engineering & Operations Rules for AutoTestAI

These rules apply to every future prompt, agent session, and commit in this repository.

## 1. Mission & Target Architecture

**Mission:** Paste a URL and optional login credentials, and receive reviewed, runnable browser tests and shareable reports in minutes. Target users are manual QA engineers moving into automation, small QA teams, and developers needing quick regression coverage.

**Target Architecture (from `docs/BUILD_PLAN.md`):**
- **6-Stage Pipeline:** Crawl (`SiteMapper` with Playwright `storage_state`) → DOM & Locator Extraction (`DOMExtractor`, multi-candidate ranked locators) → Test Design (`TestCaseGenerator`: deterministic rules Layer 1 + AI Layer 2 over a canonical versioned **Test IR**) → Code Generation (`PlaywrightGenerator` via Jinja2 templates + `conftest.py` fixtures) → Execution (`pytest` + `pytest-xdist`) → Reporting (Excel via `openpyxl`, HTML via `Jinja2`, PDF via Playwright Chromium, JUnit XML).
- **Web API & UI:** FastAPI + Pydantic v2 + Uvicorn (`apps/api` / `app.py`), Server-Sent Events (`sse-starlette`) for live progress, static UI through Phase 3, React + TypeScript (Vite, Tailwind CSS, shadcn/ui, TanStack Query, Recharts) in Phase 4.
- **Persistence & Workers:** MySQL/MariaDB via SQLAlchemy 2 + PyMySQL + Alembic; database-backed job queue and separate worker processes (no Redis/Docker until Phase 5).
- **Target Repo Layout:** `apps/api`, `apps/web`, `packages/core` (`crawler`, `locators`, `ir`, `design`, `ai`, `codegen`, `runner`, `reporting`), `workers`, `tests` (`unit`, `integration`, `e2e`, `fixtures`), `docs`, `scripts`.

## 2. Free and Open Source Only

- Every library, API, model, and tool MUST be free and open source, or have a usable free tier. Never add a paid dependency.
- All LLM access goes through **one provider interface**.
- The **default LLM provider is Ollama** (local open models: no key, no cost, page data stays on the machine).
- Cloud providers (e.g., Gemini, Groq, OpenRouter free models, OpenAI-compatible servers) are optional adapters only.
- **Model names, base URLs, and API keys come from `.env`**, never hardcoded in source code.
- Always check each provider's current official documentation before writing or changing an adapter.

## 3. Secrets & Sensitive Artifacts

- Never commit `.env`, `storage_state*` files, `output/`, `*.db`, API keys, tokens, cookies, or passwords.
- Rotate any accidentally exposed secret immediately and verify `.gitignore` covers it.
- Keep `.env.example` updated with variable names only (no values).

## 4. Quality Gates & Coding Standards

- **`ruff`**, **`mypy` (on `packages/core` once created)**, and **`pytest`** must pass before every commit.
- Every bug fix and new piece of logic requires unit or regression tests.
- No dead code.
- Use type hints everywhere.
- Always use `pathlib.Path` for filesystem paths so code works cleanly on Windows, macOS, and Linux.

## 5. Auto Commit and Push After Every Build

- After each completed task, and again at the end of every prompt, run:
  ```bash
  python scripts/ship.py 'type(scope): summary'
  ```
- Commit messages must follow **Conventional Commits** (`feat`, `fix`, `chore`, `docs`, `refactor`, `test`, `ci`, `build`).
- Keep **one logical change per commit**.
- Work **only on `main`**.
- **Never force-push** and **never rewrite history**.
- If a push fails, fix the cause (normally `git pull --rebase origin main`) and retry once; if it still fails, stop and report the exact error.

## 6. End of Every Prompt

At the end of every prompt:
1. Update `CHANGELOG.md` and `docs/STATUS.md` (recording what is done, not done, and known issues).
2. Record any non-trivial architectural or operational decisions in `docs/DECISIONS.md`.
3. Tag the completed phase as `phase-N-complete` (e.g., `phase-0-complete`).
4. Push all commits and tags to `origin`.
5. Print a closing report summarizing: what changed, test results, and commit SHAs.

## 7. Safety & Authorization Guardrails

- **Never send attack payloads (SQL injection, XSS, etc.) to a host that is not on the allowlist in config.**
- The default allowlist is `localhost` / `127.0.0.1` and the public practice/demo sites explicitly listed in `docs/TARGETS.md`.
- Safe mode is on by default: never click destructive controls (`delete`, `remove`, `logout`, `sign out`, `pay`, `purchase`, `confirm order`).

## 8. Logging & Modularity

- Log with `structlog` (structured key-value logs, keyed by `run_id` when running a pipeline).
- Use clear, actionable error messages—never swallow exceptions silently or hide root causes.
- Keep modules small and single-purpose.

## 9. Database Rules

- The application database is **MySQL running in XAMPP** (SQL).
- Access it **only through SQLAlchemy 2 with the PyMySQL driver (`pymysql`) and Alembic migrations**.
- **No SQLite or PostgreSQL in application code.**
- XAMPP's MySQL module may be **MariaDB** underneath, so write standard SQL and SQLAlchemy code that runs cleanly on both **MySQL 8 and MariaDB** (`InnoDB` tables, `utf8mb4`).
- The app **never uses the `root` account**.
- `DATABASE_URL` comes from `.env`, for example:
  `mysql+pymysql://autotestai:<password>@127.0.0.1:3306/autotestai?charset=utf8mb4`
- Tests that require the database must carry the pytest marker `@pytest.mark.db` and use a separate database named `autotestai_test`.
