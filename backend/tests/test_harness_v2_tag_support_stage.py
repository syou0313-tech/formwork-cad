"""符号と四辺を用いた支えが第5段の出口まで伝わることを確かめる。"""
from test_harness_v2_s5 import foundation_plan, outline
from test_harness_v2_s4 import line
from test_harness_v2_support_tags import link
from src.services.harness_v2 import s2_foundation, s5_stage


def inputs(missing=False):
    args = foundation_plan()
    ground = args[2]["図の土台"]["渡す図"]["plan"]
    ground["縮尺_mm_per_紙pt"] = 50
    ground["通り芯_mm"] = {"X": {"X1": 1000, "X2": 5000}, "Y": {"Y1": 2500, "Y2": 5000}}
    ground["交点"] = s2_foundation.support_grid(ground)
    lines = outline(16, 44, 24, 56) + outline(96, 44, 104, 56)
    # 一方の外周は途切れている。梁の二本線は底面の内側まで届く。
    lines[0:1] = [line(16, 44, 18, 44), line(22, 44, 24, 44)]
    args[-1][1].segments = lines + [line(20, 48, 100, 48), line(20, 52, 100, 52)]
    args[-1][1].words = []
    tags = [link(f"F{i}", (x, 2500), section={"幅_mm": 400, "せい_mm": 600})
            for i, x in enumerate((1000, 5000), 1)]
    for tag in tags:
        tag["値"]["柱の階"] = None
    if missing:
        tags[0]["値"]["断面"] = None
    args[3].update({"照合": tags, "断面": []})
    args[4]["スパン"][0]["値"]["線の端_mm"] = [[(1000, y), (5000, y)] for y in (2400, 2600)]
    return args


def test_tags_merge_contour_and_supply_both_end_faces_with_human_section_proof():
    result = s5_stage.run_stage(*inputs())
    rows = [r for r in result["支え"] if r["値"].get("種類") == "独立基礎"]
    assert len(rows) == 2
    assert all(r["値"]["断面の出どころ"] == "人" and len(r["値"]["四辺の原線"]) == 4 for r in rows)
    assert result["gate"][s5_stage.EXIT] == [1, 1]
    assert result["梁"][0]["値"]["内法の長さ_mm"] == 3600


def test_missing_tag_position_supplies_local_waiting_reason_and_prior_section_question():
    args = inputs(missing=True)
    args[-1][1].segments = args[-1][1].segments[5:]
    result = s5_stage.run_stage(*args)
    beam, = result["梁"]
    assert beam["値"]["内法の長さ_mm"] is None
    assert "符号" in beam["値"]["端ごとの確認待ち"]["始端"]
    assert "q-mark-F1" in beam["値"]["先に確かめる問い"]
    assert beam["値"]["端ごとの確認待ち"]["終端"] is None

def pending_mark():
    args = inputs()
    source = args[4]["スパン"].pop()
    mark = {**source, "対象": "伏図の符号と位置", "状態": "仮", "問いの番号": "q-beam",
            "値": {**source["値"], "種類": "大梁", "位置_mm": [3000, 2500],
                  "文字の向き_deg": 0, "断面の記録": "beam-section"}}
    mark["値"].pop("線の端_mm")
    args[4]["符号"] = [mark]
    args[3]["断面"] = [{"番号": "beam-section", "状態": "確定", "値": {
        "符号": mark["値"]["符号"], "部材の種類": "大梁", "断面": {"幅_mm": 200}}}]
    return args, source


def test_two_new_support_faces_identify_only_a_unique_measured_pair_for_an_unresolved_mark():
    args, _ = pending_mark()
    result = s5_stage.run_stage(*args)
    beam, = result["梁"]
    assert beam["値"]["内法の長さ_mm"] == 3600 and beam["状態"] == "確定"
    assert len(beam["値"]["線の対"]) == 2 and "beam-section" in beam["頼った値"]
    args[-1][1].segments += [line(20, 47, 100, 47), line(20, 51, 100, 51)]
    beam, = s5_stage.run_stage(*args)["梁"]
    assert beam["状態"] == "仮" and beam["値"]["内法の長さ_mm"] is None


