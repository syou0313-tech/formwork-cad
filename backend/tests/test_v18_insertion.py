"""v18（差し込み〈T の取り合い〉・すき間を先の部材が占める所）の合成の試験（2026-11-14・計画の一覧 1〜14・承認の前に書いた）。

期待値は基準の読み（壁打ちの決め 2・3）から手で出した値で、独立の手計算（docs/verification/completion-condition-1/
handcalc_general.py・--tjunction on）と一致する（handcalc_shapes.py）。製品のコードを使わない。

- 先の部材 A が後の部材 B の元の外形の中で終わり、B がその両側へ続く取り合い（GIR・BEM・FGB・WAL の組・種類の違う組も）:
  (i) A の面のうち B の元の外形の中にある所は数えない（A の端が B の反対の面から 2mm の中に出た所も同じ）。
  (ii) B の面の切り欠きは、面ごとの取り合いの面積が 1.0㎡ 以下なら足し戻し、超えれば引いたまま。
- 先後の順と体積の持ち主は変えない。十字・L・柱・床板の組は今のまま。

値が変わる試験は v18 を作るまで今の製品で落ちる印（xfail strict）を付けて先に書き、v18 を作って印を外した（2026-11-14・
反省の台帳 17）。試験 8 の境界は、製品が部材の輪郭を 0.5mm の格子にそろえる（1.9mm と 2.1mm はどちらも 2.0mm 出る形になる）ので、
格子に載る 1.5mm（中）・2.0mm（中・境目ちょうど）・2.5mm（外）で見る（手計算も同じ形・mm の細かさ）。
"""
from uuid import uuid4

import pytest

from src.db.models import Floor, Member, Project
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial



async def _project(db, organization, user, settings=None, floors=(("1F", 0.0),)):
    project = Project(id=uuid4(), name="v18 の合成", organization_id=organization.id, created_by=user.id,
                      settings=settings or {})
    made = {name: Floor(id=uuid4(), project_id=project.id, name=name, elevation=elevation) for name, elevation in floors}
    db.add_all([project, *made.values()])
    await db.flush()
    return project, made


def _member(floor, kind, width, depth, height, x, y, z, name):
    """width は X（東西）の幅、depth は Y（南北）の幅、pos_z は階内の中心"""
    return Member(id=uuid4(), floor_id=floor.id, name=name, type=kind, width=width, depth=depth, height=height,
                  pos_x=x, pos_y=y, pos_z=z, is_confirmed=True)


async def _areas(db, project, members):
    db.add_all(members)
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)
    await Spatial.calculate_net_geometries_batch(db, project.id)
    areas, _breakdown = await Spatial.compute_formwork_breakdown(db, project.id)
    return {m.name: round(float(areas[m.id]), 2) for m in members}


def _walls(floor, w1_depth=0.2, height=3.0, w2_width=0.2, w2_depth=4.0, w2_y=2.0):
    return [_member(floor, "WAL", 6, w1_depth, height, 0, 0, height / 2, "W1"),
            _member(floor, "WAL", w2_width, w2_depth, height, 0, w2_y, height / 2, "W2")]


def _beams(floor, g2_depth=5.0, g2_y=2.5, g2_height=0.6, kind2="GIR", kind1="GIR", g1=(8, 0.4, 0.8), g2_width=0.3):
    return [_member(floor, kind1, g1[0], g1[1], g1[2], 0, 0, -g1[2] / 2, "G1"),
            _member(floor, kind2, g2_width, g2_depth, g2_height, 0, g2_y, -g2_height / 2, "G2")]


