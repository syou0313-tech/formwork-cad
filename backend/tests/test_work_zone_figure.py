"""工区の図を AI が読み、工区の決めごとの仮の行を書く（板 T-K0 の (2)・決定 24・判断表 ER-SRC-25）

守りたいこと:
- 工区わけ・施工範囲の資料だけを読む（ほかの図面では AI を呼ばない・聞かない）
- 読んだ通り芯の名前は案件の通り芯の書き方に寄せ、境の向き（X か Y）は案件の通り芯の表から決める。表に無い名前は
  理由を残す（黙って既定にしない）
- 頁ごとの読みは一番多い読みを仮に置き、違う読みは候補に残す。工区の図が 1 頁も無ければ行を書かない（理由は残す）
- 書く行は人の答えの無い仮（decided_by 空）で、拾う工区は「両方」＝人が選ぶまで数量は変わらない
- 仮の値が出る → 質問の一覧の最初に確かめ（出どころの文つき）が出る → 返事で合計が範囲だけになる → 人の答えになる
- 人が答えた行を AI が書き換えない。同じ図面を読み直さない（費用）
"""
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.db.models import Drawing, EstimatingConvention, Project
from src.services import work_zones as wz
from src.services.reading import work_zone_figure as wzf

NAMES = {"X": ["XA6", "XA7", "XA8"], "Y": ["Y1", "Y2"]}


def _answer(grid="ＸＡ７", zones=(("Ａ工区", "XA8"), ("Ｂ工区", "ｘａ６")), axis="vertical", figure=True):
    return {"is_zone_figure": figure, "boundary_grid": grid, "boundary_axis": axis,
            "zones": [{"name": n, "toward": t} for n, t in zones], "evidence": "赤線が XA7 の上"}


@pytest.mark.parametrize("filename, expected", [
    ("型枠屋2社での工区わけ説明（A工区・Ｂ工区）.pdf", True),
    ("施工範囲図.pdf", True),
    ("拾い範囲_別紙.PDF", True),
    ("S-101 基礎伏図.pdf", False),
    ("", False),
    (None, False),
])
def test_zone_documents_are_found_by_their_name(filename, expected):
    assert wzf.is_zone_document(filename) is expected


def test_interpret_aligns_names_to_the_project_grids_and_takes_the_axis_from_the_grid_table():
    read = wzf.interpret(_answer(axis="horizontal"), NAMES)     # 図の縦横の答えより、通り芯の表を信じる
    assert read["zone_figure"] is True and read["reasons"] == []
    assert read["value"]["axis"] == "X" and read["value"]["grid"] == "XA7"
    assert read["value"]["zones"] == [{"name": "A", "toward": "XA8"}, {"name": "B", "toward": "XA6"}]
    assert read["value"]["selected"] == wz.SELECT_BOTH            # 拾う工区は AI が決めない
    spec, errors = wz.parse_spec(read["value"])
    assert errors == [] and spec.selected == wz.SELECT_BOTH


def test_interpret_keeps_reasons_for_unknown_grids_and_unreadable_parts():
    read = wzf.interpret(_answer(grid="Q9"), NAMES)
    assert read["value"]["grid"] == "Q9" and read["value"]["axis"] == "X"     # 向きは図の縦（仮）
    assert any("Q9" in r for r in read["reasons"]) and any("仮に決めた" in r for r in read["reasons"])
    read = wzf.interpret(_answer(grid="Q9", axis="unknown"), NAMES)
    assert read["value"]["axis"] is None and wz.parse_spec(read["value"])[0] is None
    read = wzf.interpret(_answer(zones=(("A", "XA8"),)), NAMES)
    assert "2 つ読めませんでした" in "".join(read["reasons"]) and wz.parse_spec(read["value"])[0] is None
    read = wzf.interpret(_answer(zones=(("A", "XA8"), ("B", "Y1"))), NAMES)
    assert any("同じ向き" in r for r in read["reasons"])
    read = wzf.interpret(_answer(figure=False), NAMES)
    assert read["zone_figure"] is False and read["value"] is None and read["reasons"]


