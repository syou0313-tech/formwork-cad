"""黄金の図の組の採点（板 T-G0 の (3)・2026-11-29）。製品の読取の出力（golden_read.py）を、規則で付けた正解
（golden_truth.py）と突き合わせ、3 つの数（正しく読めた値の割合・黙って落とした数・誤って言い切った数）を出す。

標準の Python だけ。AI も製品のコードも使わない（測る役は道具。作る役の説明で数を変えない）。決まりは AI を流す前に
決めて試験（test_golden_score.py）で固めた。決まりを変えたら SCORE_VERSION を上げ、前の版の数と並べて書く。

数える物（正解の側・1 つの値は 1 つの区分）:
- 対象は、正解を付けた図（status「規則で付けた」）の、拾う物の一覧の番号が付く種類の値（truth の pickup が空の
  「そのほかの符号」は型枠に使わないので外す）。確認待ちの値は数えない。
- 正しく読めた: 製品が言い切った値（状態「導出」の候補の寸法・確定した縮尺・読んだ図の通り芯の名前）が正解と合う。
- 推奨が合う: 製品が質問にして、推奨の寸法・借りた縮尺が正解と合う（人に回したの内訳）。
- 人に回した: 製品の質問の枠が値を覆う（形の質問は寸法・部材の符号・部材の大きさだけを覆う。通りの切り出し・図の
  質問は図のすべての種類を覆う）。
- 理由つきで外した: 製品が「柱・そのほか」と読んで外した形の枠が値を覆う（形の質問と同じ種類だけ）。
- 黙って落とした: 上のどれでもない。内訳は「読んだ図の中」（製品がその図を読んだのに値を拾わず、何も残さない）と
  「読まなかった図」（製品がその図に読む部品を当てなかった。頁の台帳の理由は値ごとでないので、ここでは数えない）。
言い切った側（製品の値・1 つの値は 1 つの区分）:
- 合う／誤って言い切った（近くに正解の寸法があるのにどれとも合わない＝上限。近くの寸法が別の物の寸法のこともある）／
  照合できない（近くに正解の寸法が無い・図に正解の縮尺が無い・通り芯の名前が正解の組に無い）。

合う: 寸法は |製品 − 正解| ≤ max(10mm, 正解の 3%)。縮尺は 1/N を 1pt の mm（N × 25.4 / 72）にして 3% の中。
近い: 製品の形の枠を max(30pt, 形の長い辺の半分) だけ広げた中に、正解の文字の枠の中心がある。
図への割り当て: 製品の図・形・質問の枠の中心が、黄金の図の枠の中にある（同じ図面・同じ頁）。

使い方: python3 -I golden_score.py <truth-v1.json> <read-v1.json> <出力.json> [--history <読んだ製品の commit> [--note <文>]
        [--import <golden_import_score.py の出力> <取り込んだ製品の commit>]]
  --history を付けると、3 つの数を答えの棚の記録（answer-shelf の results の履歴）へ 1 行足す（門が数を追う・板 T-G0 の (G)。
  手で書かない）。形: {"at_utc","stamp","commit","mode":"golden","note","cases":[],"golden":{"correct_ratio","silent_drop",
  "false_assert","targets","harness"?,"import"?}}。harness・import は道ごとの数（板 T-G1・history_line の説明）
"""
from __future__ import annotations

import datetime
import json
import re
import subprocess
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

