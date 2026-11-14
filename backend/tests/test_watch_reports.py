"""見張りの結果を帳票に刷る（2026-11-12・計画の追記 9）。

守りたいこと:
- 片付いていない見落としの疑いがあれば帳票は未確定。ただし合計の名前（「合計」）は変えない（partial を使わない）
- 確かめた項目と見落としの疑いを、Excel は別紙「見張り」、PDF は別の頁に刷る
- 人が「別途」「除外」と答えたものは、積算の扱いに見積条件の文として刷る。帳票を出しても DB は変わらない
"""
from io import BytesIO
import subprocess
from uuid import uuid4

import pytest
from openpyxl import Workbook, load_workbook
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.export_notice import append_watch_sheet, report_notice, watch_condition_notes, watch_report_lines

SPAN = 6.0
LEVELS = (("1F", 0.0), ("2F", 4.0), ("RF", 8.0))


def _watch(unresolved=1, conditions=()):
    return {"totals": {"count": 1, "unresolved": unresolved, "unknown": 0, "flagged_low_m2": 150.0,
                       "flagged_high_m2": 172.8, "unresolved_low_m2": 150.0 if unresolved else 0,
                       "unresolved_high_m2": 172.8 if unresolved else 0, "unresolved_unknown": 0},
            "checks": [{"watch": "floor_coverage", "label": "床の網羅", "target": "1F（高さ 0.00m）",
                        "result": "suspect", "detail": "範囲 216㎡ のうち床板 0㎡（0%）"}],
            "suspicions": [{"key": "floor_coverage:0.000", "title": "1Fの床が足りない疑い", "low_m2": 150.0,
                            "high_m2": 172.8, "state": "unanswered" if unresolved else "answered",
                            "chosen": None if unresolved else "separate", "evidence": "柱の格子の内側…",
                            "location": {"floors": ["1F"]},
                            "options": [{"value": "separate", "label": "別途（この見積に含めない）"}]}],
            "conditions": list(conditions)}


def test_unresolved_suspicions_make_the_report_a_draft_without_renaming_the_total():
    data = {"completion": {"status": "complete"}, "report_status": "draft", "watch": _watch()}
    notice = report_notice(data)
    assert notice["is_draft"] and notice["label"] == "未確定" and not notice["is_partial"]
    assert notice["quantity_label"] == "合計"
    assert "見落としの疑い 1件" in notice["notice"] and "約150〜173㎡" in notice["notice"]
    assert "見落とし" not in report_notice({**data, "watch": _watch(unresolved=0)})["notice"]
    # 承認（確定）済みの帳票は、見張りを未確定の理由にしない（承認の後は答えられず、戻れなくなるため）
    approved = report_notice({**data, "report_status": "approved"})
    assert not approved["is_draft"] and approved["label"] == "承認済み" and "見落とし" not in approved["notice"]
    unknown_only = _watch()
    unknown_only["totals"].update(unresolved_low_m2=0, unresolved_high_m2=0, unresolved_unknown=1)
    text = report_notice({**data, "watch": unknown_only})["notice"]
    assert "量の分からない疑い 1件" in text and "0〜0" not in text


def test_conditions_lines_and_sheet():
    assert watch_condition_notes(_watch(conditions=["1Fの床の型枠（約 150〜173㎡）は別途"])) == [
        "見積条件：1Fの床の型枠（約 150〜173㎡）は別途"]
    lines = watch_report_lines({"watch": _watch()})
    assert lines[0].startswith("見張り") and "［疑い］床の網羅" in lines[1] and "未回答" in lines[2]
    assert watch_report_lines({"watch": None}) == []
    book = Workbook()
    append_watch_sheet(book, {"watch": _watch()})
    rows = list(book["見張り"].values)
    assert rows[0][0] == "区分" and rows[1][0] == "確かめた項目" and rows[2][0] == "見落としの疑い"
    assert rows[2][4] == "150〜173"


