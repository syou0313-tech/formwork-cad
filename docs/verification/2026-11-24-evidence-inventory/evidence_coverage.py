"""部材の値の「出どころ」が今どこまで残っているかを、計算後の DB の写しから数える（読むだけ・製品のコードを使わない）。

使い方: python3 evidence_coverage.py <postgres のコンテナ> <DB 名> <案件の id> [--rows <出力先（repo の外）>]

数え方（1 部材につき 縦・横・高さの 3 つの値と天端の高さを別々に見る）
  記載の位置まで … 今の値が、取込の時の項目ごとの読み（field_readings・頁の中の位置つき）と同じ
  記載の文まで   … 注記や枠の文字（plan_read の level.source_text・source_text）が残るが、頁の中の位置が無い
  一覧の頁まで   … 今の値が、部材リストの行（schedule_evidence・図面の名前も位置も無く頁だけ）と同じ
  凡例・注記の答え … 見張りの「直す」で入り、根拠の文・日時・人が案件の記録（watch_fixes）に残る
  人の入力（理由あり／自動の備考か備考なし） … 操作の記録に人と日時が残る。理由は読取確認の備考（note）の有無。画面が自動で入れる「読取確認: 原文」だけの備考は理由に数えない
  通り芯の間     … 長さ。通り芯の名前は残るが、通り芯の間隔の寸法の記載は残らない
  梁の区画から   … 床板の縦横。囲む梁から測った（区画の番号だけ。どの梁かは残らない）
  階の高さから   … 柱の高さ。上の階の高さとの差（階の高さの出どころの列は floors に無い）
  枠まで         … 取込の値のまま。部材の枠（頁と位置）はあるが、どの文字・寸法から得たかが残らない
  既定値         … 取込が「既定: 梁の天端は、階の床の高さ」のように置いた
  答えから作った … 壁の答え・見張りの答えで作った部材（答えの鍵が部材に残る）
  なし           … 上のどれも無い
面積は採用値（固定 → 形の計算 → 式の計算の順）。部材の組は「4 つの値のうち一番弱い出どころ」に入れる。
「根拠が正しい」ことは測らない。辿る手がかりが DB にあるかだけを測る。
"""
import argparse
import json
import subprocess
from collections import Counter, defaultdict

ORDER = ["記載の位置まで", "記載の文まで", "一覧の頁まで", "凡例・注記の答え", "人の入力（理由あり）", "答えから作った",
         "通り芯の間", "梁の区画から", "階の高さから", "枠まで", "人の入力（自動の備考か備考なし）", "既定値", "なし"]
DIMS = ("width", "depth", "height")


def query(container, db, sql):
    out = subprocess.run(["docker", "exec", "-i", container, "psql", "-U", "postgres", "-d", db, "-At"],
                         input=sql, capture_output=True, text=True, check=True).stdout
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def same(a, b):
    return isinstance(a, (int, float)) and isinstance(b, (int, float)) and abs(a - b) < 0.0006


