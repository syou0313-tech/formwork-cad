"""値の契約（services/value_contract.py・2026-11-25 読取のハーネス 段 1 の (1)・作業指示書 W4）

固定する仕様:
- 値は裸の数で渡さない。状態は 記載・導出・答え・既定（名前つき）・不明 のどれか
- 不明は値を持たず、理由を持つ。0 は値であり、不明の代わりに使わない
- AI の出力の型に頼らず、型・単位・範囲・枠・和の内訳をアプリの側で検査する。通らない答えは捨てずに「不明」＋候補として受ける
- 根拠（資料・頁・文字・枠）の欠けた記載は不明として受ける（strict）。古い記録は値のまま、欠けを gaps に残す（strict=False）
"""
import math

from pydantic import ValidationError
import pytest

from src.services.value_contract import (
    CONTRACT_VERSION, STATES, ContractValue, PageBox, ValueSource, accept, unknown,
)

BOX = {"left": 100, "top": 200, "right": 160, "bottom": 220, "page_width": 2339, "page_height": 1654}
SOURCE = {"drawing_id": "d1", "page": 1, "figure_id": "A", "box": BOX, "text": "150+600"}


def stated(**over):
    return {"field": "height", "value": 0.75, "unit": "m", "state": "stated", "source": SOURCE, **over}


class TestStates:
    def test_five_states_and_a_version(self):
        assert [code for code, _label in STATES] == ["stated", "derived", "answer", "default", "unknown"]
        assert [label for _code, label in STATES] == ["記載", "導出", "答え", "既定", "不明"]
        assert accept(stated()).version == CONTRACT_VERSION

    def test_unknown_has_no_value_and_a_reason(self):
        found = unknown("level", "高さの注記が読めない")
        assert (found.state, found.value, found.known, found.reasons) == ("unknown", None, False, ["高さの注記が読めない"])
        with pytest.raises(ValidationError):
            ContractValue(field="level", unit="m", state="unknown", value=0.0, reasons=["読めない"])
        with pytest.raises(ValidationError):
            ContractValue(field="level", unit="m", state="unknown")           # 理由の無い不明は作れない

    def test_known_states_need_a_value(self):
        for state in ("stated", "derived", "answer", "default"):
            with pytest.raises(ValidationError):
                ContractValue(field="height", unit="m", state=state, value=None, default_name="既定: x")

    def test_default_needs_its_name(self):
        assert accept({"field": "level", "value": 0.0, "unit": "m", "state": "default", "reference": "top", "datum": "floor",
                       "default_name": "既定: 梁の天端は、階の床の高さ"}).known
        bare = accept({"field": "level", "value": 0.0, "unit": "m", "state": "default", "reference": "top", "datum": "floor"})
        assert (bare.state, bare.value) == ("unknown", None)
        assert "既定の名前がありません" in bare.reasons
        assert bare.candidates[0].value == 0.0          # 捨てない

    def test_zero_is_a_value_not_unknown(self):
        level = accept({"field": "level", "value": 0.0, "unit": "m", "state": "stated", "reference": "top", "datum": "floor",
                        "source": {**SOURCE, "text": "1FL±0"}})
        assert (level.state, level.value) == ("stated", 0.0)
        assert accept(stated(value=0.0)).state == "unknown"          # 寸法の 0 は「入っていない」


class TestChecks:
    @pytest.mark.parametrize("value", [True, "0.75", math.nan, math.inf, -0.4, 800, [0.75], {"v": 1}])
    def test_type_and_range_are_checked_here(self, value):
        found = accept(stated(value=value))
        assert (found.state, found.value) == ("unknown", None)
        assert found.reasons

    def test_out_of_range_number_stays_as_a_candidate(self):
        found = accept(stated(value=800))                 # ミリをメートルとして答えた形
        assert [item.value for item in found.candidates] == [800]
        assert accept(stated(value=math.nan)).candidates == []       # 数でない物は候補にもしない
        assert "数ではない" in " ".join(accept(stated(value=math.nan)).reasons)

    def test_unit_must_match_the_field(self):
        assert accept(stated(unit="mm")).state == "unknown"
        with pytest.raises(ValueError):
            accept(stated(field=""))

    @pytest.mark.parametrize("missing", ["drawing_id", "page", "box", "text"])
    def test_a_stated_value_without_evidence_is_unknown(self, missing):
        source = {key: item for key, item in SOURCE.items() if key != missing}
        found = accept(stated(source=source))
        assert (found.state, found.value) == ("unknown", None)
        assert [item.value for item in found.candidates] == [0.75]
        old = accept(stated(source=source), strict=False)            # 古い記録は値のまま、欠けを残す
        assert (old.state, old.value, old.gaps) == ("stated", 0.75, [missing])

    def test_blank_text_is_no_text(self):
        assert accept(stated(source={**SOURCE, "text": "  "})).state == "unknown"

    def test_text_is_kept_as_read(self):
        assert accept(stated(source={**SOURCE, "text": " 150 + 600 "})).source.text == " 150 + 600 "

    def test_derived_needs_its_inputs_and_answer_needs_a_person(self):
        derived = {"field": "width", "value": 9.5, "unit": "m", "state": "derived", "rule": "通り芯の間の長さ"}
        assert accept(derived).state == "unknown"
        assert accept({**derived, "derived_from": [{"name": "通り芯", "text": "X1〜X2"}]}).state == "derived"
        answer = {"field": "width", "value": 9.5, "unit": "m", "state": "answer"}
        assert accept(answer).state == "unknown"
        assert accept({**answer, "answered_by": "u1", "answered_at": "2026-11-25T06:00:00+09:00"}).state == "answer"
        assert accept(answer, strict=False).gaps == ["answered_by", "answered_at"]

    def test_level_needs_value_line_and_side(self):
        """高さは「値・どの線から・上端か下端か」の 3 つがそろわなければ不明（段 0 の決まり 6）"""
        level = stated(field="level", value=-0.2)
        assert accept({**level, "reference": "top", "datum": "floor"}).state == "stated"
        assert accept({**level, "reference": "top"}).state == "unknown"
        assert accept({**level, "datum": "floor"}).state == "unknown"
        assert accept({**level, "reference": "top"}, strict=False).gaps == ["datum"]

    def test_parts_must_add_up(self):
        parts = [{"value": 0.15, "text": "150"}, {"value": 0.6, "text": "600"}]
        assert [item.value for item in accept(stated(parts=parts)).parts] == [0.15, 0.6]
        wrong = accept(stated(value=0.6, parts=parts))        # 読みの片方だけを値にした形（せいの和の読み違い）
        assert (wrong.state, [item.value for item in wrong.candidates]) == ("unknown", [0.6])
        assert "和が合わない" in " ".join(wrong.reasons)
        assert [item.value for item in wrong.parts] == [0.15, 0.6]

    def test_parts_beyond_numbers_do_not_raise(self):
        found = accept(stated(parts=[{"value": 1e308}, {"value": 1e308}]))
        assert found.state == "unknown" and "和が合わない" in " ".join(found.reasons)
        mark = {"field": "mark", "value": "FG1", "unit": "text", "state": "stated", "source": SOURCE, "parts": [{"value": 0.1}]}
        assert accept(mark).state == "unknown"

    def test_field_name_is_the_callers_duty(self):
        with pytest.raises(ValueError, match="項目の名前"):
            accept(stated(field="x" * 65))

    def test_text_fields(self):
        mark = {"field": "mark", "value": "FG1", "unit": "text", "state": "stated", "source": SOURCE}
        assert accept(mark).value == "FG1"
        assert accept({**mark, "value": " "}).state == "unknown"
        assert accept({**mark, "value": 1}).state == "unknown"


