"""読取のハーネス v2 の S2 の 2-4 通り芯間の寸法・2-4b 後回しの縮尺を決め直す（板 T-V2-S2・決定 30）。AI は呼ばない。
図は S0 の唯一の正の図の形（test_harness_v2_s2 の作り方）。"""
from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s2_grid as s2
from src.services.harness_v2 import s2_spacing as sp
from tests.test_harness_v2_s2 import BLACK, plan, text


def dim_h(x0, x1, y, value):
    """横の寸法線（x0〜x1・高さ y）と両端の印と数字（紙の上の mm）"""
    lines = [[x0, y, x1, y, 0.13, False, BLACK], [x0, y - 1.5, x0, y + 1.5, 0.13, False, BLACK],
             [x1, y - 1.5, x1, y + 1.5, 0.13, False, BLACK]]
    return lines, [text(str(value), (x0 + x1) / 2, y - 1.4, h=1.8)]


def dim_v(y0, y1, x, value):
    lines = [[x, y0, x, y1, 0.13, False, BLACK], [x - 1.5, y0, x + 1.5, y0, 0.13, False, BLACK],
             [x - 1.5, y1, x + 1.5, y1, 0.13, False, BLACK]]
    return lines, [text(str(value), x - 1.4, (y0 + y1) / 2, h=1.8, direction="v")]


def with_dims(dims, **kw):
    lines, texts = [], []
    for d in dims:
        lines += d[0]
        texts += d[1]
    return plan(extra_lines=lines, extra_texts=texts, **kw)


def run(fig, label="テスト#p1"):
    grids = s2.read_grids(fig, label)
    return grids, sp.read_spacings(fig, grids, label)


def by_pair(result):
    return {(s["左"], s["右"]): s for s in result["spacings"]}


# --- 2-4 通り芯間の寸法 --------------------------------------------------------------------------

def test_spacing_from_dimension_text_matches_line_gap_on_decided_figure():
    fig = with_dims([dim_h(50, 70, 130, 2000), dim_h(70, 90, 130, 2000), dim_v(110, 80, 30, 3000)],
                    decided=True, scale=100)
    _grids, result = run(fig)
    got = by_pair(result)
    assert got[("X1", "X2")]["値"] == 2000 and got[("X1", "X2")]["状態"] == "確定"
    assert got[("X1", "X2")]["出どころ"] == "線+文字"
    assert got[("Y1", "Y2")]["値"] == 3000 and got[("Y1", "Y2")]["状態"] == "確定"
    rec = next(r for r in result["records"] if r["番号"] == got[("X1", "X2")]["番号"])
    assert rec["段"] == "S2" and "D2" in rec["決まり"] and rec["確かめ"] == "通った"
    assert rec["値"]["線の間隔_mm"] == 2000.0


def test_spacing_without_text_on_decided_figure_is_measured_and_recorded_as_measured():
    fig = with_dims([dim_h(50, 70, 130, 2000)], decided=True, scale=100)
    _grids, result = run(fig)
    item = by_pair(result)[("X2", "X3")]
    assert item["状態"] == "確定" and item["出どころ"] == "線（測った）" and item["値"] == 2000
    rec = next(r for r in result["records"] if r["番号"] == item["番号"])
    assert rec["値"]["測った"] is True and "測った値" in rec["理由"]
    assert result["summary"]["測った"] >= 1


def test_spacing_text_that_does_not_match_the_gap_stops_and_asks_with_i1():
    fig = with_dims([dim_h(50, 70, 130, 2500)], decided=True, scale=100)
    _grids, result = run(fig)
    item = by_pair(result)[("X1", "X2")]
    assert item["状態"] == "不明" and item["値"] is None
    q = next(q for q in result["questions"] if q["番号"] == item["問い"])
    assert q["入力の型"] == "I1" and q["手"] == "2-4" and 2500 in q["候補"] and 2000 in q["候補"]


def test_undecided_figure_keeps_text_as_provisional_and_does_not_measure():
    fig = with_dims([dim_h(50, 70, 130, 2000)], decided=False)
    fig["deferred"] = {"組": "Q-p1-scale-g1", "案": None, "決め直す手": "2-4b 通り芯間の寸法"}
    _grids, result = run(fig)
    got = by_pair(result)
    assert got[("X1", "X2")]["状態"] == "仮" and got[("X1", "X2")]["値"] == 2000
    assert got[("X2", "X3")]["状態"] == "不明" and got[("X2", "X3")]["値"] is None
    assert got[("X2", "X3")]["待つ問い"] == "Q-p1-scale-g1"
    assert result["questions"] == []          # 同じ事を 2 度聞かない（図の縮尺の問いで聞く）


