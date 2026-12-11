"""scripts/local-cad の起動（ビルドのネットワーク指定）を、偽の docker で確かめる。

ビルド中の名前解決に失敗するパソコンでは LOCAL_CAD_BUILD_NETWORK=host を付けて起動する。
指定した時だけビルドにホストのネットワークを使い、起動（up）には使わない。
ほかの値は docker を呼ぶ前に止める。
"""

import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
LAUNCHER = REPO_ROOT / "scripts" / "local-cad"

# backend だけをマウントしたコンテナの中（AGENTS.md の docker compose exec backend pytest）には起動スクリプトが無い
pytestmark = pytest.mark.skipif(not LAUNCHER.exists(), reason="scripts/local-cad が無い（backend だけの環境）")

FAKE_DOCKER = """#!/usr/bin/env bash
# 呼ばれた引数を 1 行に残し、-f で渡された一時ファイルの中身も残す
log="$FAKE_DOCKER_LOG"
printf 'CALL' >> "$log"
for a in "$@"; do printf ' %s' "$a" >> "$log"; done
printf '\\n' >> "$log"
prev=
for a in "$@"; do
    if [[ "$prev" == -f && "$a" == /* && -f "$a" ]]; then
        printf 'FILE %s\\n' "$a" >> "$log"
        sed 's/^/| /' "$a" >> "$log"
    fi
    prev=$a
done
exit 0
"""

pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="bash が無い")


def _run(tmp_path: Path, network: str | None) -> tuple[subprocess.CompletedProcess, str]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    docker.write_text(FAKE_DOCKER, encoding="utf-8")
    docker.chmod(docker.stat().st_mode | stat.S_IXUSR)
    state = tmp_path / "state"
    (state / "formwork-cad-local").mkdir(parents=True)
    # 設定ファイルが既にある状態から始める（鍵の生成は対象外）
    (state / "formwork-cad-local" / "local.env").write_text("POSTGRES_PASSWORD=x\n", encoding="utf-8")
    log = tmp_path / "docker.log"
    log.touch()
    env = {
        "PATH": f"{bin_dir}:{os.environ.get('PATH', '/usr/bin:/bin')}",
        "HOME": str(tmp_path),
        "XDG_STATE_HOME": str(state),
        "FAKE_DOCKER_LOG": str(log),
        "TMPDIR": str(tmp_path),
    }
    if network is not None:
        env["LOCAL_CAD_BUILD_NETWORK"] = network
    result = subprocess.run(
        ["bash", str(LAUNCHER), "start"], env=env, capture_output=True, text=True, timeout=60
    )
    return result, log.read_text(encoding="utf-8")


def _calls(log: str) -> list[str]:
    return [line for line in log.splitlines() if line.startswith("CALL ")]


def test_host_network_is_used_only_for_the_build(tmp_path: Path) -> None:
    result, log = _run(tmp_path, "host")
    assert result.returncode == 0, result.stderr
    calls = _calls(log)
    build = [c for c in calls if " build backend frontend" in c]
    up = [c for c in calls if " up -d " in c]
    assert len(build) == 1 and len(up) == 1
    # ビルドには 3 つ目の -f（一時ファイル）が付き、中身は両サービスの network: host
    assert build[0].count(" -f ") == 3
    assert "network: host" in log
    file_lines = [line for line in log.splitlines() if line.startswith("FILE ")]
    assert len(file_lines) == 1
    body = log.split(file_lines[0], 1)[1]
    assert "|   backend:" in body and "|   frontend:" in body
    assert body.count("network: host") == 2
    # 起動には付けない（ビルド済みのイメージを使う）
    assert up[0].count(" -f ") == 2 and "--no-build" in up[0]
    # 一時ファイルは終わった後に残らない
    tmp_file = Path(file_lines[0].split(" ", 1)[1])
    assert not tmp_file.exists()


def test_without_the_setting_the_build_is_unchanged(tmp_path: Path) -> None:
    result, log = _run(tmp_path, None)
    assert result.returncode == 0, result.stderr
    build = [c for c in _calls(log) if " build backend frontend" in c]
    assert len(build) == 1 and build[0].count(" -f ") == 2
    assert "network: host" not in log


@pytest.mark.parametrize("value", ["bridge", "none", "HOST", "host;id"])
def test_other_values_stop_before_calling_docker(tmp_path: Path, value: str) -> None:
    result, log = _run(tmp_path, value)
    assert result.returncode == 2
    assert "host だけ" in result.stderr
    assert _calls(log) == []
