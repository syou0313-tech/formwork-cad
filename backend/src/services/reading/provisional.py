"""図ごとの読みで、決めきれない種類を「仮」で返させる（板 T-P1 の (3)・決定 22・2026-11-30）。

決定 22: 分からない・怪しい値は、AI が一番確からしい値を「仮」で置き（出どころ・理由・候補つき）、読み終えた後に
怪しい所だけを人に確かめる。今までの図ごとの読みの指示は、共通の指示「読めない値・決められない種類は、推測や既定の
値で埋めず、読めないと答えて」と、測る段の「unknown（分からない）: 当てずっぽうで決めない」で、決めきれない形を
種類なし（`kind_unknown`）にしていた。

設定 `READING_PROVISIONAL_KINDS` で選んだ図の種類だけ:
- 共通の知識の 2 つ目の指示を仮の文（`knowledge.PROVISIONAL_INSTRUCTION`）に替える。
- 測る段の `unknown` の行を、一番確からしい種類を選んで `provisional` を true にし、理由と次の候補を `seen` に書く文に替える。
- 答えの形に `provisional`（真偽）を足す。
- 仮と答えた形は、候補（導出）にせず、仮の種類と推奨の寸法つきの確かめ（`kind_provisional`）にする（人が答えるまで
  部材にしない。黄金の図の組の採点では推奨＝仮の値として数える）。

既定は空（前の指示のまま）。入れるかどうかは黄金の図の組で前の指示と比べて決める（板 T-P1 の (5) の決まり）。
"""
from __future__ import annotations

from src.config import settings

# 測って外した書き方（T-P1-prompts.md「(3) の 2」・`6fc089a6`）: 仮の印を「unknown と答えるしか無い形だけ」に絞った
# provisional-2 は、AI が仮の印を 1 度も使わず、unknown（168→12）を「そのほか」と言い切りに回し、誤って言い切った値が
# 2→8 に増えた。仮の印は広く許すと迷いの無い形まで仮にし（provisional-1）、絞ると使われない。
VERSION = "provisional-1"

FIGURE_KINDS = ("section", "detail", "elevation")

# 測る段の unknown の行（前の指示）と、仮を許す時の行。figure_reading の MEASURE_TASK・ELEVATION_MEASURE_TASK にある
PLAIN_UNKNOWN_LINE = "- unknown（分からない）: 上のどれとも決められない物。当てずっぽうで決めない"
PROVISIONAL_UNKNOWN_LINE = (
    "- 決めきれない時も、上の中で一番確からしい種類を kind に選び、provisional を true にして、seen に理由と次の候補を短く書く。"
    "見えた物から確かに言える時だけ provisional を false にする\n"
    "- unknown（分からない）: 図に手がかりが何も無く、一番確からしい種類も挙げられない物だけ"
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
