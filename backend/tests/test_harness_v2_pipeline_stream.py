"""大きな保存結果でも通常入口と同じ記録・版を渡す。"""

import asyncio
from hashlib import sha256
import json
import tracemalloc
from copy import deepcopy
from types import SimpleNamespace

from src.services.harness_v2 import pipeline, pipeline_stream


def test_report_row_index_retains_all_versions_with_bounded_decoded_data(tmp_path):
    path = tmp_path / "S10.json"
    rows = [
        {"番号": f"v-{n}", "状態": "不明", "独自欄": {"値": str(n) + "読" * 4096}}
        for n in range(256)
    ]
    pipeline.save_json(path, {"値の記録": rows, "records": [], "questions": []})
    tracemalloc.start()
    try:
        with pipeline_stream.stage_io(minimum_bytes=0):
            saved = pipeline.read_json(path)
            indexed = pipeline_stream.report_source(saved, ("値の記録",))["値の記録"]
            assert len(indexed) == len(rows)
            for actual, original in zip(indexed, rows):
                assert dict(actual) == original
            assert dict(indexed[0]) == rows[0]
            peak = tracemalloc.get_traced_memory()[1]
            # 通常の入口で既に展開・訂正した値は、古い保存位置より優先する。
            saved["値の記録"][0]["状態"] = "確定"
            assert pipeline_stream.report_source(saved, ("値の記録",))["値の記録"][0]["状態"] == "確定"
    finally:
        tracemalloc.stop()
    assert peak < path.stat().st_size // 3


def test_saved_stage_values_and_versions_survive_mutation(tmp_path):
    rows = [{"あ": "括弧 [,] と引用符 \" \\", "数": [True, None, -0.0]}, {"順": 2}]
    original = {"records": rows, "questions": [{"番号": "三"}], "差し替えた記録": [rows[1]],
                "質問の記録": [{"資料": {"qid": "Q12", "shown": {"日本語": "四"}}}], "人の答え": {}}
    source = tmp_path / "S8.json"
    pipeline.save_json(source, original)
    expected = pipeline.stage_versions({"S8": original})
    normal_read, normal_versions = pipeline.read_json, pipeline.stage_versions
    with pipeline_stream.stage_io(minimum_bytes=0):
        saved = pipeline.read_json(source)
        assert pipeline.stage_versions({"S8": saved}) == expected
        assert saved.get("質問の記録")[0]["資料"]["qid"] == "Q12"
        assert dict(saved) == original
        assert deepcopy(saved) == original
        assert json.loads(json.dumps(saved)) == original
        changed = deepcopy(original)
        saved["records"][0]["数"].append(9)
        changed["records"][0]["数"].append(9)
        assert pipeline.stage_versions({"S8": saved}) == normal_versions({"S8": changed}) != expected
        saved["人の答え"] = {"abc": "答え"}
        changed["人の答え"] = {"abc": "答え"}
        result = tmp_path / "S9.json"
        pipeline.save_json(result, saved)
        assert result.read_bytes() == (json.dumps(changed, ensure_ascii=False) + "\n").encode()
    assert (pipeline.read_json, pipeline.stage_versions) == (normal_read, normal_versions)


def test_measurement_reads_a_small_field_without_expanding_the_rest(tmp_path):
    path = tmp_path / "S8.json"
    text = "参照" * 500_000
    pipeline.save_json(path, {"未使用": text, "records": [{"値": i} for i in range(15_000)],
                              "questions": [{"番号": "1"}], "gate": {"門": "仮で進める"}})
    expected = pipeline.stage_versions({"S8": {"records": [{"値": i} for i in range(15_000)],
                                               "questions": [{"番号": "1"}]}})
    tracemalloc.start()
    try:
        with pipeline_stream.stage_io(minimum_bytes=0):
            saved = pipeline.read_json(path)
            assert saved["gate"]["門"] == "仮で進める"
            assert pipeline.stage_versions({"S8": saved}) == expected
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < len(text.encode()) // 2


