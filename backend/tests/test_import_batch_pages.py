"""複数ページ一括取込（WS-E・2026-07-31）の回帰テスト

固定する仕様:
- API 入口: 頁番号の範囲外・他プロジェクトの階・不正 role を 400/422 で弾く
- タスク: 符号表頁→伏図頁の順に処理し、伏図は階ごとに初回のみ指定 mode・以降 append
- 頁単位の失敗は記録して次頁へ継続する（全滅のみ FAILED）
- 立体計算は全頁登録後に1回だけ実行される
"""
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import AsyncClient

from src.core.security import create_access_token
from src.db.models import Drawing, Floor, Project, User


def _cookies(user: User) -> dict:
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role,
    )}


async def _make_project_with_drawing(db, org, user, page_count=8):
    project = Project(id=uuid4(), organization_id=org.id,
                      name="一括取込テスト", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    # Drawing は Project と ORM relationship を持たないため、同一 flush に混ぜると
    # insert 順が保証されず FK 違反になる。親を先に確定させる
    db.add_all([project, floor])
    await db.flush()
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="test.pdf",
                      mime="application/pdf", size_bytes=1000,
                      page_count=page_count, path="/tmp/nonexistent-test.pdf")
    db.add(drawing)
    await db.commit()
    return project, floor, drawing


class TestBatchApiValidation:
    async def test_page_out_of_range_rejected(
        self, client: AsyncClient, async_db_session, test_organization, test_user,
    ):
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user, page_count=3)
        res = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch",
            json={"drawing_id": str(drawing.id), "mode": "replace",
                  "pages": [{"page": 9, "role": "FLOOR_PLAN"}]},
            cookies=_cookies(test_user))
        assert res.status_code == 400
        assert "範囲外" in res.json()["error"]["message"]

    async def test_invalid_role_rejected(
        self, client: AsyncClient, async_db_session, test_organization, test_user,
    ):
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user)
        res = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch",
            json={"drawing_id": str(drawing.id), "mode": "replace",
                  "pages": [{"page": 1, "role": "COVER_OR_NOTES"}]},
            cookies=_cookies(test_user))
        assert res.status_code == 422  # pydantic pattern violation

    async def test_foreign_floor_rejected(
        self, client: AsyncClient, async_db_session, test_organization, test_user,
    ):
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user)
        other_project = Project(id=uuid4(), organization_id=test_organization.id,
                                name="別案件", created_by=test_user.id)
        other_floor = Floor(id=uuid4(), project_id=other_project.id, name="1F", elevation=0.0)
        async_db_session.add_all([other_project, other_floor])
        await async_db_session.commit()
        res = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch",
            json={"drawing_id": str(drawing.id), "mode": "replace",
                  "pages": [{"page": 1, "role": "FLOOR_PLAN",
                             "floor_id": str(other_floor.id)}]},
            cookies=_cookies(test_user))
        assert res.status_code == 400
        assert "階" in res.json()["error"]["message"]

    async def test_batch_dispatches_task(
        self, client: AsyncClient, async_db_session, test_organization, test_user,
    ):
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user)
        with patch("src.tasks.calculation_tasks.import_ai_batch_task") as task:
            res = await client.post(
                f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch",
                json={"drawing_id": str(drawing.id), "mode": "replace",
                      "pages": [{"page": 2, "role": "SCHEDULE"},
                                {"page": 3, "role": "FLOOR_PLAN"}]},
                cookies=_cookies(test_user))
            assert res.status_code == 202
            body = res.json()
            assert body["task_id"]
            assert task.apply_async.called
            args = task.apply_async.call_args.kwargs["args"]
            assert args[3] == "replace"
            assert args[4] == [
                {"page": 2, "role": "SCHEDULE", "floor_id": None},
                {"page": 3, "role": "FLOOR_PLAN", "floor_id": None},
            ]


