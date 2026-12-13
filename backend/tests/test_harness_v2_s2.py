"""読取のハーネス v2 の S2「土台」（板 T-V2-S2・決定 30）。手ごと（2-1 通り芯の線・2-2 斜めの通り芯・2-3 崩れた丸）に、
AI を呼ばずに確かめる。読む役（Q3）は差し替えた偽物で、呼ぶ所と答えの確かめ（after.json）だけを見る。
図は S0 の唯一の正の図の形（data の線・曲線・文字は mm。縮尺の決まらない図は紙の上の mm）で作る。"""
import math

from src.services.harness_v2 import ai_roles
from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s2_grid as s2

BLACK = "rgb(0%, 0%, 0%)"


def chain(x0, y0, x1, y1, dash=9.5, dot=1.0, gap=1.6):
    """一点鎖線（長い片・すき間・短い片・すき間 の繰り返し）。単位は図のデータの mm"""
    length = math.hypot(x1 - x0, y1 - y0)
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    out, t, long_piece = [], 0.0, True
    while t < length:
        size = dash if long_piece else dot
        end = min(t + size, length)
        out.append([x0 + ux * t, y0 + uy * t, x0 + ux * end, y0 + uy * end, 0.13, False, BLACK])
        t, long_piece = end + gap, not long_piece
    return out


def dashed(x0, y0, x1, y1, piece=0.6, gap=0.6):
    """破線（同じ長さの片）"""
    length = math.hypot(x1 - x0, y1 - y0)
    ux, uy = (x1 - x0) / length, (y1 - y0) / length
    out, t = [], 0.0
    while t < length:
        end = min(t + piece, length)
        out.append([x0 + ux * t, y0 + uy * t, x0 + ux * end, y0 + uy * end, 0.13, False, BLACK])
        t = end + gap
    return out


def circle(cx, cy, r=3.0):
    """丸（4 つの 3 次の曲線）"""
    c = 0.5523 * r
    quarters = [((cx + r, cy), (cx + r, cy + c), (cx + c, cy + r), (cx, cy + r)),
                ((cx, cy + r), (cx - c, cy + r), (cx - r, cy + c), (cx - r, cy)),
                ((cx - r, cy), (cx - r, cy - c), (cx - c, cy - r), (cx, cy - r)),
                ((cx, cy - r), (cx + c, cy - r), (cx + r, cy - c), (cx + r, cy))]
    return [{"points": [list(p) for p in q], "width_mm": 0.13, "dashed": False, "color": BLACK} for q in quarters]


def text(t, cx, cy, h=2.0, direction="h"):
    w = 0.6 * h * max(len(t), 1)
    return {"text": t, "bbox_mm": [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], "dir": direction,
            "dir_source": "字形の並び", "size_mm": h}


def figure(lines=(), curves=(), texts=(), decided=False, scale=100, no_scale=None, number="S0-test-p1-f1"):
    """S0 の唯一の正の図。decided なら data は実寸 mm（紙の上の mm × scale）、でなければ紙の上の mm"""
    k = scale if decided else 1.0
    data = {"lines": [[v * k if i < 4 else v for i, v in enumerate(line)] for line in lines],
            "curves": [{**c, "points": [[x * k, y * k] for x, y in c["points"]]} for c in curves],
            "texts": [{**t, "bbox_mm": [v * k for v in t["bbox_mm"]]} for t in texts], "fills": [], "masks": []}
    out = {"number": number, "title": "1階伏図", "state": "確定" if decided else "不明",
           "mm_per_pt": scale * s0.PT_MM if decided else None, "data": data}
    if not decided:
        out["data_unit"] = "紙の上の mm（縮尺が決まるまで）"
    if no_scale:
        out["no_scale"] = no_scale
    return out


def plan(x_names=("X1", "X2", "X3"), y_names=("Y1", "Y2", "Y3"), xs=(50, 70, 90), ys=(110, 80, 50),
         x_marks=True, extra_lines=(), extra_curves=(), extra_texts=(), **kw):
    """X 通り（縦の一点鎖線・下の端に丸）と Y 通り（横の一点鎖線・左の端に丸）の伏図"""
    lines, curves, texts = list(extra_lines), list(extra_curves), list(extra_texts)
    for i, x in enumerate(xs):
        lines += chain(x, 20, x, 120)
        name = x_names[i] if i < len(x_names) else None
        if x_marks and name is not False:
            curves += circle(x, 124)
            if name:
                texts.append(text(name, x, 124))
    for i, y in enumerate(ys):
        lines += chain(40, y, 100, y)
        curves += circle(36, y)
        if i < len(y_names) and y_names[i]:
            texts.append(text(y_names[i], 36, y))
    return figure(lines, curves, texts, **kw)


