"""Pure synthetic filesystem tests; never access retained customer source bytes."""
import asyncio
from dataclasses import replace
import hashlib
import os
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.services.import_harness_contract import HarnessContractError
from src.services import linked_source_snapshot as source
from src.services.linked_source_snapshot import (
    LinkedSourceLimits, LinkedSourceRecord, LinkedSourceSnapshotError,
    LinkedSourceSnapshotVerifier,
)


def fixture_source(tmp_path, content=b"synthetic drawing fixture", name="drawing.pdf"):
    root = tmp_path / "uploads"
    root.mkdir(exist_ok=True)
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    record = LinkedSourceRecord(
        document_id=str(uuid4()), project_id=str(uuid4()), path=str(path),
        content_sha256=hashlib.sha256(content).hexdigest(),
        size_bytes=len(content), page_count=2,
    )
    manifest = [{
        "document_id": record.document_id, "source_sha256": record.content_sha256,
        "page_count": record.page_count, "scope_id": None, "revision_id": None,
    }]
    return root, path, record, manifest


def assert_error(code, operation):
    with pytest.raises(LinkedSourceSnapshotError) as caught:
        operation()
    assert caught.value.code == code
    assert str(caught.value) == code


def test_streamed_capture_is_detached_and_serializable(tmp_path, monkeypatch):
    root, path, record, manifest = fixture_source(tmp_path)
    original = path.read_bytes()
    reads = []
    native = os.read

    def read(fd, count):
        reads.append(count)
        return native(fd, count)

    monkeypatch.setattr(source.os, "read", read)
    verifier = LinkedSourceSnapshotVerifier(upload_root=root, limits=LinkedSourceLimits(chunk_bytes=3))
    captured = verifier.capture_sync([record], manifest)
    token = captured.to_dict()
    assert token["files"][0]["source_sha256"] == record.content_sha256
    assert token["files"][0]["relative_path"] == path.name
    assert str(root) not in repr(token)
    assert max(reads) == 3 and len(reads) > 1
    token["files"][0]["identity"]["inode"] = 0
    assert captured.files[0].identity.inode != 0
    assert path.read_bytes() == original
    assert verifier.recheck_sync(captured, [record], manifest) == captured


def test_default_root_reuses_drawing_service_helper(tmp_path, monkeypatch):
    root, path, record, manifest = fixture_source(tmp_path)
    calls = []
    fake = SimpleNamespace(_upload_root=lambda: (calls.append(True), str(root))[1])
    monkeypatch.setitem(sys.modules, "src.services.drawing_service", fake)
    snapshot = LinkedSourceSnapshotVerifier().capture_sync([record], manifest)
    assert calls == [True] and snapshot.files[0].source_sha256 == record.content_sha256


def test_relative_stored_paths_follow_existing_working_directory_semantics(tmp_path, monkeypatch):
    root, path, record, manifest = fixture_source(tmp_path)
    monkeypatch.chdir(tmp_path)
    record = replace(record, path="./uploads/" + path.name)
    snapshot = LinkedSourceSnapshotVerifier(upload_root="./uploads").capture_sync([record], manifest)
    assert snapshot.files[0].relative_path == path.name


@pytest.mark.parametrize("field,value", [
    ("max_files", 0), ("max_files", 17), ("max_files", True),
    ("max_file_bytes", 0), ("max_file_bytes", 300 * 1024 * 1024 + 1),
    ("max_total_bytes", 1024 * 1024 * 1024 + 1),
    ("chunk_bytes", 0), ("chunk_bytes", 1024 * 1024 + 1),
    ("max_seconds", 0), ("max_seconds", 301), ("max_seconds", 1.5),
])
def test_limits_cannot_be_disabled_or_inflated(field, value):
    with pytest.raises(HarnessContractError):
        LinkedSourceLimits(**{field: value})


@pytest.mark.parametrize("field,value", [
    ("document_id", "not-a-database-id"), ("project_id", True),
    ("path", ""), ("path", "x" * 513), ("path", "bad\x00path"),
    ("content_sha256", "A" * 64), ("content_sha256", None),
    ("size_bytes", False), ("size_bytes", 0), ("page_count", True),
    ("page_count", 0), ("page_count", 100001),
])
def test_record_validation_rejects_invalid_database_metadata(tmp_path, field, value):
    _, _, record, _ = fixture_source(tmp_path)
    with pytest.raises(HarnessContractError):
        replace(record, **{field: value})


