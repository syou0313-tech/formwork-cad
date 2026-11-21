"""床の候補の見張り（2026-11-13・1 階の床の段）。顧客の図面を使わない合成の建物で確かめる。

守りたいこと（壁打ちの決め・08:50 の 5 点・2026-11-13 の判断と条件）:
- 1 階の床が足りない高さで、基礎梁・1 階の梁・柱の芯で閉じた区画に床板の候補を出す（芯から芯）。梁の端が柱の面で
  止まっても、柱を線として足すので区画が閉じる（岐阜の北の縁の 11 区画の取りこぼし）
- 今ある床板（その階）の外形は抜いて作る。ほぼ埋まる区画は作らない。基礎の階の耐圧スラブは 1 階の床板と数えない
- 床の無い所の手がかり（階段・EV・吹抜 など）の近くの区画は、推奨なしの別の質問にする
- 厚さは伏図の注記の既定の符号と符号表から。読めない時は推奨なしで厚さを聞く（既定値を黙って置かない）
- 見張りで作った床板が基礎梁の天端より上に離れる時は、階で 1 つ「基礎梁と床板の間」を聞く。推奨の「つながる」は、
  軸組図・断面の頁の増打ちの文字か、基礎梁と増打ちを結び付ける伏図の文がある時だけ（伏図の決まり文句だけなら
  「注記どおり」）。確かめる頁を名指しする。作った床板は「梁と床板の上下」から外す
- 床の網羅の質問に「吹抜・土間・別途」と答えた高さには候補を出さない
"""
from src.services.watches import thresholds_from
from src.services.watches.floor_coverage import boxes_from, measure_levels
from src.services.watches.floor_fill import WATCH_FILL, floor_fill
from src.services.watches.slab_tops import slab_tops

SPAN = 6.0
FLOORS = [{"id": "基礎", "name": "基礎", "elevation": -0.4}, {"id": "1F", "name": "1F", "elevation": 0.0},
          {"id": "2F", "name": "2F", "elevation": 3.5}, {"id": "RF", "name": "RF", "elevation": 7.0}]
DRAWINGS = [{"id": "d1", "filename": "構造図.pdf"}]
SCHEDULES = [{"symbol": "S15", "member_type": "SLB", "width": 0.15, "height": None, "depth": None, "floor_scope": "共通"}]


def page_of(x, y):
    """平面（m）→ 頁の割合（合成の図の縮尺: 1m ＝ 頁の幅の 1%）"""
    return 0.1 + x / 100.0, 0.9 - y / 100.0


