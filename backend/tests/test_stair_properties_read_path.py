"""階段の properties が「保存 → 積算の読込 → 数量」まで届くことの識別テスト

なぜ別ファイルか:
    test_estimation_service.py の階段テストは _calc_stairs をスタブ部材で直接呼ぶため、
    **読込経路（calculate_project の SELECT）が properties を落としても全緑になる**。
    実測で一度踏んだ再発（人が入れた段数が計算へ届かない＝階段が黙って過小）を
    止めるには、DB に保存した properties が数量に効くところまで通すしかない。

このファイルが赤になる条件（意図的に赤にできることを確認済み）:
    estimation_service.calculate_project の SELECT から `m.properties` を外すと、
    Row に properties 属性が無くなり階段は底板斜面だけになる
    → test_stair_properties_reach_the_quantity_through_the_db が
      6.99 期待に対し 4.83 で失敗する。

固定する仕様:
    (1) DB に保存した step_count / riser が積算の数量に効く（読込経路が生きている）
    (2) DB に保存した side_depth が側板として数量に効く
    (3) 未入力の面は数量に入らず、根拠文に「計上していない」と出る（沈黙を作らない）
"""
import pytest
from uuid import uuid4

from src.db.models import Project, Floor, Member
from src.services.estimation_service import EstimationService
from src.utils.jis_round import jis_round


# 幅1.2 × 水平長3.6 × 高さ1.8 の階段（製品監査 docs/2026-07-31-product-audit.md の事例）
STAIR_W, STAIR_H, STAIR_D = 1.2, 1.8, 3.6
SOFFIT_ONLY = 4.83          # 底板斜面のみ = 1.2 × √(3.6²+1.8²)
SOFFIT_PLUS_RISERS = 6.99   # ＋ 蹴上0.15 × 幅1.2 × 12段
WITH_SIDE_BOARDS = 9.00     # ＋ 側板 斜長 × せい0.25 × 2面


async def _make_stair_project(db_session, properties):
    """階段1本だけのプロジェクトを作る（properties は DB へ実際に保存する）"""
    project_id, floor_id, member_id = uuid4(), uuid4(), uuid4()
    db_session.add(Project(id=project_id, name="階段 properties 読込テスト"))
    db_session.add(Floor(id=floor_id, project_id=project_id, name="1F", elevation=0.0))
    db_session.add(Member(
        id=member_id, floor_id=floor_id, type="STR", name="ST1",
        pos_x=0.0, pos_y=0.0, pos_z=0.0,
        width=STAIR_W, height=STAIR_H, depth=STAIR_D,
        properties=properties,
    ))
    await db_session.commit()
    return project_id, member_id


async def _estimate_stair(db_session, properties) -> dict:
    """保存 → 積算を回して階段1件の結果を返す"""
    project_id, member_id = await _make_stair_project(db_session, properties)
    result = await EstimationService.calculate_project(db_session, project_id)
    rows = [r for r in result["results"] if r["member_id"] == str(member_id)]
    assert len(rows) == 1, f"階段 {member_id} の結果が {len(rows)} 件"
    return rows[0]


@pytest.mark.asyncio
async def test_stair_properties_reach_the_quantity_through_the_db(async_db_session):
    """DB に保存した段数・蹴上が積算の数量まで届く

    ★これが本テストの主目的。calculate_project の SELECT から m.properties が
    落ちると、ここが 6.99 期待に対し 4.83 になって赤くなる。
    スタブ部材で _calc_stairs を直接呼ぶテストでは、この事故を検出できない。
    """
    with_steps = await _estimate_stair(
        async_db_session, {"step_count": 12, "riser": 150, "tread": 300})
    assert with_steps["gross_area"] == SOFFIT_PLUS_RISERS, (
        "DB の properties が積算へ届いていない（SELECT から m.properties が"
        f"落ちていないか確認）。実測 {with_steps['gross_area']}"
    )
    assert any("蹴上（段型枠）" in s for s in with_steps["reasons"]), with_steps["reasons"]


@pytest.mark.asyncio
async def test_stair_without_properties_is_soffit_only(async_db_session):
    """properties が NULL の階段は底板斜面だけ＝比較対象（識別力の基準線）

    上のテストと合わせて「properties の有無で数量が変わる」ことを固定する。
    両方が同じ値になったら、読込経路が死んでいる。
    """
    no_props = await _estimate_stair(async_db_session, None)
    assert no_props["gross_area"] == SOFFIT_ONLY
    assert SOFFIT_ONLY != SOFFIT_PLUS_RISERS, "基準線と期待値が同じでは識別力が無い"


@pytest.mark.asyncio
async def test_stair_side_depth_reaches_the_quantity_through_the_db(async_db_session):
    """DB に保存した側板のせい（side_depth）が側板として数量に効く

    側板は蹴上からの推測をやめて明示入力にしたので、
    「入力欄はあるが計算が読んでいない」状態に戻っていないことを実測で押さえる。
    """
    row = await _estimate_stair(
        async_db_session,
        {"step_count": 12, "riser": 150, "tread": 300, "side_depth": 250})
    assert row["gross_area"] == WITH_SIDE_BOARDS
    assert any("側板（ささら）" in s and "せい0.250" in s for s in row["reasons"]), row["reasons"]


@pytest.mark.asyncio
async def test_uncounted_faces_are_stated_in_the_reasons_through_the_db(async_db_session):
    """入力の無い面は数量に入らず、根拠文に「計上していない」と出る（沈黙禁止）"""
    row = await _estimate_stair(async_db_session, {"step_count": 12, "riser": 150})
    joined = "\n".join(row["reasons"])
    assert "側板のせいが未入力のため側板（ささら）を計上していない" in joined, row["reasons"]
    assert "踊り場の寸法（幅・奥行）が未入力のため踊り場を計上していない" in joined, row["reasons"]
    assert row["gross_area"] == SOFFIT_PLUS_RISERS


@pytest.mark.asyncio
async def test_landing_entered_by_hand_reaches_the_quantity(async_db_session):
    """踊り場の幅・奥行（画面の入力欄）が数量に効く

    計算だけあって入力経路が無い片肺を作らないための実測。
    画面側は frontend/src/components/properties/StairSection.tsx の
    「踊り場 幅 / 奥行」欄が同じキー（landing_width / landing_depth）へ書く。
    """
    row = await _estimate_stair(
        async_db_session,
        {"step_count": 12, "riser": 150, "landing_width": 1.2, "landing_depth": 1.5})
    assert row["gross_area"] == jis_round(SOFFIT_PLUS_RISERS + 1.8, 2)   # 8.79
    assert any("踊り場（底面のみ・側面は未計上）" in s for s in row["reasons"]), row["reasons"]
