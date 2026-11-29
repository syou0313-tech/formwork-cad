"""候補の幅（2026-11-29 第 171 回・判断表 ER-GEN-17「候補の小さい方と大きい方の幅を帳票に出し」）。

値だけが割れている部材 C（例: 床板の厚さが 0.18 と 0.20）の候補の場合ごとに、C 自身と、C の候補の箱に接して待つ部材を、
今と同じ式・同じ隣（C の所だけ写し）で計算し直し、{今の値}∪{場合ごとの値} の最小と最大を部材ごとに丸めて、計算根拠の
input_values の candidate_range と根拠の文に残す。保存する数量と合計は今の値のまま。値だけの割れでない理由で待つ部材
（天端が読めない部材に接する等）は幅を出さず「読めない」。国交省の総括表の「仮の数量」の頁に今の面積と候補の幅の列と階ごとの
1 行、帳票の注記に全体の幅を出す。
"""
from io import BytesIO
from uuid import uuid4

from openpyxl import Workbook, load_workbook
from sqlalchemy import text
from test_provisional_hold import no_page_inventory, run  # noqa: F401  (no_page_inventory は自動の fixture)
from test_quantity_safety_gate import member
from test_unknown_top_gate import boxed, estimation, unknown  # noqa: F401  (estimation は fixture)

from src.utils.jis_round import jis_round
from src.services.member_evidence_review import LENGTH_NOT_IN_RANGE, candidate_scenarios
from src.services.quantity_validation import (
    CANDIDATE_RANGE_PREFIX,
    PROVISIONAL_PENDING,
    RANGE_NOT_RECORDED,
    RANGE_POSITION,
    RANGE_UNREADABLE_PREFIX,
)
from tests.test_input_evidence_integration import _get, client, evidence_project  # noqa: F401

F1 = uuid4()
IDS = {name: uuid4() for name in ("S1", "S2", "G1", "W3", "U", "W4")}


def split(*heights):
    return {"input_evidence": {"dimension_candidates": [{"basis": "design", "height": h} for h in heights]}}


def project(s1=0.18, *, s1_split=True, s2=0.15, s2_split=False, g1_sfcgal=None):
    """1 階: 厚さが割れている床板 S1（6×6・天端 0）と、その縁に接する大梁 G1（天端 0）、離れた壁 W3、
    天端を読めない柱 U とそれに接する壁 W4。s2_split なら G1 の反対側にもう 1 枚の割れた床板 S2 を置く"""
    def slab(name, y, thickness, extracted):
        return boxed(member(id=IDS[name], type="SLB", name=name, floor_id=F1, width=6.0, depth=6.0,
                            height=thickness, pos_x=3.0, pos_y=y, pos_z=-thickness / 2, ai_extracted=extracted,
                            formwork_area_sfcgal=None))

    rows = [
        slab("S1", 3.0, s1, split(0.18, 0.20) if s1_split else {}),
        boxed(member(id=IDS["G1"], type="GIR", name="G1", floor_id=F1, width=6.0, depth=0.4, height=0.6,
                     pos_x=3.0, pos_y=6.2, pos_z=-0.3, formwork_area_sfcgal=g1_sfcgal)),
        boxed(member(id=IDS["W3"], type="WAL", name="W3", floor_id=F1, width=5.0, depth=0.2, height=3.0,
                     pos_x=30.0, pos_y=30.0, pos_z=1.5)),
        boxed(unknown(id=IDS["U"], name="U", floor_id=F1, pos_x=50.0, pos_y=50.0)),
        boxed(member(id=IDS["W4"], type="WAL", name="W4", floor_id=F1, width=5.0, depth=0.2, height=3.0,
                     pos_x=52.8, pos_y=50.0, pos_z=1.5)),
    ]
    if s2_split is not None:
        rows.append(slab("S2", 9.4, s2, split(0.15, 0.12) if s2_split else {}))
    return rows


def logged_values(logged, name):
    return logged[str(IDS[name])][0]["input_values"]


def four(by_name, logged, name):
    """部材の 4 つの値（面積・体積・控除・底）。底の内訳の計算の時刻（calculation_run）は回ごとに違うので比べない"""
    row = by_name[name]
    bottom = {key: value for key, value in logged_values(logged, name)["bottom_formwork"].items()
              if key != "calculation_run"}
    return (row["net_area"], row["adopted_area"], row["concrete_volume"], row["deduction"], row["gross_area"], bottom)


