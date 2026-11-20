"""梁の天端の見張り（2026-11-13・括弧つきの梁）。わざと作った小さな図の文字で確かめる（顧客の図面は使わない）。

守りたいこと:
- 括弧つきの梁は、注記の括弧の決まり（基準つき）で天端を出し、違えば「直す」の候補にする。括弧の無い梁は既定の決まり
- 同じ符号が括弧つきと括弧なしの両方で使われても、符号の文字の位置で 1 本ずつ突き合わせる（括弧なしの方は直さない）
- 決まらない梁は聞く（数値でない決まり・基準が解けない・位置の無い部材・読めなかった注記で既定の高さのまま）。
  人が高さを入れ直した梁は、決まらない側では聞かない
- 岐阜と違う書き方でも、黙って既定の高さのままにならない（直すか聞くかのどちらか）
- 図面の文字を読んでいない図面・文字の無い頁は「取れない範囲」として確かめた項目に出す
"""
import pytest

from src.services.watches.beam_tops import beam_tops
from src.services.watches.drawing_words import page_record

FLOORS = [{"id": "f-base", "name": "基礎", "elevation": -0.4}, {"id": "f-1", "name": "1F", "elevation": 0.0},
          {"id": "f-2", "name": "2F", "elevation": 3.5}, {"id": "f-3", "name": "3F", "elevation": 7.0}]
DRAWINGS = [{"id": "d1", "filename": "構造図.pdf", "page_roles": []}]


def word(text, x0, y0, x1, y1):
    return {"text": text, "bbox_2d": [x0, y0, x1, y1]}


def label(symbol, x, y, kind=None, upward=True):
    """符号の語（縦書き）と、括弧（別の語）。戻り値は (語の一覧, 符号の文字の中心)"""
    box = (x, y, x + 0.0046, y + 0.0131)
    words = [word(symbol, *box)]
    if kind:
        below, above = (kind[0], kind[1]) if upward else (kind[1], kind[0])
        words += [word(above, x, y - 0.0066, x + 0.0046, y), word(below, x, y + 0.0131, x + 0.0046, y + 0.0197)]
    return words, (round((box[0] + box[2]) / 2, 5), round((box[1] + box[3]) / 2, 5))


def notes(*lines):
    return [word(text, 0.70, 0.05 + i * 0.02, 0.70 + 0.006 * len(text), 0.056 + i * 0.02) for i, text in enumerate(lines)]


def beam(name, at, *, floor="f-base", top=0.0, kind="FGB", default=True, review_top=None, page=1, number=0):
    """部材の行（見張りが読む形）。default は取込が既定の高さを入れた印（level.assumed）"""
    read = 0.0 if default else top
    return {"id": f"m-{name}-{number}", "type": kind, "name": name, "floor_id": floor, "source_drawing_id": "d1",
            "source_page": page, "pos_z": top - 0.35, "height": 0.7,
            "beam_reading": {"label": {"x": at[0], "y": at[1], "text": name} if at else None,
                             "level": {"datum": "floor", "value_m": read, "reference": "top",
                                       "source_text": "既定: 梁の天端は、階の床の高さ" if default else "注記"},
                             "unresolved": ["level.assumed"] if default else [],
                             "review": {"level_datum": "floor", "level_reference": "top",
                                        "level_value_m": top if review_top is None else review_top}}}


def run(words, members, page=1, unreadable=()):
    record = page_record(words)
    records = {"d1": {"pages": {str(page): record} if record else {}, "unreadable": list(unreadable)}}
    return beam_tops(DRAWINGS, records, members, FLOORS)


def kinds(suspicions):
    return {row.key.split(":")[1]: row for row in suspicions}


