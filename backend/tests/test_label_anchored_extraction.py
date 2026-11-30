"""符号の一覧を使う伏図の読取（2026-11-11）の試験。AI は呼ばない（代役が決まった答えを返す）。

固定すること:
- 符号の候補は PDF の文字から決まる（符号表の符号・符号の形の 1 語。鉄骨は候補にしない）
- 通り芯の実寸は、図面の寸法の文字から決まる（合う文字が無い間隔は縮尺から計算し、その印を残す）
- AI の答え（両端の画像上の位置）は通り芯へ寄せ、長さと位置は通り芯から出す。種類は符号表で決める
- 一覧は分けて聞く。途中で切れた組は半分にしてもう一度だけ聞く。失敗は頁の失敗にする（部分的に入れない）
- 取込の本体は、符号が多い頁だけこの読み方を選び、結果は従来と同じ検査・保存・引き当てを通る
"""
import re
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
        word("3.大梁および小梁天端は、2FL-10とする。", 800, 730, w_px=240),
        word("2階伏図", 500, 780),
    ]


def no_grid_label_words():
    """plan_words から通り芯の記号の文字（X1〜X3・Y1〜Y2）を除いた文字（記号が文字として入っていない図面）"""
    return [w for w in plan_words() if not re.match(r"^[XY]\d", w["text"])]


class Row:
    def __init__(self, symbol, member_type):
        self.symbol, self.member_type = symbol, member_type


SCHEDULE = [Row("G1", "GIR"), Row("B1", "BEM"), Row("S1", "SLB"), Row("SB1", "STL")]


class FakeAI:
    """決まった答えを返す AI の代役。呼ばれた回数と渡された番号を残す

    answers / recheck_answers: 符号の文字 → 答え（1 回目／読み直しの時だけ差し替える）
    """

    def __init__(self, layout=None, truncate_over=None, fail_labels=None, answers=None, recheck_answers=None,
                 fail_recheck=None, regions=None):
        self.layout_calls = 0
        self.label_calls: list[list[int]] = []
        self.recheck_calls: list[list[int]] = []
        self.layout = layout
        self.truncate_over = truncate_over
        self.fail_labels = fail_labels
        self.fail_recheck = fail_recheck
        self.answers = answers or {}
        self.recheck_answers = recheck_answers or {}
        # 区画の床の有無と符号の無い壁の答え。{"kinds": {区画の番号: 種類}, "walls": [...]}。"fail" なら失敗を返す
        self.regions = regions
        self.region_calls: list[list[dict]] = []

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

    async def read_plan_labels(self, image_data, labels, mime_type="image/png", recheck=False):
        indexes = [label["i"] for label in labels]
        (self.recheck_calls if recheck else self.label_calls).append(indexes)
        if recheck and self.fail_recheck:
            return {"success": False, "error_code": self.fail_recheck, "error": "失敗"}
        if self.fail_labels:
            return {"success": False, "error_code": self.fail_labels, "error": "失敗"}
        if self.truncate_over is not None and len(labels) > self.truncate_over:
            return {"success": False, "error_code": "E_AI_TRUNCATED", "error": "切れた"}
        answers = {
            "G1": {"t": "BEM", "d": "X", "a": [0.103, (Y1_PX + 3) / HEIGHT], "b": [0.297, (Y1_PX - 2) / HEIGHT]},
            "b1": {"t": "BEM", "d": "X", "a": [0.3, 0.66], "b": [0.5, 0.66]},
            "【S1】": {"t": "SLB", "d": None, "a": [0.1, Y2_PX / HEIGHT], "b": [0.3, Y1_PX / HEIGHT]},
            "Z9": {"t": "NOT", "d": None, "a": None, "b": None},
            **self.answers, **(self.recheck_answers if recheck else {}),
        }
        return {"success": True, "members": [{"i": label["i"], **answers.get(label["s"], {"t": "UNK"})}
                                              for label in labels]}


class RegionAI(FakeAI):
    """区画の床の有無と符号の無い壁も答える代役（FakeAI は答えない＝その読取を使わない時の動き）"""

    async def read_plan_regions(self, image_data, bays, mime_type="image/png"):
        self.region_calls.append(bays)
        if self.regions == "fail":
            return {"success": False, "error_code": "E_AI_RATE_LIMIT", "error": "混雑"}
        regions = self.regions or {}
        kinds = regions.get("kinds") or {}
        return {"success": True, "bays": [{"i": bay["i"], "k": kinds.get(bay["i"], "SLB")} for bay in bays],
                "walls": regions.get("walls") or []}


# 高さの基準を既定値で入れた部材に残る印（読取確認が「高さの基準は既定値です」と表示する）
COLUMN_NOTE = WALL_NOTE_TEXT = SLAB_NOTE = BEAM_NOTE = "level.assumed"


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

    def test_symbol_with_a_top_value_is_a_candidate_and_keeps_the_number(self):
        """「B1(-100)」（符号の後ろの丸括弧の数＝梁の天端・描き方の知識 39）は、符号 B1 の候補にし、数を文字に残す。
        2026-11-20 まで符号の形に合わず、件数も残さず捨てていた（岐阜の 39〜42 頁の 41 語・反省 28）"""
        words = [word("G1(-100)", 200, 300, w_px=60), word("b1(−50)", 400, 300, w_px=60), word("sb1(-750)", 600, 300, w_px=60),
                 word("(-100)", 700, 300)]
        labels, stats = LabelAnchoredExtractionService.candidate_labels(words, schedule_types_by_symbol(SCHEDULE))
        assert [(label.text, label.symbol, label.schedule_type) for label in labels] == [
            ("G1(-100)", "G1", "GIR"), ("b1(-50)", "b1", "BEM")]
        assert stats["steel_skipped"] == 1 and stats["steel_symbols"] == ["sb1"], "鉄骨は数が付いていても対象外"
        assert stats["top_values"] == 2

    def test_odd_symbol_forms_with_a_schedule_symbol_are_recorded_with_a_reason(self):
        """符号の表の符号を含むのに形に合わない語（「2G1」「G1・G2」など）は、候補にせず、理由ごとの件数と語を記録に返す。
        符号の表に無い語（通り芯の範囲「X1〜X3」）・鉄骨だけの語は記録しない（優先表 C0 (1)・黙って捨てない）"""
        words = [word("2G1", 100, 300), word("G1・b1", 200, 300, w_px=60), word("B1'", 300, 300),
                 word("W15〜G1", 400, 300, w_px=60), word("G1B1", 500, 300), word("X1〜X3", 600, 300, w_px=60),
                 word("sb1・sb2", 700, 300, w_px=60), word("≪G1≫", 800, 300), word("b1,", 900, 300)]
        labels, stats = LabelAnchoredExtractionService.candidate_labels(words, schedule_types_by_symbol(SCHEDULE))
        assert [(label.text, label.symbol) for label in labels] == [("≪G1≫", "G1"), ("b1", "b1")], \
            "≪ ≫ と後ろの「,」は符号の形（見張りの数えと同じ部品）"
        assert stats["odd_symbols"] == {
            "count": 5, "by_reason": {"LEADING_NUMBER": 1, "LIST": 1, "PRIME": 1, "RANGE": 1, "COMPOUND": 1},
            "texts": ["2G1", "B1'", "G1B1", "G1・b1", "W15〜G1"]}
        _, plain = LabelAnchoredExtractionService.candidate_labels(plan_words(), schedule_types_by_symbol(SCHEDULE))
        assert "odd_symbols" not in plain, "形に合わない語が無ければ出さない"

    def test_vertical_text_is_marked(self):
        labels, _ = LabelAnchoredExtractionService.candidate_labels(
            [word("PG1", 100, 300, w_px=10, h_px=30), word("B1", 300, 300)], {})
        assert {label.text: label.vertical for label in labels} == {"PG1": True, "B1": False}

    def test_reading_is_chosen_by_the_number_of_schedule_symbols_on_the_page(self, monkeypatch):
        """選ぶのは、符号表にある符号が頁に多い時（断面は符号表から入れる）。符号の形の文字の数では選ばない"""
        labels, stats = LabelAnchoredExtractionService.candidate_labels(plan_words(), schedule_types_by_symbol(SCHEDULE))
        assert stats["in_schedule"] == 3 and len(labels) > 3      # G1・b1・【S1】。ほかは通り芯の記号と Z9
        monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", 3)
        assert LabelAnchoredExtractionService.applicable(labels)
        monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", 4)
        assert not LabelAnchoredExtractionService.applicable(labels)
        monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", 1)
        monkeypatch.setattr(settings, "LABEL_READING_ENABLED", False)
        assert not LabelAnchoredExtractionService.applicable(labels)

    def test_project_without_a_schedule_keeps_the_previous_reading(self, monkeypatch):
        """実測: 66 部材の基礎伏図は、符号の形の文字が 124 個あるが、符号表なしの従来の読取で読めていた"""
        labels, stats = LabelAnchoredExtractionService.candidate_labels(plan_words(), {})
        monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", 1)
        assert len(labels) >= 9 and stats["in_schedule"] == 0
        assert not LabelAnchoredExtractionService.applicable(labels)
        # 従来の読取が出力の上限で切れた頁の読み直しでは、符号表に無い符号も数える
        assert LabelAnchoredExtractionService.applicable(labels, fallback=True)

    def test_symbol_listed_in_two_tables_still_counts_as_a_schedule_symbol(self):
        """同じ符号が 2 つの表にあると種類は決まらないが、符号表にある符号として数える"""
        labels, stats = LabelAnchoredExtractionService.candidate_labels(
            [word("G1", 100, 100)], {"G1": {"GIR", "FGB"}})
        assert (labels[0].schedule_type, labels[0].in_schedule, stats["in_schedule"]) == (None, True, 1)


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


class TestGridLinePositionsComeFromTheText:
    """通り芯の線の位置は、図の端に並ぶ通り芯の記号の文字から決める。AI が答えた位置の数値には頼らない。

    実測（2026-11-11）: 同じ頁を 2 回読むと AI の位置の数値が揺れ、1 本が文字から離れた回は、その通り芯の間隔が
    寸法の文字と合わず 8.4m が 9.97m になった（建物の奥行が 52.4m → 53.97m）。
    """
    SIZE = (WIDTH, HEIGHT)

    @staticmethod
    def refine(raw, words, axis="X"):
        return LabelAnchoredExtractionService._refine_line_pixels(raw, words, axis, (WIDTH, HEIGHT))

    def test_position_is_the_text_position_even_when_the_answer_is_far_off(self):
        raw = [{"label": "X1", "px": 0.13}, {"label": "X2", "px": 0.36}, {"label": "X3", "px": 0.47}]
        assert self.refine(raw, plan_words()) == [("X1", 100.0), ("X2", 300.0), ("X3", 500.0)]
        raw_y = [{"label": "Y1", "py": 0.70}, {"label": "Y2", "py": 0.62}]
        assert self.refine(raw_y, plan_words(), "Y") == [("Y2", pytest.approx(Y2_PX)), ("Y1", Y1_PX)]

    def test_line_the_ai_left_out_is_added_from_the_same_row(self):
        """途中の通り芯（X2a）を AI が答えなくても、通り芯の記号の列にあれば足す。部材の符号・寸法は足さない"""
        words = plan_words() + [word("X2a", 420, 700), word("G9", 560, 700), word("600", 620, 700)]
        raw = [{"label": "X1", "px": 0.1}, {"label": "X2", "px": 0.3}, {"label": "X3", "px": 0.5}]
        assert self.refine(raw, words) == [
            ("X1", 100.0), ("X2", 300.0), ("X2a", pytest.approx(420.0)), ("X3", 500.0)]

    def test_same_label_in_a_small_side_drawing_is_not_used(self):
        """別の小さな図（部分詳細）にも同じ記号がある。記号が並ぶ列の文字だけを使う"""
        words = plan_words() + [word("X2", 310, 120), word("X1", 105, 120)]
        raw = [{"label": "X1", "px": 0.1}, {"label": "X2", "px": 0.31}, {"label": "X3", "px": 0.5}]
        assert self.refine(raw, words) == [("X1", 100.0), ("X2", 300.0), ("X3", 500.0)]

    def test_label_without_text_in_the_row_keeps_the_answer(self):
        raw = [{"label": "X1", "px": 0.1}, {"label": "X2", "px": 0.3}, {"label": "X3", "px": 0.5},
               {"label": "X4", "px": 0.7}]
        assert self.refine(raw, plan_words()) == [("X1", 100.0), ("X2", 300.0), ("X3", 500.0), ("X4", 700.0)]

    def test_drawing_without_grid_label_text_uses_the_answers(self):
        """通り芯の記号が文字として入っていない図面では、AI の位置を使う（近くに同じ記号の文字があればそれで直す）"""
        words = [w for w in plan_words() if w["text"] not in ("X1", "X2", "X3")] + [word("X2", 305, 400)]
        raw = [{"label": "X1", "px": 0.1}, {"label": "X2", "px": 0.3}, {"label": "X3", "px": 0.5}]
        assert self.refine(raw, words) == [("X1", 100.0), ("X2", 305.0), ("X3", 500.0)]

    def test_broken_answers_are_ignored(self):
        raw = [{"label": "X1", "px": 0.1}, {"label": "", "px": 0.2}, {"label": "X2", "px": None},
               {"label": "X3", "px": 1.5}, {"label": "X2", "px": True}, "X9"]
        assert self.refine(raw, plan_words()) == [("X1", 100.0)]
        assert self.refine([], plan_words()) == [] and self.refine(None, plan_words()) == []


class TestGridLineNamesComeFromTheLabelRows:
    """AI が通り芯の名前を図面と違えて答えても、線の名前と位置は図の端に並ぶ記号の文字から決める（T-X1・ER-DRW-47）。

    実測（2026-11-30 第 222 回・イエローハットの基礎伏図）: AI は線の位置を図面どおりに答えたが、名前を違えた
    （縦の線＝図面の Y2〜Y4 を X4〜X6、横の線＝図面の X1〜X7 を Y1・Y3〜Y7）。名前が図面の記号の列に無いので、
    位置は AI の数値のまま・名前は図面と違うまま進み、部材別の照合は通り芯の名前で合わせられなかった。
    """
    STEP = 6000 / MM_PER_PIXEL

    @classmethod
    def rotated_words(cls):
        """X1〜X3 が横の線（記号は左端の列）・Y1〜Y2 が縦の線（記号は下端の行）の図の文字"""
        return [
            word("X1", 40, 600.0), word("X2", 40, 600.0 - cls.STEP), word("X3", 40, 600.0 - 2 * cls.STEP),
            word("Y1", 100, 700), word("Y2", 300, 700),
            word("8,400", 200, 660), word("6,000", 60, 600.0 - cls.STEP / 2),
            word("6,000", 60, 600.0 - 1.5 * cls.STEP),
        ]

    @classmethod
    def misnamed_layout(cls):
        """位置は向きどおり（少し揺れる）・名前は図面に無いか別の向きの記号"""
        return {
            "grid_x": [{"label": "X5", "px": 0.104}, {"label": "X6", "px": 0.297}],
            "grid_y": [{"label": "Y1", "py": (600.0 + 6) / HEIGHT}, {"label": "Y3", "py": (600.0 - cls.STEP - 5) / HEIGHT},
                       {"label": "Y4", "py": (600.0 - 2 * cls.STEP + 4) / HEIGHT}],
            "columns": [{"x": "X5", "y": "Y3"}, {"x": "Y4", "y": "X6"}],
        }

    def test_misnamed_lines_take_the_names_and_positions_of_the_label_rows(self):
        layout, record = LabelAnchoredExtractionService.named_from_drawing(
            self.misnamed_layout(), self.rotated_words(), (WIDTH, HEIGHT))
        assert record["X"]["renamed"] == {"X5": "Y1", "X6": "Y2"}
        assert record["Y"]["renamed"] == {"Y1": "X1", "Y3": "X2", "Y4": "X3"}
        # 柱の交点の答えも、同じ名前の直しを通す（名前の順を問わない）
        assert layout["columns"] == [{"x": "Y1", "y": "X2"}, {"x": "X3", "y": "Y2"}]
        x_pixels, y_pixels, swapped = LabelAnchoredExtractionService.line_pixels(
            layout, self.rotated_words(), (WIDTH, HEIGHT))
        assert swapped is False
        assert x_pixels == [("Y1", 100.0), ("Y2", 300.0)]
        assert y_pixels == [("X3", pytest.approx(600.0 - 2 * self.STEP)), ("X2", pytest.approx(600.0 - self.STEP)),
                            ("X1", 600.0)]
        grid = LabelAnchoredExtractionService.grid_lines(x_pixels, y_pixels, self.rotated_words(), (WIDTH, HEIGHT))
        assert grid is not None and grid[2]["mm_per_pixel"] == pytest.approx(MM_PER_PIXEL, rel=1e-3)

    def test_lines_the_ai_left_out_are_added_from_the_same_row(self):
        words = self.rotated_words() + [word("Y1a", 180, 700)]
        layout, record = LabelAnchoredExtractionService.named_from_drawing(
            self.misnamed_layout(), words, (WIDTH, HEIGHT))
        assert record["X"]["added"] == ["Y1a"]
        assert [item["label"] for item in layout["grid_x"]] == ["Y1", "Y1a", "Y2"]

    def test_answers_with_the_drawing_names_are_not_touched(self):
        layout = {"grid_x": [{"label": "X1", "px": 0.1}, {"label": "X2", "px": 0.3}, {"label": "X3", "px": 0.5}],
                  "grid_y": [{"label": "Y1", "py": 0.75}, {"label": "Y2", "py": 0.57}],
                  "columns": [{"x": "X1", "y": "Y1"}]}
        named, record = LabelAnchoredExtractionService.named_from_drawing(layout, plan_words(), (WIDTH, HEIGHT))
        assert record == {} and named == layout

    def test_answers_by_name_in_the_other_direction_are_left_to_the_swap(self):
        """名前は図面どおりで向きだけ違う答え（ER-DRW-46 の入れ替えで直す）は、名前を直さない"""
        layout = {"grid_x": [{"label": "X1", "px": 0.04}, {"label": "X2", "px": 0.04}, {"label": "X3", "px": 0.04}],
                  "grid_y": [{"label": "Y1", "py": 0.88}, {"label": "Y2", "py": 0.88}]}
        named, record = LabelAnchoredExtractionService.named_from_drawing(
            layout, self.rotated_words(), (WIDTH, HEIGHT))
        assert record == {} and named == layout

    def test_a_row_of_member_symbols_is_not_taken_for_grid_labels(self):
        """通りの上に並ぶ部材の符号（柱・基礎・梁）は、頭の文字がそろわないので通り芯の名前にしない"""
        words = [w for w in self.rotated_words() if not w["text"].startswith("X")] + [
            word("F1", 40, 600.0), word("C2", 40, 600.0 - self.STEP), word("G3", 40, 600.0 - 2 * self.STEP)]
        named, record = LabelAnchoredExtractionService.named_from_drawing(
            self.misnamed_layout(), words, (WIDTH, HEIGHT))
        assert "Y" not in record
        assert [item["label"] for item in named["grid_y"]] == ["Y1", "Y3", "Y4"]

    def test_a_line_with_no_label_text_is_dropped_and_recorded(self):
        """直した向きで、図面の記号の文字に当たらない線は、違う名前のまま残さず記録して外す（黙って捨てない）"""
        layout = self.misnamed_layout()
        layout["grid_y"].append({"label": "Y9", "py": 0.2})
        layout["columns"].append({"x": "X5", "y": "Y9"})
        named, record = LabelAnchoredExtractionService.named_from_drawing(layout, self.rotated_words(), (WIDTH, HEIGHT))
        assert record["Y"]["dropped"] == ["Y9"]
        assert [item["label"] for item in named["grid_y"]] == ["X3", "X2", "X1"]
        assert named["columns"][2] == {"x": "Y1", "y": "", "ai_x": "X5", "ai_y": "Y9"}