def test_drawing_record_detaches_uuid_fields(tmp_path):
    _, _, record, _ = fixture_source(tmp_path)
    from uuid import UUID
    row = SimpleNamespace(id=UUID(record.document_id), project_id=UUID(record.project_id),
                          path=record.path, content_sha256=record.content_sha256,
                          size_bytes=record.size_bytes, page_count=record.page_count)
    detached = LinkedSourceRecord.from_drawing(row)
    assert detached == record
    row.path = "changed"
    assert detached.path == record.path


@pytest.mark.parametrize("change", ["sha", "page", "missing", "unknown_document"])
def test_manifest_must_match_authorized_database_record(tmp_path, change):
    root, _, record, manifest = fixture_source(tmp_path)
    if change == "sha":
        manifest[0]["source_sha256"] = "0" * 64
    elif change == "page":
        manifest[0]["page_count"] += 1
    elif change == "missing":
        manifest = []
    else:
        manifest[0]["document_id"] = str(uuid4())
    verifier = LinkedSourceSnapshotVerifier(upload_root=root)
    assert_error("SOURCE_CHANGED", lambda: verifier.capture_sync([record], manifest))


@pytest.mark.parametrize("change", ["duplicate_record", "duplicate_manifest", "iterator"])
def test_ambiguous_or_unbounded_inputs_fail_closed(tmp_path, change):
    root, _, record, manifest = fixture_source(tmp_path)
    verifier = LinkedSourceSnapshotVerifier(upload_root=root)
    records = [record]
    if change == "duplicate_record":
        records *= 2
        manifest *= 2
    elif change == "duplicate_manifest":
        records.append(replace(record, document_id=str(uuid4())))
        manifest *= 2
    else:
        records = iter(records)
    with pytest.raises(HarnessContractError):
        verifier.capture_sync(records, manifest)


def test_file_and_aggregate_limits_are_checked_before_reading(tmp_path, monkeypatch):
    root, _, record, manifest = fixture_source(tmp_path)
    verifier = LinkedSourceSnapshotVerifier(
        upload_root=root, limits=LinkedSourceLimits(max_file_bytes=record.size_bytes - 1))
    monkeypatch.setattr(source.os, "read", lambda *a: pytest.fail("must reject before reading"))
    assert_error("SOURCE_LIMIT_EXCEEDED", lambda: verifier.capture_sync([record], manifest))
    verifier = LinkedSourceSnapshotVerifier(
        upload_root=root, limits=LinkedSourceLimits(max_total_bytes=record.size_bytes - 1))
    assert_error("SOURCE_LIMIT_EXCEEDED", lambda: verifier.capture_sync([record], manifest))
    assert_error("SOURCE_LIMIT_EXCEEDED", lambda: verifier.capture_sync([], []))


def test_missing_file_is_not_current(tmp_path):
    root, path, record, manifest = fixture_source(tmp_path)
    path.unlink()
    assert_error("SOURCE_NOT_FOUND", lambda: LinkedSourceSnapshotVerifier(
        upload_root=root).capture_sync([record], manifest))


@pytest.mark.parametrize("change", ["size", "hash"])
def test_changed_file_does_not_update_database_sha(tmp_path, change):
    root, path, record, manifest = fixture_source(tmp_path)
    path.write_bytes(b"x" * (record.size_bytes + (change == "size")))
    code = "SOURCE_CHANGED" if change == "size" else "SOURCE_HASH_MISMATCH"
    assert_error(code, lambda: LinkedSourceSnapshotVerifier(upload_root=root).capture_sync(
        [record], manifest))
    assert manifest[0]["source_sha256"] == record.content_sha256


@pytest.mark.parametrize("change", ["outside", "prefix_sibling", "traversal"])
def test_paths_cannot_escape_approved_root(tmp_path, change):
    root, path, record, manifest = fixture_source(tmp_path)
    if change == "outside":
        path = tmp_path / path.name
    elif change == "prefix_sibling":
        path = tmp_path / "uploads-other" / path.name
    else:
        path = root / ".." / "uploads" / path.name
    record = replace(record, path=str(path))
    assert_error("SOURCE_PATH_UNSAFE", lambda: LinkedSourceSnapshotVerifier(
        upload_root=root).capture_sync([record], manifest))


