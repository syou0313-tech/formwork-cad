"""段の記録の AI の答えが、どこから来たか（本物の提供元か・代役か）を辿る。

- 「指定の提供元」: 提供元から受けた答え。ただし同じ出力先の S8-答える相手.json に「代役」があれば代役
  （measure_stage の道は代役でも「指定の提供元」と書く）。
- 「録った答え」: 別の出力の答えの再生。段の記録の「再生元」か S8-答える相手.json の「再生元」を辿り、
  辿った先が本物と分かる時だけ本物とする。辿れなければ断る。
- 凍らせた写し（rerun_source）は識別の記録（旧形式は「-再生の答え」の名前）を持ち、実際の答える相手と
  「元の答える相手」「辿った再生元」を確かめる。通常の出力に同じ欄があっても、再生元を辿る手順を飛ばさない。
- 「代役:…」・「答える相手」が無い・それ以外は断る。
"""

import json
from pathlib import Path

from .pipeline_view import stage_fields

PROVIDER, RECORDED, STANDIN_PREFIX = "指定の提供元", "録った答え", "代役:"
MARKER = "S8-答える相手.json"
FROZEN_MARKER = "再生元の写し.json"
FROZEN_FORMAT = "読取v2の凍結した再生元"
MAX_DEPTH = 8


class Untraceable(ValueError):
    """本物の AI の答えと確かめられない。理由を持つ。"""


def marker_of(folder):
    """出力先の S8-答える相手.json（無ければ None）。壊れていれば Untraceable。"""
    path = Path(folder) / MARKER
    if not path.is_file():
        return None
    try:
        bound = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Untraceable(f"{MARKER} を読めません") from error
    if not isinstance(bound, dict):
        raise Untraceable(f"{MARKER} の形が違います")
    if "代役" in bound:
        raise Untraceable(f"代役で流した通しです（{MARKER} の答える相手が代役）")
    return bound


def stage_origin(folder, stage):
    """段の記録の出どころの欄（答える相手・再生元・元の答える相手・辿った再生元）。"""
    path = Path(folder) / f"{stage}.json"
    if not path.is_file():
        raise Untraceable(f"{stage} の記録がありません")
    try:
        return dict(stage_fields(path, set(), {"答える相手", "再生元", "元の答える相手", "辿った再生元"}))
    except (OSError, ValueError) as error:
        raise Untraceable(f"{stage} の記録を読めません") from error


def is_frozen_copy(folder):
    """新しい写しは識別の記録を持つ。識別の記録がない旧形式は標準の保存先名に限る。"""
    path = Path(folder) / FROZEN_MARKER
    if not path.exists() and not path.is_symlink():
        return Path(folder).name.endswith("-再生の答え")
    if path.is_symlink() or not path.is_file():
        raise Untraceable(f"{FROZEN_MARKER} の形が違います")
    try:
        frozen = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Untraceable(f"{FROZEN_MARKER} を読めません") from error
    if (not isinstance(frozen, dict) or frozen.get("記録の種類") != FROZEN_FORMAT
            or type(frozen.get("版")) is not int or frozen["版"] != 1):
        raise Untraceable(f"{FROZEN_MARKER} の形が違います")
    return True


def trace(folder, stage, *, depth=0, seen=None):
    """この段の答えの元をたどり、{"元の答える相手": 「指定の提供元」, "辿った再生元": [...]} を返す。"""
    folder = Path(folder).resolve()
    seen = set(seen or ())
    if depth > MAX_DEPTH or folder in seen:
        raise Untraceable(f"{stage} の答えの再生元が循環しているか深すぎます")
    seen.add(folder)
    marker = marker_of(folder)
    values = stage_origin(folder, stage)
    origin = values.get("答える相手")
    if origin is None:
        raise Untraceable(f"{stage} の記録に答える相手がありません（出どころを確かめられません）")
    if not isinstance(origin, str) or origin.startswith(STANDIN_PREFIX):
        raise Untraceable(f"代役で流した通しです（{stage} の答える相手が「{origin}」）")
    if origin not in (PROVIDER, RECORDED):
        raise Untraceable(f"{stage} の答える相手「{origin}」は本物の AI の答えと確かめられません")
    original = values.get("元の答える相手")
    if original is not None and original != PROVIDER:
        raise Untraceable(f"{stage} の答えの元が「{original}」です")
    if (original is not None and is_frozen_copy(folder)
            and "再生元" not in values and "再生元" not in (marker or {})):
        # 凍らせた写しだけが持つ由来を使う。通常の出力の同名の欄は近道にしない。
        sources = values.get("辿った再生元")
        if (not isinstance(sources, list) or any(not isinstance(p, str) or not p for p in sources)
                or (origin == RECORDED and not sources)):
            raise Untraceable(f"{stage} の辿った再生元の形が違います")
        return {"元の答える相手": PROVIDER, "辿った再生元": list(sources)}
    if origin == PROVIDER:
        return {"元の答える相手": PROVIDER, "辿った再生元": []}
    source = values.get("再生元") or (marker or {}).get("再生元")
    if not source:
        raise Untraceable(f"{stage} は録った答えの再生ですが、再生元が記録されていません")
    if not isinstance(source, str):
        raise Untraceable(f"{stage} の再生元の形が違います")
    if not Path(source).is_dir():
        raise Untraceable(f"{stage} の録った答えの再生元が見つかりません")
    found = trace(source, stage, depth=depth + 1, seen=seen)
    return {**found, "辿った再生元": [str(Path(source).resolve()), *found["辿った再生元"]]}


def check_folder(folder, stages):
    """各段の答えが本物の AI の答えと辿れるか確かめ、{段: 辿った結果} を返す。だめなら Untraceable。"""
    return {stage: trace(folder, stage) for stage in stages}
