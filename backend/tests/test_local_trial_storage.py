"""Immutable private storage rejects redirection, overwrite and exhausted quota."""
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest

from src.services import local_trial_storage as storage


@pytest.fixture
def trial_storage(tmp_path, monkeypatch):
    uploads = tmp_path / "uploads"
    uploads.mkdir()
    monkeypatch.setattr(storage, "_upload_root", lambda: str(uploads))
    return uploads


def test_snapshot_is_private_and_never_overwritten(trial_storage):
    trial = uuid4()
    storage.store_trial_files(trial, b"original", [{"png": b"crop"}])
    directory = storage.trial_directory(trial)
    assert directory.stat().st_mode & 0o777 == 0o700
    assert (directory / "source").stat().st_mode & 0o777 == 0o400
    assert storage.read_verified(directory / "source", hashlib.sha256(b"original").hexdigest(), 8) == b"original"
    with pytest.raises(ValueError, match="unsafe_trial_storage"):
        storage.store_trial_files(trial, b"replacement", [{"png": b"other"}])
    assert (directory / "source").read_bytes() == b"original"


@pytest.mark.parametrize("location", ["upload_parent", "private_root", "trial_folder", "quota_entry", "lock"])
def test_symlink_redirection_cannot_write_outside_storage(trial_storage, tmp_path, monkeypatch, location):
    outside = tmp_path / "outside"
    outside.mkdir()
    trial = uuid4()
    private = trial_storage / ".local-trials"
    if location == "upload_parent":
        alias = tmp_path / "alias"
        alias.symlink_to(trial_storage, target_is_directory=True)
        monkeypatch.setattr(storage, "_upload_root", lambda: str(alias))
    elif location == "private_root":
        private.symlink_to(outside, target_is_directory=True)
    else:
        private.mkdir()
        if location == "quota_entry":
            folder = private / "existing"
            folder.mkdir()
            (folder / "source").symlink_to(outside)
        elif location == "lock":
            (private / ".write-lock").symlink_to(outside / "lock")
        else:
            (private / str(trial)).symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        storage.store_trial_files(trial, b"original", [{"png": b"crop"}])
    assert list(outside.iterdir()) == []


def test_low_free_space_preserves_existing_files(trial_storage, monkeypatch):
    previous = uuid4()
    storage.store_trial_files(previous, b"original", [{"png": b"crop"}])
    monkeypatch.setattr(os, "fstatvfs", lambda fd: SimpleNamespace(f_bavail=1, f_frsize=4096))
    trial = uuid4()
    with pytest.raises(ValueError, match="trial_storage_quota"):
        storage.store_trial_files(trial, b"new", [{"png": b"crop"}])
    assert not storage.trial_directory(trial).exists()
    assert (storage.trial_directory(previous) / "source").read_bytes() == b"original"


def test_renamed_parent_cannot_redirect_open_file_descriptors(trial_storage, tmp_path, monkeypatch):
    original_write = storage._write_files
    outside = tmp_path / "outside"
    outside.mkdir()
    moved = tmp_path / "moved"
    def substitute_path(root, name, source, images):
        trial_storage.rename(moved)
        trial_storage.symlink_to(outside, target_is_directory=True)
        original_write(root, name, source, images)
    monkeypatch.setattr(storage, "_write_files", substitute_path)
    trial = uuid4()
    storage.store_trial_files(trial, b"original", [{"png": b"crop"}])
    assert list(outside.iterdir()) == []
    assert (moved / ".local-trials" / str(trial) / "source").read_bytes() == b"original"
