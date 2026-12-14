from __future__ import annotations

import logging
import threading
import traceback
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks, FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from ai_engine.testcase_generator import TestCaseGenerator
from automation.playwright_generator import PlaywrightGenerator
from automation.test_runner import TestRunner
from config.settings import (
    DEFAULT_AI_PROVIDER,
    HOST,
    OUTPUT_DIR,
    PORT,
    REPORTS_DIR,
    RUNS_DIR,
    create_run_paths,
)
from crawler.page_analyzer import PageAnalyzer
from crawler.site_mapper import SiteMapper
from reports.excel_report import ExcelReportGenerator
from reports.pdf_report import PDFReportGenerator

# Setup basic logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("AutoTestApp")

# Create FastAPI app
app = FastAPI(title="AutoTestAI API")

# Ensure static folder exists
static_path = Path(__file__).resolve().parent / "static"
static_path.mkdir(exist_ok=True)

# Mount Static Assets and Outputs
app.mount("/static", StaticFiles(directory=static_path), name="static")
app.mount("/output", StaticFiles(directory=OUTPUT_DIR), name="output")

# Shared state memory
execution_state: dict[str, Any] = {
    "status": "idle",          # idle, running, completed, error
    "current_step": "idle",    # crawl, elements, ai, codegen, test
    "run_id": "",
    "logs": [],
    "page_map": {},
    "testcases": [],
    "code": "",
    "results": [],
    "error_message": "",
    "target_url": ""
}

state_lock = threading.Lock()

def append_log(message: str):
    """
    Appends a log message to the execution state for UI polling.
    """
    with state_lock:
        execution_state["logs"].append(message)
        logger.info(message)

# Pydantic input models
class RunPayload(BaseModel):
    url: str
    crawl_depth: int = 1
    max_pages: int = 3
    ai_provider: str = DEFAULT_AI_PROVIDER
    api_key: str | None = None
    login_info: dict[str, str] | None = None

@app.get("/", response_class=HTMLResponse)
def read_root():
    """
    Renders the web UI.
    """
    index_file = static_path / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="index.html not found")
    return FileResponse(index_file)

@app.get("/api/status")
def get_status():
    """
    Status polling endpoint for the frontend.
    """
    with state_lock:
        return execution_state

@app.post("/api/run")
def start_run(payload: RunPayload, background_tasks: BackgroundTasks):
    """
    Triggers the autonomous test automation run in a background task thread.
    """
    with state_lock:
        if execution_state["status"] == "running":
            raise HTTPException(status_code=400, detail="An execution run is already in progress.")
        
        # Reset state variables
        run_paths = create_run_paths()
        run_paths.ensure_dirs()
        execution_state["status"] = "running"
        execution_state["current_step"] = "crawl"
        execution_state["run_id"] = run_paths.run_id
        execution_state["logs"] = []
        execution_state["page_map"] = {}
        execution_state["testcases"] = []
        execution_state["code"] = ""
        execution_state["results"] = []
        execution_state["error_message"] = ""
        execution_state["target_url"] = payload.url

    # Start the worker thread
    background_tasks.add_task(run_autonomous_pipeline, payload, run_paths.run_id)
    return {
        "status": "ok",
        "message": "Autonomous run started.",
        "run_id": run_paths.run_id,
    }


def _resolve_report_path(filename: str, run_id: str | None = None) -> Path:
    active_run_id = run_id
    if not active_run_id:
        with state_lock:
            active_run_id = str(execution_state.get("run_id") or "")
    if active_run_id:
        candidate = Path(RUNS_DIR) / active_run_id / "reports" / filename
        if candidate.exists():
            return candidate
    return Path(REPORTS_DIR) / filename


