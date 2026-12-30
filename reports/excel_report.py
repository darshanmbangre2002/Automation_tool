from datetime import datetime
from pathlib import Path
from typing import Any

import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from config.settings import REPORTS_DIR


class ExcelReportGenerator:
    def __init__(
        self,
        results: list[dict[str, Any]],
        target_url: str,
        reports_dir: Path | str | None = None,
    ) -> None:
        self.results = results
        self.target_url = target_url
        self.reports_dir = Path(reports_dir) if reports_dir else Path(REPORTS_DIR)
        self.output_path = self.reports_dir / "ExecutionReport.xlsx"

    def generate(self) -> str:
        """
        Generates a beautifully styled Excel execution report.
        """
        self.reports_dir.mkdir(parents=True, exist_ok=True)

        wb = openpyxl.Workbook()
        
        # Setup Sheet 1: Summary
        ws_summary = wb.active
        ws_summary.title = "Summary Dashboard"
        ws_summary.views.sheetView[0].showGridLines = True
        self._build_summary_sheet(ws_summary)

        # Setup Sheet 2: Details
        ws_details = wb.create_sheet(title="Test Details")
        ws_details.views.sheetView[0].showGridLines = True
        self._build_details_sheet(ws_details)

        # Save workbook
        wb.save(self.output_path)
        return str(self.output_path)

    def _build_summary_sheet(self, ws):
        # Palette and Fills
        primary_color = "2F4F4F"  # Dark Slate Gray
        header_fill = PatternFill(start_color=primary_color, end_color=primary_color, fill_type="solid")
        meta_fill = PatternFill(start_color="F5F5F5", end_color="F5F5F5", fill_type="solid")
        
        # Styles
        title_font = Font(name="Calibri", size=18, bold=True, color="FFFFFF")
        section_font = Font(name="Calibri", size=12, bold=True, color="2F4F4F")
        normal_bold = Font(name="Calibri", size=11, bold=True)
        normal_font = Font(name="Calibri", size=11)
        
        thin_border = Border(
            left=Side(style='thin', color='D3D3D3'),
            right=Side(style='thin', color='D3D3D3'),
            top=Side(style='thin', color='D3D3D3'),
            bottom=Side(style='thin', color='D3D3D3')
        )

        # Header Title
        ws.merge_cells("A1:D2")
        title_cell = ws["A1"]
        title_cell.value = "AUTONOMOUS TEST EXECUTION DASHBOARD"
        title_cell.font = title_font
        title_cell.fill = header_fill
        title_cell.alignment = Alignment(horizontal="center", vertical="center")

        # Metadata Section
        ws["A4"] = "Execution Metadata"
        ws["A4"].font = section_font
        
        meta_data = [
            ("Target Application:", self.target_url),
            ("Execution Timestamp:", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            ("Test Automation Tool:", "AI-Powered Autonomous Platform")
        ]
        
        row_idx = 5
        for label, val in meta_data:
            ws.cell(row=row_idx, column=1, value=label).font = normal_bold
            ws.cell(row=row_idx, column=1).fill = meta_fill
            ws.cell(row=row_idx, column=1).border = thin_border
            
            ws.merge_cells(start_row=row_idx, start_column=2, end_row=row_idx, end_column=4)
            val_cell = ws.cell(row=row_idx, column=2, value=val)
            val_cell.font = normal_font
            val_cell.border = thin_border
            
            # Apply border to merged cells manually
            for col in range(3, 5):
                ws.cell(row=row_idx, column=col).border = thin_border
            row_idx += 1

        # Summary Metrics Section
        ws.cell(row=9, column=1, value="Execution Metrics").font = section_font
        
        total = len(self.results)
        passed = sum(1 for r in self.results if r["status"] == "Pass")
        failed = sum(1 for r in self.results if r["status"] == "Fail")
        pass_rate = (passed / total * 100) if total > 0 else 0
        
        metrics = [
            ("Total Test Cases", total, "4682B4"),       # Steel Blue
            ("Passed Scenarios", passed, "2E8B57"),      # Sea Green
            ("Failed Scenarios", failed, "CD5C5C"),      # Indian Red
            ("Pass Percentage", f"{pass_rate:.1f}%", "8A2BE2") # Blue Violet
        ]
        
        col_idx = 1
        for title, val, color in metrics:
            # Card Header
            card_hdr = ws.cell(row=10, column=col_idx, value=title)
            card_hdr.font = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
            card_hdr.fill = PatternFill(start_color=color, end_color=color, fill_type="solid")
            card_hdr.alignment = Alignment(horizontal="center")
            card_hdr.border = thin_border
            
            # Card Value
            card_val = ws.cell(row=11, column=col_idx, value=val)
            card_val.font = Font(name="Calibri", size=16, bold=True)
            card_val.alignment = Alignment(horizontal="center", vertical="center")
            card_val.border = thin_border
            
            col_idx += 1

        # Auto-fit columns
        for col in ws.columns:
            max_len = max(len(str(cell.value or '')) for cell in col)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 15)

    def _build_details_sheet(self, ws):
        # Colors
        header_bg = "2F4F4F"
        pass_bg = "D4EFDF"  # Soft light green
        fail_bg = "FADBD8"  # Soft light red
        
        # Styles
        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color=header_bg, end_color=header_bg, fill_type="solid")
        header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
        
        pass_fill = PatternFill(start_color=pass_bg, end_color=pass_bg, fill_type="solid")
        fail_fill = PatternFill(start_color=fail_bg, end_color=fail_bg, fill_type="solid")
        
        thin_border = Border(
            left=Side(style='thin', color='D3D3D3'),
            right=Side(style='thin', color='D3D3D3'),
            top=Side(style='thin', color='D3D3D3'),
            bottom=Side(style='thin', color='D3D3D3')
        )
        
        # Table Headers
        headers = ["Test ID", "Scenario / Test Case Name", "Status", "Duration", "Error Details", "Screenshot Link"]
        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col_idx, value=h)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_align
            cell.border = thin_border

        # Populate Results
        for row_idx, r in enumerate(self.results, 2):
            # Test ID
            cell_id = ws.cell(row=row_idx, column=1, value=r["id"])
            cell_id.alignment = Alignment(horizontal="center")
            cell_id.font = Font(name="Calibri", size=10, bold=True)
            cell_id.border = thin_border
            
            # Name
            cell_name = ws.cell(row=row_idx, column=2, value=r["name"])
            cell_name.font = Font(name="Calibri", size=10)
            cell_name.border = thin_border
            
            # Status
            cell_status = ws.cell(row=row_idx, column=3, value=r["status"])
            cell_status.alignment = Alignment(horizontal="center")
            cell_status.font = Font(name="Calibri", size=10, bold=True)
            cell_status.border = thin_border
            if r["status"] == "Pass":
                cell_status.fill = pass_fill
            elif r["status"] in ("Skipped", "Flaky"):
                cell_status.fill = PatternFill(
                    start_color="FCF3CF", end_color="FCF3CF", fill_type="solid"
                )
            else:
                cell_status.fill = fail_fill

            # Duration
            cell_dur = ws.cell(row=row_idx, column=4, value=r["duration"])
            cell_dur.alignment = Alignment(horizontal="center")
            cell_dur.font = Font(name="Calibri", size=10)
            cell_dur.border = thin_border

            # Error / skip details
            err_val = r["error"] if r.get("error") else (r.get("reason") or "")
            cell_err = ws.cell(row=row_idx, column=5, value=err_val)
            cell_err.font = Font(name="Calibri", size=9, color="A52A2A")
            cell_err.alignment = Alignment(wrap_text=True)
            cell_err.border = thin_border

            # Screenshot Link
            cell_ss = ws.cell(row=row_idx, column=6)
            cell_ss.border = thin_border
            if r.get("screenshot"):
                ss_path = f"../screenshots/{Path(r['screenshot']).name}"
                cell_ss.value = "View Screenshot"
                cell_ss.hyperlink = ss_path
                cell_ss.font = Font(name="Calibri", size=10, color="0000FF", underline="single")
                cell_ss.alignment = Alignment(horizontal="center")
            else:
                cell_ss.value = "-"
                cell_ss.alignment = Alignment(horizontal="center")

        # Set row heights
        ws.row_dimensions[1].height = 25
        for r_idx in range(2, len(self.results) + 2):
            ws.row_dimensions[r_idx].height = 20

        # Auto-fit columns
        for col in ws.columns:
            max_len = 0
            for cell in col:
                val_str = str(cell.value or '')
                if cell.hyperlink:
                    val_str = "View Screenshot"
                # Handle long error messages nicely without making column super wide
                if cell.column == 5 and len(val_str) > 40:
                    val_str = val_str[:40]
                if len(val_str) > max_len:
                    max_len = len(val_str)
            col_letter = get_column_letter(col[0].column)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 12)
        
        # Specifically widen Error Column
        ws.column_dimensions['E'].width = 45
        ws.column_dimensions['B'].width = 35