def test_point_on_an_existing_grid_can_bind_an_unbound_tag_but_still_needs_four_edges():
    args = inputs()
    first = args[3]["照合"][0]
    first["値"]["位置_mm"] = {"X_mm": 3000, "Y_mm": 2500}
    original = s5_stage.run_stage(*args)
    pending, = [r for r in original["records"] if r["対象"] == "支え符号の交点待ち"]
    answers = {pending["問いの番号"]: {"点_紙pt": [20, 50]}}
    revised = s5_stage.run_stage(*args, answers=answers)
    row, = [r for r in revised["支え"] if r["値"].get("符号") == "F1"]
    assert row["値"]["位置_mm"] == [1000, 2500] and len(row["値"]["四辺の原線"]) == 4
    assert row["値"]["交点の出どころ"] == "人" and row["値"]["断面の出どころ"] == "人"
    args[-1][1].segments = []
    revised = s5_stage.run_stage(*args, answers=answers)
    row, = [r for r in revised["支え"] if r["値"].get("符号") == "F1"]
    assert row["値"]["位置_mm"] is None and row["値"]["外周_mm"] is None


def test_pick_one_of_two_positions_reconciles_the_contour_only_after_the_answer():
    args = inputs()
    args[-1][1].segments.extend(outline(26, 44, 34, 56))
    result = s5_stage.run_stage(*args)
    row, = [r for r in result["支え"] if r["値"].get("符号") == "F1"]
    assert row["値"]["探索結果"] == "複数" and row["値"]["位置_mm"] is None
    result = s5_stage.run_stage(*args, answers={row["問いの番号"]: {"点_紙pt": [30, 50]}})
    row, = [r for r in result["支え"] if r["値"].get("符号") == "F1"]
    assert row["値"]["位置_mm"] == [1500, 2500]
    assert row["出どころ"] == "人" and row["値"]["一致した輪郭"]

def test_existing_confirmed_span_reserves_the_same_support_faces():
    args, source = pending_mark()
    args[4]["スパン"] = [{**source, "番号": "existing-span"}]
    rows = s5_stage.run_stage(*args)["梁"]
    assert [r["値"]["内法の長さ_mm"] for r in rows if r["状態"] == "確定"] == [3600]
    assert len(rows) == 2 and sum(r["状態"] == "仮" for r in rows) == 1


def test_conflicting_wall_and_rejected_pair_are_kept_out_of_beam_quantities():
    args, _ = pending_mark()
    mark = args[4]["符号"][0]
    mark["値"]["位置の仮候補"] = {"線の端_mm": None}
    mark["理由"] = "梁と壁の候補が同じ線を使う"
    assert s5_stage.run_stage(*args)["gate"][s5_stage.EXIT] == [0, 1]
    args, source = pending_mark()
    args[4]["records"] = [{**source, "対象": "部材の線ではない対", "値": {
        **source["値"], "対象外": True}}]
    assert s5_stage.run_stage(*args)["gate"][s5_stage.EXIT] == [0, 1]


def test_face_observations_preserve_preceding_category_review():
    args, _ = pending_mark()
    mark = args[4]["符号"][0]
    mark["値"]["区分の配置待ち"] = "earlier-order"
    row, = s5_stage.run_stage(*args)["梁"]
    assert row["状態"] == "仮" and row["値"]["内法の長さ_mm"] == 3600
    assert row["値"]["内法の長さは仮"] and row["値"]["両端の支え"]["始端"]
    assert row["値"]["支えの面の観測"]["内法の長さ_mm"] == 3600
    assert row["理由"] == "両端の支持面を照合した。前段の区分の配置が確認待ち"
    assert "earlier-order" in row["頼った値"] and row["値"]["上流の梁の状態"] == "仮"


def test_one_sided_beam_keeps_null_length_under_category_review():
    args, _ = pending_mark()
    args[4]["符号"][0]["値"]["区分の配置待ち"] = "earlier-order"
    args[3]["照合"] = args[3]["照合"][:1]
    row, = s5_stage.run_stage(*args)["梁"]
    assert row["状態"] == "仮" and row["値"]["内法の長さ_mm"] is None
    assert row["値"]["両端の支え"] == {"始端": None, "終端": None}


def test_verified_span_under_category_review_passes_provisional_length_only():
    args = inputs()
    span = args[4]["スパン"][0]
    assert not span["値"].get("支えで照合した札")
    span.update({"状態": "仮", "理由": "先行区分とこの区分の確認待ち"})
    span["値"].update({"線の照合済み": True, "区分の配置待ち": "earlier-order", "決めた道": "隣から"})
    row = next(r for r in s5_stage.run_stage(*args)["梁"] if r["値"].get("線の端_mm"))
    assert row["状態"] == "仮" and row["値"]["内法の長さは仮"] and row["値"]["内法の長さ_mm"]
    span["値"]["線の照合済み"] = False
    assert all(r["値"]["内法の長さ_mm"] is None for r in s5_stage.run_stage(*args)["梁"])


