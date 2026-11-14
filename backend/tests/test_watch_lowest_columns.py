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
    # 見込みが 0 の問いは「約 0〜0㎡」でなく文（2026-11-14 壁打ち）。選択肢に効き目（量は柱の分）
    assert mixed.amount_note == "どの天端を選んでも型枠の合計は変わりません（階の床からにすると柱 −8.6㎡）"
    labels = {o.value: o.label for o in mixed.options}
    assert labels["lowest"] == "一番低い天端まで延ばす（合計は同じ）"
    assert labels["floor"] == "延ばさない・階の床から（柱 −8.6㎡）"
    assert mixed.changes_quantities
    beam_top = {s.key: s for s in lowest_column_suspicions(group_columns(decide_columns(members, "beam_top"), members))}
    mixed = beam_top["lowest_column:mixed_tops:1F"]
    assert (mixed.low_m2, mixed.high_m2) == (0.0, 1.0)
    assert "+1.0㎡" in mixed.evidence and "−1.6㎡" in mixed.evidence
    # 見込みがある時は文でなく数（約 0〜1㎡）。一番低い天端の選択肢に柱の増える分
    assert mixed.amount_note is None
    assert {o.value: o.label for o in mixed.options}["lowest"] == "一番低い天端まで延ばす（柱 +1.0㎡）"


def test_question_body_is_three_lines_with_terms_explained_once_and_the_standard_at_the_end():
    """問いの本文は 3 行（何が起きているか／今どう数えているか・量／答えると何が起きるか）で、最後に基準の条文。
    言葉の説明（「最下階の柱（一番下の階の柱）」「基礎柱（基礎梁の高さの中の柱）」）は 1 つの問いの中で 1 回だけ。
    選択肢の量は柱の分なので、合計の変わりはこれ以下と問いの中で言う（基礎梁の柱に当たる面が逆に増減する）"""
    basement = box("COL", "CB", 29.5, 30.5, -0.5, 0.5, -4.0, 0.0, floor="B1", elevation=-4.0)
    above = column("CA", x=40.0, z0=-0.6)   # 基礎梁の天端 -0.4 より下から立つ柱（基礎の天端が柱の下端より上）
    members = (_members() + [column("CF", x=60.0), basement, above] + ring(-4.4, cx=60.0, prefix="FF")
               + ring(-0.4, cx=40.0, prefix="FA"))
    found = {s.key: s for s in lowest_column_suspicions(group_columns(decide_columns(members, LOWEST_COLUMN_STANDARD),
                                                                         members))}
    assert {"lowest_column:mixed_tops:1F", "lowest_column:no_foundation:1F", "lowest_column:foundation_above:1F",
            "lowest_column:far_foundation:1F", "lowest_column:peers:1F"} <= set(found)
    for suspicion in found.values():
        lines = suspicion.evidence.split("\n")
        assert len(lines) == 3, suspicion.key
        assert lines[-1].endswith("（基準 第4編第1章第2節(2)）"), suspicion.key
        for term in ("最下階の柱（一番下の階の柱）", "基礎柱（基礎梁の高さの中の柱）"):
            assert suspicion.evidence.count(term) <= 1, (suspicion.key, term)
        assert "0〜0" not in suspicion.evidence
    for key in ("mixed_tops", "foundation_above", "no_foundation", "far_foundation"):
        suspicion = found[f"lowest_column:{key}:1F"]
        assert suspicion.changes_quantities and "要再計算" in suspicion.evidence
        assert "合計の変わりはこれ以下" in suspicion.evidence, key
    assert not found["lowest_column:peers:1F"].changes_quantities
    assert "この問いへの答えは数量を変えません" in found["lowest_column:peers:1F"].evidence
    no_foundation = found["lowest_column:no_foundation:1F"]
    # 基礎柱の量: C1 1.75m・C2 1.5m × 周長 4.0 = 13.0㎡・3.25m³（基礎の天端が上の CA は基礎柱を作らない）
    labels = {o.value: o.label for o in no_foundation.options}
    assert labels == {"keep": "基礎は無い（今のまま・基礎梁の下端まで数える）",
                      "add_footing": "基礎がある（独立基礎の部材を足す → 基礎柱は基礎の上面までになります）",
                      "no_foundation_column": "基礎柱は数えない（柱 −13.0㎡・−3.25m³）"}
    assert "基礎柱（基礎梁の高さの中の柱）は、基準では独立基礎の上面から基礎梁の上面まで" in no_foundation.evidence
    assert "（基礎柱 計 13.0㎡・3.25m³）" in no_foundation.evidence
    above_q = found["lowest_column:foundation_above:1F"]
    # 短くすると、柱の下端 -0.6 から基礎梁の天端 -0.4 までの 0.2m × 周長 4.0 = 0.8㎡ が柱から外れる（数えすぎの側の量）
    assert {o.value: o.label for o in above_q.options}["shorten"] == "基礎梁の上面まで短くする（柱 −0.8㎡）"
    assert (above_q.over_low_m2, above_q.over_high_m2) == (0.0, 0.8)
    assert "短くすると外れる分 柱 計 0.8㎡・0.20m³" in above_q.evidence
    assert "・基礎の天端 -0.400m（短くすると 柱 −0.8㎡）" in above_q.details[0]
    far = found["lowest_column:far_foundation:1F"]
    assert {o.value: o.label for o in far.options}["extend"] == "下の基礎まで延ばす（間の階に柱が無い所・柱 +17.6㎡）"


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


