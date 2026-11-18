"""梁の芯と通り芯の離れの見張り（2026-11-18・反省の台帳 27・計画 docs/plans/2026-11-18-wall03-decisions.md §13 の次の 1）。

取込（label_anchored_extraction_service の place_line）は、AI が読んだ梁の線の厚さの向きの位置が通り芯から図の長い辺の
0.3% 以内なら通り芯へ吸着し、超えると読んだ位置のまま置く。両端は通りに付く（from_grid・to_grid）のに芯の通り（梁が
X 向きなら grid_y・Y 向きなら grid_x）が付かない大梁・基礎梁は、柱から柱へ渡る梁なのに芯が通り芯から外れている。
実務の構造図一式（4 階建て）で、そういう大梁 115 本・基礎梁 77 本が 0.5〜4.4m 外れたまま、位置を確認済みとして
残っていた。合計の型枠はほぼ変わらないが、取り付く梁・床板・柱との接続の控除が別の部材に付き、部材ごとの数量が変わる
（棚の仮定の写しで 765 本・台帳 27）。手計算も同じ位置で数えるので、部材の一致では見つからない。

この見張りは、両端が通りに付いた大梁・基礎梁のうち芯の通りが付かず、その階の通り芯（grid_positions.load_grids:
通り芯の表と、取込が部材に残した通り芯の名前の中央値・ほかの階とそろう階は案件の位置で補う）の一番近い物から
ALIGNED_TOLERANCE_M（1cm）を超えて離れている物を、階ごとに聞く。数量の列は書き換えない（直すのは人の読取確認）。
小梁は数えない（両端が通りに付いても、通り芯の間を走るのが普通）。人が通り芯を指した部材（grid_id_x・grid_id_y）と、
読めた偏心（寄りの寸法 offset_x_m・offset_y_m）がある物は外す。その階・その向きに通り芯の位置が無い物は、確かめた
項目に「比べられない」として数える（黙って捨てない）。

符号の梁の字が小文字の b の物（基礎小梁「Fb235」・小梁「b1」）も外して数える（2026-11-18・計画 §15 の次の 1・描き方の知識 35）。
基礎小梁は符号の一覧で基礎梁と同じ一覧（見出しは「基礎梁リスト」）に載り、種類が基礎梁（FGB）で取り込まれるが、
通り芯の間を走るのが普通。一覧の符号は大文字に寄せて保存される（FB235）ので、見分けられるのは部材の名前に残る原文の字だけ。
大文字の B（FB1・B1）は図面によって基礎梁・大梁なので外さない。
"""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

from src.services.grid_positions import ALIGNED_TOLERANCE_M, Grids

from .core import Option, Suspicion, fingerprint_of

KIND = "off_grid_beams"
LABEL = "梁の芯と通り芯"
TYPES = ("GIR", "FGB")          # 大梁・基礎梁（小梁は通り芯の間を走るのが普通なので見ない）
TYPE_NAMES = {"GIR": "大梁", "FGB": "基礎梁"}
CONVENTION = 33
MAX_LISTED = 12
# 梁の字が小文字の b の符号（基礎小梁 Fb235・片持ちの基礎小梁 cFb101・小梁 b1・sb1。頭の階の数字 2b1 も）。
# 大文字の B（FB1・B1）は入れない（図面によって基礎梁・大梁）
SMALL_BEAM_SYMBOL = re.compile(r"^\d{0,2}[A-Za-z]{0,2}b\d{1,3}[A-Za-z]{0,2}$")


def is_small_beam_symbol(name: Any) -> bool:
    """部材の名前が、梁の字を小文字の b で書いた符号（基礎小梁・小梁）か（描き方の知識 35）"""
    text = unicodedata.normalize("NFKC", name if isinstance(name, str) else "").strip()
    return bool(SMALL_BEAM_SYMBOL.match(text))


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return None
    return float(value)


def off_grid_rows(members: list[dict], grids: Grids) -> tuple[list[dict], dict[str, int]]:
    """両端が通りに付いた大梁・基礎梁を調べ、芯が通り芯から離れている物の行と、数（調べた・乗っている・外した理由ごと）。

    members の各行は id・floor_id・type・name・pos_x・pos_y と beam_reading（placement・on_grid）を持つ
    （service の _MEMBERS）。行: {id, floor_id, type, name, direction, from_grid, to_grid, distance_m, nearest}"""
    counts = {"checked": 0, "on_line": 0, "off_line": 0, "no_lines": 0, "offset_read": 0, "pointed": 0,
              "small_beam": 0}
    rows: list[dict] = []
    for member in members:
        if member.get("type") not in TYPES:
            continue
        reading = member.get("beam_reading") if isinstance(member.get("beam_reading"), dict) else {}
        placement = reading.get("placement") if isinstance(reading.get("placement"), dict) else {}
        direction = placement.get("direction")
        if direction not in ("X", "Y"):
            continue
        across = "Y" if direction == "X" else "X"
        line_key, offset_key = ("grid_y", "offset_y_m") if across == "Y" else ("grid_x", "offset_x_m")
        from_grid, to_grid = _text(placement.get("from_grid")), _text(placement.get("to_grid"))
        if not from_grid or not to_grid or _text(placement.get(line_key)):
            continue    # 両端が通りに付いていない・芯の通りが付いている（取込が通り芯に置いた）
        here = _number(member.get("pos_y" if across == "Y" else "pos_x"))
        if here is None:
            continue
        counts["checked"] += 1
        if is_small_beam_symbol(member.get("name")):
            counts["small_beam"] += 1   # 符号が小文字の b（基礎小梁・小梁は通り芯の間を走るのが普通）
            continue
        if reading.get("on_grid"):
            counts["pointed"] += 1      # 人が通り芯を指した
            continue
        offset = _number(placement.get(offset_key))
        if offset is not None and abs(offset) > 0:
            counts["offset_read"] += 1  # 寄りの寸法を読んだ（意図して通り芯から外す）
            continue
        lines = ((grids.get(str(member.get("floor_id"))) or {}).get(across) or {})
        if not lines:
            counts["no_lines"] += 1
            continue
        label, coordinate = min(lines.items(), key=lambda item: (abs(item[1] - here), item[0]))
        distance = abs(coordinate - here)
        if distance <= ALIGNED_TOLERANCE_M:
            counts["on_line"] += 1
            continue
        counts["off_line"] += 1
        rows.append(dict(id=str(member.get("id")), floor_id=str(member.get("floor_id")), type=member.get("type"),
                         name=str(member.get("name") or member.get("type") or ""), direction=direction,
                         from_grid=from_grid, to_grid=to_grid, distance_m=round(distance, 3), nearest=label))
    return rows, counts


