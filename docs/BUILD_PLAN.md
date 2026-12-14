# AutoTestAI: End-to-End Build Plan

Prepared for Darshan M B · December 14, 2026 · Based on a full read of the prototype (automation\_tool.zip: 13 source files, about 2,800 lines, plus the sample run output)

## 1. Where the prototype stands today

- **What works as a concept:** the 6-stage pipeline is sound and demoable: crawl, DOM and XPath extraction, test design (rules or LLM), Playwright code generation, parallel pytest run, Excel and PDF reports, behind a FastAPI backend and a single-page UI.
- **What it cannot do yet:** produce trustworthy results. In your own sample run (output/reports/report.xml) all 4 generated tests failed with the same error: `NameError: name 'tc_id' is not defined`. That error is raised inside the generated failure handler, so it hides the real reason each test failed. The report is red, but it says nothing about the application under test.
- **Verdict:** keep the pipeline idea and the module boundaries. Rebuild the engine core (crawl state, locators, test model, assertions, runner), then wrap it in a persistent, multi-run backend and a proper product UI.
- **Honest size of the job:** the prototype is roughly 15 to 20 percent of the finished product. The remaining work is mostly reliability, review workflow, persistence, security and reporting.

## 2. Prototype audit: what must be fixed first

### P0: blocks trust in any result

- **Failure handler bug.** playwright\_generator.py writes `tc_id` as a variable inside the generated except block, but the generated file never defines it. Fix: bake the literal ID into the message, and better, remove try/except from generated tests entirely and capture screenshots, trace and error text in a pytest hook (`pytest_runtest_makereport`) in conftest.py.
- **Login session is not carried into the tests.** The crawler logs in, but every generated test starts a fresh logged-out browser. In the sample, TC001 navigates to a login URL yet fills fields (`perPageSelect`, `searchInput`) that look like a post-login list screen, so the test and the page it was recorded from do not match. Fix: save Playwright `storage_state` after login, load it in a fixture for every test, and record the final URL after redirects.
- **Crawl depth off-by-one.** Pages found at the last depth level are listed but never analyzed, because the depth check runs before extraction and PageAnalyzer reuses the crawler cache without filling gaps. With the UI default of depth 1, only the start page is ever analyzed. Fix: analyze every visited page; depth should only limit link-following.
- **Vacuous assertions.** `url_contains` with an empty string always passes. `text_visible` for “email” or “required” can match a label already on the page, so negative tests can pass without proving any validation happened. Fix: the assertion oracles in section 4.
- **Radio and checkbox steps emit nothing.** The rules engine produces action types the generator does not handle, so the output contains only `wait_for_timeout` lines (visible as repeated “Fill user\_status” steps in the sample).
- **Secrets.** The zip contained a live Gemini key in .env. Rotate it now, since the file has been shared, add .env to .gitignore, and never ship it. API keys and login passwords also travel as plain JSON in the run payload and sit in in-memory state.

### P1: blocks a real product

- **Click-the-first-button strategy.** The happy path may click Delete, Logout or Pay. Needs a safe mode that classifies actions before executing.
- **Brittle locators.** Absolute XPath fallbacks (for example `/html/body/div[1]/main/...`), a single locator per element, no iframe or shadow DOM support.
- **Fixed 500 ms sleeps after every step.** Slow and still flaky. In the sample each test took about 37 seconds. Replace with Playwright auto-wait plus explicit state waits.
- **One global `execution_state`.** One run at a time, lost on restart, no history. Output filenames are fixed (ExecutionReport.xlsx, TC001.png), so every run overwrites the last.
- **Link-only crawling.** Same-domain `<a href>` only. Misses SPA routes, buttons that navigate, modals, tabs, menus and pagination.
- **No authorization gate.** The tool will fire SQL injection and XSS payloads at any URL typed in. This is a legal and ethical risk once anyone else uses it.
- **Dependencies.** Requirements are unpinned. `google-generativeai` and the default model name `gemini-1.5-flash` must be re-verified against the provider’s current SDK and model list before you pin anything; make model names configuration, not code.
- **No tests, CI, Docker, authentication or file logging** (the logs folder is empty).

## 3. Product definition

- **Promise:** paste a URL and a login, get reviewed, runnable tests and a shareable report in minutes.
- **Target users:** manual QA engineers moving into automation, small QA teams without automation engineers, developers who need quick regression coverage.
- **Differentiators to build toward:**
  - Human review before execution (generated tests start as drafts, you approve them).
  - Clean exportable code (Playwright Python and Selenium Python) with no lock-in.
  - Test cases in QA-document format (steps, expected result, priority) as well as code.
  - Explainable failures: screenshot, trace, network and console evidence, probable cause.
  - Works behind a login on real business apps (CRM, ERP, SaaS style).
