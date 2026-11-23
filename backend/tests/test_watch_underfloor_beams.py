"""見張り「最下階の床より下の梁」（2026-11-23・優先表 C5・決定 15 の追記）。顧客の図面を使わない合成の建物で確かめる。

岐阜で、1 階の床を下から受ける小梁 120 本（天端は全部 1FL 以下・型枠 1,061.22㎡）を製品は部材の種類のとおり地上部に数え、
元請は基礎部に入れている見込み（推測。元請の内訳に部材別が無い）。基準に基礎部・地上部の区分の定めは無いので、ソフトは
決めずに量を付けて聞く。守りたいこと:
- 一番低い「大梁・小梁のある階」の床の高さ以下に天端がある、地上部の大梁・小梁だけを数える（基礎梁・柱・床板は数えない。
  上の階の梁・床の高さより上に天端がある梁は数えない。人が基礎部・設備基礎にした梁は数えない）
- 量は採用値の合計を数えすぎの側に出し、不足の側は持たない（区分を移しても合計は変わらない）。推奨は付けない
- 採用値の無い梁は本数で別に出す（0㎡ と書かない）
- 基礎梁だけの階は「最下階」にしない（基礎梁の階が一番低くても、1 階の床の高さで測る）
- 最下階は柱・壁の立つ一番低い階で決める。床下の梁が無い普通の建物で、2 階の梁を床下と取り違えない
"""
from src.services.watches.floor_coverage import boxes_from
from src.services.watches.underfloor_beams import KIND, underfloor_beams

FLOORS = [dict(id="FDN", name="基礎", elevation=-1.5), dict(id="1F", name="1F", elevation=0.0),
          dict(id="2F", name="2F", elevation=4.0)]
TOL = 0.05


def beam(id_, floor, type_="BEM", top=0.0, height=0.7, adopted=10.0, location="ABOVE_GROUND", name="b70"):
    """天端 top（階の床からの m）の梁。pos_z は階の床からの中心の高さ"""
    return dict(id=id_, floor_id=floor, type=type_, name=name, width=0.4, depth=6.0, height=height, pos_x=3.0,
                pos_y=float(len(id_)), pos_z=top - height / 2, adopted=adopted, location_type=location)


def column(id_, floor, location="ABOVE_GROUND"):
    return dict(beam(id_, floor, type_="COL", top=4.0, height=4.0, adopted=40.0, location=location, name="C1"))


def run(members, with_columns=True, with_foundation=True):
    if with_columns:    # 1 階から立つ柱（最下階の床を決める）
        members = members + [column("c-1f", "1F"), column("c-2f", "2F")]
    if with_foundation:  # 基礎梁（基礎部がある建物）
        members = members + [beam("fg-base", "FDN", type_="FGB", top=1.5, location="FOUNDATION", name="FG0")]
    return underfloor_beams(members, FLOORS, boxes_from(members, FLOORS), TOL)


def test_beams_below_the_lowest_floor_are_asked_with_the_amount_on_the_overcount_side():
    members = [
        beam("b1", "1F", top=0.0, adopted=12.5),                       # 1 階の床を受ける小梁（天端 1FL）
        beam("b2", "1F", top=-0.1, adopted=7.5, name="b45"),            # 少し下がった小梁
        beam("g1", "1F", type_="GIR", top=0.03, adopted=20.0, name="G1"),   # 届く幅の中（+30mm）の大梁
        beam("b3", "1F", top=0.2, adopted=99.0),                        # 床の高さより上 → 数えない
        beam("fg", "FDN", type_="FGB", top=0.0, adopted=50.0, name="FG1", location="FOUNDATION"),  # 基礎梁 → 数えない
        beam("b4", "2F", top=0.0, adopted=30.0),                        # 2 階の床の梁 → 数えない
        beam("b5", "1F", top=-0.2, adopted=5.0, location="FOUNDATION"),  # 人が基礎部にした → 数えない
        beam("b6", "1F", top=-0.2, adopted=5.0, location="EQUIPMENT_FOUNDATION"),
        column("c1", "1F"),                                             # 柱 → 数えない
    ]
    found, checks = run(members)
    assert [row.key for row in found] == [f"{KIND}:1F"]
    row = found[0]
    assert row.handling == "ask" and row.recommended is None
    assert row.low_m2 is None and row.high_m2 is None              # 不足の側は持たない（合計は変わらない）
    assert row.over_low_m2 == 0.0 and row.over_high_m2 == 40.0     # 12.5 + 7.5 + 20.0
    assert "3 本" in row.title and "40㎡" in row.title
    assert row.amount_note == "区分の移し替え 約40㎡（合計は変わらない）"
    assert {o.value: o.resolves for o in row.options} == {"foundation": False, "above_ground": True}
    assert row.details[0].startswith("G1 1 本・20㎡")
    assert any(c["watch"] == KIND and c["result"] == "suspect" for c in checks)


