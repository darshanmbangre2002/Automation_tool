from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

IR_VERSION = "1.0"

StepAction = Literal[
    "navigate",
    "fill",
    "click",
    "check",
    "uncheck",
    "select",
    "press",
    "hover",
]

OracleType = Literal[
    "url_contains",
    "url_not_contains",
    "element_visible",
    "element_hidden",
    "inline_validation",
    "no_5xx",
    "no_console_errors",
    "no_js_dialog",
    "no_sql_error",
    "no_xss_reflection",
    "http_status",
]

Priority = Literal["high", "medium", "low"]
CaseSource = Literal["rule", "ai", "manual"]
CaseStatus = Literal["draft", "approved", "retired", "skipped"]


class LocatorCandidate(BaseModel):
    """A single ranked locator strategy for locating an element."""

    strategy: str
    value: str
    rank: int = Field(ge=1)
    is_fragile: bool = False
    unique_count: int = Field(default=1, ge=0)


class ElementFingerprint(BaseModel):
    """Lightweight structural fingerprint used for locator self-healing."""

    tag: str
    role: str = ""
    label: str = ""
    neighbor_text: str = ""


class TargetLocator(BaseModel):
    """Primary locator plus ranked fallback candidates and element fingerprint."""

    primary: str
    strategy: str = "xpath"
    candidates: list[LocatorCandidate] = Field(default_factory=list)
    fingerprint: ElementFingerprint | None = None

    def all_values(self) -> list[str]:
        values = [self.primary]
        for cand in self.candidates:
            if cand.value and cand.value not in values:
                values.append(cand.value)
        return values


class IRStep(BaseModel):
    """A single user action within a TestCaseIR."""

    action: StepAction
    target: TargetLocator | str = ""
    data: str = ""
    intent: str = ""
    is_destructive: bool = False


class ExpectedResult(BaseModel):
    """An explicit assertion oracle for verifying test outcomes."""

    oracle: OracleType
    parameters: dict[str, Any] = Field(default_factory=dict)
    description: str = ""


class TestCaseIR(BaseModel):
    """Canonical versioned Intermediate Representation of a test case."""

    __test__ = False
    ir_version: str = Field(default=IR_VERSION)
    id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    page_url: str = ""
    description: str = ""
    preconditions: list[str] = Field(default_factory=list)
    steps: list[IRStep] = Field(default_factory=list)
    expected_results: list[ExpectedResult] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    priority: Priority = "medium"
    source: CaseSource = "rule"
    status: CaseStatus = "draft"
    skip_reason: str | None = None
    prompt_version: str | None = None


class TestSuiteIR(BaseModel):
    """Top-level IR container for a generated test suite."""

    __test__ = False
    ir_version: str = Field(default=IR_VERSION)
    cases: list[TestCaseIR] = Field(default_factory=list)


class IRValidationError(ValueError):
    """Raised when Test IR fails structural or page-map validation."""


def export_ir_schema(output_path: Path | str) -> Path:
    """Export the canonical JSON Schema for TestSuiteIR to disk."""
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    schema = TestSuiteIR.model_json_schema()
    schema["$schema"] = "https://json-schema.org/draft/2020-12/schema"
    target.write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8")
    return target


def _collect_page_targets(
    page_map: dict[str, dict[str, Any]],
) -> tuple[set[str], dict[str, list[str]]]:
    """Collect every known locator string and select options across the page map."""
    known_targets: set[str] = set()
    select_options: dict[str, list[str]] = {}

    for page_data in page_map.values():
        for el in page_data.get("elements", []):
            el_targets: list[str] = []
            xpath = str(el.get("xpath", "")).strip()
            if xpath:
                el_targets.append(xpath)
            primary = str(el.get("primary", "")).strip()
            if primary:
                el_targets.append(primary)
            for cand in el.get("locators", []) or el.get("candidates", []):
                if isinstance(cand, dict) and cand.get("value"):
                    el_targets.append(str(cand["value"]).strip())
            for tgt in el_targets:
                known_targets.add(tgt)

            if str(el.get("type", "")).lower() == "select" and el.get("options"):
                opts = [
                    str(opt.get("value", ""))
                    for opt in el["options"]
                    if isinstance(opt, dict)
                ]
                for tgt in el_targets:
                    select_options[tgt] = opts

    return known_targets, select_options


def validate_case_against_page_map(
    case: TestCaseIR,
    page_map: dict[str, dict[str, Any]],
) -> list[str]:
    """Validate that every step target (and select option) in a case exists in page_map."""
    known_targets, select_options = _collect_page_targets(page_map)
    errors: list[str] = []

    for idx, step in enumerate(case.steps):
        if step.action == "navigate":
            continue
        target_values = (
            step.target.all_values()
            if isinstance(step.target, TargetLocator)
            else ([step.target.strip()] if step.target.strip() else [])
        )
        if not target_values:
            errors.append(
                f"{case.id} step {idx} ({step.action}): missing target locator."
            )
            continue

        matched_target = next((t for t in target_values if t in known_targets), None)
        if matched_target is None:
            errors.append(
                f"{case.id} step {idx} ({step.action}): target {target_values[0]!r} not found in page_map."
            )
            continue

        if step.action == "select" and matched_target in select_options:
            valid_opts = select_options[matched_target]
            if valid_opts and step.data not in valid_opts:
                errors.append(
                    f"{case.id} step {idx} (select): value {step.data!r} not in options {valid_opts}."
                )

    return errors


def validate_suite_against_page_map(
    suite: TestSuiteIR,
    page_map: dict[str, dict[str, Any]],
    *,
    raise_on_error: bool = False,
) -> list[str]:
    """Validate all cases in a TestSuiteIR against the crawled page_map."""
    errors: list[str] = []
    for case in suite.cases:
        errors.extend(validate_case_against_page_map(case, page_map))
    if errors and raise_on_error:
        raise IRValidationError("; ".join(errors))
    return errors
