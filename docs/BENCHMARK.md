# AutoTestAI Seeded-Bug Benchmark (`docs/BENCHMARK.md`)

`fixtures/bugapp` is a self-contained FastAPI + Jinja2 target application built to measure AutoTestAI's real bug-detection recall and clean-build false-failure rate without external network variance.

It runs in two modes:
- **Buggy mode (default):** Contains 10 deliberately seeded functional, validation, status-code, and security defects.
- **Clean mode (`--clean`):** Enforces all validations, proper HTTP status codes, HTML auto-escaping, safe error messages, and POST redirects.

## Running BugApp Manually

```bash
# Buggy mode
python -m fixtures.bugapp.app --port 8099

# Clean reference mode
python -m fixtures.bugapp.app --clean --port 8099
```

## Seeded Bug Catalog (10 Bugs)

| ID | Bug | Route | Buggy Behavior | Clean Behavior | Primary Oracle |
|---|---|---|---|---|---|
| `BUG-01` | Missing required validation | `/register` | Empty `full_name` accepted with HTTP 200 and no inline error | HTTP 400 + visible `<span class="error-message">` | `inline_validation` |
| `BUG-02` | No email-format validation | `/register` | Invalid `email` string accepted silently with HTTP 200 | HTTP 400 + inline email error | `inline_validation` |
| `BUG-03` | Reflected XSS in search | `/search` | Query rendered raw with unescaped HTML (`| safe`) | Query HTML-escaped via Jinja2 autoescaping | `no_xss_reflection`, `no_js_dialog` |
| `BUG-04` | HTTP 500 on an apostrophe | `/register` | Apostrophe `'` in `full_name` causes HTTP 500 | Handled safely with HTTP 200 | `no_5xx` |
| `BUG-05` | Broken redirect after login | `/login-redirect` | Redirects to `/broken-dashboard-missing` (HTTP 404) | Redirects `302` to `/dashboard` (HTTP 200) | `http_status` (forbidden `[404, 500]`) |
| `BUG-06` | Wrong status code | `/health-status` | Returns HTTP 500 alongside healthy text | Returns HTTP 200 | `no_5xx`, `http_status` |
| `BUG-07` | Negative quantity accepted | `/orders` | Negative `quantity` accepted with HTTP 200 | HTTP 400 + inline error near `quantity` | `inline_validation` |
| `BUG-08` | Password echoed in the URL | `/login` | Login `<form method="get">` leaks `password=` in URL query | Login `<form method="post">` redirects `303 -> /dashboard` | `url_not_contains` |
| `BUG-09` | SQL text leaked in error message | `/search` | SQL-like input renders raw SQL syntax + table name | Safe `"No catalog items matched"` message | `no_sql_error` |
| `BUG-10` | No max length | `/register` | `bio` > 50 chars accepted without warning or error | HTTP 400 + inline max-length error | `inline_validation` |

## Running the Benchmark Suite

```bash
python scripts/benchmark.py
```

Outputs are written to `docs/benchmarks/`:
- `docs/benchmarks/phase1_rules_baseline.json`
- `docs/benchmarks/phase1_rules_baseline.md`
