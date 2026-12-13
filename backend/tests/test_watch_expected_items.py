"""有るはずの物の見張り（計画の追記 9 の段 2）: わざと抜く試験と気づきすぎの試験（顧客の図面を使わない合成の建物）。

抜いたら気づき、見込みの幅が抜いた量を含むこと。平屋・水槽・基礎だけの案件では気づかないこと。
"""
from src.services.watches import thresholds_from
from src.services.watches.expected_items import expected_items
from src.services.watches.floor_coverage import measure_levels

SPAN = 6.0
LEVELS = (("1F", 0.0), ("2F", 4.0), ("3F", 8.0), ("RF", 12.0))
NX, NY = 3, 2


def building(levels=LEVELS, walls=True, stairs=True, parapet=True, wall_area=None):
    """柱・大梁・床板の建物。walls は外周の壁（階ごと 4 枚）、stairs は階段 1 か所、parapet は屋上の外周の 4 枚"""
    floors = [{"id": name, "name": name, "elevation": z} for name, z in levels]
    members = []
    for (name, z), (_, z_next) in zip(levels, levels[1:]):
        for i in range(NX + 1):
            for j in range(NY + 1):
                members.append(dict(id=f"C-{name}-{i}-{j}", floor_id=name, type="COL", width=0.6, depth=0.6,
                                    height=z_next - z, pos_x=i * SPAN, pos_y=j * SPAN, pos_z=(z_next - z) / 2))
        if walls:
            # 外周の柱と柱の間の壁（長さは柱の幅を除いた 5.4m・高さは梁の下まで）
            h, length = z_next - z - 0.7, SPAN - 0.6
            bays = [((i + 0.5) * SPAN, y, length, 0.2) for i in range(NX) for y in (0, NY * SPAN)]
            bays += [(x, (j + 0.5) * SPAN, 0.2, length) for j in range(NY) for x in (0, NX * SPAN)]
            for k, (x, y, w, d) in enumerate(bays):
                members.append(dict(id=f"W-{name}-{k}", floor_id=name, type="WAL", width=w, depth=d, height=h,
                                    pos_x=x, pos_y=y, pos_z=h / 2,
                                    adopted=wall_area if wall_area is not None else max(w, d) * h * 2))
        if stairs:
            members.append(dict(id=f"ST-{name}", floor_id=name, type="STR", width=1.2, depth=5.0, height=z_next - z,
                                pos_x=SPAN / 2, pos_y=SPAN / 2, pos_z=(z_next - z) / 2, adopted=20.0))
    for name, z in levels:
        for i in range(NX):
            for j in range(NY):
                members.append(dict(id=f"S-{name}-{i}-{j}", floor_id=name, type="SLB", width=SPAN, depth=SPAN,
                                    height=0.15, pos_x=(i + 0.5) * SPAN, pos_y=(j + 0.5) * SPAN, pos_z=-0.075,
                                    adopted=SPAN * SPAN * 0.8))
        for j in range(NY + 1):
            members.append(dict(id=f"G-{name}-{j}", floor_id=name, type="GIR", width=NX * SPAN, depth=0.4, height=0.7,
                                pos_x=NX * SPAN / 2, pos_y=j * SPAN, pos_z=-0.35))
    if parapet:
        name, _z = levels[-1]
        for k, (x, y, w, d) in enumerate([(NX * SPAN / 2, 0, NX * SPAN, 0.15), (NX * SPAN / 2, NY * SPAN, NX * SPAN, 0.15),
                                          (0, NY * SPAN / 2, 0.15, NY * SPAN), (NX * SPAN, NY * SPAN / 2, 0.15, NY * SPAN)]):
            members.append(dict(id=f"P-{k}", floor_id=name, type="PAR", width=w, depth=d, height=0.6,
                                pos_x=x, pos_y=y, pos_z=0.3, adopted=max(w, d) * 0.6 * 2))
    return members, floors


def run(members, floors, cues=None, settings=None, discards=()):
    thresholds = thresholds_from(settings)
    boxes, measured = measure_levels(members, floors, thresholds)
    return expected_items(boxes, measured, members, thresholds, cues, list(discards), settings)


def kinds(suspicions):
    return sorted(s.kind for s in suspicions)


def test_complete_building_raises_nothing():
    members, floors = building()
    suspicions, checks = run(members, floors, cues={})
    assert suspicions == []
    assert {c["result"] for c in checks} == {"ok"}