async def _extract(ai, labels_per_request=150, words=None, **kwargs):
    words = words or plan_words()
    labels, stats = LabelAnchoredExtractionService.candidate_labels(words, schedule_types_by_symbol(SCHEDULE))
    service = LabelAnchoredExtractionService(labels_per_request=labels_per_request, concurrency=2)
    return await service.extract(png(), (WIDTH, HEIGHT), words, labels, stats, ai, uuid4(), **kwargs)


class TestGridLineDirectionComesFromTheLabelRows:
    """通り芯の線の向きは、記号の名前でなく、記号の文字の並び方で決める（T-X1・ER-DRW-46）。

    実測（2026-11-30・イエローハットの基礎伏図）: X1〜X7 が横の線（記号は左端に縦に並ぶ）・Y1〜Y4 が縦の線（記号は
    下端に横に並ぶ）。名前どおりに X を縦の線として当てると、X の線が同じ位置に重なり（6 本が 3 か所）、縮尺の
    多数決は誤った比を決めたことにして進む。向きどおりに当てると 10 の間が全部同じ比（約 31.8mm/画素）で合う。
    """

    @staticmethod
    def rotated_words():
        """X1〜X3 が横の線（6,000 ずつ・記号は左端の列）・Y1〜Y2 が縦の線（8,400・記号は下端の行）の図の文字"""
        step = 6000 / MM_PER_PIXEL
        return [
            word("X1", 40, 600.0), word("X2", 40, 600.0 - step), word("X3", 40, 600.0 - 2 * step),
            word("Y1", 100, 700), word("Y2", 300, 700),
            word("8,400", 200, 660), word("6,000", 60, 600.0 - step / 2), word("6,000", 60, 600.0 - 1.5 * step),
        ]

    def test_lines_answered_by_name_are_swapped_to_their_drawn_direction(self):
        layout = {"grid_x": [{"label": "X1", "px": 0.04}, {"label": "X2", "px": 0.04}, {"label": "X3", "px": 0.04}],
                  "grid_y": [{"label": "Y1", "py": 0.88}, {"label": "Y2", "py": 0.88}]}
        x_pixels, y_pixels, swapped = LabelAnchoredExtractionService.line_pixels(
            layout, self.rotated_words(), (WIDTH, HEIGHT))
        assert swapped is True
        assert x_pixels == [("Y1", 100.0), ("Y2", 300.0)]
        step = 6000 / MM_PER_PIXEL
        assert y_pixels == [("X3", pytest.approx(600.0 - 2 * step)), ("X2", pytest.approx(600.0 - step)),
                            ("X1", 600.0)]
        grid = LabelAnchoredExtractionService.grid_lines(x_pixels, y_pixels, self.rotated_words(), (WIDTH, HEIGHT))
        assert grid is not None and grid[2]["mm_per_pixel"] == pytest.approx(MM_PER_PIXEL, rel=1e-3)

    def test_lines_answered_by_direction_are_kept(self):
        layout = {"grid_x": [{"label": "Y1", "px": 0.1}, {"label": "Y2", "px": 0.3}],
                  "grid_y": [{"label": "X1", "py": 0.75}, {"label": "X2", "py": 0.57}, {"label": "X3", "py": 0.39}]}
        _, y_pixels, swapped = LabelAnchoredExtractionService.line_pixels(
            layout, self.rotated_words(), (WIDTH, HEIGHT))
        assert swapped is False and [label for label, _ in y_pixels] == ["X3", "X2", "X1"]

    def test_usual_drawing_is_not_swapped(self):
        layout = {"grid_x": [{"label": "X1", "px": 0.1}, {"label": "X2", "px": 0.3}, {"label": "X3", "px": 0.5}],
                  "grid_y": [{"label": "Y1", "py": 0.75}, {"label": "Y2", "py": 0.57}]}
        x_pixels, _, swapped = LabelAnchoredExtractionService.line_pixels(layout, plan_words(), (WIDTH, HEIGHT))
        assert swapped is False and x_pixels == [("X1", 100.0), ("X2", 300.0), ("X3", 500.0)]

    def test_column_answer_is_found_whichever_way_the_names_are_given(self):
        lines_x = {"Y1": "vertical"}
        lines_y = {"X2": "horizontal"}
        found = LabelAnchoredExtractionService.column_lines({"x": "X2", "y": "Y1"}, lines_x, lines_y)
        assert found == ("vertical", "horizontal")
        assert LabelAnchoredExtractionService.column_lines({"x": "Y1", "y": "X2"}, lines_x, lines_y) == (
            "vertical", "horizontal")
        assert LabelAnchoredExtractionService.column_lines({"x": "Y9", "y": "X2"}, lines_x, lines_y) == (None, None)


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
        assert girder["input_evidence"]["label"] == {"text": "G1", "x": 0.2, "y": 0.74}, "符号の文字の位置を残す"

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
        # 符号ごとの行き先の本数（2026-11-20 C0 (2)）。通り芯と同じ綴りで聞かなかった語も、聞かなかった数だけ残す
        fates = reading["symbol_fates"]
        assert sum(fates["grid_named"].values()) == reading["grid_labels_dropped"] == 5
        assert sum(fates["not_member"].values()) == reading["not_member"] and fates["unplaced"] == {}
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
        # 答えが『読めない』だった 38 個は、もう一度だけ聞く。それでも読めなければ部材にせず、件数に残す
        assert [len(call) for call in ai.recheck_calls] == [10, 10, 10, 8]
        reading = result["label_reading"]
        assert (reading["unplaced"], reading["rechecked"], reading["recheck_fixed"]) == (38, 38, 0)
        assert reading["position_mismatch"] == 0 and reading["requests"] == 1 + 5 + 4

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
        # 通り芯の段で止まる頁は、図面の文字にも記号の列が無い頁（列があれば文字で埋める・ER-DRW-49）
        words = no_grid_label_words() if code == "E_GRID_NONE" else None
        result = await _extract(FakeAI(layout=layout), words=words)
        assert result["success"] is False and result["error_code"] == code and result["error"]

    async def test_label_reading_failure_fails_the_page(self):
        result = await _extract(FakeAI(fail_labels="E_AI_PARSE"))
        assert result["success"] is False and result["error_code"] == "E_AI_PARSE"

    async def test_page_with_too_many_labels_is_stopped_before_any_request(self, monkeypatch):
        """費用の歯止め: 符号が上限を超える頁は、AI へ送る前に失敗にする"""
        monkeypatch.setattr(settings, "LABEL_READING_MAX_LABELS", 3)
        ai = FakeAI()
        result = await _extract(ai)
        assert result["success"] is False and result["error_code"] == "E_LABEL_READING_TOO_MANY"
        assert "上限（3 個）" in result["error"] and "AI へは送っていません" in result["error"]
        assert ai.layout_calls == 0 and ai.label_calls == []

    async def test_scale_that_cannot_be_determined_fails_the_page(self):
        words = [w for w in plan_words() if "," not in w["text"]]
        ai = FakeAI()
        result = await _extract(ai, words=words)
        assert result["success"] is False and result["error_code"] == "E_LABEL_READING_SCALE"
        assert ai.layout_calls == 1 and ai.label_calls == [], "縮尺を決められない頁で、符号の読取の費用をかけない"


FAR_FROM_B1 = {"t": "BEM", "d": "X", "a": [0.3, 0.2], "b": [0.5, 0.2]}      # 符号 b1 の文字（y=0.66）から遠い梁
SLAB_ELSEWHERE = {"t": "SLB", "d": None, "a": [0.6, 0.1], "b": [0.8, 0.3]}   # 符号 S1 の文字が範囲の外


class TestAnswersAreCheckedAgainstTheLabelPosition:
    """符号の文字の位置（PDF の文字。正確）と、AI が答えた部材の位置を突き合わせる。

    実測（伏図 6 枚・符号 1,482 個）では、答えの約 6% が符号の文字から離れた別の部材を指していた。
    合わない答えは、もう一度だけ聞く。それでも合わなければ部材にしない（間違った位置の部材を入れない）。
    """

    async def test_answer_far_from_its_label_is_asked_again_and_the_better_answer_is_used(self):
        ai = FakeAI(answers={"b1": FAR_FROM_B1},
                    recheck_answers={"b1": {"t": "BEM", "d": "X", "a": [0.3, 0.66], "b": [0.5, 0.66]}})
        result = await _extract(ai)
        beam = next(m for m in result["members"] if m["name"] == "b1")
        assert (beam["from_grid"], beam["to_grid"]) == ("X2", "X3")
        assert beam["relative_y"] == pytest.approx(3.024, abs=0.01), "読み直した答えの位置で入る"
        reading = result["label_reading"]
        assert (reading["rechecked"], reading["recheck_fixed"], reading["unplaced"]) == (1, 1, 0)
        assert reading["requests"] == 3 and ai.recheck_calls == [[2]], "読み直すのは合わなかった符号だけ"

    async def test_answer_that_still_misses_its_label_is_not_made_a_member(self):
        ai = FakeAI(answers={"b1": FAR_FROM_B1, "【S1】": SLAB_ELSEWHERE})
        result = await _extract(ai)
        assert sorted(m["name"] for m in result["members"] if m["type"] != "COL") == ["G1"]
        reading = result["label_reading"]
        assert (reading["unplaced"], reading["position_mismatch"], reading["rechecked"], reading["recheck_fixed"]) == (
            2, 2, 2, 0)
        assert reading["unplaced_symbols"] == ["b1", "【S1】"]
        assert reading["symbol_fates"]["unplaced"] == {"S1": 1, "b1": 1}, "括弧を外した符号ごとの本数"
        # 人が図面のどこを見ればよいか（符号の文字の位置）を残す
        assert reading["unplaced_labels"] == [{"symbol": "b1", "x": 0.4, "y": 0.66},
                                              {"symbol": "【S1】", "x": 0.2, "y": 0.675}]
        warning = ImportPipelineService._label_reading_warnings(reading)[0]
        assert warning["code"] == "W_LABEL_READING_UNPLACED" and warning["detail"]["position_mismatch"] == 2
        assert warning["detail"]["labels"] == reading["unplaced_labels"] and "2 個" in warning["message"]

    async def test_recheck_can_say_the_label_is_not_a_member(self):
        ai = FakeAI(answers={"b1": FAR_FROM_B1}, recheck_answers={"b1": {"t": "NOT"}})
        reading = (await _extract(ai))["label_reading"]
        assert (reading["not_member"], reading["unplaced"], reading["recheck_fixed"]) == (2, 0, 1)
        assert reading["symbol_fates"]["not_member"].get("b1") == 1 and reading["symbol_fates"]["unplaced"] == {}

    async def test_failed_recheck_does_not_fail_the_page(self):
        ai = FakeAI(answers={"b1": FAR_FROM_B1}, fail_recheck="E_AI_RATE_LIMIT")
        result = await _extract(ai)
        assert result["success"] is True
        reading = result["label_reading"]
        assert (reading["unplaced"], reading["position_mismatch"], reading["recheck_fixed"]) == (1, 1, 0)
        assert sorted(m["name"] for m in result["members"] if m["type"] != "COL") == ["G1", "S1"]

    @pytest.mark.parametrize("answer, state", [
        ({"t": "BEM", "a": [0.3, 0.66], "b": [0.5, 0.66]}, "member"),
        ({"t": "BEM", "a": [0.3, 0.675], "b": [0.5, 0.675]}, "member"),       # 線から 12 画素（許容 18 画素）
        ({"t": "BEM", "a": [0.3, 0.69], "b": [0.5, 0.69]}, "mismatch"),       # 線から 24 画素
        ({"t": "BEM", "a": [0.42, 0.66], "b": [0.9, 0.66]}, "member"),        # 文字が端の少し手前（長さの 15% まで）
        ({"t": "BEM", "a": [0.6, 0.66], "b": [0.9, 0.66]}, "mismatch"),       # 文字が線の延長の先
        ({"t": "BEM", "a": [0.4, 0.5], "b": [0.4, 0.8]}, "member"),           # 上下に延びる梁
        ({"t": "BEM", "a": [0.3, 0.66], "b": None}, "unread"),
        ({"t": "BEM", "a": [0.3, 0.66], "b": [0.3, 0.66]}, "unread"),         # 両端が同じ点
        ({"t": "UNK"}, "unread"), (None, "unread"),
        ({"t": "NOT"}, "not_member"), ({"t": "STL", "a": [0.3, 0.66], "b": [0.5, 0.66]}, "not_member"),
        ({"t": "OTH", "a": [0.3, 0.66], "b": [0.5, 0.66]}, "member"),         # 種類は符号表で決まる（AI の答えに左右されない）
    ])
    def test_states_of_an_answer_for_a_beam_label(self, answer, state):
        labels, _ = LabelAnchoredExtractionService.candidate_labels(plan_words(), schedule_types_by_symbol(SCHEDULE))
        label = next(item for item in labels if item.text == "b1")      # 文字の中心は (0.4, 0.66)
        assert LabelAnchoredExtractionService._answer_state(label, answer, (WIDTH, HEIGHT)) == state

    @pytest.mark.parametrize("answer, state", [
        ({"t": "SLB", "a": [0.1, 0.57], "b": [0.3, 0.75]}, "member"),
        ({"t": "SLB", "a": [0.205, 0.57], "b": [0.3, 0.75]}, "member"),       # 文字が範囲の縁のすぐ外（余白 9 画素）
        ({"t": "SLB", "a": [0.25, 0.57], "b": [0.5, 0.75]}, "mismatch"),
        ({"t": "BEM", "a": [0.1, 0.675], "b": [0.3, 0.675]}, "member"),       # 種類は符号表（床板）で決まる
    ])
    def test_states_of_an_answer_for_a_slab_label(self, answer, state):
        labels, _ = LabelAnchoredExtractionService.candidate_labels(plan_words(), schedule_types_by_symbol(SCHEDULE))
        label = next(item for item in labels if item.symbol == "S1")    # 文字の中心は (0.2, 0.675)
        assert LabelAnchoredExtractionService._answer_state(label, answer, (WIDTH, HEIGHT)) == state

    def test_symbol_that_is_not_in_the_schedule_follows_the_answer_kind(self):
        """符号表に無い符号は AI の読みで種類を決める。部材の種類でない答え（その他）は部材にしない"""
        labels, _ = LabelAnchoredExtractionService.candidate_labels(plan_words(), {})
        label = next(item for item in labels if item.text == "b1")
        check = lambda answer: LabelAnchoredExtractionService._answer_state(label, answer, (WIDTH, HEIGHT))  # noqa: E731
        assert check({"t": "OTH", "a": [0.3, 0.66], "b": [0.5, 0.66]}) == "not_member"
        assert check({"t": "CAN", "a": [0.3, 0.66], "b": [0.5, 0.66]}) == "member"


Y1F, Y2F = Y1_PX / HEIGHT, Y2_PX / HEIGHT      # 通り芯 Y1・Y2 の画像上の位置（割合）


def frame_words(extra=()):
    """X1〜X3・Y1〜Y2 の 2 スパンを、四方の梁（G11〜G17）で閉じた伏図。左の区画にだけ床板の符号【S1】"""
    keep = [w for w in plan_words() if w["text"] not in ("G1", "b1", "sb1", "Z9")]
    return keep + [
        word("G11", 200, Y1_PX - 8), word("G12", 400, Y1_PX - 8),       # Y1 通りの大梁
        word("G13", 200, Y2_PX - 8), word("G14", 400, Y2_PX - 8),       # Y2 通りの大梁
        word("G15", 92, 528), word("G16", 292, 528), word("G17", 492, 528),   # X1・X2・X3 通りの大梁
        *extra,
    ]


FRAME_ANSWERS = {
    "G11": {"t": "GIR", "d": "X", "a": [0.1, Y1F], "b": [0.3, Y1F]},
    "G12": {"t": "GIR", "d": "X", "a": [0.3, Y1F], "b": [0.5, Y1F]},
    "G13": {"t": "GIR", "d": "X", "a": [0.1, Y2F], "b": [0.3, Y2F]},
    "G14": {"t": "GIR", "d": "X", "a": [0.3, Y2F], "b": [0.5, Y2F]},
    "G15": {"t": "GIR", "d": "Y", "a": [0.1, Y1F], "b": [0.1, Y2F]},
    "G16": {"t": "GIR", "d": "Y", "a": [0.3, Y1F], "b": [0.3, Y2F]},
    "G17": {"t": "GIR", "d": "Y", "a": [0.5, Y1F], "b": [0.5, Y2F]},
}