# (名前, 案件の設定, 部材を作る関数, 期待値, v18 で変わるか)
CASES = [
    ("1 壁の T 0.6㎡（取り付く側が先）", {"same_type_order": "ns_first"}, lambda f: _walls(f), {"W1": 37.2, "W2": 24.0}, True),
    ("1 同じ形・通る側が先（今と同じ）", {}, lambda f: _walls(f), {"W1": 37.2, "W2": 24.0}, False),
    ("2 取り合い 1.2㎡（取り付く側が先）", {"same_type_order": "ns_first"}, lambda f: _walls(f, w2_width=0.4),
     {"W1": 36.0, "W2": 24.6}, True),
    ("2 取り合い 1.2㎡（通る側が先・今と同じ）", {}, lambda f: _walls(f, w2_width=0.4), {"W1": 36.0, "W2": 24.6}, False),
    ("3 ちょうど 1.0㎡", {"same_type_order": "ns_first"}, lambda f: _walls(f, height=4.0, w2_width=0.25),
     {"W1": 49.6, "W2": 32.2}, True),
    ("4 厚さが違う", {"same_type_order": "ns_first"}, lambda f: _walls(f, w1_depth=0.3, w2_width=0.15),
     {"W1": 37.8, "W2": 23.55}, True),
    ("5 梁どうし・取り付く側が浅い", {"same_type_order": "ns_first"}, lambda f: _beams(f), {"G1": 16.64, "G2": 7.38}, True),
    ("6 梁どうし・取り付く側が深い", {"same_type_order": "ns_first"}, lambda f: _beams(f, g2_height=1.0),
     {"G1": 16.64, "G2": 11.54}, True),
    ("7 突き抜ける十字（0.1m 出る）", {"same_type_order": "ns_first"}, lambda f: _beams(f, g2_depth=5.3, g2_y=2.35),
     {"G1": 16.28, "G2": 8.31}, False),
    ("8 反対の面から 1.5mm 出る（差し込み）", {"same_type_order": "ns_first"},
     lambda f: _beams(f, g2_depth=5.2015, g2_y=(5 - 0.2015) / 2), {"G1": 16.64, "G2": 7.38}, True),
    ("8 反対の面から 2.0mm 出る（差し込み・境目ちょうど）", {"same_type_order": "ns_first"},
     lambda f: _beams(f, g2_depth=5.202, g2_y=(5 - 0.202) / 2), {"G1": 16.64, "G2": 7.38}, True),
    ("8 反対の面から 2.5mm 出る（今のまま）", {"same_type_order": "ns_first"},
     lambda f: _beams(f, g2_depth=5.2025, g2_y=(5 - 0.2025) / 2), {"G1": 16.28, "G2": 8.16}, False),
    ("9 基礎梁が小梁の中で終わる（種類の違う組）", {},
     lambda f: _beams(f, kind1="BEM", kind2="FGB", g1=(8, 0.35, 0.7), g2_width=0.5, g2_height=1.2),
     {"G1": 14.49, "G2": 12.61}, True),
    ("10 十字", {"same_type_order": "ns_first"}, lambda f: _walls(f, w2_depth=8.0, w2_y=0.0), {"W1": 36.0, "W2": 49.2}, False),
    ("11 L 字", {}, lambda f: [_member(f, "WAL", 5, 0.2, 3, 2.5, 0, 1.5, "W1"), _member(f, "WAL", 0.2, 5, 3, 0, 2.5, 1.5, "W2")],
     {"W1": 30.9, "W2": 30.6}, False),
    ("12 柱と梁（梁が柱の面で止まる）", {},
     lambda f: [_member(f, "COL", 0.6, 0.6, 3, 0, 0, 1.5, "C1"), _member(f, "GIR", 4, 0.4, 0.8, 2.3, 0, 2.6, "G1")],
     {"C1": 7.2, "G1": 8.32}, False),
    ("13 梁と床板（床板の縁が梁の中で終わる）", {},
     lambda f: [_member(f, "GIR", 8, 0.4, 0.8, 0, 0, -0.4, "G1"), _member(f, "SLB", 8, 4, 0.15, 0, 2.0, -0.075, "S1")],
     {"G1": 15.44, "S1": 30.4}, False),
]


# CASES の 5 番目（v18 で変わるか）は記録だけ（守りを外した版で落ちる試験を数えた時の印・2026-11-14）。試験には使わない
@pytest.mark.parametrize("name,settings,build,expected", [pytest.param(*c[:4], id=c[0]) for c in CASES])
async def test_insertion_shapes(async_db_session, test_organization, test_user, name, settings, build, expected):
    project, floors = await _project(async_db_session, test_organization, test_user, settings)
    members = build(floors["1F"])
    assert await _areas(async_db_session, project, members) == expected, name


