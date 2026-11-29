"""一括取込で断面図・詳細図の頁（頁の役割 SECTION・DETAIL）を図ごとに読む（W5 の (6) の 2・2026-11-28）。

固定する仕様:
- 一括取込の入口が SECTION・DETAIL の頁を受け付ける（表紙・特記・その他は今まで通り受け付けない）
- 一括取込は伏図の後に図ごとに読み、部材と数量の列は変えない。読んだ記録は案件の設定 section_readings に残す
- 読めない時（文字の層が無い・読取の AI が対応していない・図が見つからない）も理由を記録し、警告に出す（黙って落とさない）
- 案件の設定 section_reading_off なら読まない（費用を止める入口）。費用の上限で止めた頁は失敗にして続きから読める
- 頁の行き先の台帳は、図を 1 つ以上読めた頁を「図ごとに読んだ」、読めなかった頁を理由つきで読む段の準備中にする
AI は代役（AnthropicService.analyze_with_prompt を差し替える・外へ送らない）。
"""
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas
from sqlalchemy import select

from src.services.reading import sections
from src.services.reading.page_ledger import page_ledger, summarize


def _section_page_pdf(with_text: bool = True) -> bytes:
    """断面図の頁: 通り芯 X1・X2（間 6,000）と、X1 の上に立つ腰壁（幅 12pt・高さ 20pt）"""
    font = "HeiseiMin-W3"
    pdfmetrics.registerFont(UnicodeCIDFont(font))
    stream = BytesIO()
    page = canvas.Canvas(stream, pagesize=(500, 300), bottomup=0)
    page.setFont(font, 8)
    page.rect(40, 60, 300, 60)
    page.rect(94, 40, 12, 20)
    if with_text:
        page.drawString(95, 136, "X1")
        page.drawString(295, 136, "X2")
        page.drawString(190, 136, "6,000")
        page.drawString(150, 129, "A-A断面")
    page.save()
    return stream.getvalue()


async def _project(db, organization, user, settings=None):
    from src.db.models import Floor, Project

    project = Project(id=uuid4(), organization_id=organization.id, name="Synthetic figure pages",
                      created_by=user.id, settings=settings or {})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.)
    db.add_all([project, floor])
    await db.commit()
    return project, floor


def _anthropic_reader(monkeypatch, sent):
    from src.services.anthropic_service import AnthropicService

    async def provider(self, **request):
        stage = "measure" if "手順 2" in request["user_prompt"] else "enumerate"
        sent.append(stage)
        if stage == "enumerate":
            return {"success": True, "shapes": [{"id": "s1", "seen": "縦の 2 本の線"}]}
        return {"success": True, "shapes": [{"id": "s1", "left": 0, "top": 0, "right": 1, "bottom": 1,
                                             "kind": "unknown", "symbol": "", "seen": "決められない"}]}

    monkeypatch.setattr(AnthropicService, "analyze_with_prompt", provider)
    return SimpleNamespace(gemini=AnthropicService(api_key="test-only"))


async def _saved(db, project_id):
    from src.db.models import Project

    return (await db.execute(select(Project.settings).where(Project.id == project_id)
                             .execution_options(populate_existing=True))).scalar_one() or {}


