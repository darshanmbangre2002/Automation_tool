from __future__ import annotations

from pathlib import Path
from typing import Any

from config.safety import element_destructive_reason, find_destructive_match
from config.settings import GENERATED_TESTS_DIR, OUTPUT_DIR, SCREENSHOTS_DIR


class PlaywrightGenerator:
    """Compiles structured test case specifications into runnable Playwright pytest suites."""

    def __init__(
        self,
        test_cases: list[dict[str, Any]],
        output_file_name: str = "test_generated_suite.py",
        run_id: str = "default",
        output_dir: Path | str | None = None,
        screenshots_dir: Path | str | None = None,
        traces_dir: Path | str | None = None,
        storage_state_path: Path | str | None = None,
        safe_mode: bool = True,
    ) -> None:
        self.test_cases = test_cases
        self.run_id = run_id
        self.safe_mode = safe_mode
        self.tests_dir = Path(output_dir) if output_dir else Path(GENERATED_TESTS_DIR)
        self.screenshots_dir = (
            Path(screenshots_dir) if screenshots_dir else Path(SCREENSHOTS_DIR)
        )
        self.traces_dir = (
            Path(traces_dir) if traces_dir else Path(OUTPUT_DIR) / "traces"
        )
        self.storage_state_path = (
            Path(storage_state_path) if storage_state_path else None
        )
        self.output_path = self.tests_dir / output_file_name
        self.conftest_path = self.tests_dir / "conftest.py"

    def generate_conftest(self) -> Path:
        """Write a pytest conftest.py that captures screenshots, error text, and traces on failure."""
        self.tests_dir.mkdir(parents=True, exist_ok=True)
        screenshots_dir_literal = repr(str(self.screenshots_dir.resolve()))
        traces_dir_literal = repr(str(self.traces_dir.resolve()))
        storage_state_literal = (
            repr(str(self.storage_state_path.resolve()))
            if self.storage_state_path is not None
            else "None"
        )
        run_id_literal = repr(self.run_id)

        conftest_code = f'''# Automatically generated pytest fixtures and failure evidence hooks
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Iterator

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

DEFAULT_RUN_ID = {run_id_literal}
SCREENSHOTS_DIR = Path({screenshots_dir_literal})
TRACES_DIR = Path({traces_dir_literal})
_STORAGE_STATE_RAW = {storage_state_literal}
STORAGE_STATE_PATH = Path(_STORAGE_STATE_RAW) if _STORAGE_STATE_RAW else None


def _extract_tc_id(node_name: str) -> str:
    match = re.search(r"(TC\\d+)", node_name)
    if match:
        return match.group(1)
    safe_name = re.sub(r"[^a-zA-Z0-9_-]+", "_", node_name).strip("_")
    return safe_name or "TC000"


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as p:
        launched = p.chromium.launch(headless=True)
        try:
            yield launched
        finally:
            launched.close()


@pytest.fixture()
def context(browser: Browser, request: pytest.FixtureRequest) -> Iterator[BrowserContext]:
    context_kwargs: dict[str, Any] = {{
        "viewport": {{"width": 1280, "height": 720}},
        "ignore_https_errors": True,
    }}
    if STORAGE_STATE_PATH is not None and STORAGE_STATE_PATH.exists():
        context_kwargs["storage_state"] = str(STORAGE_STATE_PATH)
    ctx = browser.new_context(**context_kwargs)
    ctx.tracing.start(screenshots=True, snapshots=True, sources=True)
    setattr(request.node, "_autotestai_trace_stopped", False)
    try:
        yield ctx
    finally:
        if not getattr(request.node, "_autotestai_trace_stopped", False):
            try:
                ctx.tracing.stop()
            except Exception:
                pass
        ctx.close()


@pytest.fixture()
def page(context: BrowserContext) -> Iterator[Page]:
    pg = context.new_page()
    server_errors: list[str] = []
    console_errors: list[str] = []
    setattr(pg, "_autotestai_server_errors", server_errors)
    setattr(pg, "_autotestai_console_errors", console_errors)

    def _on_response(response: Any) -> None:
        if response.status >= 500:
            server_errors.append(f"{{response.status}} {{response.url}}")

    def _on_console(msg: Any) -> None:
        if msg.type == "error":
            console_errors.append(msg.text)

    def _on_pageerror(err: Any) -> None:
        console_errors.append(str(err))

    pg.on("response", _on_response)
    pg.on("console", _on_console)
    pg.on("pageerror", _on_pageerror)
    try:
        yield pg
    finally:
        if not pg.is_closed():
            pg.close()


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item: pytest.Item, call: pytest.CallInfo[object]):
    outcome = yield
    rep = outcome.get_result()
    setattr(item, f"rep_{{rep.when}}", rep)

    if rep.when != "call" or not rep.failed:
        return

    run_id = os.environ.get("AUTOTESTAI_RUN_ID", DEFAULT_RUN_ID)
    tc_id = _extract_tc_id(item.name)
    prefix = f"{{run_id}}_{{tc_id}}"

    SCREENSHOTS_DIR.mkdir(parents=True, exist_ok=True)
    TRACES_DIR.mkdir(parents=True, exist_ok=True)

    funcargs = getattr(item, "funcargs", {{}})
    pg = funcargs.get("page")
    if pg is not None and not pg.is_closed():
        try:
            pg.screenshot(path=str(SCREENSHOTS_DIR / f"{{prefix}}.png"))
        except Exception:
            pass

    error_text = getattr(rep, "longreprtext", "") or str(
        call.excinfo.value if call.excinfo else "Test failed"
    )
    try:
        (SCREENSHOTS_DIR / f"{{prefix}}_error.txt").write_text(
            error_text, encoding="utf-8"
        )
    except Exception:
        pass

    ctx = funcargs.get("context")
    if ctx is not None and not getattr(item, "_autotestai_trace_stopped", False):
        try:
            ctx.tracing.stop(path=str(TRACES_DIR / f"{{prefix}}_trace.zip"))
            setattr(item, "_autotestai_trace_stopped", True)
        except Exception:
            pass
'''
        self.conftest_path.write_text(conftest_code, encoding="utf-8")
        return self.conftest_path

    def generate_code(self) -> str:
        """Generate the Python Playwright pytest test file and companion conftest.py."""
        self.tests_dir.mkdir(parents=True, exist_ok=True)
        self.generate_conftest()

        code_lines = [
            "# Automatically generated by AutoTestAI",
            "import re",
            "import pytest",
            "from playwright.sync_api import Page, expect",
            "",
            "",
            "def _assert_inline_validation(page: Page, target_xpath: str) -> None:",
            '    """Assert visible inline validation feedback near target_xpath or native invalidity."""',
            "    locator = page.locator(target_xpath).first",
            "    result = locator.evaluate(",
            '        r"""(el) => {',
            "            const isVisible = (node) => {",
            "                if (!node) return false;",
            "                const style = window.getComputedStyle(node);",
            "                if (style.display === 'none' || style.visibility === 'hidden') return false;",
            "                return node.offsetWidth > 0 || node.offsetHeight > 0 || node.getClientRects().length > 0;",
            "            };",
            "            const nativeInvalid = typeof el.checkValidity === 'function' && !el.checkValidity();",
            "            const validationMsg = (el.validationMessage || '').trim();",
            "            const ariaInvalid = el.getAttribute('aria-invalid') === 'true';",
            "            const ids = [el.getAttribute('aria-errormessage'), el.getAttribute('aria-describedby')].filter(Boolean);",
            "            for (const rawId of ids) {",
            "                for (const id of rawId.split(/\\s+/)) {",
            "                    const ref = document.getElementById(id);",
            "                    if (ref && isVisible(ref) && ref.textContent.trim().length > 0) {",
            "                        return { ok: true, reason: ref.textContent.trim() };",
            "                    }",
            "                }",
            "            }",
            "            const container = el.closest('.form-group, .field, .input-group, .form-field, form, div, td, li') || el.parentElement;",
            "            if (container) {",
            "                const errSelector = '[role=\"alert\"], .error, .error-message, .invalid-feedback, .field-error, .help-block, .validation-error, [data-error]';",
            "                for (const errEl of container.querySelectorAll(errSelector)) {",
            "                    if (errEl !== el && isVisible(errEl) && errEl.textContent.trim().length > 0) {",
            "                        return { ok: true, reason: errEl.textContent.trim() };",
            "                    }",
            "                }",
            "            }",
            "            if (nativeInvalid && validationMsg.length > 0) {",
            "                return { ok: true, reason: validationMsg };",
            "            }",
            "            if (ariaInvalid) {",
            "                return { ok: true, reason: 'aria-invalid=true' };",
            "            }",
            "            return { ok: false, reason: 'No inline validation message or invalid field state detected.' };",
            '        }"""',
            "    )",
            '    assert result["ok"], result["reason"]',
            "",
            "",
        ]

        for tc in self.test_cases:
            tc_id = tc.get("id", "TC000")
            name = tc.get("name", f"test_{tc_id}")
            desc = tc.get("description", "").replace('"', '\\"')

            skip_reason = tc.get("skip_reason")
            if not skip_reason and self.safe_mode:
                for action in tc.get("actions", []):
                    if action.get("type") == "click":
                        target_el = action.get("target_element")
                        if isinstance(target_el, dict):
                            skip_reason = element_destructive_reason(target_el)
                        if not skip_reason:
                            matched = find_destructive_match(
                                str(action.get("label", "")),
                                str(action.get("xpath", "")),
                                str(action.get("value", "")),
                            )
                            if matched:
                                skip_reason = (
                                    f"Safe mode skipped destructive click "
                                    f"'{action.get('label') or action.get('xpath')}' "
                                    f"(matched '{matched}')"
                                )
                        if skip_reason:
                            break

            if skip_reason:
                safe_reason = str(skip_reason).replace('"', '\\"')
                code_lines.append(f'@pytest.mark.skip(reason="{safe_reason}")')
                code_lines.append(f"def test_{tc_id}_{name}(page: Page) -> None:")
                code_lines.append(f'    """ {desc} """')
                code_lines.append(f'    pytest.skip("{safe_reason}")')
                code_lines.append("")
                code_lines.append("")
                continue

            code_lines.append(f"def test_{tc_id}_{name}(page: Page) -> None:")
            code_lines.append(f'    """ {desc} """')

            actions = tc.get("actions", [])
            assertions = tc.get("assertions", [])
            if not actions and not assertions:
                code_lines.append("    pass")
                code_lines.append("")
                code_lines.append("")
                continue

            # Generate Actions (no try/except; conftest hook captures failure evidence)
            for action in actions:
                act_type = action.get("type")
                xpath = action.get("xpath", "").replace('"', '\\"')
                val = action.get("value", "").replace('"', '\\"')
                lbl = action.get("label", "")

                code_lines.append(f"    # {lbl}")
                if act_type == "navigate":
                    code_lines.append(
                        f'    page.goto("{val}", wait_until="domcontentloaded")'
                    )
                elif act_type == "fill":
                    code_lines.append(f'    page.locator("{xpath}").first.fill("{val}")')
                elif act_type == "click":
                    code_lines.append(f'    page.locator("{xpath}").first.click()')
                elif act_type in ("check", "radio"):
                    code_lines.append(f'    page.locator("{xpath}").first.check()')
                elif act_type == "checkbox":
                    if val.lower() in ("uncheck", "false", "0", "no", "off"):
                        code_lines.append(
                            f'    page.locator("{xpath}").first.uncheck()'
                        )
                    else:
                        code_lines.append(f'    page.locator("{xpath}").first.check()')
                elif act_type == "uncheck":
                    code_lines.append(f'    page.locator("{xpath}").first.uncheck()')
                elif act_type == "select":
                    if val:
                        code_lines.append(
                            f'    page.locator("{xpath}").first.select_option("{val}")'
                        )
                    else:
                        code_lines.append(
                            f'    page.locator("{xpath}").first.select_option(index=0)'
                        )

                code_lines.append("    page.wait_for_timeout(500)")

            # Generate Assertions (skip vacuous empty checks)
            for assertion in assertions:
                assert_type = assertion.get("type")
                raw_val = str(assertion.get("value", ""))
                val = raw_val.replace('"', '\\"')
                assert_desc = assertion.get("description", "")

                if assert_type in ("url_contains", "text_visible") and not raw_val.strip():
                    continue

                code_lines.append(f"    # Assert: {assert_desc}")
                if assert_type == "url_contains":
                    code_lines.append(
                        f'    expect(page).to_have_url(re.compile(re.escape("{val}")), timeout=5000)'
                    )
                elif assert_type == "element_visible":
                    code_lines.append(
                        f'    expect(page.locator("{val}").first).to_be_visible(timeout=5000)'
                    )
                elif assert_type == "text_visible":
                    code_lines.append(
                        f'    expect(page.locator("body")).to_contain_text("{val}", timeout=5000, ignore_case=True)'
                    )
                elif assert_type == "element_hidden":
                    code_lines.append(
                        f'    expect(page.locator("{val}").first).to_be_hidden(timeout=5000)'
                    )
                elif assert_type == "inline_validation":
                    code_lines.append(f'    _assert_inline_validation(page, "{val}")')
                elif assert_type == "no_5xx":
                    code_lines.append(
                        '    server_errors = getattr(page, "_autotestai_server_errors", [])'
                    )
                    code_lines.append(
                        '    assert not server_errors, f"HTTP 5xx responses detected: {server_errors}"'
                    )
                elif assert_type == "no_console_errors":
                    code_lines.append(
                        '    console_errors = getattr(page, "_autotestai_console_errors", [])'
                    )
                    code_lines.append(
                        '    assert not console_errors, f"Console errors detected: {console_errors}"'
                    )

            code_lines.append("")
            code_lines.append("")

        self.output_path.write_text("\n".join(code_lines), encoding="utf-8")
        return str(self.output_path)
