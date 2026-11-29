"""型枠の区分（面ごと）の部品（2026-11-11・計画の追記 2 の確認 3）。DB を使わない部分。

確かめること:
  - 区分の一覧と決まりの検査（受け付ける形・断る形・文は日本語）
  - 効く順: 側面＝部材の指定（これまでの「打放」を含む）＞ 決まり ＞ 既定（普通型枠）／底面＝部材の指定 ＞ 決まり ＞ 側面と同じ
  - 決まりの当てはめ（階・種類・符号・通り芯の範囲。上から順に最初の 1 つ。判定できない時は当てない）
  - 面積の分け方（底面の分＝保存済みの底受けを 0.01㎡ に丸めた値、側面の分＝残り。和は必ず採用済みの面積）
"""
from types import SimpleNamespace

import pytest

from src.services.face_classes import (
    FaceClassError, FaceClassResolver, FaceContext, class_catalog, grids_from_placements, rule_matches,
    split_adopted, validate_class_list, validate_member_class, validate_rules,
)

DECK = {"code": "FERRO_DECK", "name": "フェローデッキ", "total": "separate"}
DECORATIVE = {"code": "DECORATIVE", "name": "化粧打放型枠", "total": "conventional"}
SETTINGS = {"formwork_classes": [DECK, DECORATIVE]}
FLOOR_2F, FLOOR_3F = "floor-2f", "floor-3f"
GRIDS = {FLOOR_2F: {"X": {"X1": 0.0, "X2": 8.0, "X3": 16.0}, "Y": {"Y1": 0.0, "Y2": 6.0}}}


def member(**extra):
    values = dict(id="m1", floor_id=FLOOR_2F, type="SLB", name="S15", pos_x=4.0, pos_y=3.0,
                  formwork_type="NORMAL", side_class=None, bottom_class=None)
    values.update(extra)
    return SimpleNamespace(**values)


# ---------------------------------------------------------------- 一覧の検査
def test_catalog_always_has_the_two_builtin_classes_first():
    catalog = class_catalog(SETTINGS)
    assert list(catalog) == ["NORMAL", "EXPOSED", "FERRO_DECK", "DECORATIVE"]
    assert catalog["NORMAL"] == {"code": "NORMAL", "name": "普通型枠", "total": "conventional", "builtin": True}
    assert catalog["FERRO_DECK"]["total"] == "separate" and catalog["FERRO_DECK"]["builtin"] is False
    # 設定が無い・壊れている案件でも読み出しは止めない
    assert list(class_catalog(None)) == ["NORMAL", "EXPOSED"]
    assert list(class_catalog({"formwork_classes": "x"})) == ["NORMAL", "EXPOSED"]
    assert list(class_catalog({"formwork_classes": [{"code": "A1"}, DECK]})) == ["NORMAL", "EXPOSED", "FERRO_DECK"]


def test_valid_class_list_is_normalized():
    assert validate_class_list(None) == []
    assert validate_class_list([{"code": "FERRO_DECK", "name": " フェローデッキ ", "total": "separate"}]) == [DECK]


@pytest.mark.parametrize("raw,message", [
    ("x", "一覧で指定"),
    ([{"code": "NORMAL", "name": "別の普通", "total": "conventional"}], "重なっています"),
    ([DECK, {**DECK, "name": "別の名前"}], "重なっています"),
    ([DECK, {"code": "DECK2", "name": "フェローデッキ", "total": "separate"}], "名前「フェローデッキ」が重なっています"),
    ([{"code": "deck", "name": "デッキ", "total": "separate"}], "コードは"),
    ([{"code": "D:1", "name": "デッキ", "total": "separate"}], "コードは"),
    ([{"code": "DECK", "name": "", "total": "separate"}], "名前を入力"),
    ([{"code": "DECK", "name": "デッキ:特", "total": "separate"}], "使えない文字"),
    ([{"code": "DECK", "name": "デッキ", "total": "none"}], "合計の扱い"),
    ([{"code": "DECK", "name": "デッキ", "total": "separate", "price": 1}], "コード・名前・合計の扱い"),
    ([{"code": f"C{i}", "name": f"区分{i}", "total": "separate"} for i in range(31)], "30 件まで"),
])
def test_invalid_class_list_is_rejected_in_japanese(raw, message):
    with pytest.raises(FaceClassError, match=message):
        validate_class_list(raw)