def slabs_of(result):
    return sorted(((m["name"], m["width"], m["depth"], m["relative_x"], m["relative_y"], m["confidence"])
                   for m in result["members"] if m["type"] == "SLB"), key=lambda item: item[3])


class TestColumnAndFootingLabels:
    """伏図に柱・独立基礎の符号が書かれている図面（小さな建物に多い）。符号の文字のそばの柱・基礎にする"""

    WORDS = [word("C1", 122, Y1_PX - 14), word("C2", 122, Y2_PX - 14), word("C9", 322, Y1_PX - 14),
             word("F1", 522, Y1_PX + 18), word("F2", 420, 500)]
    TYPES = {"C1": {"COL"}, "C2": {"COL"}, "C9": {"COL"}, "F1": {"FND"}, "F2": {"FND"}}

    @staticmethod
    def box(cx_px, cy_px, half=12):
        return {"a": [(cx_px - half) / WIDTH, (cy_px - half) / HEIGHT], "b": [(cx_px + half) / WIDTH, (cy_px + half) / HEIGHT]}

    async def _run(self, answers, column_marks=None):
        words = plan_words() + self.WORDS
        labels, stats = LabelAnchoredExtractionService.candidate_labels(
            words, {**schedule_types_by_symbol(SCHEDULE), **self.TYPES})
        service = LabelAnchoredExtractionService(labels_per_request=150, concurrency=2)
        return await service.extract(png(), (WIDTH, HEIGHT), words, labels, stats, FakeAI(answers=answers), uuid4(),
                                     column_marks=column_marks)

    def answers(self):
        return {
            "C1": {"t": "COL", **self.box(100, Y1_PX)},       # X1-Y1（AI の柱の一覧にもある）
            "C2": {"t": "COL", **self.box(100, Y2_PX)},       # X1-Y2（同上）
            "C9": {"t": "COL", **self.box(300, Y1_PX)},       # X2-Y1（AI の柱の一覧に無い交点）
            "F1": {"t": "FND", **self.box(500, Y1_PX, half=30)},   # X3-Y1 の独立基礎
            "F2": {"t": "FND", **self.box(400, 520, half=20)},     # 通り芯の間の基礎
        }

    async def test_column_labels_name_the_columns_and_add_the_ones_the_layout_missed(self):
        result = await self._run(self.answers())
        columns = {c["grid_location"]: c for c in result["members"] if c["type"] == "COL"}
        assert {key: c["name"] for key, c in columns.items()} == {
            "X1-Y1": "C1", "X1-Y2": "C2", "X2-Y1": "C9", "X3-Y1": "符号未入力"}
        assert columns["X1-Y1"]["input_evidence"]["source_text"] == "C1"
        assert columns["X1-Y1"]["input_evidence"]["unresolved_fields"] == [COLUMN_NOTE]
        assert (columns["X2-Y1"]["relative_x"], columns["X2-Y1"]["relative_y"]) == (-8.4, 0.0), "符号の位置に柱を足す"
        reading = result["label_reading"]
        assert (reading["columns"], reading["columns_named_by_label"], reading["columns_without_symbol"]) == (4, 3, 1)
        assert reading["not_member"] == 1, "柱・基礎の符号を『部材でない』に数えない（Z9 だけ）"

    async def test_footings_become_point_members_on_the_grid(self):
        result = await self._run(self.answers())
        footings = {m["name"]: m for m in result["members"] if m["type"] == "FND"}
        assert (footings["F1"]["grid_x"], footings["F1"]["grid_y"]) == ("X3", "Y1")
        assert (footings["F1"]["relative_x"], footings["F1"]["relative_y"]) == (0.0, 0.0)
        assert footings["F1"]["input_evidence"]["placement"] == {"grid_x": "X3", "grid_y": "Y1"}
        assert "grid_x" not in footings["F2"], "通り芯の間の基礎は、図面上の位置のまま（通り芯へ寄せない）"
        assert footings["F2"]["relative_x"] == pytest.approx(-4.2) and footings["F2"]["relative_y"] == pytest.approx(3.36)
        assert footings["F2"]["confidence"] == 0.5 and footings["F1"]["width"] is None, "寸法は符号表から入る"
        assert "level" not in footings["F1"]["input_evidence"], "独立基礎の高さには既定を入れない（図面で決める）"

    async def test_column_label_that_differs_from_the_column_key_is_reported(self):
        result = await self._run(self.answers(), column_marks={"X1/Y1": "C7", "X1/Y2": "C2"})
        columns = {c["grid_location"]: c["name"] for c in result["members"] if c["type"] == "COL"}
        assert columns["X1-Y1"] == "C1", "伏図に書かれた符号を使う"
        reading = result["label_reading"]
        assert reading["column_name_conflicts"] == ["X1-Y1（C7→C1）"]
        warning = next(w for w in ImportPipelineService._label_reading_warnings(reading)
                       if w["code"] == "W_LABEL_READING_COLUMN_NAME_CONFLICT")
        assert "X1-Y1（C7→C1）" in warning["message"]

    async def test_answer_far_from_the_label_is_not_used(self):
        answers = {**self.answers(), "F1": {"t": "FND", **self.box(200, 200)}, "C9": {"t": "COL", **self.box(700, 100)}}
        result = await self._run(answers)
        names = {m["name"] for m in result["members"]}
        assert "F1" not in names and "C9" not in names
        assert result["label_reading"]["unplaced_symbols"] == ["C9", "F1"]

    async def test_columns_can_come_from_labels_alone(self):
        """AI が柱を 1 本も答えなくても、伏図に柱の符号があれば柱になる（頁を失敗にしない）"""
        layout = {"success": True, "model_used": "fake-model",
                  "grid_x": [{"label": "X1", "px": 0.1}, {"label": "X2", "px": 0.3}, {"label": "X3", "px": 0.5}],
                  "grid_y": [{"label": "Y1", "py": Y1F}, {"label": "Y2", "py": Y2F}], "columns": []}
        words = plan_words() + self.WORDS
        labels, stats = LabelAnchoredExtractionService.candidate_labels(
            words, {**schedule_types_by_symbol(SCHEDULE), **self.TYPES})
        result = await LabelAnchoredExtractionService().extract(
            png(), (WIDTH, HEIGHT), words, labels, stats, FakeAI(layout=layout, answers=self.answers()), uuid4())
        assert result["success"] is True
        columns = sorted((c["name"], c["is_anchor"]) for c in result["members"] if c["type"] == "COL")
        assert columns == [("C1", False), ("C2", False), ("C9", True)], "アンカーは南側の一番右の柱"


class TestSlabsFromBays:
    """床板は、梁で四方を閉じられた区画から作る。符号の無い区画は注記の既定の符号（「スラブはS1とする」）。

    伏図では床板の符号は一部の区画にしか書かれていない。区画の形は梁の位置から決まるので、AI に範囲を
    答えさせない（符号の文字がどの区画の中にあるかだけを使う）。アンカーは X3-Y1（南側の一番右の柱）。
    """

    async def test_labelled_bay_and_unlabelled_bay_both_become_slabs(self):
        from src.services.drawing_text_reading import plan_notes

        words = frame_words()
        result = await _extract(FakeAI(answers=FRAME_ANSWERS), words=words, plan_notes=plan_notes(words))
        # 左の区画: 符号【S1】。右の区画: 符号なし → 注記の既定の S1。どちらも 8.4m × 6.0m（梁の芯から芯）
        assert slabs_of(result) == [("S1", 8.4, 6.0, -12.6, 3.0, 0.6), ("S1", 8.4, 6.0, -4.2, 3.0, 0.5)]
        left, right = sorted((m for m in result["members"] if m["type"] == "SLB"), key=lambda m: m["relative_x"])
        assert left["input_evidence"]["source_text"] == "【S1】" and left["input_evidence"]["bay"]["source"] == "beams"
        assert right["input_evidence"]["source_text"] == "スラブはS1とする", "既定の符号の根拠（注記）を残す"
        assert right["input_evidence"]["unresolved_fields"] == [SLAB_NOTE]
        # 図面の上の枠は区画の形（通り芯 X2〜X3・Y2〜Y1）
        assert right["bbox_2d"] == pytest.approx([0.3, Y2F, 0.5, Y1F], abs=1e-6)
        reading = result["label_reading"]
        assert (reading["bays"], reading["slabs_from_bays"], reading["slabs_default_symbol"]) == (2, 2, 1)
        assert reading["slab_area_from_bays"] == pytest.approx(100.8) and reading["default_slab_symbol"] == "S1"

    async def test_bay_shape_does_not_depend_on_the_answer_for_the_slab_label(self):
        """AI が床板の範囲を間違えても（別の場所を答えても）、符号の文字がある区画の床板になる"""
        from src.services.drawing_text_reading import plan_notes

        words = frame_words()
        ai = FakeAI(answers={**FRAME_ANSWERS, "【S1】": SLAB_ELSEWHERE})
        result = await _extract(ai, words=words, plan_notes=plan_notes(words))
        assert slabs_of(result) == [("S1", 8.4, 6.0, -12.6, 3.0, 0.6), ("S1", 8.4, 6.0, -4.2, 3.0, 0.5)]
        reading = result["label_reading"]
        assert (reading["unplaced"], reading["position_mismatch"]) == (0, 0), "置けなかった符号から外す"

    async def test_bay_without_a_note_gets_no_symbol(self):
        words = [w for w in frame_words() if "スラブは" not in w["text"]]
        result = await _extract(FakeAI(answers=FRAME_ANSWERS), words=words)
        unnamed = [m for m in result["members"] if m["type"] == "SLB" and m["name"] == "符号未入力"]
        assert len(unnamed) == 1 and unnamed[0]["input_evidence"]["unresolved_fields"] == ["name", SLAB_NOTE]
        assert unnamed[0]["confidence"] == 0.4
        assert result["label_reading"]["slabs_without_symbol"] == 1

    @staticmethod
    def _two_notes(other):
        """既定の床板の注記が 2 通りある頁（本体の注記 S1 と、別の小さな図の注記）"""
        words = [w for w in frame_words() if "スラブは" not in w["text"]]
        return words + [word("6.耐圧スラブはS1とする。", 800, 760, w_px=200),
                        word(f"3.耐圧スラブは、{other}とする。", 800, 40, w_px=200)]

    async def test_two_default_notes_take_the_one_of_the_bay_labels_provisionally(self):
        """2 通りの既定の注記は決めないが、区画の中の床板の符号（【S1】）と同じ系統の注記を仮に採る（決定 22・ER-DRW-04）"""
        from src.services.drawing_text_reading import plan_notes

        words = self._two_notes("FS30")
        notes = plan_notes(words)
        assert notes["default_slab"] is None
        assert [c["symbol"] for c in notes["default_slab_candidates"]] == ["FS30", "S1"], "頁の上から読んだ順"
        result = await _extract(FakeAI(answers=FRAME_ANSWERS), words=words, plan_notes=notes)
        right = max((m for m in result["members"] if m["type"] == "SLB"), key=lambda m: m["relative_x"])
        assert right["name"] == "S1" and right["confidence"] == 0.4, "仮の既定は確からしさを下げる"
        assert "name" not in right["input_evidence"]["unresolved_fields"]
        mark = right["input_evidence"]["default_slab"]
        assert mark["provisional"] is True and mark["candidates"] == ["FS30", "S1"]
        assert mark["source_text"] == "耐圧スラブはS1とする" and right["input_evidence"]["source_text"] == mark["source_text"]
        reading = result["label_reading"]
        assert reading["default_slab_symbol"] == "S1" and reading["default_slab_provisional"]["symbol"] == "S1"
        assert reading["slabs_default_symbol"] == 1

    async def test_two_default_notes_with_no_matching_label_stay_unnamed(self):
        """区画の符号と同じ系統の注記が無い時は採らない（今までどおり符号未入力で人が決める）"""
        from src.services.drawing_text_reading import plan_notes

        words = [w for w in self._two_notes("S9") if w["text"] != "6.耐圧スラブはS1とする。"] + [
            word("6.耐圧スラブはS7とする。", 800, 760, w_px=200)]
        result = await _extract(FakeAI(answers=FRAME_ANSWERS), words=words, plan_notes=plan_notes(words))
        right = max((m for m in result["members"] if m["type"] == "SLB"), key=lambda m: m["relative_x"])
        assert right["name"] == "符号未入力" and "default_slab" not in right["input_evidence"]
        assert "default_slab_provisional" not in result["label_reading"]

    def test_provisional_default_needs_exactly_one_matching_note(self):
        from types import SimpleNamespace

        from src.services.label_anchored_extraction_service import _provisional_default_slab

        notes = [{"symbol": "FS30", "source_text": "a"}, {"symbol": "FS65", "source_text": "b"}]
        labelled = {0: [(SimpleNamespace(symbol="FS65A"), None)], 1: [(SimpleNamespace(symbol="FS45"), None)]}
        assert _provisional_default_slab(notes, labelled)[0]["symbol"] == "FS65", "FS65A は FS65 の系統"
        both = [{"symbol": "FS65", "source_text": "a"}, {"symbol": "FS65A", "source_text": "b"}]
        assert _provisional_default_slab(both, labelled) == (None, None), "2 つとも合えば決めない"
        assert _provisional_default_slab([{"symbol": "FS6", "source_text": "a"}, notes[0]], labelled) == (None, None), \
            "後ろが英字だけの時だけ同じ系統（FS6 と FS65A は違う）"
        assert _provisional_default_slab(notes[:1], labelled) == (None, None), "候補が 1 つなら注記の既定のまま（ここは通らない）"

    async def test_bay_with_stair_or_void_text_is_not_a_slab(self):
        from src.services.drawing_text_reading import plan_notes

        words = frame_words([word("階段A", 400, 540), word("床開口", 220, 500)])
        result = await _extract(FakeAI(answers=FRAME_ANSWERS), words=words, plan_notes=plan_notes(words))
        assert slabs_of(result) == [("S1", 8.4, 6.0, -12.6, 3.0, 0.6)], "床開口の文字は小さな開口（床板はある）"
        reading = result["label_reading"]
        assert (reading["bay_voids"], reading["bay_void_texts"], reading["slabs_default_symbol"]) == (1, ["階段A"], 0)
        assert reading["bay_void_area"] == pytest.approx(50.4), "飛ばした区画の面積も返す（黙って捨てない）"

    async def test_two_different_symbols_in_one_bay_keep_the_answered_ranges(self):
        """間の梁（G16）が読めていないと 2 つの区画が 1 つになる。符号が 2 種類ある区画は、区画から作らない"""
        from src.services.drawing_text_reading import plan_notes

        words = [w for w in frame_words([word("S2", 400, 540)]) if w["text"] != "G16"]
        answers = {**FRAME_ANSWERS, "S2": {"t": "SLB", "a": [0.3, Y2F], "b": [0.5, Y1F]}}
        result = await _extract(FakeAI(answers=answers), words=words, plan_notes=plan_notes(words))
        assert slabs_of(result) == [("S1", 8.4, 6.0, -12.6, 3.0, 0.6), ("S2", 8.4, 6.0, -4.2, 3.0, 0.6)]
        assert all("bay" not in m["input_evidence"] for m in result["members"] if m["type"] == "SLB")
        reading = result["label_reading"]
        assert (reading["bay_symbol_conflicts"], reading["slabs_from_bays"]) == (1, 0)
        assert reading["bay_conflict_area"] == pytest.approx(100.8), "区画から作らなかった面積も返す"

    async def test_open_bay_is_counted_with_its_area_and_warned(self):
        """黙って捨てない（2026-11-12）: 外周の梁（G17）が読めていない区画は外へつながり、床板の候補にならない。
        捨てた区画の数と面積を返し、取込の知らせにする"""
        from src.services.drawing_text_reading import plan_notes

        words = [w for w in frame_words() if w["text"] != "G17"]
        answers = {key: value for key, value in FRAME_ANSWERS.items() if key != "G17"}
        reading = (await _extract(FakeAI(answers=answers), words=words, plan_notes=plan_notes(words)))["label_reading"]
        assert (reading["bays"], reading["bay_open_regions"], reading["bay_grid_too_small"]) == (1, 1, False)
        assert reading["bay_open_area"] == pytest.approx(50.4)
        by_code = {w["code"]: w for w in ImportPipelineService._label_reading_warnings(reading)}
        assert by_code["W_LABEL_READING_BAY_OPEN"]["detail"] == {"count": 1, "area_m2": pytest.approx(50.4)}
        assert "建物の外を含む" in by_code["W_LABEL_READING_BAY_OPEN"]["message"]

    async def test_slab_label_outside_the_bays_keeps_the_answered_range(self):
        """片持ちの床板（外周の梁の外）は区画にならない。AI が答えた範囲のまま入れる"""
        from src.services.drawing_text_reading import plan_notes

        words = frame_words([word("CS1", 560, 540)])
        answers = {**FRAME_ANSWERS, "CS1": {"t": "SLB", "a": [0.5, Y2F], "b": [0.6, Y1F]}}
        result = await _extract(FakeAI(answers=answers), words=words, plan_notes=plan_notes(words))
        cantilever = next(m for m in result["members"] if m["name"] == "CS1")
        assert (cantilever["width"], cantilever["depth"]) == (pytest.approx(4.2), 6.0)
        assert "bay" not in cantilever["input_evidence"]
        assert result["label_reading"]["slabs_from_bays"] == 2

    async def test_bay_the_ai_reads_as_void_is_not_a_slab(self):
        """符号の文字が無い区画で、AI が『床が無い』と答えた所は床板にしない。件数と面積を残す"""
        from src.services.drawing_text_reading import plan_notes

        words = frame_words()
        ai = RegionAI(answers=FRAME_ANSWERS, regions={"kinds": {0: "VOID", 1: "VOID"}})
        result = await _extract(ai, words=words, plan_notes=plan_notes(words))
        # 区画 0（左・符号【S1】あり）: 符号の文字が勝つ。区画 1（右・符号なし）: 床板にしない
        assert slabs_of(result) == [("S1", 8.4, 6.0, -12.6, 3.0, 0.6)]
        reading = result["label_reading"]
        assert (reading["bay_voids_by_ai"], reading["bay_void_area_by_ai"], reading["region_check"]) == (1, 50.4, "done")
        assert reading["requests"] == 3, "通り芯・符号・区画の 3 回"
        sent = ai.region_calls[0]
        assert [bay["i"] for bay in sent] == [0, 1]
        assert (sent[1]["x0"], sent[1]["y0"], sent[1]["x1"], sent[1]["y1"]) == (0.3, round(Y2F, 3), 0.5, 0.75)

    async def test_bay_the_ai_cannot_judge_stays_a_slab_and_is_counted(self):
        from src.services.drawing_text_reading import plan_notes

        words = frame_words()
        ai = RegionAI(answers=FRAME_ANSWERS, regions={"kinds": {1: "UNK"}})
        result = await _extract(ai, words=words, plan_notes=plan_notes(words))
        assert len(slabs_of(result)) == 2 and result["label_reading"]["bay_ai_unknown"] == 1

    async def test_failed_region_check_keeps_every_bay_and_says_so(self):
        from src.services.drawing_text_reading import plan_notes

        words = frame_words()
        result = await _extract(RegionAI(answers=FRAME_ANSWERS, regions="fail"), words=words,
                                plan_notes=plan_notes(words))
        assert result["success"] is True and len(slabs_of(result)) == 2
        reading = result["label_reading"]
        assert reading["region_check"] == "failed"
        codes = [w["code"] for w in ImportPipelineService._label_reading_warnings(reading)]
        assert "W_LABEL_READING_REGION_CHECK_FAILED" in codes

    async def test_region_check_can_be_turned_off(self, monkeypatch):
        monkeypatch.setattr(settings, "LABEL_READING_REGION_CHECK", False)
        ai = RegionAI(answers=FRAME_ANSWERS, regions={"kinds": {1: "VOID"}})
        result = await _extract(ai, words=frame_words())
        assert ai.region_calls == [] and result["label_reading"]["region_check"] == "off"
        assert len(slabs_of(result)) == 2

    def test_warnings_name_what_was_inferred(self):
        found = ImportPipelineService._label_reading_warnings({
            "slabs_default_symbol": 12, "default_slab_symbol": "S15", "slab_area_from_bays": 846.72,
            "slabs_without_symbol": 2, "bay_voids": 3, "bay_void_texts": ["階段A", "階段B"], "bay_symbol_conflicts": 1})
        by_code = {w["code"]: w for w in found}
        assert sorted(by_code) == ["W_LABEL_READING_BAY_CONFLICT", "W_LABEL_READING_BAY_SLABS",
                                   "W_LABEL_READING_BAY_SLABS_UNNAMED", "W_LABEL_READING_BAY_VOIDS"]
        slabs = by_code["W_LABEL_READING_BAY_SLABS"]
        assert "12 枚" in slabs["message"] and "S15" in slabs["message"]
        assert slabs["detail"] == {"count": 12, "symbol": "S15", "area_m2": 846.72}
        assert "階段A・階段B" in by_code["W_LABEL_READING_BAY_VOIDS"]["message"]
        assert all(w["severity"] == "review" and "{" not in w["message"] for w in found)

    async def test_open_frame_keeps_the_previous_behaviour(self):
        """梁が区画を閉じていない頁（従来の試験の伏図）では、床板は AI が答えた範囲のまま"""
        reading = (await _extract(FakeAI()))["label_reading"]
        assert (reading["bays"], reading["slabs_from_bays"]) == (0, 0)


