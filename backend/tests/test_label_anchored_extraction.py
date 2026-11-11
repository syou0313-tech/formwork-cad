"""符号の一覧を使う伏図の読取（2026-11-11）の試験。AI は呼ばない（代役が決まった答えを返す）。

固定すること:
- 符号の候補は PDF の文字から決まる（符号表の符号・符号の形の 1 語。鉄骨は候補にしない）
- 通り芯の実寸は、図面の寸法の文字から決まる（合う文字が無い間隔は縮尺から計算し、その印を残す）
- AI の答え（両端の画像上の位置）は通り芯へ寄せ、長さと位置は通り芯から出す。種類は符号表で決める
- 一覧は分けて聞く。途中で切れた組は半分にしてもう一度だけ聞く。失敗は頁の失敗にする（部分的に入れない）
- 取込の本体は、符号が多い頁だけこの読み方を選び、結果は従来と同じ検査・保存・引き当てを通る
"""
from io import BytesIO
from uuid import uuid4

import pytest
from PIL import Image
from sqlalchemy import select

from src.config import settings
from src.db.models import Floor, Member, Project
from src.services.ai_vision_service import AIVisionService
from src.services.drawing_preprocess_service import DrawingPreprocessService
from src.services.import_pipeline_service import ImportPipelineService
from src.services.label_anchored_extraction_service import (
    GridLine, LabelAnchoredExtractionService, schedule_types_by_symbol,
)
from src.services.member_schedule_service import MemberScheduleService

WIDTH, HEIGHT = 1000, 800
MM_PER_PIXEL = 42.0                      # 8,400mm が 200 画素
Y1_PX, Y2_PX = 600.0, 600.0 - 6000 / MM_PER_PIXEL   # 下の通り芯と、6,000mm 上の通り芯


def word(text, x_px, y_px, w_px=30, h_px=10):
    return {"text": text, "bbox_2d": [(x_px - w_px / 2) / WIDTH, (y_px - h_px / 2) / HEIGHT,
                                      (x_px + w_px / 2) / WIDTH, (y_px + h_px / 2) / HEIGHT]}


def plan_words():
    """通り芯 X1〜X3（8,400 ずつ）・Y1〜Y2（6,000）の小さな伏図の文字"""
    return [
        word("X1", 100, 700), word("X2", 300, 700), word("X3", 500, 700),
        word("Y1", 40, Y1_PX), word("Y2", 40, Y2_PX),
        word("8,400", 200, 660), word("8,400", 400, 660), word("16,800", 300, 680),
        word("6,000", 60, (Y1_PX + Y2_PX) / 2),
        word("G1", 200, Y1_PX - 8), word("b1", 400, 528), word("【S1】", 200, 540),
        word("sb1", 420, 590), word("Z9", 900, 100),
        word("特記なき限り、スラブはS1とする。", 800, 760, w_px=200),
        word("2階伏図", 500, 780),
    ]


class Row:
    def __init__(self, symbol, member_type):
        self.symbol, self.member_type = symbol, member_type


SCHEDULE = [Row("G1", "GIR"), Row("B1", "BEM"), Row("S1", "SLB"), Row("SB1", "STL")]


class FakeAI:
    """決まった答えを返す AI の代役。呼ばれた回数と渡された番号を残す"""

    def __init__(self, layout=None, truncate_over=None, fail_labels=None):
        self.layout_calls = 0
        self.label_calls: list[list[int]] = []
        self.layout = layout
        self.truncate_over = truncate_over
        self.fail_labels = fail_labels

    async def read_plan_layout(self, image_data, mime_type="image/png"):
        self.layout_calls += 1
        if self.layout is not None:
            return self.layout
        return {"success": True, "model_used": "fake-model",
                # 通り芯の線は、AI の答えが数画素ずれていても、同じ記号の文字の位置で置き換わる
                "grid_x": [{"label": "X1", "px": 0.101}, {"label": "X2", "px": 0.299}, {"label": "X3", "px": 0.5}],
                "grid_y": [{"label": "Y1", "py": (Y1_PX + 6) / HEIGHT}, {"label": "Y2", "py": (Y2_PX + 6) / HEIGHT}],
                "columns": [{"x": "X1", "y": "Y1"}, {"x": "X3", "y": "Y1"}, {"x": "X1", "y": "Y2"},
                            {"x": "X9", "y": "Y1"}]}   # 無い通り芯の柱は捨てる

    async def read_plan_labels(self, image_data, labels, mime_type="image/png"):
        indexes = [label["i"] for label in labels]
        self.label_calls.append(indexes)
        if self.fail_labels:
            return {"success": False, "error_code": self.fail_labels, "error": "失敗"}
        if self.truncate_over is not None and len(labels) > self.truncate_over:
            return {"success": False, "error_code": "E_AI_TRUNCATED", "error": "切れた"}
        answers = {
            "G1": {"t": "BEM", "d": "X", "a": [0.103, (Y1_PX + 3) / HEIGHT], "b": [0.297, (Y1_PX - 2) / HEIGHT]},
            "b1": {"t": "BEM", "d": "X", "a": [0.3, 0.66], "b": [0.5, 0.66]},
            "【S1】": {"t": "SLB", "d": None, "a": [0.1, Y2_PX / HEIGHT], "b": [0.3, Y1_PX / HEIGHT]},
            "Z9": {"t": "NOT", "d": None, "a": None, "b": None},
        }
        return {"success": True, "members": [{"i": label["i"], **answers.get(label["s"], {"t": "UNK"})}
                                              for label in labels]}


