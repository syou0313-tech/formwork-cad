"""基礎梁の側面と土間の上下関係。線の有無・正しい高さは断面で人が確認する。"""
from copy import deepcopy
from dataclasses import asdict

import pytest

from src.services.watches.core import DEFAULT_THRESHOLDS, summarize
from src.services.watches.ground_slab_contacts import ground_slab_contacts


FLOORS = [dict(id="f", name="基礎", elevation=0.0)]
DRAWINGS = [dict(id="d", filename="基礎伏図.pdf", page_count=3, content_sha256="a" * 64)]


def scene():
    # 梁天端と土間上面が同じ。長さ6m × 200mm の一面が控除対象。
    beam = dict(id="b", name="FG1", floor_id="f", type="FGB", width=6, depth=.4, height=.8,
                pos_x=3, pos_y=0, pos_z=-.4, adopted_source="geometry_b", adopted=8.4,
                source_drawing_id="d", source_page=2)
    slab = dict(id="s", name="S1", floor_id="f", type="SLB", width=6, depth=3, height=.2,
                pos_x=3, pos_y=1.7, pos_z=-.1, bottom_face_policy="exclude")
    contact = dict(other_id="s", other_type="SLB", face_idx=2, contact_area=1.2, deducted=True,
                   undetermined=False, deduction_rule="mlit_beam_slab_first", contact_plane="n:0:1:0:0.2")
    reason = dict(member_type="FGB", mode="standard", calculation_options={"slab_beam_contact": "deduct",
                  "cross_floor_contacts": True}, contacts=[contact], contact_deduction=1.2,
                  clamped_faces=0, overlap_removed_amount=0, undetermined_contacts=0)
    return [beam, slab], {"b": {"beam_reason": reason}}


def run(members, marks, *, floors=FLOORS, settings=None, drawings=DRAWINGS, **kw):
    return ground_slab_contacts(members, floors, settings or {}, marks, drawings=drawings, **kw)[0]


def test_only_measured_contact_is_the_upper_estimate_and_answer_cannot_change_quantities():
    members, marks = scene()
    saved = deepcopy((members, marks))
    [row] = run(members, marks)
    assert (row.low_m2, row.high_m2) == (0, 1.2)
    assert row.kind == "ground_slab_contacts" and row.convention == 53
    assert row.recommended is None and row.handling == "ask"
    assert row.fix is None and not row.changes_quantities
    assert row.location["drawing_id"] == "d" and row.location["page"] == 2
    assert row.location["source_sha256"] == "a" * 64
    assert set(row.location["member_ids"]) == {"b", "s"}
    content = row.evidence + row.question + "".join(row.details)
    for word in ("基礎伏図.pdf", "FG1", "S1", "断面", "下端", "厚さ", "200", "天端", "1.200"):
        assert word in content
    assert (members, marks) == saved
    result = summarize([row], [], {}, DEFAULT_THRESHOLDS)
    assert result["totals"]["unresolved"] == 1  # 小さくても自動承認しない
    assert result["totals"]["flagged_high_m2"] == 1.2


@pytest.mark.parametrize("change", [
    dict(bottom_face_policy=None), dict(bottom_face_policy="base", on_ground="true"),
    dict(bottom_face_policy="include", on_ground=True), dict(type="BSE"),
    dict(bottom_face_policy=None, on_ground="false"),
    dict(pos_z=.1),   # 土間下端 = 梁天端
    dict(pos_z=.15),  # 土間下端 > 梁天端
    dict(pos_z=-1), dict(height=0), dict(pos_z=None),
])
def test_unrelated_floor_slabs_and_no_side_overlap_are_not_targets(change):
    members, marks = scene()
    members[1].update(change)
    assert not run(members, marks)
    assert not run(members, {})