def by_name(result):
    return {g["名前"]: g for g in result["grids"] if g["名前"]}


# --- 2-1 通り芯の線 ----------------------------------------------------------------------------

def test_small_named_mark_confirms_a_short_chain_even_near_a_parallel_line():
    lines = chain(21, 30, 21, 55, dash=4, dot=0.4, gap=0.5)
    lines += [[20.8, 0, 20.8, 200, 0.25, False, BLACK]]
    fig = figure(lines, circle(21, 56, r=0.8), [text("X2", 21, 56, h=0.6)], decided=True)
    result = s2.read_grids(fig, "p1")
    assert by_name(result)["X2"]["位置"] == 2100
    assert result["questions"] == []


def test_grid_sequence_accepts_an_explicitly_confirmed_absent_axis():
    fig = plan(x_names=("X1", "X3", "X4"), decided=True)
    before = s2.read_grids(fig, "p1")
    gap = next(q for q in before["questions"] if q["番号"].endswith("-X-gap"))
    answer = {"選んだ": "この図には描かれていない"}
    after = s2.read_grids(fig, "p1", answers={gap["番号"]: answer})

    assert after["groups"]["X"]["連続"]
    assert "X2" not in by_name(after)
    assert not any(q["番号"] == gap["番号"] and q["状態"] == "開いている" for q in after["questions"])
    row = next(r for r in after["records"] if r["番号"].endswith("-X-seq"))
    assert row["値"]["図にないと確認"] == ["X2"]
    assert row["出どころ"] == "人"


def test_unlabelled_grid_candidate_can_be_rejected_without_renumbering_other_axes():
    from tests.test_harness_v2_s2_spacing import dim_h

    lines, words = dim_h(50, 60, 130, 1000)
    fig = plan(extra_lines=chain(60, 20, 60, 120) + lines, extra_texts=words, decided=True)
    before = s2.read_grids(fig, "p1")
    inquiry = next(q for q in before["questions"] if q["番号"].endswith("-X-2"))
    answer = {"選んだ": "通り芯に使わない"}
    after = s2.read_grids(fig, "p1", answers={inquiry["番号"]: answer})
    assert all(gr["位置"] != 6000 for gr in after["grids"])
    assert by_name(after)["X2"]["番号"] == by_name(before)["X2"]["番号"]
    assert any(q["番号"] == inquiry["番号"] and q["状態"] == "閉じた" for q in after["questions"])


def test_unsupported_line_decision_is_saved_and_replays_on_the_same_grid():
    from src.services.harness_v2 import pipeline, s2_foundation

    fig = plan(extra_lines=chain(110, 20, 110, 120), decided=True)
    inquiry, = s2.read_grids(fig, "p1")["questions"]
    number = inquiry["番号"]
    for answer in ({"選んだ": "使わない"}, {"選んだ": "使う（名前を入力する）", "文字": "X4"}):
        submitted = {number: answer, "other": {"選んだ": "使わない"}}
        result = s2.read_grids(fig, "p1", answers=submitted)
        grouped = s2_foundation.group_questions(result["questions"], result["records"])
        closed, = grouped
        assert closed["番号"] == number and closed["状態"] == "閉じた" and closed["答え"] == answer
        record, = (r for r in result["records"] if r["問いの番号"] == number)
        assert record["番号"] == closed["記録"] and record["状態"] == "確定" and record["出どころ"] == "人"
        saved = pipeline._saved_human_answers(grouped, submitted)
        assert saved == {number: answer}
        assert s2.read_grids(fig, "p1", answers=saved) == result
        assert ("X4" in by_name(result)) == ("文字" in answer)


