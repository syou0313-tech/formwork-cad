"""複数ページ一括取込（WS-E・2026-07-31）の回帰テスト

固定する仕様:
- API 入口: 頁番号の範囲外・他プロジェクトの階・不正 role を 400/422 で弾く
- タスク: 符号表頁→伏図頁の順に処理し、伏図は階ごとに初回のみ指定 mode・以降 append
- 頁単位の失敗は記録して次頁へ継続する（全滅のみ FAILED）
- 立体計算は全頁登録後に1回だけ実行される
"""
import io
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from httpx import AsyncClient
from PIL import Image
from sqlalchemy import select

from src.core.security import create_access_token
from src.db.models import BackgroundTask, Drawing, Floor, Project, TaskStatus, User


def _cookies(user: User) -> dict:
    return {"access_token": create_access_token(
        user_id=user.id, organization_id=user.organization_id, role=user.role,
    )}


def _multipage_tiff(page_count: int) -> bytes:
    out = io.BytesIO()
    frames = [Image.new("RGB", (12, 8), "white") for _ in range(page_count)]
    frames[0].save(out, format="TIFF", save_all=True, append_images=frames[1:])
    return out.getvalue()


async def _make_project_with_drawing(db, org, user, tmp_path, page_count=8):
    project = Project(id=uuid4(), organization_id=org.id,
                      name="一括取込テスト", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    # Drawing は Project と ORM relationship を持たないため、同一 flush に混ぜると
    # insert 順が保証されず FK 違反になる。親を先に確定させる
    db.add_all([project, floor])
    await db.flush()
    content = _multipage_tiff(page_count)
    path = tmp_path / f"{uuid4()}.tif"
    path.write_bytes(content)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="test.tif",
                      mime="image/tiff", size_bytes=len(content),
                      page_count=page_count, path=str(path))
    db.add(drawing)
    await db.commit()
    return project, floor, drawing


