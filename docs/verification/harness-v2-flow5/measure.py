"""支えの引き渡しと問いを、保存された段の記録から数える。"""

import argparse
import json
from collections import Counter
from pathlib import Path


def read(directory, name):
    return json.loads((directory / f"{name}.json").read_text(encoding="utf-8"))


def measure(directory, previous):
    stages = {
        f"S{i}": read(directory, f"S{i}-測定")
        for i in range(7)
    }
    result = read(directory, "S5")
    beams = result["梁"]
    confirmed = [r for r in beams if r["値"].get("上流の梁の状態") == "確定"]
    attached = [r for r in confirmed if r["状態"] == "確定"
                and all(r["値"]["両端の支え"].values())]
    if result["gate"]["梁の両端に支えがある"] != [len(attached), len(beams)]:
        raise ValueError("支えの記録と出口の検算数が一致しません")
    questions = [q for q in result["questions"] if q["状態"] == "開いている"]
    page_reason = Counter((q["見せる図"]["頁"], q["理由"]) for q in questions
                          if (q.get("見せる図") or {}).get("頁") is not None)
    contours = Counter(r["理由"] for r in result["支え"] if r["対象"] == "支えの輪郭の観測")
    supports = {r["番号"]: r for r in result["支え"] if r["対象"] == "交点の支え"}
    waiting_supports = Counter(
        supports[n]["理由"]
        for beam in confirmed
        for side, reason in beam["値"]["端ごとの確認待ち"].items()
        if reason == "種類か位置が未確定"
        for n in beam["値"]["端の候補"][side]
        if n in supports and supports[n]["状態"] != "確定"
    )
    checks = Counter(result["gate"]["Q8 の照会条件"])
    shape = read(directory, "S6")
    beam_shapes = [r for r in shape["records"] if r["対象"] == "梁の形"]
    handpicked = [r["値"] for r in shape["records"] if r["状態"] == "手拾い"]
    before = read(previous, "S5")
    before_beams = before["梁"]
    before_confirmed = [r for r in before_beams if r["値"].get("上流の梁の状態") == "確定"]
    return {
        "終了値": {stage: int((directory / f"{stage}.status").read_text()) for stage in stages},
        "前回と同じ原本": before["原本の指紋"] == result["原本の指紋"],
        "段": {stage: {key: row[key] for key in ("門", "決まった", "全部", "人への問い", "手拾い")}
              for stage, row in stages.items()},
        "前の梁": {
            "支えに渡った": len(before_beams), "線と符号が確定": len(before_confirmed),
            "両端の支えを確定": sum(r["状態"] == "確定" for r in before_confirmed),
        },
        "梁": {
            "支えに渡った": len(beams), "線と符号が確定": len(confirmed), "両端の支えを確定": len(attached),
            "確定の割合": round(100 * len(attached) / len(confirmed), 2) if confirmed else None,
            "両端の面は観測したが未確定": Counter(
                r["理由"] for r in confirmed if r["状態"] != "確定" and r["値"].get("支えの面の観測")
            ),
            "照合理由": Counter(r["理由"] for r in beams if r["状態"] != "確定"),
            "線と符号が確定した梁の端別の理由": Counter(
                reason for r in confirmed for reason in r["値"]["端ごとの確認待ち"].values() if reason
            ),
            "種類か位置待ちの端が参照する支えの理由（延べ）": waiting_supports,
            "未確定の上流の理由": Counter(r["値"]["上流の梁の理由"] for r in beams
                                         if r["値"]["上流の梁の状態"] != "確定"),
            "柱面に頼る梁": sum(bool(r["値"].get("支えの記録")) for r in beams),
            "柱面を引き継いだ支え": sum(bool(r["値"].get("符号段の柱面")) for r in result["支え"]),
            "確定した支え": sum(r["状態"] == "確定" for r in supports.values()),
        },
        "開いた問い": len(questions), "問いの内訳": Counter(q["理由"] for q in questions),
        "同頁同理由の最大": max(page_reason.values(), default=0),
        "束ねる前の個別の確認": result["gate"]["束ねる前の開いた確認項目"],
        "輪郭の保留": contours,
        "照会": {
            "条件の評価": sum(checks.values()), "内訳": checks,
            "支えの種類を尋ねた回数": result["gate"]["Q8 の呼び出し回数"],
            "採用": sum(r.get("AI の問い", {}).get("状態") == "閉じた" for r in result["支え"]),
            "回答後の保留理由": Counter(
                r["AI の試行"][-1]["検算"] or r["AI の試行"][-1]["形"]
                for r in result["支え"] if r.get("AI の問い", {}).get("状態") == "人の確認待ち"
            ),
        },
        "梁の形": {
            "全部": len(beam_shapes), "確定": sum(r["状態"] == "確定" for r in beam_shapes),
            "保留理由": Counter(r["理由"] for r in beam_shapes if r["状態"] != "確定"),
        },
        "手拾いの採用": sum(v.get("数量") is not None or bool(v.get("手拾い")) for v in handpicked),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("previous", type=Path)
    args = parser.parse_args()
    print(json.dumps(measure(args.directory, args.previous), ensure_ascii=False, indent=2))
