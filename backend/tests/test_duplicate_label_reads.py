"""同じ範囲を同じ符号の別の文字から読んだ部材を 1 つにまとめる（2026-11-29 第 167 回・判断表 ER-SLB-07）。

1 つの梁の区画に同じ床板の符号が何か所も書かれ、AI が文字ごとに同じ範囲を答えると、同じ床板が文字の数だけできる。
今までは根拠（文字の位置）が違うだけで「寸法の異なる候補」として食い違いの印が付き、階の全部の計算が止まった
（岐阜の写しの RF で S15 が 5 枚・398 部材）。床板は梁等の内法の範囲で 1 枚に拾う（基準 第4編第1章第2節(4)）ので、
範囲・寸法・読んだ値が同じで、どの文字もその範囲の中にある時だけ 1 つにし、ほかの文字は根拠に残す（黙って捨てない）。
外部 AI は呼ばない。
"""
from copy import deepcopy

from src.services.extraction_validation_service import ExtractionValidationService

BOX = [0.411, 0.248, 0.461, 0.289]


def _slab(x, y, **changes):
    member = {
        "type": "SLB", "name": "S15", "width": 8.404, "depth": 4.875, "height": 0.15,
        "relative_x": 4.2, "relative_y": 2.4, "pos_z": -0.075, "confidence": 0.6,
        "bbox_2d": list(BOX),
        "input_evidence": {"source_text": "S15", "unresolved_fields": ["level.assumed"], "placement": {},
                           "label": {"text": "S15", "x": x, "y": y},
                           "level": {"datum": "floor", "reference": "top", "value_m": 0.0}},
    }
    for key, value in changes.items():
        if key == "evidence":
            member["input_evidence"].update(value)
        else:
            member[key] = value
    return member


def _gate(*members):
    return ExtractionValidationService.validate(
        {"members": [deepcopy(m) for m in members], "building_dimensions": {"width": 20, "depth": 20}},
        [0.0, 20.0], [0.0, 20.0])


def _conflicted(result):
    return [m for m in result.members_data
            if "member.duplicate_conflict" in (m.get("input_evidence") or {}).get("unresolved_fields", [])]


def test_same_range_read_from_several_labels_becomes_one_member():
    result = _gate(_slab(0.42174, 0.26672), _slab(0.44531, 0.25888), _slab(0.43423, 0.26672))
    assert len(result.members_data) == 1
    kept = result.members_data[0]
    assert not _conflicted(result)
    assert not any(f.code == "W_DUP_MEMBER_CONFLICT" for f in result.findings)
    assert any(f.code == "W_DUP_MEMBER" for f in result.findings)
    # ほかの文字は捨てずに根拠へ残す（同じ範囲の中の文字の位置）
    assert kept["input_evidence"]["label"] == {"text": "S15", "x": 0.42174, "y": 0.26672}
    assert kept["input_evidence"]["duplicate_labels"] == [
        {"text": "S15", "x": 0.44531, "y": 0.25888}, {"text": "S15", "x": 0.43423, "y": 0.26672}]


def test_label_outside_the_range_stays_a_conflict():
    # 文字が範囲の外にある（AI が別の床板の文字に同じ範囲を答えた恐れ）→ まとめずに食い違いのまま
    result = _gate(_slab(0.42174, 0.26672), _slab(0.52, 0.26672))
    assert len(result.members_data) == 2
    assert len(_conflicted(result)) == 2


def test_different_read_values_stay_a_conflict():
    # 範囲と文字は同じでも、読んだ値（高さの基準）が違えば食い違い
    result = _gate(_slab(0.42174, 0.26672),
                   _slab(0.44531, 0.25888, evidence={"level": {"datum": "floor", "reference": "center",
                                                               "value_m": 0.0}}))
    assert len(result.members_data) == 2
    assert len(_conflicted(result)) == 2


def test_different_dimension_stays_a_conflict():
    result = _gate(_slab(0.42174, 0.26672), _slab(0.44531, 0.25888, height=0.2))
    assert len(result.members_data) == 2
    assert len(_conflicted(result)) == 2


def test_different_range_stays_a_conflict():
    result = _gate(_slab(0.42174, 0.26672), _slab(0.44531, 0.25888, bbox_2d=[0.411, 0.248, 0.47, 0.289]))
    assert len(result.members_data) == 2
    assert len(_conflicted(result)) == 2


def test_without_label_or_range_the_old_rule_holds():
    # 文字の位置か範囲の無い読みは、根拠の違いだけでもまとめない（今までどおり）
    a = _slab(0.42174, 0.26672, bbox_2d=None)
    b = _slab(0.44531, 0.25888, bbox_2d=None)
    result = _gate(a, b)
    assert len(result.members_data) == 2
    assert len(_conflicted(result)) == 2
    a = _slab(0.42174, 0.26672)
    b = _slab(0.44531, 0.25888)
    del a["input_evidence"]["label"], b["input_evidence"]["label"]
    b["input_evidence"]["source_text"] = "S15 "
    result = _gate(a, b)
    assert len(result.members_data) == 2


def test_a_third_differing_read_marks_the_merged_member_too():
    # 2 つは同じ読み、3 つ目だけ違う → まとめた 1 つと 3 つ目の 2 つが食い違いとして残る
    result = _gate(_slab(0.42174, 0.26672), _slab(0.44531, 0.25888), _slab(0.43423, 0.26672, height=0.2))
    assert len(result.members_data) == 2
    assert len(_conflicted(result)) == 2


def test_only_slabs_are_merged():
    # 柱・基礎は、近くの同じ符号の 2 本に AI が同じ枠を答えると 1 本が消えるので、まとめずに食い違いのまま確かめる
    a = _slab(0.42174, 0.26672, type="FND", name="F1")
    b = _slab(0.44531, 0.25888, type="FND", name="F1")
    result = _gate(a, b)
    assert len(result.members_data) == 2
    assert len(_conflicted(result)) == 2


def test_the_same_label_read_twice_is_kept_once():
    first, second = _slab(0.42174, 0.26672), _slab(0.44531, 0.25888)
    result = _gate(first, second, deepcopy(second))
    assert len(result.members_data) == 1
    assert result.members_data[0]["input_evidence"]["duplicate_labels"] == [{"text": "S15", "x": 0.44531, "y": 0.25888}]
