"""質問の一覧（C4・条件 2・2026-11-22）。

- 今ある入口の結果に、聞く順の 7 段と段 5 の部材の順（基礎 → 基礎梁 → 柱 → 梁 → 床板 → 壁）を付けて並べる
- 新しい判定はしない（写すだけ）。同じ問いを 2 回出さない。推奨の無い問いは推奨なしのまま
- 段の表に無い見張りの種類・読めなかった入口は黙って捨てずに残す
- 読むだけ（案件の設定を書かない）。他社の案件は 404
"""
from __future__ import annotations

from uuid import uuid4

from src.db.models import Floor, Member, Project
from src.services.calculation_constants import QUANTITY_OPTION_LABELS, QUANTITY_OPTION_TITLES
from src.services.question_list import STAGES, build_question_list


def _readiness(items=(), issues=(), can_approve=True, blockers=0):
    return {"items": list(items),
            "calculation_scope": {"issues": list(issues), "summary": {"blockers": blockers}},
            "summary": {"can_approve": can_approve}}


SETTINGS_ITEM = {"key": "calculation_settings", "level": "ok", "label_ja": "積算の設定", "hint_ja": "既定",
                 "settings": {"structure_type": {"value": "rahmen", "default": "rahmen"},
                              "same_type_order": {"value": "east_west_first", "default": "east_west_first"}}}


def _suspicion(key, kind, *, resolved=False, high=None, recommended=None, options=()):
    return {"key": key, "kind": kind, "title": f"{kind} の疑い", "resolved": resolved, "high_m2": high,
            "low_m2": None, "question": f"{key} を確かめてください", "recommended": recommended,
            "options": [{"value": v, "label": label} for v, label in options]}


def _build(readiness, **kw):
    kw.setdefault("option_titles", QUANTITY_OPTION_TITLES)
    kw.setdefault("option_labels", QUANTITY_OPTION_LABELS)
    return build_question_list(readiness, **kw)


def test_rows_follow_the_seven_stages_and_the_member_order_inside_stage_5():
    readiness = _readiness(items=[
        SETTINGS_ITEM,
        {"key": "calculation_stale", "level": "warning", "label_ja": "再計算が必要です", "hint_ja": "x"},
        {"key": "grid_duplicates", "level": "warning", "label_ja": "通り芯ラベルの重複 1 件", "count": 1},
        {"key": "schedule", "level": "warning", "label_ja": "符号表（断面リスト）が未読込です"},
        {"key": "drawing_stored", "level": "ok", "label_ja": "保管図面 3 件"},
    ])
    watch = {"suspicions": [
        _suspicion("wall_answer_asks:2F", "wall_answer_asks", high=5.0),
        _suspicion("slab_tops:1", "slab_tops", high=50.0),
        _suspicion("floor_fill:1F", "floor_fill", high=1.0),
        _suspicion("lowest_columns:1F", "lowest_columns"),
        _suspicion("beam_tops:2F", "beam_tops", high=9.0),
        _suspicion("expected_equipment", "expected_equipment", recommended="separate",
                   options=[("separate", "別途（型枠に入れない）")]),
        _suspicion("drawing_set:floors", "drawing_set"),
        _suspicion("off_grid_beams:2F", "off_grid_beams"),
        _suspicion("discard_symbols:p3", "discard_symbols"),
        _suspicion("fallback_formula", "fallback_formula"),
    ]}
    body = _build(readiness, watch=watch)
    rows = body["questions"]
    stages = [r["stage"] for r in rows]
    assert stages == sorted(stages)
    by_id = {r["id"]: r for r in rows}
    assert by_id["settings:structure_type"]["stage"] == 1
    assert by_id["readiness:grid_duplicates"]["stage"] == 2
    assert by_id["watch:off_grid_beams:2F"]["stage"] == 2
    assert by_id["watch:drawing_set:floors"]["stage"] == 3
    assert by_id["readiness:schedule"]["stage"] == 4 and by_id["watch:discard_symbols:p3"]["stage"] == 4
    assert by_id["readiness:calculation_stale"]["stage"] == 6 and by_id["watch:fallback_formula"]["stage"] == 6
    assert rows[-1]["id"] == "approval:approve" and rows[-1]["stage"] == 7
    # ok の項目は写さない
    assert "readiness:drawing_stored" not in by_id
    # 段 5 は基礎 → 基礎梁 → 柱 → 梁 → 床板 → 壁（量の多い順ではない）
    stage5 = [r["member"] for r in rows if r["stage"] == 5 and r["member"]]
    assert stage5 == ["foundation", "foundation_beam", "column", "beam", "slab", "wall"]
    assert [s["stage"] for s in body["stages"]] == [s for s, _ in STAGES]
    assert body["summary"]["first_open_stage"] == 1


