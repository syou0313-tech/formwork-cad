"""壁の区間への人の答えの置き場（段A の A-2・2026-11-19・計画 `docs/plans/2026-11-19-rules-first-plan.md`）。

答えは案件の設定の保護するキー ``wall_answers`` に持つ。鍵は製品の通りの名前で作る区間（階・壁の通り・両端の通り。
`wall_sections.section_keys` が帯から数え上げる鍵と同じ名前）。書く入口は ``PUT /api/projects/{id}/wall-answers``
だけ（`watch_answers` と同じ守り。画面のあちこちが設定の全体を送り返すので、古い写しで答えが黙って戻らないようにする）。

この模組は DB に触れない。検査（種類・高さの mm の範囲・通りの名前の形）と、計算に渡す形（`WallAnswer`・m）への写しだけ。

決め:
- 両端の通りは名前の順に並べて鍵にする（同じ区間を A→B と B→A の 2 件で持たない）。答えの行には送られたままの順も残す。
- 高さは mm で受け、m で計算に渡す。腰壁は ``koshi_mm``（``koshi_from`` から上へ）、垂壁は ``tare_mm``（壁の上端から下へ）。
  種類に要らない高さを送ったら断る（使われない値が保存されて、画面と計算が食い違うのを防ぐ）。
- 壁の厚さ ``thickness_mm`` は種類によらず任意（2026-11-22 C5）。入れた時は帯の幅・壁リストの厚さより優先する。
  伏図に壁の帯が無い区間（垂壁など・軸組図にだけ描かれた壁）は、厚さの答えがあれば通り芯の上に作る（`wall_answer_sync`）。
- 一部だけの壁（2026-11-23 第 82 回）は、壁の長さ ``length_mm``・どちらの端から ``range_from``（区間の端の通りの名前・
  任意）・その端からの空き ``offset_mm``（任意・既定 0）で答える。長さは端の柱の面から（柱が無い端は通り芯から）測る。
  入れなければ前の形のまま（区間いっぱいの壁）。``range_from`` を省くと、柱の面のある端が 1 つだけの時はその端から測り、
  両端・どちらにも柱の面がある・無い時は計算が聞く（`wall_answer_build._answer_span`）。
- 今の図面の区間の一覧に無い鍵も受ける（取り込み直しで区間が変わっても答えを消さない）。一覧に無い答えは、計算の流れに
  つなぐ段（A-3）で「答えたが今の区間に無い」として件数を残す（黙って捨てない）。
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Mapping

from src.services.wall_answer_build import KINDS, KOSHI_FROM, WallAnswer

SETTING_KEY = "wall_answers"
MAX_SAVED = 2000
MAX_NAME = 40
MAX_REASON = 500
MAX_HEIGHT_MM = 20000.0      # 1 つの階の高さを超える値は打ち間違いとみなす（20m）
MAX_THICKNESS_MM = 3000.0    # 壁の厚さの上限（3m を超える値は打ち間違いとみなす）
MAX_LENGTH_MM = 100000.0     # 一部だけの壁の長さ・端からの空きの上限（100m を超える値は打ち間違いとみなす）
SEP = "|"
STALE_REASON = "壁の答え"

NEEDS = {"full": (), "koshi": ("koshi_mm",), "tare": ("tare_mm",), "koshi_tare": ("koshi_mm", "tare_mm")}


class WallAnswerError(ValueError):
    """答えの形の誤り（API は 422 で返す）"""


def _name(value: Any, what: str) -> str:
    text = str(value if value is not None else "").strip()
    if not text:
        raise WallAnswerError(f"{what}の通りの名前がありません")
    if len(text) > MAX_NAME:
        raise WallAnswerError(f"{what}の通りの名前が長すぎます（{MAX_NAME} 文字まで）")
    if SEP in text or any(ord(c) < 32 for c in text):
        raise WallAnswerError(f"{what}の通りの名前に使えない文字があります")
    return text


def answer_key(floor_id: str, line: str, start: str, end: str) -> str:
    """区間の鍵（階・壁の通り・両端の通り〈名前の順〉）"""
    first, second = sorted((start, end))
    return SEP.join((str(floor_id), line, first, second))


def _height(value: Any, what: str, upper: float = MAX_HEIGHT_MM) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise WallAnswerError(f"{what}を mm の数で入れてください")
    number = float(value)
    if not math.isfinite(number) or number <= 0 or number > upper:
        raise WallAnswerError(f"{what}は 0 より大きく {upper:.0f} mm 以下で入れてください")
    return round(number, 1)


def normalized(item: Mapping[str, Any]) -> tuple[str, dict[str, Any] | None]:
    """送られた 1 件を (鍵, 保存する値) にする。kind が None なら答えを外す（値は None）。形が誤っていれば WallAnswerError"""
    floor_id = str(item.get("floor_id") or "").strip()
    if not floor_id:
        raise WallAnswerError("階がありません")
    line = _name(item.get("line"), "壁")
    start = _name(item.get("start"), "始めの端")
    end = _name(item.get("end"), "終わりの端")
    if start == end:
        raise WallAnswerError("両端の通りが同じです")
    if line in (start, end):
        raise WallAnswerError("壁の通りと端の通りが同じです")
    key = answer_key(floor_id, line, start, end)
    kind = item.get("kind")
    if kind is None:
        return key, None
    if kind not in KINDS:
        raise WallAnswerError("壁の種類は full・koshi・tare・koshi_tare のどれかにしてください")
    labels = {"koshi_mm": "腰壁の高さ", "tare_mm": "垂壁の高さ"}
    value: dict[str, Any] = {"floor_id": floor_id, "line": line, "start": start, "end": end, "kind": kind}
    for field, label in labels.items():
        if field in NEEDS[kind]:
            value[field] = _height(item.get(field), label)
        elif item.get(field) is not None:
            raise WallAnswerError(f"この種類（{kind}）には{label}を入れません")
    koshi_from = item.get("koshi_from")
    if "koshi_mm" in NEEDS[kind]:
        koshi_from = koshi_from or "floor"
        if koshi_from not in KOSHI_FROM:
            raise WallAnswerError("腰壁の測り始めは floor（その階の FL）か bottom（壁の下端）にしてください")
        value["koshi_from"] = koshi_from
    elif koshi_from is not None:
        raise WallAnswerError(f"この種類（{kind}）には腰壁の測り始めを入れません")
    if item.get("thickness_mm") is not None:
        value["thickness_mm"] = _height(item.get("thickness_mm"), "壁の厚さ", MAX_THICKNESS_MM)
    value.update(_part_wall(item, start, end))
    reason = str(item.get("reason") or "").strip()
    if len(reason) > MAX_REASON:
        raise WallAnswerError(f"理由は {MAX_REASON} 文字までにしてください")
    value["reason"] = reason
    return key, value


def _part_wall(item: Mapping[str, Any], start: str, end: str) -> dict[str, Any]:
    """一部だけの壁の答え（長さ・どちらの端から・端からの空き）。長さが無ければ空（端・空きだけは断る）"""
    length, offset, side = item.get("length_mm"), item.get("offset_mm"), item.get("range_from")
    if length is None:
        if offset is not None or side is not None:
            raise WallAnswerError("どちらの端から・端からの空きは、壁の長さと一緒に入れてください")
        return {}
    out: dict[str, Any] = {"length_mm": _height(length, "壁の長さ", MAX_LENGTH_MM)}
    if offset is not None:
        if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not math.isfinite(float(offset)) \
                or not 0 <= float(offset) <= MAX_LENGTH_MM:
            raise WallAnswerError(f"端からの空きは 0 以上 {MAX_LENGTH_MM:.0f} mm 以下の数で入れてください")
        out["offset_mm"] = round(float(offset), 1)
    if side is not None:
        side = str(side).strip()
        if side not in (start, end):
            raise WallAnswerError("どちらの端からは、区間の端の通りの名前で入れてください")
        out["range_from"] = side
    return out


def saved_answers(settings: Mapping[str, Any] | None) -> dict[str, dict[str, Any]]:
    raw = (settings or {}).get(SETTING_KEY)
    return dict(raw) if isinstance(raw, dict) else {}


def _content(entry: Mapping[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in entry.items() if k not in ("by", "at", "start", "end")}


def merged(before: Mapping[str, dict[str, Any]], items: list[Mapping[str, Any]], *, user_id: str,
           now: datetime) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """今の答えに送られた答えを重ねる。戻り値は (新しい答え, 変わった鍵)。答えの中身が同じなら答えた人と時刻も変えない
    （保存し直しだけで要再計算の印を立てない）"""
    saved = dict(before)
    for item in items:
        key, value = normalized(item)
        if value is None:
            saved.pop(key, None)
            continue
        old = saved.get(key)
        # 両端の順は鍵が持つ（名前の順）。送られた順だけが違う保存し直しは変えない
        if old is not None and _content(old) == _content(value):
            continue
        saved[key] = {**value, "by": user_id, "at": now.isoformat()}
    if len(saved) > MAX_SAVED:
        raise WallAnswerError("壁の答えが多すぎます。不要な答えを外してから、やり直してください")
    changed = sorted(key for key in set(before) | set(saved) if before.get(key) != saved.get(key))
    return saved, changed


def answer_thickness_m(entry: Mapping[str, Any]) -> float | None:
    """答えの壁の厚さ（m）。答えていなければ None"""
    value = entry.get("thickness_mm")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or value <= 0:
        return None
    return float(value) / 1000.0


def to_wall_answer(entry: Mapping[str, Any], start_name: str | None = None) -> WallAnswer:
    """保存した答えを計算の形（m）にする（A-3 で `build_section` に渡す）。start_name: 区間（`WallSection`）の start の
    通りの名前（帯から作った区間は帯の順で、答えの送った順と違うことがある）。省くと答えの送った順"""
    koshi, tare = entry.get("koshi_mm"), entry.get("tare_mm")
    length, offset, side = entry.get("length_mm"), entry.get("offset_mm"), entry.get("range_from")
    # どちらの端からは、区間の start の通りの名前と比べて計算に渡す
    first = start_name if start_name is not None else entry.get("start")
    from_end = None if side is None or side not in (entry.get("start"), entry.get("end")) else \
        ("start" if side == first else "end")
    return WallAnswer(kind=entry["kind"],
                      koshi=None if koshi is None else float(koshi) / 1000.0,
                      tare=None if tare is None else float(tare) / 1000.0,
                      koshi_from=entry.get("koshi_from") or "floor",
                      length=None if length is None else float(length) / 1000.0,
                      offset=0.0 if offset is None else float(offset) / 1000.0,
                      from_end=from_end)
