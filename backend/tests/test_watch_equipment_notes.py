"""設備基礎の注記の寸法（2026-11-22 第 72 回・C5 の設備基礎の寸法を聞く場所）: 合成の語で、読む・まとめる・質問に添える。

意匠の平面詳細図は「設備基礎」の語の下の行に「600x600xH600」（幅×奥行×高さ mm）や「H200」を書く（描き方の知識 46）。
顧客の図面は使わない（岐阜の実の図面での確かめは docs/verification の記録）。
"""
from src.services.watches.drawing_words import (
    EQUIPMENT_READER, equipment_notes, equipment_suggestions, page_record, spec_text,
)

H = 0.01   # 語の高さ（頁に対する割合）


def word(text, x, y, w=0.04):
    return {"text": text, "bbox_2d": [x, y, x + w, y + H]}


def test_the_spec_on_the_line_below_the_head_word_is_read_with_its_place():
    notes = equipment_notes([word("設備基礎", 0.50, 0.30), word("600x600xH600", 0.49, 0.312, 0.06)])
    assert notes == [[600, 600, 600, 0.52, 0.305]]


def test_height_only_full_width_and_inline_specs_are_read():
    assert [n[:3] for n in equipment_notes([word("設備基礎", 0.1, 0.1), word("H200", 0.1, 0.112)])] == [[None, None, 200]]
    # 全角は NFKC でそろえる・桁区切りのカンマは外す
    assert [n[:3] for n in equipment_notes([word("機械基礎", 0.1, 0.1), word("１，２００×８００×Ｈ１５０", 0.1, 0.112)])] \
        == [[1200, 800, 150]]
    assert [n[:3] for n in equipment_notes([word("設備基礎500x1300xH600", 0.1, 0.1, 0.12)])] == [[500, 1300, 600]]


def test_words_that_are_not_the_note_of_this_head_are_not_taken():
    # 遠い行（3 行より下）・横に離れた語・寸法線の数（x も H も無い）・注記の文・長い見出しの下の仕様の文
    assert equipment_notes([word("設備基礎", 0.1, 0.1), word("600x600xH600", 0.1, 0.14)]) == []
    assert equipment_notes([word("設備基礎", 0.1, 0.1), word("600x600xH600", 0.3, 0.112)]) == []
    assert equipment_notes([word("設備基礎", 0.1, 0.1), word("1,800", 0.1, 0.112)]) == []
    assert equipment_notes([word("印は、設備基礎を示す", 0.1, 0.1), word("H600", 0.1, 0.112)]) == []
    assert equipment_notes([word("B,L,H寸法は設備基礎による", 0.1, 0.1), word("H600", 0.1, 0.112)]) == []
    assert equipment_notes([word("屋内設備機械基礎(ベタ基礎)", 0.1, 0.1, 0.2), word("H150", 0.1, 0.112)]) == []
    # 下の行に次の注記の頭があれば、その下の寸法は次の注記の物（自分は寸法なし＝残さない）
    notes = equipment_notes([word("設備基礎", 0.1, 0.1), word("設備基礎", 0.1, 0.112), word("H300", 0.1, 0.123)])
    assert [n[:3] for n in notes] == [[None, None, 300]] and notes[0][4] > 0.11


def test_the_page_record_keeps_the_notes_only_when_found():
    record = page_record([word("設備基礎", 0.5, 0.3), word("600x600xH600", 0.49, 0.312, 0.06)])
    plain = page_record([word("設備基礎（別紙）", 0.5, 0.3, 0.1)])
    assert record is not None and plain is not None
    assert record["cues"] == ["equipment_base"] and record["equipment"] == [[600, 600, 600, 0.52, 0.305]]
    assert "equipment" not in plain


def test_suggestions_group_by_size_count_notes_and_name_drawings_read_before_the_notes():
    drawings = [{"id": "a", "filename": "意匠図.pdf"}, {"id": "s", "filename": "構造図.pdf"}]
    records = {
        "a": {"equipment_reader": EQUIPMENT_READER, "pages": {
            "57": {"equipment": [[600, 600, 600, 0.1, 0.1]]},
            "62": {"equipment": [[600, 600, 600, 0.1, 0.1], [600, 600, 600, 0.2, 0.1], [None, None, 200, 0.3, 0.3]]},
            "58": {"equipment": [[500, 1300, 600, 0.1, 0.1], "壊れた値"]}}},
        "s": {"pages": {"64": {"cues": ["equipment_base"]}}},     # 寸法を読む前の記録（版は同じ・印が無い）
    }
    found = equipment_suggestions(records, drawings)
    assert [(spec_text(s), s["notes"], s["places"]) for s in found["specs"]] == [
        ("600×600×H600", 3, [("意匠図.pdf", 57), ("意匠図.pdf", 62)]),
        ("500×1300×H600", 1, [("意匠図.pdf", 58)]),
        ("H200", 1, [("意匠図.pdf", 62)]),
    ]
    assert found["unread"] == ["構造図.pdf"]
