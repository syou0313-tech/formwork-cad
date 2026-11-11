"""読取の検査（reading_checks）。DB を使わない。"""
from src.services.reading_checks import overlay_from_grid_labels, overlay_from_members, run_checks

OVERLAY = {"x_scale": 0.03, "x_offset": 0.8, "y_scale": -0.02, "y_offset": 0.6, "source": "grid_labels"}


def member(id_, kind, name, width, depth, height, x=0.0, y=0.0, **extra):
    return {"id": id_, "type": kind, "name": name, "width": width, "depth": depth, "height": height,
            "pos_x": x, "pos_y": y, "pos_z": 0.0, "relative_x": x, "relative_y": y, "properties": None,
            "bottom_face_policy": None, "ai_extracted": extra.pop("ai_extracted", {}),
            "source_bbox": extra.pop("source_bbox", None), **extra}


def word(text, x, y):
    return {"text": text, "bbox_2d": [x - 0.002, y - 0.002, x + 0.002, y + 0.002]}


def codes(result, id_):
    return [flag["code"] for flag in result["flags"][id_]]


def test_missing_length_is_an_error_named_in_site_words():
    result = run_checks([member("a", "FGB", "FB3", 0.3, 0.0, 0.65)], [], OVERLAY)
    messages = [f["message"] for f in result["flags"]["a"]]
    assert "長さが読めていません" in messages and result["flags"]["a"][0]["severity"] == "error"


def test_unread_level_is_an_error_until_a_person_enters_it():
    unread = member("a", "FND", "F1", 2.3, 2.7, 2.4, ai_extracted={"level_source": "unresolved"})
    assert "LEVEL_MISSING" in codes(run_checks([unread], [], OVERLAY), "a")
    unread["properties"] = {"input_review": {"level_value_m": -0.35}}
    assert "LEVEL_MISSING" not in codes(run_checks([unread], [], OVERLAY), "a")


def _read_by_labels(unresolved, level_text=None, name="C1"):
    """符号の一覧を使う読取が入れた部材（読取の根拠に、内部の印が残っている）"""
    raw = {"level": {"reference": "bottom", "value_m": 0.0, "datum": "floor", "source_text": level_text}} if level_text else {}
    return member("a", "COL", name, 1.1, 1.1, 4.5, ai_extracted={
        "level_source": "floor_bottom" if level_text else "unresolved",
        "input_evidence": {"unresolved_fields": unresolved, "raw_input_evidence": raw}})


def test_default_level_is_shown_as_a_default_not_as_a_reading():
    """取込が入れた既定の高さ（図面の記載ではない）は、既定値であることと根拠を、人向けの文で出す"""
    assumed = _read_by_labels(["level.assumed"], "既定: 柱は、階の床から立ち上がる")
    flags = {f["code"]: f for f in run_checks([assumed], [], OVERLAY)["flags"]["a"]}
    assert flags["LEVEL_ASSUMED"]["severity"] == "warn"
    assert flags["LEVEL_ASSUMED"]["message"] == "高さの基準は既定値です（柱は、階の床から立ち上がる）。図面で確かめてください"
    assert "LEVEL_MISSING" not in flags and "AI_NOTE" not in flags, "内部の印を『AI の申し送り』として出さない"
    # 人が天端を入れたら、既定値の印は出さない
    assumed["properties"] = {"input_review": {"level_value_m": 0.0}}
    assert "LEVEL_ASSUMED" not in codes(run_checks([assumed], [], OVERLAY), "a")


def test_member_without_a_symbol_and_bracketed_beam_are_named_in_plain_words():
    unnamed = _read_by_labels(["name", "level.assumed"], "既定: 柱は、階の床から立ち上がる", name="符号未入力")
    flags = {f["code"]: f for f in run_checks([unnamed], [], OVERLAY)["flags"]["a"]}
    assert flags["NAME_MISSING"]["severity"] == "error" and "符号が入っていません" in flags["NAME_MISSING"]["message"]
    assert "AI_NOTE" not in flags
    special = _read_by_labels(["level.special"])
    special_flags = {f["code"]: f for f in run_checks([special], [], OVERLAY)["flags"]["a"]}
    assert {"LEVEL_MISSING", "LEVEL_SPECIAL"} <= set(special_flags)
    assert "括弧つきの符号" in special_flags["LEVEL_SPECIAL"]["message"]


def test_other_notes_from_the_reading_are_still_shown():
    noted = _read_by_labels(["柱脚は別図による"])
    messages = [f["message"] for f in run_checks([noted], [], OVERLAY)["flags"]["a"] if f["code"] == "AI_NOTE"]
    assert messages == ["AI の申し送り: 柱脚は別図による"]


def test_member_added_by_hand_without_a_level_also_needs_one():
    added = member("a", "COL", "C4", 1.0, 1.0, 0.35, ai_extracted=None)
    assert "LEVEL_MISSING" in codes(run_checks([added], [], OVERLAY), "a")
    added["pos_z"] = -0.175
    assert "LEVEL_MISSING" not in codes(run_checks([added], [], OVERLAY), "a")