@pytest.mark.parametrize("change", ["file", "parent", "root", "root_ancestor"])
def test_symlink_at_any_component_fails_closed(tmp_path, change):
    root, path, record, manifest = fixture_source(tmp_path, name="nested/drawing.pdf")
    if change == "file":
        target = path.with_name("original.pdf")
        path.rename(target)
        path.symlink_to(target)
    elif change == "parent":
        target = root / "original"
        path.parent.rename(target)
        path.parent.symlink_to(target, target_is_directory=True)
    elif change == "root":
        target = tmp_path / "actual-uploads"
        root.rename(target)
        root.symlink_to(target, target_is_directory=True)
    else:
        alias = tmp_path / "alias"
        alias.symlink_to(tmp_path, target_is_directory=True)
        root = alias / "uploads"
        record = replace(record, path=str(root / "nested/drawing.pdf"))
    assert_error("SOURCE_PATH_UNSAFE", lambda: LinkedSourceSnapshotVerifier(
        upload_root=root).capture_sync([record], manifest))


@pytest.mark.parametrize("kind", ["directory", "fifo"])
def test_nonregular_sources_are_rejected_without_blocking(tmp_path, kind):
    root, path, record, manifest = fixture_source(tmp_path)
    path.unlink()
    if kind == "directory":
        path.mkdir()
    else:
        os.mkfifo(path)
    assert_error("SOURCE_NOT_REGULAR", lambda: LinkedSourceSnapshotVerifier(
        upload_root=root).capture_sync([record], manifest))


def test_hardlink_to_another_namespace_is_rejected(tmp_path):
    root, path, record, manifest = fixture_source(tmp_path)
    os.link(path, tmp_path / "outside-copy")
    assert_error("SOURCE_PATH_UNSAFE", lambda: LinkedSourceSnapshotVerifier(
        upload_root=root).capture_sync([record], manifest))


@pytest.mark.parametrize("change", ["append", "replace", "rewrite"])
def test_concurrent_change_during_stream_is_rejected(tmp_path, monkeypatch, change):
    root, path, record, manifest = fixture_source(tmp_path)
    content = path.read_bytes()
    native = os.read
    fired = False

    def read(fd, count):
        nonlocal fired
        data = native(fd, count)
        if not fired:
            fired = True
            if change == "append":
                with path.open("ab") as stream:
                    stream.write(b"x")
            elif change == "replace":
                temporary = path.with_suffix(".new")
                temporary.write_bytes(content)
                temporary.replace(path)
            else:
                path.write_bytes(content)
        return data

    monkeypatch.setattr(source.os, "read", read)
    assert_error("SOURCE_CHANGED", lambda: LinkedSourceSnapshotVerifier(
        upload_root=root, limits=LinkedSourceLimits(chunk_bytes=2)).capture_sync([record], manifest))


@pytest.mark.parametrize("change", ["parent", "root", "root_ancestor"])
def test_renamed_namespace_is_rechecked_from_absolute_root(tmp_path, monkeypatch, change):
    fixture_dir = tmp_path / "container"
    fixture_dir.mkdir()
    root, path, record, manifest = fixture_source(fixture_dir, name="nested/drawing.pdf")
    content = path.read_bytes()
    native = os.read
    fired = False

    def read(fd, count):
        nonlocal fired
        data = native(fd, count)
        if not fired:
            fired = True
            replaced = {"parent": path.parent, "root": root,
                        "root_ancestor": fixture_dir}[change]
            replaced.rename(replaced.with_name(replaced.name + "-old"))
            path.parent.mkdir(parents=True)
            path.write_bytes(content)
        return data

    monkeypatch.setattr(source.os, "read", read)
    assert_error("SOURCE_CHANGED", lambda: LinkedSourceSnapshotVerifier(
        upload_root=root, limits=LinkedSourceLimits(chunk_bytes=2)).capture_sync([record], manifest))