class TestBatchApiValidation:
    async def test_page_out_of_range_rejected(
        self, client: AsyncClient, async_db_session, test_organization, test_user, tmp_path,
    ):
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user, tmp_path, page_count=3)
        res = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch",
            json={"drawing_id": str(drawing.id), "mode": "replace",
                  "pages": [{"page": 9, "role": "FLOOR_PLAN"}]},
            cookies=_cookies(test_user))
        assert res.status_code == 400
        assert "範囲外" in res.json()["error"]["message"]

    async def test_invalid_role_rejected(
        self, client: AsyncClient, async_db_session, test_organization, test_user, tmp_path,
    ):
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user, tmp_path)
        res = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch",
            json={"drawing_id": str(drawing.id), "mode": "replace",
                  "pages": [{"page": 1, "role": "COVER_OR_NOTES"}]},
            cookies=_cookies(test_user))
        assert res.status_code == 422  # pydantic pattern violation

    async def test_foreign_floor_rejected(
        self, client: AsyncClient, async_db_session, test_organization, test_user, tmp_path,
    ):
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user, tmp_path)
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
        self, client: AsyncClient, async_db_session, test_organization, test_user, tmp_path, caplog,
    ):
        import json
        import logging

        caplog.set_level(logging.INFO, logger="uvicorn.error")
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user, tmp_path)
        # 旧台帳の過小なpage_countを、原本の完全検証で8頁へ更新できることも固定する。
        drawing.page_count = 1
        drawing.content_sha256 = None
        drawing.content_validation_version = None
        await async_db_session.commit()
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
            trace = [json.loads(r.message.removeprefix("drawing_read ")) for r in caplog.records
                     if r.name == "uvicorn.error" and r.message.startswith("drawing_read ")]
            assert [event["event"] for event in trace] == ["accepted", "queued"]
            assert all(event["task_id"] == body["task_id"] for event in trace)
            assert task.apply_async.called
            args = task.apply_async.call_args.kwargs["args"]
            assert args[3] == "replace"
            assert args[4] == [
                {"page": 2, "role": "SCHEDULE", "floor_id": None},
                {"page": 3, "role": "FLOOR_PLAN", "floor_id": None},
            ]
        await async_db_session.refresh(drawing)
        assert drawing.page_count == 8

    async def test_column_key_role_is_accepted(
        self, client: AsyncClient, async_db_session, test_organization, test_user, tmp_path,
    ):
        """柱の符号の図（柱芯線図）の頁を、実行計画に載せられる（2026-11-11）"""
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user, tmp_path)
        with patch("src.tasks.calculation_tasks.import_ai_batch_task") as task:
            res = await client.post(
                f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch",
                json={"drawing_id": str(drawing.id), "mode": "replace",
                      "pages": [{"page": 4, "role": "COLUMN_KEY"}, {"page": 3, "role": "FLOOR_PLAN"}]},
                cookies=_cookies(test_user))
            assert res.status_code == 202, res.text
            assert task.apply_async.call_args.kwargs["args"][4] == [
                {"page": 4, "role": "COLUMN_KEY", "floor_id": None},
                {"page": 3, "role": "FLOOR_PLAN", "floor_id": None},
            ]

    async def test_batch_missing_drawing_file_returns_410(
        self, client: AsyncClient, async_db_session, test_organization, test_user, tmp_path,
    ):
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user, tmp_path)
        (tmp_path / drawing.path.rsplit("/", 1)[-1]).unlink()

        res = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch",
            json={"drawing_id": str(drawing.id), "mode": "replace",
                  "pages": [{"page": 1, "role": "FLOOR_PLAN"}]},
            cookies=_cookies(test_user))

        assert res.status_code == 410

    async def test_batch_corrupt_drawing_file_returns_400(
        self, client: AsyncClient, async_db_session, test_organization, test_user, tmp_path,
    ):
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user, tmp_path)
        (tmp_path / drawing.path.rsplit("/", 1)[-1]).write_bytes(b"II*\x00broken")
        drawing.content_sha256 = None
        drawing.content_validation_version = None
        await async_db_session.commit()

        res = await client.post(
            f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch",
            json={"drawing_id": str(drawing.id), "mode": "replace",
                  "pages": [{"page": 1, "role": "FLOOR_PLAN"}]},
            cookies=_cookies(test_user))

        assert res.status_code == 400

    async def test_batch_dispatch_failure_ends_pending_task(
        self, client: AsyncClient, async_db_session, test_organization, test_user, tmp_path,
    ):
        project, floor, drawing = await _make_project_with_drawing(
            async_db_session, test_organization, test_user, tmp_path)
        with patch("src.tasks.calculation_tasks.import_ai_batch_task") as task:
            task.apply_async.side_effect = RuntimeError("celery unavailable (test)")
            res = await client.post(
                f"/api/projects/{project.id}/floors/{floor.id}/import/ai/batch",
                json={"drawing_id": str(drawing.id), "mode": "replace",
                      "pages": [{"page": 1, "role": "FLOOR_PLAN"}]},
                cookies=_cookies(test_user))

        assert res.status_code == 503
        row = (await async_db_session.execute(
            select(BackgroundTask).where(
                BackgroundTask.name == f"ai-import-batch-{project.id}",
            )
        )).scalar_one()
        assert row.status == TaskStatus.FAILED
        assert row.result["error_code"] == "E_TASK_DISPATCH"


