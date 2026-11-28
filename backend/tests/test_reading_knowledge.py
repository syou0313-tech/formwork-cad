"""読取の指示と知識の 1 か所（`reading/knowledge.py`・作業指示書 W5 の (4)）。

- 伏図を読む 6 つの要求（1 枚の画像で読む・分割読取の 2 つ・符号の一覧を使う 3 つ）が、同じ知識の文を送る
- 積算の決まりは計算の正本（calculation_constants）から作る
- 描き方の知識の一覧の全部の番号が、送るか・送らない理由があるかのどちらか
- 中身を変えたら版を上げる（指紋の固定）
- 取込が、実際に送った版を部材の読取の記録に残す（代役の読取では None）
- 見張りの学びのうち読めば済む物（W5 の (7)）が、全部の読取（伏図の 6 つ・図ごとの読み）に届き、元の見張りが残っている
"""
from importlib import import_module
from copy import deepcopy
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.services import calculation_constants as cc
from src.services.ai_vision_service import AIVisionService
from src.services.drawing_conventions import CONVENTIONS
from src.services.reading import knowledge

# 中身（指示・決まり・描き方の文）を変えたら VERSION を上げ、ここを新しい指紋に直す
PINNED = {
    "reading-knowledge-1": "782c18f6468ed6ee3faa57dfe8f5f9103e1cec3271af8288e5844c9b8c418bc0",
    "reading-knowledge-2": "80f20198167396fbda0360725c2dd968f31273c56b59e5436656950bc8c58b10",
}


class _Recorder:
    """提供元の代役。送った指示だけを記録し、空の成功を返す（AI を呼ばない）。"""

    def __init__(self):
        self.system_prompts: list[str] = []

    async def analyze_with_prompt(self, **request):
        self.system_prompts.append(request["system_prompt"])
        return {"success": True, "members": [], "model_used": "recorder"}


def _service():
    service = AIVisionService(api_key=None)
    recorder = _Recorder()
    service.gemini = recorder
    return service, recorder


@pytest.mark.asyncio
async def test_all_plan_readers_send_the_same_knowledge():
    service, recorder = _service()
    assert service.reading_knowledge is None
    image = b"synthetic"
    await service.extract_anchor_layout(image, uuid4())                       # 1 枚の画像で読む
    await service.extract_anchor_context(image, uuid4())                      # 分割読取の全体
    await service.extract_anchor_tile(image, {}, {"tile_id": "t0"}, uuid4())  # 分割読取の部分
    await service.read_plan_layout(image)                                     # 符号の一覧を使う読取
    await service.read_plan_labels(image, [{"i": 0, "s": "G1", "x": .5, "y": .5}])
    await service.read_plan_regions(image, [{"i": 0, "x0": 0, "y0": 0, "x1": 1, "y1": 1}])
    block = knowledge.prompt_block()
    assert len(recorder.system_prompts) == 6
    for prompt in recorder.system_prompts:
        assert prompt.endswith(block)  # 個々の指示が先・知識は末尾（食い違う時は個々の指示に従う）
        assert prompt.count(f"版 {knowledge.VERSION}") == 1
    assert service.reading_knowledge == knowledge.stamp()


@pytest.mark.asyncio
async def test_page_classification_and_schedule_reading_do_not_carry_plan_knowledge():
    service, recorder = _service()
    await service.classify_page(b"synthetic")
    await service.extract_member_schedule(b"synthetic")
    assert recorder.system_prompts and all(
        knowledge.VERSION not in prompt for prompt in recorder.system_prompts)
    assert service.reading_knowledge is None


def test_formwork_rules_come_from_the_calculation_constants():
    rules = knowledge.COMMON_KNOWLEDGE["formwork_rules"]
    assert rules["order"] == [
        "footing", "foundation_beam", "column", "girder", "secondary_beam", "slab", "wall"]
    assert rules["order_tail"] == ["stair", "other"]
    codes = {"footing": "FND", "foundation_beam": "FGB", "column": "COL", "girder": "GIR",
             "secondary_beam": "BEM", "slab": "SLB", "wall": "WAL"}
    priorities = [cc.PRIORITY_MAP[codes[name]] for name in rules["order"]]
    assert priorities == sorted(priorities) and max(priorities) < cc.PRIORITY_MAP["STR"] < cc.PRIORITY_MAP["PAR"]
    assert {tuple(pair) for pair in rules["always_deduct"]} == {
        ("beam", "slab"), ("foundation_beam", "base_slab"),
        ("same_width_column", "beam"), ("wall_in_wall_structure", "slab")}
    assert rules["other_contact_threshold_m2"] == cc.CONNECTION_THRESHOLD == 1.0
    assert rules["opening_threshold_m2"] == cc.SMALL_OPENING_THRESHOLD == 0.5
    block = knowledge.prompt_block()
    # 境界は読取で値を省く理由にしない（開口は大きさに関係なく答える）
    assert "大きさに関係なく答えてください" in block
    assert "基礎・基礎梁・柱・大梁・小梁・床板・壁・階段・その他" in block


def test_every_drawing_convention_is_sent_or_has_a_reason():
    numbers = {item.number for item in CONVENTIONS}
    sent, skipped = set(knowledge.CONVENTION_TEXTS), set(knowledge.NOT_SENT)
    assert not sent & skipped
    assert sent | skipped == numbers, sorted(numbers - sent - skipped)
    assert all(text.strip() for text in knowledge.CONVENTION_TEXTS.values())
    assert all(reason.strip() for reason in knowledge.NOT_SENT.values())
    # 一覧の文（ソフトの扱いの記録・照合の経緯が混ざる）をそのまま送らない
    titles = {item.number: item.title for item in CONVENTIONS}
    assert all(knowledge.CONVENTION_TEXTS[n] != titles[n] for n in sent)
    sent_items = knowledge.COMMON_KNOWLEDGE["drawing_conventions"]
    assert [item["number"] for item in sent_items] == sorted(sent)
    block = knowledge.prompt_block()
    assert all(f"[{n}] " in block for n in sent) and not any(f"[{n}] " in block for n in skipped)