def test_earlier_linked_file_is_rechecked_after_later_file_hash(tmp_path, monkeypatch):
    root, path, record, manifest = fixture_source(tmp_path, name="first.pdf")
    _, path2, record2, manifest2 = fixture_source(tmp_path, name="second.pdf")
    record = replace(record, document_id="00000000-0000-0000-0000-000000000001")
    record2 = replace(record2, document_id="00000000-0000-0000-0000-000000000002")
    manifest[0]["document_id"] = record.document_id
    manifest2[0]["document_id"] = record2.document_id
    native = os.read
    fired = False

    def read(fd, count):
        nonlocal fired
        data = native(fd, count)
        if os.fstat(fd).st_ino == path2.stat().st_ino and not fired:
            fired = True
            path.write_bytes(b"z" * record.size_bytes)
        return data

    monkeypatch.setattr(source.os, "read", read)
    assert_error("SOURCE_CHANGED", lambda: LinkedSourceSnapshotVerifier(
        upload_root=root).capture_sync([record, record2], manifest + manifest2))


@pytest.mark.parametrize("change", ["touch", "new_inode", "changed_db_path"])
def test_recheck_rejects_changed_identity_even_with_same_bytes(tmp_path, change):
    root, path, record, manifest = fixture_source(tmp_path)
    verifier = LinkedSourceSnapshotVerifier(upload_root=root)
    snapshot = verifier.capture_sync([record], manifest)
    if change == "touch":
        value = path.stat()
        os.utime(path, ns=(value.st_atime_ns, value.st_mtime_ns + 1))
    else:
        temporary = path.with_suffix(".new")
        temporary.write_bytes(path.read_bytes())
        if change == "new_inode":
            temporary.replace(path)
        else:
            record = replace(record, path=str(temporary))
    assert_error("SOURCE_CHANGED", lambda: verifier.recheck_sync(snapshot, [record], manifest))


def test_elapsed_budget_is_checked_between_stream_reads(tmp_path, monkeypatch):
    root, _, record, manifest = fixture_source(tmp_path)
    ticks = iter(range(100))
    monkeypatch.setattr(source.time, "monotonic", lambda: next(ticks))
    verifier = LinkedSourceSnapshotVerifier(upload_root=root, limits=LinkedSourceLimits(max_seconds=1))
    assert_error("SOURCE_LIMIT_EXCEEDED", lambda: verifier.capture_sync([record], manifest))


def test_async_verification_hashes_off_event_loop(tmp_path, monkeypatch):
    root, _, record, manifest = fixture_source(tmp_path)
    native = os.read
    worker_threads = set()

    def read(fd, count):
        worker_threads.add(threading.get_ident())
        return native(fd, count)

    monkeypatch.setattr(source.os, "read", read)
    verifier = LinkedSourceSnapshotVerifier(upload_root=root)

    async def run():
        result = await verifier.capture([record], manifest)
        assert await verifier.recheck(result, [record], manifest) == result

    asyncio.run(run())
    assert worker_threads and threading.get_ident() not in worker_threads


def test_async_cancellation_joins_bounded_reader_before_return(tmp_path, monkeypatch):
    root, _, record, manifest = fixture_source(tmp_path)
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    native = os.read

    def read(fd, count):
        entered.set()
        assert release.wait(5)
        try:
            return native(fd, count)
        finally:
            finished.set()

    monkeypatch.setattr(source.os, "read", read)
    verifier = LinkedSourceSnapshotVerifier(upload_root=root, limits=LinkedSourceLimits(chunk_bytes=1))

    async def run():
        task = asyncio.create_task(verifier.capture([record], manifest))
        while not entered.is_set():
            await asyncio.sleep(0.001)
        task.cancel()
        await asyncio.sleep(0.01)
        assert not task.done()
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert finished.is_set()

    try:
        asyncio.run(run())
    finally:
        release.set()


def test_persisted_token_binds_exact_database_path_without_exposing_it(tmp_path, monkeypatch):
    root, path, record, manifest = fixture_source(tmp_path)
    verifier = LinkedSourceSnapshotVerifier(upload_root=root)
    old = verifier.capture_sync([record], manifest)
    monkeypatch.chdir(tmp_path)
    equivalent = replace(record, path="./uploads/" + path.name)
    fresh = verifier.capture_sync([equivalent], manifest)
    assert fresh.files[0].identity == old.files[0].identity
    assert fresh.to_dict() != old.to_dict()
    assert str(root) not in repr(old.to_dict())


def test_no_file_read_after_invalid_unicode_database_path(tmp_path):
    _, _, record, _ = fixture_source(tmp_path)
    with pytest.raises(HarnessContractError, match="invalid_source_record"):
        replace(record, path="invalid" + chr(0xD800))