def building(nx=2, ny=1, short_edge=False):
    """柱の格子（1F〜2F・2F〜RF）、2 階の床板と大梁（比べる階）、基礎梁（天端 1FL-400）、1 階の小梁（符号の文字つき・
    基礎梁の上の線）。short_edge は、上の縁の基礎梁に向かう縦の基礎梁が、縁の梁の芯より 0.38m 手前で止まる形"""
    members = []
    for name, z0, z1 in (("1F", 0.0, 3.5), ("2F", 3.5, 7.0)):
        for i in range(nx + 1):
            for j in range(ny + 1):
                members.append(dict(id=f"C-{name}-{i}-{j}", floor_id=name, type="COL", width=0.8, depth=0.8,
                                    height=z1 - z0, pos_x=i * SPAN, pos_y=j * SPAN, pos_z=(z1 - z0) / 2))
    for name in ("2F", "RF"):
        for i in range(nx):
            for j in range(ny):
                members.append(dict(id=f"S-{name}-{i}-{j}", floor_id=name, type="SLB", width=SPAN, depth=SPAN,
                                    height=0.15, pos_x=(i + 0.5) * SPAN, pos_y=(j + 0.5) * SPAN, pos_z=-0.085,
                                    adopted=SPAN * SPAN * 0.8))
        for j in range(ny + 1):
            members.append(dict(id=f"G-{name}-{j}", floor_id=name, type="GIR", width=nx * SPAN, depth=0.4, height=0.7,
                                pos_x=nx * SPAN / 2, pos_y=j * SPAN, pos_z=-0.36))
    for j in range(ny + 1):         # 基礎梁（X 方向）。天端は 1FL-400（基礎の階の床 −0.4 の高さ）
        members.append(dict(id=f"FX-{j}", floor_id="基礎", type="FGB", name="FG1", width=nx * SPAN, depth=0.6,
                            height=2.0, pos_x=nx * SPAN / 2, pos_y=j * SPAN, pos_z=-1.0))
    for i in range(nx + 1):         # 基礎梁（Y 方向）
        y0, y1 = 0.0, ny * SPAN - (0.38 if short_edge else 0.0)
        members.append(dict(id=f"FY-{i}", floor_id="基礎", type="FGB", name="FG2", width=0.6, depth=y1 - y0,
                            height=2.0, pos_x=i * SPAN, pos_y=(y0 + y1) / 2, pos_z=-1.0))
    for k, (x, y, along) in enumerate([(3, 0, "x"), (9, 0, "x"), (3, 6, "x"), (9, 6, "x"), (0, 3, "y"), (12, 3, "y")]):
        px, py = page_of(x, y)      # 1 階の小梁（基礎梁の上の線・符号の文字つき）: 頁を合わせる梁
        width, depth = (SPAN, 0.35) if along == "x" else (0.35, SPAN)
        members.append(dict(id=f"B-{k}", floor_id="1F", type="BEM", name="b70", width=width, depth=depth, height=0.7,
                            pos_x=x, pos_y=y, pos_z=-0.51, source_drawing_id="d1", source_page=1,
                            beam_reading={"label": {"x": px + 0.003, "y": py - 0.002, "text": "b70"}}))
    return members


def records(cues=(), default="S15", elevation_notes=(), plan_notes=()):
    page = {"title": "1階伏図", "floor_cues": [[key, *page_of(x, y)] for key, x, y in cues]}
    if default:
        page["slab_default"] = {"symbol": default, "text": f"スラブは、{default}とする。"}
    if plan_notes:
        page["upstand_notes"] = list(plan_notes)
    pages = {"1": page}
    if elevation_notes:
        pages["5"] = {"title": "軸組図（1）", "upstand_notes": list(elevation_notes)}
    return {"d1": {"pages": pages, "unreadable": []}}


def run(members, recs=None, settings=None, schedules=SCHEDULES):
    thresholds = thresholds_from(settings)
    boxes, measured = measure_levels(members, FLOORS, thresholds)
    return floor_fill(members, FLOORS, boxes, measured, DRAWINGS, recs if recs is not None else records(), schedules,
                      thresholds, settings)


def keyed(found):
    return {row.key: row for row in found}


def test_bays_closed_by_foundation_beams_become_slab_candidates():
    found, checks, filled = run(building())
    plain = keyed(found)["floor_fill:0.000"]
    assert plain.recommended == "fix" and plain.convention == 13 and filled == set()
    create = plain.fix["create"]
    assert len(create) == 2 and plain.fix["choose"] and not plain.fix["thickness_required"]
    assert {(c["x0"], c["y0"], c["x1"], c["y1"]) for c in create} == {(0.0, 0.0, 6.0, 6.0), (6.0, 0.0, 12.0, 6.0)}
    assert all(c["type"] == "SLB" and c["name"] == "S15" and c["thickness"] == 0.15 and c["top_m"] == 0.0 for c in create)
    assert "厚さ: S15 150mm" in plain.details[1]
    assert checks[0]["result"] == "suspect" and "区画 2（72.0㎡" in checks[0]["detail"]


def test_columns_close_bays_when_beams_stop_at_the_column_face():
    """縦の基礎梁が縁の梁の芯より 0.38m 手前で止まっても、柱を線として足すので区画が閉じる"""
    found, _checks, _filled = run(building(short_edge=True))
    assert len(keyed(found)["floor_fill:0.000"].fix["create"]) == 2


