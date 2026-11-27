"""部材の値の「出どころ」が DB にどこまで残っているかを、製品のコードを使わずに数える（読むだけ）。

製品の部品（backend/src/services/value_sources.py）と部材ごと・値ごとに突き合わせるための独立の数え方。
答えの棚（shelf.py）が流すたびに使う。単独でも使える:
  python3 evidence_coverage.py <postgres のコンテナ> <DB 名> <案件の id> [--rows <出力先（repo の外）>]

数え方（1 部材につき 縦・横・高さの 3 つの値と天端の高さを別々に見る。決まりは docs/plans/2026-11-24-evidence-and-materials.md）
  reading … 今の値が、同じ項目の読み（field_readings）と同じで、その読みに文字と頁の中の位置がある
  schedule / schedule_manual … 今の値が、断面リストの行のその項目と同じ（頁だけ）／行が人の入力
  reading_text・level_text … 文は残るが位置が無い
  storey_height・beam_bay・grid_span … 階の高さ・梁の区画・通り芯の間から（元の値への参照が無い）
  watch_fix・human_reason・made_from_answer … 見張りの答え・人の入力（理由あり）・答えから作った部材
  default … 天端が「既定: …」の文で置かれた
  box_only・human_auto・made_unrecorded・none … 弱い（枠だけ・理由の無い人の入力・答えの記録が無い・出どころなし）
部材は 4 つの値のうち一番弱い組に入れる（記載 → 答え → 途中まで → 既定 → 弱い）。「根拠が正しい」ことは測らない。

2026-11-24 第 114 回の数え方からの直し（第 115 回）: 既定を弱いの後ろに置いていたので、弱い値を持つ部材が既定に隠れていた
（岐阜の弱い 325 部材・4,368.84㎡ → 625 部材・8,207.62㎡）。読みと断面リストとの一致を項目を見ずに数えていた。
通り芯の間を縦と横の両方に数えていた。備考に見張りが足した文を、人の理由に数えていた。見張りの直しのせいを見ていなかった。
"""
import argparse
import json
import subprocess
from collections import Counter, defaultdict

STRENGTH = {"reading": 0, "watch_fix": 1, "human_reason": 1, "made_from_answer": 1,
            "reading_text": 2, "level_text": 2, "schedule": 2, "grid_span": 2, "beam_bay": 2, "storey_height": 2,
            "default": 3,
            "schedule_manual": 4, "box_only": 4, "human_auto": 4, "made_unrecorded": 4, "none": 4}
GROUP = ("stated", "answer", "partial", "default", "weak")
GROUP_JA = ("記載", "答え", "途中まで", "既定", "弱い")
FIELDS = ("width", "depth", "height", "level")
BEAMS = {"GIR", "BEM", "FGB"}

MEMBERS_SQL = """select json_build_object('id', m.id, 'name', m.name, 'type', m.type, 'width', m.width, 'depth', m.depth,
    'height', m.height, 'pos_z', m.pos_z, 'ai', case when m.ai_extracted is null then null else m.ai_extracted::jsonb - 'pdf_text_candidates'
    - 'reading_observation' end, 'props', m.properties, 'bbox', m.source_bbox)
    from members m join floors f on f.id = m.floor_id
    where f.project_id = '{pid}' and not coalesce(m.is_deleted, false);"""
SETTINGS_SQL = "select coalesce(settings::jsonb, '{{}}'::jsonb) from projects where id = '{pid}';"
LOGS_SQL = """select json_build_array(target_id, action_type,
        json_build_object('width', old_value->'width', 'depth', old_value->'depth', 'height', old_value->'height', 'z', old_value->'pos_z'),
        json_build_object('width', new_value->'width', 'depth', new_value->'depth', 'height', new_value->'height', 'z', new_value->'pos_z'))
    from operation_logs a
    where project_id = '{pid}' and target_table = 'members' and user_id is not null and undone_log_id is null
      and action_type in ('UPDATE', 'INSERT')
      and not exists (select 1 from operation_logs u where u.undone_log_id = a.id) order by seq;"""


def near(a, b):
    ok = [x for x in (a, b) if isinstance(x, (int, float)) and not isinstance(x, bool)]
    return len(ok) == 2 and abs(a - b) < 0.0006


def upper(z, h):
    return None if z is None else z + (h or 0) / 2


def reasoned(review):
    """人が書いた備考があるか（「読取確認: 原文」と、見張りが足した文は除く）"""
    for part in str((review or {}).get("note") or "").split(" ／ "):
        part = part.strip()
        if part and not part.startswith("読取確認:") and not part.endswith("見張りで直した）") \
                and not part.endswith("（見張りの答えで作った）"):
            return True
    return False


