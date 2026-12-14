from __future__ import annotations

import argparse
import signal
import sys
import threading
from pathlib import Path
from typing import Any

from alembic.config import Config as AlembicConfig
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import JSON, Column, Integer, MetaData, Table, text

from packages.core.config import BASE_DIR, load_settings
from packages.core.crypto import decrypt_secret, encrypt_secret
from packages.core.db.engine import build_session_factory, create_db_engine
from packages.core.logging import configure_logging
from packages.core.queue.worker import Worker
from packages.core.storage import LocalArtifactStorage


def run_doctor(env_file: Path | None = None) -> int:
    """Verify database connectivity, server version, JSON round-trip, Fernet, and migrations."""
    settings = load_settings(env_file=env_file)
    print("AutoTestAI Doctor")
    print("=" * 40)

    if not settings.fernet_key.strip():
        print("[FAIL] FERNET_KEY is not configured in .env")
        return 1
    try:
        token = encrypt_secret("doctor-probe", settings.fernet_key)
        assert decrypt_secret(token, settings.fernet_key) == "doctor-probe"
        print("[OK]   FERNET_KEY valid (encrypt/decrypt round-trip passed)")
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] FERNET_KEY check failed: {exc}")
        return 1

    try:
        engine = create_db_engine(settings.database_url)
    except ValueError as exc:
        print(f"[FAIL] Invalid DATABASE_URL: {exc}")
        return 1

    try:
        with engine.begin() as conn:
            version = conn.execute(text("SELECT VERSION()")).scalar_one()
            print(f"[OK]   Database connected (server version: {version})")

            md = MetaData()
            probe = Table(
                "_doctor_json_probe",
                md,
                Column("id", Integer, primary_key=True),
                Column("data", JSON, nullable=False),
                mysql_engine="InnoDB",
                mysql_charset="utf8mb4",
            )
            sample: dict[str, Any] = {"ok": True, "items": [1, "two"]}
            md.drop_all(conn, checkfirst=True)
            md.create_all(conn)
            conn.execute(probe.insert().values(id=1, data=sample))
            got = conn.execute(probe.select()).mappings().one()["data"]
            md.drop_all(conn)
            if got != sample:
                print(f"[FAIL] JSON round-trip mismatch: {got!r}")
                return 1
            print("[OK]   SQLAlchemy JSON round-trip passed")

            ctx = MigrationContext.configure(conn)
            current_rev = ctx.get_current_revision()

        alembic_ini = BASE_DIR / "alembic.ini"
        if alembic_ini.exists():
            cfg = AlembicConfig(str(alembic_ini))
            script = ScriptDirectory.from_config(cfg)
            head_rev = script.get_current_head()
            status = (
                "up to date"
                if current_rev == head_rev
                else f"behind (head={head_rev})"
            )
            print(f"[OK]   Alembic revision: {current_rev or 'none'} ({status})")
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] Database check failed: {exc}")
        return 1
    finally:
        engine.dispose()

    return 0


def run_worker(
    *,
    env_file: Path | None = None,
    once: bool = False,
    worker_id: str | None = None,
) -> int:
    """Start the database-backed AutoTestAI job worker."""
    settings = load_settings(env_file=env_file)
    configure_logging(log_dir=settings.log_dir, log_level=settings.log_level)
    engine = create_db_engine(settings.database_url)
    session_factory = build_session_factory(engine)
    storage = LocalArtifactStorage(settings.artifact_root)
    worker = Worker(
        session_factory=session_factory,
        storage=storage,
        settings=settings,
        worker_id=worker_id,
    )

    stop_event = threading.Event()

    def _handle_signal(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, _handle_signal)

    try:
        if once:
            worker.run_once()
        else:
            worker.run_forever(stop_event=stop_event)
    finally:
        engine.dispose()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="autotestai", description="AutoTestAI CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    doctor_parser = subparsers.add_parser(
        "doctor", help="Check database connectivity, version, JSON support, and config."
    )
    doctor_parser.add_argument(
        "--env-file", type=Path, default=None, help="Optional path to .env file."
    )

    worker_parser = subparsers.add_parser(
        "worker", help="Run a database-backed pipeline worker."
    )
    worker_parser.add_argument(
        "--env-file", type=Path, default=None, help="Optional path to .env file."
    )
    worker_parser.add_argument(
        "--once", action="store_true", help="Process at most one job and exit."
    )
    worker_parser.add_argument(
        "--worker-id", type=str, default=None, help="Explicit worker identifier."
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    if args.command == "doctor":
        return run_doctor(env_file=args.env_file)
    if args.command == "worker":
        return run_worker(
            env_file=args.env_file,
            once=bool(args.once),
            worker_id=args.worker_id,
        )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