def test_member_class_must_be_in_the_project_list():
    catalog = class_catalog(SETTINGS)
    assert validate_member_class(None, catalog, "側面の区分") is None
    assert validate_member_class("", catalog, "側面の区分") is None
    assert validate_member_class("FERRO_DECK", catalog, "底面の区分") == "FERRO_DECK"
    with pytest.raises(FaceClassError, match="底面の区分が、この案件の型枠の区分の一覧にありません"):
        validate_member_class("FLAT_DECK", catalog, "底面の区分")


# ---------------------------------------------------------------- 決まりの検査
def test_valid_rule_is_normalized():
    catalog = class_catalog(SETTINGS)
    rules = validate_rules([{
        "id": "r1", "face": "bottom", "class": "FERRO_DECK", "floors": [FLOOR_2F, FLOOR_2F], "types": ["SLB"],
        "names": [" S15 ", "S15A"], "grid": {"x": ["X1", " X3 "], "y": None}, "note": " 範囲図による ",
    }], catalog, floor_ids=[FLOOR_2F, FLOOR_3F])
    assert rules == [{"id": "r1", "face": "bottom", "class": "FERRO_DECK", "floors": [FLOOR_2F], "types": ["SLB"],
                      "names": ["S15", "S15A"], "grid": {"x": ["X1", "X3"]}, "note": "範囲図による"}]
    # 条件の無い決まり（すべての部材）も受ける
    assert validate_rules([{"id": "r2", "face": "side", "class": "DECORATIVE"}], catalog) == [
        {"id": "r2", "face": "side", "class": "DECORATIVE"}]


@pytest.mark.parametrize("rule,message", [
    ({"id": "r1", "face": "top", "class": "FERRO_DECK"}, "面は"),
    ({"id": "r1", "face": "bottom", "class": "FLAT_DECK"}, "区分が、この案件の型枠の区分の一覧にありません"),
    ({"face": "bottom", "class": "FERRO_DECK"}, "番号"),
    ({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "floors": ["floor-9f"]}, "無い階"),
    ({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "floors": []}, "1 つ以上の階"),
    ({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "types": ["slab"]}, "部材の種類"),
    ({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "names": []}, "符号"),
    ({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "grid": {"x": ["X1"]}}, "通り芯の名前 2 つ"),
    ({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "grid": {}}, "少なくとも一方"),
    ({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "area": 1}, "形が正しくありません"),
])
def test_invalid_rule_is_rejected_in_japanese(rule, message):
    with pytest.raises(FaceClassError, match=message):
        validate_rules([rule], class_catalog(SETTINGS), floor_ids=[FLOOR_2F])


def test_duplicate_rule_ids_are_rejected():
    rule = {"id": "r1", "face": "bottom", "class": "FERRO_DECK"}
    with pytest.raises(FaceClassError, match="番号"):
        validate_rules([rule, dict(rule)], class_catalog(SETTINGS))


# ---------------------------------------------------------------- 決まりの当てはめ
@pytest.mark.parametrize("written,typed,expected", [
    ("S15", "S15", True),
    ("S15", "Ｓ１５", True),       # 日本語入力のまま打った全角
    ("S-15", "S15", True),        # 図面はハイフンつき、決まりはハイフンなし
    ("S15", "S-15", True),
    ("S 15", "S15", True),
    ("b80", "b80", True),
    ("b80", "B80", False),        # 大文字と小文字は図面どおりに区別する（大梁 B と小梁 b が別の部材の図面がある）
    ("B80", "b80", False),
    ("S15A", "S15", False),
    ("", "S15", False),
    (None, "S15", False),
])
def test_rule_symbols_ignore_width_spaces_and_hyphens_but_keep_case(written, typed, expected):
    rule = {"id": "r", "face": "bottom", "class": "FERRO_DECK", "names": [typed]}
    assert rule_matches(rule, member(name=written), GRIDS) is expected