@pytest.mark.parametrize("typ,policy,raw", [("SLA", None, "true"), ("SLB", None, True), ("DOM", None, None)])
def test_accepts_the_same_ground_slab_types_as_the_calculation(typ, policy, raw):
    members, marks = scene()
    members[1].update(type=typ, bottom_face_policy=policy, on_ground=raw)
    marks["b"]["beam_reason"]["contacts"][0].update(other_type=typ)
    assert run(members, marks)


@pytest.mark.parametrize("rule", ["mlit_edge_contact", "mlit_cut_face", "mlit_slab_on_beam_top", "slab_after_beam_kept"])
def test_no_end_bottom_or_kept_faces(rule):
    members, marks = scene()
    marks["b"]["beam_reason"]["contacts"][0].update(deduction_rule=rule)
    assert not run(members, marks)


def test_no_estimate_from_non_deducted_or_absent_contacts():
    members, marks = scene()
    reason = marks["b"]["beam_reason"]
    reason["contacts"][0].update(deducted=False)
    assert not run(members, marks)
    reason["contacts"] = []
    assert not run(members, marks)


def test_do_not_repeat_another_watch_or_the_keep_policy():
    members, marks = scene()
    assert not run(members, marks, exclude={"s"})
    assert not run(members, marks, settings={"slab_beam_contact": "keep"})
    members[0]["is_locked"] = True
    assert not run(members, marks)


@pytest.mark.parametrize("case", ["missing", "stale", "old_mode", "wrong_settings", "fallback", "undetermined",
                                  "clamp", "overlap", "duplicate", "excess", "invalid_area", "wrong_type"])
def test_unreliable_measurement_is_unknown_and_never_added_to_totals(case):
    members, marks = scene()
    reason = marks["b"]["beam_reason"]
    c = reason["contacts"][0]
    if case == "missing":
        marks = None
    elif case == "old_mode":
        reason["mode"] = "net"
    elif case == "wrong_settings":
        reason["calculation_options"]["slab_beam_contact"] = "keep"
    elif case == "fallback":
        members[0]["adopted_source"] = "estimation_a"
    elif case == "undetermined":
        c.update(undetermined=True, deducted=False, contact_area=None)
    elif case == "clamp":
        reason["clamped_faces"] = 1
    elif case == "overlap":
        reason["overlap_removed_amount"] = .01
    elif case == "duplicate":
        reason["contacts"].append(c.copy())
    elif case == "excess":
        reason["contact_deduction"] = .8
    elif case == "invalid_area":
        c["contact_area"] = float("nan")
    elif case == "wrong_type":
        c["other_type"] = "BEM"
    [row] = run(members, marks, stale=(case == "stale"))
    assert row.low_m2 is row.high_m2 is None
    assert "不明" in row.evidence and "1.200" not in str(row.details)
    assert summarize([row], [], {}, DEFAULT_THRESHOLDS)["totals"]["unknown"] == 1


def test_without_measurements_distinguishes_long_edge_from_end_and_checks_side_distance():
    members, _ = scene()
    members[1].update(pos_x=9, pos_y=0)
    assert not run(members, {})
    members[1].update(pos_x=3, pos_y=1.703)
    assert not run(members, {})
    members[1]["pos_y"] = 1.702
    [row] = run(members, {})
    assert row.high_m2 is None


def test_distinct_floors_with_same_elevation_never_touch_and_settings_apply():
    members, marks = scene()
    members[1]["floor_id"] = "other"
    floors = FLOORS + [dict(id="other", name="1F", elevation=0)]
    assert not run(members, marks, floors=floors)
    floors[1]["elevation"] = 1
    members[1]["pos_z"] = -1.1
    assert run(members, marks, floors=floors)
    assert not run(members, marks, floors=floors, settings={"cross_floor_contacts": False})