@pytest.mark.asyncio
async def test_figure_page_is_read_recorded_and_reported(async_db_session, test_organization, test_user, monkeypatch):
    project, floor = await _project(async_db_session, test_organization, test_user)
    sent: list[str] = []
    service = _anthropic_reader(monkeypatch, sent)
    drawing_id = uuid4()
    result = await sections.read_figure_import_page(async_db_session, project.id, drawing_id, None, 1,
                                                    _section_page_pdf(), service)
    assert set(sent) == {"enumerate", "measure"}
    assert result["status"] == "done" and result["figures"] >= 1 and result["read"] >= 1
    assert result["candidates"] == 0 and result["questions"] >= 1      # 種類を決められない形は質問（候補にしない）
    warning, = result["warnings"]
    assert warning["code"] == "W_FIGURE_PAGE_READING" and warning["severity"] == "review"
    entry, = (await _saved(async_db_session, project.id))[sections.SETTING_SECTIONS]
    assert (entry["drawing_id"], entry["page"], entry["status"]) == (str(drawing_id), 1, "ok")
    assert any(f.get("status") == "read" for f in entry["figures"])


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["no_text", "not_anthropic"])
async def test_unreadable_figure_page_keeps_the_reason(async_db_session, test_organization, test_user, monkeypatch,
                                                       case):
    project, _floor = await _project(async_db_session, test_organization, test_user)
    sent: list[str] = []
    service = _anthropic_reader(monkeypatch, sent)
    if case == "not_anthropic":
        service = SimpleNamespace(gemini=object())
    pdf = _section_page_pdf(with_text=case != "no_text")
    result = await sections.read_figure_import_page(async_db_session, project.id, uuid4(), None, 1, pdf, service)
    assert sent == []
    assert result["status"] == "done" and result["read"] == 0 and result["reason"]
    assert result["warnings"][0]["code"] == "W_FIGURE_PAGE_NOT_READ"
    entry, = (await _saved(async_db_session, project.id))[sections.SETTING_SECTIONS]
    assert entry["status"] == "error" and entry["reason"] == result["reason"]


@pytest.mark.asyncio
async def test_figure_page_is_not_read_when_turned_off(async_db_session, test_organization, test_user, monkeypatch):
    project, _floor = await _project(async_db_session, test_organization, test_user,
                                     {sections.SETTING_SECTIONS_OFF: True})
    sent: list[str] = []
    service = _anthropic_reader(monkeypatch, sent)
    result = await sections.read_figure_import_page(async_db_session, project.id, uuid4(), None, 1,
                                                    _section_page_pdf(), service)
    assert sent == [] and result["status"] == "skipped"
    assert result["warnings"][0]["code"] == "W_FIGURE_PAGE_OFF"
    assert sections.SETTING_SECTIONS not in await _saved(async_db_session, project.id)


# ---- 一括取込の流れ（BatchImportService.run・DB は代役） ----

class _FakeDB:
    async def rollback(self):
        pass

    async def commit(self):
        pass


def _patch_batch(monkeypatch, calls, figure_result=None, figure_error=None):
    from src.services.import_pipeline_service import ImportPipelineService
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2
    from src.services import plan_vertical_members

    async def fake_pipeline(db=None, project_id=None, image_data=None, floor_id=None, use_mock=False, page=1,
                            mode="replace", drawing_id=None, progress=None, run_calculation=True, spend=None):
        calls.append(("plan", page))
        return {"status": "SUCCESS", "extracted_count": 3, "schedule_matched": 0, "warnings": []}

    async def fake_calc(db, project_id):
        calls.append(("calc", None))
        return {"status": "ok"}

    async def fake_figures(db, project_id, drawing_id, floor_id, page, content, ai, progress=None):
        calls.append(("figures", page))
        if figure_error is not None:
            raise figure_error
        return dict(figure_result or {"status": "done", "figures": 2, "read": 2, "candidates": 1, "questions": 1,
                                      "excluded": 0, "warnings": [{"code": "W_FIGURE_PAGE_READING",
                                                                   "severity": "review", "message": "m",
                                                                   "detail": {"page": page}}]})

    async def no_suggestion(db, project_id):
        return None

    monkeypatch.setattr(ImportPipelineService, "run_import_pipeline", staticmethod(fake_pipeline))
    monkeypatch.setattr(SpatialCalculationServiceV2, "run_full_pipeline", staticmethod(fake_calc))
    monkeypatch.setattr(plan_vertical_members, "suggest_for_project", no_suggestion)
    monkeypatch.setattr(sections, "read_figure_import_page", fake_figures)

    # 取込の最初の工区の図の読み（DB の代役では読めないので「工区の資料なし」。tests/test_work_zone_figure.py が確かめる）
    from src.services.reading import work_zone_figure

    async def no_zone_document(db, project_id, ai, spend=None, progress=None):
        return None
    monkeypatch.setattr(work_zone_figure, "read_for_import", no_zone_document)


