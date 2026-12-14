from __future__ import annotations

import tomllib
from pathlib import Path

from ai_engine.testcase_generator import TestCaseGenerator
from app import RunPayload
from config.settings import DEFAULT_AI_PROVIDER


def test_pyproject_and_pinned_requirements() -> None:
    """pyproject.toml configures ruff/pytest and requirements.txt pins all versions."""
    root = Path(__file__).resolve().parents[2]
    pyproject_data = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))

    assert "ruff" in pyproject_data["tool"]
    assert "pytest" in pyproject_data["tool"]
    assert pyproject_data["tool"]["pytest"]["ini_options"]["testpaths"] == ["tests"]

    req_lines = [
        line.strip()
        for line in (root / "requirements.txt").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    assert len(req_lines) >= 12
    for line in req_lines:
        assert "==" in line, f"Requirement must be pinned with ==: {line}"


def test_default_provider_is_rules() -> None:
    """Default test-design provider must be 'rules' until Prompt 3."""
    assert DEFAULT_AI_PROVIDER == "rules"
    payload = RunPayload(url="https://example.com")
    assert payload.ai_provider == "rules"
    gen = TestCaseGenerator(page_map={})
    assert gen.provider == "rules"
