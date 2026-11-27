"""大梁・基礎梁の架かり方の見張り（2026-11-28・決定 14 の (a)・優先表 3a）。

わざと梁をずらした試験: 両端も通り芯から外れて読まれ、端が隣の梁にだけ付いた大梁（計画 2026-11-18-wall03-decisions.md
§29 の形）は、見張り「梁の芯と通り芯」もつながりの見張りも聞かない（穴）。この見張りは必ず階ごとに聞く。
通り芯の上で柱から柱へ架かる大梁・基礎から基礎へ架かる基礎梁では気づかない。
"""
from __future__ import annotations

from src.services.watches.beam_framing import beam_framing, framing_rows
from src.services.watches.connectivity import connectivity
from src.services.watches.floor_coverage import boxes_from
from src.services.watches.off_grid_beams import off_grid_beams

FLOORS = [{"id": "B", "name": "基礎", "elevation": 0.0}, {"id": "R", "name": "RF", "elevation": 4.0}]
GRIDS = {f: {"X": {"X1": 0.0, "X2": 6.0, "X3": 12.0}, "Y": {"Y1": 0.0, "Y2": 7.0}} for f in ("B", "R")}
MIN_SPAN = 1.0


def part(mid, type_, floor, x0, x1, y0, y1, z0, z1, *, name=None, placement=None, on_grid=False):
    """外接の箱で部材を作る（高さは階の床から）。梁は取込の読み（placement）を持てる"""
    row = {"id": mid, "floor_id": floor, "type": type_, "name": name or mid,
           "width": x1 - x0, "depth": y1 - y0, "height": z1 - z0,
           "pos_x": (x0 + x1) / 2, "pos_y": (y0 + y1) / 2, "pos_z": (z0 + z1) / 2}
    if type_ in ("GIR", "BEM", "FGB"):
        row["beam_reading"] = {"placement": placement or {}, "on_grid": on_grid}
    return row


def column(mid, x, y, floor="R"):
    """柱（上の階の梁の下端まで届く。0.6 角）"""
    return part(mid, "COL", floor, x - 0.3, x + 0.3, y - 0.3, y + 0.3, -4.0, -0.0)


def girder_x(mid, y, x0=0.3, x1=5.7, *, floor="R", placement=None, **kw):
    """X 向きの大梁（せい 0.7・幅 0.4・天端は階の床）"""
    return part(mid, "GIR", floor, x0, x1, y - 0.2, y + 0.2, -0.7, 0.0,
                placement={"direction": "X", **(placement or {})}, **kw)


def run(members):
    boxes = boxes_from(members, FLOORS)
    return beam_framing(members, FLOORS, boxes, GRIDS, MIN_SPAN), boxes


def test_a_girder_read_off_the_grid_with_both_ends_off_and_hung_on_beams_is_always_asked():
    # §29 の形: 屋上の大梁が通り芯 Y2 から 1.45m 外に、両端の通りが付かずに置かれ、端は直交する梁（これも外れた位置）に付く
    y = 7.0 + 1.45
    members = [
        column("C1", 0.0, 7.0), column("C2", 6.0, 7.0),
        girder_x("G0", 7.0),                                          # 通り芯の上・柱から柱へ（正しい梁）
        part("Gw", "GIR", "R", -0.2, 0.2, 7.3, 9.0, -0.7, 0.0, placement={"direction": "Y"}),   # 外れた直交の大梁
        part("Ge", "GIR", "R", 5.8, 6.2, 7.3, 9.0, -0.7, 0.0, placement={"direction": "Y"}),
        girder_x("B1", y, x0=0.2, x1=5.8, name="B1"),                 # 両端とも外れた大梁に付く
    ]
    # 穴の確かめ: 今までの 2 つの見張りは、この梁を聞かない
    assert off_grid_beams(members, FLOORS, GRIDS)[0] == []
    boxes = boxes_from(members, FLOORS)
    floating = [s for s in connectivity(boxes, members, 0.05, MIN_SPAN)[0] if s.key == "connectivity_floating"]
    assert not floating or "B1" not in floating[0].evidence

    (suspicions, checks), _ = run(members)
    assert [s.key for s in suspicions] == ["beam_framing:R"]
    s = suspicions[0]
    assert s.handling == "ask" and s.recommended is None and s.high_m2 is None
    assert {o.value: o.resolves for o in s.options} == {"as_is": True, "fix": False}
    assert "B1（大梁・芯が Y2 通りから 1,450mm・両端が梁にだけ架かる）" in s.details
    assert "G0" not in "".join(s.details)
    assert checks[0]["result"] == "suspect"
    rows, counts = framing_rows(members, boxes, GRIDS, MIN_SPAN)
    # 直交の 2 本は通り芯の上で片端が柱に届き、もう片端（何にも届かない）はつながりの見張りが聞く
    assert {r["name"] for r in rows} == {"B1"} and counts["framed"] == 1 and counts["free_ends_connectivity"] == 2


