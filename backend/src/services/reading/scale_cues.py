"""図ごとの読みで、縮尺の手がかりを AI に候補として返させ、コードが照合して縮尺を決める（板 T-P1 の (3)・決定 22・2026-11-30）。

今までの図ごとの読みの指示は「縮尺の計算はしません（こちらで行います）」で、縮尺はコードが通り芯の記号の間の寸法の文字
（`sections.figure_scale`）からだけ決めていた。黄金の図の組では、読んだ図 32 のうち 28 で縮尺が決まらず、形を測っても
寸法を出せない（`scale_unknown`・値の無い確かめ）。

設定 `READING_SCALE_CUES` で選んだ図の種類で、図の中から縮尺が決まらない時だけ:
- 挙げる段（enumerate）の指示に、縮尺の手がかりを挙げる文を足し、答えの形に `scale_cues` を足す。
  手がかりは 2 種類: 縮尺の文字（`scale_note`・「1/50」「S=1:30」）と、寸法の文字とその寸法線の両端の画素（`dimension`）。
- AI は手がかりを挙げるだけで、縮尺を決めるのはこのモジュールの照合（`decide`）:
  - 縮尺の文字の値（頁が図面の紙の大きさのままとみた 1/N）に、寸法の手がかりの半分以上が 3% の中で合う → 確定。
  - それ以外で手がかりがある → 仮の縮尺（寸法は推奨にとどめ、候補にせず `scale_from_cue` の確かめにする）。
    寸法の手がかりが互いにそろえばその中ほど、そろわなければ縮尺の文字の値。どちらも無ければ決めない。
- 読んだ結果に、手がかり・照合・決め方（`scale_basis` が `ai_scale_cues`）を残す（黙って捨てない）。

既定は空（前の指示のまま）。2026-11-30 に黄金の図の組で測り（`d21754c2`・T-P1-prompts.md「(3) の 3」）、挙げる形が 469→406 に
減って黙って落とした値が 1,615→1,642 に、仮で違った推奨が 49→174 に増えたので、入れていない。
"""
from __future__ import annotations

import re
import statistics
import unicodedata
from typing import Any

from src.config import settings

VERSION = "scale-cues-1"

FIGURE_KINDS = ("section", "detail", "elevation")
PT_MM = 25.4 / 72                   # 頁の 1pt の紙の上の mm
AGREEMENT = 0.03                    # 縮尺がそろうとみる差（sections.SCALE_AGREEMENT と同じ）
MM_PER_PT_RANGE = (0.3, 200.0)      # sections.MM_PER_PT_RANGE と同じ（1/1〜1/500 程度）
MIN_DIMENSION_MM = 100              # これより小さい寸法の文字は、画素の誤差が大きいので手がかりにしない
MIN_DIMENSION_PX = 24               # 寸法線の長さがこれ未満の画素なら手がかりにしない
MAX_CUES = 8                        # 1 つの切り出しで受け取る手がかりの上限

TASK_NOTE = """
あわせて、縮尺の手がかりを scale_cues に挙げます（縮尺を決めるのはこちらで、手がかりどうしを照らして行います）。
- scale_note: 図の題や表題欄にある縮尺の文字（「1/50」「S=1:30」など）。text に図面のまま書き、x0・y0・x1・y1 は 0 にします。
- dimension: 寸法の文字（mm の数字。「1,200」など）と、その数字が測っている寸法線の両端（矢印・黒丸・斜線が止まる所）の画素。
  text に数字を図面のまま書き、x0・y0 を一方の端、x1・y1 をもう一方の端にします。横の寸法線は y0 と y1、縦は x0 と x1 を同じにします。
両端がはっきり見える寸法線を、長い物から多くて 5 つまで挙げます。手がかりが無ければ空にします。"""

CUE_SCHEMA = {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
    "kind": {"type": "STRING", "enum": ["scale_note", "dimension"]}, "text": {"type": "STRING"},
    "x0": {"type": "INTEGER"}, "y0": {"type": "INTEGER"}, "x1": {"type": "INTEGER"}, "y1": {"type": "INTEGER"}},
    "required": ["kind", "text", "x0", "y0", "x1", "y1"]}}

_NOTE = re.compile(r"(?<!\d)1\s*[/:]\s*(\d{1,4})(?!\d)")
_NUMBER = re.compile(r"(\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?:mm)?")


def enabled_kinds() -> frozenset[str]:
    """縮尺の手がかりを聞く図の種類（設定 READING_SCALE_CUES。空＝聞かない・all＝全部）。"""
    raw = (settings.READING_SCALE_CUES or "").strip()
    if not raw:
        return frozenset()
    if raw == "all":
        return frozenset(FIGURE_KINDS)
    kinds = frozenset(part.strip() for part in raw.split(",") if part.strip())
    unknown = kinds - set(FIGURE_KINDS)
    if unknown:
        raise ValueError(f"READING_SCALE_CUES に知らない図の種類: {sorted(unknown)}")
    return kinds


def applies(figure_kind: str) -> bool:
    if figure_kind not in FIGURE_KINDS:
        raise ValueError(f"知らない図の種類: {figure_kind}")
    return figure_kind in enabled_kinds()


def enumerate_task(task: str) -> str:
    return task + TASK_NOTE