def test_unsupported_line_does_not_save_rejected_or_duplicate_names():
    from src.services.harness_v2 import pipeline

    fig = plan(extra_lines=chain(110, 20, 110, 120), decided=True)
    inquiry, = s2.read_grids(fig, "p1")["questions"]
    number = inquiry["番号"]
    for answer in ({"選んだ": "候補外", "文字": "X4"}, {"選んだ": "使う（名前を入力する）", "文字": "?"},
                   {"選んだ": "使う（名前を入力する）", "文字": "X2"}):
        submitted = {number: answer}
        result = s2.read_grids(fig, "p1", answers=submitted)
        assert any(q["番号"] == number and q["状態"] == "開いている" for q in result["questions"])
        assert pipeline._saved_human_answers(result["questions"], submitted) == {}


def test_new_grid_does_not_move_an_existing_name_answer_to_a_neighbour():
    from src.services.harness_v2 import pipeline

    fig = plan(x_names=("X1", None, None), extra_lines=chain(60, 20, 60, 120), decided=True)
    questions = s2.read_grids(fig, "p1")["questions"]
    added = next(q["番号"] for q in questions if "grid-unsupported-" in q["番号"])
    original = next(q["番号"] for q in questions if q["番号"].endswith("-X-3"))
    answers = {original: {"文字": "X4"}}
    before = s2.read_grids(fig, "p1", answers=answers)
    assert by_name(before)["X4"]["位置"] == 9000
    submitted = {**answers, added: {"選んだ": "使う（名前を入力する）", "文字": "X2"}}
    after = s2.read_grids(fig, "p1", answers=submitted)
    assert by_name(after)["X2"]["位置"] == 6000
    assert by_name(after)["X4"]["位置"] == 9000
    assert by_name(after)["X4"]["番号"] == by_name(before)["X4"]["番号"]
    assert next(g for g in after["grids"] if g["位置"] == 7000)["状態"] == "不明"
    saved = pipeline._saved_human_answers(after["questions"], submitted)
    assert saved == submitted
    assert s2.read_grids(fig, "p1", answers=saved) == after


def test_new_grid_name_cannot_duplicate_an_existing_axis_in_another_direction():
    from src.services.harness_v2 import pipeline

    fig = plan(extra_lines=chain(60, 20, 60, 120), decided=True)
    before = s2.read_grids(fig, "p1")
    q, = before["questions"]
    submitted = {q["番号"]: {"選んだ": "使う（名前を入力する）", "文字": "Y1"}}
    after = s2.read_grids(fig, "p1", answers=submitted)
    assert after["grids"] == before["grids"]
    assert after["groups"] == before["groups"]
    pending, = after["questions"]
    assert pending["状態"] == "開いている" and pending["受けなかった答え"]
    assert pipeline._saved_human_answers(after["questions"], submitted) == {}


def test_chain_pattern_tells_one_dot_chain_from_dashed_line():
    k = s0.PT_MM
    pieces = [(a[1] / k, a[3] / k) for a in chain(0, 0, 0, 100)]
    assert s2.chain_pattern(pieces)["dots"] >= s2.CHAIN_MIN_DOTS
    flat = [(a[1] / k, a[3] / k) for a in dashed(0, 0, 0, 100)]
    assert s2.chain_pattern(flat)["dots"] == 0
    solid = [(0.0, 100 / k)]
    assert s2.chain_pattern(solid)["dots"] == 0


def test_grids_are_named_from_end_marks_and_split_by_direction():
    result = s2.read_grids(plan(), "テスト#p1")
    names = by_name(result)
    assert sorted(names) == ["X1", "X2", "X3", "Y1", "Y2", "Y3"]
    assert {names[n]["向き"] for n in ("X1", "X2", "X3")} == {"X"}
    assert {names[n]["向き"] for n in ("Y1", "Y2", "Y3")} == {"Y"}
    assert all(g["状態"] == "確定" and g["出どころ"] == "線+文字" for g in names.values())
    assert names["X2"]["位置"] == 70.0 and names["Y1"]["位置"] == 110.0
    assert result["groups"]["X"]["並び"] == ["X1", "X2", "X3"]            # 左→右
    assert result["groups"]["Y"]["並び"] == ["Y1", "Y2", "Y3"]            # 下→上（頁の y は下向き）
    assert result["groups"]["X"]["連続"] and result["groups"]["Y"]["連続"]
    assert result["questions"] == [] and result["summary"]["AI に聞いた回数"] == 0
    assert result["summary"]["通り芯"] == 6


