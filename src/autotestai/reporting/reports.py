from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from reports.excel_report import ExcelReportGenerator
from reports.pdf_report import PDFReportGenerator


def load_results_json(path: Path | str) -> list[dict[str, Any]]:
    """Load results list from a results.json file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("results"), list):
        return list(data["results"])
    if isinstance(data, list):
        return list(data)
    raise ValueError(f"Invalid results JSON structure in {path}")


def generate_reports(
    *,
    results: list[dict[str, Any]],
    target_url: str,
    reports_dir: Path | str,
    screenshots_dir: Path | str | None = None,
) -> dict[str, Path]:
    """Generate Excel and PDF execution reports using unified engine wrappers."""
    rep_dir = Path(reports_dir)
    ss_dir = Path(screenshots_dir) if screenshots_dir else rep_dir.parent / "screenshots"
    excel_path = Path(
        ExcelReportGenerator(
            results=results,
            target_url=target_url,
            reports_dir=rep_dir,
        ).generate()
    )
    pdf_path = Path(
        PDFReportGenerator(
            results=results,
            target_url=target_url,
            reports_dir=rep_dir,
            screenshots_dir=ss_dir,
        ).generate()
    )
    return {"excel": excel_path, "pdf": pdf_path}
