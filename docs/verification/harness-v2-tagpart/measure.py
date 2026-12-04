"""保存済みの段別記録から支えの部品だけを測る。引数は記録のディレクトリ。"""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from src.services.harness_v2.support_tags import build_support_tags


def load(folder, name):
    with (folder / f"{name}.json").open() as source:
        return json.load(source)


def saved_strokes(strokes, hidden_rows):
    # 保存した配列には実線の頁内番号がない。負の番号 -1, -2, ... はこの配列の順番。
    # 線片を束ねた破線だけは、両端から元の番号と線片ごとの根拠を復元できる。
    groups = defaultdict(list)
    for row in hidden_rows:
        value = row["値"]
        ends = tuple(tuple(p) for p in value["線の端_mm"])
        groups[ends].append(value)
    lines, hidden = [], {}
    for index, stroke in enumerate(strokes, 1):
        source = -index
        if stroke[5]:
            ends = (tuple(stroke[:2]), tuple(stroke[2:4]))
            matches = groups.get(ends, [])
            if len(matches) != 1:
                raise ValueError(f"保存済み破線 {index} の原線が一つに定まらない")
            value = matches[0]
            source = value["原線"][0]
            hidden[source] = value
        lines.append((source, stroke))
    return lines, hidden


def table(headers, rows):
    print("| " + " | ".join(headers) + " |")
    print("|" + "---|" * len(headers))
    for row in rows:
        print("| " + " | ".join(map(str, row)) + " |")
    print()


def cross_id(cross):
    return tuple(sorted(cross["通り"].items()))


def measure(folder):
    bases = load(folder, "S2")["図の土台"]["渡す図"]
    links = load(folder, "S3")["照合"]
    symbols = load(folder, "S4")
    parts = load(folder, "S4-parts")
    old = load(folder, "S5")["records"]
    scopes = {}
    for symbol in symbols["符号"]:
        value = symbol["値"]
        if value["図"] in bases:
            scope = {k: value[k] for k in ("棟", "図", "床の階", "柱の階", "頁番号")}
            scopes[value["図"], value["床の階"]] = {**scope, "頁": symbol["根拠の位置"]["頁"]}

    for (figure, floor), scope in scopes.items():
        prefix = f"S4-{figure}-{floor}"
        part = parts[prefix + ":線"]
        strokes = part["結果"][0]["線"]
        hidden_rows = [r for r in symbols["records"] if r["対象"] == "伏図の破線" and r["値"]["図"] == figure]
        lines, hidden = saved_strokes(strokes, hidden_rows)
        job = {**scope, "番号": prefix, "土台": bases[figure], "線": lines, "破線の根拠": hidden,
               "頼った値": part["頼った値"]}
        # 輪郭として認めて交点付近に残した四角だけを、過去の種類判定の前の形で渡す。
        targets = {"交点の支え", "支えの候補から外した四角"}
        contours = [{**r["値"], "記録": r["番号"], "旧判定": r["対象"]} for r in old
                    if r["対象"] in targets and
                    all(r["値"].get(k) == scope[k] for k in ("図", "床の階", "棟"))]
        result = build_support_tags(job, links, contours=contours)
        print(f"実寸の線 {len(lines)} 本（うち破線 {len(hidden)} 束）、比較した輪郭 {len(contours)} 件。\n")
        write_tables(job, links, result)


def write_tables(job, links, result):
    rows = result["候補"]
    crossings = job["土台"]["交点"]
    kinds = sorted({r["値"].get("種類") or "種類未定" for r in rows})
    by_cross = defaultdict(Counter)
    for row in rows:
        value = row["値"]
        by_cross[cross_id(value["交点"])][value.get("種類") or "種類未定"] += 1

    print("交点番号は第2段の保存配列の順（1始まり）。符号文字の照合番号も第3段の保存配列の順。\n")
    crossing_rows = []
    for i, cross in enumerate(crossings, 1):
        counts = by_cross[cross_id(cross)]
        crossing_rows.append([i, *(counts[kind] for kind in kinds), counts.total()])
    table(["交点番号", *kinds, "計"], crossing_rows)

    groups = defaultdict(Counter)
    for row in rows:
        value = row["値"]
        groups[value.get("種類") or "種類未定"][value["探索結果"]] += 1
    statuses = ("一つ", "複数", "見つからない", "断面の問いが先")
    totals = sum(groups.values(), Counter())
    totals_by_kind = [*sorted(groups.items()), ("計", totals)]
    table(["種類", *statuses, "候補数"], [
        [kind, *(counts[s] for s in statuses), counts.total()] for kind, counts in totals_by_kind
    ])
    unlocated = Counter(r["理由"] for r in rows if r["値"]["探索結果"] == "見つからない")
    table(["探索して見つからなかった主な理由", "件数"], sorted(unlocated.items()) or [("該当なし", 0)])
    print(f"交点待ち {len(result['交点待ち'])} 件。\n")

    old_targets = ("交点の支え", "支えの候補から外した四角")
    contour_rows = []
    for name in ("統合輪郭", "除外輪郭", "残す輪郭"):
        counts = Counter(r.get("輪郭", r)["旧判定"] for r in result[name])
        contour_rows.append([name, *(counts[t] for t in old_targets), counts.total()])
    table(["旧輪郭の扱い", *old_targets, "計"], contour_rows)

    cross_index = {cross_id(c): i for i, c in enumerate(crossings, 1)}
    link_index = {r["番号"]: i for i, r in enumerate(links, 1)}
    # 符号の文字自体は掲載せず、同じ符号の最初の照合番号を照会用に示す。
    symbol_index = {}
    for i, r in enumerate(links, 1):
        symbol_index.setdefault(r["値"]["符号"], i)

    def source(row):
        return next(link_index[n] for n in row["頼った値"] if n in link_index)

    missing_sections = Counter(symbol_index[r["値"]["符号"]] for r in rows if r["値"]["探索結果"] == "断面の問いが先")
    table(["断面待ちの符号（最初の照合番号）", "候補数"], sorted(missing_sections.items()))
    details = []
    for row in rows:
        v = row["値"]
        if v["探索結果"] not in ("複数", "見つからない"):
            continue
        diag = v["探索の内訳"]
        lines = "・".join(f"{kind}{n}本" for kind, n in diag["線種別の原線数"].items()) or "なし"
        details.append((source(row), cross_index[cross_id(v["交点"])], lines,
                        diag["短辺の間隔の対"], diag["長辺の間隔の対"], diag["四辺に線片がある組"],
                        v["四角の数"], row["理由"]))
    table(["照合番号", "交点番号", "付近の線", "短辺の間隔に合う対", "長辺の間隔に合う対",
           "四辺とも線片あり", "一致した四角", "確定できなかった理由"], sorted(details))
    if result["交点待ち"]:
        table(["交点に結べなかった照合番号", "理由"],
              sorted((source(row), row["理由"]) for row in result["交点待ち"]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    measure(parser.parse_args().folder)
