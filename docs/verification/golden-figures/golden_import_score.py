"""黄金の図の組を、数量を作っている取込の道でも採点する（板 T-G1・2026-11-29）。

図の組の点数（golden_score.py）は、図ごとの読み（reading/sections.py・数量の列を変えない）の点数だった。数量を作るのは
取込の別の道（符号の読み・伏図の文字・断面リスト）なので、取込のあとの部材を同じ正解（truth-v1.json）と同じ決まりで
突き合わせ、「数量を作る道が図面の何を正しく読めているか」を測る。

標準の Python だけ。AI も製品のコードも使わない（測る役は道具）。読む物は reimport.sh の置き場（取り込んだままの状態）:
- value-sources.json（API の値の出どころ・部材ごとの縦・横・高さ・天端の 値・状態・頁・枠〈頁の 0〜1〉・文字）
- trial-*.json（取込の記録・部材の名前・部材の枠 source_bbox・符号の文字の位置 input_evidence.label・断面リストの行・取り込んだ頁）
頁の大きさ（回した後の pt）は <棚>/frames/<図面>.json の by_page の size（正解の座標と同じ向き）。

決まり（golden_score.py の採点の版 1 と同じ数え方。違う所だけ書く）:
- 正しく読めた: 製品が言い切った値（状態「記載」「導出」「答え」）が、位置まで正解と合う。
  寸法は値の文字の枠の近く（golden_score.near_margin）の正解の寸法と dim_matches で合う。部材の符号は、取込がその頁で
  読んだ符号の文字の位置（input_evidence.label）の近くの正解の符号が、部材の名前の語（「FP11 (C11)」→ FP11・C11）か
  読んだ文字と同じ。符号の文字を読んでいない部材（位置だけ置いて名前は別の頁から来た柱など）は符号を言い切ったと数えない。
- 仮で正しかった／仮で違った: 製品が仮の状態（「既定」「不明」で値がある・枠だけの読み）で置いた値が、位置まで合う／
  近くに正解があるのに合わない（決定 22・仮の値も採点する）。
- 誤って言い切った（上限）: 言い切った値の近くに正解があるのに、どれとも合わない（golden_score と同じく、近くの正解が
  別の物の値のこともある）。
  符号の文字が、正解の側で「そのほかの符号」（型枠に使わない符号）に分けた文字と同じ位置・同じ文字なら、照合できないに数える。
- 頁だけで合う: 製品の値に頁はあるが位置が無く（断面リストの行・通り間の寸法など）、同じ頁の図の正解に同じ値がある。
  位置が無いので正しくには入れない（どこの値かを図面の上でたどれない）。製品の 1 つの値は正解の 1 つにだけ当てる。
- 黙って落とした: 上のどれでもない。取込の道の質問は頁の位置を持たないので、人に回して値を出さなかった物もここに入る
  （板 T-G1 の (2)。人に回して何も値を出さなかった数は黙って落としたと同じ側に数える）。内訳は「取り込んだ頁」と
  「取り込まなかった頁」。
- 縮尺・通り芯は、取込の道が頁と図ごとの値として残さないので（部材と出どころの表に無い）、正しく読めた 0 で数える
  （未測定ではなく、残していない）。

使い方: python3 -I golden_import_score.py <truth-v1.json> <出力.json> <図面の id>=<reimport.sh の案件の置き場> [...]
  例: ... yellowhat=~/backups/formwork-cad/reimport-yh-20261129/yellowhat gifu-structural=.../reimport-gifu-20261129b/gifu
  出力を golden_score.py --import <出力.json> に渡すと、門の記録の 1 行に golden.import として入る。
"""
from __future__ import annotations

import glob
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from golden_score import _center, _inside, dim_matches, near_margin  # noqa: E402

IMPORT_SCORE_VERSION = 2       # 版 2（2026-11-30・板 T-G2）: 決まりは版 1 と同じ・正解を truth-v2（規則の版 4）に替えた
ASSERTED_STATES = ("stated", "derived", "answer", "answered", "confirmed")
OUTCOMES = ("正しく読めた", "仮で正しかった", "頁だけで合う", "黙って落とした")
LABEL_HALF_PT = 3.0          # 符号の文字の位置（点）を小さな枠にする半幅
VALUE_KEYS = ("width", "depth", "height")


def _nfkc(text: Any) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")))


