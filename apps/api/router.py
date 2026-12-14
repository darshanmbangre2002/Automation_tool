from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload
from sse_starlette.sse import EventSourceResponse

from apps.api.deps import (
    AppSettings,
    DbSession,
    SessionFactoryDep,
    StorageDep,
)
from apps.api.errors import APIError
from apps.api.schemas import (
    ArtifactOut,
    EnvironmentCreate,
    EnvironmentOut,
    PageWithElementsOut,
    PaginatedResponse,
    ProjectCreate,
    ProjectOut,
    ResultOut,
    RetryStageRequest,
    RunCreate,
    RunDetailOut,
    RunOut,
    StageOut,
    TestCaseOut,
)
from config.settings import generate_run_id
from packages.core.crypto import encrypt_secret
from packages.core.db.engine import session_scope
from packages.core.db.models import (
    Artifact,
    Credential,
    Environment,
    Job,
    Page,
    Project,
    Result,
    Run,
    Stage,
    TestCase,
)
from packages.core.queue.job_queue import (
    STAGE_ORDER,
    enqueue_run_job,
    request_cancel_run,
)

router = APIRouter(prefix="/api/v1", tags=["v1"])


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


# ---------------------------------------------------------------------------
# Projects
# ---------------------------------------------------------------------------


@router.post("/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    db: DbSession,
) -> Project:
    existing = db.scalar(select(Project).where(Project.name == payload.name))
    if existing is not None:
        raise APIError(
            409, "conflict", f"Project '{payload.name}' already exists."
        )
    project = Project(
        name=payload.name,
        description=payload.description,
        base_url=payload.base_url,
    )
    db.add(project)
    db.flush()
    return project