# --- 候補の場合の作り方（出どころは conflict_spread_m と同じ） ---

def test_scenarios_come_from_the_same_sources_and_skip_the_current_and_duplicates():
    reading = {"field": "width", "numeric_value": 250, "unit": "mm", "axis": "X", "source_scope": "current_view",
               "source_text": "250", "bbox_2d": [10, 10, 20, 20]}
    length = {**reading, "field": "length_m", "numeric_value": 7.2, "unit": "m", "source_text": "7200"}
    row = {"type": "SLB", "width": 6.0, "depth": 6.0, "height": 0.18, "ai_extracted": {
        "input_evidence": {"dimension_candidates": [{"basis": "design", "height": 0.18},
                                                    {"basis": "design", "height": 0.2}]},
        "input_evidence_alternatives": [{"dimension_candidates": [{"basis": "design", "height": 0.2}]}],
        "plan_read": {"field_readings": [reading, length]}}}
    scenarios, notes = candidate_scenarios(row)
    assert scenarios == [{"height": 0.2}, {"width": 0.25}]
    assert notes == [LENGTH_NOT_IN_RANGE]
    # 梁の寸法候補は、幅が断面の幅（平面の短い方）、高さ（無ければ奥行）が断面のせい
    beam = {"type": "GIR", "width": 6.0, "depth": 0.4, "height": 0.6, "ai_extracted": {"input_evidence": {
        "dimension_candidates": [{"basis": "design", "width": 0.45, "depth": 0.7}]}}}
    assert candidate_scenarios(beam) == ([{"depth": 0.45, "height": 0.7}], [])
    assert candidate_scenarios({"type": "SLB", "height": 0.18, "ai_extracted": {}}) == ([], [])


# --- 積算（まねの DB） ---

async def test_the_split_member_and_its_neighbor_get_a_range_matching_each_candidate(estimation):  # noqa: F811
    _r, held, updates, logged = await run(estimation, project())
    _r, at18, _u, _l = await run(estimation, project(s1_split=False))
    _r, at20, _u, _l = await run(estimation, project(0.20, s1_split=False))
    for name in ("S1", "G1"):
        assert held[name]["calculation_status"] == "provisional", name
        entry = logged_values(logged, name)["candidate_range"]
        # 今の値は割れの無い 0.18 の計算と同じ、幅の両端は 0.18 と 0.20 のそれぞれで計算した値
        assert held[name]["net_area"] == at18[name]["net_area"], name
        ends = sorted((at18[name]["net_area"], at20[name]["net_area"]))
        assert (entry["area_min"], entry["area_max"]) == tuple(ends), name
        assert entry["area_min"] <= held[name]["adopted_area"] <= entry["area_max"], name
        volumes = sorted((at18[name]["concrete_volume"], at20[name]["concrete_volume"]))
        assert (entry["volume_min"], entry["volume_max"]) == tuple(volumes), name
        assert entry["volume_min"] <= held[name]["concrete_volume"] <= entry["volume_max"], name
        assert entry["sources"] == ["S1"] and entry["scenarios"] == 1, name
        # 根拠の文: 先頭は仮の文のまま、2 行目に幅の 1 行
        reasons = held[name]["reasons"]
        assert reasons[0].startswith(PROVISIONAL_PENDING), name
        assert reasons[1].startswith(CANDIDATE_RANGE_PREFIX + f"面積 {entry['area_min']:.2f}〜{entry['area_max']:.2f}㎡"
                                     f"・体積 {entry['volume_min']:.3f}〜{entry['volume_max']:.3f} m³"
                                     "（候補 1 通り・S1 の候補）"), name
        # (vi) 保存する数量は今の値のまま（幅は保存しない）
        _sql, params = updates[str(IDS[name])]
        assert (params["fw"], params["cv"]) == (at18[name]["net_area"], at18[name]["concrete_volume"]), name
    # 床板は厚さで体積が、大梁は床板との接続で面積が変わる（幅が 0 でないことを確かめる。床板の型枠は底だけで厚さに
    # よらないので面積の幅は 0）
    beam = logged_values(logged, "G1")["candidate_range"]
    assert beam["area_min"] < beam["area_max"]
    assert logged_values(logged, "S1")["candidate_range"]["area_min"] == \
        logged_values(logged, "S1")["candidate_range"]["area_max"] == held["S1"]["net_area"]
    assert logged_values(logged, "S1")["candidate_range"]["volume_max"] > held["S1"]["concrete_volume"]
    assert "今の天端を保って当てた" in logged_values(logged, "S1")["candidate_range"]["note"]