def test_a_girder_on_the_grid_line_hung_only_on_girders_is_asked_even_with_both_ends_on_grids():
    # 通り芯 Y1 の上だが、両端が柱でなく、直交する大梁にだけ架かる（大梁が大梁に乗ればつながりの見張りは支えと数える）
    members = [
        column("C1", 0.0, 0.0), column("C2", 0.0, 7.0), column("C3", 6.0, 0.0), column("C4", 6.0, 7.0),
        part("GX1", "GIR", "R", -0.2, 0.2, 0.3, 6.7, -0.7, 0.0, placement={"direction": "Y"}),   # X1 通り
        part("GX2", "GIR", "R", 5.8, 6.2, 0.3, 6.7, -0.7, 0.0, placement={"direction": "Y"}),   # X2 通り
        girder_x("G3", 3.5, x0=0.2, x1=5.8, placement={"from_grid": "X1", "to_grid": "X2"}),    # 通り芯の無い 3.5 の位置
        girder_x("G4", 7.0, x0=0.2, x1=5.8, placement={"grid_y": "Y2"}),                        # 芯は通り Y2・端は柱に届く
    ]
    boxes = boxes_from(members, FLOORS)
    assert not [s for s in connectivity(boxes, members, 0.05, MIN_SPAN)[0] if "G3" in s.evidence]
    (suspicions, _), _ = run(members)
    details = suspicions[0].details
    # G3 の芯は「梁の芯と通り芯」が見る（両端の通りが付く）ので、ここでは端だけを聞く
    assert "G3（大梁・両端が梁にだけ架かる）" in details
    assert not any(d.startswith(("GX1", "GX2")) for d in details)
    # G4 は芯の通りが付き、両端が柱に届く（聞かない）
    assert not any(d.startswith("G4") for d in details)


def test_framed_beams_and_excluded_beams_are_not_asked_but_counted():
    members = [
        column("C1", 0.0, 0.0), column("C2", 6.0, 0.0), column("C3", 12.0, 0.0),
        girder_x("G1", 0.0),                                                     # 通り芯の上・柱から柱へ
        girder_x("snapped", 0.25, placement={"grid_y": "Y1"}),                   # 取込が芯の通りを付けた（端は柱に届く）
        girder_x("pointed", 0.4, on_grid=True),                                  # 人が通り芯を指した
        girder_x("offset", 0.25, placement={"offset_y_m": 0.25}),                # 寄りの寸法を読んだ
        girder_x("watched", 0.3, x0=6.3, x1=11.7, placement={"from_grid": "X2", "to_grid": "X3"}),  # 梁の芯と通り芯が見る
        girder_x("b1", 3.5, name="b1"),                                          # 小文字の b（小梁の符号）
        part("small", "BEM", "R", 0.3, 5.7, 3.3, 3.7, -0.6, 0.0),                # 小梁は見ない
        # 基礎梁は基礎から基礎へ（基礎も支え）
        part("F1", "FND", "B", -1.0, 1.0, -1.0, 1.0, -1.5, -0.5),
        part("F2", "FND", "B", 5.0, 7.0, -1.0, 1.0, -1.5, -0.5),
        part("FG1", "FGB", "B", 1.0, 5.0, -0.25, 0.25, -1.5, 0.0, placement={"direction": "X"}),
    ]
    (suspicions, checks), boxes = run(members)
    assert suspicions == []
    assert checks[0]["result"] == "ok"
    _, counts = framing_rows(members, boxes, GRIDS, MIN_SPAN)
    assert counts["framed"] == 6 and counts["small_beam"] == 1
    assert counts["pointed"] == 1 and counts["offset_read"] == 1 and counts["off_grid_watch"] == 1
    assert "符号が小文字の b の基礎小梁・小梁 1 本" in checks[0]["detail"]


