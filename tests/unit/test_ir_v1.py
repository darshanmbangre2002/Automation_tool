from __future__ import annotations

import json
from pathlib import Path

import pytest

from autotestai.ir import (
    IR_VERSION,
    ExpectedResult,
    IRStep,
    IRValidationError,
    LocatorCandidate,
    TargetLocator,
    TestCaseIR,
    TestSuiteIR,
    export_ir_schema,
    validate_suite_against_page_map,
)


def test_ir_schema_export_matches_docs_ir_schema() -> None:
    """Exported JSON Schema matches docs/ir.schema.json and declares ir_version."""
    root = Path(__file__).resolve().parents[2]
    schema_path = root / "docs" / "ir.schema.json"
    assert schema_path.exists()

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert "ir_version" in schema["properties"]
    assert schema["properties"]["ir_version"]["default"] == IR_VERSION
    assert "TestCaseIR" in schema["$defs"]
    tc_props = schema["$defs"]["TestCaseIR"]["properties"]
    for key in (
        "id",
        "title",
        "preconditions",
        "steps",
        "expected_results",
        "tags",
        "priority",
        "source",
        "status",
    ):
        assert key in tc_props


def test_ir_page_map_validator_catches_unknown_targets_and_bad_selects() -> None:
    """Validator enforces every step target and select option exists in page_map."""
    page_map = {
        "https://example.com/form": {
            "page_name": "Form",
            "url": "https://example.com/form",
            "elements": [
                {
                    "tagName": "input",
                    "type": "text",
                    "xpath": '//*[@id="username"]',
                    "locators": [{"strategy": "id", "value": '//*[@id="username"]', "rank": 4}],
                },
                {
                    "tagName": "select",
                    "type": "select",
                    "xpath": '//*[@id="role"]',
                    "options": [{"text": "QA", "value": "qa"}],
                },
            ],
        }
    }

    valid_suite = TestSuiteIR(
        cases=[
            TestCaseIR(
                id="TC001",
                title="Valid login fill",
                page_url="https://example.com/form",
                preconditions=["User on form"],
                steps=[
                    IRStep(action="navigate", target="https://example.com/form", intent="open"),
                    IRStep(
                        action="fill",
                        target=TargetLocator(
                            primary='//*[@id="username"]',
                            strategy="id_or_name",
                            candidates=[
                                LocatorCandidate(
                                    strategy="id_or_name",
                                    value='//*[@id="username"]',
                                    rank=4,
                                )
                            ],
                        ),
                        data="alice",
                        intent="enter username",
                    ),
                    IRStep(
                        action="select",
                        target='//*[@id="role"]',
                        data="qa",
                        intent="choose role",
                    ),
                ],
                expected_results=[ExpectedResult(oracle="no_5xx")],
                tags=["validation"],
                priority="high",
                source="rule",
                status="draft",
            )
        ]
    )
    assert validate_suite_against_page_map(valid_suite, page_map) == []

    bad_suite = TestSuiteIR(
        cases=[
            TestCaseIR(
                id="TC002",
                title="Unknown target",
                steps=[
                    IRStep(action="fill", target='//*[@id="missing"]', data="x"),
                    IRStep(action="select", target='//*[@id="role"]', data="admin"),
                ],
                expected_results=[ExpectedResult(oracle="no_5xx")],
            )
        ]
    )
    errors = validate_suite_against_page_map(bad_suite, page_map)
    assert len(errors) == 2
    assert "not found in page_map" in errors[0]
    assert "not in options" in errors[1]

    with pytest.raises(IRValidationError):
        validate_suite_against_page_map(bad_suite, page_map, raise_on_error=True)


def test_export_ir_schema_writes_valid_json(tmp_path: Path) -> None:
    out = export_ir_schema(tmp_path / "ir.schema.json")
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["title"] == "TestSuiteIR"