def test_existing_slabs_are_cut_out_and_mostly_covered_bays_are_skipped():
    """今ある床板（ピットの S30）の外形は抜いて作る。ほぼ埋まる区画は作らない。基礎の階の耐圧スラブは数えない"""
    rows = building(nx=3) + [
        dict(id="pit", floor_id="1F", type="SLB", name="S30", width=2.0, depth=2.0, height=0.3, pos_x=3.0, pos_y=3.0,
             pos_z=-0.15),
        dict(id="full", floor_id="1F", type="SLB", name="S30", width=5.9, depth=5.9, height=0.3, pos_x=9.0, pos_y=3.0,
             pos_z=-0.15),
        dict(id="fs", floor_id="基礎", type="SLB", name="FS65", width=18.0, depth=6.0, height=0.65, pos_x=9.0, pos_y=3.0,
             pos_z=-0.325)]
    found, checks, _filled = run(rows)
    create = keyed(found)["floor_fill:0.000"].fix["create"]
    first = [item for item in create if item["x1"] <= 6.0]
    assert len(first) == 4 and abs(sum(item["area"] for item in first) - 32.0) < 1e-6   # ピットを抜いた 4 つの長方形
    assert all(not (item["x0"] < 4.0 and item["x1"] > 2.0 and item["y0"] < 4.0 and item["y1"] > 2.0) for item in first)
    assert [item["area"] for item in create if item["x0"] >= 12.0] == [36.0]           # 6〜12 はほぼ埋まる・耐圧スラブは数えない
    assert "ほぼ埋まる区画 1" in checks[0]["detail"] and "外形を抜いて作る区画 1" in checks[0]["detail"]


def test_bays_near_floor_void_cues_are_asked_without_recommendation():
    found, checks, _filled = run(building(), records(cues=[("stairs", 9.0, 3.0)]))
    rows = keyed(found)
    assert len(rows["floor_fill:0.000"].fix["create"]) == 1
    cue = rows["floor_fill:cue:0.000"]
    assert cue.recommended is None and cue.fix["create"][0]["cues"] == ["階段"]
    assert any("階段 1 区画" in line for line in cue.details)
    assert "手がかりの近くの区画 1" in checks[0]["detail"]


def test_unknown_thickness_is_asked_not_defaulted():
    found, _checks, _filled = run(building(), records(default=None))
    plain = keyed(found)["floor_fill:0.000"]
    assert plain.recommended is None and plain.fix["thickness_required"] is True
    assert all(c["thickness"] is None for c in plain.fix["create"])
    found, _checks, _filled = run(building(), schedules=[])
    assert keyed(found)["floor_fill:0.000"].fix["thickness_required"] is True


def test_floor_answered_as_void_has_no_candidates():
    settings = {"watch_answers": {"floor_coverage:0.000": {"answer": "ground", "reason": "土間"}}}
    found, checks, _filled = run(building(), settings=settings)
    assert not [r for r in found if r.key.startswith("floor_fill:0")] and checks[0]["result"] == "skipped"


def made_slabs(members):
    """見張りの答えで作った床板（天端 1FL-10・厚さ 150）を足した形"""
    out = list(members)
    for i, x in enumerate((3.0, 9.0)):
        out.append(dict(id=f"made-{i}", floor_id="1F", type="SLB", name="S15", width=SPAN, depth=SPAN, height=0.15,
                        pos_x=x, pos_y=3.0, pos_z=-0.085, **{WATCH_FILL: {"part": "slab", "key": f"k{i}"}}))
    return out