def name_tokens(name: Any) -> set[str]:
    """部材の名前 → 符号の語（「FP11 (C11)」→ {FP11, C11}・大文字小文字はそのまま＝図面で別の符号）"""
    return {t for t in re.split(r"[^0-9A-Za-z]+", _nfkc(name)) if t}


def _pt_box(box, size) -> tuple[float, float, float, float] | None:
    if not isinstance(box, (list, tuple)) or len(box) != 4 or not size:
        return None
    w, h = size
    x0, y0, x1, y1 = (float(v) for v in box)
    return (min(x0, x1) * w, min(y0, y1) * h, max(x0, x1) * w, max(y0, y1) * h)


def load_case(case_dir: Path) -> dict[str, Any]:
    """reimport.sh の案件の置き場 → 値の出どころ・取込の記録（無ければ止める。黙って 0 にしない）"""
    sources = json.loads((case_dir / "value-sources.json").read_text(encoding="utf-8"))
    trials = sorted(glob.glob(str(case_dir / "trial-p*.json")))
    if not trials:
        raise SystemExit(f"取込の記録（trial-p*.json）が無い: {case_dir}")
    trial = json.loads(Path(trials[-1]).read_text(encoding="utf-8"))
    payload = sources.get("payload") or {}
    if sources.get("code") != 200 or "members" not in payload:
        raise SystemExit(f"値の出どころが読めない: {case_dir}")
    return {"sources": payload["members"], "trial": trial}


def case_claims(case: dict[str, Any], sizes: dict[int, tuple[float, float]]) -> dict[str, Any]:
    """取込のあとの状態 → 頁ごとの、位置のある値（寸法・符号）と位置の無い値（頁だけ）"""
    drawings = {s.get("drawing_id") for m in case["sources"] for s in (m.get("sources") or {}).values()
                if s.get("drawing_id")}
    if len(drawings) > 1:
        raise SystemExit(f"1 つの案件の置き場に図面が {len(drawings)} 枚ある（図面の id ごとに分けて渡す）")
    located: dict[int, list[dict[str, Any]]] = defaultdict(list)
    page_only: dict[int, list[dict[str, Any]]] = defaultdict(list)
    page_only_seen: set[tuple] = set()

    def add_page_only(page, kind, value, key):
        if page is None:
            return
        mark = (int(page), kind, json.dumps(value, ensure_ascii=False), key)
        if mark not in page_only_seen:      # 同じ行の値を部材の数だけ数えない（断面リストの 1 行は 1 つの値）
            page_only_seen.add(mark)
            page_only[int(page)].append({"kind": kind, "value": value})

    for member in case["sources"]:
        for field, src in (member.get("sources") or {}).items():
            value_m = src.get("value_m")
            page = src.get("page")
            if field not in VALUE_KEYS or not isinstance(value_m, (int, float)) or value_m <= 0 or page is None:
                continue
            provisional = src.get("state") not in ASSERTED_STATES
            box = _pt_box(src.get("bbox"), sizes.get(int(page)))
            if box is not None:
                located[int(page)].append({"kind": "寸法", "value": round(value_m * 1000, 3), "box": box,
                                           "provisional": provisional})
            elif not provisional:
                add_page_only(page, "寸法", round(value_m * 1000, 3), src.get("text"))
        level = (member.get("sources") or {}).get("level") or {}
        if level.get("kind") == "level_text" and level.get("text"):
            add_page_only(level.get("page"), "高さの記号", _nfkc(level["text"]), None)
    for members in (case["trial"].get("members") or {}).values():
        for member in members:
            page = member.get("source_page")
            tokens = name_tokens(member.get("name"))
            if page is None or not tokens:
                continue
            size = sizes.get(int(page))
            label = (((member.get("ai_extracted") or {}).get("plan_read") or {}).get("input_evidence") or {}).get("label")
            # 符号を言い切ったと数えるのは、その頁で符号の文字を読んだ部材だけ（柱の位置だけを伏図に置き、名前は
            # 柱芯線図や断面リストから来た部材を、部材の枠の上の符号の読みとは数えない）
            if not (isinstance(label, dict) and isinstance(label.get("x"), (int, float))
                    and isinstance(label.get("y"), (int, float)) and size):
                continue
            x, y = label["x"] * size[0], label["y"] * size[1]
            box = (x - LABEL_HALF_PT, y - LABEL_HALF_PT, x + LABEL_HALF_PT, y + LABEL_HALF_PT)
            located[int(page)].append({"kind": "部材の符号", "tokens": tokens | name_tokens(label.get("text")),
                                       "box": box, "provisional": False})
    for row in (case["trial"].get("schedules") or {}).get("schedules") or []:
        page = row.get("source_page")
        add_page_only(page, "部材の符号", _nfkc(row.get("symbol")), row.get("id"))
        dims = sorted(round(float(row[k]) * 1000, 3) for k in ("width", "depth")
                      if isinstance(row.get(k), (int, float)) and row[k] > 0)
        if len(dims) == 2:
            add_page_only(page, "部材の大きさ", dims, row.get("id"))
    pages = {int(p["page"]) for p in case["trial"].get("plan") or [] if p.get("page") is not None}
    return {"located": located, "page_only": page_only, "pages": pages}