def test_grid_of_a_figure_without_scale_traces_to_the_split_record_s0_saves():
    """S0 は図の分け方を頁ごとに 1 件（<頁>-split）で保存し、図ごとの記録は作らない。
    縮尺の決まらない図の通り芯も、S0 が保存した記録まで根拠をたどれる（D16・S8 の門）。"""
    from src.services.harness_v2 import s8_handoff

    saved_by_s0 = {
        "S0-test-p3-split": {"番号": "S0-test-p3-split", "段": "S0", "手": "0-4c", "状態": "確定", "頼った値": []},
        "S0-test-p3-f7-scale": {"番号": "S0-test-p3-f7-scale", "段": "S0", "手": "0-5", "状態": "確定",
                                "頼った値": ["S0-test-p3-split"]},
    }
    for decided, expected in ((False, "S0-test-p3-split"), (True, "S0-test-p3-f7-scale")):
        result = s2.read_grids(plan(decided=decided, number="S0-test-p3-f7"), "p3")
        confirmed = [r for r in result["records"] if r["状態"] == "確定"]
        grids = [r for r in confirmed if not r["番号"].endswith("-seq")]
        assert len(grids) == 6 and all(r["頼った値"] == [expected] for r in grids)
        assert s8_handoff.evidence_index(confirmed, saved_by_s0)["見つからない記録"] == {}


def test_dashed_hidden_lines_are_not_grids():
    extra = dashed(40, 95, 100, 95) + dashed(60, 20, 60, 120)
    result = s2.read_grids(plan(extra_lines=extra), "テスト#p1")
    assert sorted(by_name(result)) == ["X1", "X2", "X3", "Y1", "Y2", "Y3"]
    assert len(result["grids"]) == 6


def test_records_follow_the_schema_and_carry_stage_rules_and_units():
    result = s2.read_grids(plan(decided=True), "テスト#p1")
    for r in result["records"]:
        assert r["段"] == "S2"
        assert set(s0.RECORD_KEYS) <= set(r)
        assert r["状態"] in s0.STATES
    grid = next(r for r in result["records"] if r["値"].get("名前") == "X2")
    assert grid["値"]["位置"] == 7000.0 and grid["値"]["単位"].startswith("実寸 mm")
    assert "D4" in grid["決まり"] and grid["確かめ"] == "通った"
    assert grid["根拠の位置"]["bbox_mm"] is not None                     # 縮尺の確定した図は実寸の根拠の位置
    seq = next(r for r in result["records"] if r["番号"].endswith("grid-X-seq"))
    assert seq["状態"] == "確定" and seq["値"]["並び"] == ["X1", "X2", "X3"]


def test_undecided_figure_keeps_paper_units_and_no_real_location():
    result = s2.read_grids(plan(), "テスト#p1")
    grid = next(r for r in result["records"] if r["値"].get("名前") == "X1")
    assert grid["値"]["単位"].startswith("紙の上の mm")
    assert grid["根拠の位置"]["bbox_mm"] is None


def test_decreasing_names_and_sub_grid_between_base_and_next_are_continuous():
    xs = (40, 54, 66, 78, 92)
    result = s2.read_grids(plan(x_names=("XA4", "XA3", "XA2a", "XA2", "XA1"), xs=xs), "テスト#p1")
    group = result["groups"]["X"]
    assert group["並び"] == ["XA4", "XA3", "XA2a", "XA2", "XA1"]
    assert group["連続"], group["確かめ"]


def test_sub_grid_outside_its_base_is_flagged():
    check = s2.sequence_check(["X1", "X2", "X3", "X2a"])
    assert not check["連続"] and any("X2a" in x for x in check["外れ"])


def test_gap_in_names_asks_with_i3():
    result = s2.read_grids(plan(x_names=("X1", "X3", "X4")), "テスト#p1")
    group = result["groups"]["X"]
    assert not group["連続"] and group["確かめ"]["抜け"] == ["X2"]
    q = next(q for q in result["questions"] if q["番号"].endswith("-gap"))
    assert q["入力の型"] == "I3" and q["手"] == "2-1" and "X2" in q["問い"]
    seq = next(r for r in result["records"] if r["番号"].endswith("grid-X-seq"))
    assert seq["状態"] == "不明" and seq["問いの番号"] == q["番号"]


def test_duplicate_names_are_not_decided():
    result = s2.read_grids(plan(x_names=("X1", "X2", "X2")), "テスト#p1")
    dup = [g for g in result["grids"] if g["名前"] == "X2"]
    assert len(dup) == 2 and all(g["状態"] == "不明" and g["問い"] for g in dup)
    assert all(q["入力の型"] == "I3" for q in result["questions"])