def test_relation_question_recommends_connection_only_with_elevation_evidence():
    rows = made_slabs(building())
    found, _checks, filled = run(rows)
    relation = keyed(found)["floor_fill:relation:0.000"]
    assert filled == {"made-0", "made-1"}
    assert relation.recommended == "as_is" and "0.24m" in relation.title
    assert relation.fix["create"] and all(p["type"] == "FGB" and p["part"] == "upstand" for p in relation.fix["create"])
    assert all(abs(p["top_m"] - p["bottom_m"] - 0.24) < 1e-6 for p in relation.fix["create"])
    assert any(line.startswith("注記どおり（離れたまま）") for line in relation.details)
    assert any("幅は基礎梁と同じ" in line for line in relation.details)
    # 伏図の決まり文句だけ: 参考にして推奨は「注記どおり」
    found, _checks, _filled = run(rows, records(plan_notes=["14.印は、増打ちを示す。"]))
    relation = keyed(found)["floor_fill:relation:0.000"]
    assert relation.recommended == "as_is" and any(line.startswith("参考") for line in relation.details)
    # 軸組図の頁に増打ちの文字: 「つながる」を推奨し、確かめる頁を名指しする
    found, _checks, _filled = run(rows, records(elevation_notes=["4.印は、増打ちを示す。"]))
    relation = keyed(found)["floor_fill:relation:0.000"]
    assert relation.recommended == "fix" and "確かめる頁: 5 頁" in relation.evidence
    # 伏図の文が基礎梁と増打ちを結び付けている時も根拠になる
    found, _checks, _filled = run(rows, records(plan_notes=["基礎梁天端はスラブ下端まで増打ちとする。"]))
    assert keyed(found)["floor_fill:relation:0.000"].recommended == "fix"


def test_made_slabs_are_not_asked_again_by_slab_tops():
    """作った床板（基礎梁より上に離れる）は「梁と床板の上下」に出さない（基礎梁と床板の間の質問にまとめる）"""
    rows = made_slabs(building())
    thresholds = thresholds_from(None)
    boxes, measured = measure_levels(rows, FLOORS, thresholds)
    _found, _checks, filled = floor_fill(rows, FLOORS, boxes, measured, DRAWINGS, records(), SCHEDULES, thresholds)
    found, _ = slab_tops(boxes_from(rows, FLOORS), rows, FLOORS, filled)
    assert not [r for r in found if "made" in str(r.fix)]
    found_all, _ = slab_tops(boxes_from(rows, FLOORS), rows, FLOORS, set())
    assert found_all     # 外さなければ出る（守りが効いている）


def _coverage_item(level, recommended, fingerprint="fp-1"):
    """床の網羅の見張りの疑い（高さ・推奨・指紋だけを使う）"""
    from src.services.watches.core import Suspicion

    return Suspicion(key=f"floor_coverage:{level:.3f}", kind="floor_coverage", title="床が足りない疑い",
                     location={"level_m": level}, evidence="", low_m2=None, high_m2=None, handling="ask",
                     question=None, recommended=recommended, fingerprint=fingerprint)


def test_candidates_follow_the_floor_coverage_question_and_its_current_answer():
    """床の網羅の質問に従う（2 つの見張りを食い違わせない・レビューの指摘 2026-11-13）: 推奨が「吹抜・穴」（覆われていない
    範囲が小さい）なら候補は出すが推奨を付けない（人が外した区画が残った時もこの形）。「床板を足す」と答えると推奨が付く。
    答えた後に部材が変わった古い「床は無い」は止めない（床の網羅が聞き直す）。今の中身への「床は無い」は止める。床の網羅が
    別の高さだけを疑う時は、1 階に候補を出さない"""
    from src.services.watches.core import SETTING_ANSWERS

    members = building()
    thresholds = thresholds_from(None)
    boxes, measured = measure_levels(members, FLOORS, thresholds)

    def fill(item, answers=None):
        settings = {SETTING_ANSWERS: answers} if answers else None
        return floor_fill(members, FLOORS, boxes, measured, DRAWINGS, records(), SCHEDULES, thresholds, settings, [item])

    found, checks, _ = fill(_coverage_item(0.0, "void"))
    small = keyed(found)["floor_fill:0.000"]
    assert small.recommended is None and any("床板を足す」でない" in line for line in small.details)
    found, _, _ = fill(_coverage_item(0.0, "void"), {"floor_coverage:0.000": {"answer": "add", "fingerprint": "fp-1"}})
    assert keyed(found)["floor_fill:0.000"].recommended == "fix"
    found, _, _ = fill(_coverage_item(0.0, "add"), {"floor_coverage:0.000": {"answer": "void", "fingerprint": "old"}})
    assert "floor_fill:0.000" in keyed(found)
    found, checks, _ = fill(_coverage_item(0.0, "add"), {"floor_coverage:0.000": {"answer": "void", "fingerprint": "fp-1"}})
    assert "floor_fill:0.000" not in keyed(found) and any("答えてある" in c["detail"] for c in checks)
    found, _, _ = fill(_coverage_item(3.5, "add"))
    assert "floor_fill:0.000" not in keyed(found)