def png():
    buffer = BytesIO()
    Image.new("RGB", (WIDTH, HEIGHT), "white").save(buffer, format="PNG")
    return buffer.getvalue()


class TestCandidateLabels:
    def test_symbols_come_from_the_text_layer_and_steel_is_skipped(self):
        labels, stats = LabelAnchoredExtractionService.candidate_labels(
            plan_words(), schedule_types_by_symbol(SCHEDULE))
        assert [label.text for label in labels] == [
            "Z9", "Y2", "b1", "【S1】", "G1", "Y1", "X1", "X2", "X3"], "上から下・左から右の順"
        by_text = {label.text: label for label in labels}
        assert by_text["【S1】"].symbol == "S1" and by_text["【S1】"].schedule_type == "SLB"
        assert by_text["G1"].schedule_type == "GIR" and by_text["b1"].schedule_type == "BEM"
        assert by_text["Z9"].schedule_type is None, "符号表に無くても、符号の形なら候補にする"
        # 通り芯の記号（X1・Y1）も符号の形なので、この段階では候補に入る。通り芯を読んだ後に外す
        assert stats == {"labels": 9, "in_schedule": 3, "steel_skipped": 1, "steel_symbols": ["sb1"]}
        assert [label.index for label in labels] == list(range(9))

    def test_grid_labels_dimensions_and_sentences_are_not_candidates(self):
        labels, _ = LabelAnchoredExtractionService.candidate_labels(plan_words(), {})
        texts = {label.text for label in labels}
        assert "8,400" not in texts and "2階伏図" not in texts
        assert not any("特記" in text for text in texts)
        # 通り芯の記号は符号の形をしている。通り芯を読んだ後に一覧から外す（TestExtract）
        assert {"X1", "Y1"} <= texts

    def test_vertical_text_is_marked(self):
        labels, _ = LabelAnchoredExtractionService.candidate_labels(
            [word("PG1", 100, 300, w_px=10, h_px=30), word("B1", 300, 300)], {})
        assert {label.text: label.vertical for label in labels} == {"PG1": True, "B1": False}

    def test_threshold_decides_which_reading_is_used(self, monkeypatch):
        labels, _ = LabelAnchoredExtractionService.candidate_labels(plan_words(), {})
        monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", len(labels))
        assert LabelAnchoredExtractionService.applicable(labels)
        monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", len(labels) + 1)
        assert not LabelAnchoredExtractionService.applicable(labels)
        monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", 1)
        monkeypatch.setattr(settings, "LABEL_READING_ENABLED", False)
        assert not LabelAnchoredExtractionService.applicable(labels)


