"""図ごとの読みで、決めきれない種類を「仮」で返させる（板 T-P1 の (3)・決定 22・2026-11-30）。

決定 22: 分からない・怪しい値は、AI が一番確からしい値を「仮」で置き（出どころ・理由・候補つき）、読み終えた後に
怪しい所だけを人に確かめる。今までの図ごとの読みの指示は、共通の指示「読めない値・決められない種類は、推測や既定の
値で埋めず、読めないと答えて」と、測る段の「unknown（分からない）: 当てずっぽうで決めない」で、決めきれない形を
種類なし（`kind_unknown`）にしていた。

設定 `READING_PROVISIONAL_KINDS` で選んだ図の種類だけ:
- 共通の知識の 2 つ目の指示を仮の文（`knowledge.PROVISIONAL_INSTRUCTION`）に替える。
- 測る段の `unknown` の行の後に、unknown と答えるしか無い形だけ一番確からしい種類を選んで `provisional` を true にし、
  理由と次の候補を `seen` に書く行を足す（いつもどおり種類を決めた形は false・provisional-2）。
- 答えの形に `provisional`（真偽）を足す。
- 仮と答えた形は、候補（導出）にせず、仮の種類と推奨の寸法つきの確かめ（`kind_provisional`）にする（人が答えるまで
  部材にしない。黄金の図の組の採点では推奨＝仮の値として数える）。

既定は空（前の指示のまま）。入れるかどうかは黄金の図の組で前の指示と比べて決める（板 T-P1 の (5) の決まり）。
"""
from __future__ import annotations

from src.config import settings

# provisional-1（`ae8e3c5a`）は「決めきれない時も一番確からしい種類を選び、確かに言える時だけ false」で、AI が線の
# 裏付けのある形まで仮にし、黄金の図の組の正しく読めた数が 21→7 に下がった（T-P1-prompts.md「(3) の 1」）。
# provisional-2 は仮の印を「unknown と答えるしか無かった形だけ」に絞る（前の unknown の行は残し、その後に 1 行足す）。
VERSION = "provisional-2"

FIGURE_KINDS = ("section", "detail", "elevation")

# 測る段の unknown の行（前の指示）と、仮を許す時の行。figure_reading の MEASURE_TASK・ELEVATION_MEASURE_TASK にある
PLAIN_UNKNOWN_LINE = "- unknown（分からない）: 上のどれとも決められない物。当てずっぽうで決めない"
PROVISIONAL_UNKNOWN_LINE = (
    PLAIN_UNKNOWN_LINE + "\n"
    "- provisional: いつもどおり上の種類を決めた形は、少し迷いがあっても false。unknown と答えるしか無い形だけ、"
    "unknown の代わりに一番確からしい種類を kind に選んで true にし、seen に理由と次の候補を短く書く"
)


def enabled_kinds() -> frozenset[str]:
    """仮を許す図の種類（設定 READING_PROVISIONAL_KINDS。空＝許さない・all＝全部）。"""
    raw = (settings.READING_PROVISIONAL_KINDS or "").strip()
    if not raw:
        return frozenset()
    if raw == "all":
        return frozenset(FIGURE_KINDS)
    kinds = frozenset(part.strip() for part in raw.split(",") if part.strip())
    unknown = kinds - set(FIGURE_KINDS)
    if unknown:
        raise ValueError(f"READING_PROVISIONAL_KINDS に知らない図の種類: {sorted(unknown)}")
    return kinds


def applies(figure_kind: str) -> bool:
    if figure_kind not in FIGURE_KINDS:
        raise ValueError(f"知らない図の種類: {figure_kind}")
    return figure_kind in enabled_kinds()


def measure_task(task: str, figure_kind: str) -> str:
    """測る段の指示（仮を許す種類だけ unknown の行を替える）。"""
    if not applies(figure_kind):
        return task
    if PLAIN_UNKNOWN_LINE not in task:
        raise ValueError("測る段の指示に unknown の行が無い")
    return task.replace(PLAIN_UNKNOWN_LINE, PROVISIONAL_UNKNOWN_LINE, 1)


def stamp(figure_kind: str) -> dict[str, str | bool | None]:
    """読んだ結果に残す版（仮を許したか）。"""
    on = applies(figure_kind)
    return {"version": VERSION if on else None, "figure_kind": figure_kind, "enabled": on}
