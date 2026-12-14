from __future__ import annotations

import os
from datetime import UTC

import pytest
from alembic.config import Config as AlembicConfig
from sqlalchemy import text

from alembic import command
from packages.core.config import BASE_DIR, load_settings
from packages.core.crypto import decrypt_secret, encrypt_secret
from packages.core.db.engine import build_session_factory, create_db_engine, session_scope
from packages.core.db.models import (
    Artifact,
    Credential,
    Element,
    Environment,
    Page,
    Project,
    Result,
    Run,
    Stage,
    TestCase,
)


@pytest.mark.db
def test_migrations_and_all_models_on_autotestai_test() -> None:
    """Apply Alembic migrations on autotestai_test, round-trip all 10 models, and clean up."""
    settings = load_settings()
    assert settings.test_database_url, "TEST_DATABASE_URL must be set for db tests"
    assert settings.fernet_key, "FERNET_KEY must be set for db tests"

    alembic_cfg = AlembicConfig(str(BASE_DIR / "alembic.ini"))
    prev_override = os.environ.get("AUTOTESTAI_ALEMBIC_URL")
    os.environ["AUTOTESTAI_ALEMBIC_URL"] = settings.test_database_url
    try:
        command.downgrade(alembic_cfg, "base")
        command.upgrade(alembic_cfg, "head")
    finally:
        if prev_override is None:
            os.environ.pop("AUTOTESTAI_ALEMBIC_URL", None)
        else:
            os.environ["AUTOTESTAI_ALEMBIC_URL"] = prev_override

    engine = create_db_engine(settings.test_database_url)
    session_factory = build_session_factory(engine)

    try:
        # Verify InnoDB & utf8mb4 on created tables
        with engine.begin() as conn:
            rows = conn.execute(
                text(
                    "SELECT TABLE_NAME, ENGINE, TABLE_COLLATION "
                    "FROM information_schema.TABLES "
                    "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME != 'alembic_version'"
                )
            ).mappings().all()
            table_map = {r["TABLE_NAME"]: r for r in rows}
            for expected in (
                "projects",
                "environments",
                "credentials",
                "runs",
                "stages",
                "pages",
                "elements",
                "test_cases",
                "results",
                "artifacts",
            ):
                assert expected in table_map
                assert table_map[expected]["ENGINE"] == "InnoDB"
                assert str(table_map[expected]["TABLE_COLLATION"]).startswith("utf8mb4")

        with session_scope(session_factory) as session:
            proj = Project(
                name="db_test_project",
                description="Test project",
                base_url="https://example.com",
            )
            session.add(proj)
            session.flush()

            env = Environment(
                project_id=proj.id,
                name="staging",
                base_url="https://staging.example.com",
                config_json={"timeout_ms": 5000},
            )
            session.add(env)
            session.flush()

            cred = Credential(
                environment_id=env.id,
                label="qa-user",
                login_url="https://staging.example.com/login",
                username_encrypted=encrypt_secret("alice", settings.fernet_key),
                password_encrypted=encrypt_secret("s3cr3t", settings.fernet_key),  # pragma: allowlist secret
                selectors_json={"user": "#username"},
            )
            session.add(cred)

            run = Run(
                id="run_db_t1_001",
                project_id=proj.id,
                environment_id=env.id,
                target_url="https://staging.example.com",
                status="running",
                current_stage="crawl",
                config_json={"depth": 1},
            )
            session.add(run)
            session.flush()

            stage = Stage(
                run_id=run.id,
                stage_name="crawl",
                status="completed",
                attempt=1,
                artifact_version=1,
                summary_json={"pages": 1},
            )
            session.add(stage)

            page = Page(
                run_id=run.id,
                url="https://staging.example.com/login",
                requested_url="https://staging.example.com/login",
                title="Login",
                depth=0,
                http_status=200,
                metadata_json={"lang": "en"},
            )
            session.add(page)
            session.flush()

            el = Element(
                page_id=page.id,
                run_id=run.id,
                tag_name="input",
                element_type="text",
                label_text="Username",
                primary_xpath='//*[@id="username"]',
                locators_json=[{"strategy": "id", "value": "username", "rank": 1}],
                attributes_json={"required": True},
                required=True,
            )
            session.add(el)

            ir_payload = {
                "schema_version": "1.0",
                "id": "TC001",
                "steps": [{"action": "fill", "target": '//*[@id="username"]', "data": "alice"}],
                "oracles": [{"type": "no_5xx"}],
            }
            tc = TestCase(
                project_id=proj.id,
                run_id=run.id,
                page_id=page.id,
                tc_code="TC001",
                name="login_happy_path",
                description="Verify login",
                ir_json=ir_payload,
                status="draft",
                version=1,
                source="rules",
            )
            session.add(tc)
            session.flush()

            res = Result(
                run_id=run.id,
                test_case_id=tc.id,
                tc_code="TC001",
                name="Login Happy Path",
                status="Pass",
                duration_seconds=1.25,
                evidence_json={"trace": "run_db_t1_001/traces/TC001.zip"},
            )
            session.add(res)

            art = Artifact(
                run_id=run.id,
                stage_name="crawl",
                kind="stage_output",
                version=1,
                storage_key="run_db_t1_001/stages/crawl_v1.json",
                content_type="application/json",
                size_bytes=128,
                checksum_sha256="abc123",
                metadata_json={"pages": 1},
            )
            session.add(art)

        # Read back in a separate short transaction and verify JSON & Fernet & UTC
        with session_scope(session_factory) as session:
            loaded_tc = session.query(TestCase).filter_by(run_id="run_db_t1_001").one()
            assert loaded_tc.ir_json["schema_version"] == "1.0"
            assert loaded_tc.created_at.tzinfo == UTC

            loaded_cred = session.query(Credential).filter_by(label="qa-user").one()
            assert decrypt_secret(loaded_cred.username_encrypted, settings.fernet_key) == "alice"
            assert decrypt_secret(loaded_cred.password_encrypted, settings.fernet_key) == "s3cr3t"

        # Clean up test data
        with session_scope(session_factory) as session:
            session.query(Project).filter_by(name="db_test_project").delete()
    finally:
        engine.dispose()
