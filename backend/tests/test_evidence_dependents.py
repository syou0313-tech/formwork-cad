"""未解決の部材に依存する部材の計算を見送る（2026-11-28・読取のハーネスの段 1 の (4)）。

原図との対応が未解決の部材（位置も確かでない）は、今までどおり同じ階の全部を外し、今まで漏れていた別の階で接する部材と、
柱の下端の決めに効く種類なら同じ階と上の階の柱も外す。天端だけが不明な部材（平面は確か）は、平面で重なる・接する部材を
階と高さによらず外す（それまでは外さなかった）。待たせた柱の延びた所に接する部材も外す。考え方は quantity_validation の注記。
"""
from types import SimpleNamespace

from src.services.lowest_column_records import _PLACEMENT_TYPES
from src.services.quantity_validation import (
    COLUMN_BOTTOM_TYPES,
    COLUMN_EVIDENCE_PENDING,
    DEPENDENT_EVIDENCE_PENDING,
    FLOOR_EVIDENCE_PENDING,
    MEMBER_EVIDENCE_PENDING,
    calculation_row_errors,
    evidence_quantity_errors,
    member_extent,
    skipped_for_evidence,
)

GROUND, FIRST, SECOND = "floor-ground", "floor-1", "floor-2"
ELEVATION = {GROUND: -1.0, FIRST: 0.0, SECOND: 3.5}


def member(mid, kind, floor, x0, x1, y0, y1, z0, z1, *, solid=False, name=None):
    """絶対座標の箱で部材を作る（平面の形の箱と、中心の高さ・高さ。solid なら形の計算の立体の箱も同じ所に置く）"""
    elevation = ELEVATION[floor]
    row = {"id": mid, "name": name or mid, "type": kind, "floor_id": floor,
           "ext_gx0": x0, "ext_gx1": x1, "ext_gy0": y0, "ext_gy1": y1,
           "ext_elevation": elevation, "ext_pos_z": (z0 + z1) / 2 - elevation, "ext_height": z1 - z0}
    if solid:
        row.update({"ext_sx0": x0, "ext_sx1": x1, "ext_sy0": y0, "ext_sy1": y1, "ext_sz0": z0, "ext_sz1": z1})
    return row


def statuses(rows, *pending):
    out = {}
    for row in rows:
        blocking = row["id"] in pending
        out[row["id"]] = {"quantity_blocking": blocking, "evidence_review": {"issues": [
            {"message": "寸法の候補が食い違う", "resolved": False}] if blocking else []}}
    return out


def test_column_bottom_types_follow_the_column_decision():
    # 柱の下端の決めが読む種類が増えたら、ここも増やす（増やさないと、その種類が未解決の時に柱を待たせない）
    assert COLUMN_BOTTOM_TYPES == frozenset(_PLACEMENT_TYPES)


def test_unresolved_member_holds_its_whole_floor_and_what_touches_it_on_other_floors():
    # 位置も確かでないので同じ階は全部（梁と床板の接続の帯・柱の下端は、相手が増えると多くなる向き）。別の階で接する
    # 部材（上の階の梁の下の壁など）は、前は小計に入っていた
    rows = [
        member("girder", "GIR", SECOND, 0, 6, 0, 0.4, 2.8, 3.5),
        member("slab-same-floor", "SLB", SECOND, 20, 26, 0, 6, 3.35, 3.5),
        member("wall-below", "WAL", FIRST, 0, 6, 0.1, 0.3, 0, 2.8),
        member("far-below", "WAL", FIRST, 10, 16, 0.1, 0.3, 0, 2.8),
    ]
    errors = evidence_quantity_errors(rows, statuses(rows, "girder"))
    assert errors["girder"][0].startswith(MEMBER_EVIDENCE_PENDING)
    assert errors["slab-same-floor"] == [FLOOR_EVIDENCE_PENDING]
    assert errors["wall-below"] == [DEPENDENT_EVIDENCE_PENDING + "girder"]
    assert "far-below" not in errors


def test_column_bottom_member_unresolved_holds_columns_on_its_floor_and_above_only():
    rows = [
        member("fgb", "FGB", FIRST, 0, 6, 0, 0.4, -0.9, 0),
        member("column-up", "COL", SECOND, 30, 30.6, 30, 30.6, 3.5, 7.0),     # 平面で離れていても待つ
        member("slab-up", "SLB", SECOND, 20, 26, 0, 6, 6.85, 7.0),            # 柱でない別の階の部材は待たない
        member("column-ground", "COL", GROUND, 40, 40.6, 40, 40.6, -1.0, 0),  # 下の階の柱は待たない
    ]
    errors = evidence_quantity_errors(rows, statuses(rows, "fgb"))
    assert errors["column-up"] == [COLUMN_EVIDENCE_PENDING + "fgb"]
    assert "column-ground" not in errors and "slab-up" not in errors