def test_bracketed_foundation_beams_are_fixed_to_the_ground_based_rule():
    """岐阜の基礎伏図の形: 【 】は SGL-500・＜ ＞は SGL-10・括弧の無い基礎梁は SGL-250（1FL = SGL+150）"""
    w1, at1 = label("FG4B", 0.50, 0.50, "【】")
    w2, at2 = label("FB4", 0.30, 0.30, "<>", upward=False)
    w3, at3 = label("FG1", 0.60, 0.50)
    found, checks = run(w1 + w2 + w3 + notes("1FL = SGL+150", "基礎梁天端は、SGL-250とする。",
                                             "【 】付き符号の梁天端は、SGL-500とする。", "< >付き符号の梁天端は、SGL-10とする。"),
                        [beam("FG4B", at1), beam("FB4", at2, number=1), beam("FG1", at3, number=2)])
    rows = kinds(found)
    assert set(rows) == {"fix"}
    plan = {item["name"]: (item["from_m"], item["to_m"]) for item in rows["fix"].fix["members"]}
    assert plan == {"FG4B": (0.0, -0.25), "FB4": (0.0, 0.24)}        # FG1 は注記どおり（基礎の床 = SGL-250）
    assert rows["fix"].recommended == "fix" and rows["fix"].fix["count"] == 2
    text = " ".join(rows["fix"].details)
    assert "【】付き" in text and "SGL-500" in text and "<>付き" in text and "FG4B 1 本" in text
    assert [c["result"] for c in checks] == ["suspect"]


def test_same_symbol_with_and_without_brackets_is_matched_one_by_one():
    """岐阜の 2 階の b70: 括弧つき（2FL-500）と括弧なし（2FL-10）が同じ頁にある。位置で突き合わせ、括弧つきだけ直す"""
    w1, at1 = label("b70", 0.40, 0.40, "【】")
    w2, at2 = label("b70", 0.55, 0.40)
    members = [beam("b70", at1, floor="f-2", top=-0.01, kind="BEM", default=False),
               beam("b70", at2, floor="f-2", top=-0.01, kind="BEM", default=False, number=1)]
    found, _ = run(w1 + w2 + notes("大梁および小梁天端は、2FL-10とする。", "【 】付き符号の梁天端は、2FL-500とする。"), members)
    (row,) = found
    assert [(m["id"], m["to_m"]) for m in row.fix["members"]] == [("m-b70-0", -0.5)]


def test_fix_that_floats_a_slab_loses_the_recommendation_and_says_the_slab_question_follows():
    """梁だけを直すと上の床板（2FL-10）が浮く時は、推奨を外し、床板の質問が続くと出す（反省の台帳 12・2026-11-13）。
    床板が浮かない直し（床板の無い所の梁）は今までどおり推奨"""
    from src.services.watches.floor_coverage import boxes_from

    w1, at1 = label("b70", 0.40, 0.40, "【】")
    w2, at2 = label("b70", 0.55, 0.40, "【】")
    under = beam("b70", at1, floor="f-2", top=-0.01, kind="BEM", default=False)
    under.update(pos_x=3.0, pos_y=0.0, width=6.0, depth=0.4)       # 床板の縁の下を通る
    alone = beam("b70", at2, floor="f-2", top=-0.01, kind="BEM", default=False, number=1)
    alone.update(pos_x=30.0, pos_y=0.0, width=6.0, depth=0.4)      # 床板の無い所
    slab = {"id": "s1", "type": "SLB", "name": "S15", "floor_id": "f-2", "pos_x": 3.0, "pos_y": 3.0,
            "width": 6.0, "depth": 6.0, "height": 0.15, "pos_z": -0.085}
    words = w1 + w2 + notes("大梁および小梁天端は、2FL-10とする。", "【 】付き符号の梁天端は、2FL-500とする。")
    records = {"d1": {"pages": {"1": page_record(words)}, "unreadable": []}}
    members = [under, alone, slab]
    (row,), _ = beam_tops(DRAWINGS, records, members, FLOORS, None, boxes_from(members, FLOORS))
    assert row.recommended is None
    assert row.details[-1].startswith("直すと床板と上下に離れる梁 1 本（床板 1 枚・うち梁がすべて下 1 枚）。"
                                      "直した後に「梁と床板が上下に離れた区画」の質問が続きます")
    assert "床板の天端も図面で確かめてから" in row.question
    # 床板の無い所の梁だけなら推奨のまま（指紋は推奨の有無で変わらない）
    (alone_row,), _ = beam_tops(DRAWINGS, records, [alone, slab], FLOORS, None, boxes_from([alone, slab], FLOORS))
    assert alone_row.recommended == "fix" and not any("床板と上下に離れる" in line for line in alone_row.details)
    (plain,), _ = beam_tops(DRAWINGS, records, members, FLOORS)
    assert plain.recommended == "fix" and plain.fingerprint == row.fingerprint