def test_recommendation_is_copied_and_missing_ones_stay_missing():
    watch = {"suspicions": [
        _suspicion("expected_equipment", "expected_equipment", recommended="separate",
                   options=[("separate", "別途（型枠に入れない）")]),
        _suspicion("slab_tops:1", "slab_tops"),
    ]}
    body = _build(_readiness(items=[SETTINGS_ITEM]), watch=watch)
    by_id = {r["id"]: r for r in body["questions"]}
    assert by_id["watch:expected_equipment"]["recommended"] == "別途（型枠に入れない）"
    assert by_id["watch:slab_tops:1"]["recommended"] is None
    # 構造の種類は既定のまま＝「既定」の状態で、推奨は既定の値（黙って決めない）
    structure = by_id["settings:structure_type"]
    assert structure["state"] == "default" and structure["recommended"] == "ラーメン構造"
    assert body["summary"]["open_without_recommended"] >= 1


def test_settings_chosen_by_the_user_are_done():
    body = _build(_readiness(items=[SETTINGS_ITEM]), explicit_settings={"structure_type", "same_type_order"})
    by_id = {r["id"]: r for r in body["questions"]}
    assert by_id["settings:structure_type"]["state"] == "done"
    assert by_id["settings:quantity_options"]["state"] == "done"


def test_the_same_question_is_not_listed_twice():
    readiness = _readiness(items=[
        {"key": "calculation_scope", "level": "warning", "label_ja": "確定前の確認 3 件"},
        {"key": "watch_suspicions", "level": "warning", "label_ja": "見落としの疑い 2 件"},
        {"key": "calculation_stale", "level": "warning", "label_ja": "再計算が必要です"},
    ], issues=[
        {"code": "RECALCULATION_REQUIRED", "level": "blocker", "message_ja": "未計算"},
        {"code": "WATCH_SUSPICIONS_UNRESOLVED", "level": "review", "message_ja": "疑い"},
        {"code": "DRAWING_COVERAGE_REVIEW_REQUIRED", "level": "blocker", "message_ja": "頁"},
        {"code": "INPUT_REVIEW_REQUIRED", "level": "review", "member_name": "G1", "message_ja": "確認が要る", "hint_ja": "h"},
        {"code": "INPUT_REVIEW_REQUIRED", "level": "review", "member_name": "G2", "message_ja": "確認が要る", "hint_ja": "h"},
        {"code": "FORMULA_FALLBACK", "level": "review", "member_name": "S1", "message_ja": "代わりの式", "hint_ja": "h"},
    ], can_approve=False, blockers=2)
    coverage = {"required": True, "is_confirmed": False, "summary": {"unresolved_page_count": 4},
                "issues": ["図面未確認 4頁"]}
    body = _build(readiness, coverage=coverage)
    ids = [r["id"] for r in body["questions"]]
    assert len(ids) == len(set(ids))
    for skipped in ("readiness:calculation_scope", "readiness:watch_suspicions", "scope:RECALCULATION_REQUIRED",
                    "scope:WATCH_SUSPICIONS_UNRESOLVED", "scope:DRAWING_COVERAGE_REVIEW_REQUIRED"):
        assert skipped not in ids
    by_id = {r["id"]: r for r in body["questions"]}
    # 部材ごとの確定前の確認は code ごとに 1 行（件数と部材の名前）
    review = by_id["scope:INPUT_REVIEW_REQUIRED"]
    assert review["stage"] == 5 and review["count"] == 2 and "G1・G2" in review["detail"]
    assert by_id["scope:FORMULA_FALLBACK"]["stage"] == 6
    assert by_id["coverage:pages"]["stage"] == 3 and by_id["coverage:pages"]["count"] == 4
    approval = by_id["approval:approve"]
    assert approval["state"] == "open" and approval["count"] == 2 and approval["level"] == "blocker"


