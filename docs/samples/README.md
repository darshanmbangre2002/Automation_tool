# Sample Verification Reports (Phase 0)

Generated during Step 5 end-to-end verification using `provider="rules"` and safe mode enabled.

| File | Target | Outcome Summary |
| --- | --- | --- |
| `saucedemo_report.xml` | `https://www.saucedemo.com/` | 3 tests: 2 Pass (`TC002` SQLi, `TC003` XSS), 1 Fail (`TC001` real `Console errors detected: Permissions policy violation`). |
| `saucedemo_ExecutionReport.xlsx` | `https://www.saucedemo.com/` | Excel summary and test details workbook for `run_20261214T132635Z_b4699a`. |
| `saucedemo_ExecutionReport.pdf` | `https://www.saucedemo.com/` | PDF summary report with failure details and embedded screenshot. |
| `the_internet_report.xml` | `https://the-internet.herokuapp.com/login` | 6 tests across 2 crawled pages (`/login` and `/`): 2 Pass (`TC005`, `TC006`), 4 Fail (`TC004` real console network error; `TC001`-`TC003` real `TimeoutError` on `//button[text()="Login"]` due to child `<i>` node). |
| `the_internet_ExecutionReport.pdf` | `https://the-internet.herokuapp.com/login` | PDF summary report for `run_20261214T132545Z_555cbc`. |

All failures report their actual Playwright or oracle failure reasons with zero `NameError` occurrences.
