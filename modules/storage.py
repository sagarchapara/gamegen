"""
FileStorage — abstract interface for course file I/O.

Swap LocalFileStorage for GCSFileStorage / S3FileStorage without touching
the rest of the codebase.
"""

from abc import ABC, abstractmethod
from pathlib import Path


class FileStorage(ABC):
    """Abstract file storage — implement for local disk, GCS, S3, etc."""

    @abstractmethod
    def write_text(self, path: str, content: str) -> None: ...

    @abstractmethod
    def read_text(self, path: str) -> str: ...

    @abstractmethod
    def write_bytes(self, path: str, data: bytes) -> None: ...

    @abstractmethod
    def read_bytes(self, path: str) -> bytes: ...

    @abstractmethod
    def exists(self, path: str) -> bool: ...

    @abstractmethod
    def list_dirs(self, prefix: str = "") -> list[str]:
        """Return names of immediate subdirectories under prefix."""
        ...

    @abstractmethod
    def move(self, src: str, dst: str) -> None:
        """Move/rename src → dst (both relative to storage root)."""
        ...

    @abstractmethod
    def mkdir(self, path: str) -> None: ...

    @abstractmethod
    def rmdir(self, path: str) -> None:
        """Remove directory if empty (best-effort)."""
        ...

    def local_path(self, path: str) -> Path | None:
        """
        Return a local filesystem Path for direct serving, or None for
        cloud-backed storage (caller must stream bytes instead).
        """
        return None


class LocalFileStorage(FileStorage):
    """Local-disk implementation — wraps pathlib.Path."""

    def __init__(self, base_dir: Path):
        self.base_dir = Path(base_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    # ── internal ──────────────────────────────────────────────────────────

    def _full(self, path: str) -> Path:
        return self.base_dir / path

    # ── FileStorage interface ─────────────────────────────────────────────

    def write_text(self, path: str, content: str) -> None:
        p = self._full(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8")

    def read_text(self, path: str) -> str:
        return self._full(path).read_text(encoding="utf-8")

    def write_bytes(self, path: str, data: bytes) -> None:
        p = self._full(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def read_bytes(self, path: str) -> bytes:
        return self._full(path).read_bytes()

    def exists(self, path: str) -> bool:
        return self._full(path).exists()

    def list_dirs(self, prefix: str = "") -> list[str]:
        base = self._full(prefix) if prefix else self.base_dir
        if not base.exists():
            return []
        return sorted(d.name for d in base.iterdir() if d.is_dir())

    def move(self, src: str, dst: str) -> None:
        dst_p = self._full(dst)
        dst_p.parent.mkdir(parents=True, exist_ok=True)
        self._full(src).rename(dst_p)

    def mkdir(self, path: str) -> None:
        self._full(path).mkdir(parents=True, exist_ok=True)

    def rmdir(self, path: str) -> None:
        try:
            self._full(path).rmdir()
        except OSError:
            pass

    def local_path(self, path: str) -> Path | None:
        return self._full(path)
