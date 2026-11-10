"""Bounded, read-only verification of linked Drawing source-file bytes.

Default storage semantics come from drawing_service._upload_root(), exactly as
save_upload uses them. settings.UPLOAD_DIR is intentionally not a second root.
Relative Drawing.path values remain relative to the server working directory.
Only trusted server configuration may override upload_root (e.g. isolated tests).

Callers authorize Drawing rows and detach their fields before using this module.
Hashing is not a DB authorization check, PDF/page decode, OCR accuracy check or
approval. Capture/recheck compare snapshots; no filesystem lock prevents an
outside write after any final check or return; a multi-file bundle is not an
atomic filesystem transaction. The time budget is checked between local filesystem
operations, not a promise to interrupt a blocking kernel call.
"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from dataclasses import dataclass
import errno
import hashlib
import os
from pathlib import Path
import stat
import threading
import time
from typing import Any
from uuid import UUID

from src.services.import_harness_contract import HarnessContractError

SNAPSHOT_VERSION = "linked-source-snapshot-v1"


class LinkedSourceSnapshotError(ValueError):
    """Stable error codes without file paths or source contents."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


def _fail(code: str) -> None:
    raise LinkedSourceSnapshotError(code)


@dataclass(frozen=True, slots=True)
class LinkedSourceLimits:
    max_files: int = 16
    max_file_bytes: int = 300 * 1024 * 1024
    max_total_bytes: int = 1024 * 1024 * 1024
    chunk_bytes: int = 64 * 1024
    max_seconds: int = 60

    def __post_init__(self) -> None:
        bounds = {
            "max_files": 16, "max_file_bytes": 300 * 1024 * 1024,
            "max_total_bytes": 1024 * 1024 * 1024,
            "chunk_bytes": 1024 * 1024, "max_seconds": 300,
        }
        for field, upper in bounds.items():
            value = getattr(self, field)
            if type(value) is not int or not 1 <= value <= upper:
                raise HarnessContractError("invalid_source_limit", "$." + field)


def _canonical_id(value: Any) -> str:
    if isinstance(value, UUID):
        return str(UUID(bytes=value.bytes))
    if type(value) is not str:
        raise HarnessContractError("invalid_source_record")
    try:
        result = str(UUID(value))
    except (ValueError, AttributeError):
        raise HarnessContractError("invalid_source_record") from None
    if result != value:
        raise HarnessContractError("invalid_source_record")
    return result


def _sha(value: Any) -> str:
    if (type(value) is not str or len(value) != 64
            or any(c not in "0123456789abcdef" for c in value)):
        raise HarnessContractError("invalid_source_sha256")
    return value


@dataclass(frozen=True, slots=True)
class LinkedSourceRecord:
    document_id: str
    project_id: str
    path: str
    content_sha256: str
    size_bytes: int
    page_count: int

    def __post_init__(self) -> None:
        if (_canonical_id(self.document_id) != self.document_id
                or _canonical_id(self.project_id) != self.project_id):
            raise HarnessContractError("invalid_source_record")
        _sha(self.content_sha256)
        if (type(self.path) is not str or not self.path or len(self.path) > 512
                or "\x00" in self.path):
            raise HarnessContractError("invalid_source_record")
        try:
            self.path.encode("utf-8")
        except UnicodeEncodeError:
            raise HarnessContractError("invalid_source_record") from None
        if type(self.size_bytes) is not int or self.size_bytes < 1:
            raise HarnessContractError("invalid_source_record")
        if type(self.page_count) is not int or not 1 <= self.page_count <= 100000:
            raise HarnessContractError("invalid_source_record")

    @classmethod
    def from_drawing(cls, drawing: Any) -> LinkedSourceRecord:
        """Detach already authorized ORM attributes before crossing threads."""
        return cls(
            document_id=_canonical_id(drawing.id),
            project_id=_canonical_id(drawing.project_id),
            path=drawing.path, content_sha256=drawing.content_sha256,
            size_bytes=drawing.size_bytes, page_count=drawing.page_count,
        )


@dataclass(frozen=True, slots=True)
class FileIdentity:
    device: int
    inode: int
    mode: int
    links: int
    size_bytes: int
    mtime_ns: int
    ctime_ns: int

    @classmethod
    def from_stat(cls, value: os.stat_result) -> FileIdentity:
        return cls(value.st_dev, value.st_ino, value.st_mode, value.st_nlink,
                   value.st_size, value.st_mtime_ns, value.st_ctime_ns)

    def to_dict(self) -> dict:
        return {field: getattr(self, field) for field in self.__slots__}


@dataclass(frozen=True, slots=True)
class LinkedFileSnapshot:
    record: LinkedSourceRecord
    relative_path: str
    identity: FileIdentity
    directory_identity: tuple[tuple[int, int, int], ...]
    source_sha256: str

    def to_dict(self) -> dict:
        return {
            "document_id": self.record.document_id,
            "project_id": self.record.project_id,
            "source_sha256": self.source_sha256,
            "page_count": self.record.page_count,
            "size_bytes": self.record.size_bytes,
            "relative_path": self.relative_path,
            "storage_path_digest": hashlib.sha256(self.record.path.encode("utf-8")).hexdigest(),
            "identity": self.identity.to_dict(),
            "directory_identity": [list(item) for item in self.directory_identity],
        }


