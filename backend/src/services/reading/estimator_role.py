"""AI への指示の役と目的、図の種類ごとに渡す判断表の行（板 T-P1 の (2)・2026-11-30）。

翔さん「プロンプトが弱かったのでは」（2026-11-29）。図ごとの読みの指示は「建築の構造図を読む専門家」で、
積算士の役・型枠を拾う目的・判断表（docs/ESTIMATOR_RULES.md）の判断を渡していなかった。ここで
1 か所に持つ:

- 役と目的の文 `ROLE`（全部の図の種類で同じ）。
- 図の種類ごとに渡す判断表の番号 `RULES_BY_FIGURE`。渡すのは番号・部位・場面・判断・状態だけで、出典の文は
  渡さない（出典は判断表で引く）。行の中身は判断表の写し `estimator_rules.json`（`backend/scripts/export_estimator_rules.py`
  が作る。公開中のコンテナには docs が見えないため）。図の種類に要る行だけを渡す（入力の量を抑える・(4)）。
- 版 `VERSION`。役・番号・行の中身を変えたら版を上げ、試験 `tests/test_estimator_role.py` の指紋を直す
  （上げ忘れは試験で落ちる）。読んだ結果には `stamp(figure_kind)`（版・図の種類・番号・指紋）を残す。

判断表の判断は、AI が「どの線が型枠を拾う相手か」を見分けるための知識として渡す。面積・控除・丸めの計算は
ソフトが行う（共通の知識 `knowledge.py` の共通の指示のまま）。

入れる図の種類は設定 `READING_ESTIMATOR_ROLE_KINDS`（既定は空＝どの種類にも入れない）。2026-11-30 第 200 回に
黄金の図の組（truth-v2・30 図・3,303 値）を前の指示（`0b4231b1`）とこの指示（`0f0008cb`）で同じ図に流した:
正しく 21→20・黙って落とした 1,615→1,664・誤って言い切った 2→7（断面で 2→7・軸組図で黙って 183→223・
詳細図で 9→12）。前の指示どうしの揺れ（同じ図で黙って ±32）を考えても良くなった種類は無い。板の決まり
「悪くなる種類の図には入れない」で既定から外し、入れない時は前の指示（`PLAIN_HEAD`・版 `PLAIN_VERSION`）を送る。
"""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from src.config import settings

VERSION = "estimator-role-1"

ROLE = "あなたは型枠の積算士です。型枠の数量を拾うために、この図を読みます。"

# 役と判断を入れない図の種類に送る、T-P1 の前の指示の頭とその版
PLAIN_HEAD = "あなたは建築の構造図を読む専門家です。"
PLAIN_VERSION = "structural-reader-0"

# どの図にも効く判断（高さの基準・寸法と縮尺・鉄骨を外す・型枠の拾う面）
_COMMON = ("ER-GEN-04", "ER-DRW-05", "ER-DRW-06", "ER-DRW-08")

# 図の種類 → 渡す判断表の番号（_COMMON の後に足す）。figure_reading の PROMPTS の種類と同じ名前
RULES_BY_FIGURE: dict[str, tuple[str, ...]] = {
    # 断面の図: 床・基礎梁の上の腰壁・立上り・パラペット
    "section": ("ER-WAL-01", "ER-DRW-13", "ER-DRW-28", "ER-DRW-29", "ER-DRW-30", "ER-DRW-35"),
    # 詳細図: 断面と同じ切断した面の図。設備基礎の取り合いも描かれる
    "detail": ("ER-WAL-01", "ER-DRW-13", "ER-DRW-28", "ER-DRW-29", "ER-DRW-30", "ER-DRW-34", "ER-DRW-35"),
    # 軸組図: 柱・梁の間の壁と開口
    "elevation": ("ER-WAL-01", "ER-DRW-28", "ER-DRW-29", "ER-DRW-33", "ER-GEN-10", "ER-SRC-20"),
}

_RULES_FILE = Path(__file__).with_name("estimator_rules.json")


@lru_cache(maxsize=1)
def rules() -> dict[str, dict[str, str]]:
    """判断表の写し（番号 → 行）。"""
    data = json.loads(_RULES_FILE.read_text(encoding="utf-8"))
    return {row["id"]: row for row in data["rows"]}


def rule_ids(figure_kind: str) -> tuple[str, ...]:
    if figure_kind not in RULES_BY_FIGURE:
        raise ValueError(f"知らない図の種類: {figure_kind}")
    return (*_COMMON, *RULES_BY_FIGURE[figure_kind])


def prompt_head() -> str:
    """指示の頭（役と目的）。"""
    return ROLE


def enabled_kinds() -> frozenset[str]:
    """役と判断表の行を入れる図の種類（設定 READING_ESTIMATOR_ROLE_KINDS。空＝入れない・all＝全部）。"""
    raw = (settings.READING_ESTIMATOR_ROLE_KINDS or "").strip()
    if not raw:
        return frozenset()
    if raw == "all":
        return frozenset(RULES_BY_FIGURE)
    kinds = frozenset(part.strip() for part in raw.split(",") if part.strip())
    unknown = kinds - set(RULES_BY_FIGURE)
    if unknown:
        raise ValueError(f"READING_ESTIMATOR_ROLE_KINDS に知らない図の種類: {sorted(unknown)}")
    return kinds


def applies(figure_kind: str) -> bool:
    rule_ids(figure_kind)   # 知らない種類は断る
    return figure_kind in enabled_kinds()


def head(figure_kind: str) -> str:
    """この図の種類に送る指示の頭（入れない種類は前の指示の頭）。"""
    return ROLE if applies(figure_kind) else PLAIN_HEAD


def system_block(figure_kind: str) -> str:
    """この図の種類に送る判断表の節（入れない種類は空）。"""
    return prompt_block(figure_kind) if applies(figure_kind) else ""


def sent_version(figure_kind: str) -> str:
    """この図の種類に実際に送る指示の版。"""
    return VERSION if applies(figure_kind) else PLAIN_VERSION


def sent_versions() -> dict[str, str]:
    """図の種類ごとの、実際に送る指示の版（頁の記録に残す）。"""
    return {kind: sent_version(kind) for kind in sorted(RULES_BY_FIGURE)}


def prompt_block(figure_kind: str) -> str:
    """指示の末尾に足す、この図の種類で使う判断表の行。"""
    table = rules()
    lines = [
        "",
        f"## 積算士の判断（判断表の番号・版 {VERSION}）",
        "型枠をどこから・何を拾うかの判断です。どの形が型枠を拾う相手かを見分けるのに使ってください。"
        "答える範囲と形は上の指示に従い、面積・控除・丸めの計算はしないでください（ソフトが行います）。",
    ]
    for rule_id in rule_ids(figure_kind):
        row = table[rule_id]
        lines.append(f"- [{rule_id}] {row['part']}・{row['scene']}（{row['status']}）: {row['judgement']}")
    return "\n".join(lines)


def fingerprint(figure_kind: str) -> str:
    payload = json.dumps({"version": VERSION, "head": prompt_head(), "block": prompt_block(figure_kind)},
                         ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def stamp(figure_kind: str) -> dict[str, Any]:
    """読んだ結果に残す版（実際に送った側が付ける）。入れない種類は前の指示の版で、番号と指紋は空。"""
    if not applies(figure_kind):
        return {"version": PLAIN_VERSION, "figure_kind": figure_kind, "rules": [], "sha256": None}
    return {"version": VERSION, "figure_kind": figure_kind, "rules": list(rule_ids(figure_kind)),
            "sha256": fingerprint(figure_kind)}
