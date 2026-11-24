"""帳票に載せる値の根拠（services/evidence_report.py・2026-11-24 根拠の計画の段 2）

固定する仕様:
- 内訳書と汎用の Excel に「根拠の弱い数量」「人の答えと既定の値」「根拠の一覧」、汎用の Excel には「控除の相手」も足す
- 根拠書 PDF の部材ごとと表紙に、値の出どころの行を足す
- 今ある別紙の中身（数量・列・並び）は 1 つも変えない。DB も書き換えない
- 弱い物の数は API と同じ。未計算の部材の面積は「未計算」で、0 や保存された古い値に置き換えない
- 引かなかった接触・判定できなかった接触も載せる。採用が人の確定値・積算式 A の部材の接触は「参考」と書く
- 根拠が読めなくても帳票は出し、読めなかった事実を刷る
"""
from io import BytesIO
import subprocess
from uuid import uuid4

from openpyxl import Workbook, load_workbook
import pytest
from sqlalchemy import text

from src.db.models import CalculationReason, Drawing, Floor, Member, Project
from src.services import evidence_report
from src.services.audit_report_service import AuditReportService
from src.services.evidence_report import (
    append_evidence_sheets, attach_evidence, is_excluded, list_rows, member_lines, moment, place, report_areas, summary_lines,
    with_areas,
)
from src.services.value_sources import summarize

EVIDENCE_SHEETS = ["根拠の弱い数量", "人の答えと既定の値", "根拠の一覧"]


def source(kind="none", group="weak", value=1.0, **over):
    found = {"value_m": value, "group": group, "kind": kind, "kind_label": f"札 {kind}", "state": "unknown", "state_reason": "no_evidence", "drawing_id": None, "drawing_name": None,
             "page": None, "bbox": None, "text": None, "rule": None, "user_id": None, "user_name": None, "at": None, "note": None}
    return {**found, **over}


def row(mid="m1", area=10.0, group="weak", **over):
    found = {"id": mid, "name": "W1", "type": "WAL", "floor_id": "f1", "floor_name": "1F", "area_m2": area, "group": group,
             "confirmed": None, "sources": {"width": source(), "height": source("reading", "stated", 2.5, text="2500")}}
    return {**found, **over}


def book(rows, contacts=None):
    workbook = Workbook()
    evidence = {"rows": rows, "summary": summarize(rows)}
    if contacts is not None:
        evidence["contacts"] = contacts
    append_evidence_sheets(workbook, {"evidence": evidence})
    output = BytesIO()
    workbook.save(output)
    return load_workbook(BytesIO(output.getvalue()))


class TestWords:
    def test_moment_is_japan_time(self):
        assert moment("2026-11-24T05:29:28.197818") == "2026-11-24 14:29"             # 時刻帯の無い保存値は世界標準時
        assert moment("2026-11-23T23:54:53+00:00") == "2026-11-24 08:54"
        assert moment("2026-11-24T08:54:00+09:00") == "2026-11-24 08:54"
        assert (moment(None), moment("きのう")) == ("", "きのう")

    def test_place(self):
        assert place([0.1, 0.25, 0.5, 1]) == "左10.0・上25.0・右50.0・下100.0%"
        assert place([10, 20, 30, 40]) == "10・20・30・40"         # 割合でない記録を % に読み替えない
        assert (place(None), place("x")) == ("", "x")

    def test_same_source_becomes_one_line(self):
        answer = dict(rule="人が入れた値", user_id="u1", user_name="檀", at="2026-11-24T05:00:00", note="断面 A")
        lines = member_lines(row(group="answer", sources={
            "width": source("human_reason", "answer", 0.75, **answer), "depth": source("human_reason", "answer", 0.8, **answer),
            "level": source("default", "default", -0.05, text="既定: 床の高さ")},
            confirmed={"user_id": "u1", "user_name": "檀", "at": "2026-11-24T06:00:00"}))
        assert lines == [
            "値の根拠: 答え",
            "縦 0.750m・横 0.800m ← ［答え］札 human_reason／人が入れた値／檀 2026-11-24 14:00／備考: 断面 A",
            "天端の高さ 階の床から-0.050m ← ［既定］札 default／「既定: 床の高さ」",
            "入力の確認: 檀 2026-11-24 15:00"]

    def test_different_people_and_places_are_not_merged(self):
        lines = member_lines(row(sources={"width": source("human_reason", "answer", user_id="u1", at="2026-11-24T05:00:00"),
                                          "depth": source("human_reason", "answer", user_id="u2", at="2026-11-24T05:00:00"),
                                          "height": source("reading", "stated", page=2, drawing_name="伏図.pdf", text="a\nb")}))
        assert len(lines) == 4
        assert "名前の引けない利用者" in lines[1] and lines[3].endswith("「a b」／伏図.pdf 2頁")   # 改行は 1 行に

    def test_weak_member_says_so(self):
        assert "辿れない値" in member_lines(row())[0]

    def test_summary(self):
        assert summary_lines(None) == []
        assert "RuntimeError" in summary_lines({"error": "RuntimeError"})[0]
        lines = summary_lines({"summary": summarize([row(), row("m2", None)])})
        assert "弱い: 2部材 10.00 m²（100.0%）" in lines and any("未計算" in line and "1部材" in line for line in lines)