def test_a_level_without_a_floor_gives_no_candidates_but_says_why():
    """柱の端だけで決まった高さ（階が無い）では、作れない候補（直すと必ず 409）を出さず、理由を確かめた項目に残す"""
    members = building()
    thresholds = thresholds_from(None)
    boxes, measured = measure_levels(members, FLOORS, thresholds)
    for m in measured:
        if m["level"] == 0.0:
            m["floor_ids"] = []
    found, checks, _ = floor_fill(members, FLOORS, boxes, measured, DRAWINGS, records(), SCHEDULES, thresholds)
    assert "floor_fill:0.000" not in keyed(found)
    assert any("階が無い" in c["detail"] for c in checks)


def test_remaining_candidates_stay_after_most_bays_were_made():
    """床の候補で床板の大部分を作ると、床の網羅は「足りない」と言わなくなる。それでも、残りの区画（手がかりの近く・
    人が外した区画）は推奨を付けずに出し続ける（岐阜で、作った後に手がかりの近くの区画の質問が消えた・2026-11-14）"""
    members = building() + [dict(id="made-0", floor_id="1F", type="SLB", name="S15", width=SPAN, depth=SPAN, height=0.15,
                                 pos_x=SPAN / 2, pos_y=SPAN / 2, pos_z=-0.075,
                                 **{WATCH_FILL: {"part": "slab", "key": "k0"}})]
    thresholds = thresholds_from(None)
    boxes, measured = measure_levels(members, FLOORS, thresholds)
    found, _checks, filled = floor_fill(members, FLOORS, boxes, measured, DRAWINGS, records(), SCHEDULES, thresholds,
                                        None, [])
    left = keyed(found)["floor_fill:0.000"]
    assert filled == {"made-0"} and len(left.fix["create"]) == 1 and left.recommended is None


def test_rectangles_join_full_width_first_and_split_only_where_the_shape_changes():
    """増打ちの形の分け方（2026-11-14・反省の台帳 15）: 北半分と南半分が同じ長さの所は全幅の 1 つ。床板の継ぎ目の
    位置だけでは分けない。形が変わる所でだけ分け、分けた長方形どうしは端の面でだけ接する"""
    from shapely.geometry import box

    from src.services.watches.floor_fill import _rectangles

    north = [box(0, 0, 6, 0.3), box(6, 0, 12, 0.3)]          # 継ぎ目 x=6 の 2 枚の床板の下
    assert _rectangles(north, along_x=True) == [(0.0, 0.0, 12.0, 0.3)]
    both = north + [box(0, -0.3, 6, 0)]                       # 南半分は x 0〜6 だけ
    assert _rectangles(both, along_x=True) == [(0.0, -0.3, 6.0, 0.3), (6.0, 0.0, 12.0, 0.3)]
    vertical = [box(-0.3, 0, 0, 6), box(0, 0, 0.3, 6)]        # 縦の基礎梁の東西の半分
    assert _rectangles(vertical, along_x=False) == [(-0.3, 0.0, 0.3, 6.0)]