async def test_members_away_from_the_split_have_no_range_and_the_same_four_values(estimation):  # noqa: F811
    _r, held, held_updates, held_logged = await run(estimation, project())
    _r, clear, clear_updates, clear_logged = await run(estimation, project(s1_split=False))
    for name in ("W3", "S2"):
        assert held[name]["calculation_status"] == "calculated", name
        assert "candidate_range" not in logged_values(held_logged, name), name
        assert not any(reason.startswith(CANDIDATE_RANGE_PREFIX) for reason in held[name]["reasons"]), name
        assert four(held, held_logged, name) == four(clear, clear_logged, name), name
        assert held_updates[str(IDS[name])] == clear_updates[str(IDS[name])], name
    # 割れている部材と接する部材も、今の値の 4 つは割れの無い計算と差 0（幅を足しても今の値を変えない）
    for name in ("S1", "G1"):
        assert four(held, held_logged, name) == four(clear, clear_logged, name), name
        assert held_updates[str(IDS[name])][1]["fw"] == clear_updates[str(IDS[name])][1]["fw"], name
    # 合計（build_summary に渡す採用値）も今の値のまま
    summaries = estimation.build_summary.call_args_list
    assert summaries[-2].kwargs["adopted_by_member"] == summaries[-1].kwargs["adopted_by_member"]


async def test_a_member_waiting_on_an_unknown_top_says_its_range_cannot_be_read(estimation):  # noqa: F811
    _r, held, _u, logged = await run(estimation, project())
    assert held["W4"]["calculation_status"] == "provisional"
    assert logged_values(logged, "W4")["candidate_range"] == {"unavailable": RANGE_POSITION}
    assert held["W4"]["reasons"][1] == f"{RANGE_UNREADABLE_PREFIX}（{RANGE_POSITION}）"
    assert held["W4"]["reasons"][1] == "幅は読めません（位置・天端が図面から読めていないため）"
    # 天端を読めない柱自身は今までどおり外す（幅も無い）
    assert held["U"]["calculation_status"] == "excluded"
    assert "candidate_range" not in logged[str(IDS["U"])][0]["input_values"]


async def test_two_splits_add_their_extremes_independently(estimation):  # noqa: F811
    _r, held, _u, logged = await run(estimation, project(s2_split=True))
    _r, base, _u, _l = await run(estimation, project(s1_split=False))
    _r, s1_20, _u, _l = await run(estimation, project(0.20, s1_split=False))
    _r, s2_12, _u, _l = await run(estimation, project(s1_split=False, s2=0.12))
    entry = logged_values(logged, "G1")["candidate_range"]
    assert entry["sources"] == ["S1", "S2"] and entry["scenarios"] == 2
    deltas = [s1_20["G1"]["net_area"] - base["G1"]["net_area"], s2_12["G1"]["net_area"] - base["G1"]["net_area"]]
    current = base["G1"]["net_area"]
    assert entry["area_min"] == jis_round(current + sum(min(0.0, d) for d in deltas), 2)
    assert entry["area_max"] == jis_round(current + sum(max(0.0, d) for d in deltas), 2)
    assert entry["area_min"] < entry["area_max"]
    assert "控えめな近似" in entry["note"]


async def test_a_geometry_adopted_member_shows_the_formula_difference(estimation):  # noqa: F811
    """大梁 G1 の採用値が形の計算（50.0㎡）の時、幅は採用値＋積算式の差（厚い床板で接続が増え、面積が減る）"""
    _r, held, _u, logged = await run(estimation, project(g1_sfcgal=50.0))
    _r, at18, _u, _l = await run(estimation, project(s1_split=False))
    _r, at20, _u, _l = await run(estimation, project(0.20, s1_split=False))
    assert held["G1"]["adopted_area"] == 50.0 and held["G1"]["area_source"] == "geometry_b"
    entry = logged_values(logged, "G1")["candidate_range"]
    difference = at20["G1"]["net_area"] - at18["G1"]["net_area"]
    assert difference != 0
    assert (entry["area_min"], entry["area_max"]) == tuple(sorted((50.0, jis_round(50.0 + difference, 2))))
    assert entry["area_current"] == 50.0
    assert "積算式の差で示した" in entry["note"]