class TestSheets:
    def test_counts_and_rows(self):
        found = book([row(), row("m2", 5.0, "default", sources={"level": source("default", "default")}),
                      row("m3", 7.0, "answer", sources={"width": source("watch_fix", "answer", user_id="u1", user_name="檀",
                                                                        at="2026-11-24T05:00:00")})])
        assert found.sheetnames[1:] == EVIDENCE_SHEETS
        weak = list(found["根拠の弱い数量"].values)
        assert ("弱い", 1, 10, 45.5) == weak[5][:4]
        assert weak[-1] == ("1F", "WAL", "W1", 10, "縦: 札 none", None, None, "m1")
        assert len(list(found["根拠の一覧"].values)) == 1 + 4
        split = list(found["人の答えと既定の値"].values)[1:]
        assert [values[7] for values in split] == ["答え", "既定"] and split[0][14:16] == ("檀", "2026-11-24 14:00")

    def test_area_is_on_the_first_row_only(self):
        assert [values[3] for values in list_rows([row(), row("m2", None)])] == [10.0, None, "未計算", None]

    def test_float_noise_is_not_shown(self):
        assert list_rows([row(sources={"level": source(value=0.4 / 2 - 0.28)})])[0][6] == -0.08
        assert list_rows([row(sources={"level": source(value=None)})])[0][6] is None

    def test_not_calculated_is_not_zero(self):
        found = book([row("m1", None)])
        values = list(found["根拠の弱い数量"].values)
        assert values[-1][3] == "未計算" and ("うち数量の無い（未計算の）部材", 1, "未計算", None) in [v[:4] for v in values]

    def test_drawing_text_is_not_a_formula_and_control_characters_do_not_break(self):
        sources = {"width": source(text='=HYPERLINK("http://example.com")', note="制御\x00文字"),
                   "depth": source(text="=1+1")}
        found = book([row(name="=A1", sources=sources)])
        sheet = found["根拠の一覧"]
        cells = [cell for cells in sheet.iter_rows() for cell in cells if cell.value is not None]
        assert not [cell for cell in cells if cell.data_type == "f"]
        assert "制御文字" in [cell.value for cell in cells] and "=A1" in [cell.value for cell in cells]
        assert not [cell for cells in found["根拠の弱い数量"].iter_rows() for cell in cells if cell.data_type == "f"]

    def test_nothing_without_evidence_and_the_fact_when_unreadable(self):
        workbook = Workbook()
        append_evidence_sheets(workbook, {})
        assert len(workbook.sheetnames) == 1
        append_evidence_sheets(workbook, {"evidence": {"error": "RuntimeError"}})
        assert "読み出せませんでした" in workbook["根拠の弱い数量"]["A1"].value


class TestAreas:
    def test_excluded_rows_have_no_area(self):
        report = {"results": [
            {"member_id": "a", "adopted_area": 3.5}, {"member_id": "b", "adopted_area": 0.0, "has_error": True},
            {"member_id": "c", "adopted_area": 0.0, "area_source": "excluded"},
            {"member_id": "d", "adopted_area": 9.0, "input_status": {"quantity_blocking": True}}]}
        assert report_areas(report) == {"a": 3.5, "b": None, "c": None, "d": None}
        assert report_areas({"details": [{"id": "a", "formwork_area": 2.0, "calculation_status": "excluded"},
                                         {"id": "e", "formwork_area": 1.0}]}) == {"a": None, "e": 1.0}
        assert is_excluded({"calculation_status": "excluded"}) and not is_excluded({})

    def test_the_report_value_wins_over_the_saved_value(self):
        rows = with_areas([row("a", 50.0), row("z", 50.0)], {"a": None})
        assert [item["area_m2"] for item in rows] == [None, None]          # 帳票に無い部材も数量にしない


# --- HTTP で出した帳票 ---------------------------------------------------------

def contact(other, area, deducted=False, face=0, **over):
    return {"other_id": str(uuid4()), "other_name": other, "other_type": "COL", "face_idx": face, "contact_area": area,
            "deducted": deducted, "undetermined": area is None, "deduction_rule": None, **over}


