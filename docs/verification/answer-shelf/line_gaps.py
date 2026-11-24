"""元請の内訳の行ごとの差を、ソフトの印（見張りの指摘・質問・捨てた記録）と結び付け、「印の付かない差」を㎡で出す
（答えの棚の道具・2026-11-21・優先表 C2 (1)）。

翔さんの決定（2026-11-20 23:1x の 1 の ④）: 元請の内訳との差のうち、ソフトの指摘も質問も付かない差を測り、小さくする。
この道具は量を測るだけ（直す・仕分けの判断はしない）。製品のコードも DB も使わない（棚の流しの記録と元請の内訳だけを読む）。

測り方（中身は README「行ごとの差と印の付かない差」）:
1. 行: 元請の内訳の㎡の行（区分 × 部位）ごとに、製品の帳票の行（`/accuracy-check` の行＝区分 × 部位）を対にし、
   差（製品 − 元請）と向き（多い・少ない）を出す。製品だけにある行も出す（元請 0）。㎡でない行（m・ヶ所）は比べない数として数える。
2. 群: 在来の型枠（普通・打放・化粧打放・曲面）は部位ごとに 1 群（打放・化粧打放は意匠図の仕上げで決まり、製品は分けない）、
   デッキ・断熱兼用は区分ごとに 1 群。群の差＝量の過不足。群の中の行の差の打ち消し合い（ある区分が多く別の区分が少ない）は
   「区分の振り分けの差」min(多い合計, 少ない合計) として別に出す（量の差と混ぜない）。
3. 印: 見張りの疑い（と数えすぎの側の項目）を、種類ごとの決め（`MARKS`）で、当たる群と向きに当てる。当て先の決まっていない
   種類は捨てずに `unmapped` に出す。どこも指さない広い印（意匠図が無い・階の名前の食い違い）は `broad` に出し、群を覆わない。
4. 群の差を 3 つに分ける: 差の向きに合う印のうち、量の分かる印の上限の合計（同じ不足を数える種類＝`overlap` が同じ物は
   大きい方 1 つ）で覆える分（covered）、残りのうち量の分からない印だけが付いた分（unknown_only・答えで入るかは答えるまで
   分からない）、どの印も付かない分（unmarked＝「印の付かない差」）。

使い方:
  python3 line_gaps.py <棚の流しの詳細 runs/<時刻>/<案件>.json> <元請の内訳 bill.json> [--out <非公開の出力>]
出力: 要約（群と合計）を標準出力に。--out には行・群・印の全部（元請の数を含むので repo の外へ）。
"""
from __future__ import annotations

import argparse
import ast
import collections
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
WORKTREE = HERE.parents[2]

CLASS_NAMES = {"NORMAL": "普通型枠", "EXPOSED": "打放型枠", "DECORATIVE": "化粧打放型枠", "CURVED": "曲面型枠",
               "FERRO_DECK": "フェローデッキ", "FLAT_DECK": "フラットデッキ", "INSULATION_FORM": "断熱兼用型枠"}
CONVENTIONAL = ("NORMAL", "EXPOSED", "DECORATIVE", "CURVED")
# 製品の部位は部材の種類で決まる（FND・FGB・PIT が基礎部・ほかは地上部。formwork_classification_service）
FOUNDATION, ABOVE, EQUIPMENT = "FOUNDATION", "ABOVE_GROUND", "EQUIPMENT_FOUNDATION"


def module_literal(path, name):
    """製品のモジュールの定数（文字の辞書など）を import せずに読む（製品の依存が無い手元の Python で読むため。
    名前を写して持つと、製品で足した・変えた名前に追いつかない）"""
    for node in ast.parse(Path(path).read_text(encoding="utf-8")).body:
        targets = [node.target] if isinstance(node, ast.AnnAssign) else getattr(node, "targets", [])
        value = getattr(node, "value", None)
        if any(isinstance(t, ast.Name) and t.id == name for t in targets) and value is not None:
            return ast.literal_eval(value)
    raise KeyError(f"{path}: {name}")