def test_missing_stairs_are_found_with_a_range():
    members, floors = building(stairs=False)
    suspicions, _ = run(members, floors)
    assert kinds(suspicions) == ["expected_stairs"]
    found = suspicions[0]
    removed = 20.0 * 3   # 階段 1 か所 × 3 階分（合成の階段の型枠）
    assert found.low_m2 <= removed <= found.high_m2
    assert found.convention == 14 and found.recommended == "add"


def test_missing_parapets_are_found_from_the_roof_perimeter():
    members, floors = building(parapet=False)
    suspicions, _ = run(members, floors)
    assert kinds(suspicions) == ["expected_parapet"]
    found = suspicions[0]
    perimeter = 2 * (NX * SPAN + NY * SPAN)
    assert found.low_m2 == perimeter * 0.3 * 2 and found.high_m2 == perimeter * 1.2 * 2
    removed = sum(max(w, d) * 0.6 * 2 for w, d in [(NX * SPAN, 0.15)] * 2 + [(NY * SPAN, 0.15)] * 2)
    assert found.low_m2 <= removed <= found.high_m2


def test_missing_walls_are_found_and_the_range_holds_the_removed_wall_formwork():
    members, floors = building(walls=False)
    suspicions, checks = run(members, floors)
    assert kinds(suspicions) == ["expected_walls"]
    found = suspicions[0]
    complete, _ = building()
    removed = sum(m["adopted"] for m in complete if m["type"] == "WAL")
    assert found.low_m2 <= removed <= found.high_m2 + 1e-6
    assert "外周" in found.evidence and found.convention == 14
    assert [c["result"] for c in checks if c["watch"] == "expected_walls"] == ["suspect"]


def test_waist_walls_along_the_whole_perimeter_still_raise_missing_walls_by_face():
    """腰壁（全長に開口・型枠は低い）だけで外周を一周しても、壁の長さでなく面で比べるので気づく（2026-11-19 段A の (c)。
    岐阜で答えの壁 48 枚を入れたら、長さだけが満額で入って見張りが黙った）"""
    waist = (SPAN - 0.6) * 0.65 * 2          # 腰壁 1 枚の型枠（高さ 0.65m・両面）
    members, floors = building(wall_area=waist)
    suspicions, checks = run(members, floors)
    assert kinds(suspicions) == ["expected_walls"]
    found = suspicions[0]
    complete, _ = building()
    missing = sum(m["adopted"] for m in complete if m["type"] == "WAL") - waist * 10 * 3
    assert found.low_m2 <= missing <= found.high_m2 + 1e-6
    assert "長さ" in found.evidence and "面" in found.evidence
    assert [c["result"] for c in checks if c["watch"] == "expected_walls"] == ["suspect"]


def test_walls_without_a_saved_area_count_by_their_box_face():
    """型枠の値が未だ無い壁（計算前・要確認）は、箱の両面で数える（0 として疑いを出さない）"""
    members, floors = building()
    for m in members:
        if m["type"] == "WAL":
            m.pop("adopted")
    suspicions, checks = run(members, floors, cues={})
    assert suspicions == []
    detail = next(c["detail"] for c in checks if c["watch"] == "expected_walls")
    assert "型枠の値が無い壁 30 枚" in detail


def test_one_story_building_and_a_tank_raise_nothing():
    members, floors = building(levels=(("1F", 0.0), ("RF", 4.0)), walls=False, stairs=False, parapet=False)
    suspicions, _ = run(members, floors)
    # 平屋（床の高さ 2 つ）: 階段・パラペットは比べない。壁は柱と梁の建物なので比べる（外周に壁が無い）
    assert kinds(suspicions) == ["expected_walls"]
    floors = [{"id": "槽", "name": "槽", "elevation": 0.0}, {"id": "槽上", "name": "槽上", "elevation": 3.0}]
    tank = [dict(id=f"W{k}", floor_id="槽", type="WAL", width=w, depth=d, height=3.0, pos_x=x, pos_y=y, pos_z=1.5)
            for k, (x, y, w, d) in enumerate([(5, 0, 10, 0.3), (5, 6, 10, 0.3), (0, 3, 0.3, 6), (10, 3, 0.3, 6)])]
    tank += [dict(id="bottom", floor_id="槽", type="SLB", width=10, depth=6, height=0.4, pos_x=5, pos_y=3, pos_z=-0.2,
                  bottom_face_policy="base", adopted=0.0),
             dict(id="top", floor_id="槽上", type="SLB", width=10, depth=6, height=0.2, pos_x=5, pos_y=3, pos_z=-0.1,
                  adopted=48.0)]
    suspicions, checks = run(tank, floors, cues={})
    assert suspicions == []