def test_water_slope_brackets_are_asked_unless_a_person_set_the_top():
    w1, at1 = label("B1A", 0.40, 0.40, "<>")
    w2, at2 = label("B1A", 0.55, 0.40, "<>")
    members = [beam("B1A", at1, floor="f-3", top=-0.01, kind="GIR", default=False),
               beam("B1A", at2, floor="f-3", top=-0.19, kind="GIR", default=False, review_top=-0.19, number=1)]
    members[1]["beam_reading"]["level"]["value_m"] = -0.01   # 取込は -0.01 を読み、人が -0.19 に直した
    found, _ = run(w1 + w2 + notes("大梁および小梁天端は、3FL-10とする。", "< >付き符号の梁天端は、水勾配による。"), members)
    (row,) = found
    assert row.key.startswith("beam_tops:ask:") and row.recommended == "review"
    assert "水勾配" in " ".join(row.details) and "B1A 1 本" in " ".join(row.details)


def test_member_without_a_label_position_is_asked_when_its_symbol_has_brackets():
    w1, _at1 = label("FG4B", 0.50, 0.50, "【】")
    found, _ = run(w1 + notes("1FL = SGL+150", "【 】付き符号の梁天端は、SGL-500とする。"), [beam("FG4B", None)])
    (row,) = found
    assert "位置の無い部材" in " ".join(row.details)


def test_unread_note_asks_only_for_beams_left_at_the_default_height():
    w1, at1 = label("G1", 0.50, 0.50)
    w2, at2 = label("G2", 0.60, 0.50)
    found, _ = run(w1 + w2 + notes("4.大梁および小梁天端は、水勾配による。"),
                   [beam("G1", at1, floor="f-3", kind="GIR"),                                  # 既定の高さのまま
                    beam("G2", at2, floor="f-3", top=0.2, kind="GIR", default=False, number=1)])  # 人や注記の値
    (row,) = found
    assert [item for item in row.details if "G1" in item] and not [item for item in row.details if "G2" in item]


@pytest.mark.parametrize("lines, symbol, kind, floor, expected", [
    # 岐阜と違う書き方 1: 設計 GL の特記なき限りの決まりと、( ) の例外（設計GL=1FL-300 → GL-500 は 1FL-800）
    (("特記なき限り、梁天端は、GL-200とする。", "( )付き符号の梁天端は、GL-500とする。", "設計GL=1FL-300"),
     "G1", "()", "f-1", ("fix", -0.8)),
    # 岐阜と違う書き方 2: 番号の無い FL（その階）と 〔 〕 の例外
    (("梁天端は、FL-50とする（特記なき限り）。", "〔 〕付き符号の梁天端は、FL-300とする。"), "G2", "〔〕", "f-1", ("fix", -0.3)),
    (("梁天端は、FL-50とする（特記なき限り）。", "〔 〕付き符号の梁天端は、FL-300とする。"), "G3", None, "f-1", ("fix", -0.05)),
    # 岐阜と違う書き方 3: 符号を名指しした天端（SL=FL-25 → 2SL-450 は 2FL-475）
    (("・梁天端はcb150a:2SL-450", "・SL=FL-25とする。"), "cb150a", None, "f-2", ("fix", -0.475)),
    # 岐阜と違う書き方 4: 凡例の深さ（読めない形）→ 聞く
    (("FG2 h-200", "設計GLからの地中梁天端深さ"), "FG2", None, "f-base", ("ask", None)),
    # 岐阜と違う書き方 5: 基準の関係が書かれていない GL → 聞く
    (("梁天端は、GL-200とする。",), "G4", None, "f-1", ("ask", None)),
    # 岐阜と違う書き方 6: 数値でない括弧の決まり → 聞く
    (("< >付き符号の梁天端は、水勾配による。",), "G5", "<>", "f-1", ("ask", None)),
])
def test_notes_written_differently_never_leave_a_default_height_silently(lines, symbol, kind, floor, expected):
    """どの書き方でも、既定の高さで置かれた梁は「直す」か「聞く」になる（黙って既定にならない）"""
    words, at = label(symbol, 0.50, 0.50, kind)
    found, _ = run(words + notes(*lines), [beam(symbol, at, floor=floor, kind="FGB" if floor == "f-base" else "GIR")])
    (row,) = found
    assert row.key.split(":")[1] == expected[0]
    if expected[0] == "fix":
        assert row.fix["members"][0]["to_m"] == pytest.approx(expected[1])


