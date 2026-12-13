"""第 11 段の仮の数量の行を、場所・通り芯の区間・式・拾い方まで見せる。"""
from test_harness_v2_pipeline_view import record, run_view, stages

UNCONFIRMED = ["底面（型枠に入れていない）", "下端の高さ・位置・階の根拠"]
FORMULA = ["仮: 両側面 2 × 内法の長さ 8000.0mm × せい 700mm = 11.2000㎡／体積 幅 400mm × 長さ × せい = 2.2400m³"]


def support(number, symbol, crossing, mm, pt, outline=None):
    value = {"符号": symbol, "種類": "基礎の上の台", "積算の種類": "基礎柱", "階識別子": "基礎"}
    if crossing:
        value["交点"] = {"通り": crossing, "位置_mm": mm, "位置_紙pt": pt}
    if outline:
        value["外周_mm"] = outline
    return record(number, "交点の支え", value)


def build(*, crossings=True, line=True, face=True):
    saved = stages()
    first = support("S5-sup-1", "FP1", {"X": "Y4", "Y": "X4"} if crossings else None, [0, 0], [100, 200])
    last = support("S5-sup-2", "FP1", {"X": "Y4", "Y": "X5"}, [10000, 5000], [200, 300])
    value = {"符号": "FG1", "種類": "大梁", "階識別子": "基礎", "向き_deg": 90.0,
             "両端の支え": {"始端": "S5-sup-1", "終端": "S5-sup-2"}}
    if line:
        value["線の端_mm"] = [[[2000.04, 1000.0], [2000.04, 3000.0]], [[2400.0, 1000.0], [2400.0, 3000.0]]]
    if face:
        value["端の面の拾い方"] = {"採った扱い": "基礎柱の面まで（既定）", "基礎柱の面までの内法_mm": 9145.9,
                              "独立基礎の面までの内法_mm": 9040.3, "理由": "同じ交点に基礎柱がある"}
    ends = record("S5-ends", "梁端と支えの照合", value, state="仮", refs=["S5-sup-1", "S5-sup-2"])
    shape = record("S6-beam", "梁の形", {"符号": "FG1", "種類": "大梁", "階識別子": "基礎"},
                   state="仮", refs=["S5-ends"])
    # 値の端数: 0.1mm にそろう事を見る
    reading = record("S5-width", "幅の読み", {"符号": "FG1", "種類": "大梁", "幅_mm": 402.40000000000146},
                     state="仮", refs=["S5-ends"])
    quantity = record("S11-quantity", "部材の積算数量", {
        "部材の記録": "S6-beam", "符号": "FG1", "種類": "大梁", "階識別子": "基礎", "㎡": 11.2, "m³": 2.24,
        "計算の根拠": FORMULA, "未確認": UNCONFIRMED}, state="仮", source="検算", refs=["S6-beam", "S5-ends"])
    saved[5].update(支え=[first, last], 梁=[ends], records=[first, last, ends])
    saved[6].update(梁=[shape, reading], records=[shape, reading])
    saved[11].update(数量=[quantity], records=[quantity])
    return saved


def beam_row(tmp_path, **kind):
    proc, view = run_view(tmp_path, build(**kind))
    assert proc.returncode == 0, proc.stderr
    return next(r for r in view["行"] if r["符号"] == "FG1"), view


def test_beam_provisional_row_shows_place_span_formula_and_handling(tmp_path):
    row, _ = beam_row(tmp_path)
    # x は 0.01 pt/mm・y は 0.02 pt/mm で、(0,0) が (100,200) に当たる
    assert row["場所"]["bbox_紙pt"] == [120.0, 220.0, 124.0, 260.0]
    assert row["場所"]["通り芯の区間"] == {"通り": "Y4", "から": "X4", "まで": "X5"}
    assert row["数式"]["面積"] == {"式": "仮: 両側面 2 × 内法の長さ 8000.0mm × せい 700mm = 11.2000㎡",
                               "値": 11.2, "単位": "㎡"}
    assert row["数式"]["体積"] == {"式": "仮: 幅 400mm × 長さ × せい = 2.2400m³", "値": 2.24, "単位": "m³"}
    handling = {h["項目"]: h for h in row["拾い方"] if h["項目"] != "未確認"}
    assert handling["梁の長さ"]["採った扱い"] == "両端の支え（FP1（基礎柱）・FP1（基礎柱））の面から面まで（内法）"
    assert handling["型枠の面"]["既定"] is False
    assert [h["採った扱い"] for h in row["拾い方"] if h["項目"] == "未確認"] == UNCONFIRMED
    assert all(h["既定"] is False for h in row["拾い方"] if h["項目"] == "未確認")
    assert all(v["値"] == round(v["値"], 1) for v in row["読んだ値"] if isinstance(v["値"], float))


def test_beam_end_face_handling_shows_default_and_other_value(tmp_path):
    row, _ = beam_row(tmp_path)
    face, = [h for h in row["拾い方"] if h["項目"] == "梁の端の面"]
    assert face["既定"] is True
    assert face["採った扱い"].startswith("基礎柱の面まで（既定）")
    assert "9145.9mm" in face["採った扱い"] and "独立基礎の面までにすると内法は 9040.3mm" in face["採った扱い"]


def test_beam_without_end_face_record_has_no_end_face_item(tmp_path):
    row, _ = beam_row(tmp_path, face=False)
    assert all(h["項目"] != "梁の端の面" for h in row["拾い方"])