# --- 帳票（国交省の総括表の「仮の数量」の頁・注記） ---

def report_rows():
    return [
        {"member_name": "S1", "member_type": "SLB", "floor_name": "1F", "adopted_area": 39.24,
         "calculation_status": "provisional", "has_error": False, "provisional_reasons": ["割れ"],
         "candidate_range": {"area_min": 39.24, "area_max": 39.6, "volume_min": 6.48, "volume_max": 7.2,
                             "sources": ["S1"], "scenarios": 1, "note": ""}},
        {"member_name": "G1", "member_type": "GIR", "floor_name": "1F", "adopted_area": 12.0,
         "calculation_status": "provisional", "has_error": False, "provisional_reasons": ["割れ"],
         "candidate_range": {"area_min": 11.88, "area_max": 12.0, "volume_min": 1.44, "volume_max": 1.44,
                             "sources": ["S1"], "scenarios": 1, "note": ""}},
        {"member_name": "W4", "member_type": "WAL", "floor_name": "1F", "adopted_area": 30.0,
         "calculation_status": "provisional", "has_error": False, "provisional_reasons": ["天端"],
         "candidate_range": {"unavailable": RANGE_POSITION}},
        {"member_name": "W9", "member_type": "WAL", "floor_name": "2F", "adopted_area": 10.0,
         "calculation_status": "provisional", "has_error": False, "provisional_reasons": ["古い"]},
        {"member_name": "W3", "member_type": "WAL", "floor_name": "1F", "adopted_area": 30.0,
         "calculation_status": "calculated", "has_error": False},
    ]


def test_the_provisional_sheet_has_the_range_columns_and_a_line_per_floor():
    from src.services.mlit_export_service import _report_notice

    wb = Workbook()
    ws = wb.active
    ws["A1"], ws["A4"] = "数量集計表（総括）", "数量の基準"
    report = {"results": report_rows(), "completion": {"status": "partial", "excluded_count": 0,
                                                       "unconfirmed_count": 0, "provisional_count": 4}}
    _report_notice(wb, ws, report, "A4", "G")
    sheet = load_workbook(BytesIO(_saved(wb)))["仮の数量"]
    values = [list(row) for row in sheet.values]
    assert values[0][:7] == ["符号", "種別", "階", "状態", "今の面積（㎡）", "候補の小さい方（㎡）", "候補の大きい方（㎡）"]
    by_name = {row[0]: row for row in values[1:5]}
    assert by_name["S1"][4:7] == [39.24, 39.24, 39.6]
    assert by_name["G1"][4:7] == [12.0, 11.88, 12.0]
    # 幅の読めない部材は空欄でなく「読めない」。理由も書く（根拠に幅が無い古い計算は、積算をやり直すと出ると書く）
    assert by_name["W4"][4:7] == [30.0, "読めない", "読めない"]
    assert "幅は読めません（位置・天端が図面から読めていないため）" in by_name["W4"][7]
    assert by_name["W9"][4:7] == [10.0, "読めない", "読めない"] and RANGE_NOT_RECORDED in by_name["W9"][7]
    assert "W3" not in by_name
    lines = [row[0] for row in values[5:] if row and row[0]]
    assert lines == [
        "1F 保留 3 部材・保留の面積 今 81.24㎡（候補の幅 51.12〜51.60㎡・幅の読めない部材 1（今 30.00㎡・幅に入れていない））",
        "2F 保留 1 部材・保留の面積 今 10.00㎡（候補の幅 読めない・幅の読めない部材 1（今 10.00㎡・幅に入れていない））",
    ]
    # (v) 注記にも全体の幅
    assert "候補の幅 51.12〜51.60㎡（保留の面積 今 91.24㎡・幅の読めない部材 2件は幅に入れていない）" in ws["A4"].value