def _same_value(kind: str, product: Any, truth: Any) -> bool:
    if kind == "寸法":
        return isinstance(truth, (int, float)) and dim_matches(product, truth)
    if kind == "部材の大きさ":
        if not isinstance(truth, (list, tuple)) or len(truth) != 2:
            return False
        return all(dim_matches(p, t) for p, t in zip(product, sorted(float(v) for v in truth)))
    if kind == "部材の符号":
        return product == _nfkc(truth)
    if kind == "高さの記号":
        return bool(_nfkc(truth)) and _nfkc(truth) in product
    return False


def score_figure(golden: dict[str, Any], claims: dict[str, Any] | None, in_scope: set[str]) -> dict[str, Any]:
    frame = golden["frame"]
    page = int(golden["page"])
    truth = [t for t in golden.get("items") or [] if t["kind"] in in_scope]
    imported = claims is not None and page in claims["pages"]
    located = [c for c in (claims or {"located": {}})["located"].get(page, []) if _inside(_center(c["box"]), frame)]
    outcome: dict[int, str] = {}
    verdicts: Counter = Counter()
    for c in sorted(located, key=lambda c: c["provisional"]):   # 言い切った値を先に当てる
        margin = near_margin(c["box"])
        near = [(i, t) for i, t in enumerate(truth)
                if t["kind"] == c["kind"] and _inside(_center(t["bbox"]), c["box"], margin)]
        if c["kind"] == "寸法":
            same = [(i, t) for i, t in near if isinstance(t.get("value"), (int, float)) and dim_matches(c["value"], t["value"])]
        else:
            same = [(i, t) for i, t in near if _nfkc(t.get("value")) in c["tokens"]]
        free = [(i, t) for i, t in same if i not in outcome]
        label = "仮で正しかった" if c["provisional"] else "正しく読めた"
        if free:
            cx, cy = _center(c["box"])
            i, _ = min(free, key=lambda h: (_center(h[1]["bbox"])[0] - cx) ** 2 + (_center(h[1]["bbox"])[1] - cy) ** 2)
            outcome[i] = label
            verdict = "合う"
        elif same:
            verdict = "合う（同じ正解に重ねて）"
        elif c["kind"] == "部材の符号" and any(
                _nfkc(t.get("text")) in c["tokens"] and _inside(_center(t["bbox"]), c["box"], margin)
                for t in golden.get("items") or [] if t["kind"] not in in_scope):
            verdict = "照合できない（正解では型枠に使わない符号）"
        elif near:
            verdict = "仮で違った" if c["provisional"] else "誤って言い切った"
        else:
            verdict = "照合できない"
        verdicts[f"{c['kind']}:{verdict}"] += 1
    if claims is not None:
        pool = list(claims["page_only"].get(page, []))
        for i, t in enumerate(truth):
            if i in outcome:
                continue
            for j, c in enumerate(pool):
                if c["kind"] == t["kind"] and _same_value(t["kind"], c["value"], t.get("value")):
                    outcome[i] = "頁だけで合う"
                    del pool[j]
                    break
    for i in range(len(truth)):
        outcome.setdefault(i, "黙って落とした")
    counts = Counter(outcome.values())
    by_kind: dict[str, Counter] = defaultdict(Counter)
    for i, t in enumerate(truth):
        by_kind[t["kind"]][outcome[i]] += 1
    return {"id": golden["id"], "case": golden.get("case"), "kind": golden.get("kind"), "page": page,
            "values": len(truth), "imported_page": imported, "counts": {k: counts.get(k, 0) for k in OUTCOMES},
            "by_value_kind": {k: dict(v) for k, v in sorted(by_kind.items())}, "claims": dict(verdicts)}


