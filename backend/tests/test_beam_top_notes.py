"""括弧つきの梁の符号の拾い方と、梁の天端の注記の読み（2026-11-13・括弧つきの梁）。顧客の図面は使わない。

守りたいこと:
- 括弧が符号と別の語に分かれていても拾う: 横書き（左右）・縦書き（上下。上から読む図面と下から読む図面の両方）・
  縦に並んだ 2 つの符号の間で「><」が 1 語にまとまった並び。見た目の同じ括弧（〈〉と＜＞・《》と≪≫）は同じ種類
- 片方だけの括弧・離れた括弧・注記の文の中の括弧は、括弧つきの符号にしない（推測しない）
- 天端の注記を基準つきで読む: FL・SGL・GL・SL と注記の関係（「1FL = SGL+150」「設計GL=1FL-300」「SL=FL-25」）。
  岐阜と違う書き方（GL の基準と ( ) の例外・番号の無い FL と 〔 〕・符号を名指しした決まり・凡例の深さ・水勾配）も、
  読めた決まりか、読めなかった文として残る（黙って消えない）
- 取込も同じ部品で括弧を拾う（縦書きの括弧つきの符号に既定の天端を入れない）
"""
import pytest

from src.services.drawing_text_reading import (
    beam_top_notes, bracket_glyph_words, bracketed_labels, bracketed_symbols, datum_elevation, label_brackets,
)


def word(text, x0, y0, x1, y1):
    return {"text": text, "bbox_2d": [x0, y0, x1, y1]}


def horizontal(x, y, symbol, opening="【", closing="】"):
    """横書きの符号と、左右に別の語として入った括弧"""
    return [word(opening, x - 0.006, y, x - 0.0015, y + 0.0066), word(symbol, x, y, x + 0.007, y + 0.0066),
            word(closing, x + 0.0082, y, x + 0.0128, y + 0.0066)]


def vertical(x, y, symbol, opening="【", closing="】", upward=True):
    """縦書きの符号（高さ 0.0131）。upward は下から上へ読む向き（開き括弧が符号の下・閉じ括弧が上。岐阜の基礎伏図）"""
    below, above = (opening, closing) if upward else (closing, opening)
    return [word(above, x, y - 0.0066, x + 0.0046, y), word(symbol, x, y, x + 0.0046, y + 0.0131),
            word(below, x, y + 0.0131, x + 0.0046, y + 0.0197)]


def note(text, y):
    return word(text, 0.70, y, 0.70 + 0.006 * len(text), y + 0.006)


@pytest.mark.parametrize("words, expected", [
    (horizontal(0.30, 0.40, "FB3"), {"【】": {"FB3": 1}}),
    (vertical(0.50, 0.50, "FG4B"), {"【】": {"FG4B": 1}}),
    (vertical(0.50, 0.50, "FG1B", "≪", "≫", upward=False), {"≪≫": {"FG1B": 1}}),
    (horizontal(0.30, 0.40, "B1A", "〈", "〉"), {"<>": {"B1A": 1}}),          # 〈〉は＜＞と同じ種類
    (vertical(0.20, 0.30, "FG3A", "《", "》"), {"≪≫": {"FG3A": 1}}),          # 《》は≪≫と同じ種類
    ([word("<b80>", 0.3, 0.3, 0.32, 0.307)], {"<>": {"b80": 1}}),             # 1 語に入った括弧
    ([word("[sb35]", 0.3, 0.3, 0.33, 0.307)], {"[]": {"sb35": 1}}),
])
def test_brackets_split_into_their_own_words_are_found(words, expected):
    assert bracketed_symbols(words) == expected


def test_closing_and_opening_merged_between_two_vertical_labels():
    """縦に並んだ 2 つの符号の間では「><」が 1 語に入る（岐阜の 2 階伏図の <b50><b50>）。両方を括弧つきにする"""
    x = 0.3257
    words = [word("<", x, 0.3968, x + 0.0046, 0.4033), word("b50", x, 0.3869, x + 0.0046, 0.3968),
             word("><", x, 0.3765, x + 0.0046, 0.3869), word("b50", x, 0.3667, x + 0.0046, 0.3765),
             word(">", x, 0.3601, x + 0.0046, 0.3667)]
    assert bracketed_symbols(words) == {"<>": {"b50": 2}}


