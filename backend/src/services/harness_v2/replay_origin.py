"""段の記録の AI の答えが、どこから来たか（本物の提供元か・代役か）を辿る。

- 「指定の提供元」: 提供元から受けた答え。ただし同じ出力先の S8-答える相手.json に「代役」があれば代役
  （measure_stage の道は代役でも「指定の提供元」と書く）。
- 「録った答え」: 別の出力の答えの再生。段の記録の「再生元」か S8-答える相手.json の「再生元」を辿り、
  辿った先が本物と分かる時だけ本物とする。辿れなければ断る。
- 凍らせた写し（rerun_source）は「元の答える相手」と「辿った再生元」を持ち、元が「指定の提供元」なら本物。
- 「代役:…」・「答える相手」が無い・それ以外は断る。
"""

import json
from pathlib import Path

from .pipeline_view import stage_fields

PROVIDER, RECORDED, STANDIN_PREFIX = "指定の提供元", "録った答え", "代役:"
MARKER = "S8-答える相手.json"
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


def trace(folder, stage, *, depth=0, seen=None):
    """この段の答えの元をたどり、{"元の答える相手": 「指定の提供元」, "辿った再生元": [...]} を返す。"""
    folder = Path(folder).resolve()
    seen = set(seen or ())
    if depth > MAX_DEPTH or folder in seen:
        raise Untraceable(f"{stage} の答えの再生元が循環しているか深すぎます")
    seen.add(folder)
    marker = marker_of(folder)
    values = stage_origin(folder, stage)
    if values.get("元の答える相手") is not None:
        # 凍らせた写し。元が本物の提供元と記録されている時だけ受ける。
        if values["元の答える相手"] != PROVIDER:
            raise Untraceable(f"{stage} の答えの元が「{values['元の答える相手']}」です")
        return {"元の答える相手": PROVIDER, "辿った再生元": list(values.get("辿った再生元") or [])}
    origin = values.get("答える相手")
    if origin is None:
        raise Untraceable(f"{stage} の記録に答える相手がありません（出どころを確かめられません）")
    if not isinstance(origin, str) or origin.startswith(STANDIN_PREFIX):
        raise Untraceable(f"代役で流した通しです（{stage} の答える相手が「{origin}」）")
    if origin == PROVIDER:
        return {"元の答える相手": PROVIDER, "辿った再生元": []}
    if origin != RECORDED:
        raise Untraceable(f"{stage} の答える相手「{origin}」は本物の AI の答えと確かめられません")
    source = values.get("再生元") or (marker or {}).get("再生元")
    if not source:
        raise Untraceable(f"{stage} は録った答えの再生ですが、再生元が記録されていません")
    if not Path(source).is_dir():
        raise Untraceable(f"{stage} の録った答えの再生元が見つかりません")
    found = trace(source, stage, depth=depth + 1, seen=seen)
    return {**found, "辿った再生元": [str(Path(source).resolve()), *found["辿った再生元"]]}


def check_folder(folder, stages):
    """各段の答えが本物の AI の答えと辿れるか確かめ、{段: 辿った結果} を返す。だめなら Untraceable。"""
    return {stage: trace(folder, stage) for stage in stages}
