"""Seeded-bug FastAPI + Jinja2 fixture application for AutoTestAI benchmarking."""

from fixtures.bugapp.app import BUG_CATALOG, create_bugapp

__all__ = ["BUG_CATALOG", "create_bugapp"]
