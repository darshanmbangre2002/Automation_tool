from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape

from autotestai.ir import TargetLocator, TestCaseIR, TestSuiteIR
from config.safety import element_destructive_reason, find_destructive_match
from config.settings import GENERATED_TESTS_DIR, OUTPUT_DIR, SCREENSHOTS_DIR

_TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def _py_double_quote(value: object) -> str:
    """Serialize a Python string into a double-quoted Python string literal."""
    return json.dumps("" if value is None else str(value), ensure_ascii=False)


def _clean_doc(value: object) -> str:
    text = str(value or "").replace('"""', '\\"\\"\\"').replace("\n", " ").strip()
    return f" {text} " if text else " AutoTestAI case. "


def _safe_identifier(value: str, fallback: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]", "_", value).strip("_")
    return cleaned or fallback


def _locator_expr(selector: str) -> str:
    sel = selector.strip()
    if sel.startswith("label="):
        lbl = sel[len("label=") :]
        return f"page.get_by_label({_py_double_quote(lbl)}, exact=True).first"
    if sel.startswith("/") and not sel.startswith("//"):
        return f"page.locator({_py_double_quote(f'xpath={sel}')}).first"
    return f"page.locator({_py_double_quote(sel)}).first"


def _resolve_selector(action: dict[str, Any]) -> str:
    xpath = str(action.get("xpath", "") or "").strip()
    if xpath:
        return xpath
    target = action.get("target")
    if isinstance(target, TargetLocator):
        return target.primary
    if isinstance(target, dict):
        return str(target.get("primary", "") or "")
    if isinstance(target, str):
        return target
    return ""


def _case_to_template_context(tc: TestCaseIR | dict[str, Any], safe_mode: bool) -> dict[str, Any]:
    if isinstance(tc, TestCaseIR):
        from autotestai.design import ir_case_to_legacy_dict

        raw = ir_case_to_legacy_dict(tc)
        # Prefer IR TargetLocator.primary when direct IR compilation is requested
        for act, step in zip(raw["actions"], tc.steps, strict=False):
            if isinstance(step.target, TargetLocator):
                act["xpath"] = step.target.primary
                if step.is_destructive and safe_mode and not raw.get("skip_reason"):
                    raw["skip_reason"] = (
                        f"Safe mode skipped destructive step '{step.intent or step.action}'"
                    )
    else:
        raw = tc

    tc_id = _safe_identifier(str(raw.get("id", "TC000")), "TC000")
    raw_name = str(raw.get("name", f"test_{tc_id}"))
    safe_name = _safe_identifier(raw_name, f"case_{tc_id}")
    description = str(raw.get("description", ""))

    skip_reason: str | None = raw.get("skip_reason")
    raw_actions = list(raw.get("actions", []))

    if not skip_reason and safe_mode:
        for action in raw_actions:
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

    actions: list[dict[str, str]] = []
    for action in raw_actions:
        act_type = str(action.get("type", ""))
        selector = _resolve_selector(action)
        val_raw = str(action.get("value", "") or "")
        lbl = str(action.get("label", "") or "").replace("\n", " ")

        norm_type = act_type
        if act_type == "radio":
            norm_type = "check"
        elif act_type == "checkbox":
            norm_type = (
                "uncheck"
                if val_raw.lower() in ("uncheck", "false", "0", "no", "off")
                else "check"
            )
        elif act_type == "select" and not val_raw:
            norm_type = "select_index_0"

        actions.append(
            {
                "type": norm_type,
                "label": lbl,
                "locator_expr": _locator_expr(selector),
                "value_q": _py_double_quote(val_raw),
            }
        )

    assertions: list[dict[str, Any]] = []
    for assertion in raw.get("assertions", []):
        assert_type = str(assertion.get("type", ""))
        raw_val = str(assertion.get("value", "") or "")
        if assert_type in ("url_contains", "url_not_contains", "text_visible") and not raw_val.strip():
            continue
        params = assertion.get("parameters") or {}
        if assert_type == "inline_validation" and not raw_val and params.get("target"):
            raw_val = str(params["target"])
        expected_status = params.get("expected")
        forbidden_statuses = params.get("forbidden") or (
            [int(params["not_status"])] if "not_status" in params else None
        )
        assertions.append(
            {
                "type": assert_type,
                "description": str(assertion.get("description", assert_type)).replace("\n", " "),
                "locator_expr": _locator_expr(raw_val),
                "value_q": _py_double_quote(raw_val),
                "expected_status": repr(expected_status),
                "forbidden_statuses": repr(forbidden_statuses),
            }
        )

    return {
        "id": tc_id,
        "safe_name": safe_name,
        "description": description,
        "skip_reason": skip_reason,
        "actions": actions,
        "assertions": assertions,
    }


