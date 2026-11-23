"""見張り「梁のせいの和の書き方」（2026-11-23 第 96 回・決定 16・反省の台帳 43・描き方の知識 50）。合成の部材で確かめる。

基礎梁の符号の脇に「FG12 -50(-200) 150+600」とせいを和で書く図面で、取込の AI がせいを後ろの数 600 で読み、
和 750 の分の側面が黙って落ちた（初めての図面の照合用の案件）。守りたいこと:
- 読みの文字（符号の文字・寸法の候補・せいの読み）に「a+b」があり、部材のせいが b の梁を、階ごとに量つきで聞く
  （下限は片面・上限は両面 × 長さ × a）。推奨は「和がせい」。答え「和がせい」は片付けない（部材を直すと消える）
- せいが a+b の梁（AI が和にした・人が直した）・せいが a でも b でもない梁・梁でない部材（基礎の幅の「800+800」）は聞かない
- 「X5+4000」のように前が文字の数や、「1,600(800+800)」の幅の内訳で誤って気づかない
- 天端と括弧の高さの差が上の数と違う符号（-80(-200) で 150）は、本文で断面の確かめを頼む
- 長さの無い梁は量に入れず、本数を本文に出す
顧客の図面は使わない（実の図面での確かめは docs/verification の記録）。
"""
from src.services.watches.beam_depth_sums import KIND, beam_depth_sums, depth_sum

FLOORS = [{"id": "f1", "name": "1F", "elevation": 0.0}]


def beam(mid, height, text, *, kind="FGB", width=0.4, depth=8.5, name="FG12", candidates=None, field_readings=None):
    reading = {"source_text": text}
    if candidates is not None:
        reading["candidates"] = candidates
    if field_readings is not None:
        reading["plan_field_readings"] = field_readings
    return {"id": mid, "floor_id": "f1", "type": kind, "name": name, "width": width, "depth": depth,
            "height": height, "beam_reading": reading}


def test_a_beam_read_with_the_back_number_is_asked_with_an_amount():
    members = [beam("b1", 0.6, "FG12 -50(-200) 150+600 400"),
               beam("b2", 0.6, None, width=10.0, depth=0.4, candidates=[{"source_text": "400 / 150+ 600 / -50(-200)"}]),
               beam("b3", 0.67, "FG12A", name="FG12A", field_readings=[{"field": "depth", "source_text": "150+670"}])]
    found, checks = beam_depth_sums(members, FLOORS)
    assert [row.key for row in found] == [f"{KIND}:f1"]
    row = found[0]
    assert row.handling == "ask" and row.recommended == "sum" and row.convention == 50
    # 長さ 8.5・10.0・8.5 × 上の数 0.15 = 4.05（片面）〜 8.1（両面）
    assert row.low_m2 == 4.05 and row.high_m2 == 8.1
    assert {o.value: o.resolves for o in row.options} == {"sum": False, "as_read": True}
    assert "3 本" in row.title and "1F" in row.title
    assert any("FG12 150+600 を 600 で読んだ 2 本" == d for d in row.details)
    assert "天端と括弧の高さの差" not in row.evidence
    assert [c["result"] for c in checks] == ["suspect"]


def test_beams_already_summed_or_other_numbers_are_not_asked():
    members = [beam("b1", 0.75, "FG12 -50(-200) 150+600 400"),          # 和で読んだ
               beam("b2", 0.9, "FG1 150+600"),                           # どちらの数でもない
               beam("b3", 0.6, "G1 X5+4000 600"),                        # 前が文字の数（通り芯からの離れ）
               beam("f1", 0.45, "F2 -900 450 / 1,600(800+800)", kind="FND", name="F2"),  # 梁でない
               beam("b4", 0.8, "FG2 1,600(800+800)", name="FG2")]        # 前がカンマの数（幅の内訳）
    assert all(depth_sum(m) is None for m in members)
    found, checks = beam_depth_sums(members, FLOORS)
    assert found == [] and [c["result"] for c in checks] == ["ok"]
    assert "4 本" in checks[0]["detail"]        # 読みの文字のある梁（基礎は数えない）


def test_a_top_that_differs_from_the_upper_number_asks_to_check_the_section():
    members = [beam("b1", 0.6, "FG1 -80(-200) 150+600 400", name="FG1")]
    row = beam_depth_sums(members, FLOORS)[0][0]
    assert "天端と括弧の高さの差が上の数と違う符号があります（FG1 -80(-200) 1 本）" in row.evidence
    assert depth_sum(members[0]) == {"a": 150, "b": 600, "levels": (-80, -200)}


def test_a_beam_without_length_is_counted_apart_from_the_amount():
    members = [beam("b1", 0.6, "FG12B -50(-200) 150+600", name="FG12B", depth=0.0),
               beam("b2", 0.6, "FG12 -50(-200) 150+600", depth=8.0)]
    row = beam_depth_sums(members, FLOORS)[0][0]
    assert row.low_m2 == 1.2 and row.high_m2 == 2.4
    assert "長さの無い梁 1 本" in row.evidence


def test_the_fingerprint_changes_when_a_beam_is_fixed_and_the_question_goes_away():
    members = [beam("b1", 0.6, "FG12 150+600"), beam("b2", 0.6, "FG12 150+600")]
    first = beam_depth_sums(members, FLOORS)[0][0]
    members[1]["height"] = 0.75
    second = beam_depth_sums(members, FLOORS)[0][0]
    assert first.fingerprint != second.fingerprint and "1 本" in second.title
    members[0]["height"] = 0.75
    assert beam_depth_sums(members, FLOORS)[0] == []
