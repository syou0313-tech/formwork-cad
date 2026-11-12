"""床の網羅の見張り（計画の追記 9）: わざと抜く試験と気づきすぎの試験（顧客の図面を使わない合成の建物）。

抜いたら気づき、見込みの幅が抜いた量を含むこと。そろった建物・L 字の建物・高さの違う床が混ざる水槽では気づかないこと。
"""
import pytest

from src.services.watches import DEFAULT_THRESHOLDS, floor_coverage, summarize, thresholds_from

SPAN = 6.0
RATIO = 0.8  # 合成の床板の底面の型枠（梁の分を除いた割合）


def building(nx=3, ny=2, levels=(("1F", 0.0), ("2F", 4.0), ("RF", 8.0)), skip_cells=(), with_foundation=False,
             calculated=True):
    """柱の格子の建物。柱は下の階から上の階まで、床板は升目ごとに天端が階の高さ。skip_cells は建物の外の升目（L 字）"""
    floors = [{"id": name, "name": name, "elevation": z} for name, z in levels]
    members = []
    cells = [(i, j) for i in range(nx) for j in range(ny) if (i, j) not in skip_cells]
    corners = {(i + di, j + dj) for i, j in cells for di in (0, 1) for dj in (0, 1)}
    for (name, z), (_, z_next) in zip(levels, levels[1:]):
        for (i, j) in sorted(corners):
            members.append(dict(id=f"C-{name}-{i}-{j}", floor_id=name, type="COL", width=0.6, depth=0.6,
                                height=z_next - z, pos_x=i * SPAN, pos_y=j * SPAN, pos_z=(z_next - z) / 2))
    for name, z in levels:
        for (i, j) in cells:
            members.append(dict(id=f"S-{name}-{i}-{j}", floor_id=name, type="SLB", width=SPAN, depth=SPAN,
                                height=0.15, pos_x=(i + 0.5) * SPAN, pos_y=(j + 0.5) * SPAN, pos_z=-0.075,
                                adopted=SPAN * SPAN * RATIO if calculated else None))
        for j in range(ny + 1):   # 床を受ける大梁（天端が階の高さ）
            members.append(dict(id=f"G-{name}-{j}", floor_id=name, type="GIR", width=nx * SPAN, depth=0.4, height=0.7,
                                pos_x=nx * SPAN / 2, pos_y=j * SPAN, pos_z=-0.35))
    if with_foundation:
        floors.append({"id": "基礎", "name": "基礎", "elevation": -1.5})
        for j in range(ny + 1):
            members.append(dict(id=f"F-{j}", floor_id="基礎", type="FGB", width=nx * SPAN, depth=0.5, height=1.2,
                                pos_x=nx * SPAN / 2, pos_y=j * SPAN, pos_z=1.5 - 0.3 - 0.6))  # 天端は 1 階の 0.3m 下
    return members, floors


def without(members, prefix):
    return [m for m in members if not m["id"].startswith(prefix)]


def run(members, floors, settings=None):
    thresholds = thresholds_from(settings)
    return floor_coverage(members, floors, thresholds)


def test_complete_building_raises_nothing():
    members, floors = building()
    suspicions, checks = run(members, floors)
    assert suspicions == []
    assert {c["result"] for c in checks} == {"ok"}
    assert len(checks) == 3   # 柱の下の端の 1 階・途中の 2 階・柱の上の端の屋上


def test_removing_the_first_floor_is_found_and_the_range_holds_the_removed_formwork():
    members, floors = building(with_foundation=True)
    removed = sum(m["adopted"] for m in members if m["id"].startswith("S-1F-"))
    suspicions, _ = run(without(members, "S-1F-"), floors)
    assert [s.location["floors"] for s in suspicions] == [["1F"]]
    found = suspicions[0]
    assert found.low_m2 <= removed + 1e-6 and removed - 1e-6 <= found.high_m2
    assert found.convention == 13 and "基礎伏図" in found.question   # 1 階の床を支える梁は基礎伏図に描かれる
    assert found.recommended == "add"


def test_without_foundation_beams_the_question_does_not_mention_the_foundation_plan():
    members, floors = building()
    suspicions, _ = run(without(members, "S-1F-"), floors)
    assert suspicions[0].convention is None and "基礎伏図" not in suspicions[0].question