def test_rule_conditions_must_all_match():
    rule = {"id": "r1", "face": "bottom", "class": "FERRO_DECK", "floors": [FLOOR_2F], "types": ["SLB"],
            "names": ["S15"], "grid": {"x": ["X1", "X2"], "y": ["Y1", "Y2"]}}
    assert rule_matches(rule, member(), GRIDS) is True
    assert rule_matches(rule, member(floor_id=FLOOR_3F), GRIDS) is False
    assert rule_matches(rule, member(type="GIR"), GRIDS) is False
    assert rule_matches(rule, member(name="S18"), GRIDS) is False
    assert rule_matches(rule, member(pos_x=8.5), GRIDS) is False      # X2（8.0）の外
    assert rule_matches(rule, member(pos_x=8.0), GRIDS) is True       # 通り芯の上は範囲に入る
    assert rule_matches(rule, member(pos_y=-0.5), GRIDS) is False


def test_grid_range_accepts_either_order_of_the_two_lines():
    rule = {"id": "r1", "face": "bottom", "class": "FERRO_DECK", "grid": {"x": ["X3", "X2"]}}
    assert rule_matches(rule, member(pos_x=12.0), GRIDS) is True
    assert rule_matches(rule, member(pos_x=4.0), GRIDS) is False


def test_grid_range_that_cannot_be_evaluated_is_undecided_not_matched():
    rule = {"id": "r1", "face": "bottom", "class": "FERRO_DECK", "grid": {"x": ["X1", "X9"]}}
    assert rule_matches(rule, member(), GRIDS) is None                       # その階に X9 が無い
    assert rule_matches(rule, member(floor_id=FLOOR_3F), GRIDS) is None      # その階に通り芯が無い
    assert rule_matches({**rule, "grid": {"x": ["X1", "X2"]}}, member(pos_x=None), GRIDS) is None   # 位置が無い
    resolver = FaceClassResolver({**SETTINGS, "face_class_rules": [rule]}, GRIDS)
    assert resolver.resolve(member())["bottom"] == "NORMAL"                  # 当てずに既定のまま
    assert resolver.undecided_members == {"m1"}


# ---------------------------------------------------------------- 効く順
def rules_settings(*rules):
    return {**SETTINGS, "face_class_rules": list(rules)}


def test_defaults_without_rules_or_choices():
    resolved = FaceClassResolver(SETTINGS).resolve(member())
    assert resolved == {"side": "NORMAL", "bottom": "NORMAL", "side_source": "default", "bottom_source": "side"}


def test_first_matching_rule_wins():
    resolver = FaceClassResolver(rules_settings(
        {"id": "r1", "face": "bottom", "class": "FERRO_DECK", "names": ["S15"]},
        {"id": "r2", "face": "bottom", "class": "DECORATIVE", "types": ["SLB"]},
        {"id": "r3", "face": "side", "class": "DECORATIVE", "types": ["SLB"]},
    ))
    assert resolver.resolve(member()) == {
        "side": "DECORATIVE", "bottom": "FERRO_DECK", "side_source": "rule", "bottom_source": "rule"}
    assert resolver.resolve(member(name="S18"))["bottom"] == "DECORATIVE"


def test_member_choice_beats_rules_and_legacy_exposed_counts_as_a_member_choice():
    resolver = FaceClassResolver(rules_settings(
        {"id": "r1", "face": "side", "class": "DECORATIVE"},
        {"id": "r2", "face": "bottom", "class": "FERRO_DECK"},
    ))
    # 部材ごとの指定は決まりより強い
    chosen = resolver.resolve(member(side_class="NORMAL", bottom_class="DECORATIVE"))
    assert chosen == {"side": "NORMAL", "bottom": "DECORATIVE", "side_source": "member", "bottom_source": "member"}
    # これまでの「打放」（formwork_type）は、人が部材ごとに選んだ指定。側面の決まりより強い。底面は決まりが効く
    legacy = resolver.resolve(member(formwork_type="EXPOSED"))
    assert legacy == {"side": "EXPOSED", "bottom": "FERRO_DECK", "side_source": "member", "bottom_source": "rule"}
    # side_class は formwork_type より強い
    assert resolver.resolve(member(formwork_type="EXPOSED", side_class="DECORATIVE"))["side"] == "DECORATIVE"


def test_bottom_defaults_to_the_resolved_side():
    resolver = FaceClassResolver(rules_settings({"id": "r1", "face": "side", "class": "DECORATIVE"}))
    assert resolver.resolve(member()) == {
        "side": "DECORATIVE", "bottom": "DECORATIVE", "side_source": "rule", "bottom_source": "side"}
    assert resolver.resolve(member(formwork_type="EXPOSED"))["bottom"] == "EXPOSED"