class TestUnlabelledWalls:
    """符号の書かれていない壁（「壁は、W18とする」）は、AI が図の線から読む。文字の位置で点検できないので確度を下げる"""

    WALL_NOTE = word("8.壁は、W18とする。", 800, 700, w_px=120)
    MID_WALL = {"a": [0.4, Y1F], "b": [0.4, Y2F]}          # X2 と X3 の間（x=12.6m）を Y1〜Y2 に延びる壁

    async def test_wall_the_ai_lists_becomes_a_low_confidence_member_with_the_default_symbol(self):
        from src.services.drawing_text_reading import plan_notes

        words = frame_words([self.WALL_NOTE])
        ai = RegionAI(answers=FRAME_ANSWERS, regions={"walls": [self.MID_WALL, {"a": [0.4, 0.6], "b": None}, "x"]})
        result = await _extract(ai, words=words, plan_notes=plan_notes(words))
        walls = [m for m in result["members"] if m["type"] == "WAL"]
        assert len(walls) == 1
        wall = walls[0]
        assert (wall["name"], wall["direction"], wall["confidence"]) == ("W18", "Y", 0.4)
        assert (wall["from_grid"], wall["to_grid"]) == ("Y2", "Y1") and "grid_x" not in wall
        assert (wall["relative_x"], wall["relative_y"]) == (pytest.approx(-4.2), 3.0)
        evidence = wall["input_evidence"]
        assert evidence["source_text"] == "壁は、W18とする" and evidence["wall"] == {"source": "ai_unlabelled"}
        reading = result["label_reading"]
        assert (reading["walls_without_symbol"], reading["walls_answer_skipped"], reading["default_wall_symbol"]) == (
            1, 2, "W18")
        # 壁は床板の区画を切らない（右の区画は 8.4m のまま 1 枚）
        assert [s[1] for s in slabs_of(result)] == [8.4, 8.4]
        warning = next(w for w in ImportPipelineService._label_reading_warnings(reading)
                       if w["code"] == "W_LABEL_READING_WALLS_BY_AI")
        assert "1 枚" in warning["message"] and "W18" in warning["message"] and "点検ができていません" in warning["message"]

    async def test_wall_without_a_note_has_no_symbol(self):
        ai = RegionAI(answers=FRAME_ANSWERS, regions={"walls": [self.MID_WALL]})
        result = await _extract(ai, words=frame_words())
        wall = next(m for m in result["members"] if m["type"] == "WAL")
        assert wall["name"] == "符号未入力" and wall["input_evidence"]["unresolved_fields"] == ["name", WALL_NOTE_TEXT]
        assert wall["input_evidence"]["level"]["reference"] == "bottom"

    async def test_answer_on_a_labelled_wall_is_not_added_twice(self):
        """符号つきの壁（W46）と同じ線を AI が『符号の無い壁』として答えても、足さない"""
        words = frame_words([word("W46", 392, 500)])
        answers = {**FRAME_ANSWERS, "W46": {"t": "WAL", "d": "Y", "a": [0.4, Y1F], "b": [0.4, Y2F]}}
        ai = RegionAI(answers=answers, regions={"walls": [self.MID_WALL, {"a": [0.2, Y1F], "b": [0.2, Y2F]}]})
        result = await _extract(ai, words=words)
        walls = sorted((m["name"], round(m["relative_x"], 2)) for m in result["members"] if m["type"] == "WAL")
        assert walls == [("W46", -4.2), ("符号未入力", -12.6)]
        assert result["label_reading"]["walls_answer_skipped"] == 1


class TestBeamTopFromNotes:
    """梁の天端の高さは、伏図の注記に数値で書かれていれば初期値として入れる（人が直せる。根拠の注記を残す）"""

    async def test_beams_get_their_top_level_from_the_note(self):
        from src.services.drawing_text_reading import plan_notes

        result = await _extract(FakeAI(), plan_notes=plan_notes(plan_words()), floor_name="2F")
        members = {m["name"]: m for m in result["members"] if m["type"] != "COL"}
        expected = {"reference": "top", "value_m": -0.01, "datum": "floor",
                    "source_text": "大梁および小梁天端は、2FL-10とする"}
        assert members["G1"]["input_evidence"]["level"] == expected
        assert members["b1"]["input_evidence"]["level"] == expected
        assert members["G1"]["input_evidence"]["unresolved_fields"] == [], "注記から決まった高さは既定値ではない"
        # 床板の天端は注記に数値が無い → 既定（階の床の高さ）を入れ、既定値であることを残す
        assert members["S1"]["input_evidence"]["level"] == {
            "reference": "top", "value_m": 0.0, "datum": "floor", "source_text": "既定: 床板の天端は、階の床の高さ"}
        assert members["S1"]["input_evidence"]["unresolved_fields"] == [SLAB_NOTE]
        reading = result["label_reading"]
        assert (reading["beam_tops_from_notes"], reading["default_levels"]) == (2, 4), "既定は床板 1 と柱 3"

    async def test_note_for_another_floor_or_no_note_leaves_the_level_open(self):
        from src.services.drawing_text_reading import plan_notes

        other_floor = await _extract(FakeAI(), plan_notes=plan_notes(plan_words()), floor_name="3F")
        without = await _extract(FakeAI())
        for result in (other_floor, without):
            beam = next(m for m in result["members"] if m["name"] == "G1")
            # 注記が使えない時は既定（階の床の高さ）。既定値であることを申し送りに残す
            assert beam["input_evidence"]["level"]["source_text"] == "既定: 梁の天端は、階の床の高さ"
            assert beam["input_evidence"]["unresolved_fields"] == [BEAM_NOTE]
            reading = result["label_reading"]
            assert (reading["beam_tops_from_notes"], reading["default_levels"]) == (0, 6)

    async def test_bracketed_beam_without_a_numeric_rule_gets_no_default(self):
        """括弧つきの符号は『天端がほかと違う』印。数値の決まりが無ければ（水勾配による）、既定を入れず人が決める"""
        from src.services.drawing_text_reading import plan_notes

        words = [w for w in plan_words() if w["text"] != "b1"] + [
            word("<b1>", 400, 528), word("<", 640, 745, w_px=6), word(">付き符号の梁天端は、水勾配による。", 800, 745, w_px=240)]
        answers = {"<b1>": {"t": "BEM", "d": "X", "a": [0.3, 0.66], "b": [0.5, 0.66]}}
        result = await _extract(FakeAI(answers=answers), words=words, plan_notes=plan_notes(words), floor_name="2F")
        beam = next(m for m in result["members"] if m["name"] == "b1")
        assert "level" not in beam["input_evidence"]
        assert beam["input_evidence"]["unresolved_fields"] == ["level.special"], "既定の印（level.assumed）は付かない"
        reading = result["label_reading"]
        assert (reading["beam_tops_special"], reading["beam_tops_from_notes"]) == (1, 1)

    async def test_beam_with_a_top_value_takes_it_from_the_datum_note(self):
        """「G1(-100)」と注記「( )内の値は、2FLからの梁天端を示す。」→ 天端は 2FL-100（既定の 2FL-10 にしない）"""
        from src.services.drawing_text_reading import plan_notes

        words = [w for w in plan_words() if w["text"] != "G1"] + [
            word("G1(-100)", 200, Y1_PX - 8, w_px=60), word("4.(", 640, 745, w_px=10),
            word(")内の値は、2FLからの梁天端を示す。", 800, 745, w_px=240)]
        answers = {"G1(-100)": {"t": "GIR", "d": "X", "a": [0.103, (Y1_PX + 3) / HEIGHT], "b": [0.297, (Y1_PX - 2) / HEIGHT]}}
        result = await _extract(FakeAI(answers=answers), words=words, plan_notes=plan_notes(words), floor_name="2F")
        beam = next(m for m in result["members"] if m["name"] == "G1")
        level = beam["input_evidence"]["level"]
        assert (level["reference"], level["datum"]) == ("top", "floor") and level["value_m"] == pytest.approx(-0.1)
        assert "G1(-100)" in level["source_text"] and "2FLからの梁天端" in level["source_text"]
        assert beam["input_evidence"]["unresolved_fields"] == []
        assert beam["input_evidence"]["source_text"] == "G1(-100)"

    async def test_beam_with_a_top_value_but_no_datum_note_is_left_to_a_person(self):
        """数の基準の注記が無ければ、数を捨てて既定を入れない（level.special・人が決める）"""
        from src.services.drawing_text_reading import plan_notes

        words = [w for w in plan_words() if w["text"] != "G1"] + [word("G1(-100)", 200, Y1_PX - 8, w_px=60)]
        answers = {"G1(-100)": {"t": "GIR", "d": "X", "a": [0.103, (Y1_PX + 3) / HEIGHT], "b": [0.297, (Y1_PX - 2) / HEIGHT]}}
        result = await _extract(FakeAI(answers=answers), words=words, plan_notes=plan_notes(words), floor_name="2F")
        beam = next(m for m in result["members"] if m["name"] == "G1")
        assert "level" not in beam["input_evidence"]
        assert beam["input_evidence"]["unresolved_fields"] == ["level.special"]

    def test_default_levels_and_skipped_schedule_symbols_are_reported(self):
        found = ImportPipelineService._label_reading_warnings({
            "default_levels": 105, "beam_tops_from_notes": 247, "beam_tops_special": 3,
            "not_member_in_schedule": [{"symbol": "EB100", "x": 0.42, "y": 0.44}, {"symbol": "EB100", "x": 0.68, "y": 0.44},
                                       {"symbol": "b80", "x": 0.38, "y": 0.17}]})
        by_code = {w["code"]: w for w in found}
        assert sorted(by_code) == ["W_LABEL_READING_DEFAULT_LEVELS", "W_LABEL_READING_NOT_MEMBER"]
        assert "105 件" in by_code["W_LABEL_READING_DEFAULT_LEVELS"]["message"]
        skipped = by_code["W_LABEL_READING_NOT_MEMBER"]
        assert "3 個" in skipped["message"] and "EB100・b80" in skipped["message"]
        assert skipped["detail"]["symbols"] == ["EB100", "b80"] and len(skipped["detail"]["labels"]) == 3