- **MVP (usable by you and your team):** reliable crawl behind login, rules-based tests with real assertions, runs with correct results, Excel and HTML reports, CLI plus current UI.
- **v1:** persistence and run history, AI scenario generation with review workflow, self-healing locators, Jira integration, scheduling, multi-user with roles.
- **v2 ideas:** accessibility checks, visual regression, API test generation, mobile viewports, CI plugins.
- **Non-goals for now:** bypassing CAPTCHA or MFA, native mobile apps, load testing, testing any site without authorization.

## 4. Target architecture

### Layers and stack (pragmatic for a solo builder)

- **Web UI:** keep the current static UI through Phase 3; replace with React + TypeScript (Vite) in Phase 4.
- **API:** FastAPI with Pydantic v2 schemas and auto-generated OpenAPI.
- **Job queue and workers:** Redis with Arq or RQ (Celery only if you outgrow them). Separate worker types: crawler, generator, runner.
- **Database:** SQLite in development, PostgreSQL in production, SQLAlchemy 2 plus Alembic migrations.
- **Artifact storage:** local disk first, then S3-compatible (MinIO) for screenshots, traces, videos, reports.
- **Live progress:** Server-Sent Events or WebSocket instead of polling `/api/status`.
- **Packaging:** Docker images for API, worker and a Playwright runner image; docker-compose for local and single-server deployment.

### Core design decisions

- **Persisted pipeline.** Project, then Environment, then Run, then Stage (crawl, extract, design, compile, execute, report). Every stage has status, timings, errors, retries and stores versioned outputs. Stages are idempotent and resumable.
- **One canonical Test IR.** A versioned JSON schema for a test case: preconditions, steps (action, target, data, intent), expected results (oracle type), tags, priority, source (rule, AI or manual), status (draft, approved, retired). Every generator and report reads the IR; nothing consumes raw LLM text.
- **Code generation from templates.** Jinja2 templates turn IR into Playwright Python (default), Selenium Python and Playwright TypeScript. Generated tests contain no try/except; fixtures in conftest.py handle session, screenshots, trace and logging.
- **Locator engine.** Store several candidates per element, ranked: test-id attribute, role plus accessible name, label, stable id or name, placeholder, visible text, CSS, relative XPath. Absolute XPath is a last resort and flagged fragile. Check uniqueness at crawl time and again before each run. Keep an element fingerprint (tag, role, label, neighbors) for self-healing.
- **Crawler v2.** Playwright with `storage_state`; BFS plus SPA route discovery; include and exclude URL patterns; dedupe by normalized URL and DOM signature; iframes and shadow DOM; expand modals, tabs and accordions; pagination caps; polite rate limiting; screenshot and accessibility snapshot per page; safe mode never clicks destructive controls.
- **Test design engine, two layers.**
  - Layer 1, deterministic rules: per field type, equivalence classes and boundary values (empty, whitespace, min and max length, special characters, unicode, numeric limits, date formats, email and phone formats, duplicates), form-level flows, CRUD patterns, role-based access hooks.
  - Layer 2, AI: business-flow scenarios across pages, realistic test data, expected results inferred from labels and help text, gap review of the rules output.
- **AI guardrails.** One provider interface (Gemini, OpenAI, Anthropic or a local model). Output is schema-validated. Every step is checked against the DOM map (locator exists, select value is a real option). Up to 2 automatic repair attempts, then the case is flagged for manual review. Work is chunked per page or flow to control tokens. Prompt version is stored with each generated case. Results are cached by DOM hash. Token and cost tracking per run with a budget cap. Secrets and personal data are redacted before anything is sent to a model. The rules engine is always the fallback.
- **Assertion oracles (replace the vacuous checks).**
  - URL changed or intentionally unchanged.
  - Element visible or hidden; success toast or alert text appears.
  - Inline validation message near the field (`aria-invalid`, `:invalid`, common error classes).
  - HTTP status from `page.on("response")`, no 5xx, no console errors, no stack-trace text on the page.
  - Security tests: payload not reflected unescaped, no database error signature, no JavaScript dialog fired (`page.on("dialog")`).