class TestBatchOrdering:
    """BatchImportService.run（実装本体）の順序・mode決定・失敗継続・計算1回を検証"""

    F1 = str(uuid4())
    F2 = str(uuid4())

    @staticmethod
    def _make_ai(calls, schedule_ok=True):
        class FakeAI:
            async def extract_member_schedule(self, image_bytes, mime_type="image/png", floor_names=None):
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
        from src.services.drawing_preprocess_service import DrawingPreprocessService
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.member_schedule_service import MemberScheduleService
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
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

        # 2026-11-11: 伏図の柱・壁の階の候補（DB の代役では読めないので「候補なし＝何もしない」に差し替える。
        # 候補の決め方は tests/test_plan_vertical_members.py が実際の DB で確かめる）
        from src.services import plan_vertical_members

        async def no_suggestion(db, project_id):
            return None
        monkeypatch.setattr(plan_vertical_members, "suggest_for_project", no_suggestion)

        # 2026-11-29: 取込の最初の工区の図の読み（DB の代役では読めないので「工区の資料なし＝何もしない」に差し替える。
        # 読み方は tests/test_work_zone_figure.py が実際の DB で確かめる）
        from src.services.reading import work_zone_figure

        async def no_zone_document(db, project_id, ai, spend=None, progress=None):
            return None
        monkeypatch.setattr(work_zone_figure, "read_for_import", no_zone_document)

        # 2026-11-11: 断面リストの階を選ばせるため、案件の階の名前を読む（DB の代役には無いので差し替える）
        async def fake_floor_names(db, project_id):
            return ["1F", "2F"]
        monkeypatch.setattr(MemberScheduleService, "project_floor_names",
                            staticmethod(fake_floor_names))

    @pytest.mark.asyncio
    async def test_batch_reports_provider_credit_balance_to_screen(self, monkeypatch):
        from src.services.batch_import_service import BatchImportService
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.task_progress import NullProgressReporter

        self._patch_pipeline(monkeypatch, [])

        async def fail(**_kwargs):
            return {"status": "FAILED", "error_code": "E_AI_CREDIT_BALANCE", "error": "残高不足"}

        monkeypatch.setattr(ImportPipelineService, "run_import_pipeline", staticmethod(fail))

        class FakeDB:
            async def rollback(self):
                pass

        result = await BatchImportService.run(
            db=FakeDB(), ai=self._make_ai([]), content=b"pdf", project_id=uuid4(),
            default_floor_id=uuid4(), drawing_id=uuid4(), mode="replace",
            pages_plan=[{"page": 1, "role": "FLOOR_PLAN", "floor_id": self.F1}],
            reporter=NullProgressReporter(),
        )
        assert result["task_status"] == "FAILED"
        assert result["result"]["error_code"] == "E_AI_CREDIT_BALANCE"
        assert "クレジット残高が不足" in result["result"]["message"]
        assert result["result"]["pages"][0]["errors"][0]["code"] == "E_AI_CREDIT_BALANCE"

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
    @pytest.mark.parametrize("key_result, status, message", [
        ({"status": "done", "columns": 78, "unassigned": [], "conflicts": []}, "success", "一括取込完了（全4頁）"),
        ({"status": "done", "columns": 70, "unassigned": ["C9"], "conflicts": [],
          "warnings": [{"code": "W_COLUMN_KEY_PARTIAL", "severity": "review", "message": "照合してください",
                        "detail": {"page": 4}}]}, "warning", "一括取込完了（警告1件）"),
        ({"status": "failed", "errors": [{"code": "E_COLUMN_KEY_UNREADABLE", "message": "取り出せません"}]},
         "warning", "一括取込完了（失敗1頁）"),
    ])
    async def test_column_key_page_runs_after_schedules_and_before_plans(
            self, monkeypatch, key_result, status, message):
        """柱の符号の図は、断面リストの後（鉄骨かどうかが分かる）・伏図の前（柱の名前に使う）に読む（2026-11-11）"""
        from src.services.batch_import_service import BatchImportService
        from src.services.task_progress import NullProgressReporter

        calls: list[tuple] = []
        self._patch_pipeline(monkeypatch, calls)
        ai = self._make_ai(calls)

        async def fake_key(db, project_id, content, page_no, drawing_id, merge=False):
            calls.append(("column_key", page_no, None, None, merge))
            return dict(key_result)
        monkeypatch.setattr(BatchImportService, "read_column_key_page", staticmethod(fake_key))

        class FakeDB:
            async def rollback(self):
                pass

        outcome = await BatchImportService.run(
            db=FakeDB(), ai=ai, content=b"pdf",
            project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(), mode="replace",
            pages_plan=[{"page": 5, "role": "FLOOR_PLAN", "floor_id": self.F1},
                        {"page": 4, "role": "COLUMN_KEY", "floor_id": None},
                        {"page": 2, "role": "SCHEDULE", "floor_id": None},
                        {"page": 6, "role": "FLOOR_PLAN", "floor_id": self.F2}],
            reporter=NullProgressReporter(),
        )
        assert [c[0] for c in calls] == ["schedule_ai", "column_key", "plan", "plan", "calc"]
        result = outcome["result"]
        assert [(p["page"], p["role"]) for p in result["pages"]] == [
            (2, "SCHEDULE"), (4, "COLUMN_KEY"), (5, "FLOOR_PLAN"), (6, "FLOOR_PLAN")]
        assert result["total_pages"] == 4 and outcome["task_status"] == "COMPLETED"
        assert (result["status"], result["message"]) == (status, message)
        key_entry = result["pages"][1]
        assert key_entry["status"] == key_result["status"]
        assert result["warnings"] == key_result.get("warnings", [])

    @pytest.mark.asyncio
    async def test_second_column_key_page_is_merged_into_the_first(self, monkeypatch):
        """柱の符号の図が 2 枚ある図面: 1 枚目は置き換え、2 枚目以降は足し合わせる（後の頁が前の頁を消さない）"""
        from src.services.batch_import_service import BatchImportService
        from src.services.task_progress import NullProgressReporter

        calls: list[tuple] = []
        self._patch_pipeline(monkeypatch, calls)

        async def fake_key(db, project_id, content, page_no, drawing_id, merge=False):
            calls.append(("column_key", page_no, merge))
            return {"status": "done", "columns": 40, "unassigned": [], "conflicts": []}
        monkeypatch.setattr(BatchImportService, "read_column_key_page", staticmethod(fake_key))

        class FakeDB:
            async def rollback(self):
                pass

        await BatchImportService.run(
            db=FakeDB(), ai=self._make_ai(calls), content=b"pdf",
            project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(), mode="replace",
            pages_plan=[{"page": 8, "role": "COLUMN_KEY", "floor_id": None},
                        {"page": 4, "role": "COLUMN_KEY", "floor_id": None},
                        {"page": 5, "role": "FLOOR_PLAN", "floor_id": self.F1}],
            reporter=NullProgressReporter(),
        )
        assert [c for c in calls if c[0] == "column_key"] == [("column_key", 8, False), ("column_key", 4, True)]

    @pytest.mark.asyncio
    async def test_column_key_page_error_is_recorded_and_the_batch_continues(self, monkeypatch):
        from src.services.batch_import_service import BatchImportService
        from src.services.task_progress import NullProgressReporter

        calls: list[tuple] = []
        self._patch_pipeline(monkeypatch, calls)

        async def broken(db, project_id, content, page_no, drawing_id, merge=False):
            raise RuntimeError("壊れた頁")
        monkeypatch.setattr(BatchImportService, "read_column_key_page", staticmethod(broken))
        rollbacks: list[int] = []

        class FakeDB:
            async def rollback(self):
                rollbacks.append(1)

        outcome = await BatchImportService.run(
            db=FakeDB(), ai=self._make_ai(calls), content=b"pdf",
            project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(), mode="replace",
            pages_plan=[{"page": 4, "role": "COLUMN_KEY", "floor_id": None},
                        {"page": 5, "role": "FLOOR_PLAN", "floor_id": self.F1}],
            reporter=NullProgressReporter(),
        )
        key_entry, plan_entry = outcome["result"]["pages"]
        assert key_entry["status"] == "failed" and key_entry["errors"] == [
            {"code": "E_INTERNAL", "message": "壊れた頁"}]
        assert plan_entry["status"] == "done" and rollbacks == [1], "失敗した頁の書きかけを残さず、次の頁へ進む"
        assert outcome["result"]["status"] == "warning"

    @pytest.mark.asyncio
    async def test_vertical_member_suggestion_runs_once_after_the_pages_and_before_the_calculation(self, monkeypatch):
        """伏図の柱・壁の階の候補は、全頁の登録の後・立体計算の前に 1 回だけ決める。結果は警告と結果に出す。"""
        from src.services import plan_vertical_members
        from src.services.batch_import_service import BatchImportService
        from src.services.task_progress import NullProgressReporter

        calls: list[tuple] = []
        self._patch_pipeline(monkeypatch, calls)
        suggestion = {"value": "below", "votes": {"below": 2, "above": 0},
                      "reason": "SC1（柱リストで 2F から始まる）は 2F の伏図に無く、3F の伏図に 1 本あります"}

        async def suggested(db, project_id):
            calls.append(("vertical", None, None, None, None))
            return suggestion
        monkeypatch.setattr(plan_vertical_members, "suggest_for_project", suggested)
        commits: list[int] = []

        class FakeDB:
            async def rollback(self):
                pass

            async def commit(self):
                commits.append(1)

        outcome = await BatchImportService.run(
            db=FakeDB(), ai=self._make_ai(calls), content=b"pdf",
            project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(), mode="replace",
            pages_plan=[{"page": 5, "role": "FLOOR_PLAN", "floor_id": self.F1},
                        {"page": 6, "role": "FLOOR_PLAN", "floor_id": self.F2}],
            reporter=NullProgressReporter(),
        )
        kinds = [call[0] for call in calls]
        assert kinds.count("vertical") == 1
        assert kinds.index("vertical") > max(i for i, kind in enumerate(kinds) if kind == "plan")
        assert kinds.index("vertical") < kinds.index("calc")
        assert commits == [1], "候補は、立体計算の前に確定する"
        result = outcome["result"]
        assert result["plan_vertical_members"] == suggestion
        warning = next(w for w in result["warnings"] if w["code"] == "W_PLAN_VERTICALS_SUGGEST")
        assert "1 つ下の階の柱・壁を描いている可能性" in warning["message"] and "SC1" in warning["message"]
        assert "「その階の床から上」として登録しました" in warning["message"]
        assert result["status"] == "warning"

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
    async def test_final_calculation_failure_preserves_pages_as_partial(self, monkeypatch):
        from src.services.batch_import_service import BatchImportService
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
        from src.services.task_progress import NullProgressReporter

        calls: list[tuple] = []
        self._patch_pipeline(monkeypatch, calls)

        async def fail_final_calc(_db, _project_id):
            raise RuntimeError("final calculation failed")

        monkeypatch.setattr(
            SpatialCalculationServiceV2, "run_full_pipeline",
            staticmethod(fail_final_calc),
        )

        class FakeDB:
            async def rollback(self):
                pass

        outcome = await BatchImportService.run(
            db=FakeDB(), ai=self._make_ai(calls), content=b"pdf",
            project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(),
            mode="replace",
            pages_plan=[
                {"page": 5, "role": "FLOOR_PLAN", "floor_id": self.F1},
                {"page": 6, "role": "FLOOR_PLAN", "floor_id": self.F1},
            ],
            reporter=NullProgressReporter(),
        )

        assert outcome["task_status"] == "COMPLETED"
        result = outcome["result"]
        assert result["status"] == "partial"
        assert result["data_committed"] is True
        assert result["calculation_completed"] is False
        assert result["members_created"] == 6
        assert all(p["status"] == "done" for p in result["pages"])
        assert "保存済み" in result["warning"]
        assert "再取込" in result["warning"]

    @pytest.mark.asyncio
    async def test_pipeline_partial_page_is_saved_done_and_batch_partial(self, monkeypatch):
        from src.services.batch_import_service import BatchImportService
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.task_progress import NullProgressReporter

        calls: list[tuple] = []
        self._patch_pipeline(monkeypatch, calls)

        async def partial_pipeline(**kwargs):
            calls.append((
                "plan", kwargs["page"], str(kwargs["floor_id"]),
                kwargs["mode"], kwargs["run_calculation"],
            ))
            assert isinstance(kwargs["progress"], NullProgressReporter)
            return {
                "status": "PARTIAL",
                "members_created": 5,
                "data_committed": True,
                "calculation_completed": False,
                "warning": "保存済みです。同じ図面を再取込しないでください",
            }

        monkeypatch.setattr(
            ImportPipelineService,
            "run_import_pipeline",
            staticmethod(partial_pipeline),
        )

        class FakeDB:
            async def rollback(self):
                pass

        outcome = await BatchImportService.run(
            db=FakeDB(), ai=self._make_ai(calls), content=b"pdf",
            project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(),
            mode="replace",
            pages_plan=[{"page": 5, "role": "FLOOR_PLAN", "floor_id": self.F1}],
            reporter=NullProgressReporter(),
        )

        assert outcome["task_status"] == "COMPLETED"
        assert outcome["result"]["status"] == "partial"
        assert outcome["result"]["members_created"] == 5
        assert outcome["result"]["pages"][0]["status"] == "done"
        assert outcome["result"]["pages"][0]["partial"] is True

    @pytest.mark.asyncio
    async def test_page_entries_preserve_tiled_summary_and_failure_diagnostics(
        self, monkeypatch,
    ):
        from src.services.batch_import_service import BatchImportService
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
        from src.services.task_progress import NullProgressReporter

        tiled_import = {"tile_count": 6, "duplicate_count": 4}
        finding = {
            "code": "E_TILE_INCOMPLETE",
            "severity": "reject",
            "message": "タイル2の読取に失敗",
            "detail": {"tile_id": 2},
        }

        async def pipeline(**kwargs):
            if kwargs["page"] == 1:
                return {
                    "status": "SUCCESS",
                    "members_created": 3,
                    "schedule_matched": 0,
                    "warnings": [],
                    "tiled_import": tiled_import,
                    "tile_findings": [],
                }
            return {
                "status": "FAILED",
                "step": "AI_TILE",
                "error": "タイル読取失敗",
                "error_code": "E_TILE_INCOMPLETE",
                "tiled_import": {"enabled": True},
                "tile_findings": [finding],
            }

        monkeypatch.setattr(
            ImportPipelineService, "run_import_pipeline", staticmethod(pipeline),
        )
        monkeypatch.setattr(
            SpatialCalculationServiceV2,
            "run_full_pipeline",
            staticmethod(AsyncMock(return_value={"status": "ok"})),
        )

        class FakeDB:
            async def rollback(self):
                pass

        outcome = await BatchImportService.run(
            db=FakeDB(), ai=self._make_ai([]), content=b"jww",
            project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(),
            mode="replace",
            pages_plan=[
                {"page": 1, "role": "FLOOR_PLAN", "floor_id": self.F1},
                {"page": 2, "role": "FLOOR_PLAN", "floor_id": self.F1},
            ],
            reporter=NullProgressReporter(),
        )

        success, failure = outcome["result"]["pages"]
        assert success["tiled_import"] == tiled_import
        assert success["tile_findings"] == []
        assert failure["step"] == "AI_TILE"
        assert failure["tiled_import"] == {"enabled": True}
        assert failure["tile_findings"] == [finding]

    @pytest.mark.asyncio
    async def test_task_inactive_from_page_pipeline_is_not_recorded_as_page_failure(
        self, monkeypatch,
    ):
        from src.services.batch_import_service import BatchImportService
        from src.services.import_pipeline_service import ImportPipelineService
        from src.services.task_progress import NullProgressReporter, TaskInactiveError

        reporter = NullProgressReporter()

        async def inactive_pipeline(**kwargs):
            assert kwargs["progress"] is reporter
            raise TaskInactiveError(TaskStatus.FAILED, {"status": "cancelled"})

        monkeypatch.setattr(
            ImportPipelineService,
            "run_import_pipeline",
            staticmethod(inactive_pipeline),
        )

        class FakeDB:
            async def rollback(self):
                pass

        with pytest.raises(TaskInactiveError):
            await BatchImportService.run(
                db=FakeDB(), ai=self._make_ai([]), content=b"pdf",
                project_id=uuid4(), default_floor_id=uuid4(), drawing_id=uuid4(),
                mode="replace",
                pages_plan=[{
                    "page": 5, "role": "FLOOR_PLAN", "floor_id": self.F1,
                }],
                reporter=reporter,
            )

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