def test_upstands_have_no_inner_faces_between_the_two_halves():
    """両側の床板の下端が違う基礎梁の上は、低い方の高さまで全幅＋高い方の側だけ残りの高さ。同じ高さの帯で
    側面どうしが向かい合う 2 つの増打ちを作らない（実物は 1 つのコンクリート・中の面は型枠にならない）"""
    rows = made_slabs(building())
    for row in rows:
        if row["id"] == "made-1":
            row["pos_z"] = -0.135                                  # 天端 −0.06・下端 −0.21（made-0 は下端 −0.16）
    found, _checks, _filled = run(rows)
    create = keyed(found)["floor_fill:relation:0.000"].fix["create"]
    middle = [p for p in create if p["of"] == "FY-1"]             # 真ん中の基礎梁（x=6・幅 0.6）の上（高さは基礎の階から）
    assert sorted((round(p["bottom_m"], 3), round(p["top_m"], 3), round(p["x1"] - p["x0"], 2)) for p in middle) == [
        (0.0, 0.19, 0.6), (0.19, 0.24, 0.3)]
    for a in create:
        for b in create:
            if a is b:
                continue
            side_by_side = (a["y0"] < b["y1"] - 1e-6 and b["y0"] < a["y1"] - 1e-6
                            and (abs(a["x1"] - b["x0"]) < 1e-6 or abs(b["x1"] - a["x0"]) < 1e-6)) or \
                           (a["x0"] < b["x1"] - 1e-6 and b["x0"] < a["x1"] - 1e-6
                            and (abs(a["y1"] - b["y0"]) < 1e-6 or abs(b["y1"] - a["y0"]) < 1e-6))
            same_band = a["bottom_m"] < b["top_m"] - 1e-6 and b["bottom_m"] < a["top_m"] - 1e-6
            assert not (side_by_side and same_band and a["of"] == b["of"]), (a, b)


def _lifted(gap):
    """作った床板の下端を、基礎梁の天端（1FL-400）から gap だけ上に置いた形"""
    rows = made_slabs(building())
    for row in rows:
        if str(row["id"]).startswith("made-"):
            row["pos_z"] = -0.4 + gap + 0.075
    return rows


def test_slab_bottoms_beyond_the_contact_reach_are_asked_and_within_it_touch():
    """「接する」の幅は計算と同じ（CONTACT_REACH_M・2.25mm）。2mm は接する（計算が面積によらず引く・聞かない）、
    10mm は聞く（2026-11-14 のレビュー: 20mm にしていて、2.25〜20mm 離れる床板の底を黙って型枠に数えていた）"""
    found, _checks, _filled = run(_lifted(0.002))
    assert "floor_fill:relation:0.000" not in keyed(found)
    found, _checks, _filled = run(_lifted(0.010))
    relation = keyed(found)["floor_fill:relation:0.000"]
    assert "0.01m" in relation.title
    assert relation.fix["create"] and all(abs(p["top_m"] - p["bottom_m"] - 0.010) < 1e-6 for p in relation.fix["create"])


def test_slab_bottoms_within_the_contact_reach_share_one_layer_and_leave_no_gap():
    """下端が 2mm 違う 2 枚は 1 つの高さ（高い方）にまとめ、3mm 違えば 3mm の層を作る。どちらも、床板の下端と下の
    増打ちの天端の間に、計算が接すると見ない すき間を残さない（2026-11-14 のレビュー: 5mm 以下の層を飛ばして高さ
    だけ進めていた）"""
    for step, expected in ((0.002, [(0.0, 0.242, 0.6)]), (0.003, [(0.0, 0.24, 0.6), (0.24, 0.243, 0.3)])):
        rows = made_slabs(building())
        for row in rows:
            if row["id"] == "made-1":
                row["pos_z"] = -0.085 + step                       # made-1 の下端が step だけ高い
        found, _checks, _filled = run(rows)
        create = keyed(found)["floor_fill:relation:0.000"].fix["create"]
        middle = sorted((round(p["bottom_m"], 3), round(p["top_m"], 3), round(p["x1"] - p["x0"], 2))
                        for p in create if p["of"] == "FY-1")
        assert middle == expected, (step, middle)