def enumerate_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """挙げる段の答えの形に scale_cues を足した物（元の形は変えない）"""
    properties = {**schema["properties"], "scale_cues": CUE_SCHEMA}
    return {**schema, "properties": properties, "required": [*schema["required"], "scale_cues"]}


def note_mm_per_pt(text: Any) -> float | None:
    """縮尺の文字（1/N・1:N）→ 頁が紙の大きさのままとみた mm/pt。値が 1 つに決まらなければ None"""
    found = {int(n) for n in _NOTE.findall(unicodedata.normalize("NFKC", str(text or "")).replace(" ", ""))}
    found.discard(0)
    if len(found) != 1:
        return None
    value = found.pop() * PT_MM
    return round(value, 4) if MM_PER_PT_RANGE[0] <= value <= MM_PER_PT_RANGE[1] else None


def dimension_mm(text: Any) -> int | None:
    """寸法の文字（「1,200」「1200」「1200mm」）→ mm。数字 1 つだけの文字でなければ None"""
    raw = unicodedata.normalize("NFKC", str(text or "")).replace(" ", "")
    match = _NUMBER.fullmatch(raw)
    if not match:
        return None
    value = int(match.group(1).replace(",", ""))
    return value if value >= MIN_DIMENSION_MM else None


def parse(cues: Any, render_scale: float, grid: str | None) -> list[dict[str, Any]]:
    """1 つの切り出しの手がかり → 照合に使う形（使えない物は理由つきで残す）。render_scale は 1pt あたりの画素"""
    out: list[dict[str, Any]] = []
    if not isinstance(cues, list) or not render_scale or render_scale <= 0:
        return out
    for cue in cues[:MAX_CUES]:
        if not isinstance(cue, dict):
            continue
        kind, text = cue.get("kind"), str(cue.get("text") or "")
        item: dict[str, Any] = {"grid": grid, "kind": kind, "text": text}
        if kind == "scale_note":
            value = note_mm_per_pt(text)
            if value:
                item["mm_per_pt"] = value
            else:
                item["unused"] = "縮尺の文字から値が 1 つに決まらない"
        elif kind == "dimension":
            try:
                x0, y0, x1, y1 = (float(cue[k]) for k in ("x0", "y0", "x1", "y1"))
            except (KeyError, TypeError, ValueError):
                item["unused"] = "寸法線の両端の画素が無い"
                out.append(item)
                continue
            length_px = ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5
            mm = dimension_mm(text)
            item.update(pixel_ends=(x0, y0, x1, y1), length_px=round(length_px, 1))
            if mm is None:
                item["unused"] = f"寸法の文字が {MIN_DIMENSION_MM}mm 以上の数字 1 つでない"
            elif length_px < MIN_DIMENSION_PX:
                item["unused"] = f"寸法線が {MIN_DIMENSION_PX} 画素より短い"
            else:
                value = mm / (length_px / render_scale)
                if MM_PER_PT_RANGE[0] <= value <= MM_PER_PT_RANGE[1]:
                    item.update(mm=mm, mm_per_pt=round(value, 4))
                else:
                    item["unused"] = "寸法の文字と寸法線の長さから出る縮尺が範囲の外"
        else:
            item["unused"] = "知らない種類の手がかり"
        out.append(item)
    return out


def _near(a: float, b: float) -> bool:
    return abs(a - b) <= AGREEMENT * b


def decide(cues: list[dict[str, Any]]) -> dict[str, Any]:
    """手がかり（parse の結果を図の全部の切り出しで合わせた物）→ {"mm_per_page_point", "confirmed", "reason"}"""
    notes = sorted({c["mm_per_pt"] for c in cues if c.get("kind") == "scale_note" and c.get("mm_per_pt")})
    dims = [c["mm_per_pt"] for c in cues if c.get("kind") == "dimension" and c.get("mm_per_pt")]
    note = notes[0] if len(notes) == 1 else None
    out: dict[str, Any] = {"version": VERSION, "notes": notes, "dimensions": len(dims)}
    if len(notes) > 1:
        out["note_conflict"] = "縮尺の文字が 2 つ以上の値で食い違う（縮尺の文字は使わない）"
    if note and dims:
        matching = [d for d in dims if _near(d, note)]
        if matching and len(matching) * 2 >= len(dims):
            return {**out, "mm_per_page_point": note, "confirmed": True,
                    "reason": f"縮尺の文字に寸法の手がかり {len(matching)}／{len(dims)} が 3% の中で合う"}
    if dims:
        middle = statistics.median(dims)
        agreeing = [d for d in dims if _near(d, middle)]
        if len(agreeing) * 2 > len(dims) or len(dims) == 1:
            return {**out, "mm_per_page_point": round(statistics.median(agreeing), 4), "confirmed": False,
                    "reason": f"寸法の手がかり {len(agreeing)}／{len(dims)} の中ほど（仮・縮尺の文字と照らせない）"}
    if note:
        return {**out, "mm_per_page_point": note, "confirmed": False,
                "reason": "縮尺の文字だけ（仮・頁が紙の大きさのままか寸法と照らせない）"}
    return {**out, "mm_per_page_point": None, "confirmed": False,
            "reason": "使える手がかりが無い" if not dims else "寸法の手がかりがそろわない"}


def stamp(figure_kind: str, asked: bool) -> dict[str, Any]:
    """読んだ結果に残す版（手がかりを聞いたか）"""
    return {"version": VERSION if asked else None, "figure_kind": figure_kind, "asked": asked}