def test_reason_text_has_one_line_per_zone_with_its_concrete():
    """計算詳細の根拠の文: 1 行目は決めの理由、その下に区分（最下階の柱の延びた分・基礎柱）ごとの行を高さとコンクリートつきで
    （2026-11-14 壁打ち: 区分ごとの行に分ける）。基礎柱の行は「〜なので、〜まで」と理由と行き先を 1 文で言う"""
    from src.services.lowest_column import ColumnDecision, FoundationColumn
    from src.services.lowest_column_records import reason_text

    foundation = FoundationColumn(-0.4, -2.15, "no_foundation", "基礎が入力に無い（柱に接する基礎梁の一番低い下端まで）", None)
    decision = ColumnDecision("C1", "lowest", "mixed", 0.0, -0.4, "基礎梁上面から（基準 第4編第1章第2節(2)）", None, foundation)
    assert reason_text(decision, {"lowest_column_extension": 0.4, "foundation_column": 1.75}).split("\n") == [
        "基礎梁上面から（基準 第4編第1章第2節(2)）",
        "最下階の柱: 下端 +0.000m → -0.400m（0.400m 延ばした・コンクリート 0.400m³）",
        "基礎柱: -0.400m → -2.150m（1.750m・基礎が入力に無いので、柱に接する基礎梁の一番低い下端まで・コンクリート 1.750m³）",
    ]
    footing = FoundationColumn(-0.4, -1.2, "footing", "独立基礎の上面から基礎梁上面まで（基準の基礎柱）", None)
    on_beam = ColumnDecision("C2", "lowest", "same", -0.4, -0.4, "もう基礎の上に立つ（基礎梁上面が下端と同じ）", None, footing)
    # 延ばしていない柱は最下階の柱の行を出さない。体積が分からなければコンクリートを書かない（0 と書かない）
    assert reason_text(on_beam).split("\n") == [
        "もう基礎の上に立つ（基礎梁上面が下端と同じ）",
        "基礎柱: -0.400m → -1.200m（0.800m・独立基礎があるので、独立基礎の上面まで）",
    ]


def test_a_tiny_lowest_top_increase_is_a_sentence_not_zero_and_the_quantity_flag_follows_the_answer_rule():
    """天端の差がわずか（3mm）で基礎柱を数えない設定: 一番低い天端までの増えは 0.01㎡。見出しは「不足は無し」でなく文、
    本文と選択肢も「+0.0㎡」にしない（2026-11-14 レビュー）。答えると数量が変わる印は答えの入口と同じ決まりから付く"""
    from src.api.watch import _changes_column_quantities
    from src.services.watches.lowest_columns import answer_changes_quantities

    members = [column("C1")] + ring(-0.4, tops={"E": -0.403})
    found = {s.key: s for s in lowest_column_suspicions(group_columns(decide_columns(members, "beam_top"), members))}
    mixed = found["lowest_column:mixed_tops:1F"]
    assert mixed.high_m2 == 0.01
    assert mixed.amount_note == "一番低い天端まで延ばすと柱 +0.01㎡（階の床からにすると柱 −1.6㎡）"
    assert {o.value: o.label for o in mixed.options}["lowest"] == "一番低い天端まで延ばす（柱 +0.01㎡）"
    assert "+0.0㎡" not in mixed.evidence and "+0.01㎡" in mixed.evidence
    for key in ("lowest_column:mixed_tops:1F", "lowest_column:foundation_above:2F", "lowest_column:no_foundation:B1",
                "lowest_column:far_foundation:1F", "lowest_column:peers:1F", "lowest_column:base_candidate:1F",
                "lowest_column:beam_below:1F", "floor_coverage:0.000"):
        assert answer_changes_quantities(key) == _changes_column_quantities(key)
        assert answer_changes_quantities(key) == (key.split(":")[1] in QUANTITY_KINDS if key.startswith("lowest_column:")
                                                  else False)
    assert mixed.changes_quantities