def test_beams_without_an_adopted_value_are_counted_apart_and_not_as_zero():
    found, checks = run([beam("b1", "1F", adopted=12.5), beam("b2", "1F", adopted=None)])
    row = found[0]
    assert row.over_high_m2 == 12.5 and "2 本" in row.title
    assert "量の分からない梁 1 本" in row.evidence
    assert "量の分からない 1 本" in next(c for c in checks if c["watch"] == KIND)["detail"]


def test_fingerprint_follows_the_beams_and_not_the_amount():
    a, _ = run([beam("b1", "1F", adopted=12.5)])
    b, _ = run([beam("b1", "1F", adopted=13.0)])        # 再計算で量だけ変わった → 答えは古くならない
    c, _ = run([beam("b1", "1F", top=-0.3, adopted=12.5)])   # 天端が変わった → 古くなる
    assert a[0].fingerprint == b[0].fingerprint != c[0].fingerprint


def test_no_question_when_every_beam_is_above_the_floor_or_already_foundation():
    found, checks = run([beam("b3", "1F", top=0.2), beam("b5", "1F", top=-0.2, location="FOUNDATION")])
    assert found == [] and next(c for c in checks if c["watch"] == KIND)["result"] == "ok"
    found, checks = run([beam("fg", "FDN", type_="FGB", location="FOUNDATION")])
    assert found == [] and next(c for c in checks if c["watch"] == KIND)["result"] == "skipped"


def test_a_building_without_underfloor_beams_does_not_count_the_second_floor_beams():
    """1 階の床下に梁が無い（基礎梁だけ）建物。2 階の梁は大梁・小梁のある一番低い階だが、床下ではない"""
    members = [beam("fg", "FDN", type_="FGB", top=1.5, location="FOUNDATION", name="FG1"),
               beam("g2", "2F", type_="GIR", top=0.0, adopted=30.0, name="G1"),
               beam("b2", "2F", top=0.0, adopted=12.0)]
    found, checks = run(members)
    assert found == [] and next(c for c in checks if c["watch"] == KIND)["result"] == "ok"


def test_columns_on_the_foundation_floor_that_are_foundation_do_not_set_the_lowest_floor():
    """人が基礎部にした柱（基礎柱）だけの階は最下階にしない。柱・壁が無い案件は流さない（推し量らない）"""
    members = [beam("b1", "1F", adopted=12.5), column("fc", "FDN", location="FOUNDATION")]
    found, _ = run(members)
    assert found[0].over_high_m2 == 12.5 and found[0].location["floor_id"] == "1F"
    found, checks = run([beam("b1", "1F", adopted=12.5)], with_columns=False)
    assert found == [] and next(c for c in checks if c["watch"] == KIND)["result"] == "skipped"


def test_a_project_without_any_foundation_member_is_not_asked():
    """基礎梁・基礎が 1 つも無い（1 階の床の大梁が GIR で読まれた等）。比べる基礎部が無いので聞かない"""
    found, checks = run([beam("g1", "1F", type_="GIR", top=0.0, adopted=20.0, name="G1")], with_foundation=False)
    assert found == [] and next(c for c in checks if c["watch"] == KIND)["result"] == "skipped"
