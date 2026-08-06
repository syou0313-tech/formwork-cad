"""人が立てた要レビュー（review_source='human'）が積算で消えないこと

2026-08-06 実案件（エースベーカリー春日井）投入で実測した事象の再発防止:
手動投入部材に立てた needs_review / review_reason が、A式（EstimationService）・
B式（UPDATE_FORMWORK_RESULT）の実行のたびに FALSE / NULL へ戻っていた。

固定する仕様:
- review_source='human' のフラグと理由文は、A式・B式・FLAG_UNQUANTIFIABLE の
  どの経路でも消えない（spatial_queries.HUMAN_REVIEW_PREDICATE）
- 出所が NULL（システム由来）のフラグは従来どおり積算が消す（回帰）
- 出口は2つ: is_confirmed=true（確認済みへ）／ needs_review=false で閉じる
  （bulk-update / 単票PUT が review_source も NULL へ戻す）
- bulk-update / 単票PUT で人が立てた場合は review_source='human' が自動で刻まれる
"""
from uuid import uuid4

from httpx import AsyncClient
from sqlalchemy import select, text

from src.db.models import Floor, Member, Project


async def _seed_member(db, org, user, *, name="W-手動", needs_review=False,
                       review_reason=None, review_source=None,
                       width=3.0, height=2.5, depth=0.2):
    """最小の案件+階+部材1件（壁）を作り、素のIDタプルを返す。

    ORM オブジェクトでなく ID を返すのは、テスト後半の expire_all() 後に
    ORM 属性へ触れると同期遅延ロードが走って落ちるため（既存テストと同じ流儀）。
    """
    project = Project(id=uuid4(), organization_id=org.id,
                      name=f"人間フラグ_{name}_{uuid4().hex[:6]}", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    member = Member(
        id=uuid4(), floor_id=floor.id, type="WAL", name=name,
        pos_x=1.5, pos_y=0.0, pos_z=1.25,
        width=width, height=height, depth=depth,
        needs_review=needs_review, review_reason=review_reason,
        review_source=review_source,
    )
    db.add_all([project, floor, member])
    await db.commit()
    return project.id, floor.id, member.id


async def _get_member(db, member_id):
    db.expire_all()
    return (await db.execute(
        select(Member).where(Member.id == member_id))).scalar_one()


class TestHumanReviewSurvivesCalculation:
    async def test_human_flag_survives_estimation(
            self, async_db_session, test_organization, test_user):
        """A式（正常系）が人間フラグを消さない"""
        from src.services.estimation_service import EstimationService

        pid, _fid, mid = await _seed_member(
            async_db_session, test_organization, test_user,
            needs_review=True, review_reason="小水槽の高さ800は要照合",
            review_source="human")

        await EstimationService.calculate_project(async_db_session, pid)

        m = await _get_member(async_db_session, mid)
        assert m.needs_review is True, \
            "積算が人の立てた要レビューを消している（2026-08-06 の実測事象の再発）"
        assert m.review_reason == "小水槽の高さ800は要照合", "人の理由文が消えている"
        assert m.formwork_area is not None, \
            "数量計算自体は実行されること（フラグ保護は計算を止めない）"

    async def test_system_flag_still_cleared(
            self, async_db_session, test_organization, test_user):
        """出所NULL（システム由来）のフラグは従来どおり積算が消す（回帰）"""
        from src.services.estimation_service import EstimationService

        pid, _fid, mid = await _seed_member(
            async_db_session, test_organization, test_user,
            needs_review=True, review_reason="旧計算エラー", review_source=None)

        await EstimationService.calculate_project(async_db_session, pid)

        m = await _get_member(async_db_session, mid)
        assert m.needs_review is False, \
            "システム由来のフラグまで残っている（積算が自分のフラグを管理できていない）"
        assert m.review_reason is None

    async def test_human_flag_survives_geometry_b_update(
            self, async_db_session, test_organization, test_user):
        """B式の結果書込（UPDATE_FORMWORK_RESULT）が人間フラグを消さない"""
        from src.db.queries.spatial_queries import UPDATE_FORMWORK_RESULT

        _pid, _fid, mid = await _seed_member(
            async_db_session, test_organization, test_user,
            needs_review=True, review_reason="庇の出425は要照合",
            review_source="human")

        await async_db_session.execute(
            UPDATE_FORMWORK_RESULT, {"a": 12.34, "m": str(mid)})
        await async_db_session.commit()

        m = await _get_member(async_db_session, mid)
        assert m.needs_review is True, "B式の結果書込が人間フラグを消している"
        assert m.review_reason == "庇の出425は要照合"
        assert m.formwork_area_sfcgal == 12.34, "B値の書込自体は行われること"

    async def test_human_reason_survives_unquantifiable_pass(
            self, async_db_session, test_organization, test_user):
        """計算不可フラグ付けが人の理由文をシステム文で上書きしない"""
        from src.db.queries.spatial_queries import FLAG_UNQUANTIFIABLE_MEMBERS

        pid, _fid, mid = await _seed_member(
            async_db_session, test_organization, test_user,
            needs_review=True, review_reason="槽の間仕切り範囲は要照合",
            review_source="human")
        # FLAG_UNQUANTIFIABLE の発火条件を作る（net_geometry あり・B値 NULL・A値 0）
        await async_db_session.execute(text("""
            UPDATE members
            SET net_geometry = ST_GeomFromText('POINT Z (0 0 0)'),
                formwork_area_sfcgal = NULL, formwork_area = 0
            WHERE id = :mid
        """), {"mid": str(mid)})
        await async_db_session.commit()

        await async_db_session.execute(
            FLAG_UNQUANTIFIABLE_MEMBERS, {"pid": str(pid)})
        await async_db_session.commit()

        m = await _get_member(async_db_session, mid)
        assert m.needs_review is True
        assert m.review_reason == "槽の間仕切り範囲は要照合", \
            "計算不可の定型文が人の理由文を上書きしている"

    async def test_confirm_closes_human_flag(
            self, async_db_session, test_organization, test_user):
        """人が確認済みにしたら再掲しない（人間フラグにも出口があること）"""
        from src.services.estimation_service import EstimationService

        pid, _fid, mid = await _seed_member(
            async_db_session, test_organization, test_user,
            needs_review=True, review_reason="照合済みにする対象",
            review_source="human")
        await async_db_session.execute(text(
            "UPDATE members SET is_confirmed = true WHERE id = :mid"),
            {"mid": str(mid)})
        await async_db_session.commit()

        await EstimationService.calculate_project(async_db_session, pid)

        m = await _get_member(async_db_session, mid)
        assert m.needs_review is False, \
            "確認済みでも人間フラグが残り続ける（閉じられないフラグになっている）"

    async def test_human_reason_survives_estimation_error_branch(
            self, async_db_session, test_organization, test_user):
        """A式エラー系（寸法不正）でも人の理由文をエラー文で上書きしない"""
        from src.services.estimation_service import EstimationService

        pid, _fid, mid = await _seed_member(
            async_db_session, test_organization, test_user,
            needs_review=True, review_reason="寸法は図面照合中",
            review_source="human", width=None)

        await EstimationService.calculate_project(async_db_session, pid)

        m = await _get_member(async_db_session, mid)
        assert m.needs_review is True
        assert m.review_reason == "寸法は図面照合中", \
            "エラー定型文が人の理由文を上書きしている（人が書いた文脈の消失）"


class TestHumanReviewApiStamping:
    async def test_bulk_update_stamps_human_source(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        """bulk-update で人が立てた要レビューには 'human' が刻まれ、積算後も残る"""
        from src.services.estimation_service import EstimationService

        pid, fid, mid = await _seed_member(
            async_db_session, test_organization, test_user)

        resp = await client.patch(
            f"/api/floors/{fid}/members/bulk-update", cookies=auth_cookies,
            json={"member_ids": [str(mid)],
                  "updates": {"needs_review": True,
                              "review_reason": "耐圧盤の底面区分は檀社長確認待ち"}},
        )
        assert resp.status_code == 200, resp.text

        m = await _get_member(async_db_session, mid)
        assert m.review_source == "human", "人の操作卓経由なのに出所が刻まれていない"

        await EstimationService.calculate_project(async_db_session, pid)
        m = await _get_member(async_db_session, mid)
        assert m.needs_review is True
        assert m.review_reason == "耐圧盤の底面区分は檀社長確認待ち"

    async def test_bulk_close_resets_source(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        """needs_review=false で閉じたら出所も NULL（システム管理へ返す）"""
        _pid, fid, mid = await _seed_member(
            async_db_session, test_organization, test_user,
            needs_review=True, review_reason="照合完了", review_source="human")

        resp = await client.patch(
            f"/api/floors/{fid}/members/bulk-update", cookies=auth_cookies,
            json={"member_ids": [str(mid)],
                  "updates": {"needs_review": False}},
        )
        assert resp.status_code == 200, resp.text

        m = await _get_member(async_db_session, mid)
        assert m.needs_review is False
        assert m.review_source is None, \
            "閉じたのに出所が残っている（次の積算で意図せず生存条件が復活する）"

    async def test_put_needs_review_optional(
            self, client: AsyncClient, async_db_session,
            test_organization, test_user, auth_cookies):
        """単票PUT: needs_review 指定で刻印・未指定(None)なら既存フラグを触らない"""
        _pid, _fid, mid = await _seed_member(
            async_db_session, test_organization, test_user,
            needs_review=True, review_reason="既存の人間フラグ",
            review_source="human")

        base = {"type": "WAL", "name": "W-手動", "pos_x": 1.5, "pos_y": 0.0,
                "pos_z": 1.25, "width": 3.0, "height": 2.5, "depth": 0.2}

        # 未指定 → 触らない（画面は部材全体を PUT で送り返すため、
        # 寸法修正のたびにフラグが動くと人の判断が指定漏れで消える）
        resp = await client.put(f"/api/members/{mid}",
                                cookies=auth_cookies, json=base)
        assert resp.status_code == 200, resp.text
        m = await _get_member(async_db_session, mid)
        assert m.needs_review is True
        assert m.review_source == "human"

        # False で閉じる → 理由・出所も下りる
        resp = await client.put(f"/api/members/{mid}", cookies=auth_cookies,
                                json={**base, "needs_review": False})
        assert resp.status_code == 200, resp.text
        m = await _get_member(async_db_session, mid)
        assert m.needs_review is False
        assert m.review_reason is None
        assert m.review_source is None