class TestColumnKey:
    """柱の符号の図（柱芯線図）から取り出した「通り芯の交点 → 柱の符号」を、伏図の柱の名前に使う"""

    async def test_columns_take_their_symbols_from_the_column_key(self):
        marks = {"X1/Y1": "C1", "X3/Y1": "C2", "X2/Y2": "C9", "X7/Y1": "C1"}
        result = await _extract(FakeAI(), column_marks=marks)
        columns = {c["grid_location"]: c for c in result["members"] if c["type"] == "COL"}
        assert {key: c["name"] for key, c in columns.items()} == {
            "X1-Y1": "C1", "X3-Y1": "C2", "X1-Y2": "符号未入力"}
        assert columns["X1-Y1"]["input_evidence"] == {
            "source_text": "C1（柱の符号の図）", "unresolved_fields": [COLUMN_NOTE],
            "placement": {"grid_x": "X1", "grid_y": "Y1"},
            "level": {"reference": "bottom", "value_m": 0.0, "datum": "floor",
                      "source_text": "既定: 柱は、階の床から立ち上がる"}}
        assert columns["X1-Y2"]["input_evidence"]["unresolved_fields"] == ["name", COLUMN_NOTE], \
            "符号の図に無い交点は未入力のまま"
        reading = result["label_reading"]
        assert reading["column_key_used"] is True
        assert (reading["columns_without_symbol"], reading["columns_without_symbol_at"]) == (1, ["X1-Y2"])
        # 符号の図にはあるのに柱として読まれなかった交点（X2-Y2）。伏図に無い通り芯（X7）の交点は数えない
        assert (reading["columns_only_in_key"], reading["columns_only_in_key_at"]) == (1, ["X2-Y2"])

    async def test_without_a_column_key_nothing_changes(self):
        reading = (await _extract(FakeAI()))["label_reading"]
        assert reading["column_key_used"] is False and reading["columns_only_in_key"] == 0
        assert reading["columns_without_symbol"] == 3 and reading["steel_columns"] == 0

    async def test_steel_columns_are_left_out_and_counted(self):
        marks = {"X1/Y1": "C1", "X3/Y1": "SC1", "X1/Y2": "C1"}
        result = await _extract(FakeAI(), column_marks=marks, steel_symbols={"SC1"})
        columns = [c for c in result["members"] if c["type"] == "COL"]
        # 鉄骨の柱（X3-Y1）は部材にしない。アンカーは残った柱から選ぶ（南側の一番右）
        assert [(c["grid_location"], c["name"], c["is_anchor"]) for c in columns] == [
            ("X1-Y1", "C1", True), ("X1-Y2", "C1", False)]
        reading = result["label_reading"]
        assert (reading["columns"], reading["steel_columns"], reading["steel_column_symbols"]) == (2, 1, ["SC1"])
        assert reading["columns_only_in_key"] == 0, "鉄骨として外した交点を『読み落とし』に数えない"

    async def test_steel_column_the_ai_did_not_report_is_not_a_missed_column(self):
        """AI には鉄骨の柱を答えさせていない。符号の図で鉄骨の柱の交点は、読み落としではなく対象外として数える"""
        marks = {"X1/Y1": "C1", "X3/Y1": "C1", "X1/Y2": "C1", "X2/Y1": "SC1", "X2/Y2": "C9"}
        reading = (await _extract(FakeAI(), column_marks=marks, steel_symbols={"SC1"}))["label_reading"]
        assert (reading["steel_columns"], reading["steel_column_symbols"]) == (1, ["SC1"])
        assert (reading["columns_only_in_key"], reading["columns_only_in_key_at"]) == (1, ["X2-Y2"])

    async def test_filled_square_under_a_steel_column_becomes_a_pedestal(self, monkeypatch):
        """鉄骨の柱の交点に塗りの四角があれば、図から計った台の柱を足す（ER-DRW-39）。AI が答えた交点と、符号の図だけの
        交点の両方。四角の無い交点は今までどおり外すだけ"""
        import src.services.label_anchored_extraction_service as extraction
        from src.services.pedestal_fills import PEDESTAL_ROLE

        def fake_pedestal(image, size, gx, gy, mark, mm_per_pixel):
            if (gx.label, gy.label) not in {("X3", "Y1"), ("X2", "Y1")}:
                return None
            return {"type": "COL", "name": f"{mark}の台", "width": 0.81, "depth": 0.81, "height": None,
                    "grid_x": gx.label, "grid_y": gy.label, "grid_location": f"{gx.label}-{gy.label}",
                    "_x": gx.position, "_y": gy.position, "confidence": 0.4, "bbox_2d": [0, 0, 0.01, 0.01],
                    "properties": {"column_role": PEDESTAL_ROLE},
                    "input_evidence": {"source_text": "台", "unresolved_fields": [], "placement": {}}}

        monkeypatch.setattr(extraction, "pedestal_column", fake_pedestal)
        marks = {"X1/Y1": "C1", "X3/Y1": "SC1", "X1/Y2": "C1", "X2/Y1": "SC1", "X2/Y2": "SC1"}
        result = await _extract(FakeAI(), column_marks=marks, steel_symbols={"SC1"})
        pedestals = sorted(c["grid_location"] for c in result["members"]
                           if c["type"] == "COL" and (c.get("properties") or {}).get("column_role") == PEDESTAL_ROLE)
        assert pedestals == ["X2-Y1", "X3-Y1"]
        reading = result["label_reading"]
        assert reading["steel_columns"] == 3, "鉄骨の柱の数え方は変えない（台は別に数える）"
        assert reading["pedestals_added"]["count"] == 2
        assert sorted(reading["pedestals_added"]["at"]) == ["X2-Y1", "X3-Y1"]
        assert reading["columns_only_in_key"] == 0

    def test_warnings_tell_what_to_check(self):
        base = {"columns_without_symbol": 2, "columns_without_symbol_at": ["X1-Y2", "X3-Y2"]}
        without_key = ImportPipelineService._label_reading_warnings({**base, "column_key_used": False})
        assert [w["code"] for w in without_key] == ["W_LABEL_READING_COLUMN_NAMES"]
        with_key = ImportPipelineService._label_reading_warnings({
            **base, "column_key_used": True, "columns_only_in_key": 1, "columns_only_in_key_at": ["X2-Y2"],
            "steel_skipped": 3, "steel_symbols": ["sb1"], "steel_columns": 2, "steel_column_symbols": ["SC1"]})
        by_code = {w["code"]: w for w in with_key}
        assert sorted(by_code) == ["W_LABEL_READING_COLUMNS_NOT_IN_KEY", "W_LABEL_READING_COLUMNS_NOT_READ",
                                   "W_STEEL_MEMBERS_SKIPPED"]
        assert "X1-Y2・X3-Y2" in by_code["W_LABEL_READING_COLUMNS_NOT_IN_KEY"]["message"]
        assert "X2-Y2" in by_code["W_LABEL_READING_COLUMNS_NOT_READ"]["message"]
        steel = by_code["W_STEEL_MEMBERS_SKIPPED"]
        assert steel["detail"] == {"count": 5, "symbols": ["SC1", "sb1"]} and "5 件" in steel["message"]
        assert all("{" not in w["message"] for w in with_key), "文の差し込みが埋まっている"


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
        if hasattr(ai, "read_plan_regions"):
            monkeypatch.setattr(AIVisionService, "read_plan_regions",
                                lambda self, image, bays, mime_type="image/png": ai.read_plan_regions(image, bays))
        else:
            # 代役が区画の読取を持たない試験では、その読取を止める（本物の AI を呼ばせない）
            monkeypatch.setattr(settings, "LABEL_READING_REGION_CHECK", False)
        monkeypatch.setattr(
            AIVisionService, "read_plan_labels",
            lambda self, image, labels, mime_type="image/png", recheck=False: ai.read_plan_labels(
                image, labels, recheck=recheck))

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
        # 梁の天端: 注記「大梁および小梁天端は、2FL-10とする」から。中心の高さ = 天端 − せい ÷ 2
        assert girder.pos_z == pytest.approx(-0.01 - 1.0 / 2) and beam.pos_z == pytest.approx(-0.01 - 0.7 / 2)
        assert girder.ai_extracted["level_source"] == "floor_top"
        assert girder.ai_extracted["input_evidence"]["level"] == {"reference": "top", "value_m": -0.01, "datum": "floor"}
        assert "level.center" not in girder.ai_extracted["input_evidence"]["unresolved_fields"]
        # 床板の天端は注記に数値が無い → 既定（階の床の高さ）。中心の高さ = −厚さ ÷ 2。既定値であることを残す
        assert slab.ai_extracted["level_source"] == "floor_top" and slab.pos_z == pytest.approx(-0.15 / 2)
        assert SLAB_NOTE in slab.ai_extracted["input_evidence"]["unresolved_fields"]
        # 柱は階の床から立ち上がる（高さは階高 4.5m）。中心の高さ = 階高 ÷ 2
        column = next(m for m in rows if m.type == "COL")
        assert (column.height, column.pos_z) == (4.5, pytest.approx(2.25))
        assert column.ai_extracted["level_source"] == "floor_bottom"
        assert COLUMN_NOTE in column.ai_extracted["input_evidence"]["unresolved_fields"]
        assert "W_LABEL_READING_DEFAULT_LEVELS" in codes
        observation = girder.ai_extracted["reading_observation"]
        assert observation["source"]["mode"] == "label" and observation["source"]["page"] == 39
        assert observation["fields"]["relative_x"]["origin"] == "derived"
        # 値の契約（読取のハーネス 段 1 の (2)）: 符号の一覧を使う読みも、同じ形で置き、状態は画面の値の出どころと同じ
        from src.services.value_contract import VALUE_CONTRACT_KEY
        from src.services.value_sources import load_rows
        sources = {row["id"]: row["sources"] for row in await load_rows(async_db_session, pid, None)}
        for member in rows:
            saved = member.properties[VALUE_CONTRACT_KEY]["fields"]
            assert {f: c["state"] for f, c in saved.items()} == {f: s["state"] for f, s in sources[str(member.id)].items()}
        assert girder.properties[VALUE_CONTRACT_KEY]["fields"]["height"]["state"] == "stated"
        assert slab.properties[VALUE_CONTRACT_KEY]["fields"]["level"]["state"] == "default"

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

    async def test_column_key_page_names_the_columns_and_drops_steel_columns(
            self, async_db_session, test_organization, test_user, monkeypatch):
        """柱の符号の図を読む（設定へ保存）→ 伏図を読む、の順で、柱に符号と断面が入る"""
        from src.services.batch_import_service import BatchImportService

        pid, fid = await self._project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(async_db_session, pid, [
            {"symbol": "C1", "list_title": "柱リスト", "member_type": "COL", "material": "RC", "floor": "2F",
             "width_mm": 900, "depth_mm": 900},
            {"symbol": "SC1", "list_title": "鉄骨柱リスト", "member_type": "COL", "material": "S"},
        ], source_page=50)
        project = (await async_db_session.execute(select(Project).where(Project.id == pid))).scalar_one()
        project.settings = {"structure_type": "rahmen"}
        await async_db_session.commit()
        ai = FakeAI()
        self._patch(monkeypatch, ai, min_labels=3)
        key_page = [word("X1", 100, 700), word("X2", 300, 700), word("X3", 500, 700),
                    word("Y1", 40, Y1_PX), word("Y2", 40, Y2_PX),
                    word("C1", 112, Y1_PX - 8), word("SC1", 512, Y1_PX - 8), word("C1", 112, Y2_PX - 8),
                    word("柱芯線図", 500, 780)]
        monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence",
                            staticmethod(lambda data, page, *rest: key_page if page == 49 else plan_words()))

        entry = await BatchImportService.read_column_key_page(async_db_session, pid, b"%PDF-synthetic", 49, None)
        assert entry == {"status": "done", "columns": 3, "columns_total": 3, "unassigned": [], "conflicts": []}
        await async_db_session.refresh(project)
        assert project.settings["structure_type"] == "rahmen", "ほかの設定は残す"
        assert project.settings["column_marks"] == {
            "version": 1, "drawing_id": None, "page": 49, "pages": [49],
            "grid_x": ["X1", "X2", "X3"], "grid_y": ["Y2", "Y1"],
            "marks": {"X1/Y1": "C1", "X3/Y1": "SC1", "X1/Y2": "C1"}}

        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=pid, floor_id=fid, image_data=b"%PDF-synthetic",
            use_mock=False, mode="replace", run_calculation=False, page=39)
        assert result["status"] == "SUCCESS", result
        codes = {w["code"]: w for w in result["warnings"]}
        assert "W_LABEL_READING_COLUMN_NAMES" not in codes and "W_LABEL_READING_COLUMNS_NOT_IN_KEY" not in codes
        assert codes["W_STEEL_MEMBERS_SKIPPED"]["detail"] == {"count": 2, "symbols": ["SC1", "sb1"]}
        rows = (await async_db_session.execute(select(Member).where(Member.floor_id == fid))).scalars().all()
        columns = sorted((m for m in rows if m.type == "COL"), key=lambda m: m.relative_y)
        assert [(m.name, m.width, m.depth, m.is_anchor) for m in columns] == [
            ("C1", 0.9, 0.9, True), ("C1", 0.9, 0.9, False)], "鉄骨の柱（X3-Y1）は部材にしない"
        assert result["schedule_matched"] == 5
        girder = next(m for m in rows if m.name == "G1")
        assert (girder.relative_x, girder.relative_y) == (4.2, 0.0), "アンカーは残った柱（X1-Y1）"

    async def test_second_column_key_page_adds_to_the_first_and_conflicts_are_dropped(
            self, async_db_session, test_organization, test_user, monkeypatch):
        """柱の符号の図が 2 枚（左右に分かれた図など）。2 枚目は 1 枚目に足す。同じ交点に違う符号があれば外す"""
        from src.services.batch_import_service import BatchImportService

        pid, _ = await self._project(async_db_session, test_organization, test_user)
        grid = [word("X1", 100, 700), word("X2", 300, 700), word("X3", 500, 700), word("Y1", 40, Y1_PX), word("Y2", 40, Y2_PX)]
        first = grid + [word("C1", 112, Y1_PX - 8), word("C2", 312, Y1_PX - 8)]
        second = grid + [word("C3", 512, Y1_PX - 8), word("C9", 112, Y1_PX - 8), word("C2", 312, Y1_PX - 8)]
        monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence",
                            staticmethod(lambda data, page, *rest: first if page == 49 else second))
        await BatchImportService.read_column_key_page(async_db_session, pid, b"%PDF-synthetic", 49, None)
        entry = await BatchImportService.read_column_key_page(async_db_session, pid, b"%PDF-synthetic", 50, None, merge=True)
        assert entry["columns_total"] == 2 and entry["conflicts"] == [{"at": "X1/Y1", "symbols": ["C1", "C9"]}]
        assert entry["warnings"][0]["code"] == "W_COLUMN_KEY_PARTIAL"
        stored = (await async_db_session.execute(select(Project.settings).where(Project.id == pid))).scalar_one()
        assert stored["column_marks"]["marks"] == {"X2/Y1": "C2", "X3/Y1": "C3"}, "食い違った交点（X1/Y1）は入れない"
        assert stored["column_marks"]["pages"] == [49, 50]
        # 次の一括取込の 1 枚目は置き換える（前に読んだ図面の符号を残さない）
        await BatchImportService.read_column_key_page(async_db_session, pid, b"%PDF-synthetic", 50, None)
        stored = (await async_db_session.execute(select(Project.settings).where(Project.id == pid))).scalar_one()
        assert stored["column_marks"]["marks"] == {"X3/Y1": "C3", "X1/Y1": "C9", "X2/Y1": "C2"}
        assert stored["column_marks"]["pages"] == [50]

    async def test_schedule_row_for_several_floors_is_saved_for_each_floor(
            self, async_db_session, test_organization, test_user):
        """断面リストの行が複数の階にまたがる時（2〜4階）。階ごとの行にして、伏図の階から引き当たるようにする"""
        from src.db.models import MemberSchedule
        from src.services.member_schedule_service import split_floor_scopes

        assert split_floor_scopes("2〜4階") == ["2F", "3F", "4F"] and split_floor_scopes("2,3F") == ["2F", "3F"]
        assert split_floor_scopes("2F") == ["2F"] and split_floor_scopes(None) == [None]
        assert split_floor_scopes("RF〜PH") == ["RF〜PH"], "開けない書き方はそのまま（引き当たらない符号として警告に出る）"
        pid, _ = await self._project(async_db_session, test_organization, test_user)
        stats = await MemberScheduleService.save_extracted(async_db_session, pid, [
            {"symbol": "C7", "list_title": "柱リスト", "member_type": "COL", "material": "RC", "floor": "2〜4階",
             "width_mm": 900, "depth_mm": 900}], source_page=50)
        rows = (await async_db_session.execute(
            select(MemberSchedule).where(MemberSchedule.project_id == pid, MemberSchedule.symbol == "C7"))).scalars().all()
        assert sorted(r.floor_scope for r in rows) == ["2F", "3F", "4F"] and stats["saved"] == 3
        assert {(r.width, r.depth) for r in rows} == {(0.9, 0.9)}

    async def test_unreadable_column_key_page_changes_nothing(
            self, async_db_session, test_organization, test_user, monkeypatch):
        from src.services.batch_import_service import BatchImportService

        pid, _ = await self._project(async_db_session, test_organization, test_user)
        monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence", staticmethod(lambda data, page, *rest: []))
        entry = await BatchImportService.read_column_key_page(async_db_session, pid, b"%PDF-synthetic", 49, None)
        assert entry["status"] == "failed" and entry["errors"][0]["code"] == "E_COLUMN_KEY_UNREADABLE"
        assert "スキャン" in entry["errors"][0]["message"] or "文字" in entry["errors"][0]["message"]
        settings_now = (await async_db_session.execute(select(Project.settings).where(Project.id == pid))).scalar_one()
        assert "column_marks" not in (settings_now or {})

    async def test_column_key_is_not_written_to_an_approved_project(
            self, async_db_session, test_organization, test_user, monkeypatch):
        """取込の途中で承認（確定）された案件は変えない"""
        from src.core.exceptions import ConflictError
        from src.services.batch_import_service import BatchImportService

        pid, _ = await self._project(async_db_session, test_organization, test_user)
        project = (await async_db_session.execute(select(Project).where(Project.id == pid))).scalar_one()
        project.settings = {"status": "approved"}
        await async_db_session.commit()
        key_page = [word("X1", 100, 700), word("X2", 300, 700), word("Y1", 40, Y1_PX), word("Y2", 40, Y2_PX),
                    word("C1", 112, Y1_PX - 8)]
        monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence",
                            staticmethod(lambda data, page, *rest: key_page))
        with pytest.raises(ConflictError):
            await BatchImportService.read_column_key_page(async_db_session, pid, b"%PDF-synthetic", 49, None)
        await async_db_session.rollback()
        settings_now = (await async_db_session.execute(select(Project.settings).where(Project.id == pid))).scalar_one()
        assert settings_now == {"status": "approved"}

    async def test_unnamed_columns_are_not_taken_for_a_steel_symbol(
            self, async_db_session, test_organization, test_user, monkeypatch):
        """実測（2026-11-11）: 鉄骨の部材の表に「A〜G」という符号があり、符号の無い柱の仮の名前「C」が
        それに引き当たって、柱 72 本が全部『鉄骨』として落ちた。位置の基準の柱も一緒に消え、部材の位置が壊れた"""
        pid, fid = await self._project(async_db_session, test_organization, test_user)
        await MemberScheduleService.save_extracted(async_db_session, pid, [
            {"symbol": letter, "list_title": "鉄骨部材リスト", "member_type": "BEM", "material": "S"}
            for letter in "ABCDEFG"], source_page=59)
        self._patch(monkeypatch, FakeAI(), min_labels=3)
        result = await ImportPipelineService.run_import_pipeline(
            db=async_db_session, project_id=pid, floor_id=fid, image_data=b"%PDF-synthetic",
            use_mock=False, mode="replace", run_calculation=False, page=39)
        assert result["status"] == "SUCCESS", result
        rows = (await async_db_session.execute(select(Member).where(Member.floor_id == fid))).scalars().all()
        columns = [m for m in rows if m.type == "COL"]
        assert [m.name for m in columns] == ["符号未入力"] * 3
        assert sum(m.is_anchor for m in rows) == 1, "位置の基準の柱が残っている"
        steel = next(w for w in result["warnings"] if w["code"] == "W_STEEL_MEMBERS_SKIPPED")
        assert steel["detail"] == {"count": 1, "symbols": ["sb1"]}, "柱を鉄骨として数えていない"


