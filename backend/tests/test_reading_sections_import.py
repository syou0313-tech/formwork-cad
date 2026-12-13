"""取込の入口から、頁の中の断面の図を通りごとに読む（reading/sections.read_import_page・W5 の (5) の 2）。
AI は代役（AnthropicService.analyze_with_prompt を差し替える・外へ送らない）。"""
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas
from sqlalchemy import select

from src.services.reading import sections


def _section_pdf() -> bytes:
    """横に描いた断面: 通り芯 X1・X2（間 6,000）と、X1 の上に立つ腰壁（幅 12pt・高さ 20pt）"""
    font = "HeiseiMin-W3"
    pdfmetrics.registerFont(UnicodeCIDFont(font))
    stream = BytesIO()
    page = canvas.Canvas(stream, pagesize=(500, 300), bottomup=0)
    page.setFont(font, 8)
    page.rect(40, 60, 300, 60)              # 図の外形（床・基礎梁の帯）
    page.rect(94, 40, 12, 20)               # X1 の腰壁
    page.drawString(95, 136, "X1")
    page.drawString(295, 136, "X2")
    page.drawString(190, 136, "6,000")
    page.drawString(150, 129, "A-A断面")
    page.save()
    return stream.getvalue()


async def _project(db, organization, user, settings=None):
    from src.db.models import Floor, Project

    project = Project(id=uuid4(), organization_id=organization.id, name="Synthetic sections",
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


@pytest.mark.asyncio
async def test_import_page_reads_sections_records_them_and_warns(async_db_session, test_organization, test_user,
                                                                   monkeypatch):
    from src.db.models import Project
    from src.services.watches.drawing_words import document_words

    project, floor = await _project(async_db_session, test_organization, test_user)
    pdf = _section_pdf()
    words = document_words(pdf, 1)[1]
    sent: list[str] = []
    service = _anthropic_reader(monkeypatch, sent)
    drawing_id = uuid4()
    warning = await sections.read_import_page(async_db_session, project.id, drawing_id, floor.id, 1, pdf, words,
                                              service)
    assert sent and set(sent) == {"enumerate", "measure"}
    assert warning["code"] == "W_SECTION_READING" and warning["severity"] == "review"
    assert warning["detail"]["candidates"] == 0          # 種類を決められない形は候補にしない
    assert warning["detail"]["questions"] >= 1
    settings = (await async_db_session.execute(select(Project.settings).where(Project.id == project.id))).scalar_one()
    entry, = settings[sections.SETTING_SECTIONS]
    assert (entry["drawing_id"], entry["page"], entry["status"]) == (str(drawing_id), 1, "ok")
    assert entry["source_sha256"] == sha256(pdf).hexdigest()
    figure, = entry["figures"]
    assert figure["grids"] == ["X1", "X2"] and figure["scale_basis"] == "figure_grid_dimensions"
    assert entry["questions"] and all(q["evidence"]["page"] == 1 for q in entry["questions"])
    assert "image" not in str(entry.keys())

    # 同じ図面・頁を読み直すと置き換える（重ねない）
    await sections.read_import_page(async_db_session, project.id, drawing_id, floor.id, 1, pdf, words, service)
    settings = (await async_db_session.execute(select(Project.settings).where(Project.id == project.id))).scalar_one()
    assert len(settings[sections.SETTING_SECTIONS]) == 1


@pytest.mark.asyncio
async def test_import_page_skips_when_turned_off_or_not_anthropic(async_db_session, test_organization, test_user,
                                                                  monkeypatch):
    from src.services.watches.drawing_words import document_words

    pdf = _section_pdf()
    words = document_words(pdf, 1)[1]
    sent: list[str] = []
    service = _anthropic_reader(monkeypatch, sent)
    off, floor = await _project(async_db_session, test_organization, test_user,
                                {sections.SETTING_SECTIONS_OFF: True})
    assert await sections.read_import_page(async_db_session, off.id, None, floor.id, 1, pdf, words, service) is None
    other, floor2 = await _project(async_db_session, test_organization, test_user)
    gemini_like = SimpleNamespace(gemini=object())
    assert await sections.read_import_page(async_db_session, other.id, None, floor2.id, 1, pdf, words,
                                           gemini_like) is None
    assert sent == []


@pytest.mark.asyncio
@pytest.mark.parametrize("fails", [False, True])
async def test_pipeline_calls_section_reading_and_keeps_import_when_it_fails(
        async_db_session, test_organization, test_user, monkeypatch, fails):
    from src.services.ai_vision_service import AIVisionService
    from src.services.anthropic_service import AnthropicService
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.gemini_service import GeminiService
    from src.services.import_pipeline_service import ImportPipelineService

    project, floor = await _project(async_db_session, test_organization, test_user)
    extraction = AIVisionService(api_key=None).mock_extraction()

    async def provider(self, **request):
        return {**deepcopy(extraction), "success": True, "model_used": "recorder"}

    words = [{"text": "A-A断面", "bbox_2d": [0.3, 0.5, 0.4, 0.52]}]
    calls = []

    async def section_reading(db, project_id, drawing_id, floor_id, page, content, page_words, ai_service,
                              progress=None):
        calls.append((project_id, floor_id, page, content, page_words))
        if fails:
            raise RuntimeError("synthetic")
        return {"code": "W_SECTION_READING", "severity": "info", "message": "m", "detail": {"page": page}}

    monkeypatch.setattr(AnthropicService, "analyze_with_prompt", provider)
    monkeypatch.setattr(GeminiService, "analyze_with_prompt", provider)
    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(
        lambda *args, **kwargs: (b"synthetic-png", "image/png", {
            "source": "pdf", "use_tiled_extraction": False, "page_count": 1})))
    monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence", staticmethod(lambda *args: list(words)))
    monkeypatch.setattr("src.services.ai_spend.bind_spend", lambda *args: None)
    monkeypatch.setattr(sections, "read_import_page", section_reading)
    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session, project_id=project.id, floor_id=floor.id, image_data=b"synthetic-original",
        use_mock=False, mode="append", run_calculation=False, page=1)
    assert result["status"] == "SUCCESS" and result["members_created"] > 0
    assert calls == [(project.id, floor.id, 1, b"synthetic-original", words)]
    codes = [w["code"] for w in result["warnings"]]
    assert ("W_SECTION_READING_FAILED" if fails else "W_SECTION_READING") in codes


@pytest.mark.asyncio
async def test_project_settings_update_cannot_overwrite_or_return_section_readings(
        client, async_db_session, test_organization, test_user, auth_cookies):
    from src.db.models import Project

    project, _floor = await _project(async_db_session, test_organization, test_user)
    entry = {"drawing_id": "d", "page": 1, "status": "ok", "figures": [], "candidates": [], "questions": []}
    await sections.record_sections(async_db_session, project.id, entry)
    for sent in ({sections.SETTING_SECTIONS: []}, {sections.SETTING_SECTIONS_OMITTED: 9}, {"safety_factor": 1.1}):
        response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies, json={"settings": sent})
        assert response.status_code == 200, response.text
        assert sections.SETTING_SECTIONS not in (response.json().get("settings") or {})
        saved = (await async_db_session.execute(
            select(Project.settings).where(Project.id == project.id).execution_options(populate_existing=True)
        )).scalar_one()
        assert saved[sections.SETTING_SECTIONS] == [entry], sent
        assert sections.SETTING_SECTIONS_OMITTED not in saved, sent
