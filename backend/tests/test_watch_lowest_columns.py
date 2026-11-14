"""見張り「最下階の柱・基礎柱」の問いと、答えを柱ごとの答えに直す所（純関数・DB を使わない・2026-11-14）。

問いは「階 × 種類」ごとに 1 つ。答えで数量が変わる種類（天端が 2 通り・基礎の天端が上・基礎が入力に無い）だけが
柱ごとの答えになる。古い答え（指紋が違う）は当てない。数は試験 test_lowest_column.py の形と同じ。
"""
from src.services.lowest_column import (
    CHOICE_FAR,
    CHOICE_LOWEST,
    CHOICE_NO_FOUNDATION_COLUMN,
    LOWEST_COLUMN_STANDARD,
    PlacementMember,
    decide_columns,
)
from src.services.watches.lowest_columns import (
    QUANTITY_KINDS,
    answered_choices,
    group_columns,
    lowest_column_check,
    lowest_column_suspicions,
)


def box(kind, name, x0, x1, y0, y1, z0, z1, floor="1F", elevation=0.0, **extra):
    return PlacementMember(id=name, type=kind, name=name, floor_name=floor, floor_elevation=elevation,
                           x0=x0, x1=x1, y0=y0, y1=y1, z0=z0, z1=z1, **extra)


def column(name, x=0.0, z0=0.0):
    return box("COL", name, x - 0.5, x + 0.5, -0.5, 0.5, z0, 4.0)


def ring(top, cx=0.0, tops=None, prefix="FG"):
    tops = tops or {}
    spans = {"E": (0.5, 3.5, -0.25, 0.25), "W": (-3.5, -0.5, -0.25, 0.25), "N": (-0.25, 0.25, 0.5, 3.5),
             "S": (-0.25, 0.25, -3.5, -0.5)}
    return [box("FGB", f"{prefix}{cx}-{k}", x0 + cx, x1 + cx, y0, y1, tops.get(k, top) - 1.5, tops.get(k, top))
            for k, (x0, x1, y0, y1) in spans.items()]


def _members():
    # C1: 天端が 2 通り（東 -0.65）・基礎が無い／C2: 基礎梁 -0.4・基礎が無い／C3: 何も接しない
    return ([column("C1"), column("C2", x=10.0), column("C3", x=20.0)]
            + ring(-0.4, tops={"E": -0.65}) + ring(-0.4, cx=10.0))


def test_groups_by_floor_and_kind_with_stable_keys():
    members = _members()
    groups = group_columns(decide_columns(members, LOWEST_COLUMN_STANDARD), members)
    assert set(groups) == {"lowest_column:mixed_tops:1F", "lowest_column:no_foundation:1F", "lowest_column:peers:1F"}
    assert [c.id for c, _d, _q in groups["lowest_column:no_foundation:1F"]["items"]] == ["C1", "C2"]
    found = {s.key: s for s in lowest_column_suspicions(groups)}
    mixed = found["lowest_column:mixed_tops:1F"]
    assert "2 通り以上の柱 1 本（1F）" in mixed.title and mixed.recommended == "highest"
    assert {o.value for o in mixed.options} == {"highest", "lowest", "floor"}
    no_foundation = found["lowest_column:no_foundation:1F"]
    # C1 は東の基礎梁（天端 -0.65・下端 -2.15）が一番深い: 1.75m × 4 = 7.00㎡、C2 は 1.5m × 4 = 6.00㎡
    assert no_foundation.over_high_m2 == 13.0 and no_foundation.recommended == "keep"
    peers = found["lowest_column:peers:1F"]
    assert (peers.low_m2, peers.high_m2) == (1.6, 1.6)   # 同じ階の C2 の延びた 0.4m × 周長 4.0
    check = lowest_column_check(groups, 3)
    assert check["result"] == "suspect" and "3 本のうち 4 本を 3 件の問いで聞く" in check["detail"]
    assert set(QUANTITY_KINDS) == {"mixed_tops", "foundation_above", "no_foundation", "far_foundation"}