class TestAnchorSurvivesTheSteelFilter:
    """符号表で鉄骨の部材は取込で外す。位置の基準の柱（アンカー）が外れた時は、残った柱から選び直す"""

    def test_reanchor_shifts_every_member_to_the_new_anchor(self):
        members = [
            {"type": "COL", "name": "C2", "relative_x": -7.0, "relative_y": 0.0},
            {"type": "COL", "name": "C3", "relative_x": 0.0, "relative_y": 6.0},
            {"type": "COL", "name": "C4", "relative_x": -7.0, "relative_y": 6.0},
            {"type": "GIR", "name": "G1", "relative_x": -3.5, "relative_y": 0.0},
            {"type": "SLB", "name": "S1", "relative_x": None, "relative_y": None},
        ]
        assert ImportPipelineService._reanchor(members) is True
        assert [(m["name"], m.get("is_anchor", False), m["relative_x"], m["relative_y"]) for m in members] == [
            ("C2", True, 0.0, 0.0), ("C3", False, 7.0, 6.0), ("C4", False, 0.0, 6.0), ("G1", False, 3.5, 0.0),
            ("S1", False, None, None)], "南側の一番右の柱が基準。位置の分からない部材は分からないまま"

    def test_reanchor_keeps_an_existing_anchor_and_reports_when_no_column_is_left(self):
        kept = [{"type": "COL", "name": "C1", "is_anchor": True, "relative_x": 0.0, "relative_y": 0.0},
                {"type": "COL", "name": "C2", "relative_x": -7.0, "relative_y": 0.0}]
        assert ImportPipelineService._reanchor(kept) is True and kept[1]["relative_x"] == -7.0
        assert ImportPipelineService._reanchor([{"type": "GIR", "name": "G1", "relative_x": 1.0, "relative_y": 0.0},
                                                {"type": "COL", "name": "C9", "relative_x": None, "relative_y": None}]) is False

    async def _run(self, db, org, user, monkeypatch, steel_symbols):
        project = Project(id=uuid4(), organization_id=org.id, name="基準の柱の守り", created_by=user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        db.add_all([project, floor])
        await db.commit()
        await MemberScheduleService.save_extracted(db, project.id, [
            {"symbol": symbol, "list_title": "鉄骨柱リスト", "member_type": "COL", "material": "S"}
            for symbol in steel_symbols], source_page=50)

        async def legacy(self, image_data, project_id, mime_type="image/png", pdf_text_evidence=None):
            return AIVisionService(api_key=None).mock_extraction()
        monkeypatch.setattr(AIVisionService, "extract_anchor_layout", legacy)
        monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(
            lambda *args, **kwargs: (png(), "image/png", {"source": "image"})))
        result = await ImportPipelineService.run_import_pipeline(
            db=db, project_id=project.id, floor_id=floor.id, image_data=png(),
            use_mock=False, mode="replace", run_calculation=False, page=1)
        rows = (await db.execute(select(Member).where(Member.floor_id == floor.id))).scalars().all()
        return result, {m.name: m for m in rows}

    async def test_steel_anchor_is_replaced_by_another_column(
            self, async_db_session, test_organization, test_user, monkeypatch):
        result, members = await self._run(async_db_session, test_organization, test_user, monkeypatch, ["C1"])
        assert result["status"] == "SUCCESS", result
        assert "C1" not in members and sorted(members) == ["C2", "C3", "C4", "G1", "G2", "S1", "W1"]
        assert [name for name, m in members.items() if m.is_anchor] == ["C2"]
        # 代役の読取では C1 が基準（0,0）。C2 は C1 から (-7, 0)。基準を C2 にしたので、どの部材も +7 だけ動く
        assert (members["C2"].relative_x, members["C2"].relative_y) == (0.0, 0.0)
        assert (members["C3"].relative_x, members["C3"].relative_y) == (7.0, 6.0)
        assert (members["G1"].relative_x, members["G1"].relative_y) == (3.5, 0.0)
        assert (members["S1"].relative_x, members["S1"].relative_y) == (3.5, 3.0)
        assert (members["C3"].pos_x, members["C3"].pos_y) == (7.0, 6.0), "位置が基準から解決されている"

    async def test_page_is_rejected_when_no_column_can_take_over(
            self, async_db_session, test_organization, test_user, monkeypatch):
        result, members = await self._run(
            async_db_session, test_organization, test_user, monkeypatch, ["C1", "C2", "C3", "C4"])
        assert result["status"] == "REJECTED" and result["error_code"] == "E_ANCHOR_IS_STEEL"
        assert result["step"] == "SCHEDULE_MATCH" and result["data_committed"] is False
        assert "C1" in result["error"] and "保存データは変更していません" in result["error"]
        assert members == {}, "却下の時は何も書かない"


class TestTruncatedLegacyReadingFallsBackToLabelReading:
    """符号表の無い案件は従来の読取。部材が多くて出力の上限で切れた時だけ、符号の一覧を使う読取で読み直す"""

    async def _run(self, db, org, user, monkeypatch, legacy_result, ai=None):
        project = Project(id=uuid4(), organization_id=org.id, name="符号表なし", created_by=user.id)
        floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=5.0)
        db.add_all([project, floor])
        await db.commit()
        ai, calls = ai or FakeAI(), []
        monkeypatch.setattr(settings, "LABEL_READING_MIN_LABELS", 3)
        monkeypatch.setattr(settings, "LABEL_READING_REGION_CHECK", False)
        monkeypatch.setattr(DrawingPreprocessService, "prepare_image", staticmethod(
            lambda *args, **kwargs: (png(), "image/png", {"source": "pdf", "page": 1, "page_count": 1})))
        monkeypatch.setattr(ImportPipelineService, "_extract_pdf_text_evidence",
                            staticmethod(lambda *args: plan_words()))
        monkeypatch.setattr(AIVisionService, "read_plan_layout",
                            lambda self, image, mime_type="image/png": ai.read_plan_layout(image))
        monkeypatch.setattr(
            AIVisionService, "read_plan_labels",
            lambda self, image, labels, mime_type="image/png", recheck=False: ai.read_plan_labels(
                image, labels, recheck=recheck))

        async def legacy(self, image_data, project_id, mime_type="image/png", pdf_text_evidence=None):
            calls.append("legacy")
            return dict(legacy_result)
        monkeypatch.setattr(AIVisionService, "extract_anchor_layout", legacy)
        result = await ImportPipelineService.run_import_pipeline(
            db=db, project_id=project.id, floor_id=floor.id, image_data=b"%PDF-synthetic",
            use_mock=False, mode="replace", run_calculation=False, page=1)
        rows = (await db.execute(select(Member).where(Member.floor_id == floor.id))).scalars().all()
        return result, rows, calls, ai

    async def test_truncated_page_is_read_again_by_labels(
            self, async_db_session, test_organization, test_user, monkeypatch):
        result, rows, calls, ai = await self._run(
            async_db_session, test_organization, test_user, monkeypatch,
            {"success": False, "error_code": "E_AI_TRUNCATED", "error": "応答が途中で切れました"})
        assert result["status"] == "SUCCESS", result
        assert calls == ["legacy"] and ai.layout_calls == 1, "従来の読取は 1 回だけ。続けて符号の一覧を使う読取"
        assert sorted(m.name for m in rows if m.type != "COL") == ["G1", "S1", "b1"]
        codes = {w["code"] for w in result["warnings"]}
        # 符号表が無いので断面は入らない。そのことを警告に出す
        assert {"W_LABEL_READING_UNKNOWN_SYMBOLS", "W_SCHEDULE_EMPTY"} <= codes
        assert all((m.depth or 0) == 0 for m in rows if m.name == "G1")

    async def test_other_failures_are_not_retried(
            self, async_db_session, test_organization, test_user, monkeypatch):
        result, rows, calls, ai = await self._run(
            async_db_session, test_organization, test_user, monkeypatch,
            {"success": False, "error_code": "E_AI_RATE_LIMIT", "error": "混雑しています"})
        assert result["status"] == "FAILED" and result["error_code"] == "E_AI_RATE_LIMIT"
        assert calls == ["legacy"] and ai.layout_calls == 0 and rows == []


class TestPageWithoutSectionList:
    """断面リストの頁が無い図面（符号表にある符号が頁に 1 つも無い）でも、符号の形の文字が多い伏図は、従来の読取の後に
    符号の一覧を使う読取で読み直す。断面は従来の読取で符号ごとにそろった値だけを仮に入れる（板 T-X1 の (2)・ER-DRW-45）"""

    _run = TestTruncatedLegacyReadingFallsBackToLabelReading._run

    LEGACY = {"success": True, "building_dimensions": {"width": 16.8, "depth": 6.0}, "members": [
        {"type": "COL", "name": "C1", "width": 0.6, "depth": 0.6, "height": 3.0, "relative_x": 0.0,
         "relative_y": 0.0, "is_anchor": True, "confidence": 0.9},
        # G1 は 2 本とも 400×900 と読んだ（種類の読みが大梁でも、梁の系統として同じ符号の断面に使う）
        {"type": "GIR", "name": "G1", "width": 0.4, "depth": 0.9, "height": 0.9, "relative_x": 4.2,
         "relative_y": 0.0, "length_m": 8.4, "confidence": 0.8},
        {"type": "GIR", "name": "G1", "width": 0.4, "depth": 0.9, "height": 0.9, "relative_x": 4.2,
         "relative_y": 6.0, "length_m": 8.4, "confidence": 0.8},
        # b1 は幅がそろい、せいが割れた。割れたせいは入れない
        {"type": "BEM", "name": "b1", "width": 0.3, "depth": 0.6, "height": 0.6, "relative_x": 12.6,
         "relative_y": 3.0, "length_m": 8.4, "confidence": 0.8},
        {"type": "BEM", "name": "b1", "width": 0.3, "depth": 0.7, "height": 0.7, "relative_x": 12.6,
         "relative_y": 4.0, "length_m": 8.4, "confidence": 0.8},
    ]}

    async def test_page_is_read_again_by_labels_and_sections_come_from_the_same_page(
            self, async_db_session, test_organization, test_user, monkeypatch):
        result, rows, calls, ai = await self._run(
            async_db_session, test_organization, test_user, monkeypatch, self.LEGACY)
        assert result["status"] == "SUCCESS", result
        assert calls == ["legacy"] and ai.layout_calls == 1, "従来の読取の後に、符号の一覧を使う読取を 1 回"
        by_name = {m.name: m for m in rows if m.type != "COL"}
        assert sorted(by_name) == ["G1", "S1", "b1"]
        g1, b1 = by_name["G1"], by_name["b1"]
        # 保存の形は X 方向の梁で width＝長さ・depth＝幅 b・height＝せい D（符号表の断面を入れた時と同じ）
        assert (g1.width, g1.depth, g1.height) == (8.4, 0.4, 0.9)
        mark = g1.ai_extracted["input_evidence"]["raw_input_evidence"]["section_from_plan_reading"]
        assert mark["provisional"] is True and mark["read_count"] == 2 and mark["fields"] == ["width", "depth", "height"]
        assert b1.depth == 0.3 and (b1.height or 0) == 0, "割れたせいは入れない（どちらかを選ばない）"
        warning = next(w for w in result["warnings"] if w["code"] == "W_SECTIONS_FROM_PLAN_READING")
        assert warning["severity"] == "review" and "b1 の depth" in warning["message"]
        assert warning["detail"]["splits_count"] == 2   # b1 の depth と height
        assert "W_SCHEDULE_EMPTY" in {w["code"] for w in result["warnings"]}, "断面リストが無い事実は残す"

    async def test_legacy_reading_is_kept_when_reading_again_fails(
            self, async_db_session, test_organization, test_user, monkeypatch):
        failing = FakeAI(layout={"success": False, "error_code": "E_AI_RATE_LIMIT", "error": "混雑"})
        result, rows, calls, ai = await self._run(
            async_db_session, test_organization, test_user, monkeypatch, self.LEGACY, ai=failing)
        assert calls == ["legacy"] and ai.layout_calls == 1
        assert result["status"] != "FAILED", result
        assert sorted(m.name for m in rows) == ["C1", "G1", "G1", "b1", "b1"], "従来の読取の部材のまま"
        # 読み直しをやめた理由は黙って捨てず、取込の警告に残す（2026-11-30 第 221 回: イエローハットで止まった段が
        # 記録から追えなかった）
        warning = next(w for w in result["warnings"] if w["code"] == "W_LABEL_REREAD_FALLBACK")
        assert warning["severity"] == "review" and warning["detail"]["error_code"] == "E_AI_RATE_LIMIT"
        assert "E_AI_RATE_LIMIT" not in warning["message"] and "混雑" in warning["message"]

    async def test_setting_off_keeps_legacy_reading(
            self, async_db_session, test_organization, test_user, monkeypatch):
        monkeypatch.setattr(settings, "LABEL_READING_WITHOUT_SCHEDULE", False)
        result, rows, calls, ai = await self._run(
            async_db_session, test_organization, test_user, monkeypatch, self.LEGACY)
        assert calls == ["legacy"] and ai.layout_calls == 0
        assert sorted(m.name for m in rows) == ["C1", "G1", "G1", "b1", "b1"]


class TestPlanSections:
    """同じ頁の従来の読取から、符号ごとの断面を仮に取る（plan_sections.py・ER-DRW-45）"""

    def test_only_agreed_values_by_symbol_and_family(self):
        from src.services.plan_sections import fill_sections, sections_by_symbol
        read = [{"type": "FGB", "name": "FG1", "width": 0.4, "depth": 1.2, "height": 1.2},
                {"type": "GIR", "name": "ＦＧ１", "width": 0.4, "depth": 1.2005, "height": None},
                {"type": "FND", "name": "F1", "width": 1.6, "depth": 1.6, "height": 0.45},
                {"type": "FND", "name": "F1", "width": 1.6, "depth": 2.0, "height": 0.45},
                {"type": "WAL", "name": "W1", "width": 5.0, "depth": 0.2},     # 壁は渡さない
                {"type": "COL", "name": "C1", "width": True, "depth": float("nan")}]
        sections, splits = sections_by_symbol(read)
        assert sections[("FG1", "beam")] == {"fields": {"width": 0.4, "depth": 1.2, "height": 1.2}, "count": 2}
        assert sections[("F1", "footing")]["fields"] == {"width": 1.6, "height": 0.45}
        assert splits == [{"symbol": "F1", "field": "depth", "values": [1.6, 2.0]}]
        assert ("W1", "wall") not in sections and not any(key[0] == "C1" for key in sections)
        members = [{"type": "FGB", "name": "FG1", "width": None, "depth": None, "height": None},
                   {"type": "FGB", "name": "FG1", "width": 0.45, "depth": None, "height": None,
                    "confidence": 0.9},                                      # 読んだ値は上書きしない
                   {"type": "COL", "name": "FG1", "width": None, "depth": None},   # 系統が違う
                   {"type": "FND", "name": "F2", "width": None}]
        summary = fill_sections(members, sections, splits)
        assert (members[0]["width"], members[0]["depth"], members[0]["height"]) == (0.4, 1.2, 1.2)
        assert members[1]["width"] == 0.45 and members[1]["confidence"] == 0.5
        assert members[1]["input_evidence"]["section_from_plan_reading"]["fields"] == ["depth", "height"]
        assert members[2]["width"] is None and members[3]["width"] is None
        assert summary["members"] == 2 and summary["symbols"] == ["FG1"] and summary["splits_count"] == 1