# 部位の名前は、内訳の行の名前を作る製品の定数から読む（breakdown_axes.classification_label が使う）
LOCATION_NAMES = module_literal(WORKTREE / "backend" / "src" / "services" / "breakdown_axes.py", "LOCATION_TYPE_LABELS")

SHORT, OVER, BOTH = "short", "over", "both"
SLAB_GROUPS = ("FERRO_DECK", "FLAT_DECK", "INSULATION_FORM", f"conv:{ABOVE}")
CONV_ALL = (f"conv:{FOUNDATION}", f"conv:{ABOVE}")
# 印の種類 → 当たる群・向き・同じ不足を数える組（overlap）。部材の種類で部位が決まるので、種類が扱う部材の部位で当てる
# （案件の階の名前・符号では当てない＝ほかの現場にも同じ決めで効く）。向き: short＝製品が少ない側だけを指す（部材が無い・
# 作れない）、both＝形・位置・天端の質問で、答えで増えるか減るかが形による、over＝数えすぎの側（overcount の項目）。
MARKS = {
    "expected_walls": dict(groups=(f"conv:{ABOVE}",), direction=SHORT, overlap="walls_above"),
    "wall_answer_asks": dict(groups=(f"conv:{ABOVE}",), direction=SHORT, overlap="walls_above"),
    "expected_parapet": dict(groups=(f"conv:{ABOVE}",), direction=SHORT),
    # 伏図の頁の断面の図に壁が 0 枚（2026-11-23 決定 16・台帳 42）: 腰壁・立上り（壁は種類で地上部）。地上の壁の不足と同じ組
    "plan_sections": dict(groups=(f"conv:{ABOVE}",), direction=SHORT, overlap="walls_above"),
    "expected_stairs": dict(groups=(f"conv:{ABOVE}",), direction=SHORT),
    "expected_elevator": dict(groups=(f"conv:{FOUNDATION}",), direction=SHORT),   # EV のピット（PIT は基礎部）
    "expected_equipment": dict(groups=(f"conv:{EQUIPMENT}",), direction=SHORT),
    "floor_coverage": dict(groups=SLAB_GROUPS, direction=SHORT, overlap="floor"),
    "floor_fill": dict(groups=SLAB_GROUPS, direction=SHORT, overlap="floor"),
    "slab_legend": dict(groups=SLAB_GROUPS, direction=BOTH),
    "slab_tops": dict(groups=SLAB_GROUPS, direction=BOTH),
    # 梁の天端・位置の質問は梁の側面（在来）に当てる。床板の底（デッキ・断熱兼用）は梁との取り合いの控除でしか変わらない
    "beam_tops": dict(groups=CONV_ALL, direction=BOTH),
    # 梁のせいの和の書き方（2026-11-23 第 96 回）: 和を後ろの数で読んだ梁の側面の不足（大梁・小梁は地上部・基礎梁は基礎部）
    "beam_depth_sums": dict(groups=CONV_ALL, direction=SHORT),
    # 独立基礎の縦横と寸法線（2026-11-24 第 103 回）・高さ 0 の柱の下の基礎柱（第 102 回。既定で基礎部の行に数える）: 基礎部。
    # 当て先が無いまま「当て先の無い印」に落ちていたのを、第 120 回に足した（試験は見張りを足した時から不合格だった）
    "footing_dims": dict(groups=(f"conv:{FOUNDATION}",), direction=BOTH),
    "column_stubs": dict(groups=(f"conv:{FOUNDATION}",), direction=SHORT),
    "off_grid_beams": dict(groups=CONV_ALL, direction=BOTH),
    "connectivity": dict(groups=CONV_ALL, direction=BOTH),
    "position_drift": dict(groups=CONV_ALL + SLAB_GROUPS, direction=BOTH),
    # 最下階の柱の延ばし方・基礎柱の質問は、柱（種類で部位が地上部）の型枠を変える。基礎の部材（基礎部）は後
    "lowest_columns": dict(groups=(f"conv:{ABOVE}", f"conv:{FOUNDATION}"), direction=BOTH),
    "fallback_formula": dict(groups=CONV_ALL + SLAB_GROUPS, direction=BOTH),
    "fallback_level": dict(groups=CONV_ALL + SLAB_GROUPS, direction=BOTH),
    "discard_symbols": dict(groups=CONV_ALL + SLAB_GROUPS, direction=SHORT, overlap="discards"),
    "discard_columns": dict(groups=CONV_ALL, direction=SHORT, overlap="discards"),
    "discard_answers": dict(groups=CONV_ALL + SLAB_GROUPS, direction=SHORT, overlap="discards"),
    "discard_steel": dict(groups=CONV_ALL + SLAB_GROUPS, direction=SHORT, overlap="discards"),
    "base_slab_candidates": dict(groups=SLAB_GROUPS + (f"conv:{FOUNDATION}",), direction=OVER),
    # 吹抜を覆う床板（2026-11-22 第 66 回の見張り・第 75 回に当て先を足した）: 床板の底の数えすぎ
    "void_slab": dict(groups=SLAB_GROUPS, direction=OVER),
    # 最下階の床より下の梁（2026-11-23 第 92 回）: 区分の移し替えの質問。数えすぎの側（overcount の項目）は地上部の多い差を、
    # 見張りの行（不足の側の量を持たない）は基礎部の少ない差を、同じ量で別々に説明する（移すと両方が同じだけ動く）
    "underfloor_beams": dict(groups=(f"conv:{ABOVE}",), direction=OVER),
    "underfloor_beams:to": dict(groups=(f"conv:{FOUNDATION}",), direction=SHORT),
}
# 区分の移し替えの質問（見張りの行の種類 → 移し先の側の印の種類）。合計は変わらないので見張りの行は不足の量を持たない。
# 移し先の少ない差は、行の数えすぎの量（over_high_m2）で説明する
TRANSFER_KINDS = {"underfloor_beams": "underfloor_beams:to"}
# 区分の振り分け（打放・化粧打放を分けていない）を指す印。量の差ではなく群の中の振り分けの差に当てる
SPLIT_MARKS = {"expected_kind:exposed", "expected_kind:decorative"}
# どこも指さない印（図面一式の不足）。群を覆わない（覆うと、どの差も印が付いたことになり、測りが意味を失う）
BROAD_KINDS = {"drawing_set", "expected_kind"}