SCORE_VERSION = 2
# 版 2（2026-11-30・板 T-G2）: 採点の決まりは版 1 と同じ。正解を truth-v2（golden_truth.py の規則の版 4・Codex の独立照合 G19 の
# 型ごとに直した）に替えた。版 1 の数（truth-v1）とは対象の数と中身が違うので、前の行と並べる時は版をそろえる。結果と記録の行に
# 正解の規則の版（truth_rules_version）を書く
DIM_ABS_TOL_MM = 10
DIM_REL_TOL = 0.03
SCALE_REL_TOL = 0.03
NEAR_MIN_PT = 30.0
NEAR_SHARE = 0.5
PT_MM = 25.4 / 72
SHAPE_KINDS = ("寸法", "部材の符号", "部材の大きさ")      # 形の質問・外した形が覆う種類
WIDE_REASONS = ("reader_failed", "invalid_crop", "figure_not_read")  # 通りの切り出し・図の質問
WIDTH_KEYS = ("thickness_mm", "length_mm")
OUTCOMES = ("正しく読めた", "推奨が合う", "人に回した", "理由つきで外した", "黙って落とした")


def _center(box) -> tuple[float, float]:
    return ((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)


def _inside(point, box, margin: float = 0.0) -> bool:
    return box[0] - margin <= point[0] <= box[2] + margin and box[1] - margin <= point[1] <= box[3] + margin


def near_margin(box) -> float:
    return max(NEAR_MIN_PT, NEAR_SHARE * max(box[2] - box[0], box[3] - box[1]))


def dim_matches(product: float, truth: float) -> bool:
    return abs(product - truth) <= max(DIM_ABS_TOL_MM, DIM_REL_TOL * abs(truth))


def scale_mm_per_pt(text: str) -> float | None:
    m = re.fullmatch(r"\s*1\s*/\s*(\d+(?:\.\d+)?)\s*", str(text))
    return float(m.group(1)) * PT_MM if m else None


def _box(item: dict[str, Any], key: str = "page_bbox"):
    box = (item.get("evidence") or {}).get(key)
    if box is None or len(box) != 4:
        return None
    return tuple(float(v) for v in box)


def _grid_names(names) -> set[str]:
    out = set()
    for name in names or []:
        if name:
            out.update(part for part in str(name).split("-") if part)
    return out


def product_layer(read_page: dict[str, Any]) -> dict[str, Any]:
    """read_document の 1 頁の結果 → 図・言い切った寸法・推奨の寸法・覆う枠"""
    figures = []
    for figure in (read_page.get("pages") or {}).get(str(read_page.get("page")), {}).get("figures") or []:
        if figure.get("figure_bbox"):
            figures.append(figure)
    asserted, suggested, covers = [], [], []
    for item in read_page.get("candidates") or []:
        box = _box(item)
        if box is None:
            continue
        for key in (*WIDTH_KEYS, "height_mm"):
            if isinstance(item.get(key), (int, float)):
                asserted.append({"value": float(item[key]), "box": box, "key": key})
    for item in read_page.get("questions") or []:
        reason = item.get("reason")
        box = _box(item)
        if box is None and reason in WIDE_REASONS:
            box = _box(item, "crop_bbox")
        if box is None:
            continue
        wide = reason in WIDE_REASONS
        covers.append({"box": box, "margin": 0.0 if wide else near_margin(box), "kinds": None if wide else SHAPE_KINDS,
                       "outcome": "人に回した"})
        for key in ("suggested_thickness_mm", "suggested_length_mm", "suggested_height_mm"):
            if isinstance(item.get(key), (int, float)):
                suggested.append({"value": float(item[key]), "box": box, "key": key})
    for item in read_page.get("excluded") or []:
        box = _box(item)
        if box is not None:
            covers.append({"box": box, "margin": near_margin(box), "kinds": SHAPE_KINDS, "outcome": "理由つきで外した"})
    return {"figures": figures, "asserted": asserted, "suggested": suggested, "covers": covers}


def score_figure(golden: dict[str, Any], layer: dict[str, Any], in_scope: set[str]) -> dict[str, Any]:
    frame = golden["frame"]
    truth = [t for t in golden.get("items") or [] if t["kind"] in in_scope]
    figures = [f for f in layer["figures"] if _inside(_center(f["figure_bbox"]), frame)]
    read = [f for f in figures if f.get("status") == "read"]
    mine = lambda rows: [r for r in rows if _inside(_center(r["box"]), frame)]  # noqa: E731
    asserted, suggested, covers = mine(layer["asserted"]), mine(layer["suggested"]), mine(layer["covers"])
    outcome: dict[int, str] = {}
    claims: Counter = Counter()
    dims = [(i, t) for i, t in enumerate(truth) if t["kind"] == "寸法" and isinstance(t.get("value"), (int, float))]
    for rows, label, is_claim in ((asserted, "正しく読めた", True), (suggested, "推奨が合う", False)):
        for row in rows:
            margin = near_margin(row["box"])
            near = [(i, t) for i, t in dims if _inside(_center(t["bbox"]), row["box"], margin)]
            hits = [(i, t) for i, t in near if i not in outcome and dim_matches(row["value"], t["value"])]
            if hits:
                cx, cy = _center(row["box"])
                i, _ = min(hits, key=lambda h: (_center(h[1]["bbox"])[0] - cx) ** 2 + (_center(h[1]["bbox"])[1] - cy) ** 2)
                outcome[i] = label
                verdict = "合う"
            elif near:
                verdict = "誤って言い切った"
            else:
                verdict = "照合できない"
            if is_claim:
                claims[f"寸法:{verdict}"] += 1
            elif verdict == "誤って言い切った":
                claims["寸法:仮で違った"] += 1      # 推奨（仮の値）が近くの正解のどれとも合わない（板 T-G1・決定 22）
    scales = [(i, s) for i, t in enumerate(truth) if t["kind"] == "縮尺"
              for s in [scale_mm_per_pt(t.get("value"))] if s is not None]
    for figure in read:
        value = figure.get("mm_per_page_point")
        if not isinstance(value, (int, float)):
            continue
        confirmed = bool(figure.get("scale_confirmed"))
        hit = [(i, s) for i, s in scales if abs(value - s) <= SCALE_REL_TOL * s]
        for i, _ in hit:
            if outcome.get(i) != "正しく読めた":
                outcome[i] = "正しく読めた" if confirmed else "推奨が合う"
        if confirmed:
            claims["縮尺:" + ("合う" if hit else "誤って言い切った" if scales else "照合できない")] += 1
    names = set().union(*(_grid_names(f.get("grids")) for f in read)) if read else set()
    truth_grids = {str(t["value"]) for t in truth if t["kind"] == "通り芯"}
    for i, t in enumerate(truth):
        if t["kind"] == "通り芯" and i not in outcome and str(t["value"]) in names:
            outcome[i] = "正しく読めた"
    for name in names:
        claims["通り芯:" + ("合う" if name in truth_grids else "照合できない")] += 1
    for i, t in enumerate(truth):
        if i in outcome:
            continue
        point = _center(t["bbox"])
        for cover in sorted(covers, key=lambda c: c["outcome"] != "人に回した"):
            if (cover["kinds"] is None or t["kind"] in cover["kinds"]) and _inside(point, cover["box"], cover["margin"]):
                outcome[i] = cover["outcome"]
                break
        else:
            outcome[i] = "黙って落とした"
    counts = Counter(outcome.values())
    by_kind: dict[str, Counter] = defaultdict(Counter)
    for i, t in enumerate(truth):
        by_kind[t["kind"]][outcome[i]] += 1
    dropped_where = "読んだ図の中" if read else "読まなかった図"
    return {"id": golden["id"], "case": golden.get("case"), "kind": golden.get("kind"), "values": len(truth),
            "product_figures": len(figures), "read_figures": len(read),
            "counts": {k: counts.get(k, 0) for k in OUTCOMES}, "dropped_where": dropped_where,
            "by_value_kind": {k: dict(v) for k, v in sorted(by_kind.items())}, "claims": dict(claims)}


def _add(total: dict[str, Any], row: dict[str, Any]) -> None:
    total["figures"] += 1
    total["values"] += row["values"]
    for k in OUTCOMES:
        total["counts"][k] += row["counts"][k]
    total["dropped_in_read_figures"] += row["counts"]["黙って落とした"] if row["dropped_where"] == "読んだ図の中" else 0
    for k, v in row["claims"].items():
        total["claims"][k] += v


def _empty() -> dict[str, Any]:
    return {"figures": 0, "values": 0, "counts": Counter(), "dropped_in_read_figures": 0, "claims": Counter()}


def _finish(total: dict[str, Any]) -> dict[str, Any]:
    c = total["counts"]
    wrong = sum(v for k, v in total["claims"].items() if k.endswith("誤って言い切った"))
    return {"figures": total["figures"], "values": total["values"],
            "correct_share": round(c["正しく読めた"] / total["values"], 4) if total["values"] else None,
            "correct": c["正しく読めた"], "silently_dropped": c["黙って落とした"],
            "dropped_in_read_figures": total["dropped_in_read_figures"],
            "dropped_in_unread_figures": c["黙って落とした"] - total["dropped_in_read_figures"],
            "wrongly_asserted_upper": wrong, "to_people": c["人に回した"] + c["推奨が合う"],
            "suggestion_matches": c["推奨が合う"], "excluded_with_reason": c["理由つきで外した"],
            # 板 T-G1 の (2): 仮の値（推奨）も採点し、人に回して値を出さなかった数は黙って落としたと同じ側に数える
            "provisional_correct": c["推奨が合う"],
            "provisional_wrong": sum(v for k, v in total["claims"].items() if k.endswith("仮で違った")),
            "silent_with_no_value_to_people": c["黙って落とした"] + c["人に回した"],
            "claims": dict(sorted(total["claims"].items()))}


def score(truth: dict[str, Any], reads: dict[str, Any]) -> dict[str, Any]:
    in_scope = {k for k, numbers in (truth.get("pickup") or {}).items() if numbers}
    layers: dict[tuple[str, int], dict[str, Any]] = {}
    for source, pages in (reads.get("reads") or {}).items():
        for page, read in pages.items():
            layers[(source, int(page))] = product_layer({**read, "page": int(page)})
    empty = {"figures": [], "asserted": [], "suggested": [], "covers": []}
    rows, missing = [], []
    for golden in truth["figures"]:
        if golden.get("status") != "規則で付けた":
            continue
        key = (golden["source"], int(golden["page"]))
        if key not in layers:
            missing.append(golden["id"])
        rows.append(score_figure(golden, layers.get(key, empty), in_scope))
    total, by_kind, by_case = _empty(), defaultdict(_empty), defaultdict(_empty)
    by_value_kind: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        _add(total, row)
        _add(by_kind[row["kind"]], row)
        _add(by_case[row["case"]], row)
        for k, v in row["by_value_kind"].items():
            by_value_kind[k].update(v)
    return {"score_version": SCORE_VERSION, "truth_rules_version": truth.get("rules_version"),
            "in_scope_kinds": sorted(in_scope), "pages_not_read": missing,
            "total": _finish(total), "by_figure_kind": {k: _finish(v) for k, v in sorted(by_kind.items())},
            "by_case": {k: _finish(v) for k, v in sorted(by_case.items())},
            "by_value_kind": {k: {o: v.get(o, 0) for o in OUTCOMES} for k, v in sorted(by_value_kind.items())},
            "figures": rows, "run": reads.get("run")}


HISTORY = Path(__file__).resolve().parent.parent / "answer-shelf" / "results" / "history.jsonl"


def history_line(result: dict[str, Any], commit: str, note: str | None, at: datetime.datetime,
                 imported: dict[str, Any] | None = None, import_commit: str | None = None) -> dict[str, Any]:
    """答えの棚の履歴の 1 行（shelf.py の行と同じ at_utc・stamp・commit・mode・note・cases を持つ）。

    golden の上の 4 つ（correct_ratio・silent_drop・false_assert・targets）は、採点の版 1 の図ごとの読みの数のまま
    （門が前の行と比べ続けられるように意味を変えない）。板 T-G1 の (2) の道ごとの数は golden.harness（図ごとの読み・
    commit は行の commit）と golden.import（取込の道・golden_import_score.py の出力・commit は取り込んだ製品）に書く。
    どちらも 仮で正しかった・仮で違った を分け、人に回して値を出さなかった数は silent_drop に入れる。
    """
    total = result["total"]
    golden = {"correct_ratio": total["correct_share"], "silent_drop": total["silently_dropped"],
              "false_assert": total["wrongly_asserted_upper"], "targets": total["values"],
              "score_version": result["score_version"]}
    if result.get("truth_rules_version") is not None:
        golden["truth_rules_version"] = result["truth_rules_version"]
    if "provisional_wrong" in total:
        golden["harness"] = {"correct": total["correct"], "correct_ratio": total["correct_share"],
                             "provisional_correct": total["provisional_correct"],
                             "provisional_wrong": total["provisional_wrong"],
                             "false_assert": total["wrongly_asserted_upper"],
                             "silent_drop": total["silent_with_no_value_to_people"],
                             "excluded_with_reason": total["excluded_with_reason"], "targets": total["values"]}
    if imported is not None:
        it = imported["total"]
        golden["import"] = {"commit": import_commit, "correct": it["correct"], "correct_ratio": it["correct_share"],
                            "provisional_correct": it["provisional_correct"],
                            "provisional_wrong": it["provisional_wrong"], "false_assert": it["wrongly_asserted_upper"],
                            "silent_drop": it["silently_dropped"], "page_only": it["page_only_matches"],
                            "targets": it["values"], "import_score_version": imported["import_score_version"],
                            "sources": imported.get("sources")}
        if imported.get("truth_rules_version") is not None:
            golden["import"]["truth_rules_version"] = imported["truth_rules_version"]
    return {"at_utc": at.isoformat(timespec="seconds"), "stamp": at.strftime("%Y%m%dT%H%M%SZ"), "commit": commit,
            "mode": "golden", "note": note, "cases": [], "golden": golden}


def append_history(path: Path, line: dict[str, Any]) -> None:
    path.parent.mkdir(exist_ok=True)
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(line, ensure_ascii=False) + "\n")


