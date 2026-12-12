"""図面の同時展開制限。原本や公開中の保存場所を使わず、別プロセスとの競合も確かめる。"""
import errno
import os
import subprocess
import sys
from unittest.mock import Mock, patch

import pytest
from PIL import Image

from src.core.exceptions import ServiceUnavailableError
from src.services import jww_expansion_gate as gate
from src.services.jww_preprocess_service import JWW_MAGIC, JwwPreprocessService
from tests.test_jww_preprocess import FakeDrawing


@pytest.fixture
def shared(monkeypatch, tmp_path):
    root = tmp_path / "uploads"
    root.mkdir(mode=0o555)
    monkeypatch.setattr(gate, "_directory", lambda: str(root))
    monkeypatch.setattr(gate, "WAIT_SECONDS", 0.03)
    return root


def _other_process(root):
    # 別のプロセスには Python のスレッドロックが見えない。共有ディレクトリだけで排他できるか。
    probe = """
import fcntl, os, sys
fd = os.open(sys.argv[1], os.O_RDONLY | os.O_DIRECTORY)
try:
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    print('free')
except BlockingIOError:
    print('busy')
"""
    return subprocess.check_output([sys.executable, "-B", "-c", probe, str(root)], timeout=10, text=True).strip()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux の共有ディレクトリの flock")
@pytest.mark.parametrize("render", [False, True])
def test_directory_locked_from_open_through_last_use_and_no_files(shared, render):
    observed = []

    def read(_):
        observed.append(_other_process(shared))
        return FakeDrawing()

    save = Image.Image.save

    def write(*args, **kwargs):
        observed.append(_other_process(shared))
        return save(*args, **kwargs)

    with patch("src.services.jww_preprocess_service._read_jww", side_effect=read), patch.object(Image.Image, "save", write):
        if render:
            JwwPreprocessService.render_png(JWW_MAGIC + b"demo", long_side=512)
        else:
            JwwPreprocessService.validate(JWW_MAGIC + b"demo")
    assert observed == (["busy", "busy"] if render else ["busy"])
    assert _other_process(shared) == "free"
    assert list(shared.iterdir()) == []


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux の共有ディレクトリの flock")
def test_timeout_reports_busy_without_opening_drawing_and_releases_for_retry(shared):
    fd = os.open(shared, os.O_RDONLY | os.O_DIRECTORY)
    try:
        gate.fcntl.flock(fd, gate.fcntl.LOCK_EX | gate.fcntl.LOCK_NB)
        with patch("src.services.jww_preprocess_service._read_jww") as read:
            for operation in (JwwPreprocessService.validate, JwwPreprocessService.render_png):
                with pytest.raises(ServiceUnavailableError, match="しばらく待って") as caught:
                    operation(JWW_MAGIC + b"demo")
                assert caught.value.status_code == 503
                assert caught.value.details["stage"] == "jww_expansion_wait"
            read.assert_not_called()
    finally:
        os.close(fd)
    with patch("src.services.jww_preprocess_service._read_jww", return_value=FakeDrawing()):
        assert JwwPreprocessService.validate(JWW_MAGIC + b"demo")["entity_count"] == 1


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux の共有ディレクトリの flock")
def test_retry_after_other_lock_is_released(monkeypatch, shared):
    fd = os.open(shared, os.O_RDONLY | os.O_DIRECTORY)
    try:
        gate.fcntl.flock(fd, gate.fcntl.LOCK_EX | gate.fcntl.LOCK_NB)
        release = Mock(side_effect=lambda _: gate.fcntl.flock(fd, gate.fcntl.LOCK_UN))
        monkeypatch.setattr(gate, "time", Mock(monotonic=gate.time.monotonic, sleep=release))
        with gate.expansion_slot():
            release.assert_called_once()
            assert _other_process(shared) == "busy"
    finally:
        os.close(fd)
    assert _other_process(shared) == "free"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux の共有ディレクトリの flock")
def test_resource_exhaustion_does_not_start_an_unprotected_expansion(shared):
    with patch.object(gate.os, "open", side_effect=OSError(errno.EMFILE, "fd limit")):
        with pytest.raises(ServiceUnavailableError), gate.expansion_slot():
            pytest.fail("共有場所を開くための資源が無い時は処理を開始しない")
    with gate.expansion_slot():
        assert _other_process(shared) == "busy"


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux の共有ディレクトリの flock")
def test_interrupt_releases_both_locks(shared):
    with pytest.raises(KeyboardInterrupt), gate.expansion_slot():
        raise KeyboardInterrupt
    assert _other_process(shared) == "free"
    with gate.expansion_slot():
        assert _other_process(shared) == "busy"


@pytest.mark.parametrize("mode", ["no_fcntl", "no_read_permission", "unsupported_filesystem"])
def test_process_bound_when_directory_lock_is_unavailable(monkeypatch, shared, mode):
    if mode == "no_fcntl":
        monkeypatch.setattr(gate, "fcntl", None)
    elif mode == "no_read_permission":
        monkeypatch.setattr(gate.os, "open", Mock(side_effect=PermissionError()))
    else:
        if gate.fcntl is None:
            pytest.skip("flock なし")
        monkeypatch.setattr(gate.fcntl, "flock", Mock(side_effect=OSError(errno.EOPNOTSUPP, "unsupported")))
    with gate.expansion_slot():
        with pytest.raises(ServiceUnavailableError), gate.expansion_slot():
            pytest.fail("同じプロセスで二重に展開しない")
    with gate.expansion_slot():
        assert list(shared.iterdir()) == []
