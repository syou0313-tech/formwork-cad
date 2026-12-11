"""頁の仕分け（一括取込の第 0 段）を、図面の文字の図名で決める（2026-11-11）の試験。

処理担当の処理（classify_drawing_pages_task）そのものを試験用 DB で実行する。固定すること:
- 図名から役割が決まる頁は AI へ送らない（71 頁の構造図で 71 要求だったのを減らす）
- 図名から決まらない頁だけ、従来どおり AI に判定させる（推測で役割を付けない）
- 伏図の頁には、注記からたどれた階の高さの候補を添える（たどれない階には入れない）
- AI が判定できなかった頁は、従来どおり「判定できなかった頁」として件数を出す
"""
import asyncio
import io
from unittest.mock import patch
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import select

from src.config import settings
from src.core.error_codes import DrawingAIKeyMissing
from src.db.models import BackgroundTask, Drawing, Floor, Project, TaskStatus
from src.services.ai_vision_service import AIVisionService
from src.services.import_pipeline_service import ImportPipelineService
from src.tasks.calculation_tasks import classify_drawing_pages_task, import_ai_batch_task


def word(text, x, y, w=0.02, h=0.008):
    return {"text": text, "bbox_2d": [x - w / 2, y - h / 2, x + w / 2, y + h / 2]}


def page_words(title, *extra):
    """図枠の「図名」の欄に title が入った頁の文字"""
    return [word("図", 0.242, 0.951, w=0.006), word("名", 0.252, 0.951, w=0.006), word(title, 0.33, 0.958, w=0.06),
            word("縮尺", 0.43, 0.951), word("A1:", 0.442, 0.957, w=0.01), word("1/200", 0.452, 0.957, w=0.012), *extra]


def level_note(text, y):
    return word(text, 0.93, y, w=0.06)


PAGES = {
    1: page_words("図面リスト"),
    2: page_words("柱リスト"),
    3: page_words("柱芯線図"),
    4: page_words("2階伏図", level_note("2FL=1FL+5,000", 0.712)),
    5: page_words("3階伏図", level_note("3FL=2FL+4,500", 0.712)),
    6: page_words("R階伏図・PHR階伏図", level_note("RFL=5FL+4,000", 0.712)),   # 5FL の高さは、どの頁にも無い。図名に階が 2 つ
    7: page_words("溶媒庫構造図"),                                    # 図名から役割が決まらない
    8: [],                                                            # 文字の層が無い頁
}


async def _prepare(db, org, user, tmp_path, page_count=8):
    project = Project(id=uuid4(), organization_id=org.id, name="頁の仕分け", created_by=user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add_all([project, floor])
    await db.flush()
    out = io.BytesIO()
    frames = [Image.new("RGB", (12, 8), "white") for _ in range(page_count)]
    frames[0].save(out, format="TIFF", save_all=True, append_images=frames[1:])
    path = tmp_path / f"{uuid4()}.tif"
    path.write_bytes(out.getvalue())
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="test.tif", mime="image/tiff",
                      size_bytes=len(out.getvalue()), page_count=page_count, path=str(path))
    task = BackgroundTask(id=uuid4(), organization_id=org.id, name=f"ai-classify-{project.id}",
                          status=TaskStatus.PENDING, result={"progress": 0})
    db.add_all([drawing, task])
    await db.commit()
    return project, drawing, task


async def _run(async_db_engine, project, drawing, task, ai_answer):
    asked: list[int] = []

    async def classify_page(self, image_data, mime_type="image/png"):
        asked.append(len(asked) + 1)
        return dict(ai_answer)

    db_url = async_db_engine.url.render_as_string(hide_password=False)
    with (
        patch.object(settings, "DATABASE_URL", db_url),
        patch.object(ImportPipelineService, "_extract_pdf_text_evidence",
                     staticmethod(lambda content, page, *rest: PAGES.get(page, []))),
        patch.object(AIVisionService, "classify_page", classify_page),
    ):
        outcome = await asyncio.to_thread(
            classify_drawing_pages_task.run, str(project.id), str(drawing.id), str(task.id))
    return outcome, asked