@pytest.fixture
async def seeded(async_db_session, test_organization, test_user):
    db = async_db_session
    project = Project(id=uuid4(), name="根拠の帳票", organization_id=test_organization.id, created_by=test_user.id)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0)
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="伏図.pdf", mime="application/pdf", size_bytes=1,
                      page_count=1, path="x")
    common = dict(floor_id=floor.id, pos_y=0, concrete_volume=1.0)
    beam = Member(id=uuid4(), type="GIR", name="G1", width=5.0, depth=0.4, height=0.7, pos_x=0, pos_z=2.65,
                  formwork_area=8.0, formwork_area_sfcgal=7.5, **common)
    locked = Member(id=uuid4(), type="COL", name="C1", width=0.6, depth=0.6, height=3, pos_x=10, pos_z=1.5,
                    formwork_area=6.0, formwork_area_sfcgal=5.0, is_locked=True, **common)
    # 高さが無い＝未計算。保存された古い 999 は、帳票にも根拠の面積にも出さない
    broken = Member(id=uuid4(), type="FGB", name="MISSING", width=2, depth=1, height=0, pos_x=20, pos_z=0,
                    formwork_area=50, formwork_area_sfcgal=999, **common)
    for rows in ([project], [floor, drawing], [beam, locked, broken]):
        db.add_all(rows)
        await db.flush()

    def reason(member, kind, inputs, output, words):
        return CalculationReason(id=uuid4(), project_id=project.id, member_id=member.id, calculation_type=kind,
                                 rule_applied="rule", input_values=inputs, output_value=output, reasoning=words)

    db.add_all([
        reason(beam, "formwork_b", {"contact_threshold": 1.0, "contact_deduction": 1.5, "contacts": [
            contact("C1", 1.5, deducted=True), contact("C2", 0.3, face=1), contact("C3", None, face=2)]}, 7.5, "B"),
        reason(locked, "formwork_b", {"contact_threshold": 1.0, "contact_deduction": 1.0, "contacts": [
            contact("G1", 1.5, deducted=True)], "clamped_faces": 1, "clamped_amount": 0.5}, 5.0, "B"),
    ])
    await db.commit()
    return project, beam, locked, broken


async def _state(db, pid):
    return (await db.execute(text("""
        SELECT m.id, m.xmin::text, m.formwork_area, m.formwork_area_sfcgal, m.concrete_volume
        FROM members m JOIN floors f ON f.id = m.floor_id WHERE f.project_id = :pid ORDER BY m.id
    """), {"pid": pid})).all()


async def _get(client, project, path, cookies):
    response = await client.get(f"/api/projects/{project.id}/{path}", cookies=cookies)
    assert response.status_code == 200, response.text
    return response


def _sheet(content, name):
    return list(load_workbook(BytesIO(content))[name].values)


