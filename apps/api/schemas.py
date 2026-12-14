from __future__ import annotations

from datetime import datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, ConfigDict, Field

T = TypeVar("T")


class PaginatedResponse(BaseModel, Generic[T]):
    items: list[T]
    total: int
    limit: int
    offset: int


class ProjectCreate(BaseModel):
    name: str = Field(min_length=1, max_length=190)
    description: str = ""
    base_url: str = Field(min_length=1, max_length=500)


class ProjectOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str
    base_url: str
    created_at: datetime
    updated_at: datetime


class CredentialInput(BaseModel):
    label: str = Field(default="default", min_length=1, max_length=120)
    login_url: str = Field(min_length=1, max_length=500)
    username: str = Field(min_length=1)
    password: str = Field(min_length=1)
    selectors: dict[str, str] = Field(default_factory=dict)


class EnvironmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    base_url: str = Field(min_length=1, max_length=500)
    config_json: dict[str, Any] = Field(default_factory=dict)
    credential: CredentialInput | None = None


class EnvironmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    name: str
    base_url: str
    config_json: dict[str, Any]
    has_credential: bool = False
    created_at: datetime
    updated_at: datetime


class RunCreate(BaseModel):
    project_id: str | None = None
    environment_id: str | None = None
    target_url: str | None = Field(default=None, max_length=500)
    crawl_depth: int = Field(default=1, ge=0, le=5)
    max_pages: int = Field(default=3, ge=1, le=100)
    ai_provider: str = Field(default="rules", max_length=32)
    safe_mode: bool = True
    config_json: dict[str, Any] = Field(default_factory=dict)


class StageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    stage_name: str
    status: str
    attempt: int
    artifact_version: int
    output_artifact_id: str | None
    summary_json: dict[str, Any]
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None


class ArtifactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    stage_name: str | None
    kind: str
    version: int
    storage_key: str
    content_type: str
    size_bytes: int
    checksum_sha256: str
    metadata_json: dict[str, Any]
    created_at: datetime


class RunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str
    environment_id: str | None
    target_url: str
    status: str
    current_stage: str
    crawl_depth: int
    max_pages: int
    ai_provider: str
    safe_mode: bool
    cancel_requested: bool
    config_json: dict[str, Any]
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    updated_at: datetime


class RunDetailOut(RunOut):
    stages: list[StageOut] = Field(default_factory=list)
    artifacts: list[ArtifactOut] = Field(default_factory=list)
    job_id: str | None = None


class RetryStageRequest(BaseModel):
    single_stage_only: bool = False


class ElementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    page_id: str
    tag_name: str
    element_type: str
    label_text: str
    primary_xpath: str
    locators_json: list[dict[str, Any]]
    attributes_json: dict[str, Any]
    required: bool


class PageWithElementsOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    url: str
    requested_url: str
    title: str
    depth: int
    http_status: int | None
    elements: list[ElementOut] = Field(default_factory=list)


class TestCaseOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    project_id: str | None
    run_id: str
    page_id: str | None
    tc_code: str
    name: str
    description: str
    ir_json: dict[str, Any]
    status: str
    version: int
    source: str
    created_at: datetime
    updated_at: datetime


class ResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    run_id: str
    test_case_id: str | None
    tc_code: str
    name: str
    status: str
    duration_seconds: float
    error_message: str | None
    skip_reason: str | None
    evidence_json: dict[str, Any]
    created_at: datetime