@pytest.mark.parametrize("words", [
    [word("【", 0.294, 0.40, 0.2985, 0.4066), word("FB3", 0.30, 0.40, 0.307, 0.4066)],           # 片方だけ
    [word("【", 0.27, 0.40, 0.2746, 0.4066), word("FB3", 0.30, 0.40, 0.307, 0.4066),
     word("】", 0.33, 0.40, 0.3346, 0.4066)],                                                   # 離れた括弧
    [word("【", 0.294, 0.40, 0.2985, 0.4066), word("FB3", 0.30, 0.40, 0.307, 0.4066),
     word(">", 0.3082, 0.40, 0.3128, 0.4066)],                                                  # 種類が合わない
    horizontal(0.30, 0.40, "S15"),                                                             # 床板（梁でない）
    [note("【", 0.80), note("】付き符号の梁天端は、SGL-500とする。", 0.80)],                     # 注記の文の中の括弧
])
def test_unpaired_far_mismatched_or_non_beam_brackets_are_not_counted(words):
    assert bracketed_labels(words) == []


def test_label_position_is_the_centre_of_the_symbol_word():
    """位置は符号の語の中心（取込が部材の記録に残す符号の文字の位置と同じ）。見張りが部材と突き合わせる"""
    (label,) = bracketed_labels(vertical(0.50, 0.50, "FG4B"))
    assert label == {"k": "【】", "s": "FG4B", "x": round((0.5 + 0.5046) / 2, 4), "y": round((0.5 + 0.5131) / 2, 4)}
    assert label_brackets("FG4B", [0.5, 0.5, 0.5046, 0.5131], bracket_glyph_words(vertical(0.50, 0.50, "FG4B"))) == "【】"


def notes_of(*lines):
    return beam_top_notes([note(text, 0.1 + i * 0.02) for i, text in enumerate(lines)])


def test_foundation_notes_written_from_the_ground_level():
    """岐阜の基礎伏図の書き方（地盤 SGL を基準。「‐」は U+2010 の揺れも読む）"""
    notes = notes_of("1FL = SGL+150", "基礎梁天端は、SGL‐250とする。", "【 】付き符号の梁天端は、SGL-500とする。",
                     "< >付き符号の梁天端は、SGL-10とする。", "≪ ≫付き符号の梁天端は、SGL-200とする。")
    assert notes["default"] == [{"subject": "基礎梁", "datum": "SGL", "offset_m": -0.25, "text": "基礎梁天端は、SGL-250"}]
    assert {k: (v["datum"], v["offset_m"]) for k, v in notes["brackets"].items()} == {
        "【】": ("SGL", -0.5), "<>": ("SGL", -0.01), "≪≫": ("SGL", -0.2)}
    floors = {"基礎": -0.4, "1F": 0.0}
    sgl = datum_elevation("SGL", notes["relations"], floors)
    assert sgl == -0.15
    assert round(sgl - 0.5 - floors["基礎"], 4) == -0.25          # 【 】の天端は基礎の床から −0.25m