def test_no_scale_figure_stops_before_measuring_spacing():
    fig = with_dims([dim_h(50, 70, 130, 2000)], decided=True, scale=100,
                    no_scale={"縮尺不要": True, "言い回し": "標準図"})
    grids = {"grids": [], "groups": {}}
    result = sp.read_spacings(fig, grids, "テスト#p1")
    assert result["spacings"] == [] and result["questions"][0]["打ち込む型"] == "I1"
    # 2-1 が同じ図で止めて聞いていれば、2-4 は同じ事を聞かずにその問いを待つ
    grids = s2.read_grids(fig, "テスト#p1")
    result = sp.read_spacings(fig, grids, "テスト#p1")
    assert result["questions"] == [] and result["summary"]["待つ問い"] == [grids["questions"][0]["番号"]]


def test_spacing_table_keeps_agreeing_values_and_flags_conflicts():
    a = {"spacings": [{"状態": "確定", "向き": "X", "左": "X1", "右": "X2", "値": 7200, "番号": "a1"},
                      {"状態": "確定", "向き": "X", "左": "X2", "右": "X3", "値": 6000, "番号": "a2"}]}
    b = {"spacings": [{"状態": "確定", "向き": "X", "左": "X2", "右": "X1", "値": 7210, "番号": "b1"},
                      {"状態": "確定", "向き": "X", "左": "X2", "右": "X3", "値": 6500, "番号": "b2"},
                      {"状態": "仮", "向き": "Y", "左": "Y1", "右": "Y2", "値": 3000, "番号": "b3"}]}
    got = sp.spacing_table([a, b])
    assert got["表"] == {("X", "X1", "X2"): 7200.0}
    assert got["食い違い"][0]["間"] == ("X", "X2", "X3")


# --- 2-4b 後回しの縮尺を決め直す ------------------------------------------------------------------

def deferred(fig, group="Q-p1-scale-g1", proposal=None):
    fig["deferred"] = {"組": group, "案": proposal, "決め直す手": "2-4b 通り芯間の寸法",
                       "道ごとの理由": {r: "足りない" for r in s0.ROUTES}}
    fig["bbox_pt"] = [0, 0, 400, 400]
    fig["棚"] = f"{fig['number']}-shelf"
    return fig


def table_of(**kw):
    return {("X", "X1", "X2"): 2000.0, ("X", "X2", "X3"): 2000.0, ("Y", "Y1", "Y2"): 3000.0, ("Y", "Y2", "Y3"): 3000.0,
            **kw}


def test_deferred_figure_scale_is_decided_from_spacings_decided_in_other_figures():
    fig = deferred(plan(decided=False))          # 紙の上で X の間 20 mm・Y の間 30 mm → 1/100
    grids, own = run(fig)
    shelf = {"番号": fig["棚"], "仮置き": {"最初の読み": {"案": None}}}
    got = sp.redecide_figure(fig, grids, own, table_of(), "テスト#p1", shelf=shelf)
    assert got["結果"] == "決まった" and got["縮尺"] == "1/100"
    new = got["figure"]
    assert new["state"] == "確定" and new["deferred"] is None and new["route"] == "2-4b" and "data_unit" not in new
    assert abs(new["mm_per_pt"] - 100 * s0.PT_MM) < 1e-3
    assert new["決め直し"]["前の後回し"]["組"] == "Q-p1-scale-g1"
    assert new["測る契約"]["測る"] == "測る"
    xs = sorted({round(line[0]) for line in new["data"]["lines"] if line[0] == line[2]})
    assert 5000 in xs and 7000 in xs           # 紙の上の 50・70 mm が実寸 5,000・7,000 mm
    assert fig["state"] == "不明" and fig["deferred"]   # 元の図は変えない
    rec = next(r for r in got["records"] if r["番号"].endswith("-scale-2-4b"))
    assert rec["状態"] == "確定" and set(["D67", "D2", "D19"]) <= set(rec["決まり"])
    assert got["棚"]["後の読み"] == "1/100" and got["棚"]["比べ"] == "最初の読みに案が無い"


def test_redecided_figure_reruns_grids_and_spacings_in_real_units():
    fig = deferred(plan(decided=False))
    grids, own = run(fig)
    new = sp.redecide_figure(fig, grids, own, table_of(), "テスト#p1")["figure"]
    grids2, own2 = run(new)
    item = by_pair(own2)[("X1", "X2")]
    assert item["状態"] == "確定" and item["値"] == 2000 and item["出どころ"] == "線（測った）"


