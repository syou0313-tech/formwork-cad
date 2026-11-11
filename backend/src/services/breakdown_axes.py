"""内訳書の「軸」定義（2026-08-03 段階3-1 / 3-2）

## このモジュールが持つ責務

内訳書の行をどう割るか（**行の軸**）と、単価をどのキーで引くか（**単価キーの軸**）を
1か所に集める。集計する側（estimation_service）と出力する側
（internal_breakdown_export_service）が別々に軸を持つと、
「画面には階別で出るが Excel は全階合算」のような食い違いが必ず起きる。

## 実装済みの軸（この順に連結される）

- 単価キー: `CORE:{型枠種別}:{部位区分}:{部位グループ}:{支保工の階高区分}`
  末尾の階高区分は 2026-08-03 段階3-2 で追加。階高が未入力の階は
  **区分を推測せず** `None` のままにする＝キーは1つ手前で打ち切られ、
  部位別キー → 旧キーへ落ちる（登録済みの単価は無効にならない）。
  落ちたことと「階高未設定」は内訳書の備考・画面バッジ・冒頭サマリに出す。
- 行の軸: 階 × 部位グループ × 型枠区分 × 階高区分

## 軸を後から足す手順（段階3-3 / 3-5 はここを読むこと）

キーは **文字列連結で散らさない**。足す場所は次の3つだけ:

1. **単価キーに軸を足す**（例: 支保工の階高区分）
   - `CORE_PRICE_AXES` の **末尾に** 軸名を足す
   - `axes_for_member()` にその軸の値の作り方を足す
   - これだけで `core_item_key()` が新キーを組み、`core_item_key_candidates()` が
     「新キー → 1つ落とした鍵 → … → 旧キー `CORE:{ft}:{lt}`」の候補列を返す。
     未登録なら自動的に旧キーの単価へ落ちる（登録済み単価が無効にならない）
   - `unit_price_service.CATALOG` にも行が増えるので、管理画面から登録できる

2. **内訳書の行を割る軸を足す**（例: 階高区分ごとに行を分けたい）
   - `BREAKDOWN_ROW_AXES` の **末尾に** 軸名を足す（＝集計キーが自動で細かくなる）
   - 並び順を制御したいなら `AXIS_SORT_KEY` にその軸の並べ方を登録する
     （登録しなければ文字列順で末尾に付く）

3. **軸の値を作るのに複数の部材・複数の階をまたぐ計算が要る**
   - `axes_for_member(..., context=...)` の `context` に載せて渡す。
     `context` は「プロジェクト単位で一度だけ作る前計算」の置き場で、
     estimation_service が `build_breakdown_context()` で組み立てる
   - 段階3-2 の階高はここを使っていない。floors に列（story_height）を足して
     人が入れる値にしたため、部材の行（members × floors）だけで決まる。
     **elevation の差から導く（＝跨いで計算する）道は意図的に採らなかった**
     — 飛び飛びの階を取り込んだ案件で差が階高にならず、黙って別の区分の
     単価が当たるため（支保工の階高区分の節を参照）

軸を足しても **総量は動かない**（1行が複数行に割れるだけ）。
これは `tests/test_internal_breakdown_export.py` の
`test_row_quantities_sum_to_total` が常時固定している。

## 注意: このファイルを「その場で編集」すること

`estimation_service` は `axes_for_member` を from-import しているため、
別モジュールから **関数ごと差し替える** と古い参照が残って軸が効かない。
定数（`CORE_PRICE_AXES` / `BREAKDOWN_ROW_AXES`）は関数内で毎回読むので
書き換えれば効くが、関数は必ずこのファイル内で直すこと。
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from src.config import settings

# ============================================================
# 型枠区分の日本語ラベル
# ============================================================
# estimation_service から移設（2026-08-03）。単価カタログ（unit_price_service）も
# 同じ定数を読むようにして、ラベルの二重定義を無くした。
# estimation_service は後方互換のため再エクスポートしている。

FORMWORK_TYPE_LABELS: dict[str, str] = {
    "NORMAL": "普通型枠",
    "EXPOSED": "打放型枠",
}

LOCATION_TYPE_LABELS: dict[str, str] = {
    "FOUNDATION": "基礎部",
    "ABOVE_GROUND": "地上部",
    "EQUIPMENT_FOUNDATION": "設備基礎",
}


def classification_label(formwork_type: str, location_type: str, class_name: str | None = None) -> str:
    """型枠区分の組み合わせから日本語ラベルを生成（"普通型枠 地上部"）

    class_name: 案件で足した区分の名前（face_classes の一覧から引いたもの）。無ければ最初からある 2 つの名前
    """
    ft = class_name or FORMWORK_TYPE_LABELS.get(formwork_type, formwork_type)
    lt = LOCATION_TYPE_LABELS.get(location_type, location_type)
    return f"{ft} {lt}"


# ============================================================
# 部位グループ（部材種別 → 内訳書の「部位」）
# ============================================================
#
# 方針（ここを緩めると数量が別の部位の単価で計上される）:
#   **まとめない**。部材種別1つに部位1つを原則対応させる。
#   まとめてよいのは「積算の内訳書で慣行的に1項目になるもの」だけで、
#   現時点では大梁(GIR)・小梁(BEM) → 梁 の1組のみ。
#   パラペット・手摺壁・擁壁を「壁」に混ぜると、行の見出しは「壁」なのに
#   中身にパラペットが入り、壁の単価がパラペットの数量に掛かる。
#   元請に出す内訳書としても、パラペットの数量が見えなくなる。
#
#   まとめる／分ける の最終判断は檀社長のヒアリング（単価表 G-4）待ちで、
#   現時点の分け方は **仮**。画面にもその旨を出している
#   （frontend/src/components/spreadsheet/BreakdownPanel.tsx）。
#   まとめたい場合は下の対応表を1行変えるだけで済む形にしてある。

PART_GROUP_COLUMN = "COLUMN"
PART_GROUP_BEAM = "BEAM"
PART_GROUP_WALL = "WALL"
PART_GROUP_SLAB = "SLAB"
PART_GROUP_STAIR = "STAIR"
PART_GROUP_FOUNDATION = "FOUNDATION"
PART_GROUP_FOUNDATION_BEAM = "FOUNDATION_BEAM"
PART_GROUP_PARAPET = "PARAPET"
PART_GROUP_RETAINING_WALL = "RETAINING_WALL"
PART_GROUP_PIT = "PIT"
PART_GROUP_DOMA = "DOMA"
PART_GROUP_EAVE = "EAVE"
PART_GROUP_HANDRAIL_WALL = "HANDRAIL_WALL"
PART_GROUP_OTHER = "OTHER"

# 内訳書に並べる順（躯体の施工順＝基礎→柱→梁→壁→床→階段→外部）。
# 元請の内訳書もおおむねこの順で並ぶため、突き合わせやすさを優先する
PART_GROUP_ORDER: tuple[str, ...] = (
    PART_GROUP_FOUNDATION,
    PART_GROUP_FOUNDATION_BEAM,
    PART_GROUP_PIT,
    PART_GROUP_COLUMN,
    PART_GROUP_BEAM,
    PART_GROUP_WALL,
    PART_GROUP_RETAINING_WALL,
    PART_GROUP_HANDRAIL_WALL,
    PART_GROUP_SLAB,
    PART_GROUP_DOMA,
    PART_GROUP_STAIR,
    PART_GROUP_PARAPET,
    PART_GROUP_EAVE,
    PART_GROUP_OTHER,
)

PART_GROUP_LABELS: dict[str, str] = {
    PART_GROUP_FOUNDATION: "基礎",
    PART_GROUP_FOUNDATION_BEAM: "地中梁",
    PART_GROUP_PIT: "ピット",
    PART_GROUP_COLUMN: "柱",
    PART_GROUP_BEAM: "梁",
    PART_GROUP_WALL: "壁",
    PART_GROUP_RETAINING_WALL: "擁壁",
    PART_GROUP_HANDRAIL_WALL: "手摺壁・腰壁",
    PART_GROUP_SLAB: "床（スラブ）",
    PART_GROUP_DOMA: "土間",
    PART_GROUP_STAIR: "階段",
    PART_GROUP_PARAPET: "パラペット",
    PART_GROUP_EAVE: "庇",
    PART_GROUP_OTHER: "その他",
}

# 部材種別 → 部位グループ。
# 'SLA' はスラブの旧表記（calculation_constants.PRIORITY_MAP / HYBRID_B_TYPES に併記）。
# 特殊型枠7種（MIZ/KMB/JTK/YDS/LAS/UCH/SUC）はここに載せない
# ＝内訳書の「特殊型枠」セクションで別掲するため、コア型枠の集計に入らない。
MEMBER_TYPE_TO_PART_GROUP: dict[str, str] = {
    "COL": PART_GROUP_COLUMN,
    "GIR": PART_GROUP_BEAM,   # 大梁
    "BEM": PART_GROUP_BEAM,   # 小梁（内訳書では大梁と同じ「梁」＝唯一まとめている組）
    "WAL": PART_GROUP_WALL,
    "SLB": PART_GROUP_SLAB,
    "SLA": PART_GROUP_SLAB,
    "STR": PART_GROUP_STAIR,
    "FND": PART_GROUP_FOUNDATION,
    "FGB": PART_GROUP_FOUNDATION_BEAM,
    "PAR": PART_GROUP_PARAPET,
    "RWL": PART_GROUP_RETAINING_WALL,
    "PIT": PART_GROUP_PIT,
    "DOM": PART_GROUP_DOMA,
    "EVE": PART_GROUP_EAVE,
    "HRW": PART_GROUP_HANDRAIL_WALL,
}


# 部位グループを割り当てていない部材種別（part_group_for が "OTHER:{型}" を返す型）。
# 正典は src/api/members.py の MemberType（そこに無い型は API から作れない）。
#
# ⚠ MemberType に型を足したら、MEMBER_TYPE_TO_PART_GROUP か
#   special_formwork_service.SPECIAL_TYPES か **ここ** のどれかに必ず入れること。
#   どこにも入らない型は単価カタログに行が出ないのに内訳書は
#   `CORE:…:OTHER:{型}` を引きに行くため、「単価未設定」の赤が立つのに
#   管理画面に入力欄が無い＝**消す手段の無い赤**になる（打込み金物手間と同じ片肺）。
#   2026-08-03 の段階3検証で OTH / OPN が実際にこの状態だった。
#   tests/test_unit_price_catalog.py が MemberType との照合を固定している。
OTHER_MEMBER_TYPES: tuple[str, ...] = ("OTH", "OPN")


def part_group_for(member_type: str | None) -> str:
    """部材種別 → 部位グループ。未知の型は「その他」へ落とさず型ごとに分ける

    未知の型をまとめて「その他」にすると、種類の違う部材が1行に合算され、
    そこへ1つの単価が掛かる。数量の出所が追えなくなるため、
    未知は `OTHER:{型}` として型ごとに独立した行にする（単価も型ごとに登録できる）。
    """
    if not member_type:
        return PART_GROUP_OTHER
    known = MEMBER_TYPE_TO_PART_GROUP.get(member_type)
    if known is not None:
        return known
    return f"{PART_GROUP_OTHER}:{member_type}"


def part_group_label(part_group: str | None) -> str:
    """部位グループの日本語表示。未知型は「その他（XXX）」で正体を残す"""
    if not part_group:
        return ""
    known = PART_GROUP_LABELS.get(part_group)
    if known is not None:
        return known
    if part_group.startswith(f"{PART_GROUP_OTHER}:"):
        return f"その他（{part_group.split(':', 1)[1]}）"
    return part_group


def part_group_sort_index(part_group: str | None) -> tuple[int, str]:
    """並び順。既知の部位は PART_GROUP_ORDER 順、未知は末尾へ型名順で並ぶ"""
    if part_group in PART_GROUP_ORDER:
        return (PART_GROUP_ORDER.index(part_group), "")
    return (len(PART_GROUP_ORDER), str(part_group or ""))


def catalog_part_groups() -> tuple[str, ...]:
    """単価カタログ（管理画面）に並べる部位グループ

    PART_GROUP_ORDER をそのまま使わない理由（2026-08-03 段階3 是正）:
      - 素の `OTHER` は `part_group_for(None)` でしか出ない。members.type は NOT NULL
        なので内訳書の経路では**到達しない死に行**だった（管理画面の
        「普通型枠 地上部 その他」に単価を入れても何にも当たらない）。
      - 逆に実在する OTH / OPN は `OTHER:OTH` / `OTHER:OPN` になるのに
        カタログへ出ておらず、**登録する手段が無かった**。
    ＝カタログは「内訳書が実際に作りうる部位グループ」だけを並べる。
    """
    groups: list[str] = []
    for pg in PART_GROUP_ORDER:
        if pg == PART_GROUP_OTHER:
            groups.extend(f"{PART_GROUP_OTHER}:{t}" for t in OTHER_MEMBER_TYPES)
        else:
            groups.append(pg)
    return tuple(groups)


# ============================================================
# 支保工の階高区分（2026-08-03 段階3-2）
# ============================================================
#
# なぜ要るか:
#   支保工（型枠を支える仮設）の手間は階高で大きく変わる。区分が無いと
#   階高 5m の建物と 2.8m の建物が**同一単価**で拾われる。
#   grep 実測（2026-08-03・段階3-2 着手時）でコード全体に「支保工」「割増」「転用」の
#   語が 0 ヒットだった＝この製品はその差を一度も表現していなかった。
#
# 確定していること / していないこと（ここを誤読すると根拠のない金額が動く）:
#   確定 = **階高で手間が変わるので区分が要る**。
#   未確定 = **刻み（何mで切るか）と割増率**。檀社長の単価表ヒアリング（G-4）は未回答。
#   したがってこのモジュールは「区分に分ける」までしかやらない。
#   **割増率は持たない**（率を持てば推測で金額が動く）。区分ごとの単価は
#   人が単価マスタへ入れる。入っていなければ部位別キー→旧キーへ落ち、
#   落ちたことは内訳書の備考に出る（黙って一般単価を使わない）。
#
# 階高が未入力の階:
#   **推測しない**。floors.elevation の差から階高を導けそうに見えるが、
#   取り込む階が飛び飛び（2F と RF だけ等）の案件では差が階高にならず、
#   静かに別の区分の単価が当たる。未入力は未入力のまま `None` を返し、
#   内訳書は「階高未設定」として別掲＋警告する。

# 区分コードの接頭辞。キーに入る値は "H3500"（〜3.5m）/ "H4500"（3.5〜4.5m）/
# "H4500OVER"（4.5m〜）のように **区切りの高さ（mm）から機械的に**作る。
# 刻みを設定で変えるとコードも変わる＝旧区分で登録した単価が別の刻みの行へ
# 流用されることがない（変えた瞬間にフォールバックの備考が出て人が気づく）
SUPPORT_HEIGHT_BAND_PREFIX = "H"
SUPPORT_HEIGHT_BAND_OVER_SUFFIX = "OVER"

# 階高が未入力の行に出す表示。単価キーには入れない（None のまま＝軸が打ち切られる）
SUPPORT_HEIGHT_UNSET_LABEL = "階高未設定"
# 未設定行の備考。何が起きているか（区分が単価に効いていない）と
# 直し方（階高を入れる）の両方を書く
SUPPORT_HEIGHT_UNSET_NOTE = "階高未設定（支保工の階高区分が単価に効いていません。階の設定で階高を入力してください）"
# 刻みが暫定であることの明示。画面・Excel・管理画面で同じ語を使う
PROVISIONAL_MARK = "仮"


def parse_band_thresholds(raw: Any) -> tuple[float, ...]:
    """設定文字列 "3.5,4.5" → (3.5, 4.5)。不正な設定は**黙って既定に戻さず**例外で止める

    黙って既定へフォールバックすると、設定を書き換えたつもりの人が
    「刻みを変えた」と信じたまま別の刻みの単価で見積を出す。
    起動時に落として気づかせる方が安い。
    """
    values: list[float] = []
    for part in str(raw).split(","):
        part = part.strip()
        if not part:
            continue
        try:
            values.append(float(part))
        except ValueError:
            raise ValueError(
                f"SUPPORT_HEIGHT_BANDS_M に数値でない値が入っています: {part!r}"
            ) from None
    if not values:
        raise ValueError("SUPPORT_HEIGHT_BANDS_M が空です（例: '3.5,4.5'）")
    if any(v <= 0 for v in values):
        raise ValueError(f"SUPPORT_HEIGHT_BANDS_M は正の高さ（m）で指定してください: {raw!r}")
    if not all(math.isfinite(v) for v in values):
        raise ValueError(f"SUPPORT_HEIGHT_BANDS_M に有限でない値があります: {raw!r}")
    if list(values) != sorted(values) or len(set(values)) != len(values):
        raise ValueError(
            f"SUPPORT_HEIGHT_BANDS_M は小さい順・重複なしで指定してください: {raw!r}")
    # 区分コードは mm へ丸めて作るため、3.5 と 3.5001 は同じ "H3500" になる。
    # 値としては別なのにキーが同じ＝2つの区分が1つの単価を共有する（黙って混ざる）
    codes = [int(round(v * 1000)) for v in values]
    if len(set(codes)) != len(codes):
        raise ValueError(
            "SUPPORT_HEIGHT_BANDS_M の区切りが mm 単位で重複しています"
            f"（同じ単価キーになります）: {raw!r}")
    return tuple(values)


# 実効値（既定は config の "3.5,4.5" ＝ 〜3.5m / 3.5〜4.5m / 4.5m〜。**仮**）
SUPPORT_HEIGHT_BAND_THRESHOLDS_M: tuple[float, ...] = parse_band_thresholds(
    settings.SUPPORT_HEIGHT_BANDS_M)


def _m_text(value: float) -> str:
    """3.5 → "3.5" / 4.0 → "4"（ラベル用。末尾の 0 を出さない）"""
    return f"{value:g}"


def support_height_bands(
    thresholds: Sequence[float] | None = None,
) -> list[tuple[str, str]]:
    """(区分コード, 表示ラベル) の一覧。低い区分から並ぶ

    単価カタログ（unit_price_service.CATALOG）・管理画面の行・内訳書の表示が
    すべてこの1関数から作られる＝刻みを設定で変えれば全部が同時に追随する。
    """
    ts = tuple(thresholds) if thresholds is not None else SUPPORT_HEIGHT_BAND_THRESHOLDS_M
    bands: list[tuple[str, str]] = []
    prev: float | None = None
    for t in ts:
        code = f"{SUPPORT_HEIGHT_BAND_PREFIX}{int(round(t * 1000))}"
        label = (f"階高〜{_m_text(t)}m" if prev is None
                 else f"階高{_m_text(prev)}〜{_m_text(t)}m")
        bands.append((code, label))
        prev = t
    last = ts[-1]
    bands.append((
        f"{SUPPORT_HEIGHT_BAND_PREFIX}{int(round(last * 1000))}{SUPPORT_HEIGHT_BAND_OVER_SUFFIX}",
        f"階高{_m_text(last)}m〜",
    ))
    return bands


def support_height_band(
    story_height: Any, thresholds: Sequence[float] | None = None,
) -> str | None:
    """階高（m）→ 支保工の階高区分コード。**未入力・読めない値・0以下は None**

    None を返すのは「区分できない」という事実であって、既定の区分ではない。
    呼び出し側は None を推測で埋めず、「階高未設定」として別掲する。
    境界はその高さを **下の区分に含む**（3.5 ちょうど → 〜3.5m）。
    """
    try:
        height = float(story_height)
    except (TypeError, ValueError):
        return None
    # NaN は比較が全部 False になるため、素通りさせると最上位区分（4.5m〜）に
    # 化ける。inf も同じ。読めない値は「区分できない」として扱う
    if not math.isfinite(height) or height <= 0:
        return None
    ts = tuple(thresholds) if thresholds is not None else SUPPORT_HEIGHT_BAND_THRESHOLDS_M
    bands = support_height_bands(ts)
    for index, threshold in enumerate(ts):
        if height <= threshold:
            return bands[index][0]
    return bands[-1][0]


def support_height_band_label(band: str | None) -> str:
    """区分コード → 表示ラベル。未設定（None）は「階高未設定」

    刻みを変えた後に残っている旧コード（例: 設定を 3.0/4.0 に変えた後の "H3500"）は
    ラベルを作れない。その場合はコードをそのまま返す＝正体を隠さない。
    """
    if not band:
        return SUPPORT_HEIGHT_UNSET_LABEL
    for code, label in support_height_bands():
        if code == band:
            return label
    return band


def support_height_band_sort_index(band: str | None) -> tuple[int, str]:
    """並び順。低い区分から、未設定・未知のコードは末尾"""
    codes = [code for code, _ in support_height_bands()]
    if band in codes:
        return (codes.index(band), "")
    return (len(codes), str(band or ""))


def support_height_bands_note() -> str:
    """画面・Excel に出す「いまの刻み（仮）」の説明文（表示の出所を1つにする）"""
    labels = " / ".join(label for _, label in support_height_bands())
    return f"支保工の階高区分（{PROVISIONAL_MARK}）: {labels}"


# ============================================================
# 単価キーの軸
# ============================================================
#
# 単価キーの体系:
#   CORE:{型枠種別}:{部位区分}:{部位グループ}                ← 2026-08-03 段階3-1 で第3軸
#   CORE:{型枠種別}:{部位区分}:{部位グループ}:{階高区分}     ← 2026-08-03 段階3-2 で第4軸
#   SPECIAL:{型} / AUX:{名称} / HW:{名称}                    ← 変更なし
#
# **階は単価キーに入れない**。単価は「2階だから高い」で決まらず、
# 支保工の階高（＝下の床から当該階の床までの高さ）で決まる。
# 階そのものは行を割る軸にだけ使い、単価に効くのは階高区分の方。

CORE_KEY_PREFIX = "CORE"

# 左から順に連結する。**末尾に足す**こと（先頭・途中に入れると旧キーへの
# フォールバックが成立しなくなり、登録済みの単価が全部引けなくなる）。
#
# ⚠ ここに足した軸は BREAKDOWN_ROW_AXES にも必ず足すこと。
#   行は「先頭の部材の軸」から item_key を作るため、単価に効く軸が行を割らないと
#   別の区分の部材が1行に混ざり、**先に来た方の単価が全部に掛かる**（黙って金額が動く）。
CORE_PRICE_AXES: tuple[str, ...] = (
    "formwork_type", "location_type", "part_group", "support_height_band")

# フォールバックで残す最小軸数。CORE:{型枠種別}:{部位区分} ＝ 2026-08-01 以前の旧キー。
# ここを下げると "CORE:NORMAL" のような意味を成さないキーまで候補に入る
CORE_PRICE_AXES_MIN = 2

# DB 上の item_key の長さ（models.UnitPrice.item_key）。
# upsert_bulk はこれを超えるキーを黙って捨てる（＝「保存しました」と出るのに
# 値が入らない）ため、軸を足す側はここに収まることを必ず確認する。
# 2026-08-03 に 64 → 128 へ拡張（alembic: 20260803_unit_price_item_key_axes）。
# 現在の最長（段階3-2 の階高区分を含む）:
#   CORE:EXPOSED:EQUIPMENT_FOUNDATION:FOUNDATION_BEAM:H4500OVER = 59 文字
# ＋未知の部材種別は part_group が "OTHER:{型}" になるぶん数文字伸びる。
# tests/test_internal_breakdown_export.py が全カタログキーの長さを固定している
ITEM_KEY_MAX_LEN = 128


def build_item_key(
    prefix: str, axes: Mapping[str, Any], axis_names: Sequence[str],
) -> str:
    """軸の値を順に連結してキーを作る（文字列連結を呼び出し側に書かせない）

    値が None / 空 の軸は **そこで打ち切る**（間を飛ばして連結しない）。
    飛ばすと "CORE:NORMAL:COLUMN" と "CORE:NORMAL:ABOVE_GROUND" が
    同じ形になり、別の意味のキーが衝突する。
    """
    parts = [prefix]
    for name in axis_names:
        value = axes.get(name)
        if value is None or value == "":
            break
        parts.append(str(value))
    return ":".join(parts)


def item_key_candidates(
    prefix: str,
    axes: Mapping[str, Any],
    axis_names: Sequence[str],
    min_axes: int,
) -> list[str]:
    """単価を引く候補キー。具体的なものから順に並ぶ（先に当たったものを採る）

    末尾の軸から1つずつ落とすので、新しい軸を足しても
    **旧キーで登録済みの単価がそのまま引ける**。
    例: ["CORE:NORMAL:ABOVE_GROUND:COLUMN", "CORE:NORMAL:ABOVE_GROUND"]
    """
    candidates: list[str] = []
    for depth in range(len(axis_names), min_axes - 1, -1):
        key = build_item_key(prefix, axes, axis_names[:depth])
        # 値が欠けて打ち切られた場合、短い候補と同じ文字列になることがある
        if key not in candidates:
            candidates.append(key)
    return candidates


def core_item_key(axes: Mapping[str, Any]) -> str:
    """コア型枠の単価キー（現行の全軸）"""
    return build_item_key(CORE_KEY_PREFIX, axes, CORE_PRICE_AXES)


def core_item_key_candidates(axes: Mapping[str, Any]) -> list[str]:
    """コア型枠の単価候補キー（新キー → … → 旧キー CORE:{型枠種別}:{部位区分}）"""
    return item_key_candidates(
        CORE_KEY_PREFIX, axes, CORE_PRICE_AXES, CORE_PRICE_AXES_MIN)


def resolve_price(
    price_map: Mapping[str, Any], candidates: Sequence[str],
) -> tuple[Any, str | None]:
    """候補キーを順に引き、最初に見つかった (単価, 当たったキー) を返す

    見つからなければ (None, None)。「どのキーで当たったか」を返すのは、
    部位別の単価を登録したつもりが旧キーの単価に落ちている状態を
    画面で見せられるようにするため（黙って一般単価を使わない）。
    """
    for key in candidates:
        if key in price_map:
            return price_map[key], key
    return None, None


# 労務費（2026-08-03 段階3-5）について: **軸は足していない**。
# 労務単価を `LABOR:{軸}` の絶対額で別に持つ道もあったが、材工共 < 労務 の値が入ると
# 材料費が負になり、その矛盾が誰にも見えないまま金額へ流れる。
# 代わりに単価マスタの各行が労務比率（0〜1）を持ち、labor_ratio_map は
# **単価が当たったキー**（resolve_price の戻り値の2つ目）で引く。
# 実装は unit_price_service（保存・取り出し）と
# internal_breakdown_export_service.labor_fields（行ごとの労務費）にある。
# ここに LABOR 用の軸や関数を足す前に、その2つを読むこと。


# ============================================================
# 内訳書の行を割る軸
# ============================================================
#
# 単価キーの軸（CORE_PRICE_AXES）と別に持つ。理由は2つ:
#   - 階は行を割るが単価には効かない
#   - 逆に、単価に効くが行は割りたくない軸が将来出てもここで独立に決められる

BREAKDOWN_ROW_AXES: tuple[str, ...] = (
    "floor_id",             # 階（表示は floor_name・並びは elevation）
    "part_group",           # 部位グループ
    "formwork_type",        # 普通 / 打放
    "location_type",        # 基礎部 / 地上部 / 設備基礎
    # 支保工の階高区分（2026-08-03 段階3-2）。
    # いまは階ごとに1つ決まる値なので floor_id で既に割れており、行数は増えない。
    # それでもここに載せるのは **単価に効く軸は必ず行を割る**という不変条件のため
    # （CORE_PRICE_AXES のコメント参照）。将来 1つの階に複数の階高が現れる形
    # （吹抜け・スキップフロア）になっても、行が勝手に混ざらない
    "support_height_band",
)

# 軸ごとの並べ方。ここに無い軸は文字列順で末尾に付く
AXIS_SORT_KEY: dict[str, Callable[[Mapping[str, Any]], Any]] = {
    # 階は ID でなく標高順（未設定は末尾）。同標高は名前順で安定させる
    "floor_id": lambda a: (
        a.get("elevation") is None,
        float(a.get("elevation") or 0.0),
        str(a.get("floor_name") or ""),
    ),
    "part_group": lambda a: part_group_sort_index(a.get("part_group")),
    "formwork_type": lambda a: str(a.get("formwork_type") or ""),
    "location_type": lambda a: str(a.get("location_type") or ""),
    # 階高区分は低い順、未設定は末尾（未設定を先頭に置くと内訳書の頭が警告行になる）
    "support_height_band": lambda a: support_height_band_sort_index(
        a.get("support_height_band")),
}


def row_group_key(axes: Mapping[str, Any]) -> tuple:
    """同じ行にまとめる単位（BREAKDOWN_ROW_AXES の値の組）"""
    return tuple(axes.get(name) for name in BREAKDOWN_ROW_AXES)


def row_sort_key(axes: Mapping[str, Any]) -> tuple:
    """内訳書に並べる順。軸を足したら AXIS_SORT_KEY にも足せば任意順にできる"""
    return tuple(
        AXIS_SORT_KEY.get(name, lambda a, n=name: str(a.get(n) or ""))(axes)
        for name in BREAKDOWN_ROW_AXES
    )


def axes_for_member(
    member_row: Any,
    formwork_type: str,
    location_type: str,
    member_type: str | None = None,
    context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """1部材ぶんの軸の値。**軸を足すときは、値の作り方をここに足す**

    Args:
        member_row: members×floors の1行（floor_id / floor_name / elevation / type を持つ）
        formwork_type: 区分のコード。NORMAL / EXPOSED と、案件で足した区分（面ごとの区分で決まった値）
        location_type: FOUNDATION / ABOVE_GROUND / EQUIPMENT_FOUNDATION
        member_type: 部材種別。省略時は member_row.type
        context: プロジェクト単位の前計算（build_breakdown_context の戻り値）。
            部材1件だけでは決まらない軸の材料を渡す

    Returns:
        軸の値＋表示に要る付随情報（floor_name / elevation / 各種ラベル）。
        軸として集計に使われるのは BREAKDOWN_ROW_AXES / CORE_PRICE_AXES に
        載っている名前だけで、それ以外は表示用。
    """
    # 区分の名前と合計の扱いは、案件の区分の一覧から引く（face_classes.FaceContext。2026-11-11）。
    # ほかの軸はどれも部材1件（＋その階の列）で決まる
    face = (context or {}).get("face")
    class_name = face.class_name(formwork_type) if face is not None else None
    mtype = member_type if member_type is not None else getattr(member_row, "type", None)
    part_group = part_group_for(mtype)
    floor_id = getattr(member_row, "floor_id", None)
    elevation = getattr(member_row, "elevation", None)

    # 支保工の階高区分（2026-08-03 段階3-2）。
    # 出所は floors.story_height（人が階の設定で入れる値）ただ1つ。
    # elevation の差からは導かない（飛び飛びの階を取り込んだ案件で階高にならず、
    # 黙って別の区分の単価が当たる）。未入力なら band は None のままにする。
    story_height = getattr(member_row, "story_height", None)
    band = support_height_band(story_height)
    # 「階が存在するのに階高が入っていない」だけを未設定として扱う。
    # 階の情報自体を持たない旧形式（floor_id なし）は階高を問わない
    height_missing = bool(floor_id is not None and band is None)

    return {
        # --- 行を割る軸 ---
        "floor_id": str(floor_id) if floor_id is not None else None,
        "part_group": part_group,
        "formwork_type": formwork_type,
        "location_type": location_type,
        "support_height_band": band,
        # --- 表示用（軸ではない） ---
        "floor_name": getattr(member_row, "floor_name", None),
        "elevation": float(elevation) if elevation is not None else None,
        "part_group_label": part_group_label(part_group),
        "class_label": classification_label(formwork_type, location_type, class_name),
        # 区分（formwork_type の軸の値＝区分のコード）の名前と、合計の扱い（在来の合計に入れる／別の行）
        "class_name": class_name or FORMWORK_TYPE_LABELS.get(formwork_type, formwork_type),
        "class_total": face.total_kind(formwork_type) if face is not None else "conventional",
        "support_height_m": float(story_height) if band is not None else None,
        # 区分が決まった行だけラベルを出す。未設定行は support_height_missing で
        # 別に警告するので、ここへ「階高未設定」を混ぜて品質・寸法欄を汚さない
        "support_height_band_label": support_height_band_label(band) if band else "",
        "support_height_missing": height_missing,
    }


def build_breakdown_context(members: Sequence[Any]) -> dict[str, Any]:
    """プロジェクト単位の前計算（軸の値を作るのに部材1件では足りないもの）

    いまは空。段階3-2（支保工の階高区分）は結局これを使わなかった:
    階高を elevation の差から導くのは **推測** なので採らず、floors に
    story_height 列を足して人が入れる値にしたため、軸は部材の行（members × floors）
    だけで決まる。
    「複数の階・複数の部材をまたいで初めて決まる軸」が出たらここに前計算を置く。
    呼び出し側の引数はすでに通してあるので、その時も呼び出し側の変更は要らない。
    """
    _ = members
    return {}