- **Execution.** pytest with pytest-xdist, one browser context per test, auto-wait only. Infrastructure retries are separate from product failures and flaky tests are classified and quarantined. Per test: trace, screenshot, video on failure, console and network logs. Browser and viewport matrix.
- **Reporting.** Results stored in the database. HTML dashboard (trends, flaky list, coverage by page), Excel (test-case document plus results), PDF, JUnit XML, run-to-run comparison.
- **Integrations.** Jira defect creation with steps and evidence, GitHub Actions and GitLab CI via CLI and webhook, Slack or email notifications, export of the generated suite to a Git repository.
- **Platform.** JWT or OIDC login, organizations and projects, roles (Admin, QA Lead, Tester, Viewer), audit log, encrypted secrets, rate limiting.

## 5. Delivery roadmap

Estimates assume one builder working about 15 to 20 hours a week and are planning guides, not commitments. Total: about 20 weeks. A phase is finished only when its exit criteria are met; no new features until then.

### Phase 0: Stabilize the prototype (Week 1)

- Rotate the exposed API key; add .gitignore; initialize Git; tag the current state `v0.1-prototype`.
- Fix all P0 items from section 2.
- Pin dependencies; add pyproject.toml, ruff and pytest.
- **Exit:** a sample run against two targets (a public practice site and an app you are authorized to test) gives correct pass and fail results, and every failure shows its real reason.

### Phase 1: Reliable engine (Weeks 2 to 4)

- Crawler v2, locator engine, Test IR v1 with schema validation, rules engine v2, assertion oracles, safe mode.
- Runner rebuild: conftest fixtures, auto-wait, trace and video, retry classification.
- Command line entry point so the engine runs without the UI, for example `autotestai run config.yaml`.
- **Exit:** CLI runs on 3 fixture sites; at least 95 percent of generated tests execute without script errors; the baseline seeded-bug detection rate is measured and recorded.

### Phase 2: Backend foundation (Weeks 5 to 7)

- Database models and migrations; REST API for projects, environments, runs, cases and results.
- Job queue and workers; artifact storage; live progress; configuration through environment settings; structured logging with a run ID on every line.
- Cancel, resume and retry per stage; several runs at once.
- **Exit:** 3 concurrent runs survive a server restart; run history is queryable; no global state remains.

### Phase 3: AI layer and review workflow (Weeks 8 to 10)

- Provider abstraction, schema-validated output, DOM validation and repair loop, cross-page flow scenarios, test data generation.
- Review workflow (draft to approved), case editing, case versioning.
- Self-healing locators; failure triage into product bug, locator, data, environment or flaky, with a short explanation.
- **Exit:** with AI on, seeded-bug detection reaches 80 percent or more with at least 95 percent valid steps; token cost per run is visible; healing recovers cosmetic UI changes.

### Phase 4: Product UI and reporting (Weeks 11 to 14)

- React app: projects, environments and credentials, run wizard, live progress, site map viewer, test-case manager (filter, edit, approve), run history and trends, failure viewer (screenshot, trace, video, network and console).
- Reports: Excel test-case document plus results, PDF, HTML, JUnit. Code export as a zip.
- Jira integration, scheduling, CI webhook, notifications.
- **Exit:** a colleague completes URL to report without your help, and the report passes your own review as a QA engineer.

### Phase 5: Multi-user and hardening (Weeks 15 to 17)

- Authentication, organizations, roles, audit log, encrypted secrets, authorization gate, SSRF guard, rate limits.
- Backups, data retention, concurrency load test, self-review against the OWASP ASVS Level 1 checklist.
- **Exit:** security checklist passed; one-command reproducible deployment.

### Phase 6: Beta and launch (Weeks 18 to 20)

- Documentation, a sample project for onboarding, error tracking, feedback loop.
- 3 to 5 beta users run it on their own applications; fix the top issues.
- Release v1.0; decide licensing and pricing.
- **Exit:** beta users finish runs on their own apps and report fewer problems each week.

## 6. Quality plan for the tool itself

- **Test pyramid.** Unit tests (locator ranking, rules engine, IR validation, code templates with golden-file comparison), integration tests (crawler against local fixtures, database), end-to-end tests (whole pipeline against fixture apps in docker-compose).
- **Fixture targets.** Public practice sites, plus one small demo app you own with deliberately seeded bugs (missing required validation, reflected XSS, bad redirect, 500 error on special characters).
- **Benchmark.** Measure how many seeded bugs the tool detects (recall) and how many failures it reports on a clean build (false positives). Re-run on every release.
- **Proposed targets (adjust as you learn):**
  - Generated tests that execute without script errors: 95 percent or more.
  - False failures on a clean app: 5 percent or less.
  - Seeded validation and security bugs detected: 80 percent or more by v1.
  - Locator survival after a cosmetic UI change: 90 percent or more with healing.
  - Known pages discovered by the crawl: 90 percent or more.
  - Median pipeline time for a 10-page site: under 10 minutes.