class TestBeamCoreFromLabel:
    """両端が通りに付いた大梁・基礎梁の線が、吸着の幅（6 画素）より通り芯から離れて答えられた時（計画 §17・描き方の知識 34）。

    外周の通り Y1（一番下）の梁で、符号の文字が線のすぐ外側（建物の外）にあり、AI の線が文字よりさらに外に答えた形
    （岐阜の YA7 の基礎梁: 文字は通り芯から約 1.0m、線は 2,415mm）。文字は PDF の文字なので位置が正確"""

    @staticmethod
    def words_with(text, y_px):
        return [w for w in plan_words() if w["text"] != "G1"] + [word(text, 200, y_px)]

    @staticmethod
    def outside_line(text, line_px):
        return {text: {"t": "GIR", "d": "X", "a": [0.103, line_px / HEIGHT], "b": [0.297, line_px / HEIGHT]}}

    @staticmethod
    async def extract(ai, words, schedule):
        labels, stats = LabelAnchoredExtractionService.candidate_labels(words, schedule_types_by_symbol(schedule))
        service = LabelAnchoredExtractionService(labels_per_request=150, concurrency=2)
        return await service.extract(png(), (WIDTH, HEIGHT), words, labels, stats, ai, uuid4())

    async def test_girder_read_outside_its_label_is_put_on_the_grid_nearest_the_label(self):
        # 文字は Y1 の 8 画素（336mm）外、線は 20 画素（840mm）外。文字にも線にも一番近い通り芯は Y1
        ai = FakeAI(answers=self.outside_line("G1", Y1_PX + 20))
        result = await self.extract(ai, self.words_with("G1", Y1_PX + 8), SCHEDULE)
        girder = next(m for m in result["members"] if m["name"] == "G1")
        assert (girder["from_grid"], girder["to_grid"], girder["grid_y"]) == ("X1", "X2", "Y1")
        assert girder["relative_y"] == 0.0 and girder["input_evidence"]["placement"]["grid_y"] == "Y1"
        # AI が読んだ線の位置は捨てずに残す（Y は上が正。画像の下へ 20 画素 = 外へ 0.84m）
        assert girder["input_evidence"]["grid_from_label"] == {"grid": "Y1", "read_offset_m": -0.84}
        assert result["label_reading"]["beams_on_grid_by_label"] == 1

    async def test_label_beyond_the_reach_leaves_the_girder_where_it_was_read(self):
        # 文字が Y1 から 12 画素（頁の長辺の 1.2%）外。届く幅（1.0%）の外なので通り芯に置かず、見張りに任せる
        ai = FakeAI(answers=self.outside_line("G1", Y1_PX + 22))
        result = await self.extract(ai, self.words_with("G1", Y1_PX + 12), SCHEDULE)
        girder = next(m for m in result["members"] if m["name"] == "G1")
        assert (girder["from_grid"], girder["to_grid"]) == ("X1", "X2") and "grid_y" not in girder
        assert girder["relative_y"] == pytest.approx(-22 * MM_PER_PIXEL / 1000, abs=1e-3)
        assert "grid_from_label" not in girder["input_evidence"]
        assert result["label_reading"]["beams_on_grid_by_label"] == 0

    async def test_footing_small_beam_written_with_lowercase_b_is_not_moved(self):
        # 基礎小梁は基礎梁と同じ一覧（種類 FGB）に載るが、通り芯の間を走る梁。小文字の b なら文字から通り芯に置かない
        schedule = [*SCHEDULE, Row("FB1", "FGB")]
        words = [w for w in plan_words() if w["text"] != "G1"] + [word("Fb1", 200, Y1_PX + 8), word("FB1", 400, Y1_PX + 8)]
        ai = FakeAI(answers={**self.outside_line("Fb1", Y1_PX + 20),
                             "FB1": {"t": "GIR", "d": "X", "a": [0.303, (Y1_PX + 20) / HEIGHT],
                                     "b": [0.497, (Y1_PX + 20) / HEIGHT]}})
        result = await self.extract(ai, words, schedule)
        beams = {m["name"]: m for m in result["members"] if m["type"] == "FGB"}
        assert set(beams) == {"Fb1", "FB1"}
        assert "grid_y" not in beams["Fb1"] and beams["Fb1"]["relative_y"] == pytest.approx(-0.84, abs=1e-3)
        assert beams["FB1"]["grid_y"] == "Y1" and beams["FB1"]["relative_y"] == 0.0, "大文字の B の基礎梁は置く"
        assert result["label_reading"]["beams_on_grid_by_label"] == 1

    async def test_small_beam_read_past_the_girder_it_meets_stops_at_that_girder(self):
        # ER-DRW-37（板 T-D2 の (3)・岐阜の FB235A と同じ種類）: 通り芯の間の小梁 b1 を、AI が Y1 から Y2 の大梁 G1 を
        # 越えて 37 画素（1.55m）上まで読んだ。上の端は何にも載らないので、横切った G1（Y2）の芯で止める
        words = [w for w in plan_words() if w["text"] != "G1"] + [word("G1", 400, Y2_PX - 8)]
        ai = FakeAI(answers={"G1": {"t": "GIR", "d": "X", "a": [0.3, Y2_PX / HEIGHT], "b": [0.5, Y2_PX / HEIGHT]},
                             "b1": {"t": "BEM", "d": "Y", "a": [0.4, Y1_PX / HEIGHT], "b": [0.4, 420 / HEIGHT]}})
        result = await self.extract(ai, words, SCHEDULE)
        small = next(m for m in result["members"] if m["name"] == "b1")
        assert small["length_m"] == 6.0, "Y1 から Y2 の大梁の芯まで（読んだ長さ 7.56m）"
        trimmed = small["input_evidence"]["end_trimmed"]
        assert trimmed["rule"] == "ER-DRW-37" and [e["end"] for e in trimmed["ends"]] == ["end"]
        assert trimmed["ends"][0]["read_m"] - trimmed["ends"][0]["to_m"] == pytest.approx((Y2_PX - 420) * MM_PER_PIXEL / 1000, abs=1e-3)
        assert result["label_reading"]["beam_ends_trimmed"]["count"] == 1
        assert not any(key.startswith("_") for m in result["members"] for key in m), "途中の印を残さない"

    async def test_small_beam_read_to_the_face_of_the_girder_is_kept(self):
        # 同じ形で、AI が G1 の面（芯の 7 画素＝0.29m 手前・通り芯の吸着の幅 6 画素の外）で端を読んだ時は読みどおり（止めない）
        words = [w for w in plan_words() if w["text"] != "G1"] + [word("G1", 400, Y2_PX - 8)]
        ai = FakeAI(answers={"G1": {"t": "GIR", "d": "X", "a": [0.3, Y2_PX / HEIGHT], "b": [0.5, Y2_PX / HEIGHT]},
                             "b1": {"t": "BEM", "d": "Y", "a": [0.4, Y1_PX / HEIGHT], "b": [0.4, (Y2_PX + 7) / HEIGHT]}})
        result = await self.extract(ai, words, SCHEDULE)
        small = next(m for m in result["members"] if m["name"] == "b1")
        assert "end_trimmed" not in small["input_evidence"]
        assert result["label_reading"]["beam_ends_trimmed"] == {"count": 0, "ends": []}

    async def test_small_beam_read_short_of_the_girder_it_meets_is_extended_to_that_girder(self):
        # ER-DRW-38（板 T-D2 の (4)・岐阜の Fb210A と同じ種類）: 通り芯の間の小梁 b1 を、AI が Y2 の大梁 G1 の 30 画素
        # （1.26m）手前で止めて読んだ。端は何にも載らず、越えた支えも無いので、同じ通り芯の間の G1（Y2）の芯まで延ばす
        words = [w for w in plan_words() if w["text"] != "G1"] + [word("G1", 400, Y2_PX - 8)]
        ai = FakeAI(answers={"G1": {"t": "GIR", "d": "X", "a": [0.3, Y2_PX / HEIGHT], "b": [0.5, Y2_PX / HEIGHT]},
                             "b1": {"t": "BEM", "d": "Y", "a": [0.4, Y1_PX / HEIGHT], "b": [0.4, (Y2_PX + 30) / HEIGHT]}})
        result = await self.extract(ai, words, SCHEDULE)
        small = next(m for m in result["members"] if m["name"] == "b1")
        assert small["length_m"] == 6.0, "Y1 から Y2 の大梁の芯まで（読んだ長さ 4.74m）"
        extended = small["input_evidence"]["end_extended"]
        assert extended["rule"] == "ER-DRW-38" and [e["end"] for e in extended["ends"]] == ["end"]
        assert extended["ends"][0]["to_m"] - extended["ends"][0]["read_m"] == pytest.approx(30 * MM_PER_PIXEL / 1000, abs=1e-3)
        assert "end_trimmed" not in small["input_evidence"]
        assert result["label_reading"]["beam_ends_extended"]["count"] == 1
        assert result["label_reading"]["beam_ends_trimmed"] == {"count": 0, "ends": []}
        assert not any(key.startswith("_") for m in result["members"] for key in m), "途中の印を残さない"


GRID_PAIR = [GridLine("Y1", 100.0, 0.0, True), GridLine("Y2", 130.0, 1.26, True)]


@pytest.mark.parametrize(("line_px", "label_px", "lines", "expected"), [
    (108.0, 106.0, GRID_PAIR, "Y1"),   # 文字も線も Y1 に一番近い・文字は届く幅の中
    (90.0, 89.0, GRID_PAIR, None),     # 文字が届く幅（10 画素）の外（外周の通りの外側）
    (112.0, 121.0, GRID_PAIR, None),   # 文字は Y2 に一番近い（9 画素）が、線は Y1 に一番近い（通り芯の間の梁・読み違いの疑い）
    (100.0, 100.0, GRID_PAIR, "Y1"),   # 文字がちょうど通り芯の上
    (108.0, 106.0, [], None),          # 通り芯が無い
])
def test_snap_by_label_needs_label_and_line_to_agree(line_px, label_px, lines, expected):
    found = LabelAnchoredExtractionService._snap_by_label(line_px, label_px, lines, 10.0)
    assert (found.label if found else None) == expected


class TestDroppedInputsAreCounted:
    """黙って捨てない（2026-11-21 C0 (3)）: 読取が使えずに捨てた語と AI の答えを、切る前の件数で読取の記録に残す"""

    def test_symbol_words_without_a_box_are_counted(self):
        words = plan_words() + [{"text": "G1"}, {"text": "B1(-100)", "bbox_2d": [0.1, 0.2]}, {"text": "特記"}]
        labels, stats = LabelAnchoredExtractionService.candidate_labels(words, schedule_types_by_symbol(SCHEDULE))
        assert stats["no_box_words"] == {"count": 2, "texts": ["B1(-100)", "G1"]}, "符号でない語は数えない"
        _l, plain = LabelAnchoredExtractionService.candidate_labels(plan_words(), schedule_types_by_symbol(SCHEDULE))
        assert "no_box_words" not in plain and len(labels) == plain["labels"]

    async def test_column_answers_off_the_page_grid_are_counted_and_warned(self):
        result = await _extract(FakeAI())          # 代役の柱の答えに、頁に無い通り芯 X9 の柱がある
        reading = result["label_reading"]
        assert (reading["column_answers_off_grid"], reading["column_answers_off_grid_at"]) == (1, ["X9-Y1"])
        warning = next(w for w in ImportPipelineService._label_reading_warnings(reading)
                       if w["code"] == "W_LABEL_READING_COLUMNS_OFF_GRID")
        assert "柱 1 本" in warning["message"] and "X9-Y1" in warning["message"]

    async def test_answers_for_numbers_not_asked_are_counted(self):
        class StrayAI(FakeAI):
            async def read_plan_labels(self, image_data, labels, mime_type="image/png", recheck=False):
                result = await super().read_plan_labels(image_data, labels, mime_type, recheck)
                if not recheck:
                    first = result["members"][0]
                    result["members"] += [{**first, "i": 999}, dict(first), "x"]
                return result

        result = await _extract(StrayAI())
        assert result["label_reading"]["answers_outside_request"] == 3
        assert (await _extract(FakeAI()))["label_reading"]["answers_outside_request"] == 0

    async def test_unlabelled_wall_answers_over_the_limit_are_counted_and_warned(self, monkeypatch):
        from src.services import label_anchored_extraction_service as module

        monkeypatch.setattr(module, "MAX_UNLABELLED_WALLS", 1)
        walls = [TestUnlabelledWalls.MID_WALL, {"a": [0.2, Y1F], "b": [0.2, Y2F]}]
        result = await _extract(RegionAI(answers=FRAME_ANSWERS, regions={"walls": walls}), words=frame_words())
        reading = result["label_reading"]
        assert (reading["walls_answered"], reading["walls_answer_cut"], reading["walls_without_symbol"]) == (2, 1, 1)
        warning = next(w for w in ImportPipelineService._label_reading_warnings(reading)
                       if w["code"] == "W_LABEL_READING_WALLS_CUT")
        assert "2 枚のうち、上限を超えた 1 枚" in warning["message"]

    def test_warnings_use_the_counts_before_the_lists_were_cut(self):
        listed = [{"symbol": f"G{i}", "x": 0.1, "y": 0.1} for i in range(100)]
        reading = {"not_member_in_schedule": listed, "not_member_in_schedule_count": 130,
                   "symbols_not_in_schedule": ["Q1"], "symbols_not_in_schedule_count": 140,
                   "column_name_conflicts": ["X1-Y1（C1→C2）"], "column_name_conflict_count": 51}
        found = {w["code"]: w for w in ImportPipelineService._label_reading_warnings(reading)}
        assert found["W_LABEL_READING_NOT_MEMBER"]["detail"]["count"] == 130
        assert found["W_LABEL_READING_UNKNOWN_SYMBOLS"]["detail"]["count"] == 140
        assert found["W_LABEL_READING_COLUMN_NAME_CONFLICT"]["detail"]["count"] == 51
        # 数の無い前の読取の記録は一覧の数のまま
        old = {w["code"]: w for w in ImportPipelineService._label_reading_warnings({"not_member_in_schedule": listed})}
        assert old["W_LABEL_READING_NOT_MEMBER"]["detail"]["count"] == 100


class TestWorkZoneWindow:
    """人が拾う工区を 1 つ選んだ後の取込（板 T-K0 の (4)・ER-SRC-28）: 境の向こうの次の通り芯より先の符号は AI に聞かない"""

    @staticmethod
    def _spec(selected):
        from src.services.work_zones import parse_spec
        # 境 X3（右端）。A は X3 の右（頁に無い X4 側）、B は X2 側。A を選ぶと、境の向こうは X2 までを読む
        spec, errors = parse_spec({"axis": "X", "grid": "X3", "selected": selected,
                                   "zones": [{"name": "A", "toward": "X4"}, {"name": "B", "toward": "X2"}]})
        assert errors == []
        return spec

    async def test_labels_and_columns_beyond_the_next_grid_are_not_asked(self):
        whole = FakeAI()
        before = await _extract(whole)
        ai = FakeAI()
        result = await _extract(ai, work_zone=self._spec("A"))
        reading = result["label_reading"]
        zone = reading["work_zone_read"]
        # X1〜X2 の間の G1・【S1】（x=200 画素）は聞かない。X2 より右（250 画素から）の b1・Z9 は聞く
        assert (zone["narrowed"], zone["edge"], zone["labels_skipped"]) == (True, "X2", 2)
        assert zone["symbols_skipped"] == ["G1", "【S1】"]
        assert (zone["columns_skipped"], zone["columns_skipped_at"]) == (2, ["X1-Y1", "X1-Y2"])
        asked = [i for call in ai.label_calls for i in call]
        assert len(asked) == len([i for call in whole.label_calls for i in call]) - 2
        assert sum(reading["symbol_fates"]["out_of_zone"].values()) == 2
        assert reading["grid_labels_dropped"] == before["label_reading"]["grid_labels_dropped"], "通り芯の数は変わらない"
        assert {m["name"] for m in result["members"] if m["type"] != "COL"} == {"b1"}, "範囲の外の G1・S1 は部材にしない"
        assert [(c["grid_x"], c["grid_y"]) for c in result["members"] if c["type"] == "COL"] == [("X3", "Y1")]

    async def test_both_zones_read_the_same_as_before(self):
        whole, both = FakeAI(), FakeAI()
        before = await _extract(whole)
        after = await _extract(both, work_zone=self._spec("both"))
        assert both.label_calls == whole.label_calls and "work_zone_read" not in before["label_reading"]
        assert after["label_reading"]["work_zone_read"]["narrowed"] is False
        assert [m["name"] for m in after["members"]] == [m["name"] for m in before["members"]]


class TestBeamEndsFromLabel:
    """大梁・基礎梁の両端は、符号の文字の向きと位置・通り芯・支え（柱）からコードが決める（ER-DRW-36・決定 28）。

    AI の答えた線の端は、どの区間かの手がかりにだけ使う。岐阜の基礎伏図では、Y 方向の基礎梁の両端を AI が直交する
    梁の位置（通り芯から 1.0〜3.2m）に答え、画素から実寸に直されて長さが外れていた（描き方の知識 58）。
    決まらない物（向きの食い違い・片側に支えが無い・同じ区間に符号が 2 つ・AI の端が別の通り芯に付く）は旗を立て、
    今の AI の読みのまま置く"""

    SCHEDULE = [*SCHEDULE, Row("G2", "GIR")]
    ALL_COLUMNS = [{"x": x, "y": y} for x in ("X1", "X2", "X3") for y in ("Y1", "Y2")]

    @staticmethod
    def layout(columns):
        return {"success": True, "model_used": "fake-model",
                "grid_x": [{"label": "X1", "px": 0.1}, {"label": "X2", "px": 0.3}, {"label": "X3", "px": 0.5}],
                "grid_y": [{"label": "Y1", "py": Y1_PX / HEIGHT}, {"label": "Y2", "py": Y2_PX / HEIGHT}],
                "columns": columns}

    @staticmethod
    def words(*extra):
        return [w for w in plan_words() if w["text"] not in ("G1", "b1", "【S1】")] + list(extra)

    async def extract(self, columns, words, answers):
        ai = FakeAI(layout=self.layout(columns), answers=answers)
        labels, stats = LabelAnchoredExtractionService.candidate_labels(
            words, schedule_types_by_symbol(self.SCHEDULE))
        service = LabelAnchoredExtractionService(labels_per_request=150, concurrency=2)
        result = await service.extract(png(), (WIDTH, HEIGHT), words, labels, stats, ai, uuid4())
        assert result["success"] is True
        return {m["name"]: m for m in result["members"] if m["type"] == "GIR"}, result["label_reading"]

    async def test_y_girder_whose_read_ends_miss_the_grid_takes_the_supports_on_both_sides(self):
        # 縦書きの符号が X1 のすぐ脇。AI は両端を通り芯から 30 画素（1.26m）内側に答えた（吸着の幅 6 画素の外）
        words = self.words(word("G1", 92, 528, w_px=10, h_px=30))
        answers = {"G1": {"t": "GIR", "d": "Y", "a": [0.1, (Y1_PX - 30) / HEIGHT], "b": [0.1, (Y2_PX + 30) / HEIGHT]}}
        girders, reading = await self.extract(self.ALL_COLUMNS, words, answers)
        girder = girders["G1"]
        # 端の並びは今までどおり画像の上から（Y2 が上）
        assert (girder["direction"], girder["grid_x"], girder["from_grid"], girder["to_grid"]) == ("Y", "X1", "Y2", "Y1")
        assert "length_m" not in girder, "長さは通り芯の寸法の差から（画素からの長さを入れない）"
        evidence = girder["input_evidence"]
        assert evidence["ends_from_label"] == {"grid": "X1", "from": "Y2", "to": "Y1", "read_ends_m": [4.74, 1.26]}
        assert "end_check" not in evidence
        assert reading["beam_ends_by_label"] == {"decided": 1, "changed": 1, "flags": {}}

    async def test_intersection_without_a_column_is_not_a_beam_end(self):
        # Y1 の X2 に柱が無い。符号は X1〜X2 の間だが、梁は柱のある X1〜X3 に架かる（通り芯の交点でも支えが無ければ切らない）
        columns = [c for c in self.ALL_COLUMNS if c != {"x": "X2", "y": "Y1"}]
        words = self.words(word("G1", 200, Y1_PX - 8))
        answers = {"G1": {"t": "GIR", "d": "X", "a": [0.13, Y1_PX / HEIGHT], "b": [0.27, Y1_PX / HEIGHT]}}
        girders, reading = await self.extract(columns, words, answers)
        girder = girders["G1"]
        assert (girder["grid_y"], girder["from_grid"], girder["to_grid"]) == ("Y1", "X1", "X3")
        assert girder["relative_x"] == pytest.approx(-8.4) and "length_m" not in girder
        assert reading["beam_ends_by_label"]["changed"] == 1

    async def test_read_ends_on_the_supports_are_kept_and_counted_as_decided(self):
        words = self.words(word("G1", 200, Y1_PX - 8))
        answers = {"G1": {"t": "GIR", "d": "X", "a": [0.101, Y1_PX / HEIGHT], "b": [0.299, Y1_PX / HEIGHT]}}
        girders, reading = await self.extract(self.ALL_COLUMNS, words, answers)
        assert (girders["G1"]["from_grid"], girders["G1"]["to_grid"]) == ("X1", "X2")
        assert "ends_from_label" not in girders["G1"]["input_evidence"]
        assert reading["beam_ends_by_label"] == {"decided": 1, "changed": 0, "flags": {}}

    @pytest.mark.parametrize(("columns", "extra", "answers", "flags"), [
        # 片側に支えが無い（Y2 の X2・X3 に柱が無い）
        ([{"x": "X1", "y": "Y1"}, {"x": "X3", "y": "Y1"}, {"x": "X1", "y": "Y2"}],
         [word("G1", 400, Y2_PX - 8)],
         {"G1": {"t": "GIR", "d": "X", "a": [0.33, Y2_PX / HEIGHT], "b": [0.47, Y2_PX / HEIGHT]}},
         {"G1": "no_support_side"}),
        # 符号は横書き（X 方向・Y1 から 0.84m）なのに、AI は縦の線に答えた
        (None, [word("G1", 108, Y1_PX - 20)],
         {"G1": {"t": "GIR", "d": "Y", "a": [0.1, (Y1_PX - 30) / HEIGHT], "b": [0.1, (Y2_PX + 30) / HEIGHT]}},
         {"G1": "direction_disagrees"}),
        # 柱の無い X2 をはさんで、同じ区間 X1〜X3 に符号が 2 つ（どちらの梁かを決めない）
        ([c for c in ALL_COLUMNS if c != {"x": "X2", "y": "Y1"}],
         [word("G1", 200, Y1_PX - 8), word("G2", 400, Y1_PX - 8)],
         {"G1": {"t": "GIR", "d": "X", "a": [0.13, Y1_PX / HEIGHT], "b": [0.27, Y1_PX / HEIGHT]},
          "G2": {"t": "GIR", "d": "X", "a": [0.33, Y1_PX / HEIGHT], "b": [0.47, Y1_PX / HEIGHT]}},
         {"G1": "two_labels_in_span", "G2": "two_labels_in_span"}),
        # AI の端は通り芯 X2 に付いているが、X2 に柱が無い（柱の読み落としか、受ける梁の疑い）
        ([c for c in ALL_COLUMNS if c != {"x": "X2", "y": "Y1"}],
         [word("G1", 200, Y1_PX - 8)],
         {"G1": {"t": "GIR", "d": "X", "a": [0.101, Y1_PX / HEIGHT], "b": [0.299, Y1_PX / HEIGHT]}},
         {"G1": "ends_disagree"}),
    ])
    async def test_beams_that_cannot_be_decided_keep_the_read_ends_and_are_flagged(
            self, columns, extra, answers, flags):
        girders, reading = await self.extract(columns or self.ALL_COLUMNS, self.words(*extra), answers)
        assert {name: girders[name]["input_evidence"].get("end_check") for name in flags} == flags
        assert all("ends_from_label" not in girders[name]["input_evidence"] for name in flags)
        counted = reading["beam_ends_by_label"]
        assert counted["decided"] == 0 and sum(counted["flags"].values()) == len(flags)