def test_zero_and_small_amounts_are_sentences_not_zero_to_zero():
    """見込みが 0 の問いは「約 0〜0㎡」でなく文、10㎡ 未満は小数 1 桁（2026-11-14 壁打ち: 0〜0 を出さない）。
    根拠の文の行の区切り（画面は行を分けて出す）は、紙の 1 行の文では続けて書く（PDF の描画は改行の文字を描けない）"""
    from src.services.export_notice import watch_amount

    zero = {"low_m2": 0.0, "high_m2": 0.0}
    assert watch_amount(zero) == "量の分かる不足は無し"
    assert watch_amount({**zero, "amount_note": "どの天端を選んでも型枠の合計は変わりません"}) == \
        "どの天端を選んでも型枠の合計は変わりません"
    assert watch_amount({"low_m2": 0.0, "high_m2": 0.3}) == "見込み 約0〜0.3㎡"
    assert watch_amount({"low_m2": 1.6, "high_m2": 1.6}) == "見込み 約1.6㎡"           # 10 未満は小数 1 桁・同じなら 1 つ
    assert watch_amount({"low_m2": 150.0, "high_m2": 172.8}) == "見込み 約150〜173㎡"   # 10 以上は今までどおり
    assert watch_amount({"low_m2": 0.0, "high_m2": 12.5}) == "見込み 約0〜13㎡"          # 画面と同じ四捨五入（.5 は上へ）
    assert watch_amount({"low_m2": None, "high_m2": None}) == "量は不明"
    small = _watch()
    small["totals"].update(unresolved_low_m2=0.0, unresolved_high_m2=0.3)
    data = {"completion": {"status": "complete"}, "report_status": "draft", "watch": small}
    assert "不足の見込み 約0〜0.3㎡" in report_notice(data)["notice"]
    lined = _watch()
    lined["suspicions"][0].update(low_m2=0.0, high_m2=0.0, evidence="1 行目です。\n2 行目です。\n3 行目（基準）")
    lines = watch_report_lines({"watch": lined})
    assert "1 行目です。2 行目です。3 行目（基準）" in lines[2] and "\n" not in lines[2]
    assert "（量の分かる不足は無し）" in lines[2] and "0〜0" not in "".join(lines)
    book = Workbook()
    append_watch_sheet(book, {"watch": lined})
    rows = list(book["見張り"].values)
    assert rows[2][4] == "0" and rows[2][5] == "1 行目です。\n2 行目です。\n3 行目（基準）"   # 別紙は行を分けたまま


async def _project(db, organization, user):
    """1 階の床板が無い 2 階建て（保存された数量つき＝帳票が出せる）"""
    # 基礎を入れていない建物。柱の置かれ方の問いは test_watch_lowest_columns.py で見る（柱は階の床から・2026-11-14）
    project = Project(id=uuid4(), name="見張りの帳票", organization_id=organization.id, created_by=user.id,
                      settings={"lowest_column_bottom": "floor"})
    floors = {name: Floor(id=uuid4(), project_id=project.id, name=name, elevation=z) for name, z in LEVELS}
    db.add_all([project, *floors.values()])
    await db.commit()
    members = []
    for (name, z), (_, z_next) in zip(LEVELS, LEVELS[1:]):
        for i in range(4):
            for j in range(3):
                members.append(Member(id=uuid4(), floor_id=floors[name].id, name="C1", type="COL", width=0.6,
                                      depth=0.6, height=z_next - z, pos_x=i * SPAN, pos_y=j * SPAN,
                                      pos_z=(z_next - z) / 2, formwork_area=9.6, formwork_area_sfcgal=9.6,
                                      concrete_volume=1.44))
    for name in ("2F", "RF"):
        for i in range(3):
            for j in range(2):
                members.append(Member(id=uuid4(), floor_id=floors[name].id, name="S1", type="SLB", width=SPAN,
                                      depth=SPAN, height=0.15, pos_x=(i + 0.5) * SPAN, pos_y=(j + 0.5) * SPAN,
                                      pos_z=-0.075, formwork_area=28.8, formwork_area_sfcgal=28.8,
                                      concrete_volume=5.4))
    for name, _ in LEVELS:   # 床を受ける大梁（天端が階の高さ）。梁も床板も無い高さは比べないため
        for j in range(3):
            members.append(Member(id=uuid4(), floor_id=floors[name].id, name="G1", type="GIR", width=3 * SPAN,
                                  depth=0.4, height=0.7, pos_x=1.5 * SPAN, pos_y=j * SPAN, pos_z=-0.35, formwork_area=20.0, formwork_area_sfcgal=20.0,
                                  concrete_volume=5.04))
    # 有るはずの物（段 2）: 外周の壁（柱の間・梁の下まで）・階段・屋上のパラペット。そろった建物にしておく
    for (name, z), (_, z_next) in zip(LEVELS, LEVELS[1:]):
        h, length = z_next - z - 0.7, SPAN - 0.6
        bays = [((i + 0.5) * SPAN, y, length, 0.2) for i in range(3) for y in (0, 2 * SPAN)]
        bays += [(x, (j + 0.5) * SPAN, 0.2, length) for j in range(2) for x in (0, 3 * SPAN)]
        members += [Member(id=uuid4(), floor_id=floors[name].id, name="W1", type="WAL", width=w, depth=d, height=h,
                           pos_x=x, pos_y=y, pos_z=h / 2, formwork_area=round(length * h * 2, 2),
                           formwork_area_sfcgal=round(length * h * 2, 2), concrete_volume=round(length * h * 0.2, 3))
                    for x, y, w, d in bays]
        members.append(Member(id=uuid4(), floor_id=floors[name].id, name="ST", type="STR", width=1.2, depth=5.0,
                              height=z_next - z, pos_x=3.0, pos_y=3.0, pos_z=(z_next - z) / 2, formwork_area=20.0,
                              formwork_area_sfcgal=20.0, concrete_volume=2.0))
    members.append(Member(id=uuid4(), floor_id=floors["RF"].id, name="PA", type="PAR", width=3 * SPAN, depth=0.15,
                          height=0.6, pos_x=1.5 * SPAN, pos_y=0.0, pos_z=0.3, formwork_area=21.6,
                          formwork_area_sfcgal=21.6, concrete_volume=1.62))
    db.add_all(members)
    await db.commit()
    return project