@app.get("/download/excel")
def download_excel(run_id: str | None = None):
    """
    Downloads the Excel summary report.
    """
    excel_path = _resolve_report_path("ExecutionReport.xlsx", run_id=run_id)
    if not excel_path.exists():
        raise HTTPException(status_code=404, detail="Excel report not yet generated.")
    return FileResponse(excel_path, filename="ExecutionReport.xlsx", media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@app.get("/download/pdf")
def download_pdf(run_id: str | None = None):
    """
    Downloads the PDF execution report.
    """
    pdf_path = _resolve_report_path("ExecutionReport.pdf", run_id=run_id)
    if not pdf_path.exists():
        raise HTTPException(status_code=404, detail="PDF report not yet generated.")
    return FileResponse(pdf_path, filename="ExecutionReport.pdf", media_type="application/pdf")


def run_autonomous_pipeline(payload: RunPayload, run_id: str | None = None):
    """
    Autonomous pipeline thread worker.
    """
    run_paths = create_run_paths(run_id=run_id)
    run_paths.ensure_dirs()
    append_log(f"Initializing AutoTestAI pipeline ({run_paths.run_id}) for: {payload.url}")

    try:
        # STEP 1: Crawling target URLs
        append_log("--- STEP 1: Starting Site Crawl ---")
        with state_lock:
            execution_state["current_step"] = "crawl"

        site_mapper = SiteMapper(
            start_url=payload.url,
            max_depth=payload.crawl_depth,
            max_pages=payload.max_pages,
            login_info=payload.login_info,
            storage_state_path=run_paths.storage_state_path,
        )
        # Run async crawler within helper event loop
        loop = asyncio_get_or_create_loop()
        urls = loop.run_until_complete(site_mapper.crawl())
        append_log(f"Crawl completed. Discovered {len(urls)} URLs inside target domain.")
        for idx, u in enumerate(urls, 1):
            append_log(f"  [{idx}] {u}")

        # STEP 2: Extract DOM elements and generate XPaths
        append_log("--- STEP 2: DOM Element Extraction & XPath Mapping ---")
        with state_lock:
            execution_state["current_step"] = "elements"

        storage_state_path = (
            site_mapper.storage_state_path
            if site_mapper.storage_state_path.exists()
            else None
        )
        analyzer = PageAnalyzer(
            urls=urls,
            login_info=payload.login_info,
            precomputed_page_map=site_mapper.page_map,
            storage_state_path=storage_state_path,
        )
        page_map = loop.run_until_complete(analyzer.analyze())
        
        with state_lock:
            execution_state["page_map"] = page_map
        append_log(f"DOM mapping completed. Extracted schemas for {len(page_map)} pages.")

        # STEP 3: Generate test scenarios/cases using LLM or fallback rules
        append_log("--- STEP 3: Generating Test Scenarios & Test Cases ---")
        with state_lock:
            execution_state["current_step"] = "ai"

        test_gen = TestCaseGenerator(
            page_map=page_map,
            api_key=payload.api_key,
            provider=payload.ai_provider
        )
        test_cases = test_gen.generate_tests()
        
        with state_lock:
            execution_state["testcases"] = test_cases
        append_log(f"Test case generation complete. Designed {len(test_cases)} scenarios.")

        # STEP 4: Code compiler (Generate Playwright python script)
        append_log("--- STEP 4: Compiling Executable Playwright Test Script ---")
        with state_lock:
            execution_state["current_step"] = "codegen"

        codegen = PlaywrightGenerator(
            test_cases=test_cases,
            output_file_name="test_generated_suite.py",
            run_id=run_paths.run_id,
            output_dir=run_paths.tests_dir,
            screenshots_dir=run_paths.screenshots_dir,
            traces_dir=run_paths.traces_dir,
            storage_state_path=storage_state_path,
        )
        test_file_path = codegen.generate_code()

        # Read the generated code into memory
        with open(test_file_path, encoding="utf-8") as f:
            code_content = f.read()

        with state_lock:
            execution_state["code"] = code_content
        append_log(f"Code generator compiled tests. Output saved to: {test_file_path}")

        # STEP 5: Pytest run parallel browser test cases
        append_log("--- STEP 5: Executing Parallel Browser Pytest Suite ---")
        with state_lock:
            execution_state["current_step"] = "test"

        # Check if pytest runs in parallel (we use standard execution or parallel if pytest-xdist is ready)
        runner = TestRunner(
            test_file_path=test_file_path,
            parallel=True,
            run_id=run_paths.run_id,
            reports_dir=run_paths.reports_dir,
            screenshots_dir=run_paths.screenshots_dir,
        )
        results = runner.run_tests()

        with state_lock:
            execution_state["results"] = results
        append_log(f"Test Suite completed. Executed {len(results)} test cases.")
        for r in results:
            append_log(f"  [{r['id']}] {r['name']} - Status: {r['status']} ({r['duration']})")

        # STEP 6: Generate reports (Excel, PDF)
        append_log("--- STEP 6: Generating Downloadable Summaries ---")

        excel_gen = ExcelReportGenerator(
            results=results,
            target_url=payload.url,
            reports_dir=run_paths.reports_dir,
        )
        excel_file = excel_gen.generate()
        append_log(f"Excel report successfully generated: {excel_file}")

        pdf_gen = PDFReportGenerator(
            results=results,
            target_url=payload.url,
            reports_dir=run_paths.reports_dir,
            screenshots_dir=run_paths.screenshots_dir,
        )
        pdf_file = pdf_gen.generate()
        append_log(f"PDF report successfully generated: {pdf_file}")

        with state_lock:
            execution_state["status"] = "completed"
            
    except Exception as e:  # noqa: BLE001 — worker boundary logs and records any pipeline failure
        tb = traceback.format_exc()
        append_log(f"CRITICAL ERROR in pipeline worker: {e}\n{tb}")
        with state_lock:
            execution_state["status"] = "error"
            execution_state["error_message"] = str(e)


def asyncio_get_or_create_loop():
    """
    Utility loop generator for background threads to safely run asyncio tasks.
    """
    import asyncio
    try:
        return asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        return loop


if __name__ == "__main__":
    import uvicorn
    print(f"Starting server on http://{HOST}:{PORT}...")
    uvicorn.run("app:app", host=HOST, port=PORT, reload=False)
