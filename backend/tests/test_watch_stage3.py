"""見張りの段 3（計画の追記 9）: 位置のずれ・代わりの経路の印・つながり。顧客の図面を使わない合成の部材で確かめる。

- 位置のずれ（2026-11-13 計画の追記 10 で幅を変えた）: 計算が接しているとみなす届く距離（2.25mm。2mm 以下のすき間は
  読取の誤差）より広く 10mm 以下のすき間で向き合う組に気づく。接している・2mm 以下・10mm より広い・重なる組には気づかない。
  箱は立体と同じ 0.5mm の格子にそろえて比べる。向き合う面の面積は根拠に出さない（台帳 10・知らせるだけ・見込みの幅は
  出さない）。2mm 以下のすき間を接続とみなした数は、計算の根拠の印から確かめた項目に出す
- つながり: 両端が支えに乗らない梁（聞く）・片方の端の梁（知らせる）・床板は支えに数えない・上へ続かない柱（屋上は除く）
- 代わりの経路の印: 幾何で測れず式で数えた部材・既定の高さの部材・床の外形の帯の印（印の無い前の計算は数えない）
"""
from src.services.watches import thresholds_from
from src.services.watches.connectivity import connectivity
from src.services.watches.fallback_marks import fallback_marks
from src.services.watches.floor_coverage import boxes_from
from src.services.watches.position_drift import gap_contacts_check, position_drift

REACH = 0.00225   # calculation_constants.CONTACT_REACH_M（2mm のすき間＋格子の半分）
FLOORS = [{"id": "1F", "name": "1F", "elevation": 0.0}, {"id": "2F", "name": "2F", "elevation": 4.0},
          {"id": "RF", "name": "RF", "elevation": 8.0}]


def member(mid, type_, x, y, z, w, d, h, floor="1F", **extra):
    return dict(id=mid, name=mid, type=type_, floor_id=floor, width=w, depth=d, height=h, pos_x=x, pos_y=y, pos_z=z,
                **extra)


def drift(members):
    return position_drift(boxes_from(members, FLOORS), members, thresholds_from({}), REACH)


def test_a_gap_wider_than_the_reading_tolerance_is_noticed_without_the_facing_area():
    # 梁（x 0..6）の東の端と柱の西の面の間に 3mm のすき間（計算は接していないとして数える）
    beam = member("G1", "GIR", 3.0, 0.0, 3.65, 6.0, 0.4, 0.7)
    column = member("C1", "COL", 6.303, 0.0, 2.0, 0.6, 0.6, 4.0)
    suspicions, checks = drift([beam, column])
    assert [s.kind for s in suspicions] == ["position_drift"]
    found = suspicions[0]
    assert found.handling == "notify" and found.low_m2 is None and found.high_m2 is None
    assert "3.0mm" in found.evidence and "G1とC1" in found.evidence
    # 向き合う面の面積は根拠に出さない（台帳 10: 面をそのまま足すと効き目を大きく見積もる）
    assert "㎡" not in found.evidence
    assert [c["result"] for c in checks] == ["suspect"]


def test_touching_reading_tolerance_far_or_overlapping_gaps_are_not_noticed():
    beam = member("G1", "GIR", 3.0, 0.0, 3.65, 6.0, 0.4, 0.7)
    # 接する・0.2mm（格子で 0）・0.5mm・2mm（読取の誤差。計算が接しているとして数える）・11mm（10mm より広い）・1mm 重なる
    for x in (6.3, 6.3002, 6.3005, 6.302, 6.311, 6.299):
        suspicions, checks = drift([beam, member("C1", "COL", x, 0.0, 2.0, 0.6, 0.6, 4.0)])
        assert suspicions == [] and checks[0]["result"] == "ok", x


def test_gaps_are_measured_on_the_same_half_millimetre_grid_as_the_solids():
    """読取の値で 2.2mm のすき間は立体では 2.0mm（計算が接しているとみなす）、2.3mm は 2.5mm（接していない）"""
    beam = member("G1", "GIR", 3.0, 0.0, 3.65, 6.0, 0.4, 0.7)
    near, _ = drift([beam, member("C1", "COL", 6.3022, 0.0, 2.0, 0.6, 0.6, 4.0)])
    far, _ = drift([beam, member("C1", "COL", 6.3023, 0.0, 2.0, 0.6, 0.6, 4.0)])
    assert near == []
    assert [s.kind for s in far] == ["position_drift"] and "2.5mm" in far[0].evidence