def test_knowledge_changes_require_a_new_version():
    assert knowledge.fingerprint() == PINNED.get(knowledge.VERSION), (
        f"読取の知識の中身が変わった。VERSION を上げ、PINNED に {knowledge.fingerprint()} を足す")
    assert knowledge.stamp() == {"version": knowledge.VERSION, "sha256": knowledge.fingerprint()}


@pytest.mark.asyncio
@pytest.mark.parametrize("use_mock", [False, True])
async def test_import_records_the_knowledge_actually_sent(
        async_db_session, test_organization, test_user, monkeypatch, use_mock):
    from src.db.models import Floor, Member, Project
    from src.services.anthropic_service import AnthropicService
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.gemini_service import GeminiService
    from src.services.import_pipeline_service import ImportPipelineService

    project = Project(id=uuid4(), organization_id=test_organization.id,
                      name="Synthetic reading knowledge", created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.)
    async_db_session.add_all([project, floor])
    await async_db_session.commit()
    extraction = AIVisionService(api_key=None).mock_extraction()
    sent: list[str] = []

    async def provider(self, **request):
        sent.append(request["system_prompt"])
        return {**deepcopy(extraction), "success": True, "model_used": "recorder"}

    monkeypatch.setattr(AnthropicService, "analyze_with_prompt", provider)
    monkeypatch.setattr(GeminiService, "analyze_with_prompt", provider)
    monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(
        lambda *args, **kwargs: (b"synthetic-png", "image/png", {
            "source": "jww", "use_tiled_extraction": False, "page_count": 1})))
    monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence", staticmethod(lambda *args: []))
    monkeypatch.setattr("src.services.ai_spend.bind_spend", lambda *args: None)
    result = await ImportPipelineService.run_import_pipeline(
        db=async_db_session, project_id=project.id, floor_id=floor.id, image_data=b"synthetic-original",
        use_mock=use_mock, mode="append", run_calculation=False, page=1)
    assert result["status"] == "SUCCESS"
    rows = (await async_db_session.execute(select(Member).where(Member.floor_id == floor.id))).scalars().all()
    assert rows
    records = [row.ai_extracted["reading_observation"]["knowledge"] for row in rows]
    if use_mock:
        assert not sent and records == [None] * len(rows)
    else:
        assert len(sent) == 1 and sent[0].endswith(knowledge.prompt_block())
        assert records == [knowledge.stamp()] * len(rows)


# W5 の (7): 学びの名前 → 読取の指示に要る言葉（受け入れ試験 test_w5_reading_acceptance の (7) と同じ組）
LESSON_CONCEPTS = {
    "embedded_sections": ("断面", "腰壁", "立上り"),
    "beam_depth_sum": ("せい", "和"),
    "footing_dimensions": ("独立基礎", "縦", "横"),
    "foundation_columns": ("鉄骨", "基礎柱"),
}


def test_watch_lessons_name_the_reading_and_keep_their_watch():
    lessons = knowledge.COMMON_KNOWLEDGE["watch_lessons"]
    assert set(lessons) == set(LESSON_CONCEPTS) == set(knowledge.WATCH_LESSON_SOURCES)
    for key, concepts in LESSON_CONCEPTS.items():
        assert all(concept in lessons[key] for concept in concepts), key
    for key, source in knowledge.WATCH_LESSON_SOURCES.items():
        # 見張りは確かめとして残す（消すと学びの元が無くなる）・描き方の知識も同じ物を送る
        watch = import_module(f"src.services.watches.{source['watch']}")
        assert watch.KIND == source["watch"], key
        assert source["convention"] in knowledge.CONVENTION_TEXTS, key
    block = knowledge.prompt_block()
    assert all(text in block for text in lessons.values())
    # 図面の具体の値（寸法の例は一般の例だけ）・顧客の符号に合わせた閾値を持たない
    assert block.count("読み落としやすい所") == 1


@pytest.mark.asyncio
async def test_watch_lessons_reach_every_plan_reader():
    service, recorder = _service()
    image = b"synthetic"
    await service.extract_anchor_layout(image, uuid4())
    await service.extract_anchor_tile(image, {}, {"tile_id": "t0"}, uuid4())
    await service.read_plan_labels(image, [{"i": 0, "s": "G1", "x": .5, "y": .5}])
    assert len(recorder.system_prompts) == 3
    for prompt in recorder.system_prompts:
        assert all(text in prompt for text in knowledge.WATCH_LESSONS.values())


@pytest.mark.asyncio
async def test_watch_lessons_reach_the_figure_reader():
    from src.services.reading.figure_reading import SectionReader

    calls = []

    class _Provider:
        async def analyze_with_prompt(self, **request):
            calls.append(request)
            return {"success": True, "shapes": []}

    reader = SectionReader(_Provider())
    await reader(image=b"synthetic", stage="enumerate", figure_kind="section", grid="X1",
                 knowledge=knowledge.COMMON_KNOWLEDGE, knowledge_version=knowledge.VERSION)
    assert calls and all(text in calls[0]["system_prompt"] for text in knowledge.WATCH_LESSONS.values())