@pytest.mark.asyncio
async def test_batch_reads_figure_pages_after_the_plans_and_before_the_calculation(monkeypatch):
    from src.services.batch_import_service import BatchImportService
    from src.services.task_progress import NullProgressReporter

    calls: list[tuple] = []
    _patch_batch(monkeypatch, calls)
    outcome = await BatchImportService.run(
        db=_FakeDB(), ai=SimpleNamespace(), content=b"pdf", project_id=uuid4(), default_floor_id=uuid4(),
        drawing_id=uuid4(), mode="replace",
        pages_plan=[{"page": 7, "role": "SECTION", "floor_id": None}, {"page": 3, "role": "FLOOR_PLAN"},
                    {"page": 8, "role": "DETAIL", "floor_id": None}],
        reporter=NullProgressReporter())
    assert calls == [("plan", 3), ("figures", 7), ("figures", 8), ("calc", None)]
    result = outcome["result"]
    assert [(p["page"], p["role"], p["status"]) for p in result["pages"]] == [
        (3, "FLOOR_PLAN", "done"), (7, "SECTION", "done"), (8, "DETAIL", "done")]
    assert result["total_pages"] == 3 and result["members_created"] == 3    # 図ごとの読みは部材を作らない
    assert [w["code"] for w in result["warnings"]] == ["W_FIGURE_PAGE_READING"] * 2


@pytest.mark.asyncio
async def test_batch_with_only_figure_pages_does_not_calculate(monkeypatch):
    from src.services.batch_import_service import BatchImportService
    from src.services.task_progress import NullProgressReporter

    calls: list[tuple] = []
    _patch_batch(monkeypatch, calls)
    outcome = await BatchImportService.run(
        db=_FakeDB(), ai=SimpleNamespace(), content=b"pdf", project_id=uuid4(), default_floor_id=uuid4(),
        drawing_id=uuid4(), mode="append", pages_plan=[{"page": 7, "role": "SECTION", "floor_id": None}],
        reporter=NullProgressReporter())
    assert calls == [("figures", 7)]
    assert outcome["task_status"] == "COMPLETED" and outcome["result"]["pages"][0]["status"] == "done"


@pytest.mark.asyncio
async def test_batch_figure_page_failure_is_recorded_and_the_batch_continues(monkeypatch):
    from src.services.batch_import_service import BatchImportService
    from src.services.task_progress import NullProgressReporter

    calls: list[tuple] = []
    _patch_batch(monkeypatch, calls, figure_error=RuntimeError("synthetic"))
    outcome = await BatchImportService.run(
        db=_FakeDB(), ai=SimpleNamespace(), content=b"pdf", project_id=uuid4(), default_floor_id=uuid4(),
        drawing_id=uuid4(), mode="replace",
        pages_plan=[{"page": 3, "role": "FLOOR_PLAN"}, {"page": 7, "role": "SECTION", "floor_id": None}],
        reporter=NullProgressReporter())
    assert calls == [("plan", 3), ("figures", 7), ("calc", None)]
    figure = outcome["result"]["pages"][1]
    assert figure["status"] == "failed" and figure["errors"][0]["code"] == "E_INTERNAL"
    assert outcome["result"]["status"] == "warning"