@pytest.mark.parametrize("lines, expected", [
    # 岐阜と違う書き方 1: 設計 GL を基準にした特記なき限りの決まりと、( ) の例外
    (("特記なき限り、梁天端は、GL-200とする。", "( )付き符号の梁天端は、GL-500とする。", "設計GL=1FL-300"),
     {"default": ("GL", -0.2), "brackets": {"()": ("GL", -0.5)}, "GL": -0.3}),
    # 岐阜と違う書き方 2: 番号の無い FL（その階）と 〔 〕 の例外
    (("梁天端は、FL-50とする（特記なき限り）。", "〔 〕付き符号の梁天端は、FL-300とする。"),
     {"default": ("FL", -0.05), "brackets": {"〔〕": ("FL", -0.3)}}),
    # 岐阜と違う書き方 3: 符号を名指しした天端と、番号の無い SL の関係（公開環境の基準の案件の図面の大庇伏図の形）
    (("・梁天端はcb150a:2SL-450", "cb150b:2SL-280(元端)", "・SL=FL-25とする。"),
     {"symbols": {"cb150a": ("2SL", -0.45), "cb150b": ("2SL", -0.28)}, "2SL": 3.475}),
])
def test_notes_written_differently_from_gifu_are_read(lines, expected):
    notes = notes_of(*lines)
    if "default" in expected:
        assert [(r["datum"], r["offset_m"]) for r in notes["default"]] == [expected["default"]]
    if "brackets" in expected:
        assert {k: (v["datum"], v["offset_m"]) for k, v in notes["brackets"].items()} == expected["brackets"]
    if "symbols" in expected:
        assert {r["symbol"]: (r["datum"], r["offset_m"]) for r in notes["symbols"]} == expected["symbols"]
    floors = {"1F": 0.0, "2F": 3.5}
    if "GL" in expected:
        assert datum_elevation("GL", notes["relations"], floors) == expected["GL"]
    if "2SL" in expected:
        assert datum_elevation("2SL", notes["relations"], floors) == expected["2SL"]
    assert "unparsed" not in notes


@pytest.mark.parametrize("lines, field, kind", [
    (("< >付き符号の梁天端は、水勾配による。",), "bracket_texts", "<>"),               # 数値でない括弧の決まり
    (("FG2 h-200", "設計GLからの地中梁天端深さ"), "unparsed", None),                  # 凡例の深さ（読めない形）
    (("大梁および小梁天端は、水勾配による。",), "unparsed", None),
    (("2.基礎梁天端は、S-036雑詳細図(2)による。",), "unparsed", None),
    (("梁天端は、GL-200とする。", "梁天端は、GL-300とする。"), "default", None),        # 2 通り（見張りが聞く）
])
def test_notes_that_cannot_be_read_as_numbers_are_kept_as_text(lines, field, kind):
    notes = notes_of(*lines)
    assert field in notes, notes
    if kind:
        assert kind in notes[field]


def test_steel_beam_tops_are_not_reported_as_unread():
    """鉄骨梁の天端は型枠の対象外なので、読めなかった注記に入れない"""
    assert "unparsed" not in notes_of("1.鉄骨梁天端は、2FL+2,330とする。", "鉄骨梁天端=4FL-750床無し範囲")


def test_datum_that_cannot_be_resolved_is_none():
    assert datum_elevation("SGL", [], {"1F": 0.0}) is None
    assert datum_elevation("3SL", [{"left": "SL", "right": "2FL", "offset_m": -0.025}], {"3F": 7.0}) is None
    assert datum_elevation("FL", [], {}, own=4.5) == 4.5
    assert datum_elevation("RFL", [], {"RF": 18.5}) == 18.5


def test_the_import_uses_the_same_bracket_reading():
    """取込の符号の候補も、別の語に分かれた縦書きの括弧を拾い、括弧つきの符号として天端の決まりを引く"""
    from src.services.drawing_text_reading import beam_top_is_special, plan_notes
    from src.services.label_anchored_extraction_service import LabelAnchoredExtractionService

    words = vertical(0.50, 0.50, "FG4B") + vertical(0.60, 0.50, "FG1B", "≪", "≫") + [word("FG1", 0.7, 0.5, 0.707, 0.507)]
    labels, _stats = LabelAnchoredExtractionService.candidate_labels(words, {"FG4B": {"FGB"}, "FG1B": {"FGB"}, "FG1": {"FGB"}})
    assert {label.symbol: label.text for label in labels} == {"FG4B": "【FG4B】", "FG1B": "≪FG1B≫", "FG1": "FG1"}
    rules = plan_notes([note("【 】付き符号の梁天端は、SGL-500とする。", 0.8), note("≪ ≫付き符号の梁天端は、SGL-200とする。", 0.82)])
    # SGL の決まりは取込では数値にできない（階の高さとの関係が要る）→ 既定の天端を入れず、人が決める印にする
    assert beam_top_is_special(rules, "【FG4B】") and beam_top_is_special(rules, "≪FG1B≫")
    assert not beam_top_is_special(rules, "FG1")