def test_saved_values_support_dict_updates_merges_and_removals(tmp_path):
    source = tmp_path / "S8.json"
    pipeline.save_json(source, {"保留": [1], "資料": {"値": 2}, "説明": "語"})
    with pipeline_stream.stage_io(minimum_bytes=0):
        saved = pipeline.read_json(source)
        assert (saved | {"説明": "後"}) == {"保留": [1], "資料": {"値": 2}, "説明": "後"}
        saved = pipeline.read_json(source)
        assert ({"別": 3} | saved)["資料"] == {"値": 2}
        saved = pipeline.read_json(source)
        assert saved.setdefault("保留", []) == [1]
        assert saved.setdefault("追加", "四") == "四"
        saved |= {"追加": "五"}
        updated = {}
        updated.update(saved)
        assert updated["資料"] == {"値": 2}
        assert saved.pop("資料") == {"値": 2}
        assert saved.pop("なし", False) is False
        assert saved.popitem() == ("追加", "五")
        assert saved.popitem() == ("説明", "語")


def test_large_saved_receipt_uses_native_replay_checks(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline_stream, "_MIN_BYTES", 1)
    source = tmp_path / "S9.json"
    answer = {"success": True, "raw_response": "{}"}
    saved = {"番号": "問1", "型": "Q12", "試行": 1, "応答": answer,
             "資料の指紋": sha256(b"").hexdigest(), "表示文の指紋": sha256(b"sys\0prompt").hexdigest()}
    original = {"記録": {}, "資料": {"qid": "Q12", "shown": {"表": []}}, "試行": [saved]}
    pipeline.save_json(source, {"質問の記録": [original]})
    query = SimpleNamespace(number="問1", qid="Q12", base="Q12")
    with pipeline_stream.stage_io(minimum_bytes=0):
        receipts = pipeline.read_json(source)["質問の記録"]
        replay = pipeline.RecordedAnswers(receipts)
        assert asyncio.run(replay(query, 1, None, "sys", "prompt")) == answer
        assert not asyncio.run(replay(query, 1, None, "sys", "change"))["success"]
        assert receipts[0].get("資料")["qid"] == "Q12"
        assert json.loads(json.dumps(receipts)) == [original]


