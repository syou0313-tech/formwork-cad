"""段の出力の量を数え、図面の中身を出さずに比較する。"""

import argparse
import ast
import filecmp
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


def encoded(value, *, sort_keys=False):
    return json.dumps(value, ensure_ascii=False, sort_keys=sort_keys).encode("utf-8")


def entries(value):
    if isinstance(value, list):
        return enumerate(value)
    if isinstance(value, dict):
        return value.items()
    return ()


def evidence_type(key, value):
    if isinstance(value, str):
        if value.startswith("data:image/") or (
            len(value) >= 128
            and any(word in key for word in ("画像", "image", "png"))
            and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", value)
        ):
            return "画像の内容"
    if isinstance(value, (list, dict)) and value:
        if key in {"資料", "読み直し資料", "根拠資料"}:
            return "問いの資料"
        if key in {
            "線の端点_紙pt", "線の端_mm", "面から面までの線_mm",
            "原線の端点_紙pt", "端点_紙pt", "線の端_紙pt", "両端_紙pt",
            "辺_mm", "見える線_mm", "補った線_mm",
        } or (
            key in {"segments", "lines", "線"}
            and isinstance(value, list)
            and isinstance(value[0], (list, dict))
        ):
            return "線の座標欄"
    return None


def collect_evidence(row, counters):
    if isinstance(row, dict):
        for key, value in row.items():
            kind = evidence_type(key, value)
            if kind is not None:
                data = encoded(value, sort_keys=True)
                counters[kind][(len(data), hashlib.sha256(data).digest())] += 1
            collect_evidence(value, counters)
    elif isinstance(row, list):
        for value in row:
            collect_evidence(value, counters)


def source_labels(directory):
    labels = set()
    for path in directory.glob("*.py"):
        node = ast.parse(path.read_text(encoding="utf-8"))
        labels.update(
            part.value
            for part in ast.walk(node)
            if isinstance(part, ast.Constant) and isinstance(part.value, str)
        )
    return labels


def record_kind(field, row, labels):
    if field == "records":
        target = row.get("対象", "対象なし")
        name = target if isinstance(target, str) and target in labels else "図面ごとの対象名"
        return f"{row.get('手', row.get('段', '?'))} / {name}"
    if field == "questions":
        return f"問い / {row.get('入力の型', row.get('種類', '型なし'))}"
    return f"問いの記録 / {row.get('元の型', '型なし')}"


def breakdown(path, labels):
    with path.open(encoding="utf-8") as stream:
        result = json.load(stream)
    fields = {}
    kinds = defaultdict(Counter)
    evidence = defaultdict(Counter)
    for field, value in result.items():
        if isinstance(value, (dict, list)):
            size = 2 + 2 * max(len(value) - 1, 0)
            for key, row in entries(value):
                row_size = len(encoded(row))
                size += row_size + (len(encoded(key)) + 2 if isinstance(value, dict) else 0)
                if field in {"records", "questions", "質問の記録"}:
                    group = kinds[record_kind(field, row, labels)]
                    group["件数"] += 1
                    group["バイト"] += row_size
                collect_evidence(row, evidence)
        else:
            size = len(encoded(value))
        fields[field] = {
            "件数": len(value) if isinstance(value, (list, dict)) else 1,
            "バイト": size,
        }
    framing = 3 + 2 * max(len(result) - 1, 0) + sum(len(encoded(key)) + 2 for key in result)
    if framing + sum(item["バイト"] for item in fields.values()) != path.stat().st_size:
        raise ValueError("出力の書式と内訳の数え方が一致しません")
    return {
        "ファイルのバイト": path.stat().st_size,
        "欄名と区切りのバイト": framing,
        "欄": dict(sorted(fields.items(), key=lambda item: -item[1]["バイト"])),
        "記録の種類の数": len(kinds),
        "記録の種類の上位20": dict(sorted(kinds.items(), key=lambda item: -item[1]["バイト"])[:20]),
        "資料の繰り返し": {
            kind: {
                "出現件数": sum(counts.values()),
                "異なる内容の件数": len(counts),
                "全バイト": sum(size * count for (size, _), count in counts.items()),
                "初出以外のバイト": sum(size * (count - 1) for (size, _), count in counts.items()),
            }
            for kind in ("画像の内容", "線の座標欄", "問いの資料")
            for counts in (evidence[kind],)
        },
    }


def normalize(value, path, ignored):
    if isinstance(value, dict):
        for key, item in value.items():
            parent = path[-1] if path else None
            if (
                key == "時刻"
                and parent == "差し替え"
                and isinstance(item, str)
                and re.fullmatch(r"\d{4}-\d\d-\d\dT[0-9:.]+\+00:00", item)
            ) or (
                key == "秒"
                and (path[-2:] in {("試行", "[]"), ("AI の試行", "[]")} or parent == "AI の答え")
                and {"型", "頁", "成功"} <= value.keys()
                and type(item) in (float, int)
            ):
                value[key] = None
                ignored[".".join((*path, key))] += 1
            else:
                normalize(item, (*path, key), ignored)
    elif isinstance(value, list):
        for row in value:
            normalize(row, (*path, "[]"), ignored)


def same_value(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same_value(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(same_value(a, b) for a, b in zip(left, right))
    if type(left) is float:
        return left.hex() == right.hex()
    return left == right


def receipt_order_change(left, right):
    if not isinstance(left, list) or not isinstance(right, list):
        return None
    try:
        left_ids = [row["記録"]["番号"] for row in left]
        right_ids = [row["記録"]["番号"] for row in right]
    except (KeyError, TypeError):
        return None
    if not all(isinstance(number, str) for number in left_ids + right_ids):
        return None
    identifiers = set(left_ids)
    if len(left_ids) != len(right_ids) or len(identifiers) != len(left_ids) or identifiers != set(right_ids):
        return None
    right_by_id = dict(zip(right_ids, right))
    if not all(same_value(row, right_by_id[number]) for number, row in zip(left_ids, left)):
        return None
    return sum(a != b for a, b in zip(left_ids, right_ids))


def compare(left, right):
    if filecmp.cmp(left, right, shallow=False):
        return {"差のある欄": [], "除外した時刻と所要時間": [{}, {}], "バイト一致": True}
    ignored = [Counter(), Counter()]
    loaded = []
    for path, counts in zip((left, right), ignored):
        with path.open(encoding="utf-8") as stream:
            value = json.load(stream)
        normalize(value, (), counts)
        loaded.append(value)
    old, new = loaded
    changed = [
        key for key in sorted(old.keys() | new.keys())
        if key not in old or key not in new or not same_value(old[key], new[key])
    ]
    comparison = {
        "差のある欄": changed,
        "除外した時刻と所要時間": ignored,
        "バイト一致": False,
    }
    if "質問の記録" in changed:
        moved = receipt_order_change(old.get("質問の記録"), new.get("質問の記録"))
        if moved:
            comparison["質問の記録で同じ番号の値は一致し順序だけが異なる件数"] = moved
    return comparison


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(required=True, dest="action")
    size = actions.add_parser("size")
    size.add_argument("file", type=Path)
    size.add_argument(
        "--source", type=Path,
        default=Path(__file__).resolve().parents[3] / "backend/src/services/harness_v2",
    )
    comparison = actions.add_parser("compare")
    comparison.add_argument("before", type=Path)
    comparison.add_argument("after", type=Path)
    args = parser.parse_args()
    result = breakdown(args.file, source_labels(args.source)) if args.action == "size" else compare(args.before, args.after)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(result.get("差のある欄")))


if __name__ == "__main__":
    raise SystemExit(main())