def test_removing_one_slab_is_found_with_the_slab_formwork_in_the_range():
    members, floors = building()
    suspicions, _ = run(without(members, "S-2F-1-0"), floors)
    assert len(suspicions) == 1 and suspicions[0].location["level_m"] == 4.0
    assert suspicions[0].low_m2 <= SPAN * SPAN * RATIO + 1e-6 <= suspicions[0].high_m2 + 2e-6


def test_removing_the_roof_is_found_from_the_columns_ending_there():
    members, floors = building()
    suspicions, _ = run(without(members, "S-RF-"), floors)
    assert [s.location["floors"] for s in suspicions] == [["RF"]]


def test_l_shaped_building_raises_nothing():
    members, floors = building(nx=3, ny=3, skip_cells={(2, 2), (2, 1)})
    suspicions, checks = run(members, floors)
    assert suspicions == [] and {c["result"] for c in checks} == {"ok"}


def test_tank_with_floors_at_several_heights_raises_nothing():
    """壁で囲まれた水槽。底・中間の足場・上の床板が 1 つの階に混ざる（排水処理棟の形）"""
    floors = [{"id": "槽", "name": "槽", "elevation": 0.0}, {"id": "槽上", "name": "槽上", "elevation": 3.0}]
    members = []
    for k, (x, y, w, d) in enumerate([(5, 0, 10, 0.3), (5, 6, 10, 0.3), (0, 3, 0.3, 6), (10, 3, 0.3, 6), (5, 3, 0.3, 6)]):
        members.append(dict(id=f"W{k}", floor_id="槽", type="WAL", width=w, depth=d, height=3.0,
                            pos_x=x, pos_y=y, pos_z=1.5))
    members += [
        dict(id="bottom", floor_id="槽", type="SLB", width=10, depth=6, height=0.4, pos_x=5, pos_y=3, pos_z=-0.2,
             bottom_face_policy="base", adopted=0.0),
        dict(id="landing", floor_id="槽", type="SLB", width=2, depth=2, height=0.2, pos_x=2, pos_y=2, pos_z=1.4,
             adopted=3.2),
        dict(id="top", floor_id="槽上", type="SLB", width=10, depth=6, height=0.2, pos_x=5, pos_y=3, pos_z=-0.1,
             adopted=48.0),
    ]
    suspicions, checks = run(members, floors)
    assert suspicions == [] and {c["result"] for c in checks} == {"ok"}


def test_before_calculation_the_default_formwork_ratio_is_used():
    members, floors = building(calculated=False)
    suspicions, _ = run(without(members, "S-2F-"), floors)
    found = suspicions[0]
    area = 3 * 2 * SPAN * SPAN
    assert found.low_m2 == pytest.approx(area * DEFAULT_THRESHOLDS["formwork_ratio_low_default"])
    assert found.high_m2 == pytest.approx(area * DEFAULT_THRESHOLDS["formwork_ratio_high_default"])
    assert "（既定）" in found.evidence


def test_answers_resolve_or_go_stale_and_small_items_proceed_with_the_recommendation():
    members, floors = building()
    # 1 階の床を全部消し、2 階に小さな穴（24㎡・型枠 19.2㎡）を作った建物
    members = without(without(members, "S-1F-"), "S-2F-1-0")
    members.append(dict(id="part", floor_id="2F", type="SLB", width=SPAN, depth=SPAN - 4.0, height=0.15,
                        pos_x=1.5 * SPAN, pos_y=(SPAN - 4.0) / 2, pos_z=-0.075, adopted=1.0))
    first_key = "floor_coverage:0.000"
    probe, _ = floor_coverage(members, floors, thresholds_from({}))
    first = next(s for s in probe if s.key == first_key)
    # 人の答え（1 階は別途）と、人が直した区切りの値（推奨で進める小ささ 30㎡）
    settings = {"watch_answers": {first_key: {"answer": "separate", "fingerprint": first.fingerprint},
                                  "threshold:small_m2": {"answer": 30}}}
    thresholds = thresholds_from(settings)
    suspicions, checks = floor_coverage(members, floors, thresholds)
    summary = summarize(suspicions, checks, settings, thresholds)
    rows = {r["location"]["floors"][0]: r for r in summary["suspicions"]}
    assert rows["1F"]["state"] == "answered" and rows["1F"]["resolved"]
    assert summary["conditions"] and "別途" in summary["conditions"][0]
    assert rows["2F"]["state"] == "auto" and rows["2F"]["chosen"] == "void"   # 小さいものは推奨で進める
    assert summary["totals"]["unresolved"] == 0
    assert summary["totals"]["flagged_high_m2"] > 0 and summary["totals"]["unresolved_high_m2"] == 0
    stale_settings = {"watch_answers": {first_key: {"answer": "separate", "fingerprint": "old"}}}
    stale = summarize(suspicions, checks, stale_settings, thresholds_from(stale_settings))
    assert {r["location"]["floors"][0]: r["state"] for r in stale["suspicions"]}["1F"] == "stale"