def test_unknown_watch_kind_and_failed_sources_are_kept_not_dropped():
    watch = {"failed_watches": [{"watch": "floor_fill", "label": "床の候補"}],
             "suspicions": [_suspicion("new_kind:1", "new_kind", high=3.0)]}
    failed = [{"source": "walls", "label_ja": "壁の質問", "error": "RuntimeError"}]
    body = _build(_readiness(), watch=watch, failed_sources=failed)
    by_id = {r["id"]: r for r in body["questions"]}
    assert by_id["watch:new_kind:1"]["stage"] == 5 and by_id["watch:new_kind:1"]["member"] == "other"
    assert body["unmapped_kinds"] == ["new_kind"]
    assert "床の候補" in by_id["watch:failed"]["detail"]
    assert body["failed_sources"] == failed


def test_wall_sections_and_floor_heights_and_reading_entry():
    walls = {"rows": [{"state": "unanswered", "recommended": {"kind": "full"}, "answer": None},
                      {"state": "built", "recommended": {"kind": "full"}, "answer": {"kind": "koshi"},
                       "differs": True},
                      {"state": "built", "recommended": None, "answer": {"kind": "full"}}]}
    body = _build(_readiness(), walls=walls, floors_without_height=["1F", "2F"])
    by_id = {r["id"]: r for r in body["questions"]}
    wall = by_id["walls:sections"]
    assert wall["count"] == 2 and wall["state"] == "open" and wall["recommended"] == "軸組図の下書き 1 区間"
    assert by_id["floors:story_height"]["stage"] == 1 and by_id["floors:story_height"]["count"] == 2
    reading = by_id["reading:floors"]
    assert reading["state"] == "info" and reading["count"] is None and reading["target"] == "reading_review"
    # 解いた見張り・答えた壁は「済」で、開いている数に入れない
    done = _build(_readiness(), walls={"rows": [walls["rows"][2]]})
    assert {r["id"]: r for r in done["questions"]}["walls:sections"]["state"] == "done"


def test_detail_is_text_only_never_the_location_dict():
    # 2026-11-22 実画面: 問いの文が無い見張りの行で、位置の dict（{}）が説明に入り、画面が落ちた（React #31）
    watch = {"suspicions": [{**_suspicion("pickup:1", "slab_tops", resolved=True), "question": None, "location": {}},
                            {**_suspicion("slab_tops:2", "slab_tops"), "question": "", "location": {"floor": "2F"}}]}
    body = _build(_readiness(), watch=watch)
    for row in body["questions"]:
        assert row["detail"] is None or isinstance(row["detail"], str), row
        assert row["recommended"] is None or isinstance(row["recommended"], str), row
        assert isinstance(row["title"], str), row


def test_wall_row_is_kept_when_sections_wait_for_a_reread():
    # 2026-11-22 実画面: 写しのままでは壁の帯が読み直し待ちで区間が 0 行。一覧から壁の行が消えた（黙って隠す）
    walls = {"rows": [], "summary": {"pending_drawings": 1}}
    wall = {r["id"]: r for r in _build(_readiness(), walls=walls)["questions"]}["walls:sections"]
    assert wall["state"] == "open" and "壁の帯の読み直しが要る図面 1 件" in wall["detail"]
    assert wall["target"] == "wall_questions"
    rows = [{"state": "built", "recommended": None, "answer": {"kind": "full"}}]
    wall = {r["id"]: r for r in _build(_readiness(), walls={"rows": rows, "summary": {"pending_drawings": 2}})
            ["questions"]}["walls:sections"]
    assert wall["state"] == "open" and "壁の帯の読み直しが要る図面 2 件" in wall["detail"]
    assert not [r for r in _build(_readiness(), walls={"rows": [], "summary": {"pending_drawings": 0}})["questions"]
                if r["source"] == "walls"]