def test_deferred_figure_uses_its_own_dimension_text_when_no_other_figure_decided():
    fig = deferred(with_dims([dim_h(50, 70, 130, 2000), dim_h(70, 90, 130, 2000), dim_v(110, 80, 30, 3000)]))
    grids, own = run(fig)
    got = sp.redecide_figure(fig, grids, own, {}, "テスト#p1")
    assert got["結果"] == "決まった" and got["縮尺"] == "1/100"


def test_too_few_spacings_go_to_the_page_question():
    fig = deferred(plan(decided=False))
    grids, own = run(fig)
    got = sp.redecide_figure(fig, grids, own, {("X", "X1", "X2"): 2000.0}, "テスト#p1")
    assert got["結果"] == "人に聞く" and "足りない" in got["理由"]


def test_redecided_scale_that_disagrees_with_the_shelf_proposal_is_asked_keeping_both():
    fig = deferred(plan(decided=False), proposal=200)
    grids, own = run(fig)
    shelf = {"番号": fig["棚"], "仮置き": {"最初の読み": {"案": "1/200"}}}
    got = sp.redecide_figure(fig, grids, own, table_of(), "テスト#p1", shelf=shelf)
    assert got["結果"] == "人に聞く" and "1/200" in got["理由"] and "3%" in got["理由"]
    assert got["棚"]["比べ"] == "決まらない（問い）"


def test_redecided_scale_that_agrees_with_the_figure_notation_is_decided():
    fig = deferred(plan(decided=False), proposal=100)
    fig["own_notes"] = [{"mm_per_pt": 100 * s0.PT_MM, "text": "1/100"}]
    grids, own = run(fig)
    shelf = {"番号": fig["棚"], "仮置き": {"最初の読み": {"案": "1/100"}}}
    got = sp.redecide_figure(fig, grids, own, table_of(), "テスト#p1", shelf=shelf)
    assert got["結果"] == "決まった" and len(got["figure"]["決め直し"]["合った表記"]) == 2
    assert got["棚"]["比べ"] == "合う（根拠が 2 つ）"


def test_figure_without_grids_is_asked_not_guessed():
    fig = deferred(plan(decided=False, xs=(), ys=()))
    grids, own = run(fig)
    got = sp.redecide_figure(fig, grids, own, table_of(), "テスト#p1")
    assert got["結果"] == "人に聞く" and "通り芯" in got["理由"]


def test_held_actual_check_keeps_scale_unresolved():
    # 0-7 で保留なら、実寸を後続の図の根拠に使わない。
    fig = deferred(plan(decided=False))
    good = {"value": 2000, "span_pt": 20 / s0.PT_MM, "axis": "h", "line": [0, 0, 1, 0], "text_bbox": [0, 0, 1, 1]}
    bad = {**good, "value": 2500}
    fig["pairs"] = [good] * 5 + [bad] * 3
    grids, own = run(fig)
    got = sp.redecide_figure(fig, grids, own, table_of(), "テスト#p1")
    assert got["結果"] == "人に聞く" and "0-7" in got["理由"]


def test_failing_actual_check_is_asked():
    # 寸法線の数字が 1/100 と合わない線が半分以上（0-7 の 戻す）
    fig = deferred(plan(decided=False))
    fig["pairs"] = [{"value": 900, "span_pt": 20 / s0.PT_MM, "mm_per_pt": 900 / (20 / s0.PT_MM), "axis": "h",
                     "line": [0, 0, 1, 0], "text_bbox": [0, 0, 1, 1]}]
    grids, own = run(fig)
    got = sp.redecide_figure(fig, grids, own, table_of(), "テスト#p1")
    assert got["結果"] == "人に聞く" and "0-7" in got["理由"]


def test_page_asks_one_question_per_deferred_group_and_counts_no_leftover():
    decided_fig = with_dims([dim_h(50, 70, 130, 2000)], decided=True, scale=100, number="S0-t-p1-f0")
    ok = deferred(plan(decided=False, number="S0-t-p1-f1"))
    bad1 = deferred(plan(decided=False, xs=(), ys=(), number="S0-t-p1-f2"), group="Q-p1-scale-g2")
    bad2 = deferred(plan(decided=False, xs=(), ys=(), number="S0-t-p1-f3"), group="Q-p1-scale-g2")
    items = []
    for fig in (decided_fig, ok, bad1, bad2):
        grids, own = run(fig)
        items.append({"figure": fig, "grids": grids, "spacings": own})
    plans = [{"組": "Q-p1-scale-g2", "問いの案": "テスト#p1 の 図 2 枚の縮尺を教えてください", "候補": [],
              "ほかの答え": [s0.NO_SCALE_ANSWER]}]
    got = sp.redecide_page("テスト#p1", items, table_of(), plans=plans)
    assert got["summary"] == {"後回し": 3, "決まった": 1, "人に聞く": 2, "問い": 1, "残り": 0}
    q = got["questions"][0]
    assert q["番号"] == "Q-p1-scale-g2" and q["入力の型"] == "I1" and q["種類"] == "縮尺" and q["手"] == "2-4b"
    assert q["図"] == ["S0-t-p1-f2", "S0-t-p1-f3"] and q["ほかの答え"] == [s0.NO_SCALE_ANSWER]
    assert got["figures"]["S0-t-p1-f2"]["問い"] == "Q-p1-scale-g2"