class TestGridLines:
    X = [("X1", 100.0), ("X2", 300.0), ("X3", 500.0)]
    Y = [("Y2", Y2_PX), ("Y1", Y1_PX)]

    def test_positions_follow_the_dimension_text(self):
        x_lines, y_lines, info = LabelAnchoredExtractionService.grid_lines(
            self.X, self.Y, plan_words(), (WIDTH, HEIGHT))
        assert [(line.label, line.position) for line in x_lines] == [("X1", 0.0), ("X2", 8.4), ("X3", 16.8)]
        assert [(line.label, line.position) for line in y_lines] == [("Y1", 0.0), ("Y2", 6.0)], "下端が 0"
        assert all(line.measured for line in x_lines + y_lines)
        assert info["mm_per_pixel"] == pytest.approx(MM_PER_PIXEL, rel=0.01)
        assert info == {**info, "supporting_spans": 3, "spans": 3, "estimated_spans": 0}

    def test_line_position_error_does_not_change_the_dimension(self):
        # 通り芯の位置が数画素ずれていても、間隔は図面の文字（8,400）のまま
        x_lines, _, _ = LabelAnchoredExtractionService.grid_lines(
            [("X1", 102.0), ("X2", 298.0), ("X3", 503.0)], self.Y, plan_words(), (WIDTH, HEIGHT))
        assert [line.position for line in x_lines] == [0.0, 8.4, 16.8]

    def test_span_without_dimension_text_is_estimated_and_flagged(self):
        words = [w for w in plan_words() if not (w["text"] == "8,400" and w["bbox_2d"][0] > 0.35)]
        x_lines, _, info = LabelAnchoredExtractionService.grid_lines(self.X, self.Y, words, (WIDTH, HEIGHT))
        assert x_lines[2] == GridLine(label="X3", pixel=500.0, position=16.8, measured=False)
        assert info["estimated_spans"] == 1

    def test_no_consistent_scale_means_this_reading_is_not_used(self):
        words = [w for w in plan_words() if "," not in w["text"]]
        assert LabelAnchoredExtractionService.grid_lines(self.X, self.Y, words, (WIDTH, HEIGHT)) is None


async def _extract(ai, labels_per_request=150, words=None):
    words = words or plan_words()
    labels, stats = LabelAnchoredExtractionService.candidate_labels(words, schedule_types_by_symbol(SCHEDULE))
    service = LabelAnchoredExtractionService(labels_per_request=labels_per_request, concurrency=2)
    return await service.extract(png(), (WIDTH, HEIGHT), words, labels, stats, ai, uuid4())


