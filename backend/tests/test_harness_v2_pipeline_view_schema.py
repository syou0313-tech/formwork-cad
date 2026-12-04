"""表示用の見本と、保存済みの段から作った JSON を同じ必須欄・型で検査する。"""

import json
from pathlib import Path
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = Path("docs/verification/2026-12-04-shape-prompts/表示用のまとめ-見本.json")
NUMBER = (int, float)
NULL = type(None)
STATES = {"確定", "仮", "不明", "手拾い"}


def fields(obj, **required):
    assert isinstance(obj, dict)
    for key, types in required.items():
        assert key in obj, key
        assert type(obj[key]) in (types if isinstance(types, tuple) else (types,)), key


def box(value):
    if value is not None:
        assert type(value) is list and len(value) == 4
        assert all(type(coord) in NUMBER for coord in value)


def strings(values):
    assert all(isinstance(item, str) for item in values)


def check_row(row):
    fields(row, 番号=str, 区分=str, 符号=(str, NULL), 階=(str, NULL), 場所=dict, 読んだ値=list,
           拾い方=list, 数式=dict, 状態=str, 決まらない理由=list, 先に答える問い=list)
    assert row["区分"] in {"基礎梁", "独立基礎", "柱の台", "柱", "大梁", "小梁", "床", "壁", "種類が未確認"}
    assert row["状態"] in STATES
    strings(row["決まらない理由"])
    strings(row["先に答える問い"])
    fields(row["場所"], 頁=(int, NULL), bbox_紙pt=(list, NULL), 通り芯の区間=(dict, NULL))
    box(row["場所"]["bbox_紙pt"])
    for reading in row["読んだ値"]:
        fields(reading, 名前=str, 値=(*NUMBER, NULL), 単位=(str, NULL), 出どころ=(str, NULL))
        if reading["値"] is None:
            fields(reading, 決まらない理由=str)
        else:
            fields(reading, 出どころ=str, 根拠の位置=dict, 記録の番号=str)
            fields(reading["根拠の位置"], 頁=(int, NULL), bbox_紙pt=(list, NULL))
            box(reading["根拠の位置"]["bbox_紙pt"])
    for handling in row["拾い方"]:
        fields(handling, 項目=str, 採った扱い=str, 既定=bool)
    fields(row["数式"], 面積=(dict, NULL), 体積=(dict, NULL))
    for name, unit in (("面積", "㎡"), ("体積", "m³")):
        formula = row["数式"][name]
        if formula is not None:
            fields(formula, 式=str, 値=NUMBER, 単位=str)
            assert formula["単位"] == unit


def check_view(view):
    fields(view, 版=int, 原本の指紋=str, 作った版=str, 作った時刻=str, 進み=list, 行=list, 問い=list, 数=dict)
    assert view["版"] == 1
    for stage in view["進み"]:
        fields(stage, 段=str, 門=str, 決まった=int, 全部=int)
    for row in view["行"]:
        check_row(row)
    for question in view["問い"]:
        fields(question, 番号=str, 段=str, 問いの文=str, 理由=str, 入力の型=(str, NULL), 候補=list,
               見せる図=dict, 答えると決まる行=list, 状態=str, 答え=(dict, list, str, int, float, bool, NULL))
        strings(question["答えると決まる行"])
        crop = question["見せる図"]
        fields(crop, 頁=(int, NULL), 範囲_紙pt=(list, NULL), 印=list)
        box(crop["範囲_紙pt"])
        for mark in crop["印"]:
            assert mark is not None
            box(mark)
    counts = view["数"]
    fields(counts, 区分ごとの行=dict, 状態ごとの行=dict, 面積=dict, 開いている問い=int,
           行にしなかった記録=list, 多すぎる=(dict, NULL))
    assert counts["状態ごとの行"].keys() == STATES
    for counter in (counts["区分ごとの行"], counts["状態ごとの行"]):
        assert all(type(n) is int and n >= 0 for n in counter.values())
    fields(counts["面積"], 確定=NUMBER, 仮=NUMBER)
    for discarded in counts["行にしなかった記録"]:
        fields(discarded, 理由=str, 件数=int)


def test_saved_stage_cli_conforms_to_example(tmp_path):
    source = tmp_path / "stages"
    target = tmp_path / "view"
    source.mkdir()
    target.mkdir()
    stages = []
    for i in range(12):
        metric = {"段": f"S{i}", "門": "仮で進める", "決まった": 0, "全部": 1}
        stages.append({"通しの測定": metric, "原本の指紋": "c" * 64, "gate": metric,
                       "records": [], "questions": []})
        (source / f"S{i}-測定.json").write_text(json.dumps(metric), encoding="utf-8")

    paper = [25.0, 60.0, 39.0, 67.0]
    position = {"頁": 1, "bbox_mm": None, "紙の上の位置": {"bbox_pt": paper, "単位": "紙上mm"}}
    symbol = {
        "段": "S4", "番号": "S4-symbol", "対象": "伏図の符号と位置",
        "値": {"符号": "B7", "種類": "小梁", "床の階": "2FL", "階識別子": "2FL", "bbox_紙pt": paper},
        "出どころ": "文字", "理由": "断面を確認する", "状態": "仮", "確かめ": "未", "頼った値": [],
        "根拠の位置": position, "問いの番号": None,
    }
    stages[4].update({"符号": [symbol], "records": [symbol]})
    quantity = {
        "番号": "S4-symbol-S11-quantity", "段": "S11", "手": "11-1", "対象": "部材の積算数量",
        "値": {"部材の記録": "S4-symbol", "符号": "B7", "種類": "小梁", "階識別子": "2FL",
              "㎡": None, "m³": None, "計算の根拠": []},
        "根拠の位置": position, "出どころ": "検算", "頼った値": ["S4-symbol"],
        "状態": "不明", "確かめ": "未", "理由": "寸法の読みが足りない", "問いの番号": "Q-S4-symbol-S11-quantity",
    }
    question = {
        "番号": quantity["問いの番号"], "段": "S11", "手": "11-1", "種類": "手拾い", "対象": symbol["番号"],
        "問い": "手拾いした数量と計算式を入力してください", "理由": quantity["理由"], "入力の型": "I7",
        "候補": [], "状態": "開いている", "答え": None, "頼った値": [symbol["番号"]],
        "頁": 1, "見せる図": position,
    }
    stages[11].update({"数量": [quantity], "records": [quantity], "questions": [question]})
    for i, saved in enumerate(stages):
        (source / f"S{i}.json").write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

    subprocess.run([sys.executable, str(ROOT / "docs/verification/harness-v2-e2e/make_view.py"),
                    str(source), "--out", str(target), "--commit", "deb0123"], check=True)
    view = json.loads((target / "表示用のまとめ.json").read_text(encoding="utf-8"))
    check_view(view)
    assert [part["段"] for part in view["進み"]] == [f"S{i}" for i in range(12)]
    assert [row["符号"] for row in view["行"]] == ["B7"]
    assert [item["番号"] for item in view["問い"]] == [question["番号"]]


def test_published_example_conforms_when_available():
    # 見本を取り込んだ枝や、見本の作業ツリーが隣にある場合に同じ検査を適用する。
    for path in (ROOT / EXAMPLE, ROOT.parent / "prompts-shape" / EXAMPLE):
        if path.is_file():
            check_view(json.loads(path.read_text(encoding="utf-8")))
