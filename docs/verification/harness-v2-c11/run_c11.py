"""保存した前段の記録を一棟だけ読み、計算・帳票を代役の審査で測る。"""

import argparse
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
import json
import mmap
import os
from pathlib import Path

from openpyxl import load_workbook
from pypdf import PdfReader

from src.services.harness_v2 import gates, pipeline, s8_stage, s9_review, s11_stage
from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI
from src.services.harness_v2.s11_reports import AMOUNT_COLUMNS, amount_totals

FIELDS = {
    "S5": s8_stage.MEMBER_KEYS,
    "S6": s8_stage.MEMBER_KEYS,
    "S7": ("梁の高さ", "柱の高さ", "床の高さ"),
    "S8": ("部材の突き合わせ", "帳票の付録"),
    "S9": ("帳票の検算", "帳票の付録", "帳票の段別測定"),
}
SAVED_STAGE_DEFAULTS = {"S7": "/tmp/formwork-c7", "S8": "/tmp/formwork-c8", "S9": "/tmp/formwork-c9"}


def _reader():
    path = (
        Path(__file__).resolve().parent.parent
        / "harness-v2-c10"
        / "read_saved_stage.py"
    )
    spec = spec_from_file_location("c10_saved_stage", path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _saved_records(raw, start, reader, stage):
    for a, b in reader._array_items(raw, start):
        row = reader._decode(raw, a, b)
        if (
            row.get("状態") == "手拾い"
            or row.get("手") == f"{stage[1:]}-門"
            or row.get("番号") == f"{stage}-gate"
            or stage == "S1" and row.get("番号", "").endswith("-title")
            or stage == "S9" and _comparison_record(row)
        ):
            yield row


def _comparison_record(row):
    value = row.get("値")
    return isinstance(value, dict) and (
        value.get("検査") == "帳票の比較" or s9_review.comparison(row) is not None
    )


def saved_inputs(args, reader):
    before, reviews, fingerprint = {}, {}, None
    for n in range(10):
        stage = f"S{n}"
        override = {"S7": args.height, "S8": args.matching, "S9": args.checks}.get(stage)
        path = (override or args.input) / args.棟 / f"{stage}.json"
        if override is None and stage in SAVED_STAGE_DEFAULTS and not path.is_file():
            path = Path(SAVED_STAGE_DEFAULTS[stage]) / args.棟 / path.name
        fields = {*FIELDS.get(stage, ()), "原本の指紋", "gate", "帳票の段別測定",
                  "帳票の読み直し資料", "審査に渡した表"}
        with (
            path.open("rb") as stream,
            mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as raw,
        ):
            entries = list(reader._object_items(raw, reader.WHITE.match(raw).end()))
            saved = {
                key: reader._decode(raw, start, end)
                for key, start, end in entries
                if key in fields
            }
            if record_start := next((a for key, a, _ in entries if key == "records"), None):
                saved["records"] = list(_saved_records(raw, record_start, reader, stage))
        current = saved.pop("原本の指紋", None)
        if not current or (fingerprint is not None and fingerprint != current):
            raise ValueError(f"{stage} の原本の指紋が前の段と一致しません")
        fingerprint = current
        reviews[stage] = s8_stage.review_context(saved, stage)
        before[stage] = saved
    return before, reviews, fingerprint


def _candidate_numbers(before):
    selected = {
        item["番号"]
        for stage, keys in FIELDS.items()
        for key in keys
        if key not in ("帳票の付録", "帳票の段別測定")
        for item in before[stage].get(key, ())
        if item.get("番号")
    }
    selected.update(
        item["値"]["部材の番号"]
        for item in before["S8"].get("部材の突き合わせ", ())
        if item.get("値") and item["値"].get("部材の番号")
    )
    return selected


def saved_questions(path, fingerprint, selected, reader):
    fields = ("帳票の付録", "帳票の段別測定", "人の答え", "原本の指紋", "gate", "審査に渡した表",
              "数量への記録の番号", "除いた記録", "追加の引き渡し", "棚")
    with (
        path.open("rb") as stream,
        mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as raw,
    ):
        indices = {
            key: (start, end)
            for key, start, end in reader._object_items(
                raw, reader.WHITE.match(raw).end()
            )
            if key in (*fields, "値の記録", "questions")
        }
        saved = {
            key: reader._decode(raw, *indices[key]) for key in fields if key in indices
        }
        if not fingerprint or fingerprint != saved.pop("原本の指紋", None):
            raise ValueError("S10 の原本の指紋が前の段と一致しません")
        rows, locations, links = {}, {}, {}
        for start, end in reader._array_items(raw, indices["値の記録"][0]):
            row = reader._decode(raw, start, end)
            number = row["番号"]
            locations[number] = start, end
            if target := row.get("差し替え先"):
                links[number] = target
            if number in selected or row.get("状態") == "手拾い":
                rows[number] = row
            elif row.get("状態") == "仮":
                rows[number] = {
                    key: row[key] for key in ("番号", "段", "手", "状態", "対象", "理由", "頼った値",
                                              "根拠の位置", "差し替え先", "仮置き") if key in row
                }
                value = row.get("値")
                rows[number]["値"] = ({"行き先": value["行き先"]}
                                       if isinstance(value, dict) and "行き先" in value else {})
        seen = set()
        additions = {n for columns in saved.get("追加の引き渡し", {}).values() for values in columns.values()
                     for n in values}
        pending = list(selected | additions | {n for n, row in rows.items() if row["状態"] == "手拾い"})
        while pending:
            number = pending.pop()
            if number in seen or number not in locations:
                continue
            seen.add(number)
            if number in links:
                pending.append(links[number])
            rows[number] = reader._decode(raw, *locations[number])
            pending.extend(rows[number].get("頼った値", ()))
            value = rows[number].get("値")
            if isinstance(value, dict):
                pending.extend(value.get("接続部材の記録") or ())
        saved["値の記録"] = list(rows.values())
        questions = []
        for start, end in reader._array_items(raw, indices["questions"][0]):
            group = reader._decode(raw, start, end)
            # 項目の原文・画像は S10 に残る。S11 は門で数える状態と元番号を読む。
            if group.get("項目"):
                group["項目"] = [
                    {key: q[key] for key in ("番号", "状態") if key in q}
                    for q in group["項目"]
                ]
            questions.append(group)
        saved["questions"] = questions
    return saved


def verify(result, receipts, out, before, question):
    measure = result["測定"]
    rows = result["数量"]
    states = Counter(row["状態"] for row in rows)
    assert measure["帳票の行"] == {state: states[state] for state in s11_stage.STATES}
    assert len({row["番号"] for row in rows}) == len(rows) == measure["帳票の候補行"]
    assert all(
        row["値"]["㎡"] is None and row["値"]["m³"] is None
        for row in rows
        if row["状態"] == "不明"
    )
    assert measure["前の段に足りない欄の件数"] == sum(measure["不足した欄"].values())
    assert result["帳票の段別測定"][-1]["測定"] == result["gate"]
    assert all(row["値"]["部材の記録"] in row["頼った値"] for row in rows)
    handed_over = {r["番号"] for stage in (*before.values(), question) for r in stage.get("records", ())
                   if r.get("状態") == "手拾い" and not r.get("差し替え先")}
    proof = result["手拾い"]
    recorded = set(proof["不足"]) | {r["番号"] for r in proof["一覧"]}
    replacements = {r["番号"] for r in question["値の記録"] if r.get("差し替え先")
                    or r.get("状態") != "手拾い"}
    assert handed_over - replacements <= recorded
    saved_gates = {r["番号"] for stage in before.values() for r in stage.get("records", ())
                   if r.get("段") and r.get("手") == f"{r['段'][1:]}-門"}
    assert saved_gates <= {entry["門の記録"] for entry in result["帳票の段別測定"]}
    receipt = receipts["S11-review"]
    delivered = sum(
        trial["型"] == "Q12" and not trial.get("呼ばなかった")
        for trial in receipt["試行"]
    )
    assert measure["質問の条件"]["Q12"] == {"評価": 1, "呼び出し": delivered}
    assert delivered == 1 and receipt["資料"]["crops"] == []
    assert receipt["指示文"]["型"] == "Q12" and not result["審査"]["確認した不一致"]
    shown = receipt["資料"]["shown"]
    assert sum(row["部材数"] for row in shown["表"]) == len(rows)
    assert shown["門の数"]["部材別の数量"] == list(result["gate"]["測定"]["部材別の数量"])
    expected_counts = {kind: sum(row["値"][unit] is not None for row in rows)
                       for unit, kind in (("㎡", "面積あり"), ("m³", "体積あり"))}
    assert expected_counts == {kind: sum(row[kind] for row in shown["表"]) for kind in expected_counts}
    files = result["帳票のファイル"]
    page_counts = {}
    if files:
        for edition, paths in files.items():
            with (out / paths["Excel"]).open("rb") as stream:
                book = load_workbook(stream, read_only=True)
                model = result["帳票"][edition]
                assert book["Details"].max_row - 1 == len(model["明細"])
                assert {
                    unit: book["Summary"][f"B{i}"].value
                    for i, unit in enumerate(("㎡", "m³"), 2)
                } == model["合計"]
                exported = book["Details"].iter_rows(
                    min_row=2, min_col=4, max_col=5, values_only=True
                )
                assert (
                    amount_totals(
                        dict(zip(AMOUNT_COLUMNS.values(), amounts))
                        for amounts in exported
                    )
                    == model["合計"]
                )
                book.close()
            pages = PdfReader(out / paths["PDF"]).pages
            page_counts[edition] = len(pages)
            assert page_counts[edition] > 0
            banner = "".join(model["表紙"]["頁上の印"].split())
            if banner:
                assert all(
                    banner in "".join(page.extract_text().split()) for page in pages
                )
        assert measure["帳票の発行行"] == len(result["帳票"]["社内向け"]["明細"])
    else:
        assert result["gate"]["門"] == gates.STOP and measure["帳票の発行行"] == 0
        assert not any(out.glob("S11-*.xlsx")) and not any(out.glob("S11-*.pdf"))
    return delivered, page_counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("棟", choices=("A", "B"))
    parser.add_argument("--input", type=Path, default=Path("/tmp/formwork-flow3"))
    parser.add_argument("--height", type=Path)
    parser.add_argument("--matching", type=Path)
    parser.add_argument("--checks", type=Path)
    parser.add_argument("--questions", type=Path, default=Path("/tmp/formwork-c10"))
    parser.add_argument("--output", type=Path, default=Path("/tmp/formwork-c11"))
    args = parser.parse_args()
    question_path = args.questions / args.棟 / "S10.json"
    if not question_path.is_file():
        parser.error(f"人への質問の保存記録がありません: {question_path}")
    os.umask(0o077)
    reader = _reader()
    before, _, fingerprint = saved_inputs(args, reader)
    question = saved_questions(
        question_path,
        fingerprint,
        _candidate_numbers(before),
        reader,
    )
    out = args.output / args.棟
    out.mkdir(parents=True, exist_ok=True)
    with PipelineAI(MockAnswers(), None, {}) as ai:
        result = s11_stage.run_saved_stages({**before, "S10": question}, ai, out=out)
        receipts = pipeline.stage_receipts(ai, result)
    calls, page_counts = verify(result, receipts, out, before, question)
    measure = {
        **result["測定"],
        "答える相手": "代役:normal",
        "代役へ渡った回数": {"Q12": calls},
        "確認用PDFの頁数": page_counts,
    }
    result.update(
        {
            "原本の指紋": fingerprint,
            "答える相手": "代役:normal",
            "通しの測定": measure,
            "質問の記録": list(receipts.values()),
            "審査に渡した表": pipeline.review_summary(receipts),
        }
    )
    pipeline.save_json(out / "S11.json", result)
    pipeline.save_json(out / "S11-測定.json", measure)
    print(json.dumps(measure, ensure_ascii=False))


if __name__ == "__main__":
    main()