def test_rules_pointing_to_a_removed_class_are_ignored_when_reading():
    resolver = FaceClassResolver({"face_class_rules": [{"id": "r1", "face": "bottom", "class": "FERRO_DECK"}]})
    assert resolver.rules == []
    assert resolver.resolve(member())["bottom"] == "NORMAL"


# ---------------------------------------------------------------- 面積の分け方
@pytest.mark.parametrize("adopted,bottom,expected", [
    (12.00, 12.0, (0.0, 12.0, True)),                 # 床板: 全部が底面
    (8.48, 2.0, (6.48, 2.0, True)),
    (8.48, 2.004999, (6.48, 2.0, True)),              # 底面は 0.01㎡ に丸めてから引く
    (8.48, 2.005, (6.47, 2.01, True)),                # ちょうど半分は切り上げ（JIS）
    (10.00, 0.0, (10.0, 0.0, True)),                  # 底面なし（柱など）
    (10.00, 10.004, (0.0, 10.0, True)),               # 丸めの範囲のはみ出しは採用済みの面積に合わせる
    (10.00, None, (10.0, 0.0, False)),                # 底面の面積が分からない → 分けない
    (10.00, 10.02, (10.0, 0.0, False)),               # 採用済みの面積より大きい → つじつまが合わないので分けない
    (10.00, -1.0, (10.0, 0.0, False)),
    (10.00, float("nan"), (10.0, 0.0, False)),
])
def test_split_keeps_the_adopted_area(adopted, bottom, expected):
    side, part, known = split_adopted(adopted, bottom)
    assert (side, part, known) == expected
    assert round(side + part, 2) == adopted


def test_split_scales_the_bottom_with_the_approval_factor():
    # 承認の時の係数は保存値に掛かっている（採用済み 9.33 = 8.48 × 1.1 を丸めた値）。底受けの保存値は掛ける前
    side, part, known = split_adopted(9.33, 2.0, factor=1.1)
    assert (side, part, known) == (7.13, 2.2, True)


@pytest.mark.parametrize("bottom,sides,factor", [
    (7.3441, 0.0, 1.1),      # 2.71m 角の床板。先に係数を掛けると 8.08 になり、採用値 8.07 より大きくて分けられなかった
    (10.0449, 0.0, 1.1),
    (7.3441, 0.0, 1.05),
    (3.335, 0.0, 1.1),       # 保存の時の丸めが切り上げになる値
    (7.3441, 0.004, 1.1),    # 側面がわずかに残る床板
    (7.3441, 2.5123, 1.1),
    (0.0049, 1.0, 1.1),      # 底面が 0.01㎡ に満たない
])
def test_split_follows_the_rounding_order_of_the_adopted_area(bottom, sides, factor):
    """採用済みの面積は「0.01㎡ に丸めて保存 → 承認で係数を掛ける → 読む時に丸める」。底面の分も同じ順で作る。

    期待値は、この順を手で書いたもの（製品の関数を使わない）。採用値が底面だけの部材は、全部が底面の分になる。
    """
    from decimal import ROUND_HALF_UP, Decimal

    def r2(value):
        return float(Decimal(str(round(value, 10))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))

    adopted = r2(r2(bottom + sides) * factor)
    want_bottom = r2(r2(bottom) * factor)
    side, part, known = split_adopted(adopted, bottom, factor=factor)
    assert known is True
    assert part == want_bottom and side == r2(adopted - want_bottom)
    assert round(side + part, 2) == adopted
    if sides == 0.0:
        assert (side, part) == (0.0, adopted)


def context(settings, bottoms=None, factor=1.0):
    return FaceContext(settings, GRIDS, bottoms or {}, factor)


def bottom_json(net, source="geometry_b", status="complete"):
    return {"source": source, "net_area_m2": net, "status": status}


