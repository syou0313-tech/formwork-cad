"""数えすぎの恐れの側（2026-11-14・壁打ちの決め 2・反省の台帳 16）。

答えていない質問のうち、答えるまでの数え方が型枠を多く数えている恐れのある物（底盤の可能性がある床板の底面・基礎梁と床板の
間の床板の底）を、不足の見込みと別の欄に量つきで並べ、帳票の未確定の文と前提のまとめに出す。数量の列は変えない。
"""
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from src.db.models import CalculationReason, Floor, Member, Project
from src.services.bottom_formwork import bottom_formwork
from src.services.export_notice import watch_notice, with_watch_conditions
from src.services.watches.core import Option, Suspicion, summarize, thresholds_from
from src.services.watches.overcount import STALE_NOTE, overcount_premises, overcount_sentence, summarize_overcount


def _relation_row(key="floor_fill:relation:0.000", *, resolved=False, low=50.0, high=652.3, concrete: float | None = 190.5):
    return {"key": key, "kind": "floor_fill", "title": "基礎梁と床板の間（1F・0.24m・基礎梁 134 本）",
            "resolved": resolved, "over_low_m2": low, "over_high_m2": high, "over_note": "基礎梁の上の床板の底",
            "concrete_under_m3": concrete}


def test_base_slab_candidates_are_counted_on_the_overcount_side_with_unknowns():
    candidates = [{"id": "a", "name": "FS65A", "floor_name": "1F", "bottom_m2": 1000.0},
                  {"id": "b", "name": "FS45", "floor_name": "1F", "bottom_m2": 345.5},
                  {"id": "c", "name": "FS1", "floor_name": "1F", "bottom_m2": None}]
    result = summarize_overcount([], candidates)
    (item,) = result["items"]
    assert item["kind"] == "base_slab_candidates" and item["count"] == 3
    assert item["over_low_m2"] == 0.0 and item["over_high_m2"] == 1345.5 and item["unknown_count"] == 1
    assert "底盤の可能性がある床板 3 枚の底面 約1,346㎡ を型枠に数えています（ほか 1 枚は量が分かりません）" in item["detail"]
    assert result["totals"] == {"count": 1, "over_low_m2": 0.0, "over_high_m2": 1345.5, "unknown": 1,
                                "concrete_under_m3": 0.0}
    assert overcount_sentence(result) == "数えすぎの恐れ 約0〜1,346㎡・量の分からない底盤の候補 1枚"


def test_unknown_bottoms_are_not_shown_as_zero():
    """量の分かる床板が 1 枚も無い（未計算・手で固定した部材）時は、量を 0 にせず「分からない」のまま出す（2026-11-14 レビュー・
    未確認を 0 に置き換えない）"""
    from src.services.export_notice import overcount_rows

    result = summarize_overcount([], [{"id": "a", "name": "FS1", "bottom_m2": None},
                                      {"id": "b", "name": "FS2", "bottom_m2": None}])
    (item,) = result["items"]
    assert item["over_high_m2"] is None and item["over_low_m2"] is None and item["unknown_count"] == 2
    assert "約0" not in item["detail"] and "底面の量が分かりません" in item["detail"]
    assert result["totals"]["over_high_m2"] == 0.0 and result["totals"]["unknown"] == 2   # 合計は量の分かる項目だけ
    assert overcount_sentence(result) == "量の分からない底盤の候補 2枚"
    assert overcount_rows({"overcount": result})[0]["amount"] == "量は不明"


def test_zero_amounts_and_answered_questions_leave_no_sentence():
    """量が 0 の時は文を出さない。答えた質問（片付いた）は量が消える"""
    zero = summarize_overcount([_relation_row(resolved=True)], [{"id": "a", "name": "FS1", "bottom_m2": 0.0}])
    assert zero["items"] == [] and overcount_sentence(zero) is None and overcount_premises(zero) == []
    assert overcount_sentence(None) is None and overcount_premises(None) == []


def test_partial_answers_keep_only_the_unanswered_side():
    rows = [_relation_row("floor_fill:relation:0.000", resolved=True),
            _relation_row("floor_fill:relation:4.500", low=0.0, high=12.0, concrete=None),
            {"key": "beam_tops:x", "kind": "beam_tops", "title": "梁の天端", "resolved": False,
             "over_low_m2": None, "over_high_m2": None}]
    result = summarize_overcount(rows, [])
    assert [item["key"] for item in result["items"]] == ["floor_fill:relation:4.500"]
    assert result["totals"]["over_high_m2"] == 12.0 and result["totals"]["concrete_under_m3"] == 0.0
    # 天端の質問は「量の分からない疑い」のまま（ここには入れない・帳票の文で二重に数えない）
    assert all(item["kind"] != "beam_tops" for item in result["items"])


