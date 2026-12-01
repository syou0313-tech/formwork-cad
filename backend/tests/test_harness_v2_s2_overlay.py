"""読取のハーネス v2 の S2 の 2-5 図どうしの重ね合わせ（板 T-V2-S2・決定 30・D23）。AI は呼ばない。
図は S0 の唯一の正の図の形（test_harness_v2_s2 の作り方）。2-1〜2-4 を通してから 2-5 に渡す。"""
from src.services.harness_v2 import s2_grid as s2
from src.services.harness_v2 import s2_overlay as ov
from src.services.harness_v2 import s2_spacing as sp
from tests.test_harness_v2_s2 import plan, text
from tests.test_harness_v2_s2_spacing import dim_h, with_dims


def item(fig, label="テスト#p1"):
    grids = s2.read_grids(fig, label)
    return {"figure": fig, "grids": grids, "spacings": sp.read_spacings(fig, grids, label), "page": label}


def grid_at(it, name):
    return next(g["位置"] for g in it["grids"]["grids"] if g["名前"] == name)


def test_two_plans_drawn_at_different_places_meet_at_the_same_building_intersections():
    a = item(plan(decided=True, scale=100, number="S0-t-p1-f1"))
    b = item(plan(xs=(45, 65, 85), ys=(105, 75, 45), decided=True, scale=100, number="S0-t-p2-f1"), "テスト#p2")
    got = ov.overlay([a, b])
    pa, pb = got["figures"]["S0-t-p1-f1"], got["figures"]["S0-t-p2-f1"]
    assert pa["結果"] == pb["結果"] == "重ねた" and pa["状態"] == "確定"
    # 原点は一番小さい番号の X 通りと Y 通りの交点（D23）・向きは番号の増える方
    assert pa["建物の座標"]["原点"] == {"X": "X1", "Y": "Y1"}
    for it, p in ((a, pa), (b, pb)):
        assert ov.to_building(p, grid_at(it, "X1"), grid_at(it, "Y1")) == (0.0, 0.0)
        assert ov.to_building(p, grid_at(it, "X2"), grid_at(it, "Y2")) == (2000.0, 3000.0)
    # Y1 は頁の下（頁の y は下向き）なので、Y の軸は頁の y と逆向き
    assert pa["建物の座標"]["軸"]["Y"]["図の向き"] == "y" and pa["建物の座標"]["軸"]["Y"]["向き"] == -1
    cross = got["intersections"][("X3", "Y3")]
    assert cross["状態"] == "確定" and cross["位置"] == [4000.0, 6000.0] and len(cross["図"]) == 2
    assert got["summary"]["重ねた"] == 2 and got["summary"]["交点の食い違い"] == 0


def test_building_positions_come_from_the_spacing_chain_and_reach_grids_missing_in_one_figure():
    a = item(with_dims([dim_h(50, 70, 130, 2000), dim_h(70, 90, 130, 2000)], decided=True, scale=100,
                       number="S0-t-p1-f1"))
    b = item(plan(x_names=("X2", "X3", "X4"), decided=True, scale=100, number="S0-t-p2-f1"), "テスト#p2")
    got = ov.overlay([a, b])
    xs = got["building"][("X", "X")]["位置"]
    assert {n: v["位置"] for n, v in xs.items()} == {"X1": 0.0, "X2": 2000.0, "X3": 4000.0, "X4": 6000.0}
    assert xs["X2"]["出どころ"] == "寸法" and xs["X2"]["状態"] == "確定"
    pb = got["figures"]["S0-t-p2-f1"]
    assert pb["結果"] == "重ねた"
    # 原点 X1 の描かれていない図も、建物の原点（X1）で重なる
    assert ov.to_building(pb, grid_at(b, "X2"), grid_at(b, "Y1")) == (2000.0, 0.0)
    rec = next(r for r in got["records"] if r["番号"] == "S0-t-p2-f1-place")
    assert rec["段"] == "S2" and "D23" in rec["決まり"] and rec["状態"] == "確定" and rec["確かめ"] == "通った"
    assert rec["値"]["原点"]["状態"] == "確定" and rec["値"]["原点"]["手"] == "2-5"


def test_figure_whose_grid_is_more_than_20mm_off_the_building_stops_and_asks_with_i3():
    a = item(with_dims([dim_h(50, 70, 130, 2000), dim_h(70, 90, 130, 2000)], decided=True, scale=100,
                       number="S0-t-p1-f1"))
    # b の X3 は X2 から 21 mm（紙）＝ 2,100 mm。寸法の数字 2000 と合わないので b の 2-4 は確定せず、2-5 で 100 mm ずれる
    b = item(with_dims([dim_h(50, 70, 130, 2000), dim_h(70, 91, 130, 2000)], xs=(50, 70, 91), decided=True,
                       scale=100, number="S0-t-p2-f1"), "テスト#p2")
    got = ov.overlay([a, b])
    pb = got["figures"]["S0-t-p2-f1"]
    assert pb["結果"] == "止めて聞く" and pb["状態"] == "不明"
    assert abs(pb["ずれ"]["X3"] - 100.0) < 0.5
    q = next(q for q in got["questions"] if q["番号"] == pb["問い"])
    assert q["入力の型"] == "I3" and q["手"] == "2-5" and q["候補"]
    assert got["figures"]["S0-t-p1-f1"]["結果"] == "重ねた"