def test_deferred_scale_can_follow_verified_same_page_member_lines():
    # The peer and the detail each give the same member and separately identified edges.
    from src.services.harness_v2 import s2_spacing as sp

    def figure(number, ratio, known):
        return {"number": number, "bbox_pt": [0, 0, 40, 40], "state": "確定" if known else "不明",
                "mm_per_pt": ratio if known else None, "deferred": None if known else {"組": "Q-scale"},
                "data": {"lines": [[0, i, length * ratio, i, 0.2, False, "black"]
                                   for i, length in enumerate((10, 15, 20))]},
                "部材の線の照合": [{"部材の参照": "断面A・部材1", "辺": str(i), "線の番号": i}
                                 for i in range(3)]}

    goal = figure("detail", sp.PT_MM, False)
    peer = figure("plan", 10, True)
    items = [{"figure": f, "grids": {}, "spacings": {}} for f in (goal, peer)]
    good = sp.redecide_page("p1", items, {})
    assert good["figures"]["detail"]["結果"] == "決まった"
    assert good["figures"]["detail"]["figure"]["basis"] == "2-4b 同じ部材の線のつながり"
    peer["部材の線の照合"][2]["部材の参照"] = "別の部材"
    assert sp.redecide_page("p1", items, {})["figures"]["detail"]["結果"] == "人に聞く"



def test_scale_shelf_conflict_is_retained_even_when_notation_matches():
    fig = deferred(plan(decided=False), proposal=200)
    fig["own_notes"] = [{"mm_per_pt": 100 * s0.PT_MM, "text": "1/100"}]
    grids, own = run(fig)
    shelf = {"番号": fig["棚"], "仮置き": {"最初の読み": {"案": "1/200"}}}
    got = sp.redecide_figure(fig, grids, own, table_of(), "テスト#p1", shelf=shelf)
    assert got["結果"] == "人に聞く" and got["棚"]["最初の読み"] == "1/200"


def test_alternative_reads_edge_witnesses_for_a_member_named_by_floor_and_grid():
    def rectangular(number, scale, title):
        lines = [[10, 10, 30, 10, 0.2, False, "black"], [30, 10, 30, 20, 0.2, False, "black"],
                 [30, 20, 10, 20, 0.2, False, "black"], [10, 20, 10, 10, 0.2, False, "black"]]
        return {"number": number, "state": "確定", "mm_per_pt": scale, "title": title,
                "data": {"lines": [[*(scale * x for x in line[:4]), *line[4:]] for line in lines],
                         "texts": [{"text": "G1", "bbox_mm": [17 * scale, 14 * scale, 23 * scale, 16 * scale]}]}}

    first = rectangular("drawing-1", 10, "2階 X1×Y2 G1")
    second = rectangular("detail-1", s0.PT_MM, "2階 X1×Y2 G1")
    second.update({"state": "不明", "mm_per_pt": None})
    a, b = (sp.with_member_edges(f) for f in (first, second))
    assert len(sp.linked_scale_pairs(b, [a])) == 4
    assert {r["mm_per_pt"] for r in sp.linked_scale_pairs(b, [a])} == {10}
    second["title"] = "2階 X1×Y3 G1"
    assert sp.linked_scale_pairs(sp.with_member_edges(second), [a]) == []


def test_confirmed_scale_with_failed_real_size_opens_a_recheck_question():
    figure = deferred(with_dims([dim_h(50, 70, 130, 2000), dim_h(70, 90, 130, 2000),
                                 dim_v(110, 80, 30, 3000)]))
    figure.update(state="確定", deferred=None, mm_per_pt=100 * s0.PT_MM,
                  check={"result": "保留", "checked": 10, "mismatched": 3})
    grids, spans = run(figure)
    result = sp.redecide_page("p1", [{"figure": figure, "grids": grids, "spacings": spans}],
                                    {}, require_raw=True)

    (question,) = result["questions"]
    assert question["図"] == [figure["number"]] and question["頁"] == 1
    assert "3" in question["理由"] and "10" in question["理由"]
    assert result["figures"][figure["number"]]["結果"] == "人に聞く"
    assert result["figures"][figure["number"]]["問い"] == question["番号"]
