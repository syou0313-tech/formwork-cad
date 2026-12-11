"""JWW を読む時に補正・許容したことを、取込の警告として人へ届ける（2026-12-11 点検の指摘）。

ブロック定義の時刻を直して読んだ図面や、画層名の文字化けを許した図面は、
元の図面と見比べて確かめる対象になる。前処理の meta に入れるだけでは誰の目にも届かない。
"""
from src.services.import_pipeline_service import _jww_read_adjusted_warning


def test_no_warning_when_nothing_was_adjusted():
    assert _jww_read_adjusted_warning({"source": "jww", "block_time_corrections": 0}) is None
    assert _jww_read_adjusted_warning({"source": "pdf", "block_time_corrections": 3}) is None
    assert _jww_read_adjusted_warning({}) is None
    assert _jww_read_adjusted_warning(None) is None


def test_block_time_corrections_become_a_review_warning():
    warning = _jww_read_adjusted_warning({"source": "jww", "block_time_corrections": 47})

    assert warning["code"] == "W_JWW_READ_ADJUSTED"
    assert warning["severity"] == "review"
    assert "47" in warning["message"]
    assert warning["detail"] == {"block_time_corrections": 47, "tolerated_decode_fields": []}


def test_tolerated_layer_names_become_a_review_warning():
    fields = ["header.layer_groups[0].name", "header.layer_groups[1].layers[2].name"]

    warning = _jww_read_adjusted_warning({"source": "jww", "tolerated_decode_fields": fields})

    assert warning["code"] == "W_JWW_READ_ADJUSTED"
    assert "2" in warning["message"]
    assert warning["detail"]["tolerated_decode_fields"] == fields


def test_unexpected_meta_values_do_not_break_the_import():
    warning = _jww_read_adjusted_warning(
        {"source": "jww", "block_time_corrections": "x", "tolerated_decode_fields": "y"})

    assert warning is None