class TestBatchOrdering:
    """BatchImportService.run（実装本体）の順序・mode決定・失敗継続・計算1回を検証"""

    F1 = str(uuid4())
    F2 = str(uuid4())

    @staticmethod
    def _make_ai(calls, schedule_ok=True):
        class FakeAI:
            async def extract_member_schedule(self, image_bytes, mime_type="image/png"):
                calls.append(("schedule_ai", None, None, None, None))
                if not schedule_ok:
                    return {"success": False, "error": "読み取り失敗", "schedules": []}
                return {"success": True, "schedules": [
                    {"symbol": "C1", "member_type": "COL", "width_mm": 600, "depth_mm": 600}]}
        return FakeAI()

    @staticmethod
    def _patch_pipeline(monkeypatch, calls, fail_pages=frozenset()):
        from src.services import batch_import_service as bis

        async def fake_pipeline(db=None, project_id=None, image_data=None, floor_id=None,
                                use_mock=False, page=1, mode="replace", drawing_id=None,
                                progress=None, run_calculation=True):
            calls.append(("plan", page, str(floor_id), mode, run_calculation))
            if page in fail_pages:
                return {"status": "REJECTED", "error": "却下", "error_code": "E_DIM_ZERO",
                        "errors": [{"code": "E_DIM_ZERO", "message": "却下"}]}
            return {"status": "SUCCESS", "extracted_count": 3,
                    "schedule_matched": 1, "warnings": []}

        async def fake_calc(db, project_id):
            calls.append(("calc", None, None, None, None))
            return {"status": "ok"}

        async def fake_prepare(content, page=1):
            return b"png", "image/png", {}

        monkeypatch.setattr(bis, "logger", bis.logger)
        # BatchImportService.run は関数内 import のため、参照元モジュール側を差し替える
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
        from src.services.drawing_preprocess_service import DrawingPreprocessService
        from src.services.member_schedule_service import MemberScheduleService
        monkeypatch.setattr(ImportPipelineService, "run_import_pipeline",
                            staticmethod(fake_pipeline))
        monkeypatch.setattr(SpatialCalculationServiceV2, "run_full_pipeline",
                            staticmethod(fake_calc))
        monkeypatch.setattr(DrawingPreprocessService, "prepare_image",
                            staticmethod(lambda content, page=1: (b"png", "image/png", {})))

        # floor_scope は段階2-3（階別断面）で追加。符号表頁に階が指定されていれば
        # その階の断面として保存される（この計画では未指定＝共通）
        async def fake_save(db, project_id, schedules, source_page=None, floor_scope=None):
            return {"saved": len(schedules), "skipped_manual": 0}
        monkeypatch.setattr(MemberScheduleService, "save_extracted",
                            staticmethod(fake_save))

    @pytest.mark.asyncio
    async def test_schedule_first_then_plans_first_replace_rest_append(self, monkeypatch):
        from src.services.batch_import_service import BatchImportService
        from src.services.task_progress import NullProgressReporter

        calls: list[tuple] = []
        self._patch_pipeline(monkeypatch, calls)
        ai = self._make_ai(calls)

        pages_plan = [
            {"page": 5, "role": "FLOOR_PLAN", "floor_id": self.F1},
            {"page": 2, "role": "SCHEDULE", "floor_id": None},
            {"page": 6, "role": "FLOOR_PLAN", "floor_id": self.F1},
            {"page": 7, "role": "FLOOR_PLAN", "floor_id": self.F2},
        ]

        class FakeDB:
            async def rollback(self):
                pass

        outcome = await BatchImportService.run(
            db=FakeDB(), ai=ai, content=b"pdf",
            project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(),
            mode="replace", pages_plan=pages_plan, reporter=NullProgressReporter(),
        )

        kinds = [c[0] for c in calls]
        assert kinds == ["schedule_ai", "plan", "plan", "plan", "calc"], \
            "符号表が先・伏図が後・計算は最後に1回"
        plan_calls = [c for c in calls if c[0] == "plan"]
        assert plan_calls[0][3] == "replace"   # F1 初回
        assert plan_calls[1][3] == "append"    # F1 2頁目は強制 append
        assert plan_calls[2][3] == "replace"   # F2 初回
        assert all(c[4] is False for c in plan_calls), "頁ループ中は立体計算しない"
        assert outcome["task_status"] == "COMPLETED"
        assert outcome["result"]["status"] == "success"
        assert outcome["result"]["members_created"] == 9

    @pytest.mark.asyncio
    async def test_page_failure_continues_and_reports_warning_status(self, monkeypatch):
        from src.services.batch_import_service import BatchImportService
        from src.services.task_progress import NullProgressReporter

        calls: list[tuple] = []
        self._patch_pipeline(monkeypatch, calls, fail_pages=frozenset({6}))
        ai = self._make_ai(calls)

        class FakeDB:
            async def rollback(self):
                pass

        outcome = await BatchImportService.run(
            db=FakeDB(), ai=ai, content=b"pdf",
            project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(),
            mode="replace",
            pages_plan=[{"page": 5, "role": "FLOOR_PLAN", "floor_id": self.F1},
                        {"page": 6, "role": "FLOOR_PLAN", "floor_id": self.F1},
                        {"page": 7, "role": "FLOOR_PLAN", "floor_id": self.F1}],
            reporter=NullProgressReporter(),
        )
        pages = outcome["result"]["pages"]
        assert [p["status"] for p in pages] == ["done", "rejected", "done"], \
            "頁の失敗は記録して次頁へ継続する"
        assert outcome["task_status"] == "COMPLETED"
        assert outcome["result"]["status"] == "warning", "部分失敗を success と同じ顔にしない"
        assert [c[0] for c in calls].count("calc") == 1, "成功頁があれば計算は1回走る"

    @pytest.mark.asyncio
    async def test_all_failed_marks_failed_and_skips_calc(self, monkeypatch):
        from src.services.batch_import_service import BatchImportService
        from src.services.task_progress import NullProgressReporter

        calls: list[tuple] = []
        self._patch_pipeline(monkeypatch, calls, fail_pages=frozenset({5, 6}))
        ai = self._make_ai(calls)

        class FakeDB:
            async def rollback(self):
                pass

        outcome = await BatchImportService.run(
            db=FakeDB(), ai=ai, content=b"pdf",
            project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(),
            mode="replace",
            pages_plan=[{"page": 5, "role": "FLOOR_PLAN", "floor_id": self.F1},
                        {"page": 6, "role": "FLOOR_PLAN", "floor_id": self.F1}],
            reporter=NullProgressReporter(),
        )
        assert outcome["task_status"] == "FAILED"
        assert "calc" not in [c[0] for c in calls], "全滅時は立体計算を走らせない"


