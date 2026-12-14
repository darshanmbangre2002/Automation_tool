from __future__ import annotations

import pytest
from cryptography.fernet import Fernet

from packages.core.cli import main as cli_main
from packages.core.crypto import decrypt_secret, encrypt_secret
from packages.core.db.engine import validate_mysql_url


def test_fernet_round_trip_and_invalid_key() -> None:
    """Credentials encrypt with Fernet and reject missing/invalid keys."""
    key = Fernet.generate_key().decode("utf-8")
    token = encrypt_secret("SuperSecret123!", key)
    assert token != "SuperSecret123!"
    assert decrypt_secret(token, key) == "SuperSecret123!"

    with pytest.raises(ValueError, match="FERNET_KEY"):
        encrypt_secret("x", "")
    with pytest.raises(ValueError, match="not a valid Fernet key"):
        encrypt_secret("x", "bad-key")


def test_validate_mysql_url_forbids_root_and_sqlite() -> None:
    """Only mysql+pymysql non-root URLs are permitted."""
    with pytest.raises(ValueError, match="mysql\\+pymysql"):
        validate_mysql_url("sqlite:///test.db")
    with pytest.raises(ValueError, match="root"):
        validate_mysql_url("mysql+pymysql://root:pass@127.0.0.1:3306/autotestai")  # pragma: allowlist secret
    ok = validate_mysql_url("mysql+pymysql://autotestai:pw@127.0.0.1:3306/autotestai")  # pragma: allowlist secret
    assert ok.startswith("mysql+pymysql://")


def test_doctor_fails_cleanly_when_fernet_key_missing(tmp_path) -> None:
    """autotestai doctor returns non-zero when FERNET_KEY is missing."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "DATABASE_URL=mysql+pymysql://autotestai:pw@127.0.0.1:3306/autotestai\n",  # pragma: allowlist secret
        encoding="utf-8",
    )
    code = cli_main(["doctor", "--env-file", str(env_file)])
    assert code == 1