# 14: すき間を先の部材が占める所（2 つ目の直し）。岐阜の増打ち 1 本と、そのまわりの 24 部材の箱（原点へ移して名前を外した形）。
# (種類, 階 F＝基礎 -0.4／1＝1 階 0.0, 幅, 奥行, 高さ, x, y, 階内の中心 z)。測る増打ちは 8.4×0.3×0.04 の 1 本。
T14_BOXES = [
    ('BEM', '1', 0.35, 8.4, 0.7, -1.152, -3.629, -0.35),
    ('BEM', '1', 0.35, 8.4, 0.7, 1.6214, -3.629, -0.35),
    ('FGB', 'F', 0.2999, 1.29, 0.01, -4.35, -0.7948, 0.245),
    ('FGB', 'F', 0.2999, 1.29, 0.04, -4.35, -0.7948, 0.22),
    ('FGB', 'F', 0.2999, 1.29, 0.45, -4.35, -0.7948, -0.025),
    ('FGB', 'F', 0.3, 4.7362, 0.45, -4.05, -2.5179, -0.025),
    ('FGB', 'F', 0.3, 8.3182, 0.01, 4.35, -4.3089, 0.245),
    ('FGB', 'F', 0.3, 8.3182, 0.04, 4.35, -4.3089, 0.22),
    ('FGB', 'F', 0.3, 8.5558, 0.04, 4.05, 4.1281, 0.22),
    ('FGB', 'F', 0.3, 8.5558, 0.2, 4.05, 4.1281, 0.1),
    ('FGB', 'F', 0.6, 8.3182, 0.2, 4.2, -4.3089, 0.1),
    ('FGB', 'F', 0.6, 8.56, 2.04, -4.2, 4.1281, -0.78),
    ('FGB', 'F', 5.0, 0.3, 0.25, 6.7, -0.2998, 0.125),
    ('FGB', 'F', 8.3999, 0.3, 0.01, -8.4001, -0.2998, 0.245),
    ('FGB', 'F', 8.3999, 0.6, 0.24, -8.4001, -0.1498, 0.12),
    ('FGB', 'F', 8.4, 0.3, 0.04, 0.0, 0.0002, 0.22),
    ('FGB', 'F', 8.4, 0.6, 0.2, 0.0, -0.1498, 0.1),
    ('SLB', '1', 2.5491, 8.3182, 0.15, 2.9254, -4.3089, -0.125),
    ('SLB', '1', 2.5491, 8.5558, 0.15, 2.9254, 4.1281, -0.085),
    ('SLB', '1', 2.7987, 8.3182, 0.15, 0.2516, -4.3089, -0.125),
    ('SLB', '1', 2.7987, 8.5558, 0.15, 0.2516, 4.1281, -0.085),
    ('SLB', '1', 3.0522, 8.3182, 0.15, -2.6739, -4.3089, -0.125),
    ('SLB', '1', 3.0522, 8.5558, 0.15, -2.6739, 4.1281, -0.085),
    ('SLB', '1', 8.4, 8.5558, 0.15, -8.4, 4.1281, -0.085),
]


async def test_upstand_where_an_earlier_member_occupies_the_gap_band(async_db_session, test_organization, test_user):
    """手計算（独立）は 0.39㎡（生の値 0.388）。今の製品は、床板の面で測る通常の道で、床板を切る先の部材が梁の面の外側
    0.25〜2.25mm を占める範囲も梁と床板の接続に数えて 0.38㎡。v18 の 2 つ目の直しで 0.39㎡ になる"""
    project, floors = await _project(async_db_session, test_organization, test_user, floors=(("F", -0.4), ("1", 0.0)))
    members = [_member(floors[floor], kind, w, d, h, x, y, z, f"{kind}-{i}")
               for i, (kind, floor, w, d, h, x, y, z) in enumerate(T14_BOXES)]
    target = next(m for m in members if m.type == "FGB" and m.width == 8.4 and m.depth == 0.3 and m.height == 0.04)
    areas = await _areas(async_db_session, project, members)
    assert areas[target.name] == 0.39


def test_an_insertion_partner_contact_without_an_area_is_not_shown_as_undetermined():
    """差し込みの相手との接触は、接触の面積が解けなくても（SFCGAL の判定不能）相手の中の範囲で数えない。
    監査の画面は「判定不能」と出さず、規則の文を出す（2026-11-14 レビュー）。ほかの面積の無い接触は今までどおり判定不能"""
    from src.services.audit_service import _contact_rows
    rows = _contact_rows({"contacts": [
        {"other_name": "G1", "contact_area": None, "deducted": False, "undetermined": False,
         "deduction_rule": "mlit_insertion_covered"},
        {"other_name": "S1", "contact_area": None, "deducted": False, "undetermined": True},
    ]}, 1.0)
    assert rows[0]["undetermined"] is False
    assert rows[0]["judgement"] == "控除しない（差し込み: 相手の外形の中の範囲に含めて数えない分に入れた）"
    assert rows[1]["undetermined"] is True and "判定不能" in rows[1]["judgement"]