@dataclass(frozen=True, slots=True)
class LinkedSourceSnapshot:
    files: tuple[LinkedFileSnapshot, ...]
    _root_path: str

    def to_dict(self) -> dict:
        """A bounded token to compare, not a signature or authorization grant."""
        return {"version": SNAPSHOT_VERSION,
                "files": [file.to_dict() for file in self.files]}


@dataclass(slots=True)
class _Budget:
    limits: LinkedSourceLimits
    stop: threading.Event
    started: float
    bytes_read: int = 0

    def check(self) -> None:
        if self.stop.is_set():
            _fail("SOURCE_VERIFICATION_CANCELLED")
        if time.monotonic() - self.started > self.limits.max_seconds:
            _fail("SOURCE_LIMIT_EXCEEDED")


def _os_failure(exc: OSError) -> None:
    if exc.errno == errno.ENOENT:
        _fail("SOURCE_NOT_FOUND")
    if exc.errno in (errno.ELOOP, errno.ENOTDIR):
        _fail("SOURCE_PATH_UNSAFE")
    _fail("SOURCE_VERIFICATION_UNAVAILABLE")


def _absolute_path(value: str) -> Path:
    path = Path(value)
    # Do not resolve symlinks, silently normalize traversal, or interpret a URL.
    if ".." in path.parts:
        _fail("SOURCE_PATH_UNSAFE")
    return path if path.is_absolute() else Path.cwd() / path


def _regular_stat(value: os.stat_result) -> FileIdentity:
    if not stat.S_ISREG(value.st_mode):
        _fail("SOURCE_NOT_REGULAR")
    # An alias outside the approved root could mutate a hard-linked file.
    if value.st_nlink != 1:
        _fail("SOURCE_PATH_UNSAFE")
    return FileIdentity.from_stat(value)


@contextmanager
def _open_regular(path: Path):
    """Walk from / with no-follow dir FDs, then open a nonblocking regular file."""
    handles = []
    try:
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        fd = os.open("/", directory_flags)
        handles.append(fd)
        chain = []
        for part in path.parts[1:-1]:
            value = os.fstat(fd)
            chain.append((value.st_dev, value.st_ino, value.st_mode))
            fd = os.open(part, directory_flags, dir_fd=fd)
            handles.append(fd)
        value = os.fstat(fd)
        chain.append((value.st_dev, value.st_ino, value.st_mode))
        entry = os.stat(path.name, dir_fd=fd, follow_symlinks=False)
        if stat.S_ISLNK(entry.st_mode):
            _fail("SOURCE_PATH_UNSAFE")
        _regular_stat(entry)
        source_fd = os.open(
            path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
            dir_fd=fd,
        )
        handles.append(source_fd)
        identity = _regular_stat(os.fstat(source_fd))
        if identity != FileIdentity.from_stat(entry):
            _fail("SOURCE_CHANGED")
        yield source_fd, identity, tuple(chain)
    except OSError as exc:
        _os_failure(exc)
    finally:
        for handle in reversed(handles):
            os.close(handle)