def classify(member, fixes, logs):
    ai, props = member["ai"] or {}, member["props"] or {}
    evidence = ai.get("input_evidence") or {}
    plan = (ai.get("plan_read") or {}).get("input_evidence") or {}
    stated = str((plan.get("level") or {}).get("source_text") or "")
    text = str((props.get("input_review") or {}).get("note") or "").strip()
    # 「読取確認: 原文」だけの備考は、画面のまとめた確認が自動で入れる（人が理由を書いた物ではない）
    note = bool(text) and not (text.startswith("読取確認:") and "／" not in text)
    made = "wall_answer" in props or "watch_fill" in props
    history = logs.get(member["id"], [])
    inserted = any(kind == "INSERT" and user for kind, user, _, _ in history)
    derived = ai.get("derived") or {}
    result = {}

    def human(field, value):
        for fix in fixes.get(member["id"], []):
            if same((fix.get("after_dims") or {}).get(field), value):
                return "凡例・注記の答え"
        for kind, user, old, new in reversed(history):
            if kind == "UPDATE" and user and new and same(new.get(field), value) and not same((old or {}).get(field), value):
                return "人の入力（理由あり）" if note else "人の入力（自動の備考か備考なし）"
        return "なし"

    for dim in DIMS:
        value = member[dim]
        if value is None:
            continue
        if not ai:
            result[dim] = ("答えから作った" if made else
                           ("人の入力（理由あり）" if note else "人の入力（自動の備考か備考なし）") if inserted else
                           "枠まで" if member["bbox"] else "なし")
            continue
        if not same(value, derived.get(dim)):
            result[dim] = human(dim, value)
            continue
        readings = [r for r in evidence.get("field_readings") or [] if same(r.get("canonical_value"), value) and r.get("bbox_2d")]
        listed = (ai.get("schedule_evidence") or {}).get("dimensions_m") or {}
        placement = evidence.get("placement") or {}
        if readings:
            result[dim] = "記載の位置まで"
        elif any(same(v, value) for v in listed.values()):
            result[dim] = "一覧の頁まで"
        elif dim == "height" and ai.get("height_source") == "floor_elevation":
            result[dim] = "階の高さから"
        elif (plan.get("bay") or {}).get("source") == "beams" and dim != "height":
            result[dim] = "梁の区画から"
        elif placement.get("from_grid") and placement.get("to_grid") and dim != "height":
            result[dim] = "通り芯の間"
        else:
            result[dim] = "枠まで" if member["bbox"] else "なし"
    if not ai:
        result["level"] = result.get("height", "なし")
    elif any("to_m" in f and f["to_m"] is not None for f in fixes.get(member["id"], [])):
        result["level"] = "凡例・注記の答え"
    elif not same(member["pos_z"], derived.get("pos_z")) or ai.get("level_source") == "unresolved":
        review = props.get("input_review") or {}
        changed = any(kind == "UPDATE" and user and new and (
            not same(new.get("pos_z"), (old or {}).get("pos_z")) or not same(new.get("offset_z"), (old or {}).get("offset_z")))
            for kind, user, old, new in history)
        result["level"] = (("人の入力（理由あり）" if note else "人の入力（自動の備考か備考なし）")
                           if changed or review.get("level_value_m") is not None else "なし")
    elif stated.startswith("既定"):
        result["level"] = "既定値"
    elif stated or (ai.get("level_source") == "basis_candidate_top" and plan.get("source_text")):
        result["level"] = "記載の文まで"
    else:
        result["level"] = "なし"
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("container"), parser.add_argument("db"), parser.add_argument("project")
    parser.add_argument("--rows")
    args = parser.parse_args()
    ask = lambda sql: query(args.container, args.db, sql)
    members = ask(f"""select json_build_object('id', m.id, 'name', m.name, 'type', m.type, 'width', m.width, 'depth', m.depth,
        'height', m.height, 'pos_z', m.pos_z, 'ai', m.ai_extracted, 'props', m.properties, 'bbox', m.source_bbox,
        'drawing', m.source_drawing_id, 'page', m.source_page,
        'confirmed', m.properties->'input_confirmation'->>'confirmed_at',
        'area', coalesce(case when m.is_locked then m.formwork_area end, m.formwork_area_sfcgal, m.formwork_area))
        from members m join floors f on f.id = m.floor_id
        where f.project_id = '{args.project}' and not coalesce(m.is_deleted, false);""")
    settings = ask(f"select coalesce(settings::jsonb, '{{}}'::jsonb) from projects where id = '{args.project}';")[0]
    fixes = defaultdict(list)
    for fix in settings.get("watch_fixes") or []:
        for row in [] if fix.get("undone_at") else fix.get("members") or []:
            fixes[row.get("id")].append(row)
    logs = defaultdict(list)
    for row in ask(f"""select json_build_array(target_id, action_type, user_id, old_value, new_value) from operation_logs
        where project_id = '{args.project}' and target_table = 'members' and undone_log_id is null order by seq;"""):
        logs[row[0]].append(tuple(row[1:]))
    field, weakest, area, rows = defaultdict(Counter), Counter(), Counter(), []
    for member in members:
        got = classify(member, fixes, logs)
        for name, kind in got.items():
            field[name][kind] += 1
        worst = max(got.values(), key=ORDER.index) if got else "なし"
        weakest[worst] += 1
        area[worst] += member["area"] or 0
        rows.append({"id": member["id"], "name": member["name"], "type": member["type"], "area": member["area"],
                     "confirmed_at": member["confirmed"], "weakest": worst, **got})
    total = sum(area.values())
    print(f"部材 {len(members)}・面積 {total:,.2f}㎡・図面の頁がある部材 {sum(bool(m['drawing'] and m['page']) for m in members)}"
          f"・枠がある部材 {sum(bool(m['bbox']) for m in members)}・人の確認の日時がある部材 {sum(bool(m['confirmed']) for m in members)}")
    print("\n| 出どころ | 縦 | 横 | 高さ | 天端の高さ | 一番弱い物がこれの部材 | その面積㎡ | % |\n|---|---|---|---|---|---|---|---|")
    for kind in ORDER:
        cells = [field[n][kind] for n in (*DIMS, "level")]
        if any(cells) or weakest[kind]:
            print(f"| {kind} | " + " | ".join(map(str, cells)) + f" | {weakest[kind]} | {area[kind]:,.2f} | {100 * area[kind] / total if total else 0:.1f} |")
    if args.rows:
        with open(args.rows, "w") as handle:
            json.dump(rows, handle, ensure_ascii=False, indent=0)


if __name__ == "__main__":
    main()