def test_combine_takes_the_most_common_readable_reading_and_keeps_the_others():
    good = {"zone_figure": True, "value": wzf.interpret(_answer(), NAMES)["value"]}
    other = {"zone_figure": True, "value": wzf.interpret(_answer(grid="XA6", zones=(("A", "XA7"), ("B", "XA8"))),
                                                          NAMES)["value"]}
    broken = {"zone_figure": True, "value": wzf.interpret(_answer(axis="unknown", grid="Q9"), NAMES)["value"]}
    pages = [{"page": 1, **broken}, {"page": 2, **other}, {"page": 3, **good}, {"page": 4, **good},
             {"page": 5, "zone_figure": False, "value": None}]
    chosen = wzf.combine(pages)
    assert chosen["chosen"]["page"] == 3 and chosen["agree_pages"] == [3, 4]
    assert [c["page"] for c in chosen["candidates"]] == [1, 2]
    assert wzf.combine([{"page": 1, **broken}, {"page": 2, **broken}])["chosen"]["page"] == 1
    assert wzf.combine([{"page": 1, "zone_figure": False, "value": None}]) is None
    assert wzf.combine([]) is None


# --- DB と取込の最初（AI は代役。実際の AI は使わない） ---

class _Provider:
    """AnthropicService の代役（isinstance を通すために実物の型を使い、要求だけを差し替える）"""

    @staticmethod
    def make(answers):
        from src.services.anthropic_service import AnthropicService

        provider = AnthropicService.__new__(AnthropicService)
        provider.calls = []

        async def analyze_with_prompt(**request):
            provider.calls.append(request)
            answer = answers[min(len(provider.calls), len(answers)) - 1]
            if isinstance(answer, Exception):
                raise answer
            return answer
        provider.analyze_with_prompt = analyze_with_prompt
        return provider


class _AI:
    def __init__(self, provider):
        self.gemini = provider


@pytest.fixture
def fake_pages(monkeypatch):
    from src.services.drawing_preprocess_service import DrawingPreprocessService
    from src.services.drawing_service import DrawingService

    async def validated_content(db, drawing):
        return b"pdf", drawing.page_count
    monkeypatch.setattr(DrawingService, "validated_content", staticmethod(validated_content))
    monkeypatch.setattr(DrawingPreprocessService, "prepare_image",
                        staticmethod(lambda content, page=1, validated_page_count=None: (b"png", "image/png", {})))


async def _add_drawing(db, project_id, filename, pages=2):
    drawing = Drawing(id=uuid4(), project_id=project_id, filename=filename, mime="application/pdf", size_bytes=3,
                      page_count=pages, path=f"/tmp/{uuid4()}.pdf", content_sha256=uuid4().hex)
    db.add(drawing)
    await db.commit()
    return drawing


ZONE_ANSWER = {"is_zone_figure": True, "boundary_grid": "Ｘ２", "boundary_axis": "vertical",
               "zones": [{"name": "Ａ工区", "toward": "X1"}, {"name": "B工区", "toward": "X3"}],
               "evidence": "赤線が X2 の上・左に A工区", "on_line_members": ""}


async def _row(db, project_id):
    db.expire_all()
    return (await db.execute(select(EstimatingConvention).where(
        EstimatingConvention.project_id == project_id, EstimatingConvention.key == "work_zone"))).scalar_one_or_none()