def test_human_threshold_overrides_apply_only_within_bounds():
    values = thresholds_from({"watch_answers": {
        "threshold:flag_min_m2": {"answer": 50},
        "threshold:flag_fraction": {"answer": 7},        # 範囲の外
        "threshold:unknown": {"answer": 1},
        "threshold:small_m2": {"answer": True},          # 数でない
    }})
    assert values["flag_min_m2"] == 50
    assert values["flag_fraction"] == DEFAULT_THRESHOLDS["flag_fraction"]
    assert values["small_m2"] == DEFAULT_THRESHOLDS["small_m2"]
    assert "unknown" not in values


def test_areas_skipped_at_import_count_as_covered_and_are_named_in_the_evidence():
    """取込で吹抜などとして飛ばした区画の面積は覆う側に数える（位置は残していないので面積で足す）"""
    members, floors = building()
    missing_one = without(members, "S-2F-1-0")
    suspicions, _ = floor_coverage(missing_one, floors, thresholds_from({}), explained={"2F": SPAN * SPAN})
    assert suspicions == []
    notes = {"1F": "取込の記録: 梁で閉じない区画 2 件 約 72㎡（建物の外を含む）"}
    suspicions, _ = floor_coverage(without(members, "S-1F-"), floors, thresholds_from({}), notes=notes)
    assert "取込の記録" in suspicions[0].evidence


def test_one_story_model_with_its_slab_on_top_compares_only_the_top():
    """1 つの階に柱とその上の床板を入れた模型（基準の 157 部材の形）。柱の下端の高さには床の部材が無いので比べない"""
    floors = [{"id": "2F", "name": "2F", "elevation": 3.5}]
    members = [dict(id=f"C{i}{j}", floor_id="2F", type="COL", width=0.6, depth=0.6, height=3.5,
                    pos_x=i * SPAN, pos_y=j * SPAN, pos_z=1.75) for i in range(4) for j in range(3)]
    members += [dict(id=f"S{i}{j}", floor_id="2F", type="SLB", width=SPAN, depth=SPAN, height=0.18,
                     pos_x=(i + 0.5) * SPAN, pos_y=(j + 0.5) * SPAN, pos_z=3.41, adopted=28.8)
                for i in range(3) for j in range(2)]
    members += [dict(id=f"G{j}", floor_id="2F", type="GIR", width=3 * SPAN, depth=0.4, height=0.8,
                     pos_x=1.5 * SPAN, pos_y=j * SPAN, pos_z=3.1) for j in range(3)]
    suspicions, checks = run(members, floors)
    assert suspicions == []
    results = {c["target"]: c["result"] for c in checks}
    assert results == {"2F（高さ 3.50m）": "skipped", "2F（高さ 7.00m）": "ok"}
    # 上の床板を抜けば、柱の上端の高さで気づく
    suspicions, _ = run([m for m in members if not m["id"].startswith("S")], floors)
    assert [s.location["level_m"] for s in suspicions] == [7.0]


def footing_stubs(nx=3, ny=2, depths=(0.75, 2.04), top=-0.3):
    """基礎の上に立つ柱型（下端が基礎の天端・上端は 1 階の床の少し下）と基礎（FND）。深さは升目の位置で交互に変える"""
    members = []
    for i in range(nx + 1):
        for j in range(ny + 1):
            bottom = -depths[(i + j) % len(depths)]
            members.append(dict(id=f"K-{i}-{j}", floor_id="1F", type="COL", width=0.8, depth=0.8, height=top - bottom,
                                pos_x=i * SPAN, pos_y=j * SPAN, pos_z=(top + bottom) / 2))
            members.append(dict(id=f"D-{i}-{j}", floor_id="1F", type="FND", width=2.4, depth=2.4, height=1.0,
                                pos_x=i * SPAN, pos_y=j * SPAN, pos_z=bottom - 0.5))
    return members


