"""意匠図の頁の仕分け（板 T-A1 の (1)・2026-11-29 翔さん決定「読む土台を先に」。読むだけ・AI を使わない）。

図面（PDF 1 つ）が意匠図かを頁の図名から推し（`document_kind`）、意匠図の頁を図名で 8 つの種類に分ける
（`architectural_kind`）。頁の行き先の台帳（`page_ledger.py`）が使い、意匠図の頁を構造図の役割（伏図・断面リスト・
詳細図…）の顔で数えないようにする。部材と数量の列は書き換えない。

種類（`KINDS`。順番は図名の照らしの順でもある。「階段詳細図」は詳細図より先、「平面詳細図」は平面図より先）:
| 種類 | 図名の例 | 型枠で使う物 |
|---|---|---|
| stair_detail | 階段A詳細図・外階段詳細図 | 階段の段・踊場・ささら |
| plan_detail | 1階平面詳細図(1) | RC の壁・開口・設備基礎・書架架台基礎 |
| wall_section | 矩計(1)・断面詳細図 | 腰壁・立上り・パラペット・梁のふかし |
| finish_schedule | 仕上表(3) | 普通・打放・化粧打放の区分 |
| interior_elevation | 展開図(2) | 内壁の高さ・開口 |
| elevation | 立面図(1) | 外壁・パラペットの高さ |
| fittings | 外部建具表・2階建具符号図 | 開口の大きさ（控除） |
| other | 平面図・断面図・部分詳細図・特記仕様書・サイン… | 下の「型枠を読まない図名」はそうでない頁 |

図面が意匠図かは、図名の印の数で推す（推奨。利用者が選んで残す所は T-A1 の (1) の後半）: 意匠図の印のある頁が
`MIN_ARCHITECTURAL_PAGES` 以上で、構造図の印のある頁の `ARCHITECTURAL_RATIO` 倍以上の時だけ意匠図。構造図と意匠図が
混ざった図面（小さな建物の 1 冊）は意匠図にしない（今までどおり頁ごとの構造図の仕分け）。
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from typing import Any

KINDS: dict[str, str] = {
    "stair_detail": "階段詳細図",
    "plan_detail": "平面詳細図",
    "wall_section": "矩計図・断面詳細",
    "finish_schedule": "仕上表",
    "interior_elevation": "展開図",
    "elevation": "立面図",
    "fittings": "建具",
    "other": "その他",
}
_KIND_TITLES: tuple[tuple[str, re.Pattern], ...] = (
    ("stair_detail", re.compile(r"階段.*詳細")),
    ("plan_detail", re.compile(r"平面詳細")),
    ("wall_section", re.compile(r"矩計|かなばかり|断面詳細")),
    ("finish_schedule", re.compile(r"仕上げ?表")),
    ("interior_elevation", re.compile(r"展開図")),
    ("elevation", re.compile(r"立面図")),
    ("fittings", re.compile(r"建具")),
)
# 型枠の部材や区分を読まない意匠図の図名（その他の種類のうち、行き先を「読まない頁」に決める物）
NOT_FOR_FORMWORK = re.compile(
    r"表紙|図面リスト|図面目録|特記仕様|仕様書|工事区分|案内図|配置図|求積|面積表|天井伏|天井見上|サイン|法令|日影|"
    r"仮設|耐火|防火区画|避難|排煙|植栽|舗装|家具|什器|透視|パース")
# 図面が意匠図か構造図かの印（図名）。天井伏図は意匠図・それ以外の伏図は構造図
ARCHITECTURAL_MARKS = re.compile(r"建築工事特記|平面詳細|矩計|階段.*詳細|立面図|展開図|建具|仕上げ?表|天井伏|"
                                 r"(?<!伏)平面図|断面詳細|求積|配置図|日影|サイン")
STRUCTURAL_MARKS = re.compile(r"(?<!天井)伏図|軸組図|構造|配筋|柱リスト|梁リスト|大梁|小梁|断面リスト|部材リスト|"
                              r"基礎リスト|壁リスト|スラブリスト|杭")
MIN_ARCHITECTURAL_PAGES = 3
ARCHITECTURAL_RATIO = 3


def _norm(title: Any) -> str:
    return unicodedata.normalize("NFKC", str(title or "")).replace(" ", "").replace("　", "")


def architectural_kind(title: Any) -> str | None:
    """意匠図の頁の図名 → 種類（`KINDS` の鍵）。図名が無ければ None（図名で決められない・人か画像で決める）"""
    text = _norm(title)
    if not text:
        return None
    for kind, pattern in _KIND_TITLES:
        if pattern.search(text):
            return kind
    return "other"


def not_for_formwork(title: Any) -> bool:
    """その他の種類の意匠図のうち、型枠の部材や区分を読まない図名（表紙・特記仕様書・サイン・法令図…）"""
    return bool(NOT_FOR_FORMWORK.search(_norm(title)))


def document_kind(titles: Iterable[Any]) -> dict[str, Any]:
    """図面の全部の頁の図名から、図面が意匠図かを推す。

    {"kind": "architectural" | None, "architectural_pages": 意匠図の印のある頁, "structural_pages": 構造図の印のある頁,
    "reason": 文}。None は「構造図として扱う（今までどおり）」。図名の無い頁は数えない"""
    architectural = structural = 0
    for title in titles:
        text = _norm(title)
        if not text:
            continue
        if STRUCTURAL_MARKS.search(text):
            structural += 1
        elif ARCHITECTURAL_MARKS.search(text):
            architectural += 1
    is_architectural = (architectural >= MIN_ARCHITECTURAL_PAGES
                        and architectural >= ARCHITECTURAL_RATIO * structural)
    reason = (f"図名に意匠図の印のある頁 {architectural}・構造図の印のある頁 {structural}"
              + ("（意匠図と推した）" if is_architectural else "（意匠図と推さない・構造図の仕分けのまま）"))
    return {"kind": "architectural" if is_architectural else None, "architectural_pages": architectural,
            "structural_pages": structural, "reason": reason}