def test_relation_question_counts_crossings_and_stacked_layers_once():
    """質問の文の平面と体積は、交差する基礎梁の上の四角と、重なる高さの層を 1 回で数える。離れる高さは床板の下端と
    基礎梁の天端の差（上の層の厚さではない）（2026-11-14 のレビュー）"""
    found, _checks, _filled = run(made_slabs(building()))
    relation = keyed(found)["floor_fill:relation:0.000"]
    # 横 2 本（12m × 0.3）＋ 縦 3 本（端 0.3・中 0.6 × 6m）＝ 14.4㎡ から、交差の四角 6 か所（0.09 × 4・0.18 × 2）を 1 回に
    assert "重なる平面 13.7㎡" in relation.details[0], relation.details[0]
    assert "コンクリート 約 3.3m³" in relation.details[2], relation.details[2]
    # 数えすぎの恐れの側（2026-11-14・決め 2）: 答えるまで数える基礎梁の上の床板の底（重なる平面）が上限、増打ちの側面の
    # 上限を引いた分が下限（0 で止める）。コンクリートは同じ答えで足りない恐れの量
    assert relation.over_high_m2 is not None and abs(relation.over_high_m2 - 13.68) < 0.05, relation.over_high_m2
    assert relation.over_low_m2 is not None and 0.0 <= relation.over_low_m2 <= relation.over_high_m2
    assert relation.concrete_under_m3 is not None and abs(relation.concrete_under_m3 - 3.3) < 0.05
    assert relation.over_note == "基礎梁の上の床板の底"
    rows = made_slabs(building())
    for row in rows:
        if row["id"] == "made-1":
            row["pos_z"] = -0.135                                  # 下端 −0.21（made-0 は −0.16）: 真ん中の上は 2 層
    found, _checks, _filled = run(rows)
    relation = keyed(found)["floor_fill:relation:0.000"]
    assert "0.19〜0.24m 離れる" in relation.details[0], relation.details[0]
    assert "重なる平面 13.7㎡" in relation.details[0], relation.details[0]


# ---- 上の階（2026-11-22・優先表 C5）: 上の階の梁で閉じた区画のうち床板の無い区画も聞く ----
# 岐阜の 2〜4 階・屋上で、梁で 4 辺が閉じているのに床板が読まれていない区画があった（デッキの範囲図の色の付いた区画の
# 約 1,160㎡。3 階の XA6〜XA5・YA7〜YA6 の 4 枚など）。床の網羅は階の覆われ方で比べるので、ほかの階にも吹抜・階段がある
# 建物では 2・4 階の欠けに気づかなかった。区画ごとに「床板が無い」を聞く（推奨は床の網羅が「床板を足す」とした階だけ）


def upper(missing=((1, 0),), cue=None, nx=2, ny=1):
    """building() の 2 階に Y 方向の大梁を足し、2 階の床板のうち missing の区画を抜く。cue は 2 階の頁の手がかり"""
    members = [m for m in building(nx=nx, ny=ny)
               if not (m["floor_id"] == "2F" and m["type"] == "SLB"
                       and (round(m["pos_x"] / SPAN - 0.5), round(m["pos_y"] / SPAN - 0.5)) in set(missing))]
    for i in range(nx + 1):
        px, py = page_of(i * SPAN, ny * SPAN / 2)
        members.append(dict(id=f"GY-2F-{i}", floor_id="2F", type="GIR", name="G1", width=0.4, depth=ny * SPAN,
                            height=0.7, pos_x=i * SPAN, pos_y=ny * SPAN / 2, pos_z=-0.36, source_drawing_id="d1",
                            source_page=2, beam_reading={"label": {"x": px + 0.003, "y": py - 0.002, "text": "G1"}}))
    for j in range(ny + 1):        # 2 階の X 方向の大梁にも頁の文字（頁を合わせる梁を 3 本以上にする）
        px, py = page_of(nx * SPAN / 2, j * SPAN)
        for m in members:
            if m["id"] == f"G-2F-{j}":
                m.update(name="G2", source_drawing_id="d1", source_page=2,
                         beam_reading={"label": {"x": px + 0.003, "y": py - 0.002, "text": "G2"}})
    return members