def test_line_without_mark_on_a_dimension_end_becomes_a_named_candidate_question():
    # X2 の線（x=70）に丸が無い。X1〜X2 の寸法線（y=130・x=50〜70）と数字があり、端が X2 の線に載る
    extra_lines = [[50, 130, 70, 130, 0.13, False, BLACK], [50, 128.5, 50, 131.5, 0.13, False, BLACK],
                   [70, 128.5, 70, 131.5, 0.13, False, BLACK]]
    extra_texts = [text("2000", 60, 128.6, h=1.8)]
    fig = plan(x_names=("X1", False, "X3"), extra_lines=extra_lines, extra_texts=extra_texts)
    # 丸を付けないのは X2 だけ（name False）
    result = s2.read_grids(fig, "テスト#p1")
    unnamed = [g for g in result["grids"] if g["向き"] == "X" and not g["名前"]]
    assert len(unnamed) == 1 and unnamed[0]["状態"] == "不明"
    q = next(q for q in result["questions"] if q["番号"] == f"Q-{unnamed[0]['番号']}")
    assert q["入力の型"] == "I3" and q["候補"] == ["X2", "通り芯に使わない"]
    assert result["summary"]["名前の無い通り芯"] == 1


def test_line_without_mark_and_without_dimension_end_is_counted_not_dropped():
    fig = plan(x_names=("X1", False, "X3"))
    result = s2.read_grids(fig, "テスト#p1")
    assert [g["名前"] for g in result["grids"] if g["向き"] == "X"] == ["X1", "X3"]
    assert result["summary"]["通り芯にしない線"] == 1
    rec = next(r for r in result["records"] if "-unsupported-" in r["番号"])
    assert rec["状態"] == "不明" and rec["根拠の位置"]["紙の上の位置"]["bbox_pt"]
    assert any(q["番号"] == rec["問いの番号"] for q in result["questions"])


def test_two_end_marks_with_different_names_ask_which():
    fig = plan(extra_curves=circle(70, 16), extra_texts=[text("X5", 70, 16)])
    result = s2.read_grids(fig, "テスト#p1")
    g = next(g for g in result["grids"] if g["向き"] == "X" and g["名前の候補"] == ["X2", "X5"])
    assert g["状態"] == "不明"
    q = next(q for q in result["questions"] if q["番号"] == f"Q-{g['番号']}")
    assert q["候補"] == ["X2", "X5"] and q["入力の型"] == "I3"


def test_no_scale_figure_stops_before_measuring():
    fig = plan(no_scale={"縮尺不要": True, "言い回し": "NON SCALE"})
    result = s2.read_grids(fig, "テスト#p1")
    assert result["grids"] == [] and len(result["questions"]) == 1
    assert result["questions"][0]["打ち込む型"] == s0.MEASURE_INPUT


# --- 2-3 崩れた丸（Q3） ------------------------------------------------------------------------

class Reader:
    """偽の読む役。answers を順に返し、受けた依頼を残す"""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        return self.answers.pop(0) if self.answers else {"名前": "不明", "根拠": "なし"}


def test_q3_schema_is_known():
    assert ai_roles.shape_problem("Q3", {"名前": "X2", "根拠": "丸の中"}) is None
    assert ai_roles.shape_problem("Q3", {"名前": "X2"}) is not None


def test_crumbled_mark_is_read_by_q3_and_checked_against_neighbours():
    reader = Reader({"名前": "X2", "根拠": "丸の中に X2"})
    result = s2.read_grids(plan(x_names=("X1", "", "X3")), "テスト#p1", reader=reader)
    g = by_name(result)["X2"]
    assert g["状態"] == "確定" and g["出どころ"] == "AI:Q3"
    req = reader.requests[0]
    assert req["型"] == "Q3" and req["両隣"] == ["X1", "X3"] and "X1" in req["問い"] and "X3" in req["問い"]
    assert req["切り出し_pt"] is not None
    assert result["summary"]["AI に聞いた回数"] == 1 and result["summary"]["崩れた丸"] == 1
    rec = next(r for r in result["records"] if r["値"].get("名前") == "X2")
    assert rec["出どころ"] == "AI:Q3" and "D14" in rec["決まり"] and rec["問いの番号"] == req["番号"]