class TestClassifyPagesByTitle:
    async def test_titles_decide_the_role_and_only_the_rest_goes_to_the_ai(
            self, async_db_session, async_db_engine, test_organization, test_user, tmp_path):
        project, drawing, task = await _prepare(async_db_session, test_organization, test_user, tmp_path)
        outcome, asked = await _run(async_db_engine, project, drawing, task, {
            "success": True, "page_type": "DETAIL", "title": "溶媒庫", "floor_label": None, "confidence": 0.7})
        drawing_id, task_id = drawing.id, task.id
        assert outcome == {"status": "success", "drawing_id": str(drawing_id), "page_count": 8}
        assert len(asked) == 2, "図名で決まった 6 頁は AI へ送らない（送るのは 7・8 頁目だけ）"

        async_db_session.expire_all()   # 処理担当は別の接続で書く。読み込み済みの値を捨てて読み直す
        stored = (await async_db_session.execute(select(Drawing).where(Drawing.id == drawing_id))).scalar_one()
        pages = {p["page"]: p for p in stored.page_roles}
        assert [(n, pages[n]["role"], pages[n].get("floor_label"), pages[n].get("source")) for n in range(1, 9)] == [
            (1, "COVER_OR_NOTES", None, "title_text"),
            (2, "SCHEDULE", None, "title_text"),
            (3, "COLUMN_KEY", None, "title_text"),
            (4, "FLOOR_PLAN", "2F", "title_text"),
            (5, "FLOOR_PLAN", "3F", "title_text"),
            (6, "FLOOR_PLAN", "RF", "title_text"),
            (7, "DETAIL", None, None),
            (8, "DETAIL", None, None),
        ]
        assert pages[4]["title"] == "2階伏図" and pages[4]["ok"] is True and pages[4]["confidence"] == 0.95
        # 図名に階が 2 つある頁は、最初の階を候補にし、確度を下げて、書かれていた階を残す（人が確かめる）
        assert (pages[6]["floor_label"], pages[6]["confidence"], pages[6]["floor_labels"]) == ("RF", 0.6, ["RF", "PHRF"])
        assert "floor_labels" not in pages[4]
        # 階の高さの候補: 1FL を 0 として注記をたどる。RF は 5FL の高さが分からないので入れない
        assert (pages[4]["floor_elevation"], pages[4]["floor_elevation_note"]) == (5.0, "2FL=1FL+5,000")
        assert (pages[5]["floor_elevation"], pages[5]["floor_elevation_note"]) == (9.5, "3FL=2FL+4,500")
        assert "floor_elevation" not in pages[6] and "floor_elevation" not in pages[2]

        row = (await async_db_session.execute(select(BackgroundTask).where(BackgroundTask.id == task_id))).scalar_one()
        assert row.status == TaskStatus.COMPLETED
        assert (row.result["status"], row.result["message"]) == ("success", "頁の種類を判定しました（全8頁）")
        assert row.result["unclassified_pages"] == [] and len(row.result["pages"]) == 8

    async def test_pages_the_ai_could_not_judge_are_still_reported(
            self, async_db_session, async_db_engine, test_organization, test_user, tmp_path):
        """図名で決まらず、AI も判定できなかった頁は「判定できなかった頁」に残る（図名で決まった頁は成功のまま）"""
        project, drawing, task = await _prepare(async_db_session, test_organization, test_user, tmp_path)
        outcome, asked = await _run(async_db_engine, project, drawing, task, {
            "success": False, "error": "混雑しています"})
        task_id = task.id
        assert outcome["status"] == "success" and len(asked) == 2

        async_db_session.expire_all()
        row = (await async_db_session.execute(select(BackgroundTask).where(BackgroundTask.id == task_id))).scalar_one()
        assert row.result["status"] == "warning" and row.result["unclassified_pages"] == [7, 8]
        pages = {p["page"]: p for p in row.result["pages"]}
        assert pages[7]["ok"] is False and pages[7]["error"] == "混雑しています" and pages[7]["role"] == "OTHER"
        assert pages[4]["ok"] is True and pages[4]["role"] == "FLOOR_PLAN"

@pytest.mark.parametrize("worker_kind", ["classification", "batch"])
async def test_missing_drawing_key_marks_the_task_failed(
        worker_kind, async_db_session, async_db_engine, test_organization, test_user, tmp_path, monkeypatch):
    project, drawing, task = await _prepare(async_db_session, test_organization, test_user, tmp_path, page_count=1)
    task_id = task.id
    monkeypatch.setattr(settings, "DATABASE_URL", async_db_engine.url.render_as_string(hide_password=False))
    monkeypatch.setattr(settings, "AI_PROVIDER", "anthropic")

    with pytest.raises(DrawingAIKeyMissing):
        if worker_kind == "classification":
            await asyncio.to_thread(classify_drawing_pages_task.run, str(project.id), str(drawing.id), str(task_id))
        else:
            floor = (await async_db_session.execute(select(Floor).where(Floor.project_id == project.id))).scalar_one()
            await asyncio.to_thread(import_ai_batch_task.run, str(project.id), str(floor.id), str(drawing.id),
                                    "append", [{"page": 1, "role": "FLOOR_PLAN"}], str(task_id))

    await async_db_session.refresh(task)
    assert task.status == TaskStatus.FAILED
    assert task.result["error_code"] == "E_AI_ORG_KEY_MISSING"
