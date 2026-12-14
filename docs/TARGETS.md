# Approved Test Targets (`docs/TARGETS.md`)

These public practice and demo applications are approved for automated crawling, functional testing, and authorized security-payload checks in safe mode.

| Target | URL | Notes / Public Demo Scope |
| --- | --- | --- |
| Playwright TodoMVC Demo | `https://demo.playwright.dev/todomvc/` | Client-side Todo list SPA; good for input, checkbox, filter, and auto-wait verification. |
| The Internet — Login | `https://the-internet.herokuapp.com/login` | Public authentication practice form (`tomsmith` / `SuperSecretPassword!`). |
| SauceDemo | `https://www.saucedemo.com/` | Public e-commerce practice site (`standard_user` / `secret_sauce`). |

## Safety Policy

- Security test payloads (SQL injection, XSS) must only run against `localhost` / `127.0.0.1` or hosts explicitly listed in this file.
- Safe mode remains enabled by default so destructive controls (`delete`, `remove`, `logout`, `sign out`, `pay`, `purchase`, `confirm order`) are never clicked.