def test_q3_broken_shape_is_asked_again_once_then_reread_with_q11():
    reader = Reader("壊れた答え", {"名前": "X7", "根拠": "?"}, {"名前": "X2", "根拠": "広げて読んだ"})
    result = s2.read_grids(plan(x_names=("X1", "", "X3")), "テスト#p1", reader=reader)
    g = by_name(result)["X2"]
    assert g["出どころ"] == "AI:Q11" and g["状態"] == "確定"
    kinds = [(r["型"], r.get("試行", 1)) for r in reader.requests]
    assert kinds == [("Q3", 1), ("Q3", 2), ("Q11", 1)]
    q11 = reader.requests[2]
    assert q11["元の型"] == "Q3" and q11["読み直し"]
    crop, wider = reader.requests[0]["切り出し_pt"], q11["切り出し_pt"]
    assert wider[0] < crop[0] and wider[2] > crop[2]                    # 切り出しを広げる
    assert result["summary"]["AI に聞いた回数"] == 3


def test_q3_unknown_goes_to_a_person_with_the_sequence_candidate():
    reader = Reader({"名前": "不明", "根拠": "かすれて読めない"})
    result = s2.read_grids(plan(x_names=("X1", "", "X3")), "テスト#p1", reader=reader)
    g = next(g for g in result["grids"] if g["向き"] == "X" and not g["名前"])
    assert g["状態"] == "不明"
    q = next(q for q in result["questions"] if q["番号"] == f"Q-{g['番号']}")
    assert q["入力の型"] == "I4" and q["手"] == "2-3" and q["候補"] == ["X2"]
    assert len(reader.requests) == 1                                     # 不明は読み直さない（人へ）


def test_q3_still_wrong_after_reread_goes_to_a_person():
    reader = Reader({"名前": "X7", "根拠": "?"}, {"名前": "X8", "根拠": "?"})
    result = s2.read_grids(plan(x_names=("X1", "", "X3")), "テスト#p1", reader=reader)
    q = next(q for q in result["questions"] if q["手"] == "2-3")
    assert q["候補"][0] == "X2" and "X8" in q["候補"]
    assert result["ai"][0]["結果"] == "通らない"


def test_without_reader_the_crumbled_mark_is_asked_not_guessed():
    result = s2.read_grids(plan(x_names=("X1", "", "X3")), "テスト#p1")
    assert all(g["名前"] != "X2" for g in result["grids"])
    q = next(q for q in result["questions"] if q["手"] == "2-3")
    assert q["入力の型"] == "I4" and q["候補"] == ["X2"]
    assert result["summary"]["AI に聞いた回数"] == 0


def test_reader_exception_does_not_stop_the_run():
    def broken(_request):
        raise RuntimeError("口が無い")
    result = s2.read_grids(plan(x_names=("X1", "", "X3")), "テスト#p1", reader=broken)
    assert any(q["手"] == "2-3" for q in result["questions"])


def test_fits_between():
    assert s2.fits_between("X1", "X2", "X3")
    assert s2.fits_between("X1", "X2", "X4")                             # 両隣なら間に抜けがあってよい
    assert not s2.fits_between("X1", "X5", "X3")
    assert not s2.fits_between("X1", "Y2", "X3")
    assert s2.fits_between("X2", "X2a", "X3")
    assert s2.fits_between("X2", "X3", None)
    assert not s2.fits_between("X2", "X4", None)


# --- 2-2 斜めの通り芯 --------------------------------------------------------------------------

def oblique_plan(spacing_text="1000", decided=True, dimension_line=True):
    """X・Y 通りに加えて、30 度の平行な斜めの通り芯 2 本（間隔 紙の上 10 mm＝1/100 で 1000 mm）と丸・名前"""
    angle = math.radians(-30)                                            # 頁の y は下向き（建物では 30 度）
    d, n = (math.cos(angle), math.sin(angle)), (-math.sin(angle), math.cos(angle))
    lines, curves, texts = [], [], []
    for i, name in enumerate(("S1", "S2")):
        ox, oy = 45 + n[0] * 10 * i, 100 + n[1] * 10 * i
        x1, y1 = ox + d[0] * 60, oy + d[1] * 60
        lines += chain(ox, oy, x1, y1)
        cx, cy = ox - d[0] * 4, oy - d[1] * 4
        curves += circle(cx, cy)
        texts.append(text(name, cx, cy))
    if spacing_text:
        def p(u, v):
            return (45 + n[0] * u + d[0] * v, 100 + n[1] * u + d[1] * v)

        if dimension_line:
            lines.append([*p(0, 30), *p(10, 30), .13, False, BLACK])
            for u in (0, 10):
                lines.extend([[*p(u - .7, 30.7), *p(u + .7, 29.3), .13, False, BLACK],
                              [*p(u, 23), *p(u, 32), .13, False, BLACK]])
        texts.append(text(spacing_text, *p(5, 28), h=1.5))
    return plan(extra_lines=lines, extra_curves=curves, extra_texts=texts, decided=decided)