async def _members_state(db, project_id):
    return (await db.execute(text("""
        SELECT m.id, m.xmin::text FROM members m JOIN floors f ON f.id = m.floor_id
        WHERE f.project_id = :pid ORDER BY m.id"""), {"pid": project_id})).all()


def _workbook_text(book):
    return "\n".join(str(v) for sheet in book for row in sheet.values for v in row if v is not None)


@pytest.mark.parametrize("suffix", ["mlit/summary", "internal-breakdown", "excel"])
async def test_excel_reports_carry_the_watch_sheet_and_the_draft_notice(
        client, async_db_session, test_organization, test_user, auth_cookies, suffix):
    project = await _project(async_db_session, test_organization, test_user)
    before = await _members_state(async_db_session, project.id)
    response = await client.get(f"/api/projects/{project.id}/export/{suffix}", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    book = load_workbook(BytesIO(response.content), data_only=True)
    assert "見張り" in book.sheetnames
    content = _workbook_text(book)
    assert "1Fの床が足りない疑い" in content and "見落としの疑い 1件" in content
    assert await _members_state(async_db_session, project.id) == before


async def test_separate_answer_prints_an_estimate_condition_and_clears_the_watch_notice(
        client, async_db_session, test_organization, test_user, auth_cookies):
    project = await _project(async_db_session, test_organization, test_user)
    row = (await client.get(f"/api/projects/{project.id}/watch", cookies=auth_cookies)).json()["suspicions"][0]
    response = await client.put(f"/api/projects/{project.id}/watch/answers", cookies=auth_cookies, json={
        "answers": [{"key": row["key"], "answer": "separate", "fingerprint": row["fingerprint"]}]})
    assert response.status_code == 200, response.text
    response = await client.get(f"/api/projects/{project.id}/export/mlit/summary", cookies=auth_cookies)
    content = _workbook_text(load_workbook(BytesIO(response.content), data_only=True))
    assert "見積条件：1Fの床の型枠" in content and "見落としの疑い 1件" not in content


def _pdf_text(content: bytes) -> str:
    result = subprocess.run(["pdftotext", "-layout", "-", "-"], input=content, capture_output=True, check=True)
    return result.stdout.decode("utf-8")


@pytest.mark.parametrize("suffix", ["audit-report", "pdf"])
async def test_pdf_reports_have_the_watch_page(
        client, async_db_session, test_organization, test_user, auth_cookies, suffix):
    project = await _project(async_db_session, test_organization, test_user)
    response = await client.get(f"/api/projects/{project.id}/export/{suffix}", cookies=auth_cookies)
    assert response.status_code == 200, response.text
    content = _pdf_text(response.content)
    assert "見張り" in content and "1Fの床が足りない疑い" in content and "見落としの疑い" in content
