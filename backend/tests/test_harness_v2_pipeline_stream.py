"""大きな保存結果でも通常入口と同じ記録・版を渡す。"""

import asyncio
from hashlib import sha256
import json
import tracemalloc
from copy import deepcopy
from types import SimpleNamespace

from src.services.harness_v2 import pipeline, pipeline_stream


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