def _empty() -> dict[str, Any]:
    return {"figures": 0, "values": 0, "counts": Counter(), "dropped_in_imported": 0, "claims": Counter()}


def _add(total: dict[str, Any], row: dict[str, Any]) -> None:
    total["figures"] += 1
    total["values"] += row["values"]
    total["counts"].update(row["counts"])
    total["dropped_in_imported"] += row["counts"]["黙って落とした"] if row["imported_page"] else 0
    total["claims"].update(row["claims"])


def _finish(total: dict[str, Any]) -> dict[str, Any]:
    c, claims = total["counts"], total["claims"]
    return {"figures": total["figures"], "values": total["values"],
            "correct_share": round(c["正しく読めた"] / total["values"], 4) if total["values"] else None,
            "correct": c["正しく読めた"], "provisional_correct": c["仮で正しかった"],
            "provisional_wrong": sum(v for k, v in claims.items() if k.endswith("仮で違った")),
            "wrongly_asserted_upper": sum(v for k, v in claims.items() if k.endswith("誤って言い切った")),
            "page_only_matches": c["頁だけで合う"], "silently_dropped": c["黙って落とした"],
            "dropped_in_imported_pages": total["dropped_in_imported"],
            "dropped_in_pages_not_imported": c["黙って落とした"] - total["dropped_in_imported"],
            "claims": dict(sorted(claims.items()))}


def frame_sizes(golden_dir: Path, source: str) -> dict[int, tuple[float, float]]:
    frames = json.loads((golden_dir / "frames" / f"{source}.json").read_text(encoding="utf-8"))
    return {int(p): tuple(v["size"]) for p, v in (frames.get("by_page") or {}).items() if v.get("size")}


def score(truth: dict[str, Any], cases: dict[str, dict[str, Any]], sizes: dict[str, dict[int, tuple]]) -> dict[str, Any]:
    in_scope = {k for k, numbers in (truth.get("pickup") or {}).items() if numbers}
    claims = {source: case_claims(case, sizes[source]) for source, case in cases.items()}
    rows = [score_figure(g, claims.get(g["source"]), in_scope)
            for g in truth["figures"] if g.get("status") == "規則で付けた"]
    total, by_kind, by_case = _empty(), defaultdict(_empty), defaultdict(_empty)
    by_value_kind: dict[str, Counter] = defaultdict(Counter)
    for row in rows:
        _add(total, row)
        _add(by_kind[row["kind"]], row)
        _add(by_case[row["case"]], row)
        for k, v in row["by_value_kind"].items():
            by_value_kind[k].update(v)
    return {"import_score_version": IMPORT_SCORE_VERSION, "truth_rules_version": truth.get("rules_version"),
            "in_scope_kinds": sorted(in_scope),
            "sources": sorted(cases), "imported_pages": {s: sorted(c["pages"]) for s, c in claims.items()},
            "total": _finish(total), "by_figure_kind": {k: _finish(v) for k, v in sorted(by_kind.items())},
            "by_case": {k: _finish(v) for k, v in sorted(by_case.items())},
            "by_value_kind": {k: {o: v.get(o, 0) for o in OUTCOMES} for k, v in sorted(by_value_kind.items())},
            "figures": rows}


def main() -> int:
    args = sys.argv[1:]
    if len(args) < 3 or any("=" not in a for a in args[2:]):
        raise SystemExit((__doc__ or "").split("使い方:")[-1])
    truth_path = Path(args[0]).expanduser()
    truth = json.loads(truth_path.read_text(encoding="utf-8"))
    cases, sizes = {}, {}
    for arg in args[2:]:
        source, folder = arg.split("=", 1)
        cases[source] = load_case(Path(folder).expanduser())
        sizes[source] = frame_sizes(truth_path.parent, source)
    result = score(truth, cases, sizes)
    Path(args[1]).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({"total": result["total"], "by_case": {k: {x: v[x] for x in ("correct", "page_only_matches",
                      "silently_dropped", "wrongly_asserted_upper")} for k, v in result["by_case"].items()}},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