def test_foundation_only_project_raises_nothing():
    floors = [{"id": "1F", "name": "1F", "elevation": 0.0}]
    members = [dict(id=f"K{i}{j}", floor_id="1F", type="COL", width=0.8, depth=0.8, height=1.45,
                    pos_x=i * SPAN, pos_y=j * SPAN, pos_z=-1.025) for i in range(4) for j in range(3)]
    members += [dict(id=f"F{j}", floor_id="1F", type="FGB", width=3 * SPAN, depth=0.5, height=1.8,
                     pos_x=1.5 * SPAN, pos_y=j * SPAN, pos_z=-0.9) for j in range(3)]
    suspicions, _ = run(members, floors, cues={})
    assert suspicions == []


def test_words_raise_the_elevator_and_equipment_base_and_members_settle_them():
    members, floors = building()
    cues = {"elevator": [("構造図.pdf", 4)], "equipment_base": [("構造図.pdf", 7), ("構造図.pdf", 9)]}
    suspicions, _ = run(members, floors, cues=cues)
    assert kinds(suspicions) == ["expected_elevator", "expected_equipment"]
    elevator = next(s for s in suspicions if s.kind == "expected_elevator")
    assert elevator.low_m2 == 15.0 and elevator.high_m2 == 40.0 and "4 頁" in elevator.evidence
    equipment = next(s for s in suspicions if s.kind == "expected_equipment")
    assert equipment.high_m2 is None and "7・9 頁" in equipment.evidence
    members.append(dict(id="pit", floor_id="1F", type="PIT", width=2.0, depth=2.5, height=1.5, pos_x=3, pos_y=3,
                        pos_z=-1.0))
    members.append(dict(id="eq", floor_id="RF", type="FND", width=2.0, depth=1.0, height=0.3, pos_x=3, pos_y=3,
                        pos_z=0.15, location_type="EQUIPMENT_FOUNDATION"))
    suspicions, _ = run(members, floors, cues=cues)
    assert suspicions == []


def test_equipment_notes_become_the_recommended_answer_with_their_sizes_and_pages():
    """設備基礎の注記の寸法（第 72 回）: 読めたら「足す」を推奨にして根拠の内訳に寸法と頁を並べる。読めなければ今までどおり。
    寸法は指紋に入れない（寸法を読み直しただけで、前の答えを古くしない）"""
    members, floors = building()
    cues = {"equipment_base": [("意匠図.pdf", 57), ("意匠図.pdf", 62)]}
    plain, _ = run(members, floors, cues=cues)
    equipment = {"specs": [{"width_mm": 600, "depth_mm": 600, "height_mm": 600, "notes": 3,
                            "places": [("意匠図.pdf", 57), ("意匠図.pdf", 62)]},
                           {"width_mm": None, "depth_mm": None, "height_mm": 200, "notes": 1, "places": [("意匠図.pdf", 62)]}],
                 "unread": ["構造図.pdf"]}
    thresholds = thresholds_from(None)
    boxes, measured = measure_levels(members, floors, thresholds)
    suspicions, _ = expected_items(boxes, measured, members, thresholds, cues, [], None, equipment)
    before = next(s for s in plain if s.kind == "expected_equipment")
    after = next(s for s in suspicions if s.kind == "expected_equipment")
    assert before.recommended == "separate" and before.details == ()
    assert after.recommended == "add" and after.fingerprint == before.fingerprint
    assert after.details[0] == "注記「設備基礎 600×600×H600」3 か所（意匠図.pdf の 57・62 頁）"
    assert after.details[1] == "注記「設備基礎 H200」1 か所（意匠図.pdf の 62 頁）"
    assert "読む前の図面の記録が 1 件" in after.details[2]
    assert after.high_m2 is None     # 注記の数は基礎の数ではないので、見込みの㎡は出さない
    # 寸法を読む前の記録だけ（寸法なし）: 推奨は変えず、読み直しの知らせだけ
    suspicions, _ = expected_items(boxes, measured, members, thresholds, cues, [], None,
                                   {"specs": [], "unread": ["構造図.pdf"]})
    only = next(s for s in suspicions if s.kind == "expected_equipment")
    assert only.recommended == "separate" and len(only.details) == 1


def test_without_read_words_the_word_checks_are_skipped_not_passed():
    members, floors = building()
    suspicions, checks = run(members, floors, cues=None)
    assert suspicions == []
    assert [c["result"] for c in checks if c["watch"] == "expected_words"] == ["skipped"]