def test_the_notice_carries_the_overall_range():
    from src.services.export_notice import report_notice

    notice = report_notice({"results": report_rows()[:2], "completion": {
        "status": "partial", "excluded_count": 0, "unconfirmed_count": 0, "provisional_count": 2}})["notice"]
    assert "仮の数量を含む部材 2件（確かめ待ち・確定ではありません）・候補の幅 51.12〜51.60㎡（保留の面積 今 51.24㎡）" in notice


def _saved(wb):
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


# --- 実の DB と HTTP（積算 → 根拠に幅 → 国交省の総括表） ---

async def test_the_range_reaches_the_mlit_summary_through_the_saved_reasons(
    client, auth_cookies, evidence_project, async_db_session,  # noqa: F811
):
    c = evidence_project
    pid = c.project.id
    first, second = c.members
    # 1 つ目の基礎（0.8×1.6）の高さの読みだけが 0.45 と 0.50 に割れている。2 つ目は読みの割れが無く、離れている
    await async_db_session.execute(text("UPDATE members SET ai_extracted = CAST(:raw AS jsonb) WHERE id = :mid"), {
        "raw": '{"input_evidence": {"version": 1, "dimension_candidates": ['
               '{"basis": "design", "height": 0.45}, {"basis": "design", "height": 0.5}]}}', "mid": first.id})
    await async_db_session.execute(text("UPDATE members SET ai_extracted = '{}'::jsonb WHERE id = :mid"),
                                   {"mid": second.id})
    # 平面の形（積算の箱の読みに使う。取込では必ず入る）。箱が読めないと、割れの部材は今までどおり階の全部を待たせる
    await async_db_session.execute(text(
        "UPDATE members SET geometry = ST_MakeEnvelope(pos_x - width / 2, pos_y - depth / 2, "
        "pos_x + width / 2, pos_y + depth / 2, 0) WHERE floor_id = :fid"), {"fid": c.floor.id})
    await async_db_session.commit()
    r = await client.post(f"/api/projects/{pid}/estimation/calculate", cookies=auth_cookies)
    assert r.status_code == 200, r.text
    by_name = {row["member_name"]: row for row in r.json()["results"]}
    held, clear = by_name[first.name], by_name[second.name]
    assert held["calculation_status"] == "provisional" and clear["calculation_status"] == "calculated", \
        (held["reasons"][:2], clear["reasons"][:2])
    # 独立期待値: 独立基礎の側面 2×(0.8+1.6)×h、体積 0.8×1.6×h（h = 0.45 と 0.50）
    assert held["reasons"][1].startswith(CANDIDATE_RANGE_PREFIX + "面積 2.16〜2.40㎡・体積 0.576〜0.640 m³"), held
    saved = (await async_db_session.execute(text("""
        SELECT m.formwork_area, m.concrete_volume,
               (SELECT r.input_values -> 'candidate_range' FROM calculation_reasons r
                 WHERE r.member_id = m.id AND r.calculation_type = 'formwork' LIMIT 1) AS candidate_range
        FROM members m WHERE m.id = :mid
    """), {"mid": first.id})).one()
    assert (saved.formwork_area, saved.concrete_volume) == (2.16, 0.576)     # (vi) 保存は今の値
    assert (saved.candidate_range["area_min"], saved.candidate_range["area_max"]) == (2.16, 2.4)
    assert (saved.candidate_range["volume_min"], saved.candidate_range["volume_max"]) == (0.576, 0.64)

    rows = (await _get(client, auth_cookies, f"/api/projects/{pid}/export/internal-breakdown/rows"))
    assert "候補の幅 2.16〜2.40㎡" in rows["report_notice"]["notice"]
    export = await client.get(f"/api/projects/{pid}/export/mlit/summary", cookies=auth_cookies)
    assert export.status_code == 200, export.text
    book = load_workbook(BytesIO(export.content), data_only=True)
    sheet = [list(row) for row in book["仮の数量"].values]
    assert sheet[0][4:7] == ["今の面積（㎡）", "候補の小さい方（㎡）", "候補の大きい方（㎡）"]
    assert sheet[1][0] == first.name and sheet[1][4:7] == [2.16, 2.16, 2.4]
    assert any(row[0] == "1F 保留 1 部材・保留の面積 今 2.16㎡（候補の幅 2.16〜2.40㎡・幅の読めない部材 0）"
               for row in sheet[2:] if row)
    assert "候補の幅 2.16〜2.40㎡" in str(book.worksheets[0]["A4"].value)
