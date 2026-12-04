"""第3段と第5段で保存した記録から、比較用の件数だけを書き出す。"""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from src.services.harness_v2 import pipeline
from src.services.harness_v2.pipeline_stream import read_rows, stage_io


def measure(out):
    with stage_io():
        foundation = pipeline.read_json(out / "S2.json")
        lists = pipeline.read_json(out / "S3.json")
        supports = pipeline.read_json(out / "S5.json")
        section_questions = [
            row for row in read_rows(lists, "questions")
            if row.get("問い") == "この符号の断面を教えてください"
        ]
        grids = {
            drawing: {name for axis in data.get("通り芯_mm", {}).values() for name in axis}
            for drawing, data in foundation["図の土台"]["渡す図"].items()
        }
        section_ids = {q["番号"] for q in section_questions}
        grid_questions = {
            row["問いの番号"] for row in read_rows(lists, "照合")
            if row["問いの番号"] in section_ids
            and row["値"]["符号"] in grids.get(row["値"]["図"], ())
        }
        classification = Counter(
            row["状態"] for row in read_rows(supports, "questions")
            if row.get("問い") == "この符号は何の部材ですか"
        )
        by_kind = defaultdict(Counter)
        columns = Counter()
        support_types = {}
        unbound = Counter()
        for row in read_rows(supports, "records"):
            value = row.get("値") or {}
            if row["対象"] == "支え符号の交点待ち":
                unbound[value["種類"]] += 1
            if row["対象"] != "交点の支え":
                continue
            located = bool(value.get("位置_mm") and value.get("外周_mm"))
            kind = value.get("種類")
            support_types[row["番号"]] = kind
            if kind == "柱":
                columns[row["状態"]] += 1
                if located:
                    columns["位置と外周あり"] += 1
            if value.get("探索結果") not in {"一つ", "複数", "断面の問いが先", "見つからない"}:
                continue
            counts = by_kind[kind]
            counts["候補"] += 1
            counts[value["探索結果"]] += 1
            counts["位置と外周あり"] += located
            counts["位置の確認待ち"] += not located
            if located:
                sides = value["四辺の原線"]
                assert len(sides) == 4 and all(sides)
                counts["四辺の原線あり"] += 1
                counts["人が答えた断面から位置決定"] += value.get("断面の出どころ") == "人"
        beams = Counter()
        total_beams = 0
        pairs = Counter()
        for row in read_rows(supports, "梁"):
            total_beams += 1
            v = row["値"]
            beams[row["状態"]] += 1
            ends = list((v.get("両端の支え") or {}).values())
            if len(ends) == 2 and all(ends) and len(set(ends)) == 2:
                beams["異なる両端の番号あり"] += 1
            observation = v.get("支えの面の観測") or (v if v.get("支えの面_mm") else {})
            if observation:
                observed_ends = list(observation["両端の支え"].values())
                assert len(observed_ends) == 2 and all(observed_ends) and len(set(observed_ends)) == 2
                assert observation["支えの面_mm"] and observation["内法の長さ_mm"] > 0
                beams["両端の番号・支持面・正の実測内法あり"] += 1
                kinds = sorted(support_types[number] or "種類の確認待ち" for number in observed_ends)
                pairs["・".join(kinds)] += 1
                if row["状態"] != "確定":
                    beams["うち数量の採用待ち"] += 1
                    if v.get("区分の配置待ち"):
                        beams["うち第4段で区分の配置待ち"] += 1
        gate = supports["gate"]
        assert gate["両端の面を観測した梁"] == [sum(pairs.values()), total_beams]
        assert gate["梁の両端に支えがある"] == [beams["確定"], total_beams]
        return {
            "門": gate["門"],
            "上流がずれる原因": gate["上流がずれる原因"],
            "後で詰める": gate["後で詰める"],
            "第3段の断面の問い": len(section_questions),
            "うち開いている": sum(row["状態"] == "開いている" for row in section_questions),
            "うち同じ図の通り芯と同名の問い": len(grid_questions),
            "積算の種類を聞く問い": classification,
            "符号から起こした交点の支え": dict(by_kind),
            "符号を交点に結べず別に確認": unbound,
            "柱の支え": columns,
            "支えの種類をAIに聞く候補": gate["Q8 の照会条件"].get("照会", 0),
            "支えの種類をAIに聞いた回数": gate["Q8 の呼び出し回数"],
            "梁の両端に支えがある": gate["梁の両端に支えがある"],
            "梁の記録": beams,
            "両端で実測した支えの種類": pairs,
            "梁の確認待ちの内訳": gate["梁の確認待ちの内訳"],
        }


def ring_key(points):
    """同じ単位の頂点列を、先頭・末尾・回り順にかかわらず照合する。"""
    ring = tuple(map(tuple, points))
    if ring[0] == ring[-1]:
        ring = ring[:-1]
    return min(
        path[i:] + path[:i]
        for path in (ring, ring[::-1])
        for i in range(len(path))
    )


def column_inventory(out):
    columns = Counter()
    confirmed = Counter()
    with stage_io():
        saved = pipeline.read_json(out / "S5.json")
        for row in read_rows(saved, "支え"):
            value = row["値"]
            if (row["対象"] != "交点の支え" or value.get("種類") != "柱"
                    or not value.get("位置_mm") or not value.get("外周_mm")):
                continue
            scope = tuple(value.get(k) for k in ("棟", "図", "床の階", "柱の階"))
            key = (scope, ring_key(value["外周_mm"]))
            columns[key] += 1
            if row["状態"] == "確定":
                confirmed[key] += 1
    return columns, confirmed


def compare_columns(before, after):
    old, old_confirmed = column_inventory(before)
    new, new_confirmed = column_inventory(after)
    return {
        "変更前に位置と外周を持つ柱": old.total(),
        "同じ棟・図・階・外周に残る柱": (old & new).total(),
        "変更後に同じ位置で確認できない柱": (old - new).total(),
        "変更前に位置と外周が確定した柱": old_confirmed.total(),
        "同じ位置で確定を維持した柱": (old_confirmed & new_confirmed).total(),
        "同じ位置で確定を維持できなかった柱": (old_confirmed - new_confirmed).total(),
        "変更後に別の位置で増えた柱": (new - old).total(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--compare-columns", type=Path, metavar="変更前", help="柱の外周の変更前後の照合だけを行う")
    args = parser.parse_args()
    result = compare_columns(args.compare_columns, args.out) if args.compare_columns else measure(args.out)
    print(json.dumps(result, ensure_ascii=False, indent=2))