def test_parts_split_only_members_whose_bottom_class_differs():
    face = context(rules_settings({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "types": ["SLB", "GIR"]}),
                   {("beam", "formwork_b"): bottom_json(2.0), ("slab", "formwork_b"): bottom_json(12.0),
                    ("col", "formwork_b"): bottom_json(0.0, status="excluded")})
    beam = face.parts(member(id="beam", type="GIR", name="G1"), "NORMAL", (8.48, 1.2, "geometry_b"))
    assert beam == [{"class": "NORMAL", "area": 6.48, "volume": 1.2, "face": "side"},
                    {"class": "FERRO_DECK", "area": 2.0, "volume": 0.0, "face": "bottom"}]
    slab = face.parts(member(id="slab"), "NORMAL", (12.0, 2.4, "geometry_b"))
    assert slab == [{"class": "FERRO_DECK", "area": 12.0, "volume": 2.4, "face": "bottom"}]
    # 決まりが当たらない部材（柱）は今までどおり 1 つ
    column = face.parts(member(id="col", type="COL", name="C1"), "NORMAL", (7.2, 1.08, "geometry_b"))
    assert column == [{"class": "NORMAL", "area": 7.2, "volume": 1.08, "face": "all"}]
    assert face.split_members == ["beam", "slab"] and face.unsplit_members == []


def test_parts_of_a_zone_prorated_member_split_the_full_area_then_take_the_share():
    """拾う工区で按分した部材（板 T-K0）は、按分の前の面積で側面と底面に分けてから、底面に拾う側の割合を掛ける。
    按分した面積だけで分けると、底面（按分の前の値）が面積より大きく見えて分けられなくなる"""
    face = context(rules_settings({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "types": ["SLB", "GIR"]}),
                   {("beam", "formwork_b"): bottom_json(2.0), ("slab", "formwork_b"): bottom_json(12.0)})
    face.zone_parts = {"beam": (0.25, True, 8.48), "slab": (0.75, True, 12.0)}
    beam = face.parts(member(id="beam", type="GIR", name="G1"), "NORMAL", (2.12, 0.3, "geometry_b"))
    assert beam == [{"class": "NORMAL", "area": 1.62, "volume": 0.3, "face": "side"},
                    {"class": "FERRO_DECK", "area": 0.5, "volume": 0.0, "face": "bottom"}]
    slab = face.parts(member(id="slab"), "NORMAL", (9.0, 1.8, "geometry_b"))
    assert slab == [{"class": "FERRO_DECK", "area": 9.0, "volume": 1.8, "face": "bottom"}]
    assert face.unsplit_members == []
    # 底面も 1 つ目の側を丸め、もう一方は残り（底面 0.05㎡ を半分ずつ: 0.03＋0.02。別々に丸めると 0.03＋0.03）
    small = context(rules_settings({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "types": ["GIR"]}),
                    {("g", "formwork_b"): bottom_json(0.05)})
    bottoms = []
    for take_first in (True, False):
        small.zone_parts = {"g": (0.5, take_first, 1.05)}
        area = 0.53 if take_first else 0.52
        parts = small.parts(member(id="g", type="GIR", name="G2"), "NORMAL", (area, 0.0, "geometry_b"))
        bottoms.append(next(p["area"] for p in parts if p["face"] == "bottom"))
        assert round(sum(p["area"] for p in parts), 2) == area
    assert bottoms == [0.03, 0.02]


def test_parts_do_not_guess_when_the_bottom_is_unknown():
    face = context(rules_settings({"id": "r1", "face": "bottom", "class": "FERRO_DECK"}),
                   {("locked", "formwork"): bottom_json(2.0, source="formula_a"),
                    ("wrong-family", "formwork"): bottom_json(2.0, source="formula_a"),
                    ("unavailable", "formwork_b"): bottom_json(None, status="unavailable")})
    for member_id, source in (("locked", "locked"), ("wrong-family", "geometry_b"), ("unavailable", "geometry_b"),
                              ("no-record", "geometry_b")):
        parts = face.parts(member(id=member_id), "NORMAL", (10.0, 1.0, source))
        assert parts == [{"class": "NORMAL", "area": 10.0, "volume": 1.0, "face": "all"}], member_id
    assert face.unsplit_members == ["locked", "wrong-family", "unavailable", "no-record"]
    assert face.split_members == []


