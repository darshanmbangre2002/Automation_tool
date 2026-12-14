from __future__ import annotations

from pathlib import Path

import pytest

from packages.core.storage import (
    ArtifactStorage,
    LocalArtifactStorage,
    build_run_artifact_key,
)


def test_local_artifact_storage_stores_all_categories_under_run_id(
    tmp_path: Path,
) -> None:
    """Screenshots, traces, videos, code, and reports are stored under <run_id>/."""
    storage: ArtifactStorage = LocalArtifactStorage(tmp_path)
    run_id = "run_storage_01"

    src_video = tmp_path / "source.webm"
    src_video.write_bytes(b"WEBM_BYTES")

    artifacts = [
        storage.put_bytes(run_id, "screenshots/TC001.png", b"\x89PNG\r\n"),
        storage.put_bytes(run_id, "traces/TC001_trace.zip", b"PK\x03\x04"),
        storage.put_file(run_id, "videos/TC001.webm", src_video),
        storage.put_bytes(run_id, "tests/test_generated_suite.py", b"def test_ok(): pass\n"),
        storage.put_bytes(run_id, "reports/ExecutionReport.xlsx", b"XLSX_BYTES"),
    ]

    for art in artifacts:
        assert art.key.startswith(f"{run_id}/")
        assert storage.exists(art.key)
        local_path = storage.open_path(art.key)
        assert local_path is not None and local_path.exists()
        assert storage.get_bytes(art.key) == local_path.read_bytes()

    assert len(storage.list_keys(run_id)) == 5
    assert storage.list_keys(run_id, prefix="screenshots/") == [
        f"{run_id}/screenshots/TC001.png"
    ]

    storage.delete(f"{run_id}/videos/TC001.webm")
    assert not storage.exists(f"{run_id}/videos/TC001.webm")


def test_artifact_storage_rejects_path_traversal(tmp_path: Path) -> None:
    """Path traversal keys must be rejected cleanly."""
    storage = LocalArtifactStorage(tmp_path)
    with pytest.raises(ValueError, match="Unsafe artifact key"):
        storage.put_bytes("run_1", "../escape.txt", b"bad")

    assert build_run_artifact_key("run_1", "reports", "report.xml") == (
        "run_1/reports/report.xml"
    )