def test_gaps_are_measured_on_the_calculated_solids_when_they_exist():
    """計算が作った立体の外接の箱（solid_*）があれば、読取の値でなくそれで比べる（計算が見るすき間と同じ）。
    読取の値では 1mm のすき間でも、立体で 3mm なら気づく。立体で 2mm なら読取の値が 3mm でも気づかない"""
    beam = member("G1", "GIR", 3.0, 0.0, 3.65, 6.0, 0.4, 0.7,
                  solid_x0=0.0, solid_x1=6.0, solid_y0=-0.2, solid_y1=0.2, solid_z0=3.3, solid_z1=4.0)
    near_by_reading = member("C1", "COL", 6.301, 0.0, 2.0, 0.6, 0.6, 4.0,
                             solid_x0=6.003, solid_x1=6.603, solid_y0=-0.3, solid_y1=0.3, solid_z0=0.0, solid_z1=4.0)
    found, _ = drift([beam, near_by_reading])
    assert [s.kind for s in found] == ["position_drift"] and "3.0mm" in found[0].evidence
    far_by_reading = dict(near_by_reading, pos_x=6.303, solid_x0=6.002, solid_x1=6.602)
    assert drift([beam, far_by_reading])[0] == []


def test_gap_contacts_are_counted_from_the_calculation_marks():
    marks = {"G1": {"gap_marked": True, "gap_contacts": 2}, "G2": {"gap_marked": True, "gap_contacts": 0},
             "B1": {"gap_marked": True, "gap_contacts": 1}}
    check = gap_contacts_check(marks)
    assert check["result"] == "ok" and "3 件（2 部材）" in check["detail"]
    assert gap_contacts_check({"G1": {"gap_marked": True, "gap_contacts": 0}})["detail"].endswith("無い")
    # 印を付ける前の計算・計算の前は「問題なし」と見せない
    assert gap_contacts_check({"G1": {"gap_marked": False, "gap_contacts": 0}})["result"] == "skipped"
    assert gap_contacts_check({})["result"] == "skipped"
    mixed = gap_contacts_check({"G1": {"gap_marked": True, "gap_contacts": 1}, "G2": {"gap_marked": False}})
    assert mixed["result"] == "ok" and "印の無い前の計算の部材 1 個" in mixed["detail"]


def frame(*, drop=(), slab_only_support=False):
    """1 階の柱 4 本と大梁 2 本・2 階の柱 4 本。drop の部材は入れない"""
    members = []
    for i, x in enumerate((0.0, 6.0)):
        for j, y in enumerate((0.0, 6.0)):
            members.append(member(f"C{i}{j}", "COL", x, y, 2.0, 0.6, 0.6, 4.0))
            members.append(member(f"U{i}{j}", "COL", x, y, 2.0, 0.6, 0.6, 4.0, floor="2F"))
    for j, y in enumerate((0.0, 6.0)):
        members.append(member(f"G{j}", "GIR", 3.0, y, 3.65, 6.0, 0.4, 0.7))
        members.append(member(f"H{j}", "GIR", 3.0, y, 3.65, 6.0, 0.4, 0.7, floor="2F"))   # 2 階の上（屋上）の梁
    if slab_only_support:
        members.append(member("S1", "SLB", 3.0, 3.0, 3.925, 6.6, 6.6, 0.15))
    return [m for m in members if m["id"] not in drop]


def test_beams_resting_on_columns_raise_nothing_and_a_floating_beam_is_asked():
    suspicions, checks = connectivity(boxes_from(frame(), FLOORS), frame(), 0.05)
    assert suspicions == []
    assert {c["target"]: c["result"] for c in checks} == {"梁の端": "ok", "柱の上下": "ok"}
    # 両端の柱（上下の階とも）を抜くと、梁 G0 は両端とも乗らない（床板は支えに数えない）
    members = frame(drop=("C00", "C10", "U00", "U10"), slab_only_support=True)
    suspicions, _ = connectivity(boxes_from(members, FLOORS), members, 0.05)
    floating = [s for s in suspicions if s.key == "connectivity_floating"]
    assert floating and floating[0].handling == "ask" and "G0" in floating[0].evidence


def test_one_free_end_is_notified_as_a_possible_cantilever():
    members = frame(drop=("C10", "U10"))
    suspicions, _ = connectivity(boxes_from(members, FLOORS), members, 0.05)
    one = [s for s in suspicions if s.key == "connectivity_one_end"]
    assert one and one[0].handling == "notify" and "G0" in one[0].evidence


def test_a_column_that_does_not_continue_upward_is_notified_but_roof_columns_are_not():
    members = frame(drop=("U11",))
    suspicions, checks = connectivity(boxes_from(members, FLOORS), members, 0.05)
    cut = [s for s in suspicions if s.key == "connectivity_columns"]
    assert cut and "C11" in cut[0].evidence and "C00" not in cut[0].evidence
    # 2 階の柱（屋上で終わる）は数えない
    assert "U00" not in cut[0].evidence


