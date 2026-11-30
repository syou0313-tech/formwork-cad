"""図ごとの読みで、切り出しが型枠の積算に関係するかを AI に理由つきで返させ、関係しない物は測らない（板 T-P1 の (3)・2026-11-30）。

今までの図ごとの読みは、頁の役割と図の題（`reading/figures.py`・頁の台帳）で読む図を選び、選んだ図は全部の通りを
挙げる段と測る段の 2 回 AI に送っていた。図の題で読む種類になっても、躯体の描かれていない切り出し（設備・外構・金物・
仕上げ・鉄骨だけの図や、通りの切り出しの余白）がある。

設定 `READING_RELEVANCE` で選んだ図の種類だけ:
- 挙げる段（enumerate）の指示に、切り出しに型枠を組むコンクリートの躯体が描かれているかを `formwork_relevant`（真偽）と
  `relevance_reason`（理由 1 文）で返させる文を足す。迷う時は関係する（true）とさせる。
- 関係しない（false）と答えた切り出しは、測る段を送らない（費用を減らす）。通りの記録に `status: "not_relevant"` と理由、
  図の結果の `relevance.skipped` に通りと枠と理由を残す（黙って捨てない）。挙げた形があっても測らない。
- 答えに欄が無い（古い読取担当・形の違う答え）時は、関係するとみて前と同じに測る。

既定は空（前の指示のまま）。2026-11-30 に黄金の図の組で測り（`9fade38a`・T-P1-prompts.md「(3) の 4」）、外した切り出し 4 つの
理由は確かめた 3 つとも合っていた（鉄骨の手摺と階段・家具と鋼製床）が、正しく読めた値が 21→10、黙って落とした値が 1,615→1,700 に
なったので入れていない。既定に入れる時は、外した切り出しの数を取込の記録（`watches/import_discards.py`）に足すこと
（計画の追記 9「黙って捨てない」）。黄金の図の組の採点では、外した切り出しの値は「黙って落とした」に数える（正解のある図は
どれも型枠に関係するので、外したら読み落とし）。
"""
from __future__ import annotations

from typing import Any

from src.config import settings

VERSION = "relevance-1"

FIGURE_KINDS = ("section", "detail", "elevation")
MAX_REASON_CHARS = 200

TASK_NOTE = """
あわせて、この切り出しに、型枠を組むコンクリートの躯体（基礎・柱・梁・床・壁・腰壁・立上り・パラペット・階段など）が
描かれているかを formwork_relevant に返し、relevance_reason にその理由を 1 文で書きます。
設備・外構・金物・仕上げ・鉄骨だけで、コンクリートの躯体が描かれていない時だけ false にします。迷う時は true にします。"""

SCHEMA_PROPERTIES = {"formwork_relevant": {"type": "BOOLEAN"}, "relevance_reason": {"type": "STRING"}}


def enabled_kinds() -> frozenset[str]:
    """関係するかを聞く図の種類（設定 READING_RELEVANCE。空＝聞かない・all＝全部）。"""
    raw = (settings.READING_RELEVANCE or "").strip()
    if not raw:
        return frozenset()
    if raw == "all":
        return frozenset(FIGURE_KINDS)
    kinds = frozenset(part.strip() for part in raw.split(",") if part.strip())
    unknown = kinds - set(FIGURE_KINDS)
    if unknown:
        raise ValueError(f"READING_RELEVANCE に知らない図の種類: {sorted(unknown)}")
    return kinds


def applies(figure_kind: str) -> bool:
    if figure_kind not in FIGURE_KINDS:
        raise ValueError(f"知らない図の種類: {figure_kind}")
    return figure_kind in enabled_kinds()


def enumerate_task(task: str) -> str:
    return task + TASK_NOTE


def enumerate_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """挙げる段の答えの形に 2 つの欄を足した物（元の形は変えない）"""
    return {**schema, "properties": {**schema["properties"], **SCHEMA_PROPERTIES},
            "required": [*schema["required"], *SCHEMA_PROPERTIES]}


def verdict(answer: Any) -> tuple[bool, str | None]:
    """挙げる段の答え → (関係するか, 理由)。欄が無い・真偽でない時は関係するとみる（前と同じに測る）"""
    if not isinstance(answer, dict) or answer.get("formwork_relevant") is not False:
        return True, None
    reason = str(answer.get("relevance_reason") or "").strip()[:MAX_REASON_CHARS]
    return False, reason or "理由の記載なし"


def stamp(figure_kind: str, asked: bool) -> dict[str, Any]:
    """読んだ結果に残す版（関係するかを聞いたか）と、外した切り出しの置き場"""
    return {"version": VERSION if asked else None, "figure_kind": figure_kind, "asked": asked, "skipped": []}