def test_question_stage_streams_source_rows_and_matches_eager_results_after_native_answer(tmp_path, monkeypatch):
    from contextlib import nullcontext
    from datetime import datetime, timezone
    from src.services.harness_v2 import gates, question_flow
    from src.services.harness_v2.pipeline_ai import MockAnswers, PipelineAI
    from test_harness_v2_c9_stage import EDGE, inputs

    stamp = datetime(2026, 12, 2, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return stamp if tz else stamp.replace(tzinfo=None)

    monkeypatch.setattr(pipeline, "datetime", Clock)
    monkeypatch.setattr(question_flow, "datetime", Clock)
    monkeypatch.setattr(question_flow, "time", SimpleNamespace(monotonic=lambda: 0.0))
    content = b"question-stage-input"
    pdf = tmp_path / "source.pdf"
    pdf.write_bytes(content)
    fingerprint = sha256(content).hexdigest()
    original = {"source_sha256": fingerprint, "pages": []}
    source = inputs(edges=({**EDGE, "接する物": "不明"},))
    stages = {name: {"records": [], "questions": [], "gate": {"門": gates.GO}, **item}
              for name, item in zip(pipeline.STAGES, [{}, {}, *source])}
    with PipelineAI(MockAnswers(), None, {}) as ai:
        stages["S9"] = pipeline._execute("S9", original, content, pdf, None, stages, ai, {}, None, tmp_path)
    question = next(q["番号"] for q in stages["S9"]["questions"] if q.get("辺の元記録") == "floor")
    monkeypatch.setattr(pipeline.s0, "load_truth", lambda _: original)
    eager = []
    for streaming in (False, True):
        directory = tmp_path / ("stream" if streaming else "eager")
        directory.mkdir()
        for name, stage in stages.items():
            pipeline.save_json(directory / f"{name}.json", {**stage, "原本の指紋": fingerprint})
        frozen = {p.name: p.read_bytes() for p in directory.glob("S*.json")}
        for n, answers in enumerate(({}, {question: {"選んだ": "小口"}})):
            expanded_arrays = []
            get = pipeline_stream._Field.read

            def observe(field, key):
                if key in {"records", "棚", "床の範囲", "差し替えた記録"}:
                    expanded_arrays.append(key)
                return get(field, key)

            with monkeypatch.context() as scope:
                scope.setattr(pipeline_stream._Field, "read", observe)
                with pipeline_stream.stage_io(minimum_bytes=0) if streaming else nullcontext():
                    pipeline.run_stage("S10", pdf, None, directory, answers=answers, question_settings={"now": stamp})
            current = pipeline.read_json(directory / "S10.json")
            if streaming:
                assert current == eager[n]
                if not answers:
                    assert expanded_arrays == []
            else:
                eager.append(current)
        assert all((directory / name).read_bytes() == data for name, data in frozen.items())
    after = eager[1]
    assert question in after["答えで閉じた問い"] and question in after["答えの記録"]
    assert after["質問の記録"] and after["上流の版"] and after["questions"]
    floor = next(row for row in after["値の記録"] if row["番号"] == "floor")
    assert floor["辺ごとの接する物"][0]["接する物"] == "小口"


def test_s8_uses_custom_record_lists_and_leaves_nonrecord_material_on_disk(tmp_path):
    from src.services.harness_v2 import s8_matching, s8_stage

    def row(number, refs):
        return {**s8_matching.record(number, "2-1", "元の記録", {}, "確定", "検算", extra_refs=refs),
                "段": "S2"}

    original = {"records": [row("元", ["先の根拠"])],
                "追加の台帳": [row("元", ["後の根拠"])],
                "質問の記録": [{"資料": {"shown": {"表": [{"番号": "問い"}]}}}],
                "呼び出さない資料": {"表": [{"番号": "審査"}]}}
    source = tmp_path / "S2.json"
    pipeline.save_json(source, original)

    def run(base):
        return s8_stage.run_stage(base, {}, {}, {}, {}, {}, reviewer=lambda _: {"ありえない": []})

    expected = run(original)
    assert any(r["値"].get("元の記録") == "後の根拠" for r in expected["records"])
    with pipeline_stream.stage_io(minimum_bytes=0):
        saved = pipeline.read_json(source)
        assert run(saved) == expected
        for key in ("呼び出さない資料", "質問の記録"):
            assert isinstance(dict.__getitem__(saved, key), pipeline_stream._Field)


def test_s9_reads_receipts_once_without_pinning_skipped_reviews(tmp_path):
    from src.services.harness_v2 import s9_stage

    original = {"質問の記録": [
        {"資料": {"qid": "Q12", "shown": {"表": [{"番号": "行"}]}}, "AI の問い": {"答え": {"ありえない": []}}},
        {"資料": {"qid": "Q5", "number": "照会1", "crops": []},
         "AI の問い": {"答え": {"幅": 500, "せい": 300}},
         "試行": [{"番号": "照会1", "型": "Q5"}], "採用した段の記録": [{"番号": "行1"}]},
    ]}
    source = tmp_path / "S8.json"
    pipeline.save_json(source, original)
    expected = s9_stage._prior_reads([original])
    assert expected["行1"]["照会1"]["型"] == "Q5"
    with pipeline_stream.stage_io(minimum_bytes=0):
        saved = pipeline.read_json(source)
        assert s9_stage._prior_reads([saved]) == expected
        assert isinstance(dict.__getitem__(saved, "質問の記録"), pipeline_stream._Field)


def test_question_stage_shares_repeated_text_without_sharing_mutable_fields(tmp_path):
    source = tmp_path / "S8.json"
    entry = {"対象": "同じ図の手拾いの場所", "頼った値": ["同じ元の記録番号"]}
    original = {"records": [entry, entry]}
    pipeline.save_json(source, original)
    with pipeline_stream.stage_io(minimum_bytes=0):
        first, second = pipeline_stream.read_rows(pipeline.read_json(source), "records")
        assert [first, second] == original["records"]
        assert first["対象"] is second["対象"]
        assert first["頼った値"][0] is second["頼った値"][0]
        first["頼った値"].clear()
        assert second["頼った値"] == entry["頼った値"]
