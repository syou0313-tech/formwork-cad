"""Private append-only trial files. Hashes are checked on every subsequent use."""
import hashlib
import os
import fcntl
import stat
from contextlib import contextmanager
from pathlib import Path
from uuid import UUID

from src.services.drawing_service import _upload_root
from src.services.linked_source_snapshot import _open_regular

MAX_BYTES = 300 * 1024 * 1024


def trial_directory(trial_id):
    name = str(UUID(str(trial_id)))
    return Path(_upload_root()).absolute() / ".local-trials" / name


@contextmanager
def _storage_root():
    # Walk every parent without following links, then keep all writes relative
    # to open directory descriptors. A renamed parent cannot redirect a write.
    path = Path(_upload_root()).absolute()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            if part in {".", ".."}:
                raise ValueError("unsafe_trial_storage")
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        try:
            os.mkdir(".local-trials", mode=0o700, dir_fd=fd)
        except FileExistsError:
            pass
        child = os.open(".local-trials", flags, dir_fd=fd)
        os.close(fd)
        fd = child
        yield fd
    except OSError as exc:
        raise ValueError("unsafe_trial_storage") from exc
    finally:
        os.close(fd)


def read_verified(path, expected_sha, expected_size):
    if type(expected_size) is not int or not 0 < expected_size <= MAX_BYTES:
        raise ValueError("invalid_blob_size")
    with _open_regular(Path(path).absolute()) as (fd, identity, _):
        if identity.size_bytes != expected_size:
            raise ValueError("blob_changed")
        data = bytearray()
        while len(data) < expected_size:
            chunk = os.read(fd, min(65536, expected_size - len(data)))
            if not chunk:
                raise ValueError("blob_changed")
            data.extend(chunk)
        if hashlib.sha256(data).hexdigest() != expected_sha:
            raise ValueError("blob_changed")
        return bytes(data)


def store_trial_files(trial_id, source, images):
    # Finite local quota includes failed-transaction orphans. Never prune user
    # data or silently discard snapshots to recover disk space.
    name = str(UUID(str(trial_id)))
    with _storage_root() as root:
        lock = os.open(".write-lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK,
                       0o600, dir_fd=root)
        try:
            if not stat.S_ISREG(os.fstat(lock).st_mode) or os.fstat(lock).st_nlink != 1:
                raise ValueError("unsafe_trial_storage")
            fcntl.flock(lock, fcntl.LOCK_EX)
            used, count = 0, 0
            for folder in os.listdir(root):
                count += 1
                info = os.stat(folder, dir_fd=root, follow_symlinks=False)
                if count > 1024 or stat.S_ISLNK(info.st_mode):
                    raise ValueError("trial_storage_quota")
                if stat.S_ISDIR(info.st_mode):
                    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
                    try:
                        for entry in os.listdir(fd):
                            count += 1
                            file_info = os.stat(entry, dir_fd=fd, follow_symlinks=False)
                            if count > 1024 or not stat.S_ISREG(file_info.st_mode):
                                raise ValueError("trial_storage_quota")
                            used += file_info.st_size
                    finally:
                        os.close(fd)
            needed = len(source) + sum(len(item["png"]) for item in images)
            free = os.fstatvfs(root)
            if used + needed > 2 * 1024**3 or free.f_bavail * free.f_frsize < needed + 512 * 1024**2:
                raise ValueError("trial_storage_quota")
            _write_files(root, name, source, images)
        finally:
            os.close(lock)


def _write_files(root, directory_name, source, images):
    os.mkdir(directory_name, mode=0o700, dir_fd=root)
    directory = os.open(directory_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root)
    try:
        # No overwrite, no user filenames and no write API. Orphans from a
        # failed DB commit remain private and are never reused by another trial.
        for name, data in [("source", source), *[(f"region-{i}.png", item["png"]) for i, item in enumerate(images)]]:
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o400, dir_fd=directory)
            try:
                with os.fdopen(fd, "wb", closefd=False) as stream:
                    stream.write(data)
                    stream.flush()
                    os.fsync(fd)
            finally:
                os.close(fd)
        os.fsync(directory)
        os.fsync(root)
    finally:
        os.close(directory)


def read_trial_image(row, index):
    images = row.manifest["render"]["images"]
    if type(index) is not int or not 0 <= index < len(images) <= 4:
        raise ValueError("unknown_trial_image")
    item = images[index]
    return read_verified(trial_directory(row.id) / f"region-{index}.png", item["sha256"], item["size_bytes"])


def verify_trial_files(row):
    source = row.manifest["source"]
    read_verified(trial_directory(row.id) / "source", source["sha256"], source["size_bytes"])
    return [read_trial_image(row, i) for i in range(len(row.manifest["render"]["images"]))]
