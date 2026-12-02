from src.services.harness_v2 import s0_intake, s7_floors as floors


def record(number, value, *, state="確定", stage="S6"):
    return {**s0_intake.make_record(number, number, value, state, "文字", ["D16"], "合成した根拠",
                                    page="図-1"), "段": stage}


def zone(number, thickness=160):
    return record(number, {"階識別子": "2FL", "厚さ_mm": thickness})


def level(number, value, kind="コンクリート天端"):
    return record(number, {"高さの種類": kind, "高さ_1階基準_mm": value}, stage="S7")


def finish(number, value):
    return record(number, {"仕上げの厚さ_mm": value})


def edge(contact="小口", **values):
    return record("辺-1", {"辺": [[0, 0], [0, 1100]], "接する物": contact, **values})


def slab(number, top, **kwargs):
    return floors.floor_height(zone(number, kwargs.pop("thickness", 160)), level(f"高さ-{number}", top),
                               floor_datum=level("階", 3200), **kwargs)[0]


def test_converts_finish_and_keeps_provenance():
    floor = zone("区画-1")
    height = level("仕上げ-1", 3200, "仕上げ")
    sr = finish("厚さ-1", 45)
    row, question = floors.floor_height(floor, height, floor_datum=level("階", 3100), finish=sr)
    assert question is None and row["状態"] == "確定"
    assert row["値"]["天端_1階基準_mm"] == 3155
    assert row["値"]["下端_1階基準_mm"] == 2995
    assert row["値"]["天端の床からの高さ_mm"] == 55
    assert "仕上げの高さから直した" in row["出どころ"]
    assert row["頼った値"] == ["区画-1", "仕上げ-1", "厚さ-1", "階"]


def test_unknown_finish_stays_provisional_and_does_not_become_concrete_top():
    row, question = floors.floor_height(zone("区画-1"), level("仕上げ-1", 3200, "仕上げ"))
    assert row["値"]["仕上げの高さ_1階基準_mm"] == 3200
    assert row["値"]["天端_1階基準_mm"] is None and row["状態"] == "仮"
    assert question["入力の型"] == "I1"


def test_threshold_is_inclusive_and_configurable():
    a, b = slab("区画-1", 3200), slab("区画-2", 3180)
    row, question = floors.floor_edge(edge(), a, b)
    assert question is None and row["状態"] == "確定"
    assert row["値"]["段差_mm"] == 20
    assert row["値"]["立ち上がりの面積_mm2"] == 22000
    row, _ = floors.floor_edge(edge(), a, b, step_min_mm=21)
    assert row["値"]["段差_mm"] == 0
    assert row["値"]["立ち上がりの面積_mm2"] is None


def test_beam_sides_are_calculated_separately_without_adding_a_riser():
    beam = record("梁-1", {"天端_1階基準_mm": 3200})
    row, question = floors.floor_edge(edge("梁-1"), slab("区画-1", 3200), slab("区画-2", 3140), beam=beam)
    assert question is None and row["値"]["梁の側面の高さ_mm"] == [160, 220]
    assert row["値"]["側面と天端の差の照合"] is True
    assert row["値"]["立ち上がりの面積_mm2"] is None


def test_unequal_slab_depth_retains_both_results_and_flags_check():
    beam = record("梁-1", {"天端_1階基準_mm": 3200})
    row, question = floors.floor_edge(edge("梁-1"), slab("区画-1", 3200),
                                     slab("区画-2", 3140, thickness=185), beam=beam)
    assert row["値"]["梁の側面の高さ_mm"] == [160, 245]
    assert row["値"]["側面と天端の差の照合"] is False
    assert row["状態"] == "仮" and row["確かめ"] == "通らない"
    assert question is not None


def test_slope_at_the_edge_is_never_counted_as_a_step():
    sloped = floors.floor_height(zone("区画-1"), level("区画の高さ", 3200), slope=True)[0]
    row, _ = floors.floor_edge(edge(), sloped, slab("区画-2", 3100))
    assert row["値"]["扱い"] == "勾配"
    assert row["値"]["立ち上がりの面積_mm2"] is None
    beam = record("梁-1", {"天端_1階基準_mm": 3200})
    row, question = floors.floor_edge(edge("梁-1"), sloped, slab("区画-2", 3100), beam=beam)
    assert row["値"]["梁の側面の高さ_mm"] == [None, 260]
    assert question is not None and row["状態"] == "仮"


def test_unreadable_step_uses_finish_difference_only_after_section_route():
    a = floors.floor_height(zone("区画-1"), None, finish=finish("厚さ-1", 30))[0]
    b = floors.floor_height(zone("区画-2"), None, finish=finish("厚さ-2", 65))[0]
    source = edge(段差の記号あり=True)
    row, question = floors.floor_edge(source, a, b)
    assert row["値"]["戻す手"] == "7-2" and question is None
    row, question = floors.floor_edge(source, a, b, section_exhausted=True)
    assert row["状態"] == "仮" and row["値"]["段差_mm"] == 35
    assert row["値"]["立ち上がりの面積_mm2"] == 38500
    assert "仕上げ" in row["出どころ"] and question["入力の型"] == "I1"


def test_unknown_contact_is_not_treated_as_exposed():
    row, question = floors.floor_edge(edge("不明"), slab("区画-1", 3200), slab("区画-2", 3040))
    assert row["状態"] == "仮" and question is not None
    assert row["値"]["立ち上がりの面積_mm2"] is None


def test_unknown_storey_datum_keeps_measured_floor_provisional():
    row, question = floors.floor_height(zone("区画-1"), level("高さ-1", 3100))
    assert row["値"]["天端_1階基準_mm"] == 3100
    assert row["値"]["天端の床からの高さ_mm"] is None
    assert row["状態"] == "仮" and question["入力の型"] == "I1"


def test_water_slope_sides_use_the_elevations_at_the_edge():
    sloped = floors.floor_height(zone("区画-1"), level("区画の高さ", 3200),
                                  floor_datum=level("階", 3200), slope=True)[0]
    beam = record("梁-1", {"天端_1階基準_mm": 3200})
    source = edge("梁-1", 両側の辺の天端_1階基準_mm=[3170, None])
    row, question = floors.floor_edge(source, sloped, slab("区画-2", 3100), beam=beam)
    assert row["値"]["梁の側面の高さ_mm"] == [190, 260]
    assert row["値"]["段差_mm"] is None
    assert row["状態"] == "確定" and question is None