def test_formwork_kinds_in_the_drawings_become_estimate_conditions_until_specified():
    members, floors = building()
    cues = {"deck": [("構造図.pdf", 3)], "slit": [("構造図.pdf", 10)], "box_out": [("構造図.pdf", 11)]}
    suspicions, _ = run(members, floors, cues=cues)
    assert sorted(s.key for s in suspicions) == ["expected_kind:box_out", "expected_kind:deck", "expected_kind:slit"]
    assert all(s.handling == "notify" and s.recommended == "as_is" for s in suspicions)
    # 型枠の区分でデッキを指定すると、デッキの知らせは消える
    settings = {"face_class_rules": [{"id": "r1", "face": "bottom", "class": "FLAT_DECK", "floors": ["RF"]}]}
    suspicions, checks = run(members, floors, cues=cues, settings=settings)
    assert sorted(s.key for s in suspicions) == ["expected_kind:box_out", "expected_kind:slit"]
    assert [c["result"] for c in checks if c["target"] == "デッキ"] == ["ok"]


def test_stair_bays_skipped_at_import_widen_the_stair_count():
    members, floors = building(stairs=False)
    discards = [{"floor_id": "2F", "void_texts": ["階段", "階段", "EV"]}, {"floor_id": "3F", "void_texts": ["階段"]}]
    suspicions, _ = run(members, floors, discards=discards)
    found = suspicions[0]
    assert "取込で「階段」の文字で床板にしなかった区画 2 件" in found.evidence
    assert found.high_m2 == 2 * 3 * 35.0   # 階段 2 か所 × 3 階分 × 上限


def test_upstand_words_alone_do_not_raise_a_roof_parapet_on_a_low_building():
    """「立上り」は基礎の立上りにも使うので、床の高さが 3 つ未満の建物では比べない。「パラペット」とあれば 2 つでも比べる"""
    members, floors = building(levels=(("1F", 0.0), ("RF", 4.0)), parapet=False)
    suspicions, _ = run(members, floors, cues={"upstand": [("基礎伏図.pdf", 2)]})
    assert "expected_parapet" not in kinds(suspicions)
    suspicions, _ = run(members, floors, cues={"parapet": [("構造図.pdf", 9)]})
    assert "expected_parapet" in kinds(suspicions)


def test_parapets_on_the_main_roof_count_when_a_small_penthouse_sits_above():
    """塔屋（下の高さの半分に満たない小さな屋根）がある建物は、本屋根のパラペットで確かめる"""
    members, floors = building()
    floors = floors + [{"id": "PH", "name": "PH", "elevation": 15.0}]
    for i in range(2):
        for j in range(2):
            members.append(dict(id=f"PC-{i}-{j}", floor_id="RF", type="COL", width=0.6, depth=0.6, height=3.0,
                                pos_x=i * SPAN, pos_y=j * SPAN, pos_z=1.5))
    members.append(dict(id="PS", floor_id="PH", type="SLB", width=SPAN, depth=SPAN, height=0.15, pos_x=SPAN / 2,
                        pos_y=SPAN / 2, pos_z=-0.075, adopted=28.8))
    members.append(dict(id="PG", floor_id="PH", type="GIR", width=SPAN, depth=0.4, height=0.7, pos_x=SPAN / 2,
                        pos_y=0, pos_z=-0.35))
    suspicions, checks = run(members, floors, cues={})
    assert "expected_parapet" not in kinds(suspicions)
    assert [c["result"] for c in checks if c["watch"] == "expected_parapet"] == ["ok"]


def test_provisional_equipment_is_not_proof_of_complete_coverage():
    members, floors = building()
    cues = {"equipment_base": [("構造図.pdf", 7), ("構造図.pdf", 9)]}
    base = dict(floor_id="RF", type="FND", width=2.0, depth=1.0, height=0.3, pos_x=3, pos_y=3,
                pos_z=0.15, location_type="EQUIPMENT_FOUNDATION", watch_fill={"part": "equipment"})
    members.extend([dict(base, id="checked", is_confirmed=True), dict(base, id="pending", is_confirmed=False)])
    rows, checks = run(members, floors, cues=cues)
    review, = [row for row in rows if row.key == "equipment_review"]
    assert review.location["member_ids"] == ["pending"]
    assert "7・9 頁" in review.evidence and "2個のうち1個" in review.evidence
    assert review.fix is None and review.low_m2 is None and review.high_m2 is None
    assert [c["result"] for c in checks if c["watch"] == "expected_equipment"] == ["suspect"]
    members[-1]["is_confirmed"] = True
    rows, checks = run(members, floors, cues=cues)
    assert not rows
    assert [c["result"] for c in checks if c["watch"] == "expected_equipment"] == ["ok"]