def test_unresolved_wall_does_not_hold_columns_on_other_floors():
    rows = [
        member("wall", "WAL", FIRST, 0, 5, 0, 0.2, 0, 3.5),
        member("column-up", "COL", SECOND, 20, 20.6, 20, 20.6, 3.5, 7.0),
    ]
    assert set(evidence_quantity_errors(rows, statuses(rows, "wall"))) == {"wall"}


def test_unknown_top_holds_members_overlapping_it_in_plan_on_any_floor():
    rows = [
        member("unknown-top", "FND", FIRST, 0, 2, 0, 2, -0.5, 0),
        member("touching", "FGB", FIRST, 2, 8, 0.8, 1.2, -0.9, 0),
        member("near", "FGB", FIRST, 2.015, 8, 1.5, 1.9, -0.9, 0),        # 15mm のすき間
        member("apart", "FGB", FIRST, 2.03, 8, 1.5, 1.9, -0.9, 0),        # 30mm 離れる
        # 仮の高さでは高さが離れて見えても、平面で重なれば待つ（真の天端で接触・柱の下端・帯の切り取りが決まる）
        member("column-above", "COL", SECOND, 0.7, 1.3, 0.7, 1.3, 4.5, 7.0),
        member("beam-above", "GIR", SECOND, 1.5, 6, 0.8, 1.2, 6.3, 7.0),
        member("column-far", "COL", SECOND, 30, 30.6, 30, 30.6, 3.5, 7.0),
        member("far", "WAL", FIRST, 20, 25, 0, 0.2, 0, 3.5),
    ]
    errors = evidence_quantity_errors(rows, statuses(rows), provisional={"unknown-top"})
    assert "unknown-top" not in errors   # 理由は呼び出し元が付ける（天端が不明）
    for name in ("touching", "near", "column-above", "beam-above"):
        assert errors[name] == [DEPENDENT_EVIDENCE_PENDING + "unknown-top"], name
    # 天端だけが不明な部材は平面の位置が確かなので、同じ階でも平面で離れた部材は待たない（原図との対応が未解決と違う）
    assert not {"apart", "column-far", "far"} & set(errors)
    errors = evidence_quantity_errors(rows, statuses(rows, "unknown-top"))
    assert errors["far"] == [FLOOR_EVIDENCE_PENDING]
    assert errors["column-far"] == [COLUMN_EVIDENCE_PENDING + "unknown-top"]


def test_frozen_members_wait_for_unresolved_evidence_but_not_for_an_unknown_top():
    rows = [
        member("unknown-top", "FND", FIRST, 0, 2, 0, 2, -0.5, 0),
        member("locked", "FGB", FIRST, 2, 8, 0.8, 1.2, -0.9, 0),
        member("frozen", "FGB", FIRST, 0.8, 1.2, 2, 8, -0.9, 0),
    ]
    rows[1]["is_locked"] = True
    rows[2]["is_locked_by_approval"] = True
    # 読む側（集計・帳票）は天端だけ不明の部材を知らずに凍結値を数えるので、積算でも凍結値のまま（合計を食い違わせない）
    assert evidence_quantity_errors(rows, statuses(rows), provisional={"unknown-top"}) == {}
    errors = evidence_quantity_errors(rows, statuses(rows, "unknown-top"))
    assert set(errors) == {"unknown-top", "locked", "frozen"}   # 未解決の部材は読む側も同じ判定（凍結は集計が凍結値を使う）


def test_members_touching_the_extended_part_of_a_held_column_wait():
    # 柱 C は天端が不明な基礎梁に平面で接するので待つ。形の計算の立体は下へ延びている（延び方が基礎梁の真の天端で決まる）。
    # 延びた所だけに接する壁は待ち、柱のもとの高さの所だけに接する壁は待たない
    column = member("C", "COL", FIRST, 0, 0.6, 0, 0.6, 0, 3.5, solid=True)
    column["ext_sz0"] = -1.5
    rows = [
        member("fgb", "FGB", GROUND, 0.6, 6, 0, 0.6, -1.5, -1.0),
        column,
        member("wall-at-extension", "WAL", GROUND, -0.2, 0, 0, 0.6, -1.5, 0),
        member("wall-at-column", "WAL", FIRST, -0.2, 0, 0, 0.6, 0.5, 3.5),
    ]
    errors = evidence_quantity_errors(rows, statuses(rows), provisional={"fgb"})
    assert errors["C"] == [DEPENDENT_EVIDENCE_PENDING + "fgb"]
    assert errors["wall-at-extension"] == [DEPENDENT_EVIDENCE_PENDING + "C"]
    assert "wall-at-column" not in errors