def test_parts_use_the_formula_family_for_formula_adopted_members():
    face = context(rules_settings({"id": "r1", "face": "bottom", "class": "FERRO_DECK"}),
                   {("m1", "formwork"): bottom_json(3.0, source="formula_a"),
                    ("m1", "formwork_b"): bottom_json(9.0)})
    parts = face.parts(member(), "NORMAL", (10.0, 1.0, "estimation_a"))
    assert [(p["class"], p["area"]) for p in parts] == [("NORMAL", 7.0), ("FERRO_DECK", 3.0)]


def test_notes_list_added_classes_rules_and_unsplit_counts():
    face = context(rules_settings({"id": "r1", "face": "bottom", "class": "FERRO_DECK", "floors": [FLOOR_2F],
                                   "types": ["SLB"], "names": ["S15", "S15A"], "grid": {"x": ["X1", "X3"]}}))
    face.parts(member(), "NORMAL", (10.0, 1.0, "geometry_b"))
    notes = face.notes({FLOOR_2F: "2F"})
    assert notes[0] == "型枠の区分（足したもの）: フェローデッキ（別の行にする） ／ 化粧打放型枠（在来型枠の合計に入れる）"
    assert notes[1] == "区分の決まり 1: 階 2F、通り芯 X:X1〜X3、種類 SLB、符号 S15・S15A の底面 → フェローデッキ"
    assert notes[2].startswith("底面の面積が分からず、底面の区分へ分けていない部材: 1 件")
    # 足した区分も決まりも無い案件では何も印字しない（今までの帳票と同じ）
    assert context({}).notes() == []


# ---------------------------------------------------------------- 通り芯の位置（取込が部材に残した名前から）
def placed(kind, x, y, grid_x=None, grid_y=None, direction=None, floor=FLOOR_2F, **offsets):
    return {"floor_id": floor, "type": kind, "pos_x": x, "pos_y": y,
            "placement": {"grid_x": grid_x, "grid_y": grid_y, "direction": direction, **offsets}}


def test_grids_are_derived_from_columns_and_the_grid_bound_axis_of_line_members():
    grids = grids_from_placements([
        placed("COL", -8.4, 12.8, "XA2", "YA6"),
        placed("COL", -16.8, 12.8, "XA3", "YA6"),
        placed("COL", -16.8, 21.2, "XA3", "YA5"),
        # 東西方向の梁は Y 方向（直交方向）だけが通り芯で決まる。X の中心は通り芯の上ではない
        placed("GIR", -12.6, 29.6, "XA9", "YA4", direction="X"),
        placed("GIR", -25.2, 30.0, "XA4", "YA9", direction="Y"),
        # 床板・通り芯の名前の無い部材は使わない
        placed("SLB", -1.0, 1.0, "XA1", "YA1"),
        placed("COL", 5.0, 5.0),
        placed("COL", -8.4, 0.0, "XA2", "YA7", floor=FLOOR_3F),
    ])
    assert grids[FLOOR_2F]["X"] == {"XA2": -8.4, "XA3": -16.8, "XA4": -25.2}
    assert grids[FLOOR_2F]["Y"] == {"YA6": 12.8, "YA5": 21.2, "YA4": 29.6}
    assert grids[FLOOR_3F] == {"X": {"XA2": -8.4}, "Y": {"YA7": 0.0}}


def test_grid_position_uses_the_median_and_removes_read_offsets():
    grids = grids_from_placements([
        placed("COL", 8.0, 0.0, "X2", "Y1"), placed("COL", 8.0, 6.0, "X2", "Y2"),
        placed("COL", 9.5, 12.0, "X2", "Y3"),                      # 1 本だけ読み違い
        placed("COL", 16.3, 0.0, "X3", "Y1", offset_x_m=0.3),      # 偏心 0.3 の柱
    ])
    assert grids[FLOOR_2F]["X"] == {"X2": 8.0, "X3": 16.0}


def test_placement_grids_feed_grid_range_rules():
    grids = grids_from_placements([placed("COL", 0.0, 0.0, "X1", "Y1"), placed("COL", 8.0, 6.0, "X2", "Y2")])
    rule = {"id": "r1", "face": "bottom", "class": "FERRO_DECK", "grid": {"x": ["X1", "X2"], "y": ["Y1", "Y2"]}}
    assert rule_matches(rule, member(pos_x=4.0, pos_y=3.0), grids) is True
    assert rule_matches(rule, member(pos_x=9.0, pos_y=3.0), grids) is False
