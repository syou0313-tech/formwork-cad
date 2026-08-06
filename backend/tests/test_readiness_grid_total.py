"""通り芯のスパン合計 vs 建物全長の自己整合チェック（2026-08-06 実案件教訓）

固定する仕様:
- 両端の通り芯間の距離と申告全長（anchors WIDTH/DEPTH）の差が 50mm 超なら
  readiness で warning（階と軸を名指し・差を mm で提示）
- 50mm 以内なら出さない（1:100図面の読取精度未満の差で騒がない）
- anchors が無い案件（手動投入等）では出さない
- 自動補正はしない（どちらが図面の正かは人しか決められない）

背景: 実案件（エースベーカリー春日井）で通り芯寸法7箇所の誤読（25〜50mm）が起き、
検出できたのは CAD 原図の文字要素との機械照合だけだった。9,750 と誤読した全長は
正 9,800 との差 50mm で、両端通り芯間との突合で機械的に検出できる。
"""
from uuid import uuid4

from httpx import AsyncClient

from src.db.models import Anchor, Floor, Grid, Member, Project


def _item(payload, key):
    return next((i for i in payload["items"] if i["key"] == key), None)


async def _seed(db, org, user, *, spans_y, anchor_depth=None):
    """1階＋Y軸通り芯（座標リスト）＋（任意で）DEPTH アンカーを作る"""
    project = Project(id=uuid4(), organization_id=org.id,
                      name=f"通り芯整合_{uuid4().hex[:6]}", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    member = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1",
                    width=3.0, depth=0.2, height=2.5, pos_x=0, pos_y=0, pos_z=1.25)
    grids = [Grid(id=uuid4(), floor_id=floor.id, axis_type="Y",
                  label=f"Y{i+1}", coordinate=c)
             for i, c in enumerate(spans_y)]
    rows = [project, floor, member, *grids]
    if anchor_depth is not None:
        rows.append(Anchor(id=uuid4(), project_id=project.id, type="DEPTH",
                           start_x=0, start_y=0, end_x=0, end_y=anchor_depth,
                           length=anchor_depth))
    db.add_all(rows)
    await db.commit()
    return project


class TestGridTotalMismatch:
    async def test_mismatch_over_50mm_is_flagged(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        """実案件の誤読を再現: 通り芯間 9.75m vs 全長 9.8m（差50mm超相当）"""
        project = await _seed(async_db_session, test_organization, test_user,
                              spans_y=[0.0, 2.525, 7.225, 9.749], anchor_depth=9.8)
        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{project.id}/readiness")
        assert r.status_code == 200
        item = _item(r.json(), "grid_total_mismatch")
        assert item is not None, "50mm超の食い違いが警告になっていない（誤読の検出機構が沈黙）"
        assert item["level"] == "warning"
        assert "Y軸" in (item["hint_ja"] or ""), "どの軸かを名指ししていない"

    async def test_within_50mm_is_silent(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        """50mm 以内の差では騒がない"""
        project = await _seed(async_db_session, test_organization, test_user,
                              spans_y=[0.0, 4.9, 9.77], anchor_depth=9.8)
        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{project.id}/readiness")
        assert _item(r.json(), "grid_total_mismatch") is None

    async def test_exact_match_is_silent(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        project = await _seed(async_db_session, test_organization, test_user,
                              spans_y=[0.0, 2.55, 7.25, 9.8], anchor_depth=9.8)
        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{project.id}/readiness")
        assert _item(r.json(), "grid_total_mismatch") is None

    async def test_no_anchors_is_silent(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        """anchors が無い（手動投入）案件では問わない（比較対象が無い）"""
        project = await _seed(async_db_session, test_organization, test_user,
                              spans_y=[0.0, 9.749], anchor_depth=None)
        client.cookies.update(auth_cookies)
        r = await client.get(f"/api/projects/{project.id}/readiness")
        assert _item(r.json(), "grid_total_mismatch") is None


class TestGridLabelConflictCollection:
    def test_conflicts_are_collected_and_last_wins(self):
        """同一ラベル異座標は収集され、解決動作は従来どおり後勝ちのまま"""
        from src.services.import_pipeline_service import ImportPipelineService

        conflicts: list[dict] = []
        x_map, _ = ImportPipelineService._build_grid_maps(
            {"grid_labels_x": [
                {"label": "X1", "position": 0.0},
                {"label": "X1", "position": 0.2},   # 異座標 → 衝突として記録
                {"label": "X-1", "position": 0.2},  # 正規化で X1・同座標 → 衝突でない
                {"label": "X2", "position": 3.4},
            ]},
            conflicts=conflicts,
        )
        assert x_map == {"X1": 0.2, "X2": 3.4}, "後勝ちの解決動作が変わっている"
        assert len(conflicts) == 1
        assert conflicts[0]["label"] == "X1"
        assert conflicts[0]["dropped"] == 0.0
        assert conflicts[0]["kept"] == 0.2

    def test_no_collector_keeps_legacy_behavior(self):
        """収集先を渡さない旧呼び出しはそのまま動く（後方互換）"""
        from src.services.import_pipeline_service import ImportPipelineService

        x_map, y_map = ImportPipelineService._build_grid_maps(
            {"grid_labels_x": [{"label": "X1", "position": 0.0}]})
        assert x_map == {"X1": 0.0}
        assert y_map is None