def _full_commit(commit: str) -> str:
    full = subprocess.run(["git", "rev-parse", "--verify", f"{commit}^{{commit}}"], capture_output=True, text=True,
                          cwd=Path(__file__).resolve().parent)
    if full.returncode != 0:
        raise SystemExit(f"知らない commit: {commit}")
    return full.stdout.strip()


def main() -> int:
    args = sys.argv[1:]
    commit = note = imported = import_commit = None
    if "--history" in args:
        i = args.index("--history")
        commit = _full_commit(args[i + 1])
        del args[i:i + 2]
    if "--import" in args:      # --import <golden_import_score.py の出力> <取り込んだ製品の commit>
        i = args.index("--import")
        imported = json.loads(Path(args[i + 1]).read_text(encoding="utf-8"))
        import_commit = _full_commit(args[i + 2])
        del args[i:i + 3]
    if "--note" in args:
        i = args.index("--note")
        note = args[i + 1]
        del args[i:i + 2]
    truth = json.loads(Path(args[0]).read_text())
    reads = json.loads(Path(args[1]).read_text())
    result = score(truth, reads)
    Path(args[2]).write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print(json.dumps({"total": result["total"], "pages_not_read": result["pages_not_read"]}, ensure_ascii=False))
    if commit:
        append_history(HISTORY, history_line(result, commit, note, datetime.datetime.now(datetime.timezone.utc),
                                             imported, import_commit))
        print(f"記録: {HISTORY.name} に 1 行（mode golden）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