def test_reason_text_that_would_pass_the_column_limit_is_cut_between_lines():
    """根拠の文の列は 500 字。超える時は行の途中で切らず、入る行までにして省いた事を書く（2026-11-14 レビュー）"""
    from src.services.lowest_column_records import _fit

    lines = ["理由の行" * 10, "最下階の柱: " + "あ" * 200, "基礎柱: " + "い" * 300]
    fitted = _fit("\n".join(lines))
    assert len(fitted) <= 500 and fitted.split("\n")[:2] == lines[:2]
    assert fitted.endswith("（以下は根拠の行の input_values）")
    assert _fit("短い\n2 行") == "短い\n2 行"


def test_columns_with_zero_height_are_not_said_to_be_counted_now():
    """高さ 0 の柱（未計算の候補）は立体を作らないので、今はどこにも数えていない。問いは出すが、「今は…数えています」の量と
    選択肢の量に入れず、そう書く（2026-11-14: 写しの 3e5a24a9 で、数えていない柱を「基礎柱 計 11.1㎡ 数えています」と書いていた）"""
    from src.services.watches.lowest_columns import IDLE_NOTE

    zero = box("COL", "CZ", 49.5, 50.5, -0.5, 0.5, 0.0, 0.0)   # 高さ 0（load_placement は上端を下端にそろえる）
    members = [zero, column("C2", x=10.0)] + ring(-0.4, cx=50.0, tops={"E": -0.65}, prefix="FZ") + ring(-0.4, cx=10.0)
    found = {s.key: s for s in lowest_column_suspicions(group_columns(decide_columns(members, LOWEST_COLUMN_STANDARD),
                                                                         members))}
    # 天端が 2 通りは CZ だけ（全部が高さ 0）: 量は 0、見出しは文、2 行目は「今はどこにも数えていません」、選択肢に量を付けない
    mixed = found["lowest_column:mixed_tops:1F"]
    assert mixed.high_m2 == 0.0 and mixed.amount_note == IDLE_NOTE
    second = mixed.evidence.split("\n")[1]
    assert second == "柱の高さが 0（未計算の候補）なので、今はどこにも数えていません。高さを入れると、一番高い天端まで延ばして数えます（既定）。"
    assert {o.value: o.label for o in mixed.options} == {
        "highest": "一番高い天端まで（既定・基準の文に一番近い）", "lowest": "一番低い天端まで延ばす", "floor": "延ばさない・階の床から"}
    assert "柱 −" not in mixed.evidence and mixed.details[0].endswith("（高さ 0・未計算の候補）")
    # 基礎が入力に無い柱は C2（高さあり 1.5m × 4.0）と CZ（高さ 0）: 量は C2 の分だけで、CZ は数えていないと書く
    no_foundation = found["lowest_column:no_foundation:1F"]
    assert "（基礎柱 計 6.0㎡・1.50m³）" in no_foundation.evidence
    assert "うち高さが 0 の柱 1 本（未計算の候補）は、今はどこにも数えていません" in no_foundation.evidence
    assert {o.value: o.label for o in no_foundation.options}["no_foundation_column"] == "基礎柱は数えない（柱 −6.0㎡・−1.50m³）"
    assert (no_foundation.over_high_m2, no_foundation.amount_note) == (6.0, None)
    assert len(no_foundation.evidence.split("\n")) == 3