def classify(member, fixes, created, answers, history):
    """部材 1 つの、値ごとの出どころの符号"""
    ai, props = member["ai"] or {}, member["props"] or {}
    review = props.get("input_review") or {}
    kind, got = member["type"], {}
    evidence, derived = ai.get("input_evidence") or {}, ai.get("derived") or {}
    plan = (ai.get("plan_read") or {}).get("input_evidence") or {}
    place = evidence.get("placement") or {}
    along = {"X": "width", "Y": "depth"}.get(place.get("direction"))
    by_person = "human_reason" if reasoned(review) else "human_auto"
    top = upper(member["pos_z"], member["height"])

    def value_in(snapshot, field):
        return upper(snapshot.get("z"), snapshot.get("height")) if field == "level" else snapshot.get(field)

    def later(field, value):
        """取込の値でない値: 人の変更 → 答えから作った → 人が足した → 枠だけ → 無し"""
        if any(a == "UPDATE" and near(value_in(new, field), value) and not near(value_in(old, field), value) for a, old, new in history):
            return by_person
        if ai:
            return "none"
        if props.get("wall_answer"):
            answer = answers.get(props["wall_answer"].get("key")) or {}
            return "made_from_answer" if answer.get("by") and answer.get("at") else "made_unrecorded"
        if props.get("watch_fill"):
            if member["id"] not in created:
                return "made_unrecorded"
            record, shot = created[member["id"]]
            before = upper(shot.get("pos_z"), shot.get("height")) if field == "level" else shot.get(field)
            if near(before, value):
                return "made_from_answer" if record.get("by") and record.get("at") else "made_unrecorded"
        if any(a == "INSERT" and near(value_in(new, field), value) for a, _old, new in history):
            return by_person
        return "box_only" if member["bbox"] else "none"

    def read(field, value):
        # 取込の値のまま。同じ項目の読み・断面リストの行・階の高さ・梁の区画・通り芯の間・枠の順
        names = {field}
        if kind in BEAMS:
            names = ({"height", "depth"} if field == "height" else {"length_m"} if field == along else
                     {"width"} if along else {"length_m", "width"})
        elif kind == "WAL" and field != "height":
            names = {"width", "depth"} if along and field != along else {"length_m", "width", "depth"}
        hits = [r for r in evidence.get("field_readings") or []
                if r.get("field") in names and r.get("source_text") and near(r.get("canonical_value"), value)]
        if any(r.get("bbox_2d") for r in hits):
            return "reading"
        row = ai.get("schedule_evidence") or {}
        dims = row.get("dimensions_m") or {}
        if kind in ("SLB", "SLA"):
            cells = [dims.get("width")] if field == "height" else []
        elif kind == "WAL":
            cells = [] if field in ("height", along) else [dims.get("width")]
        elif kind in BEAMS:
            cells = [dims.get("depth"), dims.get("height")] if field == "height" else [] if field == along else [dims.get("width")]
        else:
            cells = [dims.get(field)]
        if any(near(c, value) for c in cells):
            return "schedule_manual" if row.get("is_manual") else "schedule"
        if hits:
            return "reading_text"
        if field == "height" and ai.get("height_source") == "floor_elevation":
            return "storey_height"
        if kind in ("SLB", "SLA") and field != "height" and (plan.get("bay") or {}).get("source") == "beams":
            return "beam_bay"
        if (kind in BEAMS or kind == "WAL") and field == along and place.get("from_grid") and place.get("to_grid"):
            return "grid_span"
        return "box_only" if member["bbox"] else "none"

    for field in ("width", "depth", "height"):
        value = member[field]
        if value is None:
            continue
        if value <= 0:
            got[field] = "none"
        elif ai and near(value, derived.get(field)):
            got[field] = read(field, value)
        elif any(near((e.get("after_dims") or {}).get(field, e.get("after_height") if field == "height" else None), value) for _r, e in fixes):
            got[field] = "watch_fix"
        else:
            got[field] = later(field, value)

    moved = [e for _r, e in fixes if (e.get("after") or {}).get("level_reference") == "top"
             and not near((e.get("before") or {}).get("level_value_m"), e["after"].get("level_value_m"))]
    stated = str((plan.get("level") or {}).get("source_text") or "").strip()
    if top is None:
        got["level"] = "none"
    elif any(near(e["after"].get("level_value_m"), top) for e in moved):
        got["level"] = "watch_fix"
    elif ai and ai.get("level_source") != "unresolved" and (
            near(member["pos_z"], derived.get("pos_z")) or near(top, upper(derived.get("pos_z"), derived.get("height")))):
        if not stated and ai.get("level_source") == "basis_candidate_top":
            stated = str(plan.get("source_text") or "").strip()
        got["level"] = "default" if stated.startswith("既定") else "level_text" if stated else "none"
    else:
        got["level"] = later("level", top)
        basis = {"top": 0, "center": 0.5, "bottom": 1}.get(review.get("level_reference"))
        if got["level"] in ("none", "box_only") and basis is not None and isinstance(review.get("level_value_m"), (int, float)):
            if near(review["level_value_m"] + basis * (member["height"] or 0), top):
                got["level"] = by_person      # 取込が高さを決められず、読取確認で人が高さの基準を入れた
    return got