class TestExports:
    @pytest.mark.parametrize("path,extra", [("export/internal-breakdown", []), ("export/excel", ["控除の相手"])])
    async def test_the_evidence_sheets_match_the_api(self, client, async_db_session, seeded, auth_cookies, path, extra):
        project, _beam, _locked, broken = seeded
        before = await _state(async_db_session, project.id)
        content = (await _get(client, project, path, auth_cookies)).content
        api = (await _get(client, project, "value-sources", auth_cookies)).json()["summary"]
        names = load_workbook(BytesIO(content)).sheetnames
        assert names[-len(EVIDENCE_SHEETS + extra):] == EVIDENCE_SHEETS + extra
        weak = _sheet(content, "根拠の弱い数量")
        assert next(v for v in weak if v[0] == "弱い")[1:3] == (api["weak"]["members"], api["weak"]["area_m2"])
        listed = weak[[v[0] for v in weak].index("階") + 1:]
        assert [v[-1] for v in listed] == [item["id"] for item in api["weak"]["rows"]]
        assert next(v for v in listed if v[-1] == str(broken.id))[3] == "未計算"
        assert (api["members"], api["without_quantity"], api["area_m2"]) == (3, 1, 13.5)      # 7.5 ＋ 確定値 6.0。999・50 を足さない
        assert 999 not in [value for v in _sheet(content, "根拠の一覧") + weak for value in v]
        assert await _state(async_db_session, project.id) == before

    @pytest.mark.parametrize("path", ["export/internal-breakdown", "export/excel"])
    async def test_the_sheets_there_were_do_not_change(self, client, seeded, auth_cookies, path, monkeypatch):
        project = seeded[0]
        after = load_workbook(BytesIO((await _get(client, project, path, auth_cookies)).content))

        async def nothing(_db, _pid, report, **_options):
            return report

        monkeypatch.setattr(evidence_report, "attach_evidence", nothing)
        monkeypatch.setattr("src.services.internal_breakdown_export_service.attach_evidence", nothing)
        before = load_workbook(BytesIO((await _get(client, project, path, auth_cookies)).content))
        assert not set(before.sheetnames) & {*EVIDENCE_SHEETS, "控除の相手"}
        assert after.sheetnames[:len(before.sheetnames)] == before.sheetnames
        for name in before.sheetnames:
            assert list(after[name].values) == list(before[name].values), name
            assert {k: v.width for k, v in after[name].column_dimensions.items()} \
                == {k: v.width for k, v in before[name].column_dimensions.items()}, name

    async def test_contacts(self, client, seeded, auth_cookies):
        project, beam, locked, _broken = seeded
        rows = _sheet((await _get(client, project, "export/excel", auth_cookies)).content, "控除の相手")[1:]
        mine = [v for v in rows if v[-1] == str(beam.id)]
        assert [(v[3], v[4], v[5], v[7]) for v in mine] == [
            ("採用した数量の根拠", "面0", "C1", 1.5), ("採用した数量の根拠", "面1", "C2", 0.3), ("採用した数量の根拠", "面2", "C3", None)]
        assert mine[0][8] == "控除" and "控除しない" in mine[1][8] and "判定不能" in mine[2][8]
        assert [v[9] for v in mine] == [1.5, None, None] and mine[0][10] is None
        other = [v for v in rows if v[-1] == str(locked.id)]
        assert other[0][3] == "参考（採用は人の確定値）" and "頭打ち" in other[0][10]

    async def test_formula_a_member_shows_its_own_reason_first(self, async_db_session, seeded):
        project, beam, _locked, _broken = seeded
        db = async_db_session
        db.add(CalculationReason(id=uuid4(), project_id=project.id, member_id=beam.id, calculation_type="formwork", rule_applied="r",
                                 input_values={}, output_value=8, reasoning="COL(C1)取り合い 1.5 m² > 1.0m² → 控除対象"))
        db.add(CalculationReason(id=uuid4(), project_id=project.id, member_id=beam.id, calculation_type="formwork", rule_applied="r",
                                 input_values={}, output_value=8, reasoning="コンクリート = 1.0 m³"))
        await db.commit()
        report = {"details": [{"id": str(beam.id), "name": "G1", "type": "GIR", "floor_name": "1F", "formwork_area": 8.0,
                               "area_source": "estimation_a"}]}
        found = await evidence_report.load_contacts(db, project.id, report)
        assert found[0]["judgement"].startswith("COL(C1)取り合い") and "積算式A" in found[0]["adoption"]
        assert [item["adoption"] for item in found[1:]] == ["参考（採用は積算式A）"] * 3
        assert len(found) == 4                                                    # 控除でない式の文は入れない

    async def test_audit_pdf(self, client, async_db_session, seeded, auth_cookies):
        project, beam, _locked, broken = seeded
        data = await AuditReportService.build_report_data(async_db_session, project.id)
        by_id = {item["member_id"]: item for item in data["members"]}
        assert by_id[str(beam.id)]["evidence_lines"][0].startswith("値の根拠: 弱い")
        assert by_id[str(broken.id)]["adopted_area"] is None and by_id[str(broken.id)]["evidence_lines"]
        assert (data["cover_total"], data["detail_total"]) == (13.5, 13.5)
        assert any(line.startswith("弱い: 3部材 13.50 m²") for line in data["evidence_summary"])
        content = (await _get(client, project, "export/audit-report", auth_cookies)).content
        printed = subprocess.run(["pdftotext", "-", "-"], input=content, capture_output=True, check=True).stdout.decode()
        assert "値の根拠: 弱い" in printed and "部材の値を資料" in printed

    async def test_reports_still_come_out_when_the_evidence_cannot_be_read(self, client, async_db_session, seeded, auth_cookies,
                                                                           monkeypatch):
        project = seeded[0]

        async def broken(db, *_args):
            await db.execute(text("SELECT 1 FROM no_such_table"))

        monkeypatch.setattr(evidence_report, "load_rows", broken)
        for path in ("export/internal-breakdown", "export/excel"):
            assert "読み出せませんでした" in _sheet((await _get(client, project, path, auth_cookies)).content, "根拠の弱い数量")[0][0]
        data = await AuditReportService.build_report_data(async_db_session, project.id)
        assert "読み出せませんでした" in data["evidence_summary"][0] and data["cover_total"] == 13.5

    async def test_without_a_database(self):
        assert await attach_evidence(None, uuid4(), {"results": []}) == {"results": []}
