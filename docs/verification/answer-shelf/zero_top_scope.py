"""天端を読めないまま 0 で置いた部材（計算から外す部材）を、DB の写しから製品のコードを使わずに数える（答えの棚の道具・読むだけ）。

2026-11-28・読取のハーネスの段 1 の (3)（作業指示書 W4）。製品は計算の入口（value_sources.placed_zero_tops）で、この部材だけを
計算から外す。外れる部材の数と、今の採用の面積（外れる前の値）を、写しごとに・案件ごとに出す。部材の名前は出さない。
  python3 -I zero_top_scope.py <写し .sql.gz>[:<案件の id>] [...]
数え方（製品と独立に書く）: 削除・手動の固定・承認の凍結の無い部材のうち、中心の高さがちょうど 0、読みの記録（ai_extracted）に
中身があり、高さの読み（level_source）が無いか unresolved、読取確認の天端の値（input_review.level_value_m）が無く、
人が中心の高さを今の 0 にした操作の記録（取り消していない UPDATE）も無い物。
"""
import collections
import gzip
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wall_build_check import _unescape  # noqa: E402

TABLES = ("public.floors", "public.members", "public.operation_logs")


def read(path):
    tables = {name: [] for name in TABLES}
    mode = None
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if line.startswith("COPY public."):
                name = line.split()[1]
                mode = name if name in TABLES else None
                cols = line[line.index("(") + 1:line.index(")")].split(", ")
                continue
            if line.startswith("\\."):
                mode = None
                continue
            if mode:
                tables[mode].append(dict(zip(cols, (_unescape(v) for v in line.rstrip("\n").split("\t")))))
    return tables


def _json(raw):
    try:
        value = json.loads(raw) if raw not in (None, "") else None
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _true(raw):
    return raw in ("t", "true", "True")


def set_to_zero_by_a_person(logs):
    """人が中心の高さを 0 にした部材の番号（取り消した操作と、取り消しの行は数えない）"""
    undone = {row.get("undone_log_id") for row in logs if row.get("undone_log_id")}
    found = set()
    for row in logs:
        if (row.get("target_table") != "members" or row.get("action_type") != "UPDATE" or not row.get("user_id")
                or row.get("undone_log_id") or row.get("id") in undone):
            continue
        new, old = _json(row.get("new_value")) or {}, _json(row.get("old_value")) or {}
        if new.get("pos_z") is not None and float(new["pos_z"]) == 0 and (old.get("pos_z") is None or float(old["pos_z"]) != 0):
            found.add(row.get("target_id"))
    return found


def read_from_drawing(ai):
    """図面から読んだ部材か（製品の value_sources.was_read と同じ項目を見る: 高さ・寸法の読み・断面リスト・伏図の根拠・
    符号の文字・位置・寸法の読み。名前・確からしさ・図面の文字の候補だけの記録は読みに数えない）"""
    def filled(value):
        return value not in (None, "", {}, [])
    evidence = ai.get("input_evidence") if isinstance(ai.get("input_evidence"), dict) else {}
    plan = ai.get("plan_read") if isinstance(ai.get("plan_read"), dict) else {}
    return (any(filled(ai.get(key)) for key in ("derived", "level_source", "height_source", "schedule_evidence"))
            or filled(plan.get("input_evidence"))
            or any(filled(evidence.get(key)) for key in ("field_readings", "placement", "source_text")))


def left_at_zero(member, by_person):
    if _true(member.get("is_deleted")) or _true(member.get("is_locked")) or _true(member.get("is_locked_by_approval")):
        return False
    if member.get("pos_z") in (None, "") or float(member["pos_z"]) != 0:
        return False
    ai = _json(member.get("ai_extracted")) or {}
    if not read_from_drawing(ai) or ai.get("level_source") not in (None, "unresolved"):
        return False
    review = (_json(member.get("properties")) or {}).get("input_review") or {}
    return review.get("level_value_m") is None and member["id"] not in by_person


def scope(path, project=None):
    tables = read(path)
    floors = {row["id"]: row["project_id"] for row in tables["public.floors"]}
    by_person = set_to_zero_by_a_person(tables["public.operation_logs"])
    out = collections.defaultdict(lambda: {"members": 0, "with_area": 0, "area_m2": 0.0, "types": collections.Counter()})
    for member in tables["public.members"]:
        pid = floors.get(member["floor_id"])
        if (project and pid != project) or not left_at_zero(member, by_person):
            continue
        row = out[pid]
        row["members"] += 1
        row["types"][member["type"]] += 1
        area = member.get("formwork_area_sfcgal") or member.get("formwork_area")
        if area not in (None, "") and float(area) > 0:
            row["with_area"] += 1
            row["area_m2"] += float(area)
    return out


def main(args):
    for arg in args:
        path, _, project = arg.partition(":")
        found = scope(path, project or None)
        rows = [{"members": r["members"], "with_area": r["with_area"], "area_m2": round(r["area_m2"], 2),
                 "types": dict(sorted(r["types"].items()))} for _, r in sorted(found.items())]
        print(json.dumps({"snapshot": Path(path).name, "project": "given" if project else "*", "projects": len(rows),
                          "members": sum(r["members"] for r in rows), "with_area": sum(r["with_area"] for r in rows),
                          "area_m2": round(sum(r["area_m2"] for r in rows), 2), "by_project": rows}, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