@pytest.mark.asyncio
async def test_batch_figure_page_stopped_by_the_cost_limit_can_be_continued(monkeypatch):
    """費用の上限で要求を止めた頁は、途中まで読んだ図を「読んだ」と見せずに失敗にし、続きから読める頁に残す"""
    from src.services.ai_spend import ERROR_CODE
    from src.services.batch_import_service import BatchImportService
    from src.services.task_progress import NullProgressReporter

    calls: list[tuple] = []
    _patch_batch(monkeypatch, calls)

    class Spend:
        multiplier, run_id = 1, "run"

        def start_page(self, page):
            calls.append(("start_page", page))

        def page_failure(self):
            return {"success": False, "error_code": ERROR_CODE, "error": "上限", "step": "AI_COST_LIMIT"}

        def stop_info(self):
            return {"limit": "import", "limit_name": "1 回の取込", "limit_usd": 70, "used_usd": 70}

    async def fake_stopped(db, spend, **kwargs):
        return {"pages": kwargs["pages"]}

    with patch("src.services.import_resume.stopped_import", fake_stopped):
        outcome = await BatchImportService.run(
            db=_FakeDB(), ai=SimpleNamespace(), content=b"pdf", project_id=uuid4(), default_floor_id=uuid4(),
            drawing_id=uuid4(), mode="append", pages_plan=[{"page": 7, "role": "SECTION", "floor_id": None}],
            reporter=NullProgressReporter(), spend=Spend())
    page, = outcome["result"]["pages"]
    assert (page["status"], page["stop_reason"], page["errors"][0]["code"]) == ("failed", "cost_limit", ERROR_CODE)
    assert "warnings" not in page
    assert outcome["result"]["cost_limit"]["pages"] == [{"page": 7, "role": "SECTION", "floor_id": None}]


# ---- 入口（BatchPageEntry） ----

@pytest.mark.parametrize("role, ok", [("SECTION", True), ("DETAIL", True), ("COVER_OR_NOTES", False),
                                      ("OTHER", False)])
def test_batch_entry_accepts_figure_page_roles(role, ok):
    from pydantic import ValidationError

    from src.api.import_routes import BatchPageEntry

    if ok:
        assert BatchPageEntry(page=1, role=role).role == role
    else:
        with pytest.raises(ValidationError):
            BatchPageEntry(page=1, role=role)


# ---- 頁の行き先の台帳 ----

def test_ledger_marks_figure_pages_read_or_keeps_the_reason():
    drawings = [{"id": "d", "filename": "s.pdf", "page_count": 3,
                 "page_roles": [{"page": 1, "role": "SECTION"}, {"page": 2, "role": "DETAIL"},
                                {"page": 3, "role": "SECTION"}]}]
    readings = [
        {"drawing_id": "d", "page": 1, "status": "ok", "figures": [{"status": "read"}, {"status": "skipped"}],
         "candidates": [{"kind": "parapet"}], "questions": [{"reason": "kind_unknown"}] * 2},
        {"drawing_id": "d", "page": 2, "status": "error", "reason": "文字の層が無い頁", "figures": [],
         "candidates": [], "questions": []},
    ]
    by = {e["page"]: e for e in page_ledger(drawings, {}, [], readings)}
    assert by[1]["destination"] == "figures_read" and by[1]["settled"] and by[1]["read"]
    assert "図 2 つのうち 1 つ" in by[1]["reason"] and "候補 1・確かめが要る形 2" in by[1]["reason"]
    assert by[2]["destination"] == "pending_reader" and not by[2]["settled"]
    assert "文字の層が無い頁" in by[2]["reason"] and by[2]["figure_reading"]["status"] == "error"
    assert by[3]["destination"] == "pending_reader" and "これから読む" in by[3]["reason"]
    counted = summarize(page_ledger(drawings, {}, [], readings))
    assert counted["destinations"] == {"figures_read": 1, "pending_reader": 2}
    assert counted["read"] == {"SECTION": 1} and counted["unsettled"] == 2
    # 記録を渡さなければ今まで通り（見張りの頁の数えを変えない）
    assert summarize(page_ledger(drawings, {}, []))["destinations"] == {"pending_reader": 3}