def test_elevation_with_y_named_vertical_grids_is_placed_on_the_building_y_axis_only():
    a = item(plan(decided=True, scale=100, number="S0-t-p1-f1"))
    elev = plan(x_names=("Y1", "Y2", "Y3"), xs=(40, 70, 100), y_names=(), ys=(), decided=True, scale=100,
                number="S0-t-p3-f1")
    elev["kind"] = "elevation"
    e = item(elev, "テスト#p3")
    got = ov.overlay([a, e])
    assert got["axes"]["Y"]["軸"] == "Y" and got["axes"]["Y"]["出どころ"] == "伏図の線の向き"
    pe = got["figures"]["S0-t-p3-f1"]
    assert pe["結果"] == "重ねた" and set(pe["建物の座標"]["軸"]) == {"Y"}
    assert pe["建物の座標"]["軸"]["Y"]["図の向き"] == "x"
    assert ov.to_building(pe, grid_at(e, "Y2"), 0.0) == (None, 3000.0)


def test_detail_without_grids_is_linked_by_member_codes_on_the_shelf_not_asked():
    a = item(plan(decided=True, scale=100, number="S0-t-p1-f1"))
    detail = plan(x_names=(), xs=(), y_names=(), ys=(), extra_texts=[text("FG1", 60, 60), text("C1", 70, 70),
                                                                     text("D10@200", 60, 80)],
                  decided=True, scale=100, number="S0-t-p4-f1")
    detail["kind"] = "detail"
    got = ov.overlay([a, item(detail, "テスト#p4")])
    pd = got["figures"]["S0-t-p4-f1"]
    assert pd["結果"] == "符号で結ぶ" and pd["状態"] == "仮" and pd["問い"] is None
    shelf = next(r for r in got["records"] if r["番号"] == pd["棚"])
    assert shelf["仮置き"]["使う段の手"] == ov.CODE_STEP and shelf["仮置き"]["最初の読み"]["符号"] == ["C1", "FG1"]
    assert shelf["仮置き"]["行き先"] == "未定（使う段で決める）"
    assert got["summary"]["符号で結ぶ"] == 1 and not got["questions"]


def test_figure_without_grids_or_codes_stops_and_asks_which_grids_with_i3():
    a = item(plan(decided=True, scale=100, number="S0-t-p1-f1"))
    bare = plan(x_names=(), xs=(), y_names=(), ys=(), extra_texts=[text("詳細", 60, 60)], decided=True, scale=100,
                number="S0-t-p5-f1")
    got = ov.overlay([a, item(bare, "テスト#p5")])
    p = got["figures"]["S0-t-p5-f1"]
    assert p["結果"] == "止めて聞く" and p["状態"] == "不明"
    q = next(q for q in got["questions"] if q["番号"] == p["問い"])
    assert q["入力の型"] == "I3" and "X1" in q["候補"] and "Y3" in q["候補"]


def test_undecided_scale_waits_for_the_scale_question_without_asking_again():
    a = item(plan(decided=True, scale=100, number="S0-t-p1-f1"))
    fig = plan(decided=False, number="S0-t-p6-f1")
    fig["deferred"] = {"組": "Q-p6-scale-g1", "案": None, "決め直す手": "2-4b 通り芯間の寸法"}
    got = ov.overlay([a, item(fig, "テスト#p6")])
    p = got["figures"]["S0-t-p6-f1"]
    assert p["結果"] == "縮尺待ち" and p["待つ問い"] == "Q-p6-scale-g1" and p["問い"] is None
    assert not got["questions"] and got["summary"]["縮尺待ち"] == 1


def test_schedules_and_notes_are_not_placed_but_counted():
    a = item(plan(decided=True, scale=100, number="S0-t-p1-f1"))
    sched = plan(x_names=(), xs=(), y_names=(), ys=(), decided=True, scale=100, number="S0-t-p7-f1")
    sched["kind"] = "schedule"
    got = ov.overlay([a, item(sched, "テスト#p7")])
    assert got["figures"]["S0-t-p7-f1"]["結果"] == "重ねない" and got["summary"]["重ねない"] == 1


def test_grids_not_connected_to_the_origin_by_spacings_are_not_guessed():
    a = item(plan(decided=True, scale=100, number="S0-t-p1-f1"))
    far = item(plan(x_names=("X5", "X6", "X7"), decided=True, scale=100, number="S0-t-p8-f1"), "テスト#p8")
    got = ov.overlay([a, far])
    xs = got["building"][("X", "X")]
    assert xs["位置"]["X5"]["状態"] == "不明" and xs["位置"]["X5"]["位置"] is None
    q = next(q for q in got["questions"] if q["番号"] == xs["問い"])
    assert "X1" in q["問い"] and "X5" in q["問い"]
    p = got["figures"]["S0-t-p8-f1"]
    assert p["結果"] != "重ねた" and p["状態"] != "確定"