def off_grid_beams(members: list[dict], floors: list[dict], grids: Grids) -> tuple[list[Suspicion], list[dict]]:
    """階ごとの疑い（聞く・量は不明）と、確かめた項目 1 行"""
    rows, counts = off_grid_rows(members, grids)
    base = dict(watch=KIND, label=LABEL, target=f"両端が通りに付き芯の通りが付かない大梁・基礎梁 {counts['checked']} 本")
    aside = "、".join(text for text in (
        f"人が通り芯を指した {counts['pointed']} 本" if counts["pointed"] else "",
        f"寄りの寸法を読んだ {counts['offset_read']} 本" if counts["offset_read"] else "",
        f"符号が小文字の b の基礎小梁・小梁 {counts['small_beam']} 本" if counts["small_beam"] else "",
        f"その階に通り芯の位置が無く比べられない {counts['no_lines']} 本" if counts["no_lines"] else "") if text)
    aside = f"。{aside}" if aside else ""
    if not counts["checked"]:
        return [], [dict(base, result="skipped", detail="両端が通りに付き芯の通りが付かなかった大梁・基礎梁は無い")]
    if not rows:
        result = "skipped" if counts["no_lines"] and not counts["on_line"] else "ok"
        return [], [dict(base, result=result,
                         detail=f"通り芯の上 {counts['on_line']} 本・通り芯から外れた物は無い{aside}")]
    names = {str(f.get("id")): str(f.get("name") or "") for f in floors}
    elevations = {str(f.get("id")): _number(f.get("elevation")) or 0.0 for f in floors}
    by_floor: dict[str, list[dict]] = {}
    for row in rows:
        by_floor.setdefault(row["floor_id"], []).append(row)
    suspicions = []
    for floor_id in sorted(by_floor, key=lambda fid: (elevations.get(fid, 0.0), names.get(fid, ""), fid)):
        items = sorted(by_floor[floor_id], key=lambda r: (-r["distance_m"], r["name"], r["id"]))
        floor = names.get(floor_id) or "階の名前なし"
        kinds = "・".join(f"{TYPE_NAMES[t]} {sum(1 for r in items if r['type'] == t)} 本"
                         for t in TYPES if any(r["type"] == t for r in items))
        low, high = min(r["distance_m"] for r in items), max(r["distance_m"] for r in items)
        listed = "・".join(f"{r['name']}（{r['from_grid']}〜{r['to_grid']}・{r['nearest']} 通りから {r['distance_m'] * 1000:,.0f}mm）"
                          for r in items[:MAX_LISTED])
        more = f" ほか {len(items) - MAX_LISTED} 本" if len(items) > MAX_LISTED else ""
        suspicions.append(Suspicion(
            key=f"{KIND}:{floor_id}", kind=KIND,
            title=f"{floor}: 両端は通りに付くのに芯が通り芯から外れた梁 {len(items)} 本",
            location={"floor_id": floor_id, "floor": floor},
            evidence=(f"{floor}の{kinds}は、両端が柱の通りに付くのに、梁の芯が一番近い通り芯から "
                      f"{low * 1000:,.0f}〜{high * 1000:,.0f}mm 離れて置かれています（取込が通り芯に吸着しなかった梁）。"
                      "合計の型枠はほぼ変わらなくても、取り付く梁・床板・柱との接続の控除が別の部材に付き、"
                      f"部材ごとの数量が変わります: {listed}{more}"),
            low_m2=None, high_m2=None, handling="ask",
            question=("図面で通り芯の上にある梁なら、読取確認で梁の位置を通り芯に直してください。"
                      "図面でも通り芯から外れている梁（寄りの寸法がある・通り芯の間の梁）なら「このままでよい」を選んでください"),
            options=(Option("as_is", "このままでよい（図面でも通り芯から外れている）", resolves=True),
                     Option("fix", "読取確認で位置を通り芯に直す", resolves=False)),
            recommended=None, convention=CONVENTION,
            amount_note="合計はほぼ変わらず、部材ごとの数量が変わる（量は直して再計算すると分かる）",
            details=tuple(f"{r['name']}（{TYPE_NAMES[r['type']]}・{r['from_grid']}〜{r['to_grid']}・"
                          f"{r['nearest']} 通りから {r['distance_m'] * 1000:,.0f}mm）" for r in items),
            fingerprint=fingerprint_of([KIND, floor_id, sorted((r["id"], r["distance_m"]) for r in items)])))
    detail = (f"通り芯から外れた {counts['off_line']} 本（{len(by_floor)} 階・"
              f"{min(r['distance_m'] for r in rows) * 1000:,.0f}〜{max(r['distance_m'] for r in rows) * 1000:,.0f}mm）・"
              f"通り芯の上 {counts['on_line']} 本{aside}")
    return suspicions, [dict(base, result="suspect", detail=detail)]
