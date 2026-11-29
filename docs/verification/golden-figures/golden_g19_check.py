"""正解（truth-v*.json）を Codex の独立照合 G19 の 100 値と照らす（板 T-G2・2026-11-30）。製品のコード・AI を使わない。

G19（`~/reports/autorun/formwork-cad/lanes/guard/G19.md`・codex/guard `e8a3498`）は、truth-v1 から種 202611290019 で
100 値を抜き（`docs/verification/independent-check/sample_golden.py`）、原図と 1 値ずつ照合した（一致 78・不一致 19・保留 3）。
照合の判定（棚の g19-verdicts.json）は G19.md の表を写した物で、この道具は判定を作らない・変えない。

値の行き先（正解の図の id と語の箱で探す）: 正解の値（種類・値）／確認待ち／どちらにも無い（対象外）。
合う（原図と同じ）の数え方:
- G19 で一致: 同じ種類・同じ値のまま正解にある
- G19 で不一致・正しい種類あり（expect_kind）: その種類で正解にある
- G19 で不一致・正解に入れない（expect が "正解に入れない"）: 確認待ちか対象外
- G19 で保留: 原図でも決まらないので、合うの数に入れない。確認待ちへ回った数を別に数える

使い方: python3 -I golden_g19_check.py <truth.json> <棚>/g19-sample.json <棚>/g19-verdicts.json [<出力.json>]
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

NOT_TRUTH = "正解に入れない"


def _key(bbox) -> tuple:
    return tuple(round(float(v), 1) for v in bbox)


def place(truth: dict, figure: str, bbox) -> dict:
    """値の行き先: {"to": "正解", "kind", "value"}／{"to": "確認待ち", "reason"}／{"to": "対象外"}"""
    key = _key(bbox)
    for f in truth["figures"]:
        if f["id"] != figure:
            continue
        for it in f["items"]:
            if _key(it["bbox"]) == key:
                return {"to": "正解", "kind": it["kind"], "value": it["value"]}
        for p in f["pending"]:
            if _key(p["bbox"]) == key:
                return {"to": "確認待ち", "reason": p.get("reason")}
        return {"to": "対象外"}
    return {"to": "対象外"}


def agrees(entry: dict, verdict: dict, where: dict) -> bool | None:
    """原図と合うか。保留は None"""
    v = verdict["verdict"]
    if v == "保留":
        return None
    if v == "一致":
        return where["to"] == "正解" and where["kind"] == entry["item"]["kind"] and where["value"] == entry["item"]["value"]
    if verdict["expect"] == NOT_TRUTH:
        return where["to"] != "正解"
    return where["to"] == "正解" and where["kind"] == verdict["expect"]


def check(truth: dict, sample: list[dict], verdicts: dict) -> dict:
    rows, agree, held_pending = [], 0, 0
    by_number = {v["number"]: v for v in verdicts["verdicts"]}
    for entry in sample:
        verdict = by_number.get(entry["number"], {"verdict": "一致"})   # G19 は不一致・保留だけを挙げ、残りを一致とした
        where = place(truth, entry["figure"], entry["item"]["bbox"])
        ok = agrees(entry, verdict, where)
        agree += ok is True
        held_pending += verdict["verdict"] == "保留" and where["to"] != "正解"
        rows.append({"number": entry["number"], "figure": entry["figure"], "g19": verdict["verdict"],
                     "type": verdict.get("type"), "to": where["to"], "kind": where.get("kind"), "agrees": ok})
    counted = [r for r in rows if r["agrees"] is not None]
    by_type: dict[str, dict[str, int]] = {}
    for r in rows:
        if r["g19"] != "一致":
            t = by_type.setdefault(r["type"] or r["g19"], {"values": 0, "agree": 0, "to_pending": 0})
            t["values"] += 1
            t["agree"] += r["agrees"] is True
            t["to_pending"] += r["to"] != "正解"
    return {"rules_version": truth.get("rules_version"), "values": len(rows), "decidable": len(counted),
            "agree": agree, "disagree": len(counted) - agree, "held": len(rows) - len(counted),
            "held_to_pending": held_pending,
            "lost_agreed": [r["number"] for r in rows if r["g19"] == "一致" and not r["agrees"]],
            "by_type": by_type, "rows": rows}


def main() -> int:
    args = sys.argv[1:]
    if len(args) < 3:
        raise SystemExit((__doc__ or "").split("使い方:")[-1])
    truth, sample, verdicts = (json.loads(Path(a).read_text(encoding="utf-8")) for a in args[:3])
    result = check(truth, sample, verdicts)
    if len(args) > 3:
        Path(args[3]).write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "rows"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