async def test_read_writes_a_provisional_row_that_is_asked_first_and_the_answer_changes_the_total(
        client, async_db_session, test_organization, test_user, auth_cookies, fake_pages):
    from tests.test_work_zones import ZONE_BODY, _zoned_project

    user_id = test_user.id
    pid = (await _zoned_project(async_db_session, test_organization, test_user)).id
    await _add_drawing(async_db_session, pid, "S-101 基礎伏図.pdf")
    drawing_id = (await _add_drawing(async_db_session, pid, "型枠屋2社での工区わけ説明（A工区・Ｂ工区）.pdf")).id
    provider = _Provider.make([ZONE_ANSWER, {**ZONE_ANSWER, "is_zone_figure": False}])
    record = await wzf.read_for_import(async_db_session, pid, _AI(provider))
    # 工区の資料の 2 頁だけを読んだ（伏図は読まない）。案件の通り芯の名前を AI に渡した
    assert len(provider.calls) == 2 and "X1・X2・X3" in provider.calls[0]["user_prompt"]
    assert record["written"]["value"]["grid"] == "X2"
    row = await _row(async_db_session, pid)
    assert row.decided_by is None and row.value["selected"] == "both"
    assert row.value["source"]["drawing_id"] == str(drawing_id) and row.value["source"]["page"] == 1
    settings = (await async_db_session.execute(select(Project.settings).where(Project.id == pid))).scalar_one()
    assert settings[wzf.SETTING_KEY]["drawings"][0]["requests"] == 2

    # 仮の値: 合計は両方のまま（数量は人が選ぶまで変わらない）・出どころの文つきで答えが要る
    url = f"/api/projects/{pid}/work-zones"
    report = (await client.get(url, cookies=auth_cookies)).json()
    assert report["answered"] is False and report["split"]["selected_area_m2"] == 26.5
    assert "AI が 型枠屋2社での工区わけ説明" in report["source"] and "1 頁" in report["source"]
    first = (await client.get(f"/api/projects/{pid}/questions", cookies=auth_cookies)).json()["questions"][0]
    assert (first["source"], first["state"]) == ("work_zone", "open")
    assert "境は X2" in first["title"] and "AI が" in first["detail"]

    # 同じ図面は読み直さない（人が答える前でも）
    assert await wzf.read_for_import(async_db_session, pid, _AI(provider)) is None
    assert len(provider.calls) == 2

    # 返事: A を拾う → 合計が範囲だけになり、人の答えになる（出どころの文は消える）
    response = await client.put(url, cookies=auth_cookies, json={**ZONE_BODY, "selected": "A"})
    assert response.status_code == 200, response.text
    report = (await client.get(url, cookies=auth_cookies)).json()
    assert report["answered"] is True and report["split"]["selected_area_m2"] == 13.5 and report["source"] is None
    row = await _row(async_db_session, pid)
    assert row.decided_by == user_id

    # 人が答えた後は、新しい工区の資料が来ても AI を呼ばず、答えを書き換えない
    await _add_drawing(async_db_session, pid, "施工範囲図.pdf", pages=1)
    assert await wzf.read_for_import(async_db_session, pid, _AI(provider)) is None
    assert len(provider.calls) == 2 and (await _row(async_db_session, pid)).value["selected"] == "A"


async def test_no_zone_document_means_no_ai_call_and_no_question(
        async_db_session, test_organization, test_user, fake_pages):
    from tests.test_work_zones import _zoned_project

    pid = (await _zoned_project(async_db_session, test_organization, test_user)).id
    await _add_drawing(async_db_session, pid, "S-101 基礎伏図.pdf")
    provider = _Provider.make([ZONE_ANSWER])
    assert await wzf.read_for_import(async_db_session, pid, _AI(provider)) is None
    assert provider.calls == [] and await _row(async_db_session, pid) is None


async def test_unread_zone_document_keeps_the_reason_and_asks_nothing(
        async_db_session, test_organization, test_user, fake_pages):
    from tests.test_work_zones import _zoned_project

    pid = (await _zoned_project(async_db_session, test_organization, test_user)).id
    await _add_drawing(async_db_session, pid, "工区わけ説明.pdf", pages=2)
    provider = _Provider.make([{**ZONE_ANSWER, "is_zone_figure": False}, RuntimeError("接続が切れた")])
    record = await wzf.read_for_import(async_db_session, pid, _AI(provider))
    assert record["written"] is None and "工区の図と答えた頁がありません" in record["reason"]
    pages = record["drawings"][0]["pages"]
    assert pages[1]["error"] == "read_failed" and "RuntimeError" in pages[1]["reasons"][0]
    assert await _row(async_db_session, pid) is None


async def test_unreadable_boundary_is_written_broken_so_the_list_asks_to_decide_again(
        client, async_db_session, test_organization, test_user, auth_cookies, fake_pages):
    from tests.test_work_zones import _zoned_project

    pid = (await _zoned_project(async_db_session, test_organization, test_user)).id
    await _add_drawing(async_db_session, pid, "工区わけ説明.pdf", pages=1)
    provider = _Provider.make([{**ZONE_ANSWER, "boundary_grid": "", "boundary_axis": "unknown"}])
    await wzf.read_for_import(async_db_session, pid, _AI(provider))
    row = await _row(async_db_session, pid)
    assert row is not None and row.decided_by is None and wz.parse_spec(row.value)[0] is None
    first = (await client.get(f"/api/projects/{pid}/questions", cookies=auth_cookies)).json()["questions"][0]
    assert first["source"] == "work_zone" and "決め直して" in first["title"] and "AI が" in first["detail"]