def test_fixed_beams_and_beams_without_rules_raise_nothing():
    w1, at1 = label("FG4B", 0.50, 0.50, "【】")
    w2, at2 = label("FG9", 0.60, 0.50)
    found, checks = run(w1 + w2 + notes("1FL = SGL+150", "【 】付き符号の梁天端は、SGL-500とする。"),
                        [beam("FG4B", at1, top=-0.25, default=False), beam("FG9", at2, top=0.3, default=False, number=1)])
    assert found == [] and checks[0]["result"] == "ok"


def test_bracketed_labels_without_members_are_left_to_the_unplaced_labels_watch():
    w1, at1 = label("Fb210", 0.50, 0.50, "【】")
    w2, _ = label("Fb210", 0.60, 0.50, "【】")
    found, checks = run(w1 + w2 + notes("1FL = SGL+150", "【 】付き符号の梁天端は、SGL-500とする。"),
                        [beam("Fb210", at1, top=-0.25, default=False)])
    assert found == []
    assert "部材の無い括弧つきの符号 1 か所" in checks[0]["detail"]


def test_unread_drawings_and_text_less_pages_are_reported_as_not_checked():
    member = beam("G1", (0.5, 0.5), floor="f-1", kind="GIR")
    found, checks = beam_tops(DRAWINGS, {}, [member], FLOORS)
    assert found == [] and checks[0]["result"] == "skipped" and "まだ読んでいない" in checks[0]["detail"]
    found, checks = beam_tops(DRAWINGS, {"d1": {"pages": {}, "unreadable": [1]}}, [member], FLOORS)
    assert found == [] and checks[0]["result"] == "skipped" and "文字の無い頁" in checks[0]["detail"]
    found, checks = beam_tops(DRAWINGS, {}, [], FLOORS)
    assert found == [] and checks[0]["result"] == "skipped"


def test_fingerprint_changes_when_the_member_or_the_rule_changes():
    w1, at1 = label("FG4B", 0.50, 0.50, "【】")
    base = w1 + notes("1FL = SGL+150", "【 】付き符号の梁天端は、SGL-500とする。")
    first = run(base, [beam("FG4B", at1)])[0][0].fingerprint
    assert run(base, [beam("FG4B", at1, top=0.1, default=False)])[0][0].fingerprint != first
    assert run(w1 + notes("1FL = SGL+150", "【 】付き符号の梁天端は、SGL-600とする。"),
               [beam("FG4B", at1)])[0][0].fingerprint != first


def test_a_top_set_by_a_person_is_not_proposed_for_fixing():
    """人が読取確認で入れた天端（取込の読んだ値と違う）は、注記と違っても「直す」の候補にしない（確かめた項目に数だけ出す）"""
    w1, at1 = label("FG4B", 0.50, 0.50, "【】")
    member = beam("FG4B", at1, top=-0.2, review_top=-0.2)       # 取込は既定（0.0）を読み、人が -0.2 を入れた
    found, checks = run(w1 + notes("1FL = SGL+150", "【 】付き符号の梁天端は、SGL-500とする。"), [member])
    assert found == [] and "人が入れた天端が注記と違う梁 1 本" in checks[0]["detail"]