class LinkedSourceSnapshotVerifier:
    """No database, writes, decoding, network access or unbounded file loads."""

    def __init__(self, *, upload_root: str | os.PathLike | None = None,
                 limits: LinkedSourceLimits | None = None) -> None:
        if (os.name != "posix" or os.open not in os.supports_dir_fd
                or not all(hasattr(os, attr) for attr in (
                    "O_NOFOLLOW", "O_DIRECTORY", "O_CLOEXEC", "O_NONBLOCK"))):
            _fail("SOURCE_VERIFICATION_UNAVAILABLE")
        self.limits = limits if limits is not None else LinkedSourceLimits()
        if type(self.limits) is not LinkedSourceLimits:
            raise HarnessContractError("invalid_source_limits")
        if upload_root is None:
            from src.services.drawing_service import _upload_root
            upload_root = _upload_root()
        try:
            root = os.fspath(upload_root)
        except TypeError:
            raise HarnessContractError("invalid_upload_root") from None
        if type(root) is not str or not root or len(root) > 4096 or "\x00" in root:
            raise HarnessContractError("invalid_upload_root")
        self._root = _absolute_path(root)
        if self._root == Path("/"):
            raise HarnessContractError("invalid_upload_root")

    def _inputs(self, records, manifest) -> tuple[LinkedSourceRecord, ...]:
        if type(records) not in (tuple, list) or type(manifest) not in (tuple, list):
            raise HarnessContractError("invalid_linked_source_inputs")
        if not 1 <= len(records) <= self.limits.max_files:
            _fail("SOURCE_LIMIT_EXCEEDED")
        if len(manifest) != len(records):
            _fail("SOURCE_CHANGED")
        if any(type(record) is not LinkedSourceRecord for record in records):
            raise HarnessContractError("invalid_source_record")
        registry = {record.document_id: record for record in records}
        if len(registry) != len(records):
            raise HarnessContractError("duplicate_source_record")
        seen = set()
        for item in manifest:
            if type(item) is not dict:
                raise HarnessContractError("invalid_source_manifest")
            key = _canonical_id(item.get("document_id"))
            if key in seen:
                raise HarnessContractError("duplicate_source_manifest")
            seen.add(key)
            expected_sha = _sha(item.get("source_sha256"))
            pages = item.get("page_count")
            if type(pages) is not int or not 1 <= pages <= 100000:
                raise HarnessContractError("invalid_source_manifest")
            record = registry.get(key)
            if (record is None or record.content_sha256 != expected_sha
                    or record.page_count != pages):
                _fail("SOURCE_CHANGED")
        if (sum(record.size_bytes for record in records) > self.limits.max_total_bytes
                or any(record.size_bytes > self.limits.max_file_bytes for record in records)):
            _fail("SOURCE_LIMIT_EXCEEDED")
        return tuple(sorted(records, key=lambda item: item.document_id))

    def _path(self, record: LinkedSourceRecord) -> tuple[Path, str]:
        path = _absolute_path(record.path)
        try:
            relative = path.relative_to(self._root)
        except ValueError:
            _fail("SOURCE_PATH_UNSAFE")
        if not relative.parts:
            _fail("SOURCE_PATH_UNSAFE")
        return path, relative.as_posix()

    def _same_path(self, snapshot: LinkedFileSnapshot, budget: _Budget) -> None:
        budget.check()
        path, relative = self._path(snapshot.record)
        with _open_regular(path) as (_, identity, chain):
            if (relative != snapshot.relative_path or identity != snapshot.identity
                    or chain != snapshot.directory_identity):
                _fail("SOURCE_CHANGED")
        budget.check()

    def _capture(self, records, manifest, stop: threading.Event) -> LinkedSourceSnapshot:
        records = self._inputs(records, manifest)
        budget = _Budget(self.limits, stop, time.monotonic())
        result = []
        for record in records:
            budget.check()
            path, relative = self._path(record)
            with _open_regular(path) as (fd, before, chain):
                if before.size_bytes > self.limits.max_file_bytes:
                    _fail("SOURCE_LIMIT_EXCEEDED")
                if before.size_bytes != record.size_bytes:
                    _fail("SOURCE_CHANGED")
                digest = hashlib.sha256()
                count = 0
                while count < record.size_bytes:
                    budget.check()
                    block = os.read(fd, min(self.limits.chunk_bytes, record.size_bytes - count))
                    if not block:
                        _fail("SOURCE_CHANGED")
                    count += len(block)
                    budget.bytes_read += len(block)
                    if budget.bytes_read > self.limits.max_total_bytes:
                        _fail("SOURCE_LIMIT_EXCEEDED")
                    digest.update(block)
                budget.check()
                if FileIdentity.from_stat(os.fstat(fd)) != before:
                    _fail("SOURCE_CHANGED")
                actual_sha = digest.hexdigest()
                if actual_sha != record.content_sha256:
                    _fail("SOURCE_HASH_MISMATCH")
                snapshot = LinkedFileSnapshot(record, relative, before, chain, actual_sha)
                # Reopen through the current absolute namespace, not the held parent.
                self._same_path(snapshot, budget)
                result.append(snapshot)
        # Detect an earlier linked source changing while a later source was hashed.
        for snapshot in result:
            self._same_path(snapshot, budget)
        return LinkedSourceSnapshot(tuple(result), str(self._root))

    def capture_sync(self, records, manifest) -> LinkedSourceSnapshot:
        return self._capture(records, manifest, threading.Event())

    def recheck_sync(self, snapshot: LinkedSourceSnapshot, records, manifest) -> LinkedSourceSnapshot:
        if type(snapshot) is not LinkedSourceSnapshot:
            raise HarnessContractError("invalid_source_snapshot")
        current = self.capture_sync(records, manifest)
        if current != snapshot:
            _fail("SOURCE_CHANGED")
        return current

    async def _thread(self, operation, *args):
        stop = threading.Event()
        worker = asyncio.create_task(asyncio.to_thread(operation, *args, stop))
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            stop.set()
            # Do not leave a still-running file reader behind after cancellation.
            while not worker.done():
                try:
                    await asyncio.shield(worker)
                except asyncio.CancelledError:
                    continue
                except Exception:
                    break
            if not worker.cancelled():
                worker.exception()
            raise

    async def capture(self, records, manifest) -> LinkedSourceSnapshot:
        # Validate/detach small mutable input before scheduling a worker. No ORM
        # objects or caller-owned dicts are accessed by that worker.
        records = self._inputs(records, manifest)
        detached = [
            {"document_id": item.document_id, "source_sha256": item.content_sha256,
             "page_count": item.page_count} for item in records
        ]
        return await self._thread(self._capture, records, detached)

    async def recheck(self, snapshot: LinkedSourceSnapshot, records, manifest) -> LinkedSourceSnapshot:
        if type(snapshot) is not LinkedSourceSnapshot:
            raise HarnessContractError("invalid_source_snapshot")
        current = await self.capture(records, manifest)
        if current != snapshot:
            _fail("SOURCE_CHANGED")
        return current

