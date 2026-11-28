"""新旧の図面の梁の対応づけ（revision_match）の試験。Claude と Codex の合意（2026-11-29）を条件にする"""
from src.services.revision_match import match_beams, summarize

GRIDS = {"2F": [{"axis": "X", "label": "X1", "coordinate": 0.0},
                {"axis": "X", "label": "X2", "coordinate": 8.4},
                {"axis": "X", "label": "X3", "coordinate": 16.8},
                {"axis": "Y", "label": "Y1", "coordinate": 0.0},
                {"axis": "Y", "label": "Y2", "coordinate": 7.0}]}


def beam(mid, name="G1", x=4.2, y=0.0, w=7.3, d=0.4, h=0.8, z=-0.4, floor="2F", typ="GIR"):
    return {"id": mid, "floor": floor, "type": typ, "name": name, "pos_x": x, "pos_y": y, "pos_z": z,
            "width": w, "depth": d, "height": h}


def by_status(results):
    out = {}
    for r in results:
        out.setdefault(r.status, []).append(r)
    return out


def test_size_change_still_matches_the_same_beam_and_reports_the_change():
    old = [beam("o1", d=0.4, h=0.8)]
    new = [beam("n1", d=0.45, h=0.9)]
    [m] = match_beams(old, new, GRIDS, GRIDS)
    assert m.status == "matched_grid" and m.old == ["o1"] and m.new == ["n1"]
    assert m.changes["depth"] == (0.4, 0.45) and m.changes["height"] == (0.8, 0.9)
    assert m.key == ("2F", "GIR", "G1", "X", "Y1", "X1", "X2")


def test_top_level_change_never_links_to_another_beam():
    # 同じ符号の G1 が Y1 と Y2 にある。新しい版では Y1 の G1 の天端だけが変わる
    old = [beam("o1", y=0.0, z=-0.4), beam("o2", y=7.0, z=-0.4)]
    new = [beam("n1", y=0.0, z=-0.2), beam("n2", y=7.0, z=-0.4)]
    pairs = {(tuple(r.old), tuple(r.new)) for r in match_beams(old, new, GRIDS, GRIDS)}
    assert pairs == {(("o1",), ("n1",)), (("o2",), ("n2",))}


def test_top_level_is_not_used_even_when_a_beam_moves_up_into_another_beams_height():
    # Y1 の G1 が、Y2 の G1 と同じ天端に変わっても、Y2 の梁には結びつかない
    old = [beam("o1", y=0.0, z=-0.6), beam("o2", y=7.0, z=-0.4)]
    new = [beam("n1", y=0.0, z=-0.4), beam("n2", y=7.0, z=-0.4)]
    pairs = {(tuple(r.old), tuple(r.new)) for r in match_beams(old, new, GRIDS, GRIDS)}
    assert (("o1",), ("n1",)) in pairs and (("o1",), ("n2",)) not in pairs


def test_two_beams_with_the_same_key_go_to_a_person_with_heights_as_hints():
    # 上下に重なる 2 本（同じ階・符号・区間）。高さだけで決めない
    old = [beam("o1", z=-0.4), beam("o2", z=-1.6)]
    new = [beam("n1", z=-0.4), beam("n2", z=-1.6)]
    results = by_status(match_beams(old, new, GRIDS, GRIDS))
    assert "matched_grid" not in results
    [amb] = results["ambiguous"]
    assert amb.old == ["o1", "o2"] and amb.new == ["n1", "n2"]
    assert sorted(h["pos_z"] for h in amb.hints) == [-1.6, -1.6, -0.4, -0.4]


def test_a_duplicate_on_one_side_only_is_not_matched_by_the_weak_key():
    old = [beam("o1"), beam("o2")]
    new = [beam("n1", y=0.15)]  # 寄りの範囲で同じ強い鍵になる
    results = by_status(match_beams(old, new, GRIDS, GRIDS))
    assert "matched_grid" not in results and "matched_near" not in results
    assert results["ambiguous"][0].old == ["o1", "o2"]


def test_a_split_beam_is_left_unresolved():
    old = [beam("o1", x=8.4, w=15.7)]                       # X1〜X3 の 1 本
    new = [beam("n1", x=4.2, w=7.3), beam("n2", x=12.6, w=7.3)]  # X1〜X2・X2〜X3 の 2 本
    [m] = match_beams(old, new, GRIDS, GRIDS)
    assert m.status == "split_merge" and m.old == ["o1"] and m.new == ["n1", "n2"]


def test_merged_beams_are_left_unresolved():
    old = [beam("o1", x=4.2, w=7.3), beam("o2", x=12.6, w=7.3)]
    new = [beam("n1", x=8.4, w=15.7)]
    [m] = match_beams(old, new, GRIDS, GRIDS)
    assert m.status == "split_merge" and m.old == ["o1", "o2"] and m.new == ["n1"]


def test_an_off_grid_small_beam_is_matched_by_the_weak_key_and_said_so():
    old = [beam("o1", name="B1", typ="BEM", y=3.0, d=0.3, w=7.6)]
    new = [beam("n1", name="B1", typ="BEM", y=3.0, d=0.3, w=7.6, h=0.65)]
    [m] = match_beams(old, new, GRIDS, GRIDS)
    assert m.status == "matched_near" and m.label.endswith("（弱い）")


def test_a_renamed_beam_is_old_only_and_new_only_not_a_guess():
    old = [beam("o1", name="G1")]
    new = [beam("n1", name="G2")]
    assert summarize(match_beams(old, new, GRIDS, GRIDS)) == {"old_only": 1, "new_only": 1}


def test_a_beam_without_grids_or_size_has_no_key():
    old = [beam("o1", floor="RF")]
    new = [beam("n1", w=None)]
    assert summarize(match_beams(old, new, GRIDS, GRIDS)) == {"no_key": 2}


def test_other_member_types_are_ignored():
    old = [beam("o1", typ="COL")]
    assert match_beams(old, [], GRIDS, GRIDS) == []


def test_north_south_beam_runs_along_an_x_grid():
    old = [beam("o1", x=8.4, y=3.5, w=0.4, d=6.3)]
    new = [beam("n1", x=8.4, y=3.5, w=0.4, d=6.3)]
    [m] = match_beams(old, new, GRIDS, GRIDS)
    assert m.status == "matched_grid" and m.key == ("2F", "GIR", "G1", "Y", "X2", "Y1", "Y2")