def group_of(code: str, location: str | None) -> str:
    return f"conv:{location or ABOVE}" if code in CONVENTIONAL else code


def group_name(key: str) -> str:
    if key.startswith("conv:"):
        return f"在来（普通・打放・化粧打放・曲面）{LOCATION_NAMES.get(key[5:], key[5:])}"
    return CLASS_NAMES.get(key, key)


def _num(value) -> float | None:
    return None if value is None else float(value)


def line_rows(bill: dict, accuracy_rows: list[dict]) -> tuple[list[dict], dict]:
    """元請の㎡の行と製品の帳票の行を（区分・部位）で対にする。製品の行の名前で区分が決まらない行は、捨てずに名前のまま
    別の行にする（黙って 0 にすると、その群が不足に見える）"""
    by_name = {name: code for code, name in CLASS_NAMES.items()}
    rows: dict[tuple, dict] = {}
    not_area = collections.Counter()
    for row in bill.get("rows") or []:
        if row.get("area_m2") is None:
            not_area[row.get("unit") or "?"] += 1
            continue
        code = row.get("class") or "UNCLASSIFIED"
        location = row.get("location") if code in CONVENTIONAL else None
        item = rows.setdefault((code, location), dict(code=code, location=location, labels=[], bill=0.0, product=0.0))
        item["labels"].append(row.get("label"))
        item["bill"] += float(row["area_m2"])
    for row in accuracy_rows or []:
        label = str(row.get("label") or "")
        if row.get("system") is None or label == "合計":
            continue
        name, location_name = label.partition(" ")[::2]
        code = by_name.get(name)
        location = next((k for k, v in LOCATION_NAMES.items() if v == location_name), location_name or None)
        if code is None:
            code, location = f"（製品の行の名前のまま）{label}", None
        elif code not in CONVENTIONAL:
            location = None
        item = rows.setdefault((code, location), dict(code=code, location=location, labels=[], bill=0.0, product=0.0))
        item["product"] += float(row["system"])
    out = []
    for item in rows.values():
        diff = round(item["product"] - item["bill"], 2)
        out.append(dict(item, bill=round(item["bill"], 2), product=round(item["product"], 2), diff=diff,
                        direction=(OVER if diff > 0 else SHORT if diff < 0 else None),
                        ratio=(round(item["product"] / item["bill"], 4) if item["bill"] else None),
                        group=group_of(item["code"], item["location"])))
    out.sort(key=lambda r: (r["group"], -abs(r["diff"])))
    return out, dict(not_area)