def test_member_without_a_box_falls_back_to_the_whole_floor():
    blind = {"id": "blind", "name": "blind", "type": "WAL", "floor_id": FIRST}
    rows = [blind, member("far", "WAL", FIRST, 20, 25, 0, 0.2, 0, 3.5),
            member("other-floor", "WAL", SECOND, 20, 25, 0, 0.2, 3.5, 7.0)]
    errors = evidence_quantity_errors(rows, statuses(rows, "blind"))
    assert errors["far"] == [FLOOR_EVIDENCE_PENDING]
    assert "other-floor" not in errors
    # 仮の形の部材（天端が不明）自身には依存の文を付けない（箱が読めなくても。理由は呼び出し元が付ける）
    errors = evidence_quantity_errors(rows, statuses(rows), provisional={"blind"})
    assert set(errors) == {"far"}


def test_dependent_message_names_up_to_three_members():
    rows = [member(f"w{i}", "WAL", FIRST, i * 0.1, i * 0.1 + 0.1, 0, 1, 0, 3.5) for i in range(5)]
    rows.append(member("slab", "SLB", SECOND, 0, 0.5, 0, 1, 3.5, 3.65))
    errors = evidence_quantity_errors(rows, statuses(rows, "w0", "w1", "w2", "w3", "w4"))
    assert errors["slab"] == [DEPENDENT_EVIDENCE_PENDING + "w0・w1・w2 ほか 2 件"]


def test_a_huge_member_is_compared_without_the_grid():
    # 座標の単位を取り違えた大きな部材でも、格子を作り過ぎずに比べる
    rows = [member("unknown-top", "FND", FIRST, 0, 2, 0, 2, -0.5, 0),
            member("huge", "SLB", FIRST, -30000, 30000, -30000, 30000, -0.2, 0)]
    errors = evidence_quantity_errors(rows, statuses(rows), provisional={"unknown-top"})
    assert errors == {"huge": [DEPENDENT_EVIDENCE_PENDING + "unknown-top"]}


def test_solid_box_and_plan_box_are_joined():
    # 形の計算の立体（柱は下端を延ばして立てる）と、平面の形 × 中心と高さの、どちらで使われても覆う
    row = member("column", "COL", FIRST, 0, 0.6, 0, 0.6, 0, 3.5)
    row.update({"ext_sx0": 0, "ext_sx1": 0.6, "ext_sy0": 0, "ext_sy1": 0.6, "ext_sz0": -0.9, "ext_sz1": 3.5})
    assert member_extent(row) == (0, 0.6, 0, 0.6, -0.9, 3.5)
    assert member_extent({"ext_sx0": 0, "ext_sx1": 1, "ext_sy0": 0, "ext_sy1": 1, "ext_sz0": 0, "ext_sz1": 1}) \
        == (0, 1, 0, 1, 0, 1)
    assert member_extent({"ext_gx0": 0, "ext_gx1": 1, "ext_gy0": 0, "ext_gy1": 1}) is None   # 高さが読めない
    assert member_extent({"ext_gx0": 0, "ext_gx1": float("nan"), "ext_gy0": 0, "ext_gy1": 1,
                          "ext_elevation": 0, "ext_pos_z": 1, "ext_height": 2}) is None
    assert member_extent(SimpleNamespace(ext_gx0=0, ext_gx1=1, ext_gy0=0, ext_gy1=1, ext_elevation=1.0,
                                         ext_pos_z=0.5, ext_height=1.0)) == (0, 1, 0, 1, 1.0, 2.0)


def test_held_dependents_are_skips_not_failures_of_their_own():
    for text in (DEPENDENT_EVIDENCE_PENDING + "wall", COLUMN_EVIDENCE_PENDING + "fgb", FLOOR_EVIDENCE_PENDING):
        row = {"a_reason_type": "error", "a_reason": f"計算スキップ: {text}", "b_error_reason": None,
               "formwork_area": 0, "concrete_volume": 0}
        assert skipped_for_evidence(row)
        assert calculation_row_errors(row)    # 小計には入らない
        assert not skipped_for_evidence({**row, "is_locked": True})