class TestFigureSlabNotes:
    """1 枚の伏図に載る小さな図（題つきの特記の組）の床板の符号は、その図の区画にだけ当てる（描き方の知識 59・ER-DRW-40）。

    区画は実寸 m。通り芯は x 0〜10・y 0〜6。右の通り芯の外に小さな図の 2 区画（接して続く）、左の外に片持ちの 1 区画。
    頁の割合 f は実寸 20f（to_world は画素 / 50・頁は 1000 画素）。題は右の外（14, 3）。
    """

    @staticmethod
    def bays():
        from src.services.slab_bays import Bay

        return [Bay(0, 0, 5, 6, 0), Bay(5, 0, 10, 6, 1), Bay(10, 1, 12, 3, 2), Bay(10, 3, 12, 5, 3),
                Bay(-2, 0, 0, 6, 4)]

    @staticmethod
    def notes(title_box=(0.69, 0.14, 0.71, 0.16)):
        figure = {"title": "放流施設(西)基礎伏図", "title_box": list(title_box), "symbol": "FS30",
                  "source_text": "耐圧スラブは、FS30とする", "lines": ["1.基礎底は、S-036雑詳細図(2)による。"]}
        return {"default_slab": None, "beam_top": {},
                "default_slab_candidates": [{"symbol": "FS30", "source_text": "耐圧スラブは、FS30とする"},
                                            {"symbol": "FS65", "source_text": "耐圧スラブはFS65とする"}],
                "figure_slab_notes": [figure]}

    def run(self, notes, grid_extent=(0.0, 10.0, 0.0, 6.0)):
        bays = self.bays()
        members: list = []
        info = LabelAnchoredExtractionService._slabs_from_bays(
            bays, [[0.0, 0.0, 0.1, 0.1]] * len(bays), None, [], members, [], [], notes,
            to_world=(lambda px: px / 50.0, lambda py: py / 50.0), size=(1000, 1000), grid_extent=grid_extent)
        by_region = {m["input_evidence"]["bay"]["region"]: m for m in members}
        return info, by_region

    def test_small_figure_bays_take_its_note_and_the_rest_take_the_main_note(self):
        info, slabs = self.run(self.notes())
        assert {region: slabs[region]["name"] for region in slabs} == {
            0: "FS65", 1: "FS65", 2: "FS30", 3: "FS30", 4: "FS65"}, "左の外の片持ちは題から遠いので本体"
        mark = slabs[2]["input_evidence"]["default_slab"]
        assert mark["provisional"] is True and mark["figure_title"] == "放流施設(西)基礎伏図"
        assert mark["figure_notes"] == ["1.基礎底は、S-036雑詳細図(2)による。"] and slabs[2]["confidence"] == 0.4
        assert slabs[0]["confidence"] == 0.5 and "default_slab" not in slabs[0]["input_evidence"], \
            "小さな図を当てきれたので、残る 1 つは本体の読んだ既定（仮ではない）"
        assert info["default_slab_symbol"] == "FS65" and "default_slab_provisional" not in info
        assert info["figure_slab_notes"] == [{"title": "放流施設(西)基礎伏図", "symbol": "FS30", "regions": 2}]
        assert (info["slabs_figure_symbol"], info["slabs_default_symbol"], info["figure_slab_unplaced"]) == (2, 5, [])

    def test_title_nearest_to_a_bay_inside_the_grid_is_not_placed(self):
        """題に一番近い区画が通り芯の中なら、どの区画の図か決めない（今までどおり 2 通りの既定は決めない）"""
        info, slabs = self.run(self.notes(title_box=(0.24, 0.14, 0.26, 0.16)))
        assert all(m["name"] == "符号未入力" for m in slabs.values())
        assert info["figure_slab_unplaced"] == ["放流施設(西)基礎伏図"] and info["slabs_figure_symbol"] == 0

    def test_without_grid_lines_the_small_figure_is_not_placed(self):
        info, slabs = self.run(self.notes(), grid_extent=None)
        assert "FS30" not in {m["name"] for m in slabs.values()}
        assert info["figure_slab_unplaced"] == ["放流施設(西)基礎伏図"]


class TestNoListPageGridRecordAndSymbolTypes:
    """断面リストの無い伏図の読み直しの続き（T-X1 の (2)・ER-DRW-48）。

    - 読み直しが通り芯の段で止まった時は、AI の通り芯の答えの数（向きごと・形の合わない答え・0〜1 の外の位置）を
      取込の警告 W_LABEL_REREAD_FALLBACK の detail に残す（2026-11-30 第 223 回: E_GRID_NONE で止まった理由が記録から
      追えず、AI の費用 4.96 米ドルが原因の材料にならなかった）
    - 符号表に無い符号の種類は、AI の答えた種類を、同じ仲間の中でだけ符号の頭の文字の決まりに合わせる（第 222 回:
      AI が FG を大梁と答え、基礎梁 24 本が地上部に数えられた）
    """

    PIXEL_LAYOUT = {"success": True,
                    # 位置を 0〜1 でなく画素で答えた（px=100）・位置の無い線（Y2）・名前の無い線
                    "grid_x": [{"label": "X1", "px": 100}, {"label": "X2", "px": 300}, {"label": "X3", "px": 500}],
                    "grid_y": [{"label": "Y1", "py": (Y1_PX + 6) / HEIGHT}, {"label": "Y2"}, {"py": 0.4}],
                    "columns": [{"x": "X1", "y": "Y1"}]}

    async def test_grid_step_failure_keeps_the_ai_answer_counts(self):
        result = await _extract(FakeAI(layout=self.PIXEL_LAYOUT), words=no_grid_label_words())
        assert result["success"] is False and result["error_code"] == "E_GRID_NONE"
        answer = result["grid_answer"]
        assert answer["answered"]["grid_x"] == {
            "answered": 3, "usable": 0, "no_label": 0, "not_number": 0, "out_of_range": 3,
            "not_a_list": False, "largest_out_of_range": 500.0, "labels": ["X1", "X2", "X3"]}
        assert answer["answered"]["grid_y"] == {
            "answered": 3, "usable": 1, "no_label": 1, "not_number": 1, "out_of_range": 0,
            "not_a_list": False, "largest_out_of_range": None, "labels": ["Y1", "Y2"]}
        assert answer["kept"] == {"X": 0, "Y": 1} and answer["columns_answered"] == 1
        assert answer["axes_swapped"] is False and answer["names_from_drawing"] == {}
        assert answer["from_text"] == {}, "図面の文字にも記号の列が無い"

    async def test_grid_answer_that_is_not_a_list_is_counted(self):
        layout = {"success": True, "grid_x": {"X1": 0.1}, "grid_y": None, "columns": None}
        result = await _extract(FakeAI(layout=layout), words=no_grid_label_words())
        answer = result["grid_answer"]
        assert result["error_code"] == "E_GRID_NONE"
        assert answer["answered"]["grid_x"]["not_a_list"] is True and answer["answered"]["grid_x"]["answered"] == 0
        assert answer["answered"]["grid_y"]["not_a_list"] is False, "答えが無いのは形の誤りと分ける"
        assert answer["columns_answered"] == 0

    async def test_fallback_warning_carries_the_grid_answer(
            self, async_db_session, test_organization, test_user, monkeypatch):
        # 図面の文字に通り芯の記号の列が無い頁（列があれば文字で埋めて進む・ER-DRW-49）
        monkeypatch.setattr(LabelAnchoredExtractionService, "_row_from_text", staticmethod(lambda *args: []))
        result, rows, calls, ai = await TestPageWithoutSectionList()._run(
            async_db_session, test_organization, test_user, monkeypatch, TestPageWithoutSectionList.LEGACY,
            ai=FakeAI(layout=self.PIXEL_LAYOUT))
        assert result["status"] != "FAILED" and calls == ["legacy"]
        warning = next(w for w in result["warnings"] if w["code"] == "W_LABEL_REREAD_FALLBACK")
        assert warning["detail"]["error_code"] == "E_GRID_NONE"
        grid = warning["detail"]["grid_answer"]
        assert grid["answered"]["grid_x"]["out_of_range"] == 3 and grid["kept"] == {"X": 0, "Y": 1}

    @pytest.mark.parametrize("symbol, ai_type, expected", [
        ("FG12B", "GIR", "FGB"), ("FG1", "BEM", "FGB"), ("FB3", "GIR", "FGB"), ("【FG2】", "GIR", "FGB"),
        ("G1", "BEM", "GIR"), ("b1", "GIR", "BEM"), ("CG1", "BEM", "GIR"),
        ("F1", "COL", "FND"), ("C2", "FND", "COL"),
        # 仲間が違う・表に無い頭の文字・AI が種類を答えない時は AI のまま
        ("FG1", "SLB", "SLB"), ("FS1", "FGB", "FGB"), ("W1", "GIR", "GIR"),
        ("FP1", "COL", "COL"), ("FP12", "FND", "FND"), ("Q1", "GIR", "GIR"), ("FG1", None, None),
    ])
    def test_symbol_prefix_corrects_the_ai_type_within_the_same_family(self, symbol, ai_type, expected):
        from src.services.label_anchored_extraction_service import type_by_symbol_prefix
        assert type_by_symbol_prefix(symbol, ai_type) == expected

    async def test_no_list_page_takes_the_foundation_beam_type_from_the_symbol(self):
        words = [w if w["text"] != "G1" else {**w, "text": "FG1"} for w in plan_words()]
        g1 = {"t": "GIR", "d": "X", "a": [0.103, (Y1_PX + 3) / HEIGHT], "b": [0.297, (Y1_PX - 2) / HEIGHT]}
        labels, stats = LabelAnchoredExtractionService.candidate_labels(words, {})
        service = LabelAnchoredExtractionService(labels_per_request=150, concurrency=2)
        result = await service.extract(png(), (WIDTH, HEIGHT), words, labels, stats,
                                       FakeAI(answers={"FG1": g1}), uuid4())
        assert result["success"], result
        types = {m["name"]: m["type"] for m in result["members"] if m["type"] != "COL"}
        assert types["FG1"] == "FGB" and types["b1"] == "BEM" and types["S1"] == "SLB"
        reading = result["label_reading"]
        assert reading["types_from_symbol_prefix"] == {"FG1": "GIR→FGB"}
        assert reading["types_from_symbol_prefix_count"] == 1

    async def test_schedule_type_still_wins_over_the_symbol_prefix(self):
        """符号表に種類がある符号は、今までどおり符号表の種類（頭の文字の決まりは符号表に無い符号だけ）"""
        result = await _extract(FakeAI())
        types = {m["name"]: m["type"] for m in result["members"]}
        assert types["G1"] == "GIR" and result["label_reading"]["types_from_symbol_prefix"] == {}


class TestGridFromLabelRowsWhenTheAiAnswersNone:
    """AI が通り芯を 2 本未満しか答えなかった向きは、図面の文字の記号の列だけで読む（T-X1 の (2)・ER-DRW-49）。

    2026-12-01 第 224 回: イエローハットの基礎伏図で、AI が通り芯を縦 0・横 0・柱の交点 0 で答え（応答は切れて
    おらず形も合っていた）、読み直しが 2 回続けて通り芯の段で止まった。図面の文字には記号の列（下端に Y1〜Y4、
    左端に X1〜X7）があり、AI の答え無しで 10 の間が全部同じ比（31.76mm/画素）で合った。
    """
    STEP = 6000 / MM_PER_PIXEL
    SIZE = (WIDTH, HEIGHT)

    @classmethod
    def words(cls, *extra):
        """X1〜X3 が横の線（記号は左端の列）・Y1・Y1a・Y2 が縦の線（記号は下端の行）の図の文字"""
        return [
            word("X1", 40, 600.0), word("X2", 40, 600.0 - cls.STEP), word("X3", 40, 600.0 - 2 * cls.STEP),
            word("Y1", 100, 700), word("Y1a", 100 + 2400 / MM_PER_PIXEL, 700), word("Y2", 300, 700),
            word("2,400", 130, 660), word("6,000", 230, 660),
            word("6,000", 60, 600.0 - cls.STEP / 2), word("6,000", 60, 600.0 - 1.5 * cls.STEP),
            *extra,
        ]

    def test_both_directions_are_read_from_the_label_rows(self):
        x, y, record = LabelAnchoredExtractionService.lines_from_text([], [], self.words(), self.SIZE)
        assert record == {"X": ["Y1", "Y1a", "Y2"], "Y": ["X3", "X2", "X1"]}
        assert [label for label, _ in x] == ["Y1", "Y1a", "Y2"]
        assert [pixel for _, pixel in x] == pytest.approx([100.0, 100 + 2400 / MM_PER_PIXEL, 300.0])
        assert [label for label, _ in y] == ["X3", "X2", "X1"]
        grid = LabelAnchoredExtractionService.grid_lines(x, y, self.words(), self.SIZE)
        assert grid is not None
        assert grid[2]["mm_per_pixel"] == pytest.approx(MM_PER_PIXEL, rel=1e-3)
        assert grid[2]["supporting_spans"] == grid[2]["spans"] == 4

    def test_a_direction_the_ai_answered_is_kept(self):
        answered = [("Y1", 101.0), ("Y2", 299.0)]
        x, y, record = LabelAnchoredExtractionService.lines_from_text(answered, [("X1", 600.0)], self.words(), self.SIZE)
        assert x == answered and "X" not in record
        assert record == {"Y": ["X3", "X2", "X1"]}

    def test_member_symbols_and_schedule_symbols_are_not_grid_labels(self):
        """部材の符号の頭の文字（F・G・C など）の列と、符号表にある符号の列は通り芯にしない"""
        drawing = [w for w in self.words() if not w["text"].startswith("X")] + [
            word("F1", 40, 600.0), word("F2", 40, 600.0 - self.STEP), word("F3", 40, 600.0 - 2 * self.STEP),
            word("P1", 500, 600.0), word("P2", 500, 600.0 - self.STEP)]
        x, y, record = LabelAnchoredExtractionService.lines_from_text([], [], drawing, self.SIZE, {"P1", "P2"})
        assert y == [] and "Y" not in record
        x, y, record = LabelAnchoredExtractionService.lines_from_text([], [], drawing, self.SIZE)
        assert [label for label, _ in y] == ["P2", "P1"], "符号表に無ければ頭の文字のそろった列として読む"

    def test_a_row_whose_numbers_are_out_of_order_or_repeat_is_not_grid(self):
        shuffled = [word("Y2", 100, 700), word("Y1", 160, 700), word("Y3", 300, 700)]
        assert LabelAnchoredExtractionService._row_from_text(shuffled, self.SIZE, "X", set()) == []
        repeated = [word("Y1", 100, 700), word("Y2", 160, 700), word("Y2", 300, 700)]
        assert LabelAnchoredExtractionService._row_from_text(repeated, self.SIZE, "X", set()) == []

    def test_the_two_directions_do_not_share_labels(self):
        """縦の線に使った記号は、横の線の列にしない（同じ記号が左右の端と上下の端に書かれた図）"""
        drawing = [word("Y1", 100, 700), word("Y2", 300, 700),
                   word("Y1", 40, 600.0), word("Y2", 40, 600.0 - self.STEP)]
        x, y, record = LabelAnchoredExtractionService.lines_from_text([], [], drawing, self.SIZE)
        assert record == {"X": ["Y1", "Y2"]} and y == []

    async def test_extract_goes_past_the_grid_step_and_records_the_text_rows(self):
        layout = {"success": True, "grid_x": [], "grid_y": [], "columns": []}
        ai = FakeAI(layout=layout)
        result = await _extract(ai)
        assert ai.label_calls, "通り芯を文字で読み、符号の読取まで進んだ"
        # 柱の交点の答えが無いので次の段（柱）で止まるが、通り芯の段は文字で越える
        assert result["error_code"] != "E_GRID_NONE"
        assert result["error_code"] == "E_LABEL_READING_NO_COLUMNS"