- **Determinism.** With AI off, the same configuration run twice gives the same test IDs and near-identical output.
- **CI gates.** ruff, mypy, pytest with a coverage floor on core modules, container build, end-to-end smoke test.
- **Observability.** Structured logs keyed by run ID, per-stage timings, error tracking.
- **Dogfooding.** Run it on apps you are authorized to test, ideally ones that already have a manual test-case set, and compare what it finds against what you found.

## 7. Security, legal and ethics

- **Authorization gate.** Require domain verification (DNS TXT record or a file on the site) or an explicit written attestation before crawling beyond demo domains or sending security payloads. Warn on production-looking URLs. Safe mode on by default.
- **SSRF protection** once hosted: block private IP ranges, localhost and cloud metadata addresses; re-check DNS at request time.
- **Sandboxing.** Browsers run in containers with resource limits, timeouts and no host network.
- **Secrets.** Encrypted at rest; redacted in logs, reports and model prompts; saved sessions expire and are deleted on a schedule.
- **Data privacy.** DOM and screenshots can contain customer data. Define retention, make cloud-LLM use opt-in, offer a local-model option, and document exactly what is sent.
- **Polite crawling.** Rate limits, respect robots rules and site terms for external sites.

## 8. Risk register

- **LLM invents locators or steps.** Mitigation: validate against the DOM map, repair loop, human review gate.
- **Flaky tests destroy trust.** Mitigation: auto-wait, stable locators, retry classification, quarantine list.
- **Login complexity (SSO, MFA, CAPTCHA).** Mitigation: support uploaded `storage_state`, a recorded login script and TOTP; document what is unsupported.
- **Destructive side effects on real data.** Mitigation: safe mode, test-data prefixes, environment tagging, dry-run.
- **Scope creep for a solo builder.** Mitigation: phase exit criteria, a written MVP definition, no new feature before the gate.
- **Dependency churn (SDKs, model retirements).** Mitigation: provider adapter layer, pinned versions, model names in configuration.
- **LLM cost.** Mitigation: rules first, caching, per-run budget cap.
- **Crowded market.** Mitigation: lean on the differentiators in section 3 and test them with real users in the Phase 6 beta; consider showing early users a working demo even before Phase 4.
- **Capacity.** Mitigation: re-estimate at the end of each phase using actual hours.

## 9. Proposed repository layout

- `apps/api`: FastAPI service. `apps/web`: React UI.
- `packages/core`: `crawler`, `locators`, `ir`, `design`, `ai`, `codegen`, `runner`, `reporting` (pure Python, usable from CLI, API and workers).
- `workers`: queue consumers. `deploy`: Dockerfiles and docker-compose.
- `tests`: `unit`, `integration`, `e2e`, `fixtures`. `docs`: architecture notes and user guide.
- Practices: trunk-based branches with pull requests, pre-commit hooks (ruff, mypy), semantic version tags, a changelog.

## 10. Your next 10 actions (this week)

1. Rotate the Gemini key, add .gitignore, initialize Git, tag `v0.1-prototype`.
2. Fix the `tc_id` bug and move failure capture into a conftest.py hook; re-run the sample.
3. Save and reuse `storage_state` so tests start logged in.
4. Fix the crawl depth off-by-one so every visited page is analyzed.
5. Implement radio, checkbox and select actions in the generator.
6. Replace vacuous assertions with at least 3 real oracles (validation message, HTTP status, no console errors).
7. Pin requirements; add pyproject.toml, ruff and pytest.
8. Pick 3 fixture targets and start the seeded-bug demo app.
9. Draft Test IR schema v0.1 (JSON Schema).
10. Add a GitHub Actions workflow that runs lint and unit tests.

## 11. Decisions needed from you

- **Audience:** internal tool for your team, or a product for other companies? This decides when multi-user and security work moves earlier.
- **Hosting and budget:** local only, one VPS, or cloud.
- **LLM policy:** which providers, and whether page content may leave the machine.
- **Export priority:** Playwright Python, Selenium Python, or both first.
- **Weekly hours available,** so the week numbers above can become calendar dates.