async def test_non_anthropic_reader_records_why_it_did_not_read(
        async_db_session, test_organization, test_user, fake_pages):
    from tests.test_work_zones import _zoned_project

    pid = (await _zoned_project(async_db_session, test_organization, test_user)).id
    await _add_drawing(async_db_session, pid, "工区わけ説明.pdf", pages=1)

    class Other:
        async def analyze_with_prompt(self, **request):
            raise AssertionError("費用の番が付かない AI は呼ばない")
    record = await wzf.read_for_import(async_db_session, pid, _AI(Other()))
    assert record["drawings"][0]["status"] == "not_read" and record["written"] is None


async def test_batch_import_reads_the_zone_figure_first_and_keeps_going_when_it_fails(monkeypatch):
    """取込の最初（符号表・伏図より前）に工区の図を読む。読めなくても部材の取込は続け、理由を警告に残す"""
    from src.services.batch_import_service import BatchImportService
    from src.services.task_progress import NullProgressReporter
    from tests.test_import_batch_pages import TestBatchOrdering

    calls: list[tuple] = []
    TestBatchOrdering._patch_pipeline(monkeypatch, calls)

    async def reading(db, project_id, ai, spend=None, progress=None):
        calls.append(("zone", None, None, None, None))
        return {"written": {"value": {"grid": "X2"}}, "reason": None, "drawings": [{"requests": 3}]}
    monkeypatch.setattr(wzf, "read_for_import", reading)

    class FakeDB:
        async def rollback(self):
            pass

    plan = [{"page": 2, "role": "SCHEDULE", "floor_id": None},
            {"page": 5, "role": "FLOOR_PLAN", "floor_id": TestBatchOrdering.F1}]
    run = dict(ai=TestBatchOrdering._make_ai(calls), content=b"pdf", project_id=uuid4(), default_floor_id=uuid4(),
               drawing_id=uuid4(), mode="replace", pages_plan=plan, reporter=NullProgressReporter())
    outcome = await BatchImportService.run(db=FakeDB(), **run)
    assert calls[0][0] == "zone" and [c[0] for c in calls[1:3]] == ["schedule_ai", "plan"]
    assert outcome["result"]["work_zone_reading"] == {"written": {"value": {"grid": "X2"}}, "reason": None,
                                                      "requests": 3}

    async def broken(db, project_id, ai, spend=None, progress=None):
        raise RuntimeError("画像を作れない")
    monkeypatch.setattr(wzf, "read_for_import", broken)
    calls.clear()
    outcome = await BatchImportService.run(db=FakeDB(), **run)
    assert outcome["task_status"] == "COMPLETED" and [c[0] for c in calls[:2]] == ["schedule_ai", "plan"]
    assert outcome["result"]["warnings"][0]["code"] == "W_WORK_ZONE_UNREAD"
    assert outcome["result"]["work_zone_reading"] is None


def test_settled_records_are_not_read_again_but_unfinished_ones_are():
    ok = {"status": "read", "names_known": True, "pages": [{"page": 1}, {"page": 2, "error": "read_failed"}]}
    assert wzf._settled(ok, names_known=True)
    assert not wzf._settled({**ok, "status": "not_read"}, names_known=True)
    assert not wzf._settled({**ok, "status": "failed"}, names_known=True)
    assert not wzf._settled({**ok, "pages": [{"page": 1, "error": "read_failed"}]}, names_known=True)
    assert not wzf._settled({**ok, "pages": [{"page": 1}, {"page": 2, "error": "E_AI_COST_LIMIT"}]}, True)
    # 通り芯の表が無いまま読んだ図面は、通り芯が読めた後に 1 回だけ読み直す
    assert not wzf._settled({**ok, "names_known": False}, names_known=True)
    assert wzf._settled({**ok, "names_known": False}, names_known=False)