def test_a_foundation_beam_hung_only_on_foundation_beams_is_asked():
    members = [
        part("F1", "FND", "B", -1.0, 1.0, -1.0, 1.0, -1.5, -0.5),
        part("FA", "FGB", "B", -0.25, 0.25, 1.0, 6.0, -1.5, 0.0, placement={"direction": "Y"}),   # 基礎から外へ
        part("FB", "FGB", "B", 0.25, 5.0, 4.75, 5.25, -1.5, 0.0, placement={"direction": "X"}),   # 基礎梁にだけ付く
    ]
    (suspicions, _), _ = run(members)
    assert [s.key for s in suspicions] == ["beam_framing:B"]
    assert any(d.startswith("FB（基礎梁・芯が Y2 通りから 2,000mm・片端が梁にだけ架かる") for d in suspicions[0].details)


def test_free_ends_go_to_connectivity_unless_the_beam_is_too_short_for_it():
    members = [
        column("C1", 0.0, 0.0),
        girder_x("long", 0.0, x0=0.3, x1=4.0),     # 片持ちの形（片端が何にも届かない・つながりの見張りが知らせる）
        girder_x("short", 0.0, x0=-1.0, x1=-0.3),  # 0.7m（つながりの見張りが確かめない短い梁）
    ]
    (suspicions, checks), _ = run(members)
    details = suspicions[0].details
    assert details == ("short（大梁・片端が何にも届かない）",)
    assert "何にも届かない端 1 か所はつながりの見張りが聞く" in checks[0]["detail"]


def test_a_floor_without_grid_positions_is_counted_not_silently_passed():
    members = [column("C1", 0.0, 0.7, floor="3F"), column("C2", 6.0, 0.7, floor="3F"),
               girder_x("G1", 0.7, floor="3F")]
    floors = FLOORS + [{"id": "3F", "name": "3F", "elevation": 8.0}]
    boxes = boxes_from(members, floors)
    suspicions, checks = beam_framing(members, floors, boxes, GRIDS, MIN_SPAN)
    assert suspicions == []
    # 芯を比べられなかった梁は「架かる」に数えない（確かめていないのに ok と見せない）
    assert checks[0]["result"] == "skipped"
    assert "その階に通り芯の位置が無く芯を比べられない 1 本" in checks[0]["detail"]


def test_no_girders_is_skipped_and_a_moved_beam_changes_the_fingerprint():
    assert beam_framing([], FLOORS, [], GRIDS, MIN_SPAN)[1][0]["result"] == "skipped"
    base = [column("C1", 0.0, 0.0), column("C2", 6.0, 0.0)]
    (first, _), _ = run(base + [girder_x("G1", 0.6)])
    (moved, _), _ = run(base + [girder_x("G1", 0.5)])
    assert first[0].key == moved[0].key and first[0].fingerprint != moved[0].fingerprint
    (fixed, checks), _ = run(base + [girder_x("G1", 0.0)])
    assert fixed == [] and checks[0]["result"] == "ok"