def test_length_that_disagrees_with_the_read_area_is_found():
    # 読取範囲は東西 4.25m 分（0.1275）。長さは 0.65m と読んでいる
    wrong = member("a", "FGB", "FB3", 0.65, 0.3, 0.65, source_bbox=[0.5, 0.5, 0.6275, 0.51])
    assert "LENGTH_BBOX" in codes(run_checks([wrong], [], OVERLAY), "a")
    right = member("b", "FGB", "FB3", 4.25, 0.3, 0.65, source_bbox=[0.5, 0.5, 0.6275, 0.51])
    assert "LENGTH_BBOX" not in codes(run_checks([right], [], OVERLAY), "b")


def test_same_symbol_with_different_section_is_found_but_small_step_is_not():
    result = run_checks([member("a", "COL", "C1", 1.0, 1.0, 3.0), member("b", "COL", "C1", 0.6, 1.1, 3.0, x=5)], [], OVERLAY)
    assert "SAME_SYMBOL" in codes(result, "a") and "SAME_SYMBOL" in codes(result, "b")
    steps = run_checks([member("c", "FGB", "FG3", 7.35, 0.915, 2.55), member("d", "FGB", "FG3", 6.75, 0.915, 2.61, y=8)], [], OVERLAY)
    assert "SAME_SYMBOL" not in codes(steps, "c")


def test_number_not_on_the_drawing_is_found():
    filler = [word(str(n), 0.9, 0.9) for n in range(100, 140)] + [word("915(900)", 0.9, 0.9), word("2610(2400)", 0.9, 0.9)]
    ok = run_checks([member("a", "FGB", "FG3", 7.35, 0.915, 2.61)], filler, OVERLAY)
    assert "NOT_IN_TEXT" not in codes(ok, "a")
    typo = run_checks([member("b", "FGB", "FG3", 7.35, 0.915, 2.16)], filler, OVERLAY)
    assert "NOT_IN_TEXT" in codes(typo, "b")


def test_number_elsewhere_on_the_page_but_not_near_the_member_is_found():
    words = [word(str(n), 0.1, 0.1) for n in range(100, 140)] + [word("600", 0.1, 0.1), word("1100", 0.1, 0.1),
                                                                 word("1000x1000", 0.5, 0.5)]
    misread = member("a", "COL", "C1", 0.6, 1.1, 3.0, source_bbox=[0.49, 0.49, 0.51, 0.51])
    assert "NOT_NEAR" in codes(run_checks([misread], words, OVERLAY), "a")


def test_beam_end_touching_nothing_is_found():
    lone = member("a", "GIR", "G1", 4.0, 0.3, 0.7)
    column = member("b", "COL", "C1", 0.6, 0.6, 3.0, x=2.0)
    result = run_checks([lone, column], [], OVERLAY)
    assert [f["message"] for f in result["flags"]["a"] if f["code"] == "DANGLING"] == ["西の端がどこにも繋がっていません"]


def test_symbol_on_the_plan_without_a_member_nearby_is_reported_and_sections_are_not():
    present = member("a", "FND", "F1", 2.3, 2.7, 2.4)
    # 図面座標へ: x=0.03*X+0.8, y=-0.02*Y+0.6
    words = [word("F1", 0.8, 0.6), word("F1", 0.8 + 0.03 * 8, 0.6), word("F2", 0.8 + 0.03 * -1, 0.6 - 0.02 * 1),
             word("F1", 0.05, 0.05)]  # 最後は平面図の外（断面図）
    other = member("b", "COL", "C1", 1.0, 1.0, 1.0, x=9)
    result = run_checks([present, other], words, OVERLAY)
    found = {(s["symbol"], s["sample_member_id"]) for s in result["missing_symbols"]}
    assert found == {("F1", "a"), ("F2", None)}
    assert next(s for s in result["missing_symbols"] if s["symbol"] == "F2")["type"] == "FND"


def test_variable_height_entered_by_a_person_is_warned():
    beam = member("a", "FGB", "FG11", 7.4, 0.6, 2.6, pos_z=-1.25, ai_extracted={"input_evidence": {
        "variable_height": {"source_text": "2650～2600"}}})
    assert "VARIABLE_HEIGHT" in codes(run_checks([beam], [], OVERLAY), "a")


def test_member_from_another_page_is_not_compared_with_this_pages_text():
    filler = [word(str(n), 0.9, 0.9) for n in range(100, 140)]
    other_page = member("a", "FGB", "FG3", 7.35, 0.915, 2.16, pos_z=-1.0, source_bbox=[0.5, 0.5, 0.6, 0.51])
    assert "NOT_IN_TEXT" in codes(run_checks([other_page], filler, OVERLAY), "a")
    result = run_checks([other_page], filler, OVERLAY, page_member_ids=set())
    assert not {"NOT_IN_TEXT", "NOT_NEAR", "LENGTH_BBOX"} & set(codes(result, "a"))