def marks_from(detail: list[dict], overcount: list[dict] | None, wall_asks: dict | None) -> list[dict]:
    """見張りの疑いの行（棚の self_flagged.detail）・数えすぎの側の項目・壁の答えから作れなかった区間を、1 つの形の印にする。
    壁の答えの疑いの行は量を持たない（量は案件の設定 wall_answer_asks の階 × 理由の上限）ので、そこから量を足す"""
    asks_high = {}
    for g in (wall_asks or {}).get("groups") or []:
        asks_high.setdefault((g.get("floor"), g.get("code")), [0.0, 0])
        asks_high[(g.get("floor"), g.get("code"))][0] += float(g.get("high_m2") or 0)
        asks_high[(g.get("floor"), g.get("code"))][1] += int(g.get("count") or 0) - int(g.get("sized") or 0)
    over_by_key = {item.get("key"): item for item in overcount or [] if item.get("key")}
    out = []
    for row in detail or []:
        if row.get("state") in ("answered", "resolved", "dismissed"):
            continue   # 片付いた印は差を説明しない
        mark = dict(kind=row.get("kind"), key=row.get("key"), title=row.get("title"), low=_num(row.get("low_m2")),
                    high=_num(row.get("high_m2")), direction=None, from_="watch")
        if mark["kind"] in TRANSFER_KINDS:
            # 棚の記録の見張りの行は数えすぎの量を持たないことがあるので、同じ鍵の数えすぎの項目から量を取る
            source = row if row.get("over_high_m2") is not None else over_by_key.get(row.get("key"), {})
            mark.update(kind=TRANSFER_KINDS[mark["kind"]], key=f"{mark['key']}#to",
                        low=_num(source.get("over_low_m2")), high=_num(source.get("over_high_m2")))
        if mark["kind"] == "wall_answer_asks" and mark["high"] is None and asks_high:
            code = str(mark["key"]).rsplit(":", 1)[-1]
            floor = str(mark["title"]).split("の壁の答え", 1)[0]
            high, unsized = asks_high.get((floor, code), (None, 0))
            if high is not None and not unsized:
                mark["low"], mark["high"] = 0.0, round(high, 2)
            elif high:
                mark["sized_high"] = round(high, 2)   # 一部だけ量が分かる（残りは量の分からない区間）
        out.append(mark)
    for item in overcount or []:
        out.append(dict(kind=item.get("kind"), key=item.get("key") or item.get("kind"), title=item.get("title"),
                        low=_num(item.get("over_low_m2")), high=_num(item.get("over_high_m2")), direction=OVER,
                        from_="overcount"))
    return out


def preference(overlap: str, groups: dict) -> list[str]:
    """量を配る群の順: その組の印の種類の決めの groups の順（最初に見つかった種類の決め）。決めに無い群は名前の順で後ろへ"""
    for g in groups.values():
        for m in g["marks"]:
            if m["overlap"] == overlap:
                order = [k for k in dict.fromkeys(MARKS[m["kind"]]["groups"]) if k in groups]
                return order + sorted(k for k in groups if k not in order)
    return sorted(groups)