def test_answers_become_column_choices_only_when_the_fingerprint_matches():
    members = _members()
    groups = group_columns(decide_columns(members, LOWEST_COLUMN_STANDARD), members)
    mixed, no_foundation = groups["lowest_column:mixed_tops:1F"], groups["lowest_column:no_foundation:1F"]
    settings = {"watch_answers": {
        "lowest_column:mixed_tops:1F": {"answer": "lowest", "fingerprint": mixed["fingerprint"]},
        "lowest_column:no_foundation:1F": {"answer": "no_foundation_column", "fingerprint": no_foundation["fingerprint"]},
        "lowest_column:peers:1F": {"answer": "keep", "fingerprint": groups["lowest_column:peers:1F"]["fingerprint"]},
    }}
    choices = answered_choices(groups, settings)
    # C1 は 2 つの問いに入る（天端が 2 通りで基礎も無い）ので両方の答えを持つ。数量を変えない答え（keep）は柱の答えにしない
    assert choices == {"C1": {CHOICE_LOWEST, CHOICE_NO_FOUNDATION_COLUMN}, "C2": {CHOICE_NO_FOUNDATION_COLUMN}}
    decided = decide_columns(members, LOWEST_COLUMN_STANDARD, choices)
    assert (decided["C1"].bottom, decided["C1"].foundation_column) == (-0.65, None)
    assert (decided["C2"].bottom, decided["C2"].foundation_column) == (-0.4, None)
    stale = {"watch_answers": {"lowest_column:mixed_tops:1F": {"answer": "lowest", "fingerprint": "old"}}}
    assert answered_choices(groups, stale) == {}


def test_mixed_tops_question_shows_what_answering_changes():
    """天端が 2 通りの問いは、答えると何㎡ 変わるかを出す。基準どおりの設定（基礎柱が基礎梁の下端 -2.15 まで）では
    一番低い天端と答えても合計は変わらず（見込み 0㎡）、延ばさないと −2.15m × 周長 4.0。基礎柱を数えない設定では
    一番低い天端まで +0.25m × 4.0。どちらも、答えると数量が変わり要再計算になることを問いの中で言う"""
    members = _members()
    found = {s.key: s for s in lowest_column_suspicions(group_columns(decide_columns(members, LOWEST_COLUMN_STANDARD),
                                                                         members))}
    mixed = found["lowest_column:mixed_tops:1F"]
    assert (mixed.low_m2, mixed.high_m2) == (0.0, 0.0)
    assert "型枠の合計は変わりません" in mixed.evidence and "−8.6㎡" in mixed.evidence
    assert "最下階の柱（一番下の階の柱）" in mixed.evidence and "要再計算" in mixed.evidence
    beam_top = {s.key: s for s in lowest_column_suspicions(group_columns(decide_columns(members, "beam_top"), members))}
    mixed = beam_top["lowest_column:mixed_tops:1F"]
    assert (mixed.low_m2, mixed.high_m2) == (0.0, 1.0)
    assert "+1.0㎡" in mixed.evidence and "−1.6㎡" in mixed.evidence


def test_far_foundation_question_names_floors_and_has_no_recommendation():
    """一部だけの地下: 間に柱のある階（B1）が挟まる基礎梁は「下に離れた基礎」の問い。挟まる階・延ばす長さ・量を出し、
    推奨は付けない（「推奨で進めた」で延びたように見せない）。答え extend は柱ごとの答え far_foundation になり、延ばす"""
    basement = box("COL", "CB", 29.5, 30.5, -0.5, 0.5, -4.0, 0.0, floor="B1", elevation=-4.0)
    members = [column("C1"), basement] + ring(-4.4)
    groups = group_columns(decide_columns(members, LOWEST_COLUMN_STANDARD), members)
    found = {s.key: s for s in lowest_column_suspicions(groups)}
    far = found["lowest_column:far_foundation:1F"]
    assert far.recommended is None and "（B1）" in far.evidence and "推奨は付けません" in far.evidence
    assert "挟まる階 B1・延ばす長さ 4.4m（柱の高さ 4.0m）・延ばすと +17.6㎡・+4.4m³" in far.details[0]
    assert (far.low_m2, far.high_m2) == (0.0, 17.6)
    assert {o.value for o in far.options} == {"keep", "extend", "add_members"}
    settings = {"watch_answers": {"lowest_column:far_foundation:1F": {
        "answer": "extend", "fingerprint": groups["lowest_column:far_foundation:1F"]["fingerprint"]}}}
    choices = answered_choices(groups, settings)
    assert choices == {"C1": {CHOICE_FAR}}
    assert decide_columns(members, LOWEST_COLUMN_STANDARD, choices)["C1"].bottom == -4.4