def test_bracket_read_by_the_import_is_used_when_the_page_record_has_no_match():
    """取込が括弧つきとして読んだ符号（部材の記録の符号の文字「【FG4B】」）は、頁の記録に結び付く括弧が無くても括弧つき。
    括弧の無い既定の決まりで直さない"""
    w1, at1 = label("FG4B", 0.50, 0.50)                        # 頁の記録には括弧が無い（記録しきれなかった など）
    member = beam("FG4B", at1)
    member["beam_reading"]["label"]["text"] = "【FG4B】"
    found, _ = run(w1 + notes("1FL = SGL+150", "基礎梁天端は、SGL-250とする。", "【 】付き符号の梁天端は、SGL-500とする。"),
                   [member])
    (row,) = found
    assert row.fix["members"][0]["to_m"] == pytest.approx(-0.25)


def test_pages_whose_bracket_record_was_cut_ask_instead_of_applying_the_default():
    w1, at1 = label("FG7", 0.50, 0.50)
    record = page_record(w1 + notes("1FL = SGL+150", "基礎梁天端は、SGL-250とする。"))
    record["brackets_omitted"] = 3
    member = beam("FG7", at1, top=0.3, default=False)          # 既定の決まり（SGL-250）と違う
    found, checks = beam_tops(DRAWINGS, {"d1": {"pages": {"1": record}, "unreadable": []}}, [member], FLOORS)
    (row,) = found
    assert row.key.startswith("beam_tops:ask:") and "記録の上限" in " ".join(row.details)
    assert "記録しきれなかった括弧つきの符号 3 か所" in checks[0]["detail"]


def test_named_rule_applies_to_a_member_without_a_label_position():
    w1, _ = label("cb150a", 0.50, 0.50, "【】")                  # 同じ符号の括弧つきの文字が頁にある
    found, _ = run(w1 + notes("・梁天端はcb150a:2SL-450", "・SL=FL-25とする。"),
                   [beam("cb150a", None, floor="f-2", kind="GIR")])
    (row,) = found
    assert row.key.startswith("beam_tops:fix:") and row.fix["members"][0]["to_m"] == pytest.approx(-0.475)


def test_small_beams_follow_the_slab_bottom_rule_when_slabs_are_above():
    """「小梁天端 = スラブ下端とする」（岐阜の 1 階伏図・2026-11-13）: 上に床板がある小梁は、その床板の下端に直す候補。
    まわりの床板の下端が 2 通りなら聞く。上に床板が無ければ聞く（床板を足すと決まる）"""
    from src.services.watches.floor_coverage import Box

    w1, at1 = label("b70", 0.40, 0.40)
    w2, at2 = label("b70", 0.50, 0.40)
    w3, at3 = label("b70", 0.60, 0.40)
    rows = [beam("b70", at1, floor="f-1", kind="BEM", number=0), beam("b70", at2, floor="f-1", kind="BEM", number=1),
            beam("b70", at3, floor="f-1", kind="BEM", number=2)]

    def box(mid, kind, x0, x1, z0, z1):
        return Box(id=mid, type=kind, floor_id="f-1", x0=x0, x1=x1, y0=0.0, y1=6.0, z0=z0, z1=z1, policy=None, adopted=None)

    boxes = [box("m-b70-0", "BEM", 5.8, 6.2, -0.7, 0.0), box("m-b70-1", "BEM", 11.8, 12.2, -0.7, 0.0),
             box("m-b70-2", "BEM", 30.0, 30.4, -0.7, 0.0),
             box("s1", "SLB", 0.0, 6.0, -0.16, -0.01), box("s2", "SLB", 6.0, 12.0, -0.16, -0.01),   # 0 番は下端 -0.16 で 1 通り
             box("s3", "SLB", 12.0, 18.0, -0.20, -0.05)]                                          # 1 番は -0.16 と -0.20
    record = page_record(w1 + w2 + w3 + notes("3.小梁天端 = スラブ下端とする。"))
    records = {"d1": {"pages": {"1": record}, "unreadable": []}}
    found, _checks = beam_tops(DRAWINGS, records, rows, FLOORS, boxes=boxes)
    rows_ = kinds(found)
    assert [(m["id"], m["to_m"]) for m in rows_["fix"].fix["members"]] == [("m-b70-0", -0.16)]
    assert "上の床板の高さに合わせる" in rows_["fix"].details[0]
    asks = " ".join(rows_["ask"].details)
    assert "下端が 2 通り" in asks and "上に床板が無い" in asks


