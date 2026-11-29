"""分からない値は仮で進める（2026-11-29 板 T-X0 の (2)・決定 22・判断表 ER-GEN-17）。

見送りの理由（quantity_validation.evidence_quantity_errors）がある部材も、その部材自身が値を持たない種類（天端を読めない
まま 0・位置を読めないまま仮に置いた・値の契約で寸法が不明）でなければ、今の値で仮に計算し、仮の印（calculation_status
"provisional"・needs_review・根拠の文）を付けて合計に入れる。仮が残る間は帳票を確定（complete）にしない。
仮でない部材は、変更前と同じ隣で計算する（値が 1 つも変わらない）。仮の部材は、原図との対応が未解決の部材の形も隣に
含めて計算する。値を持たない種類の部材自身は今までどおり外す（NULL・excluded）。
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import text
from test_quantity_safety_gate import member
from test_unknown_top_gate import boxed, estimation, estimation_db, unknown  # noqa: F401  (estimation は fixture)
from test_unplaced_position_gate import unplaced
from test_value_contract_gate import too_long

from src.services.quantity_validation import (
    DEPENDENT_EVIDENCE_PENDING,
    FLOOR_EVIDENCE_PENDING,
    MEMBER_EVIDENCE_PENDING,
    PROVISIONAL_NOTE,
    PROVISIONAL_PENDING,
    UNKNOWN_TOP_PENDING,
    UNPLACED_PENDING,
    VALUE_UNKNOWN_PENDING,
    quantity_status,
)
from tests.test_input_evidence_integration import _get, _resolve, client, evidence_project  # noqa: F401

UNRESOLVED = {"input_evidence": {"unresolved_fields": ["depth(平面もう一辺)"]}}
SETTLED = {"input_evidence": {"unresolved_fields": []}}
F1, F2 = uuid4(), uuid4()


@pytest.fixture(autouse=True)
def no_page_inventory(monkeypatch):
    async def passthrough(db, project_id, completion):
        return completion

    monkeypatch.setattr("src.services.drawing_coverage_review.apply_project_coverage", passthrough)


def project(*, resolved: bool):
    """1 階: 原図との対応が未解決の壁 W1 と、W1 に突き当たる壁 W2・離れた壁 W3。
    2 階（高さ 10m）: 互いに突き当たる壁 W8・W9 と離れた柱 C9（未解決に接しない・依存しない）。resolved なら W1 の未解決が無い"""
    ids = project.ids

    def wall(name, floor, width, depth, x, y, elevation=0.0, **changes):
        return boxed(member(id=ids[name], type="WAL", name=name, floor_id=floor, width=width, depth=depth, height=3.0,
                            pos_x=x, pos_y=y, pos_z=1.5, **changes), elevation=elevation)

    return [
        wall("W1", F1, 5.0, 0.2, 2.8, 0.0, ai_extracted=SETTLED if resolved else UNRESOLVED),
        wall("W2", F1, 0.2, 5.0, 2.8, 2.6),
        wall("W3", F1, 5.0, 0.2, 30.0, 30.0),
        wall("W8", F2, 5.0, 0.2, 2.8, 0.0, elevation=10.0),
        wall("W9", F2, 0.2, 5.0, 2.8, 2.6, elevation=10.0),
        boxed(member(id=ids["C9"], type="COL", name="C9", floor_id=F2, width=0.6, depth=0.6, height=3.0,
                     pos_x=20.0, pos_y=20.0, pos_z=1.5), elevation=10.0),
    ]


project.ids = {name: uuid4() for name in ("W1", "W2", "W3", "W8", "W9", "C9")}


async def run(service, rows):
    db = estimation_db(rows)
    service.OpeningProcessingService.log_calculation_reason.reset_mock()
    result = await service.EstimationService.calculate_project(db, uuid4())
    updates = {}
    for call in db.execute.call_args_list:
        sql = str(call.args[0])
        if "UPDATE members SET" in sql:
            updates[str(call.args[1]["mid"])] = (sql, call.args[1])
    logged = {}
    for call in service.OpeningProcessingService.log_calculation_reason.call_args_list:
        logged.setdefault(str(call.kwargs["member_id"]), []).append(call.kwargs)
    return result, {r["member_name"]: r for r in result["results"]}, updates, logged


def test_one_rule_decides_calculated_provisional_and_excluded():
    assert quantity_status([], [], []) == "calculated"
    assert quantity_status(["見送りの文"], [], []) == "provisional"
    assert quantity_status(["見送りの文"], [], [], no_value=True) == "excluded"
    assert quantity_status(["見送りの文"], ["width"], []) == "excluded"
    assert quantity_status(["見送りの文"], [], ["保存された数量がありません"]) == "excluded"
    assert quantity_status([], [], ["保存された数量がありません"]) == "excluded"


async def test_an_unresolved_member_and_its_floor_are_calculated_provisionally(estimation):  # noqa: F811
    result, by_name, updates, logged = await run(estimation, project(resolved=False))
    ids = project.ids
    for name in ("W1", "W2", "W3"):
        row = by_name[name]
        assert row["calculation_status"] == "provisional", name
        assert not row["has_error"] and row["net_area"] > 0 and row["adopted_area"] > 0, name
        assert row["concrete_volume"] > 0, name
        assert row["reasons"][0].startswith(PROVISIONAL_PENDING), name
        sql, params = updates[str(ids[name])]
        # 値を保存し（NULL にしない）、確かめ待ちの印を立てる。人の理由は上書きしない。形の計算 B の値は触らない
        assert "needs_review = TRUE" in sql and "formwork_area = :fw" in sql and "NULL" not in sql, name
        assert "review_source = 'human'" in sql and "formwork_area_sfcgal" not in sql, name
        assert params["fw"] == params["ea"] == row["net_area"] and params["cv"] == row["concrete_volume"], name
        assert params["reason"].startswith(PROVISIONAL_PENDING), name
        # 根拠を残す（積算式の根拠として。失敗の根拠にしない）
        assert {item["calculation_type"] for item in logged[str(ids[name])]} == {"formwork"}, name
        assert logged[str(ids[name])][0]["reasoning"].startswith(PROVISIONAL_PENDING), name
    assert MEMBER_EVIDENCE_PENDING in by_name["W1"]["reasons"][0]
    assert FLOOR_EVIDENCE_PENDING in by_name["W3"]["reasons"][0]
    for name in ("W8", "W9", "C9"):
        assert by_name[name]["calculation_status"] == "calculated", name
        assert not by_name[name]["reasons"][0].startswith(PROVISIONAL_PENDING), name
    assert result["completion"] == dict(status="partial", calculated_count=6, excluded_count=0,
                                        unconfirmed_count=result["completion"]["unconfirmed_count"],
                                        provisional_count=3)
    # 前は 1 階の 3 部材が外れ、合計に入らなかった。今は仮の値で合計に入る
    summary = estimation.build_summary.call_args.kwargs
    assert {m.name for m in summary["members"]} == {"W1", "W2", "W3", "W8", "W9", "C9"}


async def test_members_that_are_not_provisional_keep_exactly_the_same_values(estimation):  # noqa: F811
    """仮でない部材（未解決に依存しない 2 階の部材）の 4 つの値は、未解決が無い同じ案件の計算と差 0"""
    _held, held, held_updates, _ = await run(estimation, project(resolved=False))
    _clear, clear, clear_updates, _ = await run(estimation, project(resolved=True))
    ids = project.ids
    for name in ("W8", "W9", "C9"):
        assert held[name]["calculation_status"] == clear[name]["calculation_status"] == "calculated", name
        for key in ("gross_area", "deduction", "net_area", "adopted_area", "area_source", "concrete_volume"):
            assert held[name][key] == clear[name][key], (name, key)
        held_sql, held_params = held_updates[str(ids[name])]
        clear_sql, clear_params = clear_updates[str(ids[name])]
        assert held_sql == clear_sql and "formwork_area_sfcgal" not in held_sql, name
        # formwork_area・concrete_volume・effective_area（保存する値）と、形の計算 B の値（上の UPDATE が触らない）
        assert (held_params["fw"], held_params["cv"], held_params["ea"]) == \
               (clear_params["fw"], clear_params["cv"], clear_params["ea"]), name
    # 2 階の壁 W9 は W8 との接続を引いている（隣がある計算で差 0 を見ている）
    _alone, alone, _, _ = await run(estimation, [row for row in project(resolved=True) if row.name == "W9"])
    assert held["W9"]["net_area"] < alone["W9"]["net_area"]


async def test_a_provisional_member_sees_the_unresolved_shape_as_its_neighbor(estimation):  # noqa: F811
    """仮の部材は、今の値の一番確からしい形として、未解決の部材の形も隣に含める（未解決が解けた時と同じ値になる）"""
    _held, held, _, _ = await run(estimation, project(resolved=False))
    _clear, clear, _, _ = await run(estimation, project(resolved=True))
    _alone, alone, _, _ = await run(estimation, [row for row in project(resolved=True) if row.name == "W2"])
    for name in ("W1", "W2", "W3"):
        assert held[name]["calculation_status"] == "provisional", name
        assert clear[name]["calculation_status"] == "calculated", name
        for key in ("gross_area", "deduction", "net_area", "adopted_area", "concrete_volume"):
            assert held[name][key] == clear[name][key], (name, key)
    # W2 は未解決の W1 に突き当たる。W1 の形を隣に入れたので、隣の無い W2 より接続の分だけ少ない
    assert held["W2"]["net_area"] < alone["W2"]["net_area"]


@pytest.mark.parametrize("kind", ["unknown_top", "unplaced", "size_unknown"])
async def test_members_without_their_own_value_are_still_left_out(estimation, kind):  # noqa: F811
    """値を持たない 3 種類の部材自身は今までどおり外す（NULL・excluded）。それに依存して待つ部材は仮に計算する"""
    if kind == "unknown_top":
        source = boxed(unknown())
        dependent = boxed(member(type="WAL", name="W1", floor_id=source.floor_id, width=5.0, depth=0.2,
                                 height=3.0, pos_x=2.8, pos_y=0.0, pos_z=1.5))
        own, waits = UNKNOWN_TOP_PENDING, DEPENDENT_EVIDENCE_PENDING
    elif kind == "unplaced":
        source = boxed(unplaced())
        dependent = boxed(member(type="WAL", name="W1", floor_id=source.floor_id, width=5.0, depth=0.2,
                                 height=3.0, pos_x=20.0, pos_y=20.0, pos_z=1.5))
        own, waits = UNPLACED_PENDING, FLOOR_EVIDENCE_PENDING
    else:
        source = boxed(too_long())
        dependent = boxed(member(type="WAL", name="W1", floor_id=source.floor_id, width=5.0, depth=0.2,
                                 height=3.0, pos_x=400.0, pos_y=20.0, pos_z=1.5))
        own, waits = VALUE_UNKNOWN_PENDING, FLOOR_EVIDENCE_PENDING
    result, by_name, updates, _ = await run(estimation, [source, dependent])
    left = by_name[source.name]
    assert left["calculation_status"] == "excluded" and left["has_error"], kind
    assert left["adopted_area"] == 0 and left["area_source"] == "excluded", kind
    assert any(own in reason for reason in left["reasons"]), kind
    assert not any(reason.startswith(PROVISIONAL_PENDING) for reason in left["reasons"]), kind
    sql, _params = updates[str(source.id)]
    assert "formwork_area = NULL" in sql and "concrete_volume = NULL" in sql and "effective_area = NULL" in sql, kind
    waiting = by_name["W1"]
    assert waiting["calculation_status"] == "provisional" and not waiting["has_error"], kind
    assert waiting["reasons"][0].startswith(PROVISIONAL_PENDING + waits), kind
    assert waiting["net_area"] > 0 and "NULL" not in updates[str(dependent.id)][0], kind
    assert result["completion"]["excluded_count"] == 1 and result["completion"]["provisional_count"] == 1, kind
    assert result["completion"]["status"] == "partial", kind


# --- 保存値を読む側（集計・底受け・帳票） ---

def held_rows():
    blocked = member(type="FND", name="F-AMB", width=1.6, depth=1.6, height=0.45, ai_extracted=UNRESOLVED,
                     formwork_area=2.0, formwork_area_sfcgal=2.0, concrete_volume=0.5)
    same_floor = member(name="C-SAME", floor_id=blocked.floor_id, formwork_area=3.0, formwork_area_sfcgal=3.0,
                        concrete_volume=0.25)
    # 値の無い部材（前の積算が外した）は、見送りの理由があっても今までどおり外す
    unsaved = member(name="C-NULL", floor_id=blocked.floor_id, formwork_area=None, formwork_area_sfcgal=None,
                     concrete_volume=None)
    other = member(name="OTHER-FLOOR", type="WAL", formwork_area=7.0, formwork_area_sfcgal=7.0, concrete_volume=0.125)
    return [blocked, same_floor, unsaved, other]


async def test_the_saved_reader_counts_provisional_members_in_the_total():
    from src.services.calculation_service import CalculationService

    rows = held_rows()
    db = AsyncMock()
    db.execute.return_value = SimpleNamespace(fetchall=lambda: rows)
    result = await CalculationService.calculate_project_formwork(db, uuid4(), save_history=False)
    by_name = {item["name"]: item for item in result["details"]}
    assert by_name["F-AMB"]["calculation_status"] == by_name["C-SAME"]["calculation_status"] == "provisional"
    assert (by_name["F-AMB"]["formwork_area"], by_name["C-SAME"]["formwork_area"]) == (2.0, 3.0)
    assert by_name["F-AMB"]["calculation_errors"] == [] and by_name["F-AMB"]["provisional_reasons"]
    assert MEMBER_EVIDENCE_PENDING in by_name["F-AMB"]["provisional_reasons"][0]
    assert FLOOR_EVIDENCE_PENDING in by_name["C-SAME"]["provisional_reasons"]
    assert by_name["C-NULL"]["calculation_status"] == "excluded" and by_name["C-NULL"]["formwork_area"] == 0
    assert by_name["C-NULL"]["area_source"] == "excluded" and by_name["C-NULL"]["calculation_errors"]
    assert by_name["OTHER-FLOOR"]["calculation_status"] == "calculated"
    assert result["total_formwork_area"] == 12.0 and result["total_concrete_volume"] == 0.875
    assert result["by_floor"]["1F"]["formwork"] == 12.0
    assert result["completion"] == dict(status="partial", calculated_count=3, excluded_count=1,
                                        unconfirmed_count=result["completion"]["unconfirmed_count"],
                                        provisional_count=2)
    db.commit.assert_not_called()


async def test_the_bottom_reader_shows_provisional_members():
    from src.services.bottom_formwork import BottomFormworkResponse, bottom_formwork
    from src.services.quantity_read_service import QuantityReadService

    rows = held_rows()
    saved = bottom_formwork("geometry_b", gross=2)
    db = AsyncMock()
    db.execute.side_effect = [
        SimpleNamespace(fetchall=lambda: rows),
        SimpleNamespace(fetchall=lambda: [SimpleNamespace(member_id=r.id, calculation_type="formwork_b",
                                                          bottom_formwork=saved) for r in rows]),
    ]
    result = await QuantityReadService.read_bottom_formwork(db, uuid4())
    by_name = {item["member_name"]: item for item in result["rows"]}
    for name in ("F-AMB", "C-SAME"):
        assert by_name[name]["provisional"] and by_name[name]["bottom_formwork"]["net_area_m2"] == 2, name
    assert not by_name["OTHER-FLOOR"]["provisional"]
    assert by_name["OTHER-FLOOR"]["bottom_formwork"]["net_area_m2"] == 2
    assert by_name["C-NULL"]["bottom_formwork"]["net_area_m2"] is None
    assert by_name["C-NULL"]["bottom_formwork"]["reason_codes"] == ["INPUT_EVIDENCE_UNRESOLVED"]
    assert result["summary"] == dict(known_area_m2=6, total_area_m2=None, unavailable_count=1, member_count=4,
                                     provisional_count=2)
    # 画面の応答の形でも仮の印が落ちない
    response = BottomFormworkResponse.model_validate(result).model_dump()
    assert response["summary"]["provisional_count"] == 2
    assert [row["provisional"] for row in response["rows"]] == [True, True, False, False]
    db.commit.assert_not_called()


def test_the_audit_report_counts_a_provisional_member_and_says_it_is_not_final(monkeypatch):
    from test_audit_report_uncertainty import build, quantity_data, valid_row

    provisional = {**valid_row("geometry_b", 5.0), "member_id": "held", "member_name": "HELD-W1",
                   "calculation_status": "provisional",
                   "provisional_reasons": [FLOOR_EVIDENCE_PENDING],
                   "input_status": {"quantity_blocking": True, "confirmation_required": True, "is_confirmed": False}}
    data = build(monkeypatch, quantity_data([valid_row(), provisional],
                                            completion={"status": "partial", "excluded_count": 0,
                                                        "unconfirmed_count": 1, "provisional_count": 1}))
    row = data["members"][1]
    assert row["adopted_area"] == 5.0 and row["area_source"] == "geometry_b"
    assert row["calculation_status"] == "provisional"
    assert row["basis_lines"][0].startswith(PROVISIONAL_NOTE) and FLOOR_EVIDENCE_PENDING in row["basis_lines"][0]
    assert data["detail_total"] == 17.34
    assert data["completion"]["provisional_count"] == 1 and data["completion"]["status"] == "partial"
    notice = data["report_notice"]
    assert notice["is_partial"] and notice["is_draft"]
    assert "仮の数量を含む部材 1件（確かめ待ち・確定ではありません）" in notice["notice"]


def test_report_rows_and_notice_carry_the_provisional_mark():
    from src.services.evidence_report import is_excluded, report_areas
    from src.services.export_notice import report_notice, row_is_excluded, row_is_provisional, row_review_note

    row = {"member_id": "m", "adopted_area": 5.0, "calculation_status": "provisional", "has_error": False,
           "provisional_reasons": [FLOOR_EVIDENCE_PENDING], "input_status": {"quantity_blocking": True}}
    assert row_is_provisional(row) and not row_is_excluded(row) and not is_excluded(row)
    assert report_areas({"results": [row]}) == {"m": 5.0}
    assert row_review_note(row).startswith(PROVISIONAL_NOTE) and FLOOR_EVIDENCE_PENDING in row_review_note(row)
    # 値の無い未解決の行は今までどおり小計の外
    assert is_excluded({**row, "calculation_status": "excluded"})
    assert is_excluded({"input_status": {"quantity_blocking": True}})
    notice = report_notice({"completion": {"status": "complete", "excluded_count": 0, "unconfirmed_count": 0,
                                           "provisional_count": 2}, "report_status": "approved"})
    assert notice["is_partial"] and notice["is_draft"] and notice["label"] == "未確定／計算済み小計"
    assert "仮の数量を含む部材 2件（確かめ待ち・確定ではありません）" in notice["notice"]
    assert "T-X0" not in notice["notice"]


def test_completion_is_partial_while_provisional_members_remain():
    from src.services.member_input_requirements import calculation_completion

    assert calculation_completion(3, 0, 0, provisional_count=1) == dict(
        status="partial", calculated_count=3, excluded_count=0, unconfirmed_count=0, provisional_count=1)
    assert calculation_completion(3, 0, 0) == dict(
        status="complete", calculated_count=3, excluded_count=0, unconfirmed_count=0, provisional_count=0)


# --- 実の DB と HTTP（積算 → 読む側 → 返事で仮が解ける） ---

async def test_answering_the_unresolved_items_turns_provisional_into_calculated(
    client, auth_cookies, evidence_project, async_db_session,  # noqa: F811
):
    c = evidence_project
    pid = c.project.id
    base = f"/api/projects/{pid}"
    r = await client.post(base + "/estimation/calculate", cookies=auth_cookies)
    assert r.status_code == 200, r.text
    data = r.json()
    assert [row["calculation_status"] for row in data["results"]] == ["provisional", "provisional"]
    assert all(not row["has_error"] and row["adopted_area"] == 2.16 and row["concrete_volume"] == 0.576
               for row in data["results"])
    assert data["summary"]["total_formwork"] == 4.32 and data["summary"]["total_concrete"] == 1.152
    assert data["completion"]["status"] == "partial"
    assert (data["completion"]["provisional_count"], data["completion"]["excluded_count"]) == (2, 0)
    saved = (await async_db_session.execute(text("""
        SELECT m.formwork_area, m.concrete_volume, m.effective_area, m.needs_review, m.review_reason,
               (SELECT array_agg(DISTINCT r.calculation_type) FROM calculation_reasons r WHERE r.member_id = m.id
                  AND r.calculation_type IN ('formwork', 'error')) AS kinds,
               (SELECT bool_or(r.reasoning LIKE :mark) FROM calculation_reasons r WHERE r.member_id = m.id
                  AND r.calculation_type = 'formwork') AS marked
        FROM members m WHERE m.floor_id = :fid ORDER BY m.name
    """), {"fid": c.floor.id, "mark": PROVISIONAL_PENDING + "%"})).all()
    for row in saved:
        assert (row.formwork_area, row.concrete_volume, row.effective_area) == (2.16, 0.576, 2.16)
        assert row.needs_review and row.review_reason.startswith(PROVISIONAL_PENDING)
        assert row.kinds == ["formwork"] and row.marked
    # 読む側（集計・一覧・内訳書の行・底受け）が同じ判定で合計に入れ、確定にしない
    detail = await _get(client, auth_cookies, base + "/calculation")
    listing = await _get(client, auth_cookies, "/api/projects")
    listed = next(p for p in listing["projects"] if p["id"] == str(pid))
    preview = await _get(client, auth_cookies, base + "/export/internal-breakdown/rows")
    bottom = await _get(client, auth_cookies, base + "/quantities/bottom-formwork")
    assert detail["total_formwork_area"] == preview["total_formwork"] == listed["total_formwork_area"] == 4.32
    assert [row["calculation_status"] for row in detail["details"]] == ["provisional", "provisional"]
    assert all(row["provisional_reasons"] and not row["calculation_errors"] for row in detail["details"])
    assert detail["completion"] == listed["completion"] == preview["completion"]
    assert detail["completion"]["provisional_count"] == 2 and detail["completion"]["status"] == "partial"
    assert listed["calculation_status"] == "partial"
    assert preview["report_notice"]["is_partial"] and preview["report_notice"]["is_draft"]
    assert "仮の数量を含む部材 2件" in preview["report_notice"]["notice"]
    # 底受けも未解決として外さない（形の計算の内訳がこの積算では作られないので、値は内訳の無い行として出る）
    assert all("INPUT_EVIDENCE_UNRESOLVED" not in row["bottom_formwork"]["reason_codes"] for row in bottom["rows"])
    assert bottom["summary"]["provisional_count"] == sum(row["provisional"] for row in bottom["rows"])

    # 返事（原図と照合した答え）で未解決が解けると、次の積算で仮が外れる
    for m in c.members:
        await _resolve(client, auth_cookies, m)
    r = await client.post(base + "/estimation/calculate", cookies=auth_cookies)
    assert r.status_code == 200, r.text
    data = r.json()
    assert [row["calculation_status"] for row in data["results"]] == ["calculated", "calculated"]
    assert all(not row["reasons"][0].startswith(PROVISIONAL_PENDING) for row in data["results"])
    assert data["summary"]["total_formwork"] == 4.32
    assert (data["completion"]["provisional_count"], data["completion"]["excluded_count"]) == (0, 0)
    detail = await _get(client, auth_cookies, base + "/calculation")
    assert [row["calculation_status"] for row in detail["details"]] == ["calculated", "calculated"]
    assert detail["completion"]["provisional_count"] == 0
    reasons = (await async_db_session.execute(text(
        "SELECT review_reason FROM members WHERE floor_id = :fid"), {"fid": c.floor.id})).scalars().all()
    assert not any((reason or "").startswith(PROVISIONAL_PENDING) for reason in reasons)


@pytest.fixture(autouse=True)
def _no_work_zone(monkeypatch):
    """偽の DB は現場の決めごとの表を読めないので、工区を分けない案件として流す（板 T-K0・工区の試験は test_work_zones）"""
    monkeypatch.setattr("src.services.work_zones.load_selection", AsyncMock(return_value=(None, None)))