def measure(bill: dict, accuracy_rows: list[dict], detail: list[dict], overcount: list[dict] | None = None,
            wall_asks: dict | None = None) -> dict:
    rows, not_area = line_rows(bill, accuracy_rows)
    marks = marks_from(detail, overcount, wall_asks)
    groups: dict[str, dict] = {}
    for r in rows:
        g = groups.setdefault(r["group"], dict(group=r["group"], name=group_name(r["group"]), bill=0.0, product=0.0,
                                               plus=0.0, minus=0.0, marks=[]))
        g["bill"] += r["bill"]
        g["product"] += r["product"]
        g["plus" if r["diff"] > 0 else "minus"] += abs(r["diff"])
    unmapped, broad, split_marks = [], [], []
    for m in marks:
        if m["key"] in SPLIT_MARKS:
            split_marks.append(m)
            continue
        if m["kind"] in BROAD_KINDS:
            broad.append(m)
            continue
        rule = MARKS.get(m["kind"])
        if rule is None:
            unmapped.append(m)
            continue
        direction = m["direction"] or rule["direction"]
        for key in dict.fromkeys(rule["groups"]):
            if key in groups:
                groups[key]["marks"].append(dict(m, direction=direction, overlap=rule.get("overlap") or m["key"]))
    # 量の分かる印の量（上限）は、全部の群を通して 1 回だけ使う（同じ印が 2 つの群を覆わない）。同じ不足を数える組（overlap）は
    # 種類ごとに足してから大きい方（例: 地上の壁の見張り 1 件と、階 × 理由ごとの壁の答えの区間の合計）
    budget_by_kind: dict[str, dict[str, list[float]]] = collections.defaultdict(lambda: collections.defaultdict(lambda: [0.0, 0.0]))
    seen = set()
    for g in groups.values():
        for m in g["marks"]:
            if m["high"] is not None and (m["overlap"], m["key"]) not in seen:
                seen.add((m["overlap"], m["key"]))
                budget_by_kind[m["overlap"]][m["kind"]][0] += m["high"]
                budget_by_kind[m["overlap"]][m["kind"]][1] += m["low"] or 0.0
    remaining = {ov: max(v[0] for v in kinds.values()) for ov, kinds in budget_by_kind.items()}
    lows = {ov: max(v[1] for v in kinds.values()) for ov, kinds in budget_by_kind.items()}
    diffs = {k: round(g["product"] - g["bill"], 2) for k, g in groups.items()}
    sides = {k: (OVER if d > 0 else SHORT if d < 0 else None) for k, d in diffs.items()}
    fits = {k: [m for m in g["marks"] if sides[k] and m["direction"] in (sides[k], BOTH)] for k, g in groups.items()}
    need = {k: abs(d) for k, d in diffs.items()}
    # 印の量は、種類の決めの当て先の順（MARKS の groups の順。床の不足はデッキ・断熱兼用の床の底が先）に配る
    for ov in sorted(remaining):
        for gk in preference(ov, groups):
            if any(m["overlap"] == ov and m["high"] is not None for m in fits[gk]):
                take = min(need[gk], remaining[ov])
                remaining[ov] -= take
                need[gk] -= take
    out_groups = []
    for gk, g in groups.items():
        diff, side, fit = diffs[gk], sides[gk], fits[gk]
        known_sets = sorted({m["overlap"] for m in fit if m["high"] is not None})
        unknown = [m for m in fit if m["high"] is None]
        covered = abs(diff) - need[gk]
        rest = round(need[gk], 2)
        low = sum(lows[ov] for ov in known_sets)
        is_conv = g["group"].startswith("conv:")
        split = round(min(g["plus"], g["minus"]), 2) if is_conv else 0.0
        out_groups.append(dict(
            group=g["group"], name=g["name"], bill=round(g["bill"], 2), product=round(g["product"], 2), diff=diff,
            direction=side, ratio=(round(g["product"] / g["bill"], 4) if g["bill"] else None),
            within_2pct=(abs(diff) <= 0.02 * g["bill"] if g["bill"] else diff == 0),
            marks_fit=len(fit), marks_known_sets=known_sets, marks_low=round(low, 2),
            marks_unknown=len(unknown), covered_m2=round(covered, 2),
            # 覆われない残り＝量の分からない印だけが付いた差（答えで入るかは答えるまで分からない）＋どの印も付かない差
            unknown_only_m2=(rest if unknown else 0.0), unmarked_m2=(0.0 if unknown else rest),
            marks_exceed_gap=bool(side and low > abs(diff)),   # 印の下限が差より大きい（数えすぎの相殺か、見込みの出しすぎ）
            split_m2=split, split_marked=bool(split and split_marks),
            mark_kinds=dict(collections.Counter(m["kind"] for m in fit))))
    out_groups.sort(key=lambda g: -abs(g["diff"]))
    bill_total = round(sum(g["bill"] for g in out_groups), 2)
    product_total = round(sum(g["product"] for g in out_groups), 2)

    def total(key, side=None):
        return round(sum(g[key] for g in out_groups if side is None or g["direction"] == side), 2)

    totals = dict(
        bill=bill_total, product=product_total, diff=round(product_total - bill_total, 2),
        ratio=(round(product_total / bill_total, 4) if bill_total else None),
        short_m2=total("diff", SHORT) * -1, over_m2=total("diff", OVER),
        covered_m2=total("covered_m2"), unknown_only_m2=total("unknown_only_m2"), unmarked_m2=total("unmarked_m2"),
        unmarked_short_m2=total("unmarked_m2", SHORT), unmarked_over_m2=total("unmarked_m2", OVER),
        split_m2=total("split_m2"),
        split_unmarked_m2=round(sum(g["split_m2"] for g in out_groups if not g["split_marked"]), 2),
        groups_within_2pct=sum(1 for g in out_groups if g["within_2pct"]), groups=len(out_groups),
        rows=len(rows), rows_not_area=not_area,
        marks=len(marks), unmapped=len(unmapped), broad=len(broad), split_marks=len(split_marks))
    return dict(totals=totals, groups=out_groups, rows=rows,
                unmapped=[{k: m[k] for k in ("kind", "key", "title")} for m in unmapped],
                broad=[{k: m[k] for k in ("kind", "key", "title")} for m in broad],
                split_marks=[{k: m[k] for k in ("kind", "key", "title")} for m in split_marks])