def test_slab_bottom_rule_uses_slabs_that_stop_at_the_beam_faces():
    """床板が梁の芯でなく面で止まる描き方でも、接する床板の下端で決める（レビューの指摘 2026-11-13。「梁と床板の上下」・
    凡例と同じ接し方: 梁の長い向きに 0.1m 以上・平面で 2mm の中）。梁の端に角だけ触れる床板は数えない"""
    from src.services.watches.floor_coverage import Box

    w1, at1 = label("b70", 0.40, 0.40)
    rows = [beam("b70", at1, floor="f-1", kind="BEM", number=0)]

    def box(mid, kind, x0, x1, y0, y1, z0, z1):
        return Box(id=mid, type=kind, floor_id="f-1", x0=x0, x1=x1, y0=y0, y1=y1, z0=z0, z1=z1, policy=None, adopted=None)

    boxes = [box("m-b70-0", "BEM", 5.8, 6.2, 0.0, 6.0, -0.7, 0.0),
             box("s1", "SLB", 0.0, 5.8, 0.0, 6.0, -0.16, -0.01), box("s2", "SLB", 6.2, 12.0, 0.0, 6.0, -0.16, -0.01),
             box("s3", "SLB", 5.8, 6.2, 6.0, 9.0, -0.30, -0.15)]
    record = page_record(w1 + notes("3.小梁天端 = スラブ下端とする。"))
    records = {"d1": {"pages": {"1": record}, "unreadable": []}}
    found, _checks = beam_tops(DRAWINGS, records, rows, FLOORS, boxes=boxes)
    assert [(m["id"], m["to_m"]) for m in kinds(found)["fix"].fix["members"]] == [("m-b70-0", -0.16)]


def valued(symbol, x, y, value):
    """「B1(-100)」の 1 語（符号の後ろの丸括弧の数＝梁の天端・描き方の知識 39）。部材の記録の符号の文字も同じ語"""
    box = (x, y, x + 0.02, y + 0.006)
    return [word(f"{symbol}({value})", *box)], (round((box[0] + box[2]) / 2, 5), round((box[1] + box[3]) / 2, 5))


def valued_beam(symbol, at, value, **kwargs):
    member = beam(symbol, at, floor="f-2", kind="GIR", **kwargs)
    member["beam_reading"]["label"]["text"] = f"{symbol}({value})"
    return member


def test_beam_with_a_top_value_is_checked_against_the_number_not_the_default():
    """岐阜の 2 階の形: 括弧の無い既定 2FL-10、「B1(-100)」は 2FL-100。注記どおりの部材は何も言わない、既定のままの部材は直す"""
    w1, at1 = valued("B1", 0.40, 0.40, "-100")
    w2, at2 = valued("B1A", 0.60, 0.40, "-50")
    lines = notes("大梁および小梁天端は、2FL-10とする。", "4.( )内の値は、2FLからの梁天端を示す。")
    found, _ = run(w1 + w2 + lines, [valued_beam("B1", at1, "-100", top=-0.1, default=False),
                                     valued_beam("B1A", at2, "-50", top=-0.01, default=False, number=1)])
    (row,) = found
    assert [(m["name"], m["from_m"], m["to_m"]) for m in row.fix["members"]] == [("B1A", -0.01, -0.05)], \
        "既定の 2FL-10 で直す提案をしない（数の 2FL-50 が正しい）"


def test_beam_with_a_top_value_but_no_datum_note_is_asked():
    w1, at1 = valued("B1", 0.40, 0.40, "-100")
    found, _ = run(w1 + notes("大梁および小梁天端は、2FL-10とする。"), [valued_beam("B1", at1, "-100")])
    (row,) = found
    assert row.key.split(":")[1] != "fix", "基準の分からない数を既定の決まりで直さない"
    assert "( )内の値の基準が注記に無い" in " ".join(row.details)