def upper_records(cue=None):
    recs = records()
    page = {"title": "2階伏図", "slab_default": {"symbol": "S15", "text": "スラブは、S15とする。"},
            "floor_cues": [[cue[0], *page_of(cue[1], cue[2])]] if cue else []}
    recs["d1"]["pages"]["2"] = page
    return recs


def test_upper_floor_bays_closed_by_beams_without_slabs_are_asked():
    found, checks, _ = run(upper(), upper_records())
    row = keyed(found)["floor_fill:3.500"]
    assert [(c["x0"], c["y0"], c["x1"], c["y1"]) for c in row.fix["create"]] == [(6.0, 0.0, 12.0, 6.0)]
    assert row.fix["create"][0]["floor_id"] == "2F" and row.fix["create"][0]["thickness"] == 0.15
    assert row.fix["create"][0]["top_m"] == 0.0 and row.convention is None
    assert row.location.get("basis") == "beams" and "梁で閉じた区画" in row.title
    # 床の網羅が「床板を足す」と言っていない階は、推奨を付けずに聞く（吹抜・開口の区画かもしれない）
    assert row.recommended is None
    assert any(c["target"].startswith("2F") and c["result"] == "suspect" for c in checks)


def test_upper_floor_candidates_are_recommended_only_when_the_coverage_question_says_add():
    members = upper()
    thresholds = thresholds_from(None)
    boxes, measured = measure_levels(members, FLOORS, thresholds)

    def fill(item, answers=None):
        from src.services.watches.core import SETTING_ANSWERS
        settings = {SETTING_ANSWERS: answers} if answers else None
        return floor_fill(members, FLOORS, boxes, measured, DRAWINGS, upper_records(), SCHEDULES, thresholds, settings,
                          [item] if item else [])

    found, _, _ = fill(_coverage_item(3.5, "add"))
    assert keyed(found)["floor_fill:3.500"].recommended == "fix"
    found, _, _ = fill(None)
    assert keyed(found)["floor_fill:3.500"].recommended is None
    found, checks, _ = fill(_coverage_item(3.5, "add"), {"floor_coverage:3.500": {"answer": "void", "fingerprint": "fp-1"}})
    assert "floor_fill:3.500" not in keyed(found) and any("答えてある" in c["detail"] for c in checks)


def test_upper_floor_bays_near_void_cues_are_a_separate_question():
    # 頁の合わせに梁の文字が 6 本要るので 3 間にする（真ん中の区画を抜き、その中に吹抜の手がかり）
    found, _checks, _ = run(upper(nx=3), upper_records(cue=("void", 9.0, 3.0)))
    rows = keyed(found)
    assert "floor_fill:3.500" not in rows
    assert rows["floor_fill:cue:3.500"].recommended is None and rows["floor_fill:cue:3.500"].fix["create"][0]["cues"]


def test_fully_covered_upper_floors_and_levels_below_the_lowest_floor_ask_nothing():
    found, checks, _ = run(upper(missing=()), upper_records())
    assert not [row for row in found if row.key.endswith(":3.500")]
    assert any(c["target"].startswith("2F") and c["result"] == "ok" for c in checks)
    # 基礎の階（最も低い床より下）・屋上（梁が 1 方向だけで閉じない）は区画を作らない
    assert not [row for row in found if row.key.endswith(":-0.400") or row.key.endswith(":7.000")]