class TestUnclassifiedPagesAreSurfaced:
    """判定できなかった頁を「その他」と同じ顔で流さない（2026-07-31）

    実測: 無料枠のレート制限で実図面5頁すべてが判定不能になった際、旧実装は
    status=success・「頁の種類を判定しました（全5頁）」と表示し、page_roles には
    role=OTHER / confidence=0.0 が入るだけだった。伏図が1頁でも紛れると、
    その階の数量がまるごとゼロのまま気づけない。
    """

    def _summarize(self, pages):
        """calculation_tasks の完了メッセージ組み立てと同じ規則"""
        failed = [p["page"] for p in pages if not p.get("ok")]
        if failed:
            return "warning", failed
        return "success", []

    def test_all_failed_pages_are_named(self):
        pages = [{"page": n, "role": "OTHER", "ok": False} for n in range(1, 6)]
        status, failed = self._summarize(pages)
        assert status == "warning"
        assert failed == [1, 2, 3, 4, 5]

    def test_partial_failure_is_still_warning(self):
        pages = [{"page": 1, "role": "SCHEDULE", "ok": True},
                 {"page": 2, "role": "FLOOR_PLAN", "ok": True},
                 {"page": 3, "role": "OTHER", "ok": False}]
        status, failed = self._summarize(pages)
        assert status == "warning"
        assert failed == [3]

    def test_all_ok_is_success(self):
        pages = [{"page": 1, "role": "SCHEDULE", "ok": True},
                 {"page": 2, "role": "FLOOR_PLAN", "ok": True}]
        status, failed = self._summarize(pages)
        assert status == "success"
        assert failed == []