def test_approved_project_says_done():
    body = _build(_readiness(), approved=True)
    assert body["questions"][-1]["state"] == "done"


def test_old_scope_keeps_each_missing_dimension_with_its_own_member():
    issues = [{"code": "MISSING_REQUIRED_DIMENSIONS", "member_name": name, "hint_ja": hint, "level": "blocker"}
              for name, hint in (("C1", "幅が不足"), ("C2", "高さが不足"))]
    rows = [r for r in _build(_readiness(issues=issues))["questions"] if r["source"] == "scope"]
    assert [(r["title"], r["detail"], r["target"]) for r in rows] == [
        ("C1 の寸法不足", "幅が不足", "approval"), ("C2 の寸法不足", "高さが不足", "approval")]
    assert len({r["id"] for r in rows}) == 2


def test_different_review_reasons_are_not_presented_as_common_to_all():
    issues = [{"code": "INPUT_REVIEW_REQUIRED", "member_name": name, "hint_ja": hint, "level": "blocker"}
              for name, hint in (("C1", "幅が未入力"), ("C2", "高さが未入力"))]
    row, = [r for r in _build(_readiness(issues=issues))["questions"] if r["source"] == "scope"]
    assert "C1・C2" in row["detail"] and "部材ごと" in row["detail"] and "未入力" not in row["detail"]