def test_provisional_length_never_becomes_confirmed():
    args, _ = pending_mark()
    args[4]["符号"][0]["値"]["区分の配置待ち"] = "earlier-order"
    row, = s5_stage.run_stage(*args)["梁"]
    assert row["状態"] != "確定"


def test_two_foundation_tags_claiming_one_outline_remain_pending():
    from copy import deepcopy
    args = inputs()
    duplicate = deepcopy(args[3]["照合"][0])
    duplicate.update(番号="another-link")
    duplicate["値"]["番号"] = "another-mark"
    args[3]["照合"].append(duplicate)
    result = s5_stage.run_stage(*args)
    competing = [r for r in result["支え"] if r["値"].get("符号") == "F1"]
    assert len(competing) == 2
    assert all(r["状態"] == "不明" and r["値"]["位置_mm"] is None and r["問いの番号"] for r in competing)
    assert result["gate"][s5_stage.EXIT] == [0, 1]


def test_beam_reaching_nested_pedestals_is_measured_at_their_faces():
    args, _ = pending_mark()
    raw = args[-1][1]
    raw.segments[-2:] = [line(22, 48, 98, 48), line(22, 52, 98, 52)]
    for i, x in enumerate((20, 100)):
        raw.segments.extend(outline(x-2, 46, x+2, 54))
        tag = link(f"FP{i}", (50*x, 2500), section={"幅_mm": 200, "せい_mm": 400})
        tag["値"]["柱の階"] = None
        args[3]["照合"].append(tag)
        args[3]["断面"].append({"番号": tag["値"]["断面の記録"], "状態": "確定",
                              "値": {"符号": tag["値"]["符号"], "部材の種類": "基礎柱"}})
    result = s5_stage.run_stage(*args)
    actual = result["梁"][0]["値"]
    supports = {r["番号"]: r["値"]["種類"] for r in result["支え"]}
    assert actual["内法の長さ_mm"] == 3800
    assert [supports[n] for n in actual["両端の支え"].values()] == ["基礎の上の台"] * 2
    args[3]["照合"][-1]["値"]["断面"] = None
    result = s5_stage.run_stage(*args)
    actual = result["梁"][0]["値"]
    assert actual["内法の長さ_mm"] is None
    assert "q-mark-FP1" in actual["先に確かめる問い"]


def identified_only(args, source):
    """第4段の同定した線の対だけがある梁。札は符号の行にあり、梁の行は札の位置を持たない。"""
    mark = args[4]["符号"][0]
    value = {k: v for k, v in source["値"].items() if k not in ("線の端_mm", "線の対", "支えの記録")}
    args[4]["スパン"] = [{**source, "状態": "仮", "番号": "identified-span", "値": {
        **value, "符号の札": mark["番号"], "決めた道": "符号の札", "線の照合済み": False,
        "通り芯の区間": None, "内法の長さ_mm": None}}]
    mark["値"]["同定した線の対"] = {"元の対の記録": ["x"]}
    return mark


def test_identified_pair_only_beam_is_resolved_by_its_tag_when_both_ends_are_confirmed_supports():
    args, source = pending_mark()
    mark = identified_only(args, source)
    beam, = s5_stage.run_stage(*args)["梁"]
    assert beam["値"]["内法の長さ_mm"] == 3600 and beam["値"]["線の照合済み"] is True
    assert beam["値"]["符号の札"] == mark["番号"] and "同定した線の対" not in beam["値"]


def test_identified_pair_only_beam_stays_pending_when_one_end_has_no_confirmed_support():
    args, source = pending_mark()
    identified_only(args, source)
    args[3]["照合"][1]["値"]["断面"] = None
    beam, = s5_stage.run_stage(*args)["梁"]
    assert beam["値"]["内法の長さ_mm"] is None and beam["値"]["線の照合済み"] is False


def test_identified_pair_only_beams_with_two_tags_claiming_one_pair_stay_pending():
    from copy import deepcopy
    args, source = pending_mark()
    mark = identified_only(args, source)
    other = deepcopy(mark)
    other["番号"] = "other-mark"
    other["値"]["位置_mm"] = [3200, 2500]
    args[4]["符号"].append(other)
    args[4]["スパン"].append({**deepcopy(args[4]["スパン"][0]), "番号": "other-span"})
    args[4]["スパン"][1]["値"]["符号の札"] = "other-mark"
    rows = s5_stage.run_stage(*args)["梁"]
    assert len(rows) == 2 and all(r["値"]["内法の長さ_mm"] is None for r in rows)


