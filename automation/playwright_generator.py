from __future__ import annotations

from pathlib import Path
from typing import Any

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
    ) -> None:
        self.test_cases = test_cases
        self.run_id = run_id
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
            "from playwright.sync_api import Page, expect",
            "",
            "",
        ]

        for tc in self.test_cases:
            tc_id = tc.get("id", "TC000")
            name = tc.get("name", f"test_{tc_id}")
            desc = tc.get("description", "").replace('"', '\\"')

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
                elif act_type == "check":
                    code_lines.append(f'    page.locator("{xpath}").first.check()')
                elif act_type == "uncheck":
                    code_lines.append(f'    page.locator("{xpath}").first.uncheck()')
                elif act_type == "select":
                    code_lines.append(
                        f'    page.locator("{xpath}").first.select_option("{val}")'
                    )

                code_lines.append("    page.wait_for_timeout(500)")

            # Generate Assertions
            for assertion in assertions:
                assert_type = assertion.get("type")
                val = assertion.get("value", "").replace('"', '\\"')
                assert_desc = assertion.get("description", "")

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

            code_lines.append("")
            code_lines.append("")

        self.output_path.write_text("\n".join(code_lines), encoding="utf-8")
        return str(self.output_path)
