from datetime import datetime
from pathlib import Path
from typing import Any

from fpdf import FPDF

from config.settings import OUTPUT_DIR, REPORTS_DIR, SCREENSHOTS_DIR


def clean_latin1(text):
    if not text:
        return ""
    replacements = {
        "\u2018": "'", "\u2019": "'",
        "\u201c": '"', "\u201d": '"',
        "\u2013": "-", "\u2014": "-",
    }
    for orig, rep in replacements.items():
        text = text.replace(orig, rep)
    return text.encode('latin-1', 'replace').decode('latin-1')

class AutonomousPDFReport(FPDF):
    def header(self):
        # Draw top accent bar
        self.set_fill_color(47, 79, 79) # Dark Slate Gray
        self.rect(0, 0, 210, 20, "F")
        
        self.set_font("Helvetica", "B", 14)
        self.set_text_color(255, 255, 255)
        self.cell(0, 5, "AUTONOMOUS QA TEST EXECUTION REPORT", ln=True, align="C")
        self.ln(10)

    def footer(self):
        # Position at 1.5 cm from bottom
        self.set_y(-15)
        self.set_font("Helvetica", "I", 8)
        self.set_text_color(128, 128, 128)
        # Page number
        self.cell(0, 10, f"Page {self.page_no()}/{{nb}}", align="C")