def offset_mark(args, centre_y, box=True, number="beam-offset"):
    """梁の二本線（Y2400〜2600）の外側に添えた札。文字の枠は高さ150mm。"""
    base = args[4]["符号"][0]
    mark = {**base, "番号": number, "値": {**base["値"], "位置_mm": [3000, centre_y]}}
    mark["値"]["bbox_mm"] = [2900, centre_y - 75, 3100, centre_y + 75] if box else None
    return mark


def test_tag_beside_the_pair_is_measured_from_the_text_box_edge_when_the_centre_is_just_outside_the_radius():
    args, _ = pending_mark()
    args[4]["符号"] = [offset_mark(args, 3250)]   # 中心は帯の縁から650mm・文字の枠の縁からは575mm
    beam, = s5_stage.run_stage(*args)["梁"]
    assert beam["状態"] == "確定" and beam["値"]["内法の長さ_mm"] == 3600
    assert len(beam["値"]["線の対"]) == 2 and beam["値"]["線の照合済み"]


def test_tag_whose_box_edge_is_also_outside_the_radius_or_has_no_box_stays_provisional():
    for centre, box in ((3250, False), (3500, True)):   # 枠なし／枠の縁まで825mm
        args, _ = pending_mark()
        args[4]["符号"] = [offset_mark(args, centre, box)]
        beam, = s5_stage.run_stage(*args)["梁"]
        assert beam["状態"] == "仮" and beam["値"]["内法の長さ_mm"] is None


def test_box_edge_measurement_never_takes_a_pair_already_matched_by_the_centre():
    args, _ = pending_mark()
    near = args[4]["符号"][0]
    args[4]["符号"] = [near, offset_mark(args, 3250)]
    rows = {r["値"].get("位置_mm")[1]: r for r in s5_stage.run_stage(*args)["梁"] if r["値"].get("位置_mm")}
    assert rows[2500]["状態"] == "確定" and rows[2500]["値"]["内法の長さ_mm"] == 3600
    assert rows[3250]["状態"] == "仮" and rows[3250]["値"]["内法の長さ_mm"] is None


def _joined_marks(second_y):
    from copy import deepcopy

    args, source = pending_mark()
    first = identified_only(args, source)
    other = deepcopy(first)
    other.update(番号="second-mark", 問いの番号="q-second-mark")
    other["値"]["位置_mm"] = [3200, second_y]
    args[4]["符号"].append(other)
    parent = args[4]["スパン"][0]
    parent["頼った値"] = [first["番号"], other["番号"]]
    parent["値"].update({"同定した線の対": first["値"]["同定した線の対"], "候補の札": parent["頼った値"],
                        "先に確かめる問い": ["q-beam", "q-second-mark"], "区分の配置待ち": "category-order"})
    return args


def test_separate_supports_recover_both_labels_from_one_unverified_pair_without_counting_the_parent():
    args = _joined_marks(5000)
    raw = args[-1][1]
    raw.segments += outline(16, 94, 24, 106) + outline(96, 94, 104, 106)
    raw.segments += [line(20, 98, 100, 98), line(20, 102, 100, 102)]
    for i, x in enumerate((1000, 5000), 3):
        tag = link(f"F{i}", (x, 5000), section={"幅_mm": 400, "せい_mm": 600})
        tag["値"]["柱の階"] = None
        args[3]["照合"].append(tag)
    result = s5_stage.run_stage(*args)
    beams = result["梁"]
    assert len(beams) == 2
    assert {b["値"]["符号の札"] for b in beams} == {"beam", "second-mark"}
    assert len({tuple(b["値"]["線の対"]) for b in beams}) == 2
    assert len({n for b in beams for n in b["値"]["両端の支え"].values()}) == 4
    assert all(b["値"]["内法の長さ_mm"] == 3600 and b["状態"] == "仮" for b in beams)
    assert all("identified-span" in b["頼った値"] and "category-order" in b["頼った値"] for b in beams)
    assert {b["問いの番号"] for b in beams} == {"q-beam", "q-second-mark"}


def test_grouped_labels_on_one_physical_beam_or_without_full_evidence_keep_the_original_questions():
    for y in (2500, 5000):
        args = _joined_marks(y)
        beam, = s5_stage.run_stage(*args)["梁"]
        assert beam["状態"] == "仮" and beam["値"]["内法の長さ_mm"] is None
        assert set(beam["値"]["先に確かめる問い"]) == {"q-beam", "q-second-mark"}
        assert "identified-span" in beam["頼った値"]
