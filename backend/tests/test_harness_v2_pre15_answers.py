"""開発用回答の追加と、単独回答の差分を確かめる。"""

import importlib.util
import json
from pathlib import Path

VERIFY = Path(__file__).resolve().parents[2] / "docs" / "verification"
AREA = VERIFY / "harness-v2-pre15"


def test_added_answers_keep_existing_answers_and_mark_development_use():
    base = json.loads((VERIFY / "harness-v2-e2e/answers/B.json").read_text())
    combined = json.loads((AREA / "B.json").read_text())
    assert combined["原本の指紋"] == base["原本の指紋"]
    assert combined["AI への問い"] == base["AI への問い"]
    before = base["人への問い"]
    after = combined["人への問い"]
    assert {number: after[number] for number in before} == before
    added = set(after) - set(before)
    assert added
    evidence = (AREA / "evidence.md").read_text()
    questions = (AREA / "questions.md").read_text()
    for number in added:
        row = after[number]
        assert row["扱い"] == row["答え"]["理由"] == "開発用の代役・翔さんは未確認"
        assert evidence.count(f"| `{number}` |") == 1
        assert questions.count(f"| `{number}` |") == 1


def test_comparison_registers_a_change_outside_the_answer_dependencies():
    spec = importlib.util.spec_from_file_location("pre15_inspect", AREA / "inspect_run.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    def link(number, state, source=None):
        return {
            "番号": number, "状態": state, "値": {"断面の記録": source},
            "根拠の位置": {"頁": "p40"}, "頼った値": [source] if source else [],
        }

    target = {"番号": "table", "根拠の位置": {"頁番号": 59}}
    other = {"番号": "other-table", "根拠の位置": {"頁番号": 50}, "値": 1}
    before = {
        "照合": [link("dependent", "仮", "table"), link("independent", "仮")],
        "断面": [target, {**other, "差し替え": {"前の値": 2, "時刻": "01:00"}}],
    }
    after = {
        "照合": [link("dependent", "確定", "table"), link("independent", "確定")],
        "断面": [target, {**other, "差し替え": {"前の値": 2, "時刻": "01:30"}}],
    }
    result = module.compare_links(before, after, 59, "Q-role")
    assert result["答えに頼る符号"] == 1
    assert result["答えに頼らない符号"] == 1
    assert result["答えに頼らない差分"] == ["independent"]
    assert result["ほかの頁の断面台帳の値・状態の差分"] == []
    assert result["ほかの頁の断面台帳で時刻だけが違う件数"] == 1


def _table_fixture():
    from test_harness_v2_s3 import page

    raw = page([["符号", "幅×せい"], ["G1", "300×500"]])
    raw.words += [
        {**word, "text": word["text"].replace("G1", "G2"),
         "bbox": [value + (200 if i % 2 == 0 else 0) for i, value in enumerate(word["bbox"])]}
        for word in raw.words
    ]
    raw.segments += [(x + 200, y, u + 200, v, *style) for x, y, u, v, *style in raw.segments]
    intake = {"source_sha256": "fixture", "pages": [{"page": 1, "size_pt": [500, 300], "blocks": [
        {"number": "first", "bbox_pt": [0, 0, 150, 100], "block_kind": "表の罫線だけ"},
        {"number": "second", "bbox_pt": [200, 0, 350, 100], "block_kind": "表の罫線だけ"},
    ]}]}
    roles = [{"page": 1, "役目": "伏図", "図名": "梁リスト"}]
    return intake, roles, {1: raw}


def test_table_role_accepts_only_its_own_table_and_preserves_dimension_evidence():
    from src.services.harness_v2 import s3_lists

    args = _table_fixture()
    before = s3_lists.run_lists(*args)
    first, second = [q for q in before["questions"] if q["種類"] == "表の役目"]
    assert first["候補"] == ["使う", "使わない"]
    result = s3_lists.run_lists(*args, answers={
        first["番号"]: {"選んだ": "使う", "答えた人": "開発用"},
        second["番号"]: {"選んだ": "使わない"},
    })
    assert [(q["番号"], q["状態"]) for q in result["questions"]] == [
        (first["番号"], "閉じた"), (second["番号"], "閉じた"),
    ]
    (section,) = result["sections"]
    assert section["値"]["符号"] == "G1" and section["状態"] == "確定"
    assert "S3-fixture-p1-t1-role" in section["頼った値"]
    excluded = next(r for r in result["records"] if r["番号"] == "S3-fixture-p1-t2-role")
    assert excluded["値"]["役目"] == "使わない"
    assert [r["値"]["答えた人"] for r in result["records"]
            if r["番号"] == "S3-fixture-p1-t1-role"] == ["開発用"]


def test_role_answer_with_another_tables_bounds_is_retained_as_rejected():
    from src.services.harness_v2 import s3_lists

    args = _table_fixture()
    result = s3_lists.run_lists(*args, answers={
        "Q-S3-fixture-p1-t1-role": {"選んだ": "使う", "範囲_紙pt": [210, 10, 330, 70]},
    })
    question = next(q for q in result["questions"] if q["番号"].endswith("t1-role"))
    assert question["状態"] == "開いている"
    assert "範囲" in question["受けなかった答え"]


def test_pointed_grid_rejection_explains_missing_rails_and_headings():
    from src.services.harness_v2 import s3_lists

    intake, roles, raw = _table_fixture()
    raw[1].segments.clear()
    raw[1].words.clear()
    roles[0]["役目"] = "柱・梁・基礎リスト"
    result = s3_lists.run_lists(intake, roles, raw, answers={
        "Q-S3-fixture-p1-3-1-1": {"指した": [[10, 10, 100, 60]]},
    })
    question = result["questions"][0]
    assert "罫線" in question["受けなかった答え"]
    assert "見出し" in question["受けなかった答え"]
    assert question["指定範囲の再検算"][0]["見出し"] == 0


def test_adopted_split_can_be_followed_to_cells_and_sections():
    from src.services.harness_v2 import s3_stage

    intake, roles, raw = _table_fixture()
    roles[0]["図"] = [{"number": "adopted", "bbox_pt": [0, 0, 150, 100],
                     "役目": "柱・梁・基礎リスト", "役目の状態": "確定", "読む": True}]
    roles[0]["図名"] = "梁リスト"
    result = s3_stage.run_stage(intake, {"pages": roles, "records": [
        {"番号": "adopted-split", "問いの番号": "boundary", "出どころ": "人"},
    ], "questions": [
        {"番号": "boundary", "種類": "図の分け方", "状態": "閉じた", "頁": 1},
    ]}, {}, raw)
    (trace,) = result["表の境界からの追跡"]
    assert trace["番号"] == "boundary"
    (table,) = trace["表"]
    assert table["升目"] and table["断面"]
    assert table["表の記録"] == "S3-fixture-p1-t1-grid"


def test_answer_for_missing_table_is_explicitly_rejected():
    from src.services.harness_v2 import s3_lists

    args = _table_fixture()
    number = "Q-S3-fixture-p1-t9-role"
    result = s3_lists.run_lists(*args, answers={number: {"選んだ": "使う"}})
    question = next(q for q in result["questions"] if q["番号"] == number)
    assert question["受けなかった答え"]
    assert question["状態"] == "受けない"


def test_saved_role_answer_cannot_be_reapplied_to_a_different_table():
    from src.services.harness_v2 import pipeline, s3_lists

    intake, roles, raw = _table_fixture()
    number = "Q-S3-fixture-p1-t1-role"
    original = {number: {"選んだ": "使わない"}}
    accepted = s3_lists.run_lists(intake, roles, raw, answers=original)
    saved = pipeline._saved_human_answers(accepted["questions"], original)
    intake["pages"][0]["blocks"].pop(0)
    later = s3_lists.run_lists(intake, roles, raw, answers=saved)
    question = next(q for q in later["questions"] if q["番号"] == number)
    assert question["状態"] == "開いている"
    assert "範囲" in question["受けなかった答え"]
    assert [row["値"]["符号"] for row in later["sections"]] == ["G2"]


def test_using_a_table_leaves_its_unread_dimensions_open():
    from src.services.harness_v2 import s3_lists

    intake, roles, raw = _table_fixture()
    raw[1].words = [word for word in raw[1].words
                    if not (word["text"] == "300×500" and word["bbox"][0] < 150)]
    number = "Q-S3-fixture-p1-t1-role"
    result = s3_lists.run_lists(intake, roles, raw, answers={number: {"選んだ": "使う"}})
    questions = {q["番号"]: q for q in result["questions"]}
    assert questions[number]["状態"] == "閉じた"
    first = next(r for r in result["sections"] if r["値"]["符号"] == "G1")
    assert first["状態"] == "不明"
    assert not first.get("表の役目の確認待ち")
    assert questions[first["問いの番号"]]["状態"] == "開いている"