@router.get("/projects", response_model=PaginatedResponse[ProjectOut])
def list_projects(
    db: DbSession,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PaginatedResponse[ProjectOut]:
    total = int(db.scalar(select(func.count()).select_from(Project)) or 0)
    rows = list(
        db.scalars(
            select(Project)
            .order_by(Project.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return PaginatedResponse(
        items=[ProjectOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/projects/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, db: DbSession) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise APIError(404, "not_found", f"Project '{project_id}' not found.")
    return project


# ---------------------------------------------------------------------------
# Environments (credentials encrypted; never returned)
# ---------------------------------------------------------------------------


def _serialize_environment(env: Environment) -> EnvironmentOut:
    return EnvironmentOut(
        id=env.id,
        project_id=env.project_id,
        name=env.name,
        base_url=env.base_url,
        config_json=env.config_json,
        has_credential=len(env.credentials) > 0,
        created_at=env.created_at,
        updated_at=env.updated_at,
    )


@router.post(
    "/projects/{project_id}/environments",
    response_model=EnvironmentOut,
    status_code=status.HTTP_201_CREATED,
)
def create_environment(
    project_id: str,
    payload: EnvironmentCreate,
    db: DbSession,
    settings: AppSettings,
) -> EnvironmentOut:
    project = db.get(Project, project_id)
    if project is None:
        raise APIError(404, "not_found", f"Project '{project_id}' not found.")

    env = Environment(
        project_id=project_id,
        name=payload.name,
        base_url=payload.base_url,
        config_json=payload.config_json,
    )
    db.add(env)
    db.flush()

    if payload.credential is not None:
        try:
            enc_user = encrypt_secret(
                payload.credential.username, settings.fernet_key
            )
            enc_pass = encrypt_secret(
                payload.credential.password, settings.fernet_key
            )
        except ValueError as exc:
            raise APIError(400, "bad_request", str(exc)) from exc
        cred = Credential(
            environment_id=env.id,
            label=payload.credential.label,
            login_url=payload.credential.login_url,
            username_encrypted=enc_user,
            password_encrypted=enc_pass,
            selectors_json=payload.credential.selectors,
        )
        db.add(cred)
        db.flush()
        db.refresh(env)

    return _serialize_environment(env)


@router.get(
    "/projects/{project_id}/environments",
    response_model=PaginatedResponse[EnvironmentOut],
)
def list_environments(
    project_id: str,
    db: DbSession,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PaginatedResponse[EnvironmentOut]:
    if db.get(Project, project_id) is None:
        raise APIError(404, "not_found", f"Project '{project_id}' not found.")
    total = int(
        db.scalar(
            select(func.count())
            .select_from(Environment)
            .where(Environment.project_id == project_id)
        )
        or 0
    )
    rows = list(
        db.scalars(
            select(Environment)
            .options(selectinload(Environment.credentials))
            .where(Environment.project_id == project_id)
            .order_by(Environment.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return PaginatedResponse(
        items=[_serialize_environment(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/environments/{environment_id}", response_model=EnvironmentOut)
def get_environment(
    environment_id: str, db: DbSession
) -> EnvironmentOut:
    env = db.scalar(
        select(Environment)
        .options(selectinload(Environment.credentials))
        .where(Environment.id == environment_id)
    )
    if env is None:
        raise APIError(404, "not_found", f"Environment '{environment_id}' not found.")
    return _serialize_environment(env)


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


def _serialize_run_detail(db: Session, run: Run) -> RunDetailOut:
    stages = list(
        db.scalars(select(Stage).where(Stage.run_id == run.id)).all()
    )
    stage_order_idx = {name: i for i, name in enumerate(STAGE_ORDER)}
    stages.sort(key=lambda s: stage_order_idx.get(s.stage_name, 99))

    artifacts = list(
        db.scalars(
            select(Artifact)
            .where(Artifact.run_id == run.id)
            .order_by(Artifact.created_at.asc())
        ).all()
    )
    latest_job = db.scalar(
        select(Job)
        .where(Job.run_id == run.id)
        .order_by(Job.created_at.desc())
        .limit(1)
    )

    base = RunOut.model_validate(run)
    return RunDetailOut(
        **base.model_dump(),
        stages=[StageOut.model_validate(s) for s in stages],
        artifacts=[ArtifactOut.model_validate(a) for a in artifacts],
        job_id=latest_job.id if latest_job else None,
    )


def _get_or_create_default_project(db: Session, base_url: str) -> Project:
    proj = db.scalar(select(Project).where(Project.name == "Default Project"))
    if proj is None:
        proj = Project(
            name="Default Project",
            description="Auto-created default project",
            base_url=base_url,
        )
        db.add(proj)
        db.flush()
    return proj


@router.post("/runs", response_model=RunDetailOut, status_code=status.HTTP_201_CREATED)
def create_run(
    payload: RunCreate,
    db: DbSession,
) -> RunDetailOut:
    target_url = (payload.target_url or "").strip()
    env: Environment | None = None
    if payload.environment_id is not None:
        env = db.get(Environment, payload.environment_id)
        if env is None:
            raise APIError(
                404, "not_found", f"Environment '{payload.environment_id}' not found."
            )
        if not target_url:
            target_url = env.base_url

    if payload.project_id is not None:
        project = db.get(Project, payload.project_id)
        if project is None:
            raise APIError(
                404, "not_found", f"Project '{payload.project_id}' not found."
            )
        if not target_url:
            target_url = project.base_url
    elif env is not None:
        project = db.get(Project, env.project_id)
        if project is None:
            raise APIError(404, "not_found", f"Project '{env.project_id}' not found.")
    else:
        if not target_url:
            raise APIError(
                400,
                "bad_request",
                "Either target_url, project_id, or environment_id must be provided.",
            )
        project = _get_or_create_default_project(db, target_url)

    if not target_url:
        raise APIError(
            400, "bad_request", "Either target_url or environment_id must be provided."
        )

    run_id = generate_run_id()
    run = Run(
        id=run_id,
        project_id=project.id,
        environment_id=env.id if env else None,
        target_url=target_url,
        status="queued",
        current_stage="queued",
        crawl_depth=payload.crawl_depth,
        max_pages=payload.max_pages,
        ai_provider=payload.ai_provider,
        safe_mode=payload.safe_mode,
        config_json=payload.config_json,
    )
    db.add(run)
    db.flush()
    enqueue_run_job(db, run.id)
    return _serialize_run_detail(db, run)


@router.get("/runs", response_model=PaginatedResponse[RunOut])
def list_runs(
    db: DbSession,
    project_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PaginatedResponse[RunOut]:
    filters: list[Any] = []
    if project_id:
        filters.append(Run.project_id == project_id)
    if status_filter:
        filters.append(Run.status == status_filter)

    total = int(
        db.scalar(select(func.count()).select_from(Run).where(*filters)) or 0
    )
    rows = list(
        db.scalars(
            select(Run)
            .where(*filters)
            .order_by(Run.created_at.desc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return PaginatedResponse(
        items=[RunOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/runs/{run_id}", response_model=RunDetailOut)
def get_run(run_id: str, db: DbSession) -> RunDetailOut:
    run = db.get(Run, run_id)
    if run is None:
        raise APIError(404, "not_found", f"Run '{run_id}' not found.")
    return _serialize_run_detail(db, run)


def _snapshot_run_event(db: Session, run_id: str) -> dict[str, Any] | None:
    run = db.get(Run, run_id)
    if run is None:
        return None
    detail = _serialize_run_detail(db, run)
    pages_count = int(
        db.scalar(
            select(func.count()).select_from(Page).where(Page.run_id == run_id)
        )
        or 0
    )
    tc_count = int(
        db.scalar(
            select(func.count())
            .select_from(TestCase)
            .where(TestCase.run_id == run_id)
        )
        or 0
    )
    results_count = int(
        db.scalar(
            select(func.count()).select_from(Result).where(Result.run_id == run_id)
        )
        or 0
    )
    return {
        "run_id": detail.id,
        "status": detail.status,
        "current_stage": detail.current_stage,
        "error_message": detail.error_message,
        "pages_count": pages_count,
        "test_cases_count": tc_count,
        "results_count": results_count,
        "stages": [
            {
                "stage_name": s.stage_name,
                "status": s.status,
                "attempt": s.attempt,
                "artifact_version": s.artifact_version,
                "summary": s.summary_json,
                "error_message": s.error_message,
            }
            for s in detail.stages
        ],
        "artifacts": [
            {
                "id": a.id,
                "kind": a.kind,
                "storage_key": a.storage_key,
                "stage_name": a.stage_name,
            }
            for a in detail.artifacts
        ],
    }


@router.get("/runs/{run_id}/events")
async def stream_run_events(
    run_id: str,
    request: Request,
    db: DbSession,
    session_factory: SessionFactoryDep,
    poll_interval: float = Query(default=0.4, ge=0.05, le=5.0),
) -> EventSourceResponse:
    """Stream live DB-backed run and stage progress via Server-Sent Events."""
    if db.get(Run, run_id) is None:
        raise APIError(404, "not_found", f"Run '{run_id}' not found.")

    async def _event_generator() -> AsyncIterator[dict[str, str]]:
        last_fingerprint: str | None = None
        terminal_statuses = {"completed", "failed", "cancelled"}

        while True:
            if await request.is_disconnected():
                break

            with session_scope(session_factory) as session:
                snapshot = _snapshot_run_event(session, run_id)

            if snapshot is None:
                yield {
                    "event": "error",
                    "data": json.dumps(
                        {"code": "not_found", "message": f"Run '{run_id}' disappeared."}
                    ),
                }
                break

            encoded = json.dumps(snapshot, sort_keys=True)
            if encoded != last_fingerprint:
                last_fingerprint = encoded
                event_name = (
                    "done" if snapshot["status"] in terminal_statuses else "progress"
                )
                yield {"event": event_name, "data": encoded}
                if snapshot["status"] in terminal_statuses:
                    break

            await asyncio.sleep(poll_interval)

    return EventSourceResponse(_event_generator())


@router.post("/runs/{run_id}/cancel", response_model=RunDetailOut)
def cancel_run(
    run_id: str,
    db: DbSession,
    session_factory: SessionFactoryDep,
) -> RunDetailOut:
    updated = request_cancel_run(session_factory, run_id)
    if updated is None:
        raise APIError(404, "not_found", f"Run '{run_id}' not found.")
    run = db.get(Run, run_id)
    if run is None:
        raise APIError(404, "not_found", f"Run '{run_id}' not found.")
    db.refresh(run)
    return _serialize_run_detail(db, run)


@router.post("/runs/{run_id}/resume", response_model=RunDetailOut)
def resume_run(
    run_id: str,
    db: DbSession,
) -> RunDetailOut:
    """Enqueue a resume job that continues from the last incomplete stage."""
    run = db.get(Run, run_id)
    if run is None:
        raise APIError(404, "not_found", f"Run '{run_id}' not found.")
    run.cancel_requested = False
    run.status = "queued"
    run.error_message = None
    run.finished_at = None
    enqueue_run_job(db, run.id, start_stage=None, single_stage_only=False)
    return _serialize_run_detail(db, run)


@router.post("/runs/{run_id}/stages/{stage_name}/retry", response_model=RunDetailOut)
def retry_stage(
    run_id: str,
    stage_name: str,
    db: DbSession,
    payload: RetryStageRequest | None = None,
) -> RunDetailOut:
    if stage_name not in STAGE_ORDER:
        raise APIError(
            400,
            "bad_request",
            f"Unknown stage '{stage_name}'. Must be one of {STAGE_ORDER}.",
        )
    run = db.get(Run, run_id)
    if run is None:
        raise APIError(404, "not_found", f"Run '{run_id}' not found.")

    single_only = bool(payload.single_stage_only) if payload else False
    run.cancel_requested = False
    run.status = "queued"
    run.error_message = None
    run.finished_at = None
    enqueue_run_job(
        db, run.id, start_stage=stage_name, single_stage_only=single_only
    )
    return _serialize_run_detail(db, run)


# ---------------------------------------------------------------------------
# Pages, Test Cases, Results & Artifacts
# ---------------------------------------------------------------------------


@router.get("/runs/{run_id}/pages", response_model=PaginatedResponse[PageWithElementsOut])
def list_run_pages(
    run_id: str,
    db: DbSession,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> PaginatedResponse[PageWithElementsOut]:
    if db.get(Run, run_id) is None:
        raise APIError(404, "not_found", f"Run '{run_id}' not found.")
    total = int(
        db.scalar(
            select(func.count()).select_from(Page).where(Page.run_id == run_id)
        )
        or 0
    )
    rows = list(
        db.scalars(
            select(Page)
            .options(selectinload(Page.elements))
            .where(Page.run_id == run_id)
            .order_by(Page.created_at.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return PaginatedResponse(
        items=[PageWithElementsOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/test-cases", response_model=PaginatedResponse[TestCaseOut])
def list_test_cases(
    db: DbSession,
    run_id: str | None = None,
    project_id: str | None = None,
    status_filter: str | None = Query(default=None, alias="status"),
    source: str | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> PaginatedResponse[TestCaseOut]:
    filters: list[Any] = []
    if run_id:
        filters.append(TestCase.run_id == run_id)
    if project_id:
        filters.append(TestCase.project_id == project_id)
    if status_filter:
        filters.append(TestCase.status == status_filter)
    if source:
        filters.append(TestCase.source == source)

    total = int(
        db.scalar(select(func.count()).select_from(TestCase).where(*filters)) or 0
    )
    rows = list(
        db.scalars(
            select(TestCase)
            .where(*filters)
            .order_by(TestCase.tc_code.asc(), TestCase.created_at.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return PaginatedResponse(
        items=[TestCaseOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/test-cases/{test_case_id}", response_model=TestCaseOut)
def get_test_case(test_case_id: str, db: DbSession) -> TestCase:
    tc = db.get(TestCase, test_case_id)
    if tc is None:
        raise APIError(404, "not_found", f"TestCase '{test_case_id}' not found.")
    return tc


@router.get("/runs/{run_id}/results", response_model=PaginatedResponse[ResultOut])
def list_run_results(
    run_id: str,
    db: DbSession,
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> PaginatedResponse[ResultOut]:
    if db.get(Run, run_id) is None:
        raise APIError(404, "not_found", f"Run '{run_id}' not found.")
    filters: list[Any] = [Result.run_id == run_id]
    if status_filter:
        filters.append(Result.status == status_filter)

    total = int(
        db.scalar(select(func.count()).select_from(Result).where(*filters)) or 0
    )
    rows = list(
        db.scalars(
            select(Result)
            .where(*filters)
            .order_by(Result.tc_code.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return PaginatedResponse(
        items=[ResultOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/runs/{run_id}/artifacts", response_model=PaginatedResponse[ArtifactOut])
def list_run_artifacts(
    run_id: str,
    db: DbSession,
    kind: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> PaginatedResponse[ArtifactOut]:
    if db.get(Run, run_id) is None:
        raise APIError(404, "not_found", f"Run '{run_id}' not found.")
    filters: list[Any] = [Artifact.run_id == run_id]
    if kind:
        filters.append(Artifact.kind == kind)

    total = int(
        db.scalar(select(func.count()).select_from(Artifact).where(*filters)) or 0
    )
    rows = list(
        db.scalars(
            select(Artifact)
            .where(*filters)
            .order_by(Artifact.created_at.asc())
            .limit(limit)
            .offset(offset)
        ).all()
    )
    return PaginatedResponse(
        items=[ArtifactOut.model_validate(r) for r in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/artifacts/{artifact_id}/download")
def download_artifact(
    artifact_id: str,
    db: DbSession,
    storage: StorageDep,
) -> Response:
    art = db.get(Artifact, artifact_id)
    if art is None:
        raise APIError(404, "not_found", f"Artifact '{artifact_id}' not found.")
    try:
        data = storage.get_bytes(art.storage_key)
    except FileNotFoundError as exc:
        raise APIError(
            404, "not_found", f"Artifact file missing in storage: {art.storage_key}"
        ) from exc

    filename = Path(art.storage_key).name
    return Response(
        content=data,
        media_type=art.content_type or "application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