class PDFReportGenerator:
    def __init__(
        self,
        results: list[dict[str, Any]],
        target_url: str,
        reports_dir: Path | str | None = None,
        screenshots_dir: Path | str | None = None,
    ) -> None:
        self.results = results
        self.target_url = target_url
        self.reports_dir = Path(reports_dir) if reports_dir else Path(REPORTS_DIR)
        self.screenshots_dir = (
            Path(screenshots_dir) if screenshots_dir else Path(SCREENSHOTS_DIR)
        )
        self.output_path = self.reports_dir / "ExecutionReport.pdf"

    def generate(self) -> str:
        """
        Creates the PDF report.
        """
        self.reports_dir.mkdir(parents=True, exist_ok=True)

        pdf = AutonomousPDFReport(orientation="P", unit="mm", format="A4")
        pdf.alias_nb_pages()
        pdf.set_auto_page_break(auto=True, margin=20)
        pdf.add_page()
        
        # 1. Summary Statistics Section
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(47, 79, 79)
        pdf.cell(0, 8, "Execution Summary", ln=True)
        pdf.line(pdf.get_x(), pdf.get_y(), pdf.get_x() + 190, pdf.get_y())
        pdf.ln(3)

        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(50, 50, 50)
        
        total = len(self.results)
        passed = sum(1 for r in self.results if r["status"] == "Pass")
        failed = sum(1 for r in self.results if r["status"] == "Fail")
        pass_rate = (passed / total * 100) if total > 0 else 0
        
        pdf.cell(50, 6, "Target Application URL:", ln=False)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, clean_latin1(self.target_url), ln=True)
        
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(50, 6, "Execution Timestamp:", ln=False)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), ln=True)
        
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(50, 6, "Total Test Cases Run:", ln=False)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, str(total), ln=True)
        
        pdf.set_font("Helvetica", "", 10)
        pdf.cell(50, 6, "Passed Scenarios:", ln=False)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(46, 139, 87) # green
        pdf.cell(0, 6, str(passed), ln=True)
        
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(50, 50, 50)
        pdf.cell(50, 6, "Failed Scenarios:", ln=False)
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(205, 92, 92) # red
        pdf.cell(0, 6, str(failed), ln=True)
        
        pdf.set_font("Helvetica", "", 10)
        pdf.set_text_color(50, 50, 50)
        pdf.cell(50, 6, "Pass Rate Percentage:", ln=False)
        pdf.set_font("Helvetica", "B", 10)
        pdf.cell(0, 6, f"{pass_rate:.1f}%", ln=True)
        pdf.ln(8)

        # 2. Detailed Test Results Table
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(47, 79, 79)
        pdf.cell(0, 8, "Detailed Test Outcomes", ln=True)
        pdf.line(pdf.get_x(), pdf.get_y(), pdf.get_x() + 190, pdf.get_y())
        pdf.ln(3)

        # Table Header
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_fill_color(47, 79, 79)
        pdf.set_text_color(255, 255, 255)
        
        pdf.cell(15, 7, "ID", border=1, fill=True, align="C")
        pdf.cell(110, 7, "Test Case Name", border=1, fill=True)
        pdf.cell(20, 7, "Status", border=1, fill=True, align="C")
        pdf.cell(20, 7, "Duration", border=1, fill=True, align="C")
        pdf.cell(25, 7, "Screenshot", border=1, fill=True, align="C")
        pdf.ln()

        # Table Content
        pdf.set_font("Helvetica", "", 9)
        pdf.set_text_color(50, 50, 50)
        
        for r in self.results:
            pdf.cell(15, 6, r["id"], border=1, align="C")
            
            # Truncate long names to fit in 110mm width
            name = clean_latin1(r["name"])
            if len(name) > 60:
                name = name[:57] + "..."
            pdf.cell(110, 6, name, border=1)
            
            # Status styling
            status = r["status"]
            if status == "Pass":
                pdf.set_text_color(46, 139, 87) # green
                pdf.set_font("Helvetica", "B", 9)
            elif status in ("Skipped", "Flaky"):
                pdf.set_text_color(180, 120, 20) # amber
                pdf.set_font("Helvetica", "B", 9)
            else:
                pdf.set_text_color(205, 92, 92) # red
                pdf.set_font("Helvetica", "B", 9)
                
            pdf.cell(20, 6, status, border=1, align="C")
            
            pdf.set_text_color(50, 50, 50)
            pdf.set_font("Helvetica", "", 9)
            pdf.cell(20, 6, r["duration"], border=1, align="C")
            
            ss_label = "Yes" if r["screenshot"] else "No"
            pdf.cell(25, 6, ss_label, border=1, align="C")
            pdf.ln()

        # 3. Failures & Screen Captures Section (Only if failures exist)
        if failed > 0:
            pdf.add_page()
            pdf.set_font("Helvetica", "B", 12)
            pdf.set_text_color(47, 79, 79)
            pdf.cell(0, 8, "Failure Analyses & Screenshots", ln=True)
            pdf.line(pdf.get_x(), pdf.get_y(), pdf.get_x() + 190, pdf.get_y())
            pdf.ln(5)

            for r in self.results:
                if r["status"] == "Fail":
                    pdf.set_font("Helvetica", "B", 10)
                    pdf.set_text_color(205, 92, 92)
                    pdf.cell(0, 6, f"{r['id']} - {clean_latin1(r['name'])}", ln=True)
                    
                    # Print Error Details
                    pdf.set_font("Helvetica", "", 8)
                    pdf.set_text_color(100, 100, 100)
                    err_msg = clean_latin1(r['error'] or 'Unknown assertion failure')
                    pdf.multi_cell(0, 4, f"Error Message:\n{err_msg}")
                    pdf.ln(2)

                    # Embed screenshot
                    if r["screenshot"]:
                        ss_abs_path = Path(OUTPUT_DIR) / r["screenshot"]
                        if not ss_abs_path.exists():
                            ss_abs_path = self.screenshots_dir / Path(r["screenshot"]).name
                        if ss_abs_path.exists():
                            try:
                                # We scale the image to fit the page nicely (e.g. width=130mm, height=75mm)
                                pdf.image(str(ss_abs_path), w=130)
                                pdf.ln(5)
                            except (OSError, ValueError, RuntimeError) as img_err:
                                pdf.cell(0, 5, f"[Failed to embed screenshot: {img_err}]", ln=True)
                                pdf.ln(2)
                        else:
                            pdf.cell(0, 5, "[Screenshot file missing]", ln=True)
                            pdf.ln(2)
                    pdf.ln(5)

        pdf.output(self.output_path)
        return str(self.output_path)
