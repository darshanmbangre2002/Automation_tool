from __future__ import annotations

import hashlib
import mimetypes
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


@dataclass(frozen=True)
class StoredArtifact:
    """Metadata returned when an artifact object is persisted."""

    key: str
    uri: str
    size_bytes: int
    content_type: str
    checksum_sha256: str


def sanitize_relative_key(relative_key: str) -> str:
    """Normalize a relative object key and reject path traversal attempts."""
    cleaned = relative_key.replace("\\", "/").lstrip("/")
    if not cleaned:
        raise ValueError("Artifact key must not be empty.")
    posix = PurePosixPath(cleaned)
    if posix.is_absolute() or ".." in posix.parts:
        raise ValueError(f"Unsafe artifact key: {relative_key!r}")
    return posix.as_posix()


def build_run_artifact_key(run_id: str, category: str, filename: str) -> str:
    """Build a canonical run-scoped object key such as '<run_id>/screenshots/TC001.png'."""
    safe_run = sanitize_relative_key(run_id)
    safe_cat = sanitize_relative_key(category)
    safe_name = sanitize_relative_key(filename)
    return f"{safe_run}/{safe_cat}/{safe_name}"


class ArtifactStorage(ABC):
    """Backend-agnostic artifact storage interface (local disk today, S3-compatible later)."""

    @abstractmethod
    def put_bytes(
        self,
        run_id: str,
        relative_key: str,
        data: bytes,
        content_type: str | None = None,
    ) -> StoredArtifact:
        """Persist raw bytes under <run_id>/<relative_key>."""

    @abstractmethod
    def put_file(
        self,
        run_id: str,
        relative_key: str,
        source_path: Path,
        content_type: str | None = None,
    ) -> StoredArtifact:
        """Copy or upload a local file under <run_id>/<relative_key>."""

    @abstractmethod
    def get_bytes(self, key: str) -> bytes:
        """Read artifact bytes by full object key."""

    @abstractmethod
    def open_path(self, key: str) -> Path | None:
        """Return a local filesystem Path if directly accessible, else None."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """Return True if the object key exists in storage."""

    @abstractmethod
    def list_keys(self, run_id: str, prefix: str = "") -> list[str]:
        """List stored object keys belonging to run_id (optionally filtered by prefix)."""

    @abstractmethod
    def delete(self, key: str) -> None:
        """Delete an artifact if it exists."""


class LocalArtifactStorage(ArtifactStorage):
    """Local-disk implementation storing artifacts under <root_dir>/<run_id>/."""

    def __init__(self, root_dir: Path | str) -> None:
        self.root_dir = Path(root_dir).resolve()
        self.root_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_key_path(self, key: str) -> tuple[str, Path]:
        normalized = sanitize_relative_key(key)
        target = (self.root_dir / normalized).resolve()
        try:
            target.relative_to(self.root_dir)
        except ValueError as exc:
            raise ValueError(f"Artifact path escapes storage root: {key!r}") from exc
        return normalized, target

    def _detect_content_type(self, filename: str, explicit: str | None) -> str:
        if explicit:
            return explicit
        guessed, _ = mimetypes.guess_type(filename)
        return guessed or "application/octet-stream"

    def put_bytes(
        self,
        run_id: str,
        relative_key: str,
        data: bytes,
        content_type: str | None = None,
    ) -> StoredArtifact:
        full_key = f"{sanitize_relative_key(run_id)}/{sanitize_relative_key(relative_key)}"
        normalized, target = self._resolve_key_path(full_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)

        digest = hashlib.sha256(data).hexdigest()
        resolved_type = self._detect_content_type(target.name, content_type)
        return StoredArtifact(
            key=normalized,
            uri=target.as_uri(),
            size_bytes=len(data),
            content_type=resolved_type,
            checksum_sha256=digest,
        )

    def put_file(
        self,
        run_id: str,
        relative_key: str,
        source_path: Path,
        content_type: str | None = None,
    ) -> StoredArtifact:
        src = Path(source_path)
        data = src.read_bytes()
        return self.put_bytes(
            run_id=run_id,
            relative_key=relative_key,
            data=data,
            content_type=content_type,
        )

    def get_bytes(self, key: str) -> bytes:
        _, target = self._resolve_key_path(key)
        if not target.is_file():
            raise FileNotFoundError(f"Artifact not found: {key}")
        return target.read_bytes()

    def open_path(self, key: str) -> Path | None:
        _, target = self._resolve_key_path(key)
        return target if target.is_file() else None

    def exists(self, key: str) -> bool:
        _, target = self._resolve_key_path(key)
        return target.is_file()

    def list_keys(self, run_id: str, prefix: str = "") -> list[str]:
        safe_run = sanitize_relative_key(run_id)
        run_dir = (self.root_dir / safe_run).resolve()
        if not run_dir.is_dir():
            return []

        norm_prefix = sanitize_relative_key(prefix) if prefix else ""
        keys: list[str] = []
        for item in sorted(run_dir.rglob("*")):
            if item.is_file():
                rel = item.relative_to(self.root_dir).as_posix()
                rel_within_run = item.relative_to(run_dir).as_posix()
                if not norm_prefix or rel_within_run.startswith(norm_prefix):
                    keys.append(rel)
        return keys

    def delete(self, key: str) -> None:
        _, target = self._resolve_key_path(key)
        if target.is_file():
            target.unlink()