async def test_a_person_answering_while_the_ai_reads_is_never_overwritten(
        async_db_session, test_organization, test_user, fake_pages):
    from sqlalchemy import text

    from tests.test_work_zones import _zoned_project

    user_id = test_user.id
    pid = (await _zoned_project(async_db_session, test_organization, test_user)).id
    await _add_drawing(async_db_session, pid, "工区わけ説明.pdf", pages=1)
    await wzf.read_for_import(async_db_session, pid, _AI(_Provider.make([ZONE_ANSWER])))
    assert (await _row(async_db_session, pid)).decided_by is None
    await _add_drawing(async_db_session, pid, "施工範囲図.pdf", pages=1)

    async def person_answers(**request):
        # AI を待つ間に、人が画面で A を選んで保存した（同じ DB に別の書き込み）
        await async_db_session.execute(text(
            "UPDATE estimating_conventions SET decided_by = :uid, value = jsonb_set(value, '{selected}', '\"A\"') "
            "WHERE project_id = :pid AND key = 'work_zone'"), {"uid": user_id, "pid": pid})
        await async_db_session.commit()
        return {**ZONE_ANSWER, "boundary_grid": "X1", "zones": [{"name": "A", "toward": "X2"},
                                                                 {"name": "B", "toward": "X3"}]}
    provider = _Provider.make([ZONE_ANSWER])
    provider.analyze_with_prompt = person_answers
    record = await wzf.read_for_import(async_db_session, pid, _AI(provider))
    assert record["written"] is None and "人が答えた" in record["reason"]
    row = await _row(async_db_session, pid)
    assert row.decided_by == user_id and row.value["selected"] == "A" and row.value["grid"] == "X2"


class _Spend:
    """費用の番の代役。stop_after 回目の要求の後に上限で止めた印を返す"""

    def __init__(self, stop_after):
        self.stop_after, self.pages, self.calls = stop_after, [], 0

    def start_page(self, page):
        self.pages.append(page)

    def page_failure(self):
        self.calls += 1
        if self.calls >= self.stop_after:
            return {"error_code": "E_AI_COST_LIMIT", "error": "AI の費用の上限に達しました"}
        return None


async def test_cost_limit_stops_the_reading_and_the_document_is_read_again_next_time(
        async_db_session, test_organization, test_user, fake_pages):
    from tests.test_work_zones import _zoned_project

    pid = (await _zoned_project(async_db_session, test_organization, test_user)).id
    await _add_drawing(async_db_session, pid, "工区わけ説明.pdf", pages=3)
    provider = _Provider.make([ZONE_ANSWER, {"success": False, "error_code": "E_AI_COST_LIMIT"}])
    spend = _Spend(stop_after=2)
    record = await wzf.read_for_import(async_db_session, pid, _AI(provider), spend=spend)
    pages = record["drawings"][0]["pages"]
    assert [p.get("error") for p in pages] == [None, "E_AI_COST_LIMIT"] and len(provider.calls) == 2
    assert spend.pages == [1, 2]                     # 頁ごとに上限を数える
    assert record["written"]["value"]["grid"] == "X2"  # 読めた頁の仮の境は書く
    again = _Provider.make([ZONE_ANSWER])
    assert await wzf.read_for_import(async_db_session, pid, _AI(again)) is not None and len(again.calls) == 3


async def test_a_document_that_cannot_be_opened_keeps_the_other_readings(
        async_db_session, test_organization, test_user, fake_pages, monkeypatch):
    from src.services.drawing_service import DrawingService
    from tests.test_work_zones import _zoned_project

    pid = (await _zoned_project(async_db_session, test_organization, test_user)).id
    broken_id = (await _add_drawing(async_db_session, pid, "工区わけ説明_旧.pdf", pages=1)).id
    await _add_drawing(async_db_session, pid, "工区わけ説明.pdf", pages=1)

    async def validated_content(db, drawing):
        if drawing.id == broken_id:
            raise ValueError("実体がありません")
        return b"pdf", drawing.page_count
    monkeypatch.setattr(DrawingService, "validated_content", staticmethod(validated_content))
    record = await wzf.read_for_import(async_db_session, pid, _AI(_Provider.make([ZONE_ANSWER])))
    status = {d["filename"]: d["status"] for d in record["drawings"]}
    assert status == {"工区わけ説明_旧.pdf": "failed", "工区わけ説明.pdf": "read"}
    assert "ValueError" in record["drawings"][0]["reason"] and record["written"]["value"]["grid"] == "X2"
    assert (await _row(async_db_session, pid)) is not None