def test_oblique_grids_keep_their_angle_and_are_marked_for_review():
    result = s2.read_grids(oblique_plan(), "テスト#p1")
    names = by_name(result)
    assert names["S1"]["向き"] == "斜め" and abs(names["S1"]["角度"] - 30.0) < 0.6
    assert names["S1"]["注意"] and names["S2"]["注意"] and not names["X1"]["注意"]
    group = next(v for k, v in result["groups"].items() if k.startswith("斜め"))
    assert group["並び"] in (["S1", "S2"], ["S2", "S1"]) and group["連続"]
    assert group["間隔"][0]["結果"] == "合う" and group["間隔"][0]["寸法の文字"] == 1000
    rec = next(r for r in result["records"] if r["値"].get("名前") == "S1")
    assert "D28" in rec["決まり"] and rec["値"]["注意"]
    assert result["summary"]["斜め"] == 2


def test_oblique_spacing_without_matching_dimension_asks_with_i1():
    result = s2.read_grids(oblique_plan(spacing_text="1500"), "テスト#p1")
    group = next(v for k, v in result["groups"].items() if k.startswith("斜め"))
    assert group["間隔"][0]["結果"] == "人に聞く"
    q = next(q for q in result["questions"] if q["手"] == "2-2")
    assert q["入力の型"] == "I1" and q["候補"] == [1000]


def test_oblique_spacing_waits_for_scale_on_undecided_figure():
    result = s2.read_grids(oblique_plan(decided=False), "テスト#p1")
    group = next(v for k, v in result["groups"].items() if k.startswith("斜め"))
    assert group["間隔"][0]["結果"] == "縮尺待ち"
    assert not any(q["手"] == "2-2" for q in result["questions"])


def test_chain_end_runs_through_pieces_overlapped_by_another_line():
    # 岐阜の 1 階伏図の XA3・XA4: 一点鎖線の終わりに破線が重なり、交互の形が途中で切れる。線の端は続く片まで伸ばす
    fig = plan()
    k = 1.0
    tail = dashed(70, 100, 70, 120)                                       # X2 の終わり 20 mm に破線が重なる
    fig["data"]["lines"] += [[v * k if i < 4 else v for i, v in enumerate(line)] for line in tail]
    result = s2.read_grids(fig, "テスト#p1")
    assert result["groups"]["X"]["並び"] == ["X1", "X2", "X3"]


def test_grid_position_comes_from_the_chain_pieces_not_from_nearby_lines():
    # X2（x=70）の一点鎖線のすぐ脇（0.4 mm）に、別の実線（壁の線など）が何本も重なる。位置は一点鎖線の片だけで決める
    extra = [[70.4, 30 + 8 * i, 70.4, 34 + 8 * i, 0.3, False, BLACK] for i in range(10)]
    fig = plan(extra_lines=extra, decided=True, scale=100)
    result = s2.read_grids(fig, "テスト#p1")
    assert abs(by_name(result)["X2"]["位置"] - 7000) < 1.0



def test_oblique_spacing_cannot_use_a_bare_number():
    result = s2.read_grids(oblique_plan(dimension_line=False), "テスト#p1")
    assert next(v for k, v in result["groups"].items() if k.startswith("斜め"))["間隔"][0]["結果"] == "人に聞く"


def test_oblique_grid_angle_uses_matching_written_dimension():
    figure = oblique_plan()
    angle = text("S1=30°", 45, 100, h=1.5)
    angle["bbox_mm"] = [v * 100 for v in angle["bbox_mm"]]
    figure["data"]["texts"].append(angle)
    result = s2.read_grids(figure, "テスト#p1")
    grid = by_name(result)["S1"]
    assert grid["角度"] == 30
    assert grid["角度の出どころ"] == "表記"
