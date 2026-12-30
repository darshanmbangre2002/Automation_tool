"""Playwright pytest runner with xdist support, retry-once flaky detection, and results.json."""

from autotestai.runner.pytest_runner import PytestRunner

__all__ = ["PytestRunner"]