class TestCandidates:
    def test_all_candidates_are_kept(self):
        found = accept(stated(candidates=[{"value": 0.6, "note": "せいの下の段"}, {"value": 0.75, "source": SOURCE}]))
        assert found.state == "stated" and [item.value for item in found.candidates] == [0.6, 0.75]

    def test_broken_candidates_are_counted_not_hidden(self):
        found = accept(stated(candidates=[{"value": None}, {"value": 0.6}, 3]))
        assert (found.state, [item.value for item in found.candidates]) == ("stated", [0.6])
        assert found.dropped_candidates == 2

    def test_unreadable_text_is_kept_as_read(self):
        found = accept(stated(value="約750"))             # 数でない答えも、読んだままを候補に残す
        assert (found.state, [item.value for item in found.candidates]) == ("unknown", ["約750"])

    def test_overflow_is_counted(self):
        found = accept(stated(value=0.6, source={}, candidates=[{"value": i + 1} for i in range(130)]))
        assert (len(found.candidates), found.dropped_candidates) == (128, 3)      # 候補 130 ＋ 採用しなかった答え 1

    def test_an_unknown_answer_keeps_its_own_reason(self):
        found = accept({"field": "level", "unit": "m", "state": "unknown", "value": 0.0, "reasons": ["注記が無い"]})
        assert (found.state, found.value, found.reasons) == ("unknown", None, ["注記が無い", "不明の値は持てない"])
        assert [item.value for item in found.candidates] == [0.0]

    def test_a_value_that_becomes_unknown_is_first_and_not_doubled(self):
        found = accept(stated(value=0.6, source={}, candidates=[{"value": 0.75}]))
        assert [item.value for item in found.candidates] == [0.6, 0.75]


class TestPlace:
    def test_box_is_in_absolute_pixels_of_the_uncropped_page(self):
        box = PageBox(**BOX)
        assert (box.space, box.rotation) == ("page_px", 0)
        for wrong in ({"left": 160, "right": 100}, {"right": 3000}, {"top": -1}, {"rotation": 45}, {"page_width": None},
                      {"left": math.nan}, {"left": True}):
            with pytest.raises(ValidationError):
                PageBox(**{**BOX, **wrong})

    def test_old_ratio_boxes_are_named_as_ratio(self):
        assert PageBox(space="page_ratio", left=0.1, top=0.1, right=0.2, bottom=0.2).page_width is None
        with pytest.raises(ValidationError):
            PageBox(space="page_ratio", left=0.1, top=0.1, right=1.2, bottom=0.2)

    def test_out_of_page_box_makes_the_value_unknown(self):
        found = accept(stated(source={**SOURCE, "box": {**BOX, "right": 99999}}))
        assert found.state == "unknown" and [item.value for item in found.candidates] == [0.75]
        assert found.source.text == "150+600"          # 読めた文字は残す

    def test_page_is_a_positive_whole_number(self):
        for page in (0, -1, 1.5, True, "1"):
            with pytest.raises(ValidationError):
                ValueSource(drawing_id="d1", page=page)


class TestShape:
    def test_round_trip(self):
        found = accept(stated(parts=[{"value": 0.15}, {"value": 0.6}], candidates=[{"value": 0.6}]))
        assert ContractValue.model_validate(found.model_dump(mode="json")) == found

    def test_payload_is_not_changed_and_extra_keys_are_refused(self):
        payload = stated()
        before = repr(payload)
        accept(payload)
        assert repr(payload) == before
        found = accept(stated(confidence=0.99))      # AI の自己申告の確信度は契約に入れない
        assert found.state == "unknown" and "confidence" in " ".join(found.reasons)
