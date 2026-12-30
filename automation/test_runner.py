from __future__ import annotations

from autotestai.runner.pytest_runner import PytestRunner


class TestRunner(PytestRunner):
    """Thin backward-compatible adapter over PytestRunner."""
