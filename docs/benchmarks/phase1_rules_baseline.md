# Phase 1 Rules Engine Benchmark Baseline

- **Timestamp (UTC):** 2026-12-30T18:46:36.361941+00:00
- **Provider:** `rules`
- **Seeded-Bug Recall:** **10/10 (100.0%)**
- **Clean-Build False Failures:** **0/55 (0.0%)**

## Seeded Bug Detection Breakdown

| Bug ID | Name | Route | Detected | Matched Test |
|---|---|---|---|---|
| BUG-01 | Missing required validation | `/register` | YES | `TC73507319` (empty_required_full_name_0) |
| BUG-02 | No email-format validation | `/register` | YES | `TC30650366` (invalid_email_email_1) |
| BUG-03 | Reflected XSS in search | `/search` | YES | `TC37077871` (security_xss_search__autotestai_bugapp) |
| BUG-04 | HTTP 500 on an apostrophe | `/register` | YES | `TC05073329` (special_chars_register__autotestai_bugapp) |
| BUG-05 | Broken redirect after login | `/login-redirect` | YES | `TC89894299` (verify_load_missing_redirect_target__autotestai_bugapp) |
| BUG-06 | Wrong status code | `/health-status` | YES | `TC09452838` (verify_load_system_status__autotestai_bugapp) |
| BUG-07 | Negative quantity accepted | `/orders` | YES | `TC67660116` (numeric_negative_quantity_1) |
| BUG-08 | Password echoed in the URL | `/login` | YES | `TC61088132` (happy_path_login_login__autotestai_bugapp) |
| BUG-09 | SQL text leaked in an error message | `/search` | YES | `TC78055266` (security_sqli_search__autotestai_bugapp) |
| BUG-10 | No max length | `/register` | YES | `TC42843885` (max_length_bio_max_50_chars_2) |