def test_relation_question_states_the_concrete_on_the_other_side():
    result = summarize_overcount([_relation_row()], [])
    (item,) = result["items"]
    assert item["over_low_m2"] == 50.0 and item["over_high_m2"] == 652.3 and item["concrete_under_m3"] == 190.5
    assert item["detail"] == ("基礎梁の上の床板の底 約50〜652㎡ を、答えるまで型枠に数えています"
                              # 190.5 は画面（Math.round）と同じく 191（.5 を偶数に丸める書式で 190 と出し、画面と食い違っていた・
                              # 2026-11-14 レビュー）
                              "（同じ答えでコンクリートが 約191m³ 足りない恐れ）")


def test_stale_projects_show_the_last_calculation_with_a_note():
    """要再計算の時は、量を隠さずに最後の計算の値として出す"""
    result = summarize_overcount([], [{"id": "a", "name": "FS1", "bottom_m2": 20.0}], stale=True)
    assert result["stale"] is True and result["stale_note"] == STALE_NOTE
    assert overcount_sentence(result).endswith("（最後の計算の値）")
    assert overcount_premises(result)[0].endswith("。" + STALE_NOTE)
    assert summarize_overcount([], [], stale=True)["stale"] is False   # 項目が無ければ印も出さない


def test_summarize_keeps_the_overcount_side_apart_from_the_shortfall():
    """疑いの行は数えすぎの側を別の欄に持ち、不足の見込み（low・high・合計）は変わらない"""
    item = Suspicion(key="floor_fill:relation:0.000", kind="floor_fill", title="基礎梁と床板の間", location={},
                     evidence="", low_m2=None, high_m2=None, handling="ask", question="?",
                     options=(Option("fix", "つながる", resolves=True), Option("as_is", "注記どおり", resolves=True)),
                     over_low_m2=85.84, over_high_m2=652.34, over_note="基礎梁の上の床板の底", concrete_under_m3=190.46)
    result = summarize([item], [], {}, thresholds_from({}))
    (row,) = result["suspicions"]
    assert (row["over_low_m2"], row["over_high_m2"], row["concrete_under_m3"]) == (85.8, 652.3, 190.5)
    assert row["low_m2"] is None and row["high_m2"] is None
    assert result["totals"]["unresolved_high_m2"] == 0.0 and result["totals"]["unresolved_unknown"] == 1
    answered = summarize([item], [], {"watch_answers": {item.key: {"answer": "as_is", "fingerprint": ""}}},
                         thresholds_from({}))
    assert summarize_overcount(answered["suspicions"], [])["items"] == []   # 答えると量が消える


def _watch(overcount, totals=None):
    return {"totals": totals or {}, "overcount": overcount, "conditions": [], "suspicions": []}


def test_report_notice_adds_the_overcount_side_and_keeps_the_old_text():
    over = summarize_overcount([], [{"id": "a", "name": "FS1", "bottom_m2": 1345.5}])
    assert watch_notice({"watch": _watch(over)}) == "未確定：数えすぎの恐れ 約0〜1,346㎡（別紙「見張り」）"
    totals = {"unresolved": 2, "unresolved_low_m2": 10.0, "unresolved_high_m2": 30.0, "unresolved_unknown": 1}
    old = "未確定：見落としの疑い 2件・不足の見込み 約10〜30㎡・量の分からない疑い 1件（別紙「見張り」）"
    assert watch_notice({"watch": _watch(summarize_overcount([], []), totals)}) == old
    assert watch_notice({"watch": _watch(over, totals)}) == old.replace("（別紙", "・数えすぎの恐れ 約0〜1,346㎡（別紙")
    # 承認済みの帳票には出さない（未確定の文と同じ）
    assert watch_notice({"watch": _watch(over), "report_status": "approved"}) is None


def test_premises_are_added_before_the_stale_note_and_not_to_approved_reports():
    from src.services.calculation_staleness import STALE_RULE_NOTE

    over = summarize_overcount([], [{"id": "a", "name": "FS1", "bottom_m2": 12.0}])
    notes = with_watch_conditions(["既存の扱い", STALE_RULE_NOTE], _watch(over))
    assert notes[0] == "既存の扱い" and notes[-1] == STALE_RULE_NOTE
    assert notes[1].startswith("未回答の前提（数えすぎの恐れの側）：底盤の可能性がある床板 1 枚の底面 約12㎡")
    assert with_watch_conditions(["既存の扱い"], _watch(over), approved=True) == ["既存の扱い"]