def worst(got):
    return GROUP[max((STRENGTH[kind] for kind in got.values()), default=4)]


def measure(ask, pid):
    """ask(sql) は psql -At の出力（1 行 1 つの JSON）を返す関数。部材の番号 → {値: 符号, "group": 組}"""
    rows = lambda sql: [json.loads(line) for line in ask(sql.format(pid=pid)).splitlines() if line.strip()]
    settings = rows(SETTINGS_SQL)[0]
    fixes, created, logs = defaultdict(list), {}, defaultdict(list)
    for record in settings.get("watch_fixes") or []:
        if record.get("undone_at"):
            continue
        for entry in record.get("members") or []:
            fixes[entry.get("id")].append((record, entry))
        for entry in record.get("created") or []:
            created[entry.get("id")] = (record, entry.get("snapshot") or {})
    for target, action, old, new in rows(LOGS_SQL):
        logs[target].append((action, old, new))
    found = {}
    for member in rows(MEMBERS_SQL):
        got = classify(member, fixes.get(member["id"], []), created, settings.get("wall_answers") or {}, logs.get(member["id"], []))
        found[member["id"]] = {**got, "group": worst(got), "name": member["name"], "type": member["type"],
                               "placed_zero": left_at_zero(member, got)}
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


def left_at_zero(member, got):
    """天端が読めないまま 0 で置かれ、人の答えも無い部材（印の無い既定・読取のハーネスの合格の線は 0）。
    読みの記録が何も無い部材（値だけで入れた部材）の 0 は数えない（2026-11-28・W4 の (3)。製品はこの部材を計算から外す）"""
    ai = member.get("ai") or {}
    return (got.get("level") in ("none", "box_only") and member.get("pos_z") is not None and float(member["pos_z"]) == 0.0
            and ai.get("level_source") in (None, "unresolved")
            and read_from_drawing(ai))


def summary(found, areas):
    """組ごとの部材の数と㎡（areas は部材の番号 → 採用の面積の文字か None）"""
    from decimal import Decimal
    out = {}
    for group in GROUP:
        ids = [i for i, row in found.items() if row["group"] == group]
        out[group] = {"members": len(ids), "area_m2": str(sum((Decimal(str(areas[i])) for i in ids if areas.get(i) is not None), Decimal(0)))}
    return out


def compare(found, product):
    """製品の答え（API の members）との違い: 片方にしか無い部材・値ごとの符号の違い・組の違い"""
    theirs = {row["id"]: {**{f: s["kind"] for f, s in row["sources"].items()}, "group": row["group"]} for row in product}
    differs = []
    for key in sorted(set(found) | set(theirs)):
        mine = {f: v for f, v in (found.get(key) or {}).items() if f in (*FIELDS, "group")}
        if mine != theirs.get(key):
            differs.append({"id": key, "independent": found.get(key), "product": theirs.get(key)})
    return differs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("container"), parser.add_argument("db"), parser.add_argument("project")
    parser.add_argument("--rows")
    args = parser.parse_args()

    def ask(sql):
        return subprocess.run(["docker", "exec", "-i", args.container, "psql", "-U", "postgres", "-d", args.db, "-At"],
                              input=sql, capture_output=True, text=True, check=True).stdout

    found = measure(ask, args.project)
    areas = dict(line.split("|", 1) for line in ask(f"""select m.id, coalesce(case when m.is_locked then m.formwork_area end,
        m.formwork_area_sfcgal, m.formwork_area)::text from members m join floors f on f.id = m.floor_id
        where f.project_id = '{args.project}' and not coalesce(m.is_deleted, false)""").splitlines())
    areas = {key: value or None for key, value in areas.items()}
    total = summary(found, areas)
    for name, code in zip(GROUP_JA, GROUP):
        print(f"{name}: {total[code]['members']} 部材・{float(total[code]['area_m2']):,.2f}㎡")
    count = {field: Counter(row[field] for row in found.values() if field in row) for field in FIELDS}
    for kind in STRENGTH:
        if any(count[f][kind] for f in FIELDS):
            print(f"  {kind}: " + "／".join(str(count[f][kind]) for f in FIELDS))
    if args.rows:
        with open(args.rows, "w") as handle:
            json.dump(found, handle, ensure_ascii=False)


if __name__ == "__main__":
    main()