def from_run(run: dict, bill: dict) -> dict:
    """棚の流しの記録（runs/<時刻>/<案件>.json）から測る。数えすぎの側（overcount）は 2026-11-21 から記録に残す
    （それより前の記録には無い＝その時は「記録に無い」と出す）"""
    summary = run.get("summary") or {}
    answer = summary.get("answer") or {}
    flagged = summary.get("self_flagged") or {}
    result = measure(bill, answer.get("accuracy_rows") or [], flagged.get("detail") or [],
                     flagged.get("overcount"), run.get("wall_answer_asks"))
    result["totals"]["overcount_recorded"] = flagged.get("overcount") is not None
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("bill")
    ap.add_argument("--out")
    args = ap.parse_args()
    run = json.loads(Path(args.run).read_text(encoding="utf-8"))
    bill = json.loads(Path(args.bill).read_text(encoding="utf-8"))
    result = from_run(run, bill)
    print(json.dumps(dict(run=f"{Path(args.run).parent.name}/{Path(args.run).name}", commit=run.get("commit"),
                          totals=result["totals"],
                          groups=[{k: g[k] for k in ("name", "ratio", "diff", "direction", "covered_m2",
                                                     "unknown_only_m2", "unmarked_m2", "marks_unknown",
                                                     "split_m2", "split_marked", "marks_exceed_gap")}
                                  for g in result["groups"]],
                          unmapped=result["unmapped"], broad=[b["key"] for b in result["broad"]]),
                     ensure_ascii=False, indent=1))
    if args.out:
        Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