class TestExtract:
    async def test_members_are_snapped_to_the_grid_and_typed_by_the_schedule(self):
        ai = FakeAI()
        result = await _extract(ai)
        assert result["success"] is True and result["page_type"] == "FLOOR_PLAN"
        dims = result["building_dimensions"]
        assert (dims["width"], dims["depth"]) == (16.8, 6.0)
        assert dims["grid_spacings_x"] == [8.4, 8.4] and dims["grid_spacings_y"] == [6.0]
        assert dims["grid_labels_x"] == [{"label": "X1", "position": 0.0}, {"label": "X2", "position": 8.4},
                                         {"label": "X3", "position": 16.8}]
        members = {m["name"]: m for m in result["members"] if m["type"] != "COL"}
        columns = [m for m in result["members"] if m["type"] == "COL"]

        # 柱: 無い通り芯の柱は捨てる。南側の一番右がアンカー
        assert [(c["grid_x"], c["grid_y"], c["is_anchor"]) for c in columns] == [
            ("X1", "Y1", False), ("X3", "Y1", True), ("X1", "Y2", False)]
        assert [(c["relative_x"], c["relative_y"]) for c in columns] == [(-16.8, 0.0), (0.0, 0.0), (-16.8, 6.0)]

        # 大梁: AI は小梁と答えたが、符号表（大梁リスト）の種類にする。両端は通り芯へ寄せる
        girder = members["G1"]
        assert girder["type"] == "GIR" and girder["direction"] == "X"
        assert (girder["from_grid"], girder["to_grid"], girder["grid_y"]) == ("X1", "X2", "Y1")
        assert (girder["relative_x"], girder["relative_y"]) == (-12.6, 0.0)
        assert "length_m" not in girder and girder["width"] is None, "断面は符号表の引き当てで入る"
        assert girder["input_evidence"]["source_text"] == "G1"

        # 小梁: 通り芯の間にある。長さは通り芯から、直交する向きの位置は図面上の位置から
        beam = members["b1"]
        assert beam["type"] == "BEM" and (beam["from_grid"], beam["to_grid"]) == ("X2", "X3")
        assert "grid_y" not in beam
        assert beam["relative_x"] == -4.2 and beam["relative_y"] == pytest.approx(3.024, abs=0.01)

        # 床板: 範囲の実寸。括弧つきの符号は括弧を外した名前にし、図面の文字は根拠に残す
        slab = members["S1"]
        assert slab["type"] == "SLB" and (slab["width"], slab["depth"]) == (8.4, 6.0)
        assert (slab["relative_x"], slab["relative_y"]) == (-12.6, 3.0)
        assert slab["input_evidence"]["source_text"] == "【S1】"

        reading = result["label_reading"]
        assert reading == {**reading, "labels": 4, "grid_labels_dropped": 5, "answered": 4, "members": 3,
                           "columns": 3, "not_member": 1, "unplaced": 0, "steel_skipped": 1,
                           "steel_symbols": ["sb1"], "symbols_not_in_schedule": [], "estimated_spans": 0,
                           "requests": 2}
        assert [m["pickup_order"] for m in result["members"]] == list(range(1, 7))
        # 通り芯の記号（番号 1・5〜8）は聞かない
        assert ai.layout_calls == 1 and ai.label_calls == [[0, 2, 3, 4]]

    async def test_long_lists_are_asked_in_parts(self):
        ai = FakeAI()
        result = await _extract(ai, labels_per_request=10)
        assert result["success"] and len(ai.label_calls) == 1
        many = plan_words() + [word(f"b{i}", 150 + (i % 8) * 40, 300 + (i // 8) * 12) for i in range(2, 40)]
        ai = FakeAI()
        result = await _extract(ai, labels_per_request=10, words=many)
        asked = [i for call in ai.label_calls for i in call]
        assert [len(call) for call in ai.label_calls] == [10, 10, 10, 10, 2], "42 個を 10 個ずつ"
        assert len(set(asked)) == 42, "もれなく 1 回ずつ"
        assert result["label_reading"]["unplaced"] == 38, "答えが『読めない』の符号は部材にせず、件数に残す"

    async def test_truncated_part_is_split_once_then_fails_the_page(self):
        many = plan_words() + [word(f"b{i}", 150 + (i % 8) * 40, 300 + (i // 8) * 12) for i in range(2, 40)]
        ai = FakeAI(truncate_over=25)
        result = await _extract(ai, labels_per_request=42, words=many)
        assert result["success"] and [len(call) for call in ai.label_calls] == [42, 21, 21]

        ai = FakeAI(truncate_over=5)      # 半分にしても切れる → 頁の失敗（部分的に入れない）
        result = await _extract(ai, labels_per_request=42, words=many)
        assert result["success"] is False and result["error_code"] == "E_AI_TRUNCATED"
        assert result["members"] == []

    @pytest.mark.parametrize("layout, code", [
        ({"success": False, "error_code": "E_AI_RATE_LIMIT", "error": "混雑"}, "E_AI_RATE_LIMIT"),
        ({"success": True, "grid_x": [{"label": "X1", "px": 0.1}], "grid_y": [], "columns": []}, "E_GRID_NONE"),
        ({"success": True, "grid_x": [{"label": "X1", "px": 0.1}, {"label": "X2", "px": 0.3}],
          "grid_y": [{"label": "Y1", "py": 0.75}, {"label": "Y2", "py": 0.57}], "columns": []},
         "E_LABEL_READING_NO_COLUMNS"),
    ])
    async def test_layout_problems_fail_the_page_with_a_reason(self, layout, code):
        result = await _extract(FakeAI(layout=layout))
        assert result["success"] is False and result["error_code"] == code and result["error"]

    async def test_label_reading_failure_fails_the_page(self):
        result = await _extract(FakeAI(fail_labels="E_AI_PARSE"))
        assert result["success"] is False and result["error_code"] == "E_AI_PARSE"

    async def test_scale_that_cannot_be_determined_fails_the_page(self):
        words = [w for w in plan_words() if "," not in w["text"]]
        result = await _extract(FakeAI(), words=words)
        assert result["success"] is False and result["error_code"] == "E_LABEL_READING_SCALE"


class TestPipelineUsesLabelReading:
    """取込の本体（検査 → 保存 → 符号表の引き当て）まで、実際の DB で通す"""

    async def _project(self, db, org, user):
        project = Project(id=uuid4(), organization_id=org.id, name="符号の一覧の読取", created_by=user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=5.0)
        upper = Floor(id=uuid4(), project_id=project.id, name="3F", elevation=9.5)
        db.add_all([project, floor, upper])
        await db.commit()
        await MemberScheduleService.save_extracted(db, project.id, [
            {"symbol": "G1", "list_title": "大梁リスト", "member_type": "GIR", "material": "RC", "floor": "2F",
             "width_mm": 650, "depth_mm": 1000},
            {"symbol": "b1", "list_title": "小梁リスト", "member_type": "BEM", "material": "RC",
             "width_mm": 350, "depth_mm": 700},
            {"symbol": "S1", "list_title": "スラブリスト", "member_type": "SLB", "material": "RC", "width_mm": 150},
            {"symbol": "sb1", "list_title": "鉄骨部材リスト", "member_type": "BEM", "material": "S"},
        ], source_page=58)
        return project.id, floor.id

    def _patch(self, monkeypatch, ai, min_labels):
        monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", min_labels)
        monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(
            lambda *args, **kwargs: (png(), "image/png", {"source": "pdf", "page": 39, "page_count": 71})))
        monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence",
                            staticmethod(lambda *args: plan_words()))
        monkeypatch.setattr(AIVisionService, "read_plan_layout", lambda self, image, mime_type="image/png": ai.read_plan_layout(image))
        monkeypatch.setattr(AIVisionService, "read_plan_labels",
                            lambda self, image, labels, mime_type="image/png": ai.read_plan_labels(image, labels))

    async def test_dense_page_goes_through_gate_registration_and_schedule(
            self, async_db_session, test_organization, test_user, monkeypatch):
        pid, fid = await self._project(async_db_session, test_organization, test_user)
        ai = FakeAI()
        self._patch(monkeypatch, ai, min_labels=3)

        async def legacy(*args, **kwargs):
            raise AssertionError("符号が多い頁で、従来の読取（全部材を 1 回で）を呼んではいけない")
        monkeypatch.setattr(AIVisionService, "extract_anchor_layout", legacy)

        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=pid, floor_id=fid, image_data=b"%PDF-synthetic",
            use_mock=False, mode="replace", run_calculation=False, page=39)
        assert result["status"] == "SUCCESS", result
        assert result["label_reading"]["members"] == 3 and result["schedule_matched"] == 3
        codes = {w["code"] for w in result["warnings"]}
        assert {"W_LABEL_READING_COLUMN_NAMES", "W_STEEL_MEMBERS_SKIPPED"} <= codes
        assert "W_NO_COLUMNS" not in codes and "W_SCHEDULE_TYPE_MISMATCH" not in codes

        rows = (await async_db_session.execute(select(Member).where(Member.floor_id == fid))).scalars().all()
        by_name = {m.name: m for m in rows if m.type != "COL"}
        assert sorted(by_name) == ["G1", "S1", "b1"] and sum(m.type == "COL" for m in rows) == 3
        girder, beam, slab = by_name["G1"], by_name["b1"], by_name["S1"]
        # 大梁: スパンは通り芯から 8.4m、断面は符号表の 2F の行（650×1,000）
        assert (girder.type, girder.width, girder.depth, girder.height) == ("GIR", 8.4, 0.65, 1.0)
        assert (girder.relative_x, girder.relative_y) == (-12.6, 0.0)
        assert (beam.type, beam.width, beam.depth, beam.height) == ("BEM", 8.4, 0.35, 0.7)
        assert beam.relative_x == -4.2 and beam.relative_y == pytest.approx(3.024, abs=0.01)
        assert (slab.type, slab.width, slab.depth, slab.height) == ("SLB", 8.4, 6.0, 0.15)
        anchor = next(m for m in rows if m.is_anchor)
        assert anchor.type == "COL" and (anchor.relative_x, anchor.relative_y) == (0.0, 0.0)
        assert all(not m.is_confirmed for m in rows), "読んだだけでは確認済みにしない"
        observation = girder.ai_extracted["reading_observation"]
        assert observation["source"]["mode"] == "label" and observation["source"]["page"] == 39
        assert observation["fields"]["relative_x"]["origin"] == "derived"

    async def test_sparse_page_keeps_the_previous_reading(
            self, async_db_session, test_organization, test_user, monkeypatch):
        pid, fid = await self._project(async_db_session, test_organization, test_user)
        ai = FakeAI()
        self._patch(monkeypatch, ai, min_labels=90)
        called = []

        async def legacy(self, image_data, project_id, mime_type="image/png", pdf_text_evidence=None):
            called.append(len(pdf_text_evidence or []))
            return AIVisionService(api_key=None).mock_extraction()
        monkeypatch.setattr(AIVisionService, "extract_anchor_layout", legacy)

        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=pid, floor_id=fid, image_data=b"%PDF-synthetic",
            use_mock=False, mode="replace", run_calculation=False, page=39)
        assert result["status"] == "SUCCESS" and "label_reading" not in result
        assert called == [len(plan_words())] and ai.layout_calls == 0 and ai.label_calls == []
