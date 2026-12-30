from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from ai_engine.testcase_generator import TestCaseGenerator
from automation.playwright_generator import PlaywrightGenerator
from automation.test_runner import TestRunner
from config.settings import create_run_paths
from crawler.page_analyzer import PageAnalyzer
from crawler.site_mapper import SiteMapper
from packages.core.config import Settings
from packages.core.crypto import decrypt_secret
from packages.core.db.engine import session_scope, utcnow
from packages.core.db.models import (
    Artifact,
    Credential,
    Element,
    Page,
    Result,
    Run,
    Stage,
    TestCase,
)
from packages.core.logging import bind_run_context, clear_run_context, get_logger
from packages.core.queue.job_queue import (
    STAGE_ORDER,
    ensure_run_stages,
    is_run_cancelled,
)
from packages.core.storage import ArtifactStorage
from reports.excel_report import ExcelReportGenerator
from reports.pdf_report import PDFReportGenerator

StageHandler = Callable[[str, dict[str, Any]], dict[str, Any]]
logger = get_logger("autotestai.pipeline")


class RunCancelledError(RuntimeError):
    """Raised when a run is cancelled while executing a stage."""


class PipelineExecutor:
    """Executes idempotent, resumable pipeline stages backed by DB and ArtifactStorage."""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        storage: ArtifactStorage,
        settings: Settings,
        stage_overrides: dict[str, StageHandler] | None = None,
    ) -> None:
        self.session_factory = session_factory
        self.storage = storage
        self.settings = settings
        self.stage_overrides = stage_overrides or {}

    def execute_run(
        self,
        run_id: str,
        *,
        job_id: str | None = None,
        start_stage: str | None = None,
        single_stage_only: bool = False,
    ) -> str:
        """Execute pending/failed stages for run_id, resuming from last completed stage."""
        bind_run_context(run_id=run_id, stage="pipeline")
        try:
            with session_scope(self.session_factory) as session:
                run = session.get(Run, run_id)
                if run is None:
                    raise ValueError(f"Run '{run_id}' does not exist.")
                ensure_run_stages(session, run_id)
                if run.status != "cancelled":
                    run.status = "running"
                    if run.started_at is None:
                        run.started_at = utcnow()

            stages_to_consider = self._select_stages(
                start_stage=start_stage,
                single_stage_only=single_stage_only,
            )

            for stage_name in stages_to_consider:
                if is_run_cancelled(self.session_factory, run_id, job_id):
                    self._mark_cancelled(run_id)
                    return "cancelled"

                force_rerun = start_stage is not None and (
                    single_stage_only
                    or STAGE_ORDER.index(stage_name) >= STAGE_ORDER.index(start_stage)
                )
                if not force_rerun and self._is_stage_completed(run_id, stage_name):
                    logger.info("stage_skipped_already_completed", stage=stage_name)
                    continue

                bind_run_context(run_id=run_id, stage=stage_name)
                self._run_single_stage(run_id, stage_name)

            if is_run_cancelled(self.session_factory, run_id, job_id):
                self._mark_cancelled(run_id)
                return "cancelled"

            with session_scope(self.session_factory) as session:
                run = session.get(Run, run_id)
                if run is not None:
                    run.status = "completed"
                    run.current_stage = "completed"
                    run.finished_at = utcnow()
                    run.error_message = None
            logger.info("run_completed", stage="completed")
            return "completed"
        except RunCancelledError:
            self._mark_cancelled(run_id)
            return "cancelled"
        finally:
            clear_run_context()

    def _select_stages(
        self, *, start_stage: str | None, single_stage_only: bool
    ) -> list[str]:
        if start_stage is None:
            return list(STAGE_ORDER)
        if start_stage not in STAGE_ORDER:
            raise ValueError(f"Invalid start_stage '{start_stage}'.")
        if single_stage_only:
            return [start_stage]
        idx = STAGE_ORDER.index(start_stage)
        return list(STAGE_ORDER[idx:])

    def _is_stage_completed(self, run_id: str, stage_name: str) -> bool:
        with session_scope(self.session_factory) as session:
            stage = session.scalar(
                select(Stage).where(
                    Stage.run_id == run_id, Stage.stage_name == stage_name
                )
            )
            return stage is not None and stage.status == "completed"

    def _mark_cancelled(self, run_id: str) -> None:
        now = utcnow()
        with session_scope(self.session_factory) as session:
            run = session.get(Run, run_id)
            if run is not None:
                run.status = "cancelled"
                run.finished_at = now
            for stage in session.scalars(select(Stage).where(Stage.run_id == run_id)).all():
                if stage.status in ("pending", "running"):
                    stage.status = "cancelled"
                    stage.finished_at = now
        logger.info("run_cancelled")

    def _load_stage_output(self, run_id: str, stage_name: str) -> dict[str, Any]:
        with session_scope(self.session_factory) as session:
            stage = session.scalar(
                select(Stage).where(
                    Stage.run_id == run_id, Stage.stage_name == stage_name
                )
            )
            if stage is None or not stage.output_artifact_id:
                raise RuntimeError(
                    f"Required prior stage '{stage_name}' has no output artifact for run '{run_id}'."
                )
            artifact = session.get(Artifact, stage.output_artifact_id)
            if artifact is None:
                raise RuntimeError(
                    f"Output artifact '{stage.output_artifact_id}' missing for stage '{stage_name}'."
                )
            storage_key = artifact.storage_key
        raw = self.storage.get_bytes(storage_key)
        return dict(json.loads(raw.decode("utf-8")))

    def _record_artifact(
        self,
        session: Session,
        *,
        run_id: str,
        stage_name: str,
        kind: str,
        relative_key: str,
        data: bytes | None = None,
        source_path: Path | None = None,
        content_type: str | None = None,
        version: int = 1,
        metadata: dict[str, Any] | None = None,
    ) -> Artifact:
        if source_path is not None:
            stored = self.storage.put_file(
                run_id, relative_key, source_path, content_type=content_type
            )
        elif data is not None:
            stored = self.storage.put_bytes(
                run_id, relative_key, data, content_type=content_type
            )
        else:
            raise ValueError("Either data or source_path must be supplied.")

        art = Artifact(
            run_id=run_id,
            stage_name=stage_name,
            kind=kind,
            version=version,
            storage_key=stored.key,
            content_type=stored.content_type,
            size_bytes=stored.size_bytes,
            checksum_sha256=stored.checksum_sha256,
            metadata_json=metadata or {},
        )
        session.add(art)
        session.flush()
        return art

    def _run_single_stage(self, run_id: str, stage_name: str) -> None:
        now = utcnow()
        with session_scope(self.session_factory) as session:
            run = session.get(Run, run_id)
            if run is None:
                raise ValueError(f"Run '{run_id}' not found.")
            run.current_stage = stage_name
            run.status = "running"

            stage = session.scalar(
                select(Stage).where(
                    Stage.run_id == run_id, Stage.stage_name == stage_name
                )
            )
            if stage is None:
                stage = Stage(run_id=run_id, stage_name=stage_name)
                session.add(stage)
            stage.status = "running"
            stage.attempt += 1
            stage.started_at = now
            stage.finished_at = None
            stage.error_message = None
            next_version = stage.artifact_version + 1

        logger.info("stage_started", stage=stage_name, version=next_version)
        try:
            context_inputs = self._gather_stage_inputs(run_id, stage_name)
            handler = self.stage_overrides.get(stage_name) or self._default_handler(
                stage_name
            )
            output_payload = handler(run_id, context_inputs)

            encoded = json.dumps(output_payload, indent=2, default=str).encode("utf-8")
            with session_scope(self.session_factory) as session:
                art = self._record_artifact(
                    session,
                    run_id=run_id,
                    stage_name=stage_name,
                    kind="stage_output",
                    relative_key=f"stages/{stage_name}_v{next_version}.json",
                    data=encoded,
                    content_type="application/json",
                    version=next_version,
                    metadata={"stage": stage_name},
                )
                stage = session.scalar(
                    select(Stage).where(
                        Stage.run_id == run_id, Stage.stage_name == stage_name
                    )
                )
                if stage is not None:
                    stage.status = "completed"
                    stage.artifact_version = next_version
                    stage.output_artifact_id = art.id
                    stage.summary_json = self._build_stage_summary(
                        stage_name, output_payload
                    )
                    stage.finished_at = utcnow()
            logger.info("stage_completed", stage=stage_name, version=next_version)
        except Exception as exc:
            with session_scope(self.session_factory) as session:
                stage = session.scalar(
                    select(Stage).where(
                        Stage.run_id == run_id, Stage.stage_name == stage_name
                    )
                )
                if stage is not None:
                    stage.status = "failed"
                    stage.error_message = str(exc)
                    stage.finished_at = utcnow()
            logger.error("stage_failed", stage=stage_name, error=str(exc))
            raise

    def _build_stage_summary(
        self, stage_name: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        if stage_name == "crawl":
            return {"url_count": len(payload.get("urls", []))}
        if stage_name == "extract":
            return {"page_count": len(payload.get("page_map", {}))}
        if stage_name == "design":
            return {"test_case_count": len(payload.get("test_cases", []))}
        if stage_name == "compile":
            return {"test_file": payload.get("test_file_path", "")}
        if stage_name == "execute":
            results = payload.get("results", [])
            return {
                "total": len(results),
                "passed": sum(1 for r in results if r.get("status") == "Pass"),
                "failed": sum(1 for r in results if r.get("status") == "Fail"),
                "skipped": sum(1 for r in results if r.get("status") == "Skipped"),
            }
        if stage_name == "report":
            return {
                "excel": payload.get("excel_key", ""),
                "pdf": payload.get("pdf_key", ""),
            }
        return {}

    def _gather_stage_inputs(self, run_id: str, stage_name: str) -> dict[str, Any]:
        with session_scope(self.session_factory) as session:
            run = session.get(Run, run_id)
            if run is None:
                raise ValueError(f"Run '{run_id}' missing.")
            run_snapshot: dict[str, Any] = {
                "run_id": run.id,
                "project_id": run.project_id,
                "environment_id": run.environment_id,
                "target_url": run.target_url,
                "crawl_depth": run.crawl_depth,
                "max_pages": run.max_pages,
                "ai_provider": run.ai_provider,
                "safe_mode": run.safe_mode,
                "config_json": dict(run.config_json or {}),
            }
            login_info: dict[str, str] | None = None
            if run.environment_id:
                cred = session.scalar(
                    select(Credential)
                    .where(Credential.environment_id == run.environment_id)
                    .limit(1)
                )
                if cred is not None:
                    login_info = {
                        "url": cred.login_url,
                        "username": decrypt_secret(
                            cred.username_encrypted, self.settings.fernet_key
                        ),
                        "password": decrypt_secret(
                            cred.password_encrypted, self.settings.fernet_key
                        ),
                    }
                    for sel_k, sel_v in (cred.selectors_json or {}).items():
                        login_info[str(sel_k)] = str(sel_v)
            run_snapshot["login_info"] = login_info

        idx = STAGE_ORDER.index(stage_name)
        if idx > 0:
            prev_stage = STAGE_ORDER[idx - 1]
            run_snapshot["prev"] = self._load_stage_output(run_id, prev_stage)
        return run_snapshot

    def _default_handler(self, stage_name: str) -> StageHandler:
        handlers: dict[str, StageHandler] = {
            "crawl": self._stage_crawl,
            "extract": self._stage_extract,
            "design": self._stage_design,
            "compile": self._stage_compile,
            "execute": self._stage_execute,
            "report": self._stage_report,
        }
        return handlers[stage_name]

    def _run_paths(self, run_id: str) -> Any:
        paths = create_run_paths(run_id=run_id, runs_dir=self.settings.artifact_root)
        paths.ensure_dirs()
        return paths

    def _stage_crawl(self, run_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
        run_paths = self._run_paths(run_id)
        mapper = SiteMapper(
            start_url=inputs["target_url"],
            max_depth=inputs["crawl_depth"],
            max_pages=inputs["max_pages"],
            login_info=inputs.get("login_info"),
            storage_state_path=run_paths.storage_state_path,
            screenshots_dir=run_paths.screenshots_dir,
            safe_mode=inputs["safe_mode"],
        )
        urls = asyncio.run(mapper.crawl())
        if run_paths.storage_state_path.exists():
            with session_scope(self.session_factory) as session:
                self._record_artifact(
                    session,
                    run_id=run_id,
                    stage_name="crawl",
                    kind="storage_state",
                    relative_key="storage_state.json",
                    source_path=run_paths.storage_state_path,
                    content_type="application/json",
                )
        return {
            "urls": urls,
            "post_login_url": mapper.post_login_url,
            "page_map": mapper.page_map,
        }

    def _stage_extract(self, run_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
        run_paths = self._run_paths(run_id)
        crawl_out = inputs["prev"]
        storage_state = (
            run_paths.storage_state_path
            if run_paths.storage_state_path.exists()
            else None
        )
        analyzer = PageAnalyzer(
            urls=crawl_out.get("urls", []),
            login_info=inputs.get("login_info"),
            precomputed_page_map=crawl_out.get("page_map", {}),
            storage_state_path=storage_state,
        )
        page_map = asyncio.run(analyzer.analyze())

        with session_scope(self.session_factory) as session:
            session.execute(delete(Element).where(Element.run_id == run_id))
            session.execute(delete(Page).where(Page.run_id == run_id))
            for url, pdata in page_map.items():
                page_row = Page(
                    run_id=run_id,
                    url=str(pdata.get("url", url)),
                    requested_url=str(pdata.get("requested_url", url)),
                    title=str(pdata.get("page_name", ""))[:500],
                    depth=int(pdata.get("depth", 0)),
                    http_status=pdata.get("http_status"),
                    metadata_json={
                        "dom_signature": pdata.get("dom_signature", ""),
                        "aria_snapshot": pdata.get("aria_snapshot", ""),
                        "screenshot": pdata.get("screenshot"),
                    },
                )
                session.add(page_row)
                session.flush()
                for el in pdata.get("elements", []):
                    locators = el.get("locators") or [
                        {"strategy": "xpath", "value": el.get("xpath", ""), "rank": 8}
                    ]
                    session.add(
                        Element(
                            page_id=page_row.id,
                            run_id=run_id,
                            tag_name=str(el.get("tagName", ""))[:64],
                            element_type=str(el.get("type", ""))[:64],
                            label_text=str(el.get("labelText", ""))[:500],
                            primary_xpath=str(el.get("primary") or el.get("xpath", "")),
                            locators_json=locators,
                            attributes_json={
                                "id": el.get("id", ""),
                                "name": el.get("name", ""),
                                "role": el.get("role", ""),
                                "placeholder": el.get("placeholder", ""),
                                "ariaLabel": el.get("ariaLabel", ""),
                                "fingerprint": el.get("fingerprint", {}),
                            },
                            required=bool(el.get("required", False)),
                        )
                    )
        return {"page_map": page_map}

    def _stage_design(self, run_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
        page_map = inputs["prev"].get("page_map", {})
        generator = TestCaseGenerator(
            page_map=page_map,
            provider=inputs["ai_provider"],
            safe_mode=inputs["safe_mode"],
        )
        test_cases = generator.generate_tests()

        with session_scope(self.session_factory) as session:
            session.execute(delete(TestCase).where(TestCase.run_id == run_id))
            for tc in test_cases:
                status = "skipped" if tc.get("skip_reason") else "draft"
                ir_payload = tc.get("ir") if isinstance(tc.get("ir"), dict) else tc
                session.add(
                    TestCase(
                        project_id=inputs["project_id"],
                        run_id=run_id,
                        tc_code=str(tc.get("id", "TC000"))[:32],
                        name=str(tc.get("name", ""))[:255],
                        description=str(tc.get("description", "")),
                        ir_json=ir_payload,
                        status=status,
                        version=1,
                        source=inputs["ai_provider"],
                    )
                )
        return {"test_cases": test_cases}

    def _stage_compile(self, run_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
        run_paths = self._run_paths(run_id)
        test_cases = inputs["prev"].get("test_cases", [])
        storage_state = (
            run_paths.storage_state_path
            if run_paths.storage_state_path.exists()
            else None
        )
        codegen = PlaywrightGenerator(
            test_cases=test_cases,
            output_file_name="test_generated_suite.py",
            run_id=run_id,
            output_dir=run_paths.tests_dir,
            screenshots_dir=run_paths.screenshots_dir,
            traces_dir=run_paths.traces_dir,
            videos_dir=run_paths.videos_dir,
            storage_state_path=storage_state,
            safe_mode=inputs["safe_mode"],
        )
        test_file_path = Path(codegen.generate_code())
        with session_scope(self.session_factory) as session:
            self._record_artifact(
                session,
                run_id=run_id,
                stage_name="compile",
                kind="code",
                relative_key="tests/test_generated_suite.py",
                source_path=test_file_path,
                content_type="text/x-python",
            )
            self._record_artifact(
                session,
                run_id=run_id,
                stage_name="compile",
                kind="code",
                relative_key="tests/conftest.py",
                source_path=codegen.conftest_path,
                content_type="text/x-python",
            )
        return {
            "test_file_path": str(test_file_path),
            "conftest_path": str(codegen.conftest_path),
        }

    def _stage_execute(self, run_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
        run_paths = self._run_paths(run_id)
        test_file_path = inputs["prev"]["test_file_path"]
        parallel = bool(inputs.get("config_json", {}).get("parallel", False))

        runner = TestRunner(
            test_file_path=test_file_path,
            parallel=parallel,
            workers=str(inputs.get("config_json", {}).get("workers", "auto")),
            run_id=run_id,
            reports_dir=run_paths.reports_dir,
            screenshots_dir=run_paths.screenshots_dir,
        )
        results = runner.run_tests()

        with session_scope(self.session_factory) as session:
            session.execute(delete(Result).where(Result.run_id == run_id))
            tc_lookup = {
                row.tc_code: row.id
                for row in session.scalars(
                    select(TestCase).where(TestCase.run_id == run_id)
                ).all()
            }
            for r in results:
                duration_raw = str(r.get("duration", "0")).rstrip("s")
                try:
                    duration_val = float(duration_raw)
                except ValueError:
                    duration_val = 0.0
                evidence: dict[str, Any] = dict(r.get("evidence") or {})
                if r.get("screenshot") and not evidence.get("screenshot"):
                    evidence["screenshot"] = r["screenshot"]
                session.add(
                    Result(
                        run_id=run_id,
                        test_case_id=tc_lookup.get(str(r.get("id", ""))),
                        tc_code=str(r.get("id", "TC000"))[:32],
                        name=str(r.get("name", ""))[:255],
                        status=str(r.get("status", "Fail"))[:32],
                        duration_seconds=duration_val,
                        error_message=r.get("error"),
                        skip_reason=r.get("reason"),
                        evidence_json=evidence,
                    )
                )

            for folder, kind, prefix in (
                (run_paths.screenshots_dir, "screenshot", "screenshots"),
                (run_paths.traces_dir, "trace", "traces"),
                (run_paths.videos_dir, "video", "videos"),
            ):
                if folder.is_dir():
                    for item in sorted(folder.iterdir()):
                        if item.is_file():
                            self._record_artifact(
                                session,
                                run_id=run_id,
                                stage_name="execute",
                                kind=kind,
                                relative_key=f"{prefix}/{item.name}",
                                source_path=item,
                            )
            if runner.results_json_path.exists():
                self._record_artifact(
                    session,
                    run_id=run_id,
                    stage_name="execute",
                    kind="report",
                    relative_key="results.json",
                    source_path=runner.results_json_path,
                    content_type="application/json",
                )
            if runner.xml_report_path.exists():
                self._record_artifact(
                    session,
                    run_id=run_id,
                    stage_name="execute",
                    kind="report",
                    relative_key="reports/report.xml",
                    source_path=runner.xml_report_path,
                    content_type="application/xml",
                )
        return {"results": results}

    def _stage_report(self, run_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
        run_paths = self._run_paths(run_id)
        results = inputs["prev"].get("results", [])

        excel_path = Path(
            ExcelReportGenerator(
                results=results,
                target_url=inputs["target_url"],
                reports_dir=run_paths.reports_dir,
            ).generate()
        )
        pdf_path = Path(
            PDFReportGenerator(
                results=results,
                target_url=inputs["target_url"],
                reports_dir=run_paths.reports_dir,
                screenshots_dir=run_paths.screenshots_dir,
            ).generate()
        )

        with session_scope(self.session_factory) as session:
            excel_art = self._record_artifact(
                session,
                run_id=run_id,
                stage_name="report",
                kind="report",
                relative_key="reports/ExecutionReport.xlsx",
                source_path=excel_path,
            )
            pdf_art = self._record_artifact(
                session,
                run_id=run_id,
                stage_name="report",
                kind="report",
                relative_key="reports/ExecutionReport.pdf",
                source_path=pdf_path,
                content_type="application/pdf",
            )
        return {
            "excel_key": excel_art.storage_key,
            "pdf_key": pdf_art.storage_key,
        }