class JinjaPlaywrightGenerator:
    """Compiles Test IR / test specs into Playwright Python suites via Jinja2 templates."""

    def __init__(
        self,
        test_cases: list[dict[str, Any]] | list[TestCaseIR] | TestSuiteIR,
        output_file_name: str = "test_generated_suite.py",
        run_id: str = "default",
        output_dir: Path | str | None = None,
        screenshots_dir: Path | str | None = None,
        traces_dir: Path | str | None = None,
        videos_dir: Path | str | None = None,
        storage_state_path: Path | str | None = None,
        safe_mode: bool = True,
    ) -> None:
        if isinstance(test_cases, TestSuiteIR):
            self.test_cases: list[Any] = list(test_cases.cases)
        else:
            self.test_cases = list(test_cases)
        self.run_id = run_id
        self.safe_mode = safe_mode
        self.tests_dir = Path(output_dir) if output_dir else Path(GENERATED_TESTS_DIR)
        self.screenshots_dir = (
            Path(screenshots_dir) if screenshots_dir else Path(SCREENSHOTS_DIR)
        )
        self.traces_dir = (
            Path(traces_dir) if traces_dir else Path(OUTPUT_DIR) / "traces"
        )
        self.videos_dir = (
            Path(videos_dir) if videos_dir else self.traces_dir.parent / "videos"
        )
        self.storage_state_path = (
            Path(storage_state_path) if storage_state_path else None
        )
        self.output_path = self.tests_dir / output_file_name
        self.conftest_path = self.tests_dir / "conftest.py"

        self._env = Environment(
            loader=FileSystemLoader(str(_TEMPLATES_DIR)),
            autoescape=select_autoescape(default_for_string=False, default=False),
            trim_blocks=True,
            lstrip_blocks=True,
            keep_trailing_newline=True,
        )
        self._env.filters["py_repr"] = _py_double_quote
        self._env.filters["clean_doc"] = _clean_doc

    def generate_conftest(self) -> Path:
        """Render conftest.py with storage_state, screenshot, trace, video, console & network capture."""
        self.tests_dir.mkdir(parents=True, exist_ok=True)
        template = self._env.get_template("conftest.py.j2")
        rendered = template.render(
            run_id_literal=repr(self.run_id),
            screenshots_dir_literal=repr(str(self.screenshots_dir.resolve())),
            traces_dir_literal=repr(str(self.traces_dir.resolve())),
            videos_dir_literal=repr(str(self.videos_dir.resolve())),
            storage_state_literal=(
                repr(str(self.storage_state_path.resolve()))
                if self.storage_state_path is not None
                else "None"
            ),
        )
        self.conftest_path.write_text(rendered, encoding="utf-8")
        return self.conftest_path

    def generate_code(self) -> str:
        """Render the Playwright pytest suite and companion conftest.py, returning the suite path."""
        self.tests_dir.mkdir(parents=True, exist_ok=True)
        self.generate_conftest()

        prepared_cases = [
            _case_to_template_context(tc, safe_mode=self.safe_mode)
            for tc in self.test_cases
        ]
        template = self._env.get_template("suite.py.j2")
        rendered = template.render(test_cases=prepared_cases)
        self.output_path.write_text(rendered, encoding="utf-8")
        return str(self.output_path)