def test_a_girder_stopped_at_the_face_of_a_cross_girder_at_the_column_is_framed():
    # 柱の位置で直交する幅 0.9 の大梁の面で止めて描いた大梁（端から柱まで 0.15m・その梁の幅の中）は仕口にある。
    # 柱から離れた所で直交する梁に付く梁（幅の外）は梁に架かる
    members = [
        column("C1", 0.0, 0.0), column("C2", 6.0, 0.0),
        part("GY1", "GIR", "R", -0.45, 0.45, -3.0, 3.0, -0.9, 0.0, placement={"direction": "Y"}),
        part("GY2", "GIR", "R", 5.55, 6.45, -3.0, 3.0, -0.9, 0.0, placement={"direction": "Y"}),
        girder_x("G1", 0.0, x0=0.45, x1=5.55),
    ]
    (suspicions, checks), boxes = run(members)
    assert suspicions == [] and checks[0]["result"] == "ok"
    moved = members[:4] + [girder_x("G1", 2.0, x0=0.45, x1=5.55, placement={"grid_y": "Y1"})]
    (suspicions, _), _ = run(moved)
    assert suspicions[0].details == ("G1（大梁・両端が梁にだけ架かる）",)


def test_a_foundation_beam_below_the_bottom_of_the_ground_floor_column_is_framed():
    # 基礎柱を読んでいない時、基礎梁の天端（FL−0.4）と 1 階の柱の下端（FL）は離れる。上下 1m 以内なら同じ仕口
    floors = FLOORS + [{"id": "1F", "name": "1F", "elevation": 0.0}]
    members = [
        part("C1", "COL", "1F", -0.3, 0.3, -0.3, 0.3, 0.0, 4.0), part("C2", "COL", "1F", 5.7, 6.3, -0.3, 0.3, 0.0, 4.0),
        part("FG1", "FGB", "B", 0.3, 5.7, -0.25, 0.25, -2.0, -0.4, placement={"direction": "X"}),
    ]
    boxes = boxes_from(members, floors)
    suspicions, checks = beam_framing(members, floors, boxes, GRIDS, MIN_SPAN)
    assert suspicions == [] and checks[0]["result"] == "ok"
    low = members[:2] + [part("FG1", "FGB", "B", 0.3, 5.7, -0.25, 0.25, -3.0, -1.2, placement={"direction": "X"})]
    _, counts = framing_rows(low, boxes_from(low, floors), GRIDS, MIN_SPAN)
    assert counts["framed"] == 0 and counts["free_ends_connectivity"] == 2


def test_a_pit_wall_supports_a_girder_and_a_column_far_below_a_girder_does_not():
    # ピット（PIT）の壁に架かる大梁は支えに架かる（「梁にだけ架かる」と言わない）
    members = [column("C1", 0.0, 0.0),
               part("P1", "PIT", "R", 5.7, 6.3, -0.3, 0.3, -2.0, 0.0),
               girder_x("G1", 0.0)]
    (suspicions, checks), _ = run(members)
    assert suspicions == [] and checks[0]["result"] == "ok"
    # 大梁の下端から 0.9m 下で終わる柱は同じ仕口でない（上下の幅は基礎梁だけ）
    low = [part("C1", "COL", "R", -0.3, 0.3, -0.3, 0.3, -4.0, -1.6), part("C2", "COL", "R", 5.7, 6.3, -0.3, 0.3, -4.0, -1.6),
           girder_x("G1", 0.0)]
    (suspicions, checks), boxes = run(low)
    _, counts = framing_rows(low, boxes, GRIDS, MIN_SPAN)
    assert counts["framed"] == 0 and counts["free_ends_connectivity"] == 2


def test_the_direction_comes_from_the_shape_when_the_reading_disagrees():
    # 読みは X 向きだが部材の形は Y 向き（X1 通りの上・柱から柱へ）。形の向きで芯と端を見る
    members = [column("C1", 0.0, 0.0), column("C2", 0.0, 7.0),
               part("G1", "GIR", "R", -0.2, 0.2, 0.3, 6.7, -0.7, 0.0, placement={"direction": "X"})]
    (suspicions, checks), _ = run(members)
    assert suspicions == [] and checks[0]["result"] == "ok"