def test_symbol_that_belongs_to_another_floor_is_not_reported():
    present = member("a", "COL", "C1", 1.0, 1.0, 3.0)
    words = [word("FG3", 0.8 + 0.03 * 1, 0.6)]
    assert run_checks([present], words, OVERLAY)["missing_symbols"]
    assert not run_checks([present], words, OVERLAY, frozenset({"FG3"}))["missing_symbols"]


def test_wall_thickness_with_small_buildup_is_not_warned():
    result = run_checks([member("a", "WAL", "W15", 5, 0.15, 3), member("b", "WAL", "W15", 5, 0.175, 3, y=4)], [], OVERLAY)
    assert "SAME_SYMBOL" not in codes(result, "a")


def test_ground_slab_counted_with_bottom_is_warned():
    slab = member("a", "SLB", "土間", 7.4, 6.75, 0.15)
    assert "ON_GROUND" in codes(run_checks([slab], [], OVERLAY), "a")
    slab["bottom_face_policy"] = "exclude"
    assert "ON_GROUND" not in codes(run_checks([slab], [], OVERLAY), "a")


def placed(id_, x, y, gx, gy):
    return member(id_, "COL", "C", 1, 1, 1, x=x, y=y, ai_extracted={"input_evidence": {"placement": {"grid_x": gx, "grid_y": gy}}})


def test_overlay_from_grid_labels_and_members():
    members = [placed("a", 0.0, 0.0, "Y2", "X4"), placed("b", -7.4, 19.7, "Y1", "X1")]
    words = [word("Y2", 0.805, 0.08), word("Y1", 0.555, 0.08), word("X4", 0.33, 0.643), word("X1", 0.33, 0.174)]
    overlay = overlay_from_grid_labels(words, members)
    assert round(overlay["x_scale"] * -7.4 + overlay["x_offset"], 6) == 0.555
    assert round(overlay["y_scale"] * 19.7 + overlay["y_offset"], 6) == 0.174
    assert overlay_from_grid_labels([], members) is None

    boxed = [member(str(i), "COL", "C", 1, 1, 1, x=float(i), y=float(i), source_bbox=[0.1 + i * 0.03, 0.9 - i * 0.02, 0.12 + i * 0.03, 0.92 - i * 0.02])
             for i in range(5)]
    fitted = overlay_from_members(boxed)
    assert round(fitted["x_scale"], 6) == 0.03 and round(fitted["y_scale"], 6) == -0.02


# ---------------------------------------------------------------- 端部と中央で断面が違う梁（2026-11-11・確認 3-7）
def test_section_variants_reads_distinct_sections_from_the_schedule_remark():
    from src.services.reading_checks import section_variants

    assert section_variants("端部 950x1,300 / 中央 750x1,300（ハンチ長=2,230mm） ［PC大梁リスト］") == [(950, 1300), (750, 1300)]
    assert section_variants("YA4端側 950×1,350 / 中央 850×1,350 / YA2端側 950×1,350（ハンチ長=1,900mm / 1,825mm）") == [
        (950, 1350), (850, 1350)]
    # 断面が 1 つ（違いは配筋だけ）・断面の表記が無い備考は、違う断面として扱わない
    assert section_variants("350x600 (端部／中央) ［小梁リスト（2）］") == [(350, 600)]
    assert section_variants("スラブ厚150 ［スラブリスト］") == []
    assert section_variants(None) == []


def test_beam_with_different_end_and_centre_sections_is_flagged_with_both_sections():
    from src.services.reading_checks import run_checks

    beam = {"id": "g1", "type": "GIR", "name": "PG3", "width": 8.4, "depth": 0.95, "height": 1.3,
            "pos_x": 0.0, "pos_y": 0.0, "pos_z": 0.0, "ai_extracted": {}, "properties": {}}
    plain = {**beam, "id": "g2", "name": "B60"}
    column = {**beam, "id": "c1", "type": "COL", "name": "C1", "width": 0.8, "depth": 0.8, "height": 4.5}
    remarks = {"g1": "端部 950x1,300 / 中央 750x1,300（ハンチ長=2,230mm）", "g2": "350x600 (端部／中央)",
               "c1": "端部 950x1,300 / 中央 750x1,300"}
    flags = run_checks([beam, plain, column], [], None, schedule_remarks=remarks)["flags"]
    varies = [flag for flag in flags["g1"] if flag["code"] == "SECTION_VARIES"]
    assert len(varies) == 1 and varies[0]["severity"] == "warn"
    assert "950×1300／750×1300" in varies[0]["message"] and "今の断面は 幅 950×せい 1300 です" in varies[0]["message"]
    assert not [flag for flag in flags["g2"] if flag["code"] == "SECTION_VARIES"]
    assert not [flag for flag in flags["c1"] if flag["code"] == "SECTION_VARIES"]      # 梁だけ
    # 備考を渡さない呼び出しは今までどおり
    assert not [flag for flag in run_checks([beam], [], None)["flags"]["g1"] if flag["code"] == "SECTION_VARIES"]
