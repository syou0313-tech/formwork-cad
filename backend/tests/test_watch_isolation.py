"""見張りを 1 つずつ守る（2026-11-21・優先表 C0 (4)）。

`run_watches` は全部の見張りを 1 つの例外処理に包んでいて、1 つの見張りの例外でほかの見張りも止まり、疑いが全部消えていた。
守りたいこと:
- 1 つの見張りが落ちても、ほかの見張りの疑いと確かめた項目は落ちる前と同じに出る
- 前の見張りの結果を使う見張り（床の高さごとの範囲を使う物など）は、前が落ちたら空の結果で「疑いなし」に見せず、流さなかったと残す
- DB を読む見張りが SQL で落ちても、後の DB を読む見張りは動く（接続の取引を壊さない）
- 帳票の未確定の文は、ほかの疑いが無くても、落ちた見張りの名前で未確定にする
"""
from src.services.export_notice import watch_notice
from src.services.watches.core import watch_down_text
from tests.test_watch_api import _project
from src.services.watches.service import run_watches


def _key_set(result):
    return {(c["watch"], c["result"], c["detail"]) for c in result["checks"]}


async def test_a_pure_watch_failure_leaves_the_other_findings_as_they_were(
        async_db_session, test_organization, test_user, monkeypatch):
    from src.services.watches import service

    project = await _project(async_db_session, test_organization, test_user)
    before = await run_watches(async_db_session, project)

    def broken(*args, **kwargs):
        raise ValueError("壊れた見張り")

    monkeypatch.setattr(service, "wall_answer_ask_findings", broken)
    after = await run_watches(async_db_session, project)
    assert "error" not in after
    assert [s["key"] for s in after["suspicions"]] == [s["key"] for s in before["suspicions"]] != []
    assert after["totals"] == before["totals"]
    lost = _key_set(before) - _key_set(after)
    assert {w for w, _, _ in lost} <= {"wall_answer_asks"}
    (added,) = _key_set(after) - _key_set(before)
    assert added[0] == "wall_answer_asks" and added[1] == "skipped" and "ValueError" in added[2]
    assert after["failed_watches"] == [{"watch": "wall_answer_asks", "label": "壁の答えから作れなかった区間",
                                        "error": "ValueError", "skipped_by": None}]


async def test_watches_that_use_a_fallen_watch_are_not_shown_as_clean(
        async_db_session, test_organization, test_user, monkeypatch):
    from src.services.watches import service

    project = await _project(async_db_session, test_organization, test_user)
    before = await run_watches(async_db_session, project)

    def broken(*args, **kwargs):
        raise RuntimeError("床の高さが壊れた")

    monkeypatch.setattr(service, "measure_levels", broken)
    result = await run_watches(async_db_session, project)
    down = {f["watch"]: f for f in result["failed_watches"]}
    assert down.pop("measure_levels")["error"] == "RuntimeError"
    # 床の高さごとの範囲を使う見張りは、流さずに名前で残る
    assert set(down) == {"floor_coverage", "drawing_set", "expected_items", "position_drift", "connectivity",
                         "beam_tops", "slab_legend", "floor_fill", "slab_tops", "void_slabs",
                         "underfloor_beams", "column_stubs", "beam_framing"}
    assert {f["skipped_by"] for f in down.values()} == {"measure_levels"}
    # 使わない見張り（代わりの経路の印・最下階の柱・拾う物の一覧）は、落ちる前と同じ項目を出す
    kept = [c for c in before["checks"] if c["watch"].startswith(("fallback", "lowest", "pickup"))]
    assert {c["watch"][:6] for c in kept} == {"fallba", "lowest", "pickup"}
    assert all(c in result["checks"] for c in kept)
    assert result["pickup"] is not None and result["words"] is not None
    # 床が無いという疑いは床の網羅が出す物なので、出ない。代わりに積算準備と帳票が未確定にする
    text = watch_down_text(result)
    assert text.startswith("確かめられなかった見張り 14 件（床の高さごとの範囲・床の網羅・図面のそろい・有るはずの物 ほか 10 件）")
    assert watch_notice({"watch": result}).startswith("未確定：確かめられなかった見張り 14 件")


async def test_a_fallen_discards_watch_does_not_turn_explained_voids_into_floor_shortages(
        async_db_session, test_organization, test_user, monkeypatch):
    """捨てた物の見張りが説明した面積（吹抜けなど）を知らないまま床の網羅を流すと、無い不足を㎡ つきで聞く。
    捨てた物の見張りが落ちたら、床の高さを使う見張りは流さない（2026-11-21 レビュー）"""
    from src.services.watches import service

    project = await _project(async_db_session, test_organization, test_user)

    def broken(*args, **kwargs):
        raise KeyError("壊れた記録")

    monkeypatch.setattr(service, "discard_findings", broken)
    result = await run_watches(async_db_session, project)
    down = {f["watch"]: f for f in result["failed_watches"]}
    assert down["discards"]["error"] == "KeyError"
    assert down["measure_levels"]["skipped_by"] == "discards"
    assert down["floor_coverage"]["skipped_by"] == "measure_levels"
    assert result["suspicions"] == [] and watch_notice({"watch": result}).startswith("未確定：確かめられなかった見張り")


async def test_a_database_error_in_one_watch_does_not_break_later_database_reads(
        async_db_session, test_organization, test_user, monkeypatch):
    from sqlalchemy import text

    import src.services.grid_positions as grid_positions

    project = await _project(async_db_session, test_organization, test_user)
    before = await run_watches(async_db_session, project)

    async def broken_grids(db, project_id):
        await db.execute(text("SELECT * FROM no_such_table_for_watch_isolation"))

    monkeypatch.setattr(grid_positions, "load_grids", broken_grids)
    after = await run_watches(async_db_session, project)
    assert [(f["watch"], f["skipped_by"]) for f in after["failed_watches"]] == [("off_grid_beams", None), ("beam_framing", None)]
    # 後で DB を読む見張り（最下階の柱・床の候補・数えすぎの恐れ）は、SQL の失敗の後でも同じ結果を出す
    assert after["overcount"] == before["overcount"]
    for watch in ("lowest_columns", "floor_fill"):
        assert [c for c in after["checks"] if c["watch"] == watch] == [c for c in before["checks"] if c["watch"] == watch]
    assert after["totals"] == before["totals"]
    # 接続の取引は使える（呼び出し元が続けて読める）
    assert (await async_db_session.execute(text("SELECT 1"))).scalar() == 1


def test_the_notice_and_the_phrase_are_quiet_without_failures_and_defer_to_a_whole_failure():
    assert watch_down_text({"failed_watches": []}) is None
    assert watch_down_text({"failed_watches": [{"watch": "x", "label": "床の網羅"}], "error": "RuntimeError"}) is None
    assert watch_notice({"watch": {"totals": {}, "failed_watches": []}}) is None
    assert watch_notice({"watch": {"totals": {}, "failed_watches": [{"watch": "pickup", "label": "拾う物の一覧"}]}}) \
        == "未確定：確かめられなかった見張り 1 件（拾う物の一覧）（別紙「見張り」）"
    # 承認済みの帳票には出さない（前のまま）
    assert watch_notice({"report_status": "approved",
                         "watch": {"totals": {}, "failed_watches": [{"watch": "pickup", "label": "拾う物"}]}}) is None
