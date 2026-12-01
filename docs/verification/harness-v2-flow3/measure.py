"""保存した支えと部材の形から、原図や数量を出力せず件数を数える。"""

import argparse
import json
from collections import Counter
from pathlib import Path


def read(path):
    with path.open() as handle:
        return json.load(handle)


def stage_summary(directory, stage):
    data = read(directory / f"{stage}.json")
    gate = data["gate"]
    quests = [q for q in data["questions"] if q["状態"] in ("開いている", "直す待ち")]
    items = [
        q for parent in quests for q in parent.get("項目", [parent])
        if q["状態"] in ("開いている", "直す待ち")
    ]
    locations = Counter(
        (q["見せる図"]["頁"], q["理由"])
        for q in quests if (q.get("見せる図") or {}).get("頁") is not None
    )
    beams = data["梁"]
    result = {
        "門": gate["門"],
        "終了値": int((directory / f"{stage}.status").read_text()),
        "門の測定": {name: data["通しの測定"][name] for name in ("決まった", "全部", "割合", "手拾い")},
        "後で詰める": dict(gate["後で詰める"]),
        "上流がずれる原因": dict(gate["上流がずれる原因"]),
        "梁の確定": [sum(row["状態"] == "確定" for row in beams), len(beams)],
        "未確定の梁の理由": dict(Counter(row["理由"] for row in beams if row["状態"] != "確定")),
        "人への問い": len(quests),
        "問いの理由": dict(Counter(q["理由"] for q in quests)),
        "確認項目": len(items),
        "確認項目の理由": dict(Counter(q["理由"] for q in items)),
        "同じ頁と理由の最多": max(locations.values(), default=0),
        "手拾いの採用": sum(
            row["状態"] == "手拾い" and bool(row["値"].get("手拾い"))
            for row in data["records"] if isinstance(row["値"], dict)
        ),
    }
    if stage == "S5":
        conditions = gate["Q8 の照会条件"]
        result.update({
            "両端の支えを確かめた梁": gate["梁の両端に支えがある"],
            "両端の面を観測した梁": gate["両端の面を観測した梁"],
            "未確定の梁の上流の理由": dict(Counter(
                row["値"].get("上流の梁の理由") or "記録なし" for row in beams if row["状態"] != "確定"
            )),
            "未確定の端の理由": dict(Counter(
                reason for row in beams if row["状態"] != "確定"
                for reason in row["値"]["端ごとの確認待ち"].values() if reason
            )),
            "Q8 の照会条件の評価": sum(conditions.values()),
            "Q8 の照会条件": conditions,
            "Q8": data["通しの測定"]["内訳"]["Q8"],
            "支えの状態ごとの数": dict(Counter(row["状態"] for row in data["支え"])),
        })
    else:
        result["門の項目別"] = {
            name: gate[name] for name in (
                "線の長さと寸法の文字が 20 mm 以内", "全部の面の辺に接する物がある",
                "平面図の建具の記号の数＝建具表の個数",
            )
        }
        result["部材の形の確定"] = {
            kind: [sum(row["状態"] == "確定" for row in data[kind]), len(data[kind])]
            for kind in ("支え", "梁", "床", "壁")
        }
        result["階段と小物の形の確定"] = dict(Counter(
            row["対象"] for row in data["records"]
            if row["対象"] in ("階段の形", "小物の形") and row["状態"] == "確定"
        ))
        result["Q9"] = data["通しの測定"]["内訳"]["Q9"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    before = {
        stage: {
            name: value[name] for name in ("門", "決まった", "全部", "人への問い")
        }
        for stage in ("S0", "S1", "S2", "S3", "S4")
        if (value := read(args.directory / f"{stage}-測定.json"))
    }
    results = {stage: stage_summary(args.directory, stage) for stage in ("S5", "S6")}
    print(json.dumps({**before, **results}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