# ---------------------------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------------------------
async def test_missing_dimensions_group_by_floor_member_and_missing_fields(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = Project(id=uuid4(), name="寸法不足の確認", organization_id=test_organization.id,
                      created_by=test_user.id, settings={})
    lower = Floor(id=uuid4(), project_id=project.id, name="1階", elevation=0)
    upper = Floor(id=uuid4(), project_id=project.id, name="2階", elevation=3)
    async_db_session.add_all([project, lower, upper])
    for index, (floor, kind, width, height) in enumerate([
        (lower, "COL", 1, 0), (lower, "COL", 1, 0), (lower, "COL", 0, 1),
        (upper, "COL", 1, 0), (lower, "WAL", 1, 0), (upper, "COL", 1, 1), (upper, "STR", 0, 0),
    ]):
        async_db_session.add(Member(id=uuid4(), floor_id=floor.id, name="C1", type=kind,
                                    width=width, depth=1, height=height, pos_x=2 * index, pos_y=0, pos_z=1))
    await async_db_session.commit()
    result = await client.get(f"/api/projects/{project.id}/questions", cookies=auth_cookies)
    assert result.status_code == 200, result.text
    rows = [q for q in result.json()["questions"] if q["key"] == "MISSING_REQUIRED_DIMENSIONS"]
    assert len(rows) == len({q["id"] for q in rows}) == 5
    assert all(q["target"] == "reading_review" and q["stage"] == 5 and q["level"] == "blocker" for q in rows)
    assert {(q["target_key"], q["title"], q["detail"].split("が未入力")[0], q["count"]) for q in rows} == {
        (str(lower.id), "1階　柱　C1 の寸法不足", "高さ", 2),
        (str(lower.id), "1階　柱　C1 の寸法不足", "幅", 1),
        (str(lower.id), "1階　壁　C1 の寸法不足", "高さ", 1),
        (str(upper.id), "2階　柱　C1 の寸法不足", "高さ", 1),
        (str(upper.id), "2階　階段　C1 の寸法不足", "幅、高さ、段数、蹴上、踏面", 1),
    }
    assert "プロパティ" in next(q for q in rows if "階段" in q["title"])["detail"]


async def test_get_reads_without_writing_and_hides_other_organizations(
        client, async_db_session, test_organization, test_user, auth_cookies, other_organization, other_user):
    db = async_db_session
    project = Project(id=uuid4(), name="質問の一覧", organization_id=test_organization.id, created_by=test_user.id,
                      settings={"structure_type": "wall"})
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    stranger = Project(id=uuid4(), name="他社", organization_id=other_organization.id, created_by=other_user.id,
                       settings={})
    db.add_all([project, floor, stranger])
    await db.commit()
    before = dict(project.settings)

    response = await client.get(f"/api/projects/{project.id}/questions", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    body = response.json()
    by_id = {r["id"]: r for r in body["questions"]}
    assert by_id["settings:structure_type"]["state"] == "done"
    assert "壁式構造" in by_id["settings:structure_type"]["detail"]
    assert by_id["floors:story_height"]["count"] == 1
    assert by_id["readiness:members"]["stage"] == 5 and by_id["readiness:members"]["level"] == "error"
    assert body["failed_sources"] == [] and body["unmapped_kinds"] == []
    await db.refresh(project)
    assert project.settings == before and project.calculation_stale_reason is None

    assert (await client.get(f"/api/projects/{stranger.id}/questions", cookies=auth_cookies)).status_code == 404
    assert (await client.get(f"/api/projects/{project.id}/questions")).status_code == 401


def test_upper_floor_slab_candidates_sit_with_the_slabs():
    """床の候補のうち上の階の梁で閉じた区画（location.basis＝beams・2026-11-22）は「床板」の順。1 階の床は「基礎梁」の順"""
    upper = _suspicion("floor_fill:3.500", "floor_fill", high=1.0)
    upper["location"] = {"level_m": 3.5, "basis": "beams"}
    lowest = _suspicion("floor_fill:0.000", "floor_fill", high=1.0)
    lowest["location"] = {"level_m": 0.0}
    rows = {r["id"]: r for r in _build(_readiness(items=[SETTINGS_ITEM]), watch={"suspicions": [upper, lowest]})["questions"]}
    assert rows["watch:floor_fill:3.500"]["member"] == "slab"
    assert rows["watch:floor_fill:0.000"]["member"] == "foundation_beam"


def _slab_settings_item(members):
    return {**SETTINGS_ITEM, "settings": {**SETTINGS_ITEM["settings"],
                                          "slab_beam_contact": {"value": "deduct", "default": "deduct"}},
            "slab_beam_contact_members": members}


def test_slab_beam_contact_is_asked_only_when_the_project_has_slabs_on_ground_and_foundation_beams():
    """土間と基礎梁の両方がある案件だけ「土間は基礎梁の後に打ちますか」を段 5 の基礎梁で聞く（2026-11-24・問 C-008）"""
    body = _build(_readiness(items=[_slab_settings_item({"slabs": 2, "beams": 26})]))
    row = {r["id"]: r for r in body["questions"]}["settings:slab_beam_contact"]
    assert row["stage"] == 5 and row["member"] == "foundation_beam" and row["state"] == "default"
    assert row["count"] == 2 and "土間 2 枚・基礎梁 26 本" in row["detail"]
    assert row["recommended"] == QUANTITY_OPTION_LABELS["slab_beam_contact"]["deduct"]
    assert row["target"] == "calculation_settings" and row["target_key"] == "slab_beam_contact"
    # 選んだら済み
    done = _build(_readiness(items=[_slab_settings_item({"slabs": 2, "beams": 26})]),
                  explicit_settings={"slab_beam_contact"})
    assert {r["id"]: r for r in done["questions"]}["settings:slab_beam_contact"]["state"] == "done"
    # どちらかが無い案件では聞かない（積算の設定の行には残る）
    quiet = _build(_readiness(items=[_slab_settings_item(None)]))
    ids = {r["id"] for r in quiet["questions"]}
    assert "settings:slab_beam_contact" not in ids and "settings:quantity_options" in ids


def test_unconfirmed_equipment_is_listed_under_foundations():
    item = _suspicion("equipment_review", "equipment_review")
    body = _build(_readiness(), watch={"suspicions": [item]})
    row, = [r for r in body["questions"] if r["id"] == "watch:equipment_review"]
    assert (row["stage"], row["member"], row["state"]) == (5, "foundation", "open")
    assert not body["unmapped_kinds"]
