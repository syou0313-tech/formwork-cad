"""保存された段の巨大な不要欄、エスケープ、欠けた末尾を合成データで確かめる。"""
import json
import tracemalloc

import pytest

from src.services.harness_v2.pipeline_view import stage_fields


def test_ignored_field_and_quotes_cross_read_boundaries(tmp_path):
    path = tmp_path / "S10.json"
    unit = json.dumps('"\\}{[]あ' * 12000, ensure_ascii=False).encode()
    with path.open("wb") as out:
        out.write(b'{"unread":[')
        for i in range(48):
            if i:
                out.write(b',')
            out.write(unit)
        out.write(b'],"records":[{"n":1},{"n":2}],"stamp":"ok"}')
    tracemalloc.start()
    try:
        assert list(stage_fields(path, {"records"}, {"stamp"})) == [
            ("records", {"n": 1}), ("records", {"n": 2}), ("stamp", "ok")]
        assert tracemalloc.get_traced_memory()[1] < path.stat().st_size // 2
    finally:
        tracemalloc.stop()


def test_truncated_stage_rejected(tmp_path):
    path = tmp_path / "S10.json"
    path.write_bytes(b'{"records":[{"n":1}],"unused":{"nested":[')
    with pytest.raises(ValueError):
        list(stage_fields(path, {"records"}, set()))


def test_single_stage_question_group_is_streamed_by_child(tmp_path):
    path = tmp_path / "S8.json"
    entry = json.dumps({"番号": "one", "問い": "recheck", "参考": "x" * 48000}).encode()
    with path.open("wb") as out:
        out.write('{"questions":[{"番号":"bundle","項目":['.encode())
        for i in range(200):
            if i:
                out.write(b",")
            out.write(entry)
        out.write(b']}]}')
    tracemalloc.start()
    try:
        for _, group in stage_fields(path, {"questions"}, set()):
            assert sum(child["番号"] == "one" for child in group["項目"]) == 200
        assert tracemalloc.get_traced_memory()[1] < path.stat().st_size // 2
    finally:
        tracemalloc.stop()


def test_large_unrelated_management_record_is_not_materialized(tmp_path):
    path = tmp_path / "S10.json"
    with path.open("wb") as out:
        out.write('{"値の記録":[{"値":{"large":['.encode())
        sample = json.dumps("x" * 48000).encode()
        for i in range(200):
            if i:
                out.write(b",")
            out.write(sample)
        out.write(']},"番号":"unrelated"},{"番号":"member","値":{"幅_mm":20}}]}'.encode())
    tracemalloc.start()
    try:
        items = list(stage_fields(path, {"値の記録"}, set(), needed_records={"member"}))
        assert items == [("値の記録", {"番号": "member", "値": {"幅_mm": 20}})]
        assert tracemalloc.get_traced_memory()[1] < path.stat().st_size // 2
    finally:
        tracemalloc.stop()