def test_repeated_contact_faces_on_other_sides_and_multiple_beams_are_counted_once():
    members, marks = scene()
    reason = marks["b"]["beam_reason"]
    reason["contacts"].append(dict(reason["contacts"][0], face_idx=4, contact_plane="n:0:-1:0:0.2"))
    reason["contact_deduction"] = 2.4
    members[1].update(pos_y=0, depth=5)
    members.append(dict(members[0], id="b2", name="FG2", pos_y=1))
    marks["b2"] = deepcopy(marks["b"])
    rows = run(members, marks)
    assert sum(s.high_m2 for s in rows) == pytest.approx(4.8)
    assert [asdict(r) for r in run(members[::-1], marks)] == [asdict(r) for r in rows]


def test_unconfirmed_data_is_separate_from_measured_and_never_counted_as_zero():
    members, marks = scene()
    members.append(dict(members[0], id="b2", name="FG2", pos_y=3.4))
    rows = run(members, marks)
    assert len(rows) == 2 and len({r.key for r in rows}) == 2
    totals = summarize(rows, [], {}, DEFAULT_THRESHOLDS)["totals"]
    assert totals["unknown"] == 1 and totals["flagged_high_m2"] == 1.2


def test_evidence_change_reopens_answers_and_pages_have_distinct_keys():
    members, marks = scene()
    [row] = run(members, marks)
    accepted = next(op.value for op in row.options if op.resolves)
    settings = {"watch_answers": {row.key: dict(answer=accepted, fingerprint=row.fingerprint)}}
    assert summarize([row], [], settings, DEFAULT_THRESHOLDS)["totals"]["unresolved"] == 0
    updated = [dict(DRAWINGS[0], content_sha256="b" * 64)]
    [revised] = run(members, marks, drawings=updated)
    assert summarize([revised], [], settings, DEFAULT_THRESHOLDS)["totals"]["unresolved"] == 1
    members[1]["height"] = .19
    [resized] = run(members, marks)
    assert resized.fingerprint != row.fingerprint
    members.append(dict(members[0], id="b2", name="FG2", source_page=3))
    marks["b2"] = deepcopy(marks["b"])
    rows = run(members, marks)
    assert len(rows) == 2 and len({r.key for r in rows}) == 2
    assert {r.location["page"] for r in rows} == {2, 3}


def test_missing_pages_are_not_mapped_to_the_first_page():
    members, marks = scene()
    members[0]["source_page"] = None
    [row] = run(members, marks)
    assert row.location.get("page") is None and "頁不明" in str(row)


@pytest.mark.parametrize("plane", ["n:0:0:1:0", "n:0:0:-1:0.8", "n:0:0.600:0.800:3.0"])
def test_face_number_alone_never_identifies_a_vertical_side(plane):
    members, marks = scene()
    marks["b"]["beam_reason"]["contacts"][0].update(contact_plane=plane)
    assert not run(members, marks)


@pytest.mark.parametrize("plane", [None, "n:0:0:0:0", "n:bad:0:0:0"])
def test_unreadable_face_direction_is_unknown(plane):
    members, marks = scene()
    marks["b"]["beam_reason"]["contacts"][0].update(contact_plane=plane)
    [row] = run(members, marks)
    assert row.high_m2 is None


def test_review_separates_drawing_references_and_does_not_jump_to_a_different_plan():
    members, marks = scene()
    members[1].update(source_drawing_id="s2", source_page=1)
    drawings = DRAWINGS + [dict(id="s2", filename="土間伏図.pdf", page_count=1, content_sha256="c" * 64)]
    [row] = run(members, marks, drawings=drawings)
    assert "基礎伏図.pdf 2頁" in row.evidence and "土間伏図.pdf 1頁" in row.evidence
    assert "drawing_id" not in row.location and "page" not in row.location


def test_source_numbering_may_change_without_changing_the_face_amount():
    members, marks = scene()
    marks["b"]["beam_reason"]["contacts"][0]["face_idx"] = 14
    [row] = run(members, marks)
    assert row.high_m2 == 1.2 and "面 14" in row.details[0]