def test_fallback_marks_count_formula_members_and_assumed_levels():
    members = [
        member("G1", "GIR", 0, 0, 0, 1, 1, 1, adopted=12.5, adopted_source="estimation_a"),
        member("G2", "GIR", 0, 0, 0, 1, 1, 1, adopted=None, adopted_source="estimation_a"),    # 計算の前
        member("G3", "GIR", 0, 0, 0, 1, 1, 1, adopted=8.0, adopted_source="locked", is_locked=True),   # 人が固定
        member("G4", "GIR", 0, 0, 0, 1, 1, 1, adopted=9.0, adopted_source="geometry_b"),
        member("B1", "BEM", 0, 0, 0, 1, 1, 1, adopted=3.0, adopted_source="geometry_b",
               ai_extracted={"input_evidence": {"unresolved_fields": ["level.assumed"]}}, properties={}),
    ]
    marks = {"G4": {"marked": True, "outline_band": True}, "B1": {"marked": True, "outline_band": False}}
    suspicions, checks = fallback_marks(members, marks)
    keys = {s.key: s for s in suspicions}
    assert set(keys) == {"fallback_formula", "fallback_level"}
    assert "G1" in keys["fallback_formula"].evidence and "G2" not in keys["fallback_formula"].evidence
    assert "G3" not in keys["fallback_formula"].evidence and "約 12.5㎡" in keys["fallback_formula"].evidence
    assert "B1" in keys["fallback_level"].evidence
    assert all(s.handling == "notify" and s.recommended == "as_is" for s in suspicions)
    # 数え方の知らせは帳票の見積条件の文にしない（見積の範囲の条件ではない）
    assert all(option.condition is None for s in suspicions for option in s.options)
    band = next(c for c in checks if c["watch"] == "fallback_band")
    assert band["result"] == "ok" and "1 個" in band["detail"]


def test_reasons_from_before_the_marks_are_not_counted():
    members = [member("G4", "GIR", 0, 0, 0, 1, 1, 1, adopted=9.0, adopted_source="geometry_b")]
    _, checks = fallback_marks(members, {"G4": {"marked": False, "outline_band": False}})
    band = next(c for c in checks if c["watch"] == "fallback_band")
    assert band["result"] == "skipped" and "印を付ける前" in band["detail"]
    _, checks = fallback_marks(members, {})
    assert next(c for c in checks if c["watch"] == "fallback_band")["result"] == "skipped"


def test_a_roof_parapet_above_columns_is_not_an_upper_floor():
    """屋上のパラペットは上の階ではない（その下で終わる柱を「上へ続かない」としない）"""
    members = frame() + [member("P1", "PAR", 3.0, 0.0, 0.3, 6.6, 0.15, 0.6, floor="RF")]
    floors = FLOORS
    suspicions, _ = connectivity(boxes_from(members, floors), members, 0.05)
    assert not [s for s in suspicions if s.key == "connectivity_columns"]


def test_short_beam_pieces_are_not_checked_for_supports():
    """1m に満たない梁の小片（外周の端の細部など）は端を確かめない（区切りの値で直せる）"""
    piece = member("FB3", "FGB", 10.0, 10.0, -0.2, 0.3, 0.65, 0.66)
    suspicions, checks = connectivity(boxes_from([piece], FLOORS), [piece], 0.05)
    assert suspicions == [] and checks[0]["result"] == "skipped"
    suspicions, _ = connectivity(boxes_from([piece], FLOORS), [piece], 0.05, min_span=0.5)
    assert [s.key for s in suspicions] == ["connectivity_floating"]


def test_a_roof_slab_resting_on_column_tops_is_not_an_upper_floor():
    """柱の上端に載る屋根の床板（屋根そのもの）は上の階ではない。区切りの値を上げても同じ"""
    members = [m for m in frame() if m["floor_id"] == "1F"]
    members.append(member("R1", "SLB", 3.0, 3.0, 4.075, 6.6, 6.6, 0.15))   # 1 階の柱の上端（4.0）に載る
    for tolerance in (0.05, 0.5):
        suspicions, _ = connectivity(boxes_from(members, FLOORS), members, tolerance)
        assert not [s for s in suspicions if s.key == "connectivity_columns"], tolerance


def test_a_drift_threshold_at_or_below_the_calculation_reach_is_skipped_not_passed():
    beam = member("G1", "GIR", 3.0, 0.0, 3.65, 6.0, 0.4, 0.7)
    column = member("C1", "COL", 6.303, 0.0, 2.0, 0.6, 0.6, 4.0)
    members = [beam, column]
    suspicions, checks = position_drift(boxes_from(members, FLOORS), members,
                                        thresholds_from({"watch_answers": {"threshold:drift_max_m": {"answer": 0.002}}}),
                                        REACH)
    assert suspicions == [] and checks[0]["result"] == "skipped"


def test_the_drift_fingerprint_does_not_depend_on_member_order():
    beam = member("G1", "GIR", 3.0, 0.0, 3.65, 6.0, 0.4, 0.7)
    column = member("C1", "COL", 6.303, 0.0, 2.0, 0.6, 0.6, 4.0)
    first, _ = drift([beam, column])
    second, _ = drift([column, beam])
    assert first[0].fingerprint == second[0].fingerprint


def test_all_short_beams_are_reported_as_skipped_pieces_not_as_no_beams():
    piece = member("FB3", "FGB", 10.0, 10.0, -0.2, 0.3, 0.65, 0.66)
    _, checks = connectivity(boxes_from([piece], FLOORS), [piece], 0.05)
    assert "小片" in checks[0]["detail"] and "梁が無い" not in checks[0]["detail"]
