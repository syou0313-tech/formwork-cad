"""吹抜を覆う床板の見張り（2026-11-22・優先表 C5）。顧客の図面を使わない合成の建物で確かめる。

岐阜の 3 階で、AI が読んだ床板 1 枚（25.2m × 23.0m・型枠 536㎡）が 3〜4 階の吹抜を覆っていた（伏図に「吹抜」の文字と
対角線の×）。人の答えを入れた岐阜の合計が元請より少ないので、この数えすぎは合計に隠れていた。守りたいこと:
- 伏図の「吹抜」の文字が床板の内側にある階を、数えすぎの側の量（床板の平面の面積）を付けて聞く。推奨は付けない
- 床板の縁の近くの文字（隣の吹抜を指す書き方）・床板の無い所の文字・ほかの手がかり（階段など）では聞かない
- 頁を合わせられない頁の「吹抜」は、確かめた項目に「位置を取れない」と残す（黙って ok にしない）
- 「直す」は片付けない（床板が文字を覆わなくなるまで残る）。床板の形・数量の列は変えない
"""
from src.services.watches.floor_coverage import boxes_from
from src.services.watches.void_slabs import KIND, void_slabs
from test_watch_floor_fill import FLOORS, SPAN, upper, upper_records


def run(members, recs):
    return void_slabs(members, FLOORS, boxes_from(members, FLOORS), recs)


def big_slab(members):
    """2 階の床板 3 枚を、3 区画を 1 枚で覆う床板に置き換える（読取が区画を広げた形）"""
    out = [m for m in members if not (m["floor_id"] == "2F" and m["type"] == "SLB")]
    out.append(dict(id="S-2F-big", floor_id="2F", type="SLB", name="S15A", width=3 * SPAN, depth=SPAN, height=0.15,
                    pos_x=1.5 * SPAN, pos_y=0.5 * SPAN, pos_z=-0.085))
    return out


def test_slab_covering_a_void_word_is_asked_with_the_overcount_side():
    found, checks = run(big_slab(upper(nx=3, missing=())), upper_records(cue=("void", 9.0, 3.0)))
    assert [row.key for row in found] == [f"{KIND}:2F"]
    row = found[0]
    assert row.handling == "ask" and row.recommended is None
    assert row.low_m2 is None and row.high_m2 is None            # 不足の側は持たない
    assert row.over_low_m2 == 0.0 and row.over_high_m2 == round(3 * SPAN * SPAN, 1)
    assert "S15A" in row.details[0] and "吹抜" in row.evidence
    options = {o.value: o.resolves for o in row.options}
    assert options == {"fix_shape": False, "as_is": True}
    assert any(c["watch"] == KIND and c["result"] == "suspect" and c["target"].startswith("2F") for c in checks)


def test_slabs_beside_the_void_word_and_other_cues_are_not_asked():
    # 真ん中の区画の床板が無く、その中に「吹抜」（正しい形）→ 聞かない・確かめた項目は ok
    found, checks = run(upper(nx=3, missing=((1, 0),)), upper_records(cue=("void", 9.0, 3.0)))
    assert found == []
    assert any(c["watch"] == KIND and c["result"] == "ok" for c in checks)
    # 床板の縁の上の文字（隣の吹抜を指す）は数えない
    found, _ = run(big_slab(upper(nx=3, missing=())), upper_records(cue=("void", 9.0, 0.1)))
    assert found == []
    # 階段の文字は、この見張りでは聞かない（床の候補の見張りの手がかり）
    found, checks = run(big_slab(upper(nx=3, missing=())), upper_records(cue=("stairs", 9.0, 3.0)))
    assert found == [] and not [c for c in checks if c["watch"] == KIND]


def test_void_word_on_a_page_that_cannot_be_placed_is_reported_not_passed():
    # 頁を合わせる梁の文字が足りない（2 間）→ 位置を取れない。黙って ok にしない
    found, checks = run(big_slab(upper(nx=2, missing=())), upper_records(cue=("void", 6.0, 3.0)))
    assert found == []
    row = next(c for c in checks if c["watch"] == KIND)
    assert row["result"] == "skipped" and "位置を取れない" in row["detail"]


def test_fingerprint_changes_when_the_slab_is_reshaped():
    first, _ = run(big_slab(upper(nx=3, missing=())), upper_records(cue=("void", 9.0, 3.0)))
    members = big_slab(upper(nx=3, missing=()))
    for m in members:
        if m["id"] == "S-2F-big":
            m.update(width=2.5 * SPAN, pos_x=1.25 * SPAN)     # 縮めたがまだ文字を覆う
    second, _ = run(members, upper_records(cue=("void", 9.0, 3.0)))
    assert second and second[0].fingerprint != first[0].fingerprint

