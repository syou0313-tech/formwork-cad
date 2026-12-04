"""札で区別した交点と照合が済んだ梁の線を表示する。"""
from test_harness_v2_pipeline_view import record, run_view, stages


def test_verified_span_replaces_row_box_but_preserves_mark_reading(tmp_path):
    saved = stages()
    label_box = [19, 11, 21, 13]
    span_box = [2, 10, 80, 14]
    mark = record("S4-mark", "伏図の符号と位置", {"符号": "G", "種類": "大梁", "幅_mm": 350},
                  box=label_box)
    span = record("S4-span", "梁のスパン", {
        "符号": "G", "符号の札": mark["番号"], "線の照合済み": True,
        "線の端_mm": [[[0, 0], [8000, 0]], [[0, 350], [8000, 350]]],
        "通り芯の区間": {"X": ["X1", "X2"], "Y": ["Y1"]},
    }, refs=[mark["番号"]], box=span_box)
    member = record("S5-ends", "梁端と支えの照合",
                    {"符号": "G", "種類": "大梁", "符号の札": mark["番号"]}, refs=[span["番号"]])
    saved[4].update(符号=[mark], スパン=[span], records=[mark, span])
    saved[5].update(梁=[member], records=[member])
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    row, = view["行"]
    assert row["場所"] == {"頁": 1, "bbox_紙pt": span_box,
                         "通り芯の区間": {"通り": "Y1", "から": "X1", "まで": "X2"}}
    width, = row["読んだ値"]
    assert width["根拠の位置"]["bbox_紙pt"] == label_box


def test_only_label_in_identified_support_gets_its_crossing(tmp_path):
    saved = stages()
    def mark(i, box):
        return record(f"S4-mark-{i}", "伏図の符号と位置", {
            "符号": "C", "種類": "柱", "図": "A", "区間": {"X": ["X1"], "Y": ["Y1"]},
        }, box=box)
    marks = [mark(i, [x, 12, x + 2, 14]) for i, x in enumerate((10, 22, 90, 92))]
    exact = record("S5-support", "交点の支え", {
        "図": "A", "符号の札": ["C"], "通り": {"X": "X1", "Y": "Y1"},
    }, box=[9, 10, 14, 16])
    # この支えに同じ札が二枚。交点をどちらの行に写すか決められない。
    ambiguous = record("S5-ambiguous", "交点の支え", {
        "図": "A", "符号の札": ["C"], "通り": {"X": "X2", "Y": "Y1"},
    }, box=[85, 10, 100, 16])
    saved[4].update(符号=marks, records=marks)
    saved[5].update(records=[exact, ambiguous])
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    found = [(r["場所"]["bbox_紙pt"][0], r["場所"]["通り芯の区間"]) for r in view["行"]]
    assert found == [(10, {"交点": ["X1", "Y1"]}), (22, None), (90, None), (92, None)]


def test_candidate_span_and_two_axis_region_do_not_identify_a_grid_line(tmp_path):
    saved = stages()
    mark = record("S4-mark", "伏図の符号と位置", {
        "符号": "G", "種類": "大梁", "通り芯の区間": {"X": ["X1", "X2"], "Y": ["Y1", "Y2"]},
    }, box=[1, 1, 3, 3])
    candidate = record("S4-pair", "線の対の照合保留", {
        "符号の札": mark["番号"], "通り芯の区間": {"X": ["X1"], "Y": ["Y1", "Y2"]},
    }, state="仮", box=[0, 0, 5, 20])
    saved[4].update(符号=[mark], 形の観測用スパン=[candidate], records=[mark, candidate])
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    row, = view["行"]
    assert row["場所"] == {"頁": 1, "bbox_紙pt": [1, 1, 3, 3], "通り芯の区間": None}


def test_quantity_reference_to_other_span_does_not_change_location(tmp_path):
    saved = stages()
    marks = [record(f"S4-mark-{i}", "伏図の符号と位置", {"符号": "G", "種類": "大梁"},
                    box=[i, 0, i+1, 2]) for i in (1, 9)]
    span = record("S4-span", "梁のスパン", {
        "符号": "G", "符号の札": marks[1]["番号"], "線の照合済み": True,
        "通り芯の区間": {"X": ["X1", "X2"], "Y": ["Y2"]},
    }, refs=[marks[1]["番号"]], box=[4, 5, 18, 8])
    amount = record("S11-quantity", "部材の積算数量", {
        "部材の記録": marks[0]["番号"], "符号": "G", "種類": "大梁",
    }, refs=[marks[0]["番号"], span["番号"]])
    saved[4].update(符号=marks, スパン=[span], records=[*marks, span])
    saved[11].update(数量=[amount], records=[amount])
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    first, second = view["行"]
    assert first["場所"] == {"頁": 1, "bbox_紙pt": [1, 0, 2, 2], "通り芯の区間": None}
    assert second["場所"]["bbox_紙pt"] == [4, 5, 18, 8]


def test_same_identified_line_for_each_explicit_mark_in_saved_records(tmp_path):
    saved = stages()
    marks = [record(f"S4-mark-{i}", "伏図の符号と位置", {"符号": "G", "種類": "大梁"},
                    box=[i, 0, i+1, 2]) for i in (1, 2, 3)]
    ids = [m["番号"] for m in marks[:2]]
    span = record("S4-joined", "梁のスパン", {
        "符号": "G", "符号の札": ids[0], "候補の札": ids, "決めた道": "符号の札",
        "同定した線の対": {"元の対の記録": ["line-a", "line-b"]}, "線の照合済み": False,
        "通り芯の区間": None,
    }, state="仮", refs=ids, box=[0, 0, 10, 3])
    saved[4].update(符号=marks, records=[*marks, span])
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    assert [r["場所"]["bbox_紙pt"] for r in view["行"]] == [
        [0, 0, 10, 3], [0, 0, 10, 3], [3, 0, 4, 2]]
