from src.services.harness_v2 import s2_levels as levels


def test_written_offsets_use_floor_datum_and_keep_missing_column_base():
    ledger = levels.height_ledger(
        [], [("設計GL=-300", "p1", "f1"), ("KBM=GL-500", "p1", "f1")],
        floors=["1階", "2階"],
    )
    book = ledger["棟"]["全体"]
    assert book["GL"]["高さ_1階基準_mm"] == -300
    assert book["別の基準"]["KBM"]["高さ_1階基準_mm"] == -800
    assert book["階"]["1FL"]["階識別子"] == "1FL"
    assert book["階"]["1FL"]["床からの高さ_mm"] == 0
    assert book["階"].get("2FL") is None
    assert levels.relative_height(book, "2FL", -300) is None
    assert levels.relative_height(book, "1FL", -300)["床からの高さ_mm"] == -300
    assert levels.relative_height(book, "1FL", None) is None
    assert any("2FL" in q["候補"] for q in ledger["questions"])
    assert book["梁天端の既定"]["道"] == "⑤"
    assert book["梁天端の既定"]["状態"] == "仮"


def test_ranked_section_conflict_uses_elevation_and_records_question(monkeypatch):
    def read(figure, page, role):
        value = figure["height"]
        return {"levels": {}, "questions": [], "offsets": [], "totals": [], "頁": page,
                "edges": [{"下": "1FL", "上": "2FL", "値": value, "状態": "確定",
                           "重み": levels.ROLE_RANK[role], "図": figure["number"], "頁": page,
                           "出どころ": "線+文字"}]}

    monkeypatch.setattr(levels, "read_levels", read)
    items = [{"figure": {"number": "a", "height": 3200}, "page": "p1", "role": "軸組図"},
             {"figure": {"number": "b", "height": 3400}, "page": "p2", "role": "断面図"}]
    result = levels.height_ledger(items)
    assert result["棟"]["全体"]["階"]["2FL"]["高さ_1階基準_mm"] == 3200
    assert any(q["候補"] == [3200, 3400] for q in result["questions"])


def test_invalid_floor_answer_keeps_ledger_unchanged():
    ledger = levels.height_ledger([], floors=["1階", "2階"])
    assert levels.answer_floors(ledger, "全体", {"1FL": 200, "2FL": 3200})["結果"] == "打ち直し"
    assert levels.answer_floors(ledger, "全体", {"1FL": 0, "2FL": 3200})["階"]["2FL"]["高さ_1階基準_mm"] == 3200
    assert any(r["出どころ"] == "人の答え" for r in ledger["records"])


def test_equal_priority_inconsistent_height_cycle_does_not_export_absolute_elevation():
    def edge(low, high, value):
        return {"下": low, "上": high, "値": value, "重み": 0, "状態": "確定", "図": "f"}

    points, clashes = levels._solve([
        edge("1FL", "2FL", 3000), edge("2FL", "3FL", 3000), edge("1FL", "3FL", 6400),
    ])
    assert set(points) == {"1FL"}
    assert clashes[-1]["使う"] is False


def test_floor_table_can_supply_height_without_inventing_a_roof():
    from src.services.harness_v2 import s0_intake as s0

    tokens = [("階高", [10, 0, 16, 2]), ("1階", [0, 4, 3, 6]), ("3000", [10, 4, 16, 6]),
              ("2階", [0, 8, 3, 10]), ("3200", [10, 8, 16, 10]), ("3階", [0, 12, 3, 14])]
    words = [{"text": text, "bbox": box, "dir": "h", "size": 2} for text, box in tokens]
    raw = s0.PageRaw(1, (50, 30), words=words)
    data = s0.to_actual(raw, None, s0.PT_MM)
    items = [{"figure": {"number": "f", "data": data}, "page": "p1", "role": "特記仕様"}]
    book = levels.height_ledger(items, floors=["1階", "2階", "3階"])["棟"]["全体"]
    assert book["階"]["3FL"]["高さ_1階基準_mm"] == 6200
    assert book["階"]["2FL"]["道"] == "①+②"
    assert "RFL" not in book["階"]



def test_contradictory_beam_top_notes_are_not_resolved_by_input_order():
    result = levels.height_ledger([], [("特記なき梁天端はスラブ天端とする", "p1", "f1"),
                                       ("特記なき梁天端はFL-120とする", "p2", "f2")])
    book = next(iter(result["棟"].values()))
    assert book["梁天端の既定"]["状態"] == "不明"
    assert {q["入力の型"] for q in result["questions"] if q["番号"].endswith("-beam-top")} == {"I3"}