async def test_candidate_bottoms_come_from_the_adopted_calculation(async_db_session, test_organization, test_user):
    """候補の底面の㎡ は、採用値と同じ出所の根拠の底面（底受けの内訳と同じ）。手で固定した・未計算の床板は「分からない」。
    人が底面の扱いを選んだ床板は候補でないので数えない。見張りの結果と積算準備が同じ候補を使う"""
    from src.services.base_slab_candidates import base_slab_candidates_with_bottoms
    from src.services.watches.service import run_watches

    db = async_db_session
    project = Project(id=uuid4(), name="数えすぎの側", organization_id=test_organization.id, created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add_all([project, floor])

    def slab(name, x, **extra):
        return Member(id=uuid4(), floor_id=floor.id, type="SLB", name=name, width=6.0, depth=5.0, height=0.2,
                      pos_x=x, pos_y=0.0, pos_z=0.9, **extra)

    # 候補の理由は「取込で地盤上と判定」。記号 FS の床板は 2026-11-30 から既定で底盤になり候補に出ない（決定 27・
    # test_base_slab_defaults.py）ので、名前は手がかりの無い G1〜G4 にした（試すことは同じ）
    ground = {"on_ground": True}
    calculated = slab("G1", 0, formwork_area_sfcgal=30.0, properties=ground)
    locked = slab("G2", 20, formwork_area=30.0, is_locked=True, properties=ground)   # 手で固定: 底面は分からない
    uncalculated = slab("G3", 40, properties=ground)                                 # 未計算: 分からない
    decided = slab("G4", 60, formwork_area_sfcgal=30.0, bottom_face_policy="include",
                   properties=ground)                                                # 人が選んだ: 候補でない
    plain = slab("S5", 80, formwork_area_sfcgal=30.0)                     # 候補の条件に当たらない
    db.add_all([calculated, locked, uncalculated, decided, plain])
    await db.flush()
    for member in (calculated, decided, plain):
        db.add(CalculationReason(project_id=project.id, member_id=member.id, calculation_type="formwork_b",
                                 rule_applied="test", output_value=30.0,
                                 input_values={"bottom_formwork": bottom_formwork("geometry_b", gross=30.0,
                                                                                   contact=2.5)}))
    await db.commit()

    rows = {c["name"]: c for c in await base_slab_candidates_with_bottoms(db, project.id)}
    assert set(rows) == {"G1", "G2", "G3"}
    assert rows["G1"]["bottom_m2"] == 27.5 and rows["G2"]["bottom_m2"] is None and rows["G3"]["bottom_m2"] is None

    result = await run_watches(db, project)
    (item,) = [i for i in result["overcount"]["items"] if i["kind"] == "base_slab_candidates"]
    assert item["count"] == 3 and item["over_high_m2"] == 27.5 and item["unknown_count"] == 2
    assert result["overcount"]["stale"] is False
    stale = await run_watches(db, SimpleNamespace(id=project.id, settings={},
                                                  calculation_stale_at=datetime.now(timezone.utc)))
    assert stale["overcount"]["stale"] is True
    # 底面の扱いを選ぶと量が消える
    for member in (calculated, locked, uncalculated):
        member.bottom_face_policy = "base"
    await db.commit()
    assert [i for i in (await run_watches(db, project))["overcount"]["items"]
            if i["kind"] == "base_slab_candidates"] == []


def test_report_lines_and_sheet_list_the_overcount_side_apart():
    """別頁・別紙「見張り」にも、不足の見込みと別の行で出す（要再計算なら最後の計算の値と添える）"""
    from openpyxl import Workbook

    from src.services.export_notice import append_watch_sheet, watch_report_lines

    over = summarize_overcount([_relation_row()], [{"id": "a", "name": "FS1", "bottom_m2": 100.0}], stale=True)
    watch = {**_watch(over), "checks": []}
    lines = watch_report_lines({"watch": watch})
    assert lines[1] == ("数えすぎの恐れ：底盤の可能性がある床板（底面の扱いが未回答）（約0〜100㎡・最後の計算の値）未回答。"
                        "底盤の可能性がある床板 1 枚の底面 約100㎡ を型枠に数えています。底盤なら底面は型枠ではありません"
                        "（基準 第4編第2章第2節 2(1)4)②）")
    assert lines[2].startswith("数えすぎの恐れ：基礎梁と床板の間（1F・0.24m・基礎梁 134 本）（約50〜652㎡・最後の計算の値）")
    workbook = Workbook()
    append_watch_sheet(workbook, {"watch": watch})
    rows = [[cell.value for cell in row] for row in workbook["見張り"].iter_rows(min_row=2)]
    assert [row[0] for row in rows] == ["数えすぎの恐れの側", "数えすぎの恐れの側"]
    assert rows[0][4] == "0〜100" and rows[1][4] == "50〜652"