def test_a_single_slab_on_two_distinct_faces_never_reuses_a_deduction_from_another_slab():
    members, marks = scene()
    members.append(dict(members[1], id="s2", pos_y=-1.7, name="S2"))
    reason = marks["b"]["beam_reason"]
    reason["contacts"].append(dict(reason["contacts"][0], face_idx=3, other_id="s2", contact_plane="n:0:-1:0:0.2"))
    reason["contact_deduction"] = 2.4
    rows = run(members, marks)
    assert len(rows) == 2 and all(r.high_m2 == 1.2 for r in rows)
    assert sum(r.high_m2 for r in rows) == pytest.approx(2.4)


@pytest.mark.parametrize("plane", ["x:7.900:1", "x:0:-1", "y:-1.000:1", "y:0.013:-1"])
def test_accepts_orthogonal_vertical_planes_from_the_mesh(plane):
    members, marks = scene()
    marks["b"]["beam_reason"]["contacts"][0].update(contact_plane=plane, method="fast")
    [row] = run(members, marks)
    assert row.high_m2 == 1.2


def test_orthogonal_horizontal_plane_is_not_a_beam_side():
    members, marks = scene()
    marks["b"]["beam_reason"]["contacts"][0]["contact_plane"] = "z:-0.300:-1"
    assert not run(members, marks)


def _overlap_scene(other_face=4):
    members, marks = scene()
    reason = marks["b"]["beam_reason"]
    original = reason["contacts"][0]
    reason.update(overlap_removed_amount=.05, contact_deduction=1.65)
    # 梁の異なる面で側面1.2㎡と端面(0.3＋0.2−0.05)㎡。重なった分は端面でだけ引かない。
    for i, amount in enumerate((.30, .20)):
        reason["contacts"].append(dict(original, face_idx=other_face, contact_area=amount,
                                       contact_plane="x:6:1", other_id=f"footing-{i}", other_type="FND",
                                       deduction_rule="mlit_edge_contact"))
    return members, marks


def test_other_face_overlap_does_not_reduce_an_isolated_side():
    members, marks = _overlap_scene()
    [row] = run(members, marks)
    assert row.high_m2 == 1.2
    assert "1.200" in row.details[0]


def test_overlap_cannot_be_assigned_to_an_individual_row_on_the_same_face():
    members, marks = _overlap_scene(other_face=2)
    [row] = run(members, marks)
    assert row.high_m2 is None


def test_inconsistent_overlap_is_never_used():
    members, marks = _overlap_scene()
    reason = marks["b"]["beam_reason"]
    reason["contact_deduction"] = 1.70
    [row] = run(members, marks)
    assert row.high_m2 is None
    reason.update(overlap_removed_amount=.40, contact_deduction=1.30)
    [row] = run(members, marks)
    assert row.high_m2 is None


def test_single_beam_has_both_unaffected_and_unattributable_faces():
    members, marks = _overlap_scene()
    reason = marks["b"]["beam_reason"]
    reason["contacts"].append(dict(reason["contacts"][0], face_idx=4, contact_plane="x:6:1"))
    reason["contact_deduction"] += 1.2
    rows = run(members, marks)
    assert len(rows) == 2 and {r.high_m2 for r in rows} == {1.2, None}
    assert len({r.key for r in rows}) == 2
    assert sum("面 2" in r.details[0] for r in rows) == 1
    assert sum("面 4" in r.details[0] for r in rows) == 1


def test_small_confirmed_measurement_keeps_precision_even_when_the_ledger_rounds_to_tenths():
    from src.services.watches.core import suspicion_amount

    members, marks = scene()
    reason = marks["b"]["beam_reason"]
    reason["contacts"][0]["contact_area"] = .042
    reason["contact_deduction"] = .04
    [row] = run(members, marks)
    [out] = summarize([row], [], {}, DEFAULT_THRESHOLDS)["suspicions"]
    assert "0〜0.042㎡" in suspicion_amount(out)
    assert out["state"] == "unanswered" and not out["resolved"]
