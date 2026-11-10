"""検証して公開した依存の組合せが、この環境にもそのまま入っていること。

2026-11-10 の公開反映で、再ビルド時に間接依存の kombu が 5.7.0 へ上がり、固定していた
redis-py 5.0.1 を拒否して処理担当（Celery worker）が起動できなくなった。API からの依頼投入も
同じ理由で失敗した。当時の全体試験は Redis へ接続する経路を一度も通らず、`pip check` も
この不整合を検出しなかった（kombu の redis 要求は追加機能側の宣言のため）。

ここでは次を確かめる。
  1. 入っている kombu が、入っている redis-py を受け付ける（Redis が無くても判定できる）。
  2. Redis に届く環境では、Celery の仲介の接続を実際に開ける（依頼は投入しない）。
  3. constraints.txt に固定した版と、入っている版が一致する（固定を使わずにビルドした環境を検出する）。
  4. requirements.txt からたどれる全パッケージが constraints.txt にある（固定の漏れを検出する）。
"""
from importlib import metadata
from pathlib import Path
import re

import pytest

CONSTRAINTS = Path(__file__).resolve().parents[1] / "constraints.txt"


def _normalized(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _pins() -> dict[str, str]:
    pins = {}
    for line in CONSTRAINTS.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, separator, version = line.partition("==")
        assert separator and version, f"constraints.txt は name==version の行だけにする: {line}"
        pins[_normalized(name)] = version
    return pins


def test_installed_kombu_accepts_installed_redis_client():
    """kombu の Redis 用の接続は、最初に使う時に redis-py の版を検査する。

    合わない組合せでは kombu.exceptions.VersionMismatch になり、処理担当の起動も
    API からの依頼投入もできない。Redis へ接続せずに同じ検査だけを通す。
    """
    from kombu.transport.redis import Channel

    Channel._get_client(Channel.__new__(Channel))


def test_broker_channel_opens_when_redis_is_reachable():
    """Redis に届く環境では、Celery の設定どおりの仲介へ実際に接続する。

    依頼は投入しない（開発機の試験は稼働中の Redis を向くことがあり、投入すると
    稼働中の処理担当が受け取ってしまう）。届かない環境（隔離の全体試験など）では省く。
    """
    import redis as redis_client

    from src.celery_app import celery_app

    try:
        redis_client.Redis.from_url(celery_app.conf.broker_url, socket_connect_timeout=1,
                                    socket_timeout=2).ping()
    except redis_client.RedisError:
        pytest.skip("この環境から Redis に届かない")
    with celery_app.connection_for_write() as connection:
        assert connection.default_channel.client.ping()


def test_installed_versions_match_constraints():
    """固定した全件が、固定した版で入っている。"""
    pins = _pins()
    assert len(pins) >= 100, "constraints.txt は間接依存を含む全件を固定する"
    mismatched, missing = {}, []
    for name, expected in sorted(pins.items()):
        try:
            installed = metadata.version(name)
        except metadata.PackageNotFoundError:
            missing.append(name)
            continue
        if installed != expected:
            mismatched[name] = (expected, installed)
    assert not missing, f"固定したのに入っていない: {missing}"
    assert not mismatched, f"固定した版と違う（固定, 実際）: {mismatched}"


def test_celery_broker_pins_stay_consistent():
    """今回の不整合の当事者は、直接依存として requirements.txt にも固定しておく。"""
    requirements = (CONSTRAINTS.parent / "requirements.txt").read_text(encoding="utf-8")
    direct = dict(re.findall(r"(?m)^(celery\[redis\]|kombu|redis)==([^\s#]+)", requirements))
    assert set(direct) == {"celery[redis]", "kombu", "redis"}
    pins = _pins()
    assert pins["celery"] == direct["celery[redis]"]
    assert pins["kombu"] == direct["kombu"]
    assert pins["redis"] == direct["redis"]


def test_everything_reachable_from_requirements_is_pinned():
    """requirements.txt からたどれる全パッケージ（間接依存を含む）が constraints.txt にある。

    制約ファイルは「書いてある名前の版を縛る」だけで、書いていない名前は拒否しない。
    直接依存を足して constraints を更新し忘れると、その間接依存が再ビルドのたびに浮く。
    """
    from packaging.markers import default_environment
    from packaging.requirements import Requirement

    pins = _pins()
    lines = (CONSTRAINTS.parent / "requirements.txt").read_text(encoding="utf-8").splitlines()
    queue = []
    for line in lines:
        line = line.split("#")[0].strip()
        if line:
            requirement = Requirement(line)
            queue.append((_normalized(requirement.name), frozenset(requirement.extras)))
    seen = set()
    while queue:
        name, extras = queue.pop()
        if (name, extras) in seen:
            continue
        seen.add((name, extras))
        try:
            declared = metadata.requires(name) or []
        except metadata.PackageNotFoundError:
            continue  # 入っていないものは unpinned として下で報告される
        for text in declared:
            requirement = Requirement(text)
            environments = [dict(default_environment(), extra=extra) for extra in (extras or [""])]
            if requirement.marker and not any(requirement.marker.evaluate(e) for e in environments):
                continue
            queue.append((_normalized(requirement.name), frozenset(requirement.extras)))
    unpinned = sorted({name for name, _ in seen} - set(pins))
    assert not unpinned, f"constraints.txt に無い（再ビルドで版が浮く）: {unpinned}"
