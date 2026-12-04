"""部材の行で、読みが重なった時も出どころと未決の理由をたどれる。"""

from test_harness_v2_pipeline_view import building, run_view


def test_equal_readings_share_origins_and_missing_reasons_stay_on_row(tmp_path):
    saved = building()
    saved[4]["符号"][0]["値"].update({"幅_mm": None, "内法の長さ_mm": None})
    saved[4]["符号"][0]["理由"] = "文字の読みは保留"
    saved[6]["梁"][0]["値"].update({"幅_mm": 450, "内法の長さ_mm": None})
    saved[6]["梁"][0]["理由"] = "端の位置は未決"
    result, view = run_view(tmp_path, saved)
    assert result.returncode == 0, result.stderr
    row = next(r for r in view["行"] if r["符号"] == "FG1")
    readings = row["読んだ値"]
    width, = [v for v in readings if v["名前"] == "幅"]
    assert (width["値"], width["出どころ"]) == (450, "図面の線／人の答え")
    assert width["記録の番号"] == "S6-beam-1"
    assert width["根拠の位置"]["bbox_紙pt"] == [11, 21, 19, 23]
    without_length, = [v for v in readings if v["名前"] == "内法の長さ"]
    assert without_length["値"] is None and readings[-1] == without_length
    assert {"文字の読みは保留", "端の位置は未決"} <= set(row["決まらない理由"])
    other = next(r for r in view["行"] if r["符号"] == "FG2")
    assert [v["出どころ"] for v in other["読んだ値"] if v["名前"] == "幅"] == ["人の答え"]


def test_disagreeing_readings_keep_both_values_and_flag_dimension(tmp_path):
    saved = building()
    saved[6]["梁"][0]["値"]["幅_mm"] = 400
    result, view = run_view(tmp_path, saved)
    assert result.returncode == 0, result.stderr
    row = next(r for r in view["行"] if r["符号"] == "FG1")
    assert [(v["値"], v["出どころ"]) for v in row["読んだ値"] if v["名前"] == "幅"] == [
        (400, "図面の線"), (450, "人の答え")]
    assert any("幅" in reason and "読みが食い違う" in reason for reason in row["決まらない理由"])


def test_equal_readings_keep_mark_position_when_quantity_and_beam_have_other_positions(tmp_path):
    saved = building()
    mark = saved[4]["符号"][0]
    beam = saved[6]["梁"][0]
    quantity = saved[11]["数量"][0]
    for item, bounds in ((mark, [2, 3, 4, 5]), (beam, [0, 1, 50, 6]), (quantity, [7, 8, 9, 10])):
        item["値"]["幅_mm"] = 450
        item["根拠の位置"]["紙の上の位置"]["bbox_pt"] = bounds
    result, view = run_view(tmp_path, saved)
    assert result.returncode == 0, result.stderr
    row = next(r for r in view["行"] if r["符号"] == "FG1")
    width, = [v for v in row["読んだ値"] if v["名前"] == "幅"]
    assert width["記録の番号"] == mark["番号"]
    assert width["根拠の位置"] == {"頁": 1, "bbox_紙pt": [2, 3, 4, 5]}
    assert set(width["出どころ"].split("／")) == {"図面の線", "人の答え", "検算", "図面の文字"}