def foundation_beams(nx=3, ny=2, top=0.0, floor_id="1F"):
    return [dict(id=f"FG-{floor_id}-{j}", floor_id=floor_id, type="FGB", width=nx * SPAN, depth=0.5, height=1.8,
                 pos_x=nx * SPAN / 2, pos_y=j * SPAN, pos_z=top - 0.9) for j in range(ny + 1)]


def test_foundation_only_project_raises_nothing():
    """基礎だけの案件（柱型・基礎・基礎梁だけで床板が無い・上の階は空）。深さの違う基礎の天端や柱型の上端を
    「床が足りない」としない（2026-11-12 公開環境の基礎だけの 2 案件で、約 8,600〜11,500㎡ の疑いを出していた）"""
    floors = [{"id": "1F", "name": "1F", "elevation": 0.0}, {"id": "2F", "name": "2F", "elevation": 10.0},
              {"id": "3F", "name": "3F", "elevation": 13.0}]
    members = footing_stubs() + foundation_beams()
    # 一部が深い（ピットの区画）。柱型の上端と基礎梁の天端が -1.39m
    members += [dict(id=f"P-{i}", floor_id="1F", type="COL", width=0.8, depth=0.8, height=0.65,
                     pos_x=(i % 2) * SPAN + 30.0, pos_y=(i // 2) * SPAN, pos_z=-1.715) for i in range(4)]
    members += [dict(id=f"PF-{i}", floor_id="1F", type="FND", width=2.4, depth=2.4, height=1.0,
                     pos_x=(i % 2) * SPAN + 30.0, pos_y=(i // 2) * SPAN, pos_z=-2.54) for i in range(4)]
    members += [dict(id=f"PG-{j}", floor_id="1F", type="FGB", width=SPAN, depth=0.5, height=1.5,
                     pos_x=33.0, pos_y=j * SPAN, pos_z=-2.14) for j in range(2)]
    suspicions, checks = run(members, floors)
    assert suspicions == []
    assert any("基礎梁だけ" in (c.get("detail") or "") for c in checks)
    # 基礎の天端（柱型の下端）は比べる高さにしない
    assert not [c for c in checks if "-0.75m" in c["target"] or "-2.04m" in c["target"]]


def test_small_foundation_with_a_slab_on_the_ground_raises_nothing():
    """柱が基礎梁の天端より上まで立ち上がる小さな基礎と土間（公開環境の 1 案件の形）"""
    floors = [{"id": "1F", "name": "1F", "elevation": 0.0}]
    members = [dict(id=f"C{i}{j}", floor_id="1F", type="COL", width=0.6, depth=0.6, height=3.0,
                    pos_x=i * SPAN, pos_y=j * SPAN, pos_z=0.0) for i in range(4) for j in range(2)]
    members += foundation_beams(nx=3, ny=1, top=1.18)
    members += [dict(id=f"S{i}", floor_id="1F", type="SLB", width=SPAN, depth=SPAN, height=0.16,
                     pos_x=(i + 0.5) * SPAN, pos_y=0.5 * SPAN, pos_z=0.0, adopted=0.0) for i in range(3)]
    suspicions, _ = run(members, floors)
    assert suspicions == []


def test_footing_stubs_under_a_complete_building_raise_nothing_and_a_missing_first_floor_is_still_found():
    """上の階のある建物に柱型と基礎を足しても、基礎の天端・柱型の上端で気づきすぎない。1 階の床を抜けば 1 か所で気づく"""
    members, floors = building(with_foundation=True)
    members += footing_stubs()
    suspicions, checks = run(members, floors)
    assert suspicions == [] and not [c for c in checks if c["result"] == "suspect"]
    suspicions, _ = run(without(members, "S-1F-"), floors)
    assert [s.location["floors"] for s in suspicions] == [["1F"]]
    assert suspicions[0].convention == 13


def test_zero_minimum_area_override_does_not_break_the_watch():
    """人が「気づく最小の面積」を 0 にしても、柱の無い高さで止まらない"""
    members, floors = building(with_foundation=True)
    suspicions, checks = floor_coverage(without(members, "S-1F-"), floors,
                                        thresholds_from({"watch_answers": {"threshold:flag_min_m2": {"answer": 0}}}))
    assert [s.location["floors"] for s in suspicions] == [["1F"]]
    assert any(c["result"] == "skipped" for c in checks)