def test_support_without_crossing_leaves_span_null_with_reason(tmp_path):
    row, _ = beam_row(tmp_path, crossings=False)
    assert row["場所"]["通り芯の区間"] is None
    # 交点の対が一つしか残らず mm を紙座標へ直せない。出せない枠は null にして理由を残す
    assert row["場所"]["bbox_紙pt"] is None
    assert any("場所の枠を出せない" in t for t in row["決まらない理由"])
    assert any("通り芯の区間を出せない" in t for t in row["決まらない理由"])


def test_beam_without_line_ends_does_not_fail_and_keeps_original_box(tmp_path):
    row, _ = beam_row(tmp_path, line=False)
    assert row["状態"] == "仮"
    assert row["場所"]["bbox_紙pt"]  # 線の端が無いので、元の行の場所をそのまま残す
    assert any("場所の枠を出せない" in t for t in row["決まらない理由"])
    assert any(h["項目"] == "未確認" for h in row["拾い方"])


def test_support_provisional_row_uses_outline_box_and_split_formula(tmp_path):
    saved = build()
    outline = [[1000, 1000], [3000, 1000], [3000, 2000], [1000, 2000]]
    pillar = support("S5-pillar", "FP2", {"X": "Y1", "Y": "X1"}, [0, 0], [100, 200], outline)
    shape = record("S6-pillar", "基礎柱の形", {"符号": "FP2", "種類": "基礎柱", "階識別子": "基礎"},
                   state="仮", refs=["S5-pillar"])
    quantity = record("S11-pillar", "部材の積算数量", {
        "部材の記録": "S6-pillar", "符号": "FP2", "種類": "基礎柱", "階識別子": "基礎", "㎡": 0.55, "m³": 0.075,
        "計算の根拠": ["仮: 側面 外周の長さ 2191.6mm × 厚さ（高さ）250mm = 0.5479㎡／体積 平面 298618.3mm² × 250mm = 0.0747m³"],
        "未確認": UNCONFIRMED}, state="仮", source="検算", refs=["S6-pillar", "S5-pillar"])
    saved[5]["支え"].append(pillar); saved[5]["records"].append(pillar)
    saved[6]["支え"] = [shape]; saved[6]["records"].append(shape)
    saved[11]["数量"].append(quantity); saved[11]["records"].append(quantity)
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    row = next(r for r in view["行"] if r["符号"] == "FP2")
    assert row["場所"]["bbox_紙pt"] == [110.0, 220.0, 130.0, 240.0]
    assert row["数式"]["面積"]["式"].endswith("= 0.5479㎡") and "体積" not in row["数式"]["面積"]["式"]
    assert row["数式"]["体積"]["式"].startswith("仮: 平面 ")
    assert [h["項目"] for h in row["拾い方"]] == ["型枠の面", "未確認", "未確認"]


def test_row_without_provisional_quantity_is_unchanged(tmp_path):
    saved = build()
    saved[11]["数量"][0]["状態"] = "確定"
    saved[11]["records"][0]["状態"] = "確定"
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    row = next(r for r in view["行"] if r["符号"] == "FG1")
    assert row["状態"] == "確定"
    assert all(h["項目"] not in ("未確認", "梁の端の面", "梁の長さ") for h in row["拾い方"])
    assert "／体積 " in row["数式"]["面積"]["式"] and row["数式"]["体積"]["式"] == row["数式"]["面積"]["式"]


def test_report_type_comes_only_from_adopted_quantities_and_preserves_shape_category(tmp_path):
    saved = stages()
    saved[6].update(支え=[], 梁=[])
    saved[11]["数量"] = []

    def add(symbol, *, shape="基礎の上の台", kind="基礎柱", state="仮", area=0.55, volume=0.075):
        member = record(f"S6-{symbol}", "部材の形", {
            "符号": symbol, "種類": shape, "階識別子": "基礎", "積算の種類": "独立基礎",
        })
        saved[6]["梁" if shape == "大梁" else "支え"].append(member)
        saved[6]["records"].append(member)
        quantity = record(f"S11-{symbol}", "部材の積算数量", {
            "部材の記録": member["番号"], "符号": symbol, "種類": kind, "階識別子": "基礎",
            "㎡": area, "m³": volume, "計算の根拠": ["側面 2.2×0.25 = 0.55㎡", "体積 0.3×0.25 = 0.075m³"],
        }, state=state, source="検算", refs=[member["番号"]])
        saved[11]["数量"].append(quantity)
        saved[11]["records"].append(quantity)

    add("A")
    add("B", shape="大梁", kind="基礎梁", state="確定")
    add("C", area=None)
    add("D", kind=None)
    add("E", state="不明")
    add("F", area=None, volume=None)
    add("G", shape="大梁", kind="大梁")
    add("H", kind="種類が未確認")
    add("I", shape="未確認")
    proc, view = run_view(tmp_path, saved)
    assert proc.returncode == 0, proc.stderr
    rows = {row["符号"]: row for row in view["行"]}
    assert set(rows) == set("ABCDEFGHI")
    assert rows["A"]["区分"] == "柱の台" and rows["A"]["状態"] == "仮"
    assert rows["A"]["数式"]["面積"]["値"] == 0.55
    assert rows["B"]["区分"] == "大梁" and rows["B"]["状態"] == "確定"
    assert rows["C"]["数式"]["体積"]["値"] == 0.075
    shown = [(symbol, item["採った扱い"], item["既定"]) for symbol, row in rows.items()
             for item in row["拾い方"] if item["項目"] == "帳票の区分"]
    assert sorted(shown) == [("A", "基礎柱", False), ("B", "基礎梁", False), ("C", "基礎柱", False)]
