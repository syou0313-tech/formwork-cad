"""型枠の区分（面ごと）で内訳の行を分ける（2026-11-11・計画の追記 2 の確認 3-5）。実際の計算の保存値で確かめる。

面積の計算は変えない。採用済みの面積（部材ごとに 0.01㎡ に丸め済み）を、区分ごとの行へ入れるだけ。
期待値は、この試験の中で保存値（部材の採用済みの面積・根拠に保存された底受けの面積）を SQL で読み、
区分の部品（face_classes）を使わずに作る。

確かめること:
  - 足した区分も決まりも無い案件は、今までと同じ行・同じ合計（在来型枠の合計＝全体の合計）
  - 底面の決まりを入れると、底面の分（保存済みの底受けを 0.01㎡ に丸めた値）だけが底面の区分の行へ移る
  - 区分で分けても、行の合計は部材の採用済みの面積の合計と変わらない
  - 部材ごとの指定は決まりより強い
  - 人が数量を固定した部材は分けない（件数を出す）
  - 承認の時の係数が掛かった後も、分けた分の和は採用済みの面積
"""
from uuid import uuid4

import pytest
from sqlalchemy import text

from src.db.models import Floor, Member, Project
from src.services.estimation_service import EstimationService
from src.services.quantity_read_service import QuantityReadService
from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
from src.utils.jis_round import jis_round

DECK = {"code": "FERRO_DECK", "name": "フェローデッキ", "total": "separate"}
DECORATIVE = {"code": "DECORATIVE", "name": "化粧打放型枠", "total": "conventional"}
BOTTOM_RULE = {"id": "r1", "face": "bottom", "class": "FERRO_DECK", "types": ["SLB", "GIR"]}


async def _calculated_project(db, user, organization, settings=None, **member_extra):
    """離して置いた梁・床板・柱（互いに接しない）。実際の立体計算と積算式で数量を保存する"""
    project = Project(id=uuid4(), name="面ごとの区分", created_by=user.id, organization_id=organization.id,
                      settings=settings)
    floor = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=0)
    members = {
        # 梁 5.0 × 0.4 × 0.6（底面 5.0 × 0.4 = 2.00㎡）
        "beam": Member(id=uuid4(), floor_id=floor.id, name="G1", type="GIR", width=5, depth=.4, height=.6,
                       pos_x=0, pos_y=0, pos_z=3, **member_extra.get("beam", {})),
        # 床板 4.0 × 3.0 × 0.15（底面 12.00㎡）
        "slab": Member(id=uuid4(), floor_id=floor.id, name="S15", type="SLB", width=4, depth=3, height=.15,
                       pos_x=20, pos_y=0, pos_z=3, **member_extra.get("slab", {})),
        # 柱 0.6 × 0.6 × 3.0（底面なし）
        "column": Member(id=uuid4(), floor_id=floor.id, name="C1", type="COL", width=.6, depth=.6, height=3,
                         pos_x=40, pos_y=0, pos_z=1.5, **member_extra.get("column", {})),
    }
    db.add_all([project, floor, *members.values()])
    await db.commit()
    ids = {name: str(member.id) for name, member in members.items()}
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.run_optimized_pipeline(db, project.id)
    await EstimationService.calculate_project(db, project.id)
    await db.commit()
    return project.id, ids


async def _saved(db, project_id):
    """保存値を SQL で読む（区分の部品を使わない）。部材 ID → (採用済みの面積, 底受けの面積)"""
    rows = (await db.execute(text("""
        SELECT m.id::text AS id, m.type, m.is_locked, m.formwork_area, m.formwork_area_sfcgal,
               (SELECT r.input_values -> 'bottom_formwork' ->> 'net_area_m2' FROM calculation_reasons r
                 WHERE r.member_id = m.id AND r.calculation_type = 'formwork_b'
                 ORDER BY r.created_at DESC, r.id DESC LIMIT 1) AS bottom_b,
               (SELECT r.input_values -> 'bottom_formwork' ->> 'net_area_m2' FROM calculation_reasons r
                 WHERE r.member_id = m.id AND r.calculation_type = 'formwork'
                 ORDER BY r.created_at DESC, r.id DESC LIMIT 1) AS bottom_a
        FROM members m JOIN floors f ON f.id = m.floor_id WHERE f.project_id = :pid
    """), {"pid": project_id})).fetchall()
    out = {}
    for row in rows:
        geometry = row.formwork_area_sfcgal is not None and not row.is_locked
        adopted = jis_round(row.formwork_area_sfcgal if geometry else row.formwork_area, 2)
        bottom = row.bottom_b if geometry else row.bottom_a
        out[row.id] = (adopted, None if bottom is None else float(bottom))
    return out


def _class_areas(summary):
    return {item["code"]: item["formwork_area"] for item in summary["by_class"]}


def _rows_for(summary, member_id):
    return sorted((row["formwork_type"], row["formwork_area"]) for row in summary["by_breakdown"]
                  if member_id in row["member_ids"])


async def _set_settings(db, project_id, settings):
    project = await db.get(Project, project_id)
    project.settings = settings
    await db.commit()


async def test_project_without_classes_keeps_todays_rows_and_totals(async_db_session, test_organization, test_user):
    db = async_db_session
    pid, ids = await _calculated_project(db, test_user, test_organization)
    saved = await _saved(db, pid)
    # 底受けの面積は、形から決まる値（独立の期待値）
    assert saved[ids["beam"]][1] == pytest.approx(2.0, abs=1e-6)
    assert saved[ids["slab"]][1] == pytest.approx(12.0, abs=1e-6)
    assert saved[ids["column"]][1] == pytest.approx(0.0, abs=1e-6)

    summary = (await QuantityReadService.read_project_quantities(db, pid))["summary"]
    total = jis_round(sum(area for area, _ in saved.values()), 2)
    assert summary["total_formwork"] == total
    assert {row["formwork_type"] for row in summary["by_breakdown"]} == {"NORMAL"}
    assert sum(len(row["member_ids"]) for row in summary["by_breakdown"]) == 3      # 1 部材 1 行
    assert summary["by_class"] == [{"code": "NORMAL", "name": "普通型枠", "total": "conventional",
                                    "formwork_area": total, "count": 3}]
    assert summary["separate_classes"] == [] and summary["conventional_total"] == total
    assert summary["face_classes"] == {"split_members": 0, "unsplit_members": 0, "unsplit_member_ids": [],
                                       "undecided_rule_members": 0, "notes": []}
    assert [item["label"] for item in summary["by_classification"]] == ["普通型枠 地上部"]


async def test_bottom_rule_moves_only_the_bottom_part_and_keeps_the_total(
        async_db_session, test_organization, test_user):
    db = async_db_session
    pid, ids = await _calculated_project(db, test_user, test_organization)
    before = (await QuantityReadService.read_project_quantities(db, pid))["summary"]
    await _set_settings(db, pid, {"formwork_classes": [DECK], "face_class_rules": [BOTTOM_RULE]})
    summary = (await QuantityReadService.read_project_quantities(db, pid))["summary"]
    saved = await _saved(db, pid)

    # 独立の期待値: 底面の分＝保存済みの底受けを 0.01㎡ に丸めた値、側面の分＝採用済みの面積 − 底面の分
    beam_area, slab_area, column_area = (saved[ids[name]][0] for name in ("beam", "slab", "column"))
    assert _rows_for(summary, ids["beam"]) == [("FERRO_DECK", 2.0), ("NORMAL", jis_round(beam_area - 2.0, 2))]
    assert beam_area > 2.0
    slab_side = jis_round(slab_area - 12.0, 2)
    assert _rows_for(summary, ids["slab"]) == sorted(
        [("FERRO_DECK", 12.0)] + ([("NORMAL", slab_side)] if slab_side > 0 else []))
    assert _rows_for(summary, ids["column"]) == [("NORMAL", column_area)]     # 決まりの種類に無い部材はそのまま

    # 区分で分けても、行の合計・全体の合計は変わらない
    total = jis_round(beam_area + slab_area + column_area, 2)
    assert summary["total_formwork"] == before["total_formwork"] == total
    assert jis_round(sum(row["formwork_area"] for row in summary["by_breakdown"]), 2) == total
    assert jis_round(sum(item["formwork_area"] for item in summary["by_classification"]), 2) == total
    # 区分ごとの合計と、在来型枠の合計（＝全体 − 別の行にする区分）
    assert _class_areas(summary) == {"NORMAL": jis_round(total - 14.0, 2), "FERRO_DECK": 14.0}
    assert summary["separate_classes"] == [{"code": "FERRO_DECK", "name": "フェローデッキ", "total": "separate",
                                            "formwork_area": 14.0, "count": 2}]
    assert summary["conventional_total"] == jis_round(total - 14.0, 2)
    assert summary["face_classes"]["split_members"] == 2      # 梁と床板（柱は決まりが当たらない）
    assert summary["face_classes"]["unsplit_members"] == 0
    # 体積は面で分けない（合計が変わらない）
    assert summary["total_concrete"] == before["total_concrete"]
    assert jis_round(sum(row["concrete_volume"] for row in summary["by_breakdown"]), 3) == before["total_concrete"]
    # 行の名前と単価のキーは区分ごと（足した区分はほかの区分の単価へ落ちない）
    deck_rows = [row for row in summary["by_breakdown"] if row["formwork_type"] == "FERRO_DECK"]
    assert {row["class_label"] for row in deck_rows} == {"フェローデッキ 地上部"}
    assert all(row["item_key"].startswith("CORE:FERRO_DECK:ABOVE_GROUND:") for row in deck_rows)
    assert all(all(key.startswith("CORE:FERRO_DECK:") for key in row["item_key_candidates"]) for row in deck_rows)
    assert "フェローデッキ 地上部" in [item["label"] for item in summary["by_classification"]]
    assert summary["face_classes"]["notes"][0].startswith("型枠の区分（足したもの）: フェローデッキ（別の行にする）")


async def test_member_choice_beats_the_rule(async_db_session, test_organization, test_user):
    db = async_db_session
    pid, ids = await _calculated_project(
        db, test_user, test_organization,
        settings={"formwork_classes": [DECK, DECORATIVE], "face_class_rules": [BOTTOM_RULE]},
        beam={"bottom_class": "DECORATIVE", "side_class": "DECORATIVE"}, slab={"bottom_class": "NORMAL"})
    summary = (await QuantityReadService.read_project_quantities(db, pid))["summary"]
    saved = await _saved(db, pid)
    # 梁: 側面も底面も部材の指定（同じ区分なので分かれない）
    assert _rows_for(summary, ids["beam"]) == [("DECORATIVE", saved[ids["beam"]][0])]
    # 床板: 底面の指定が「普通」＝側面と同じなので、決まり（フェローデッキ）は効かない
    assert _rows_for(summary, ids["slab"]) == [("NORMAL", saved[ids["slab"]][0])]
    assert "FERRO_DECK" not in _class_areas(summary)
    # 化粧打放は在来型枠の合計に入る区分
    assert summary["separate_classes"] == [] and summary["conventional_total"] == summary["total_formwork"]


async def test_locked_member_is_not_split_and_is_counted(async_db_session, test_organization, test_user):
    db = async_db_session
    pid, ids = await _calculated_project(db, test_user, test_organization)
    # 人が数量を固定した梁（固定した総量からは底面を推し量らない）
    await db.execute(text("UPDATE members SET is_locked = true, formwork_area = 9.99 WHERE id = :id"),
                     {"id": ids["beam"]})
    await db.commit()
    await _set_settings(db, pid, {"formwork_classes": [DECK], "face_class_rules": [BOTTOM_RULE]})
    summary = (await QuantityReadService.read_project_quantities(db, pid))["summary"]
    assert _rows_for(summary, ids["beam"]) == [("NORMAL", 9.99)]
    assert summary["face_classes"]["unsplit_members"] == 1
    assert summary["face_classes"]["unsplit_member_ids"] == [ids["beam"]]
    assert any("分けていない部材: 1 件" in note for note in summary["face_classes"]["notes"])
    assert jis_round(sum(row["formwork_area"] for row in summary["by_breakdown"]), 2) == summary["total_formwork"]


async def test_split_follows_the_approval_factor(async_db_session, test_organization, test_user):
    db = async_db_session
    pid, ids = await _calculated_project(db, test_user, test_organization,
                                         settings={"formwork_classes": [DECK], "face_class_rules": [BOTTOM_RULE]})
    unscaled = await _saved(db, pid)
    await Spatial.apply_approval_lock(db, pid, 1.1)
    project = await db.get(Project, pid)
    project.settings = {**project.settings, "status": "approved", "safety_factor": 1.1}
    await db.commit()
    summary = (await QuantityReadService.read_project_quantities(db, pid))["summary"]
    beam_scaled = jis_round(unscaled[ids["beam"]][0] * 1.1, 2)
    # 底面の分も同じ係数（2.00 × 1.1 = 2.20）。和は、係数の掛かった採用済みの面積
    assert _rows_for(summary, ids["beam"]) == [("FERRO_DECK", 2.2), ("NORMAL", jis_round(beam_scaled - 2.2, 2))]
    assert jis_round(sum(row["formwork_area"] for row in summary["by_breakdown"]), 2) == summary["total_formwork"]
    assert summary["face_classes"]["unsplit_members"] == 0


# ---------------------------------------------------------------- 帳票（内訳書の Excel・画面の行・根拠書）
def _excel_lines(content: bytes) -> list[list[str]]:
    from io import BytesIO

    from openpyxl import load_workbook
    lines = []
    for sheet in load_workbook(BytesIO(content), data_only=False).worksheets:
        for row in sheet.iter_rows(values_only=True):
            cells = ["" if cell is None else str(cell) for cell in row]
            if any(cells):
                lines.append(cells)
    return lines


async def test_reports_show_added_classes_rules_and_the_split_of_the_subtotal(
        async_db_session, test_organization, test_user):
    from src.services.audit_report_service import AuditReportService
    from src.services.internal_breakdown_export_service import InternalBreakdownExportService

    db = async_db_session
    pid, ids = await _calculated_project(db, test_user, test_organization,
                                         settings={"formwork_classes": [DECK], "face_class_rules": [BOTTOM_RULE]})
    saved = await _saved(db, pid)
    total = jis_round(sum(area for area, _ in saved.values()), 2)
    conventional = jis_round(total - 14.0, 2)

    # 画面の行（内訳のタブ）: 区分の名前・合計の扱い・区分ごとの合計
    rows = await InternalBreakdownExportService.rows(db, pid)
    core = next(section for section in rows["sections"] if section["key"] == "core")
    deck_rows = [row for row in core["rows"] if row["class_code"] == "FERRO_DECK"]
    assert deck_rows and all(row["class_name"] == "フェローデッキ" and row["class_total"] == "separate"
                             for row in deck_rows)
    assert all(row["unit_price"] is None and row["unit_price_missing"] for row in deck_rows)   # 単価は未登録のまま
    assert jis_round(sum(row["quantity"] for row in deck_rows), 2) == 14.0
    assert core["subtotal"] == total == rows["total_formwork"]
    assert rows["conventional_total"] == conventional
    assert [(item["code"], item["formwork_area"]) for item in rows["separate_classes"]] == [("FERRO_DECK", 14.0)]
    assert rows["face_classes"]["split_members"] == 2

    # 内訳書（Excel）: 区分の行・小計の内訳・前書きに区分と決まり
    lines = _excel_lines(await InternalBreakdownExportService.export(db=db, project_id=pid, project_name="面ごとの区分"))
    flat = [" | ".join(line) for line in lines]
    assert any("フェローデッキ 地上部" in line for line in flat)
    split = {line[1]: float(line[3]) for line in lines if line[1].startswith("　うち ")}
    assert split == {"　うち 在来型枠の合計": conventional, "　うち フェローデッキ": 14.0}
    assert any("型枠の区分（足したもの）: フェローデッキ（別の行にする）" in line for line in flat)
    assert any("区分の決まり 1: 種類 SLB・GIR の底面 → フェローデッキ" in line for line in flat)

    # 根拠書: 区分別の集計に足した区分が並び、小計の内訳が付く
    data = await AuditReportService.build_report_data(db, pid, "面ごとの区分")
    assert "フェローデッキ 地上部" in [item["label"] for item in data["by_classification"]]
    assert data["class_split_lines"] == [f"うち 在来型枠の合計: {conventional} m²", "うち フェローデッキ: 14.0 m²"]
    assert any("区分の決まり 1" in note for note in data["calculation_rule_notes"])
    assert (await AuditReportService.export(db, pid, "面ごとの区分"))[:4] == b"%PDF"


async def test_conventional_total_excludes_special_formwork_on_screen_and_reports_alike(
        async_db_session, test_organization, test_user):
    """特殊型枠（溝・釜場など。内訳書では別の節）のある案件でも、画面と帳票の「在来型枠の合計」は同じ数字。

    在来型枠の合計 ＝「別の行にする」区分でない区分の行の合計。特殊型枠は入れない。
    在来型枠の合計 ＋ 別の行の区分 ＋ 特殊型枠 ＝ 全体の合計。
    2026-11-11 レビュー: 集計だけが「全体 − 別の行の区分」で作っていて、特殊型枠の分だけ帳票と食い違った。
    """
    from src.services.audit_report_service import AuditReportService
    from src.services.internal_breakdown_export_service import InternalBreakdownExportService

    db = async_db_session
    pid, ids = await _calculated_project(db, test_user, test_organization,
                                         settings={"formwork_classes": [DECK], "face_class_rules": [BOTTOM_RULE]})
    floor_id = (await db.execute(text("SELECT id FROM floors WHERE project_id = :pid"), {"pid": pid})).scalar_one()
    # 釜場（特殊型枠）を 1 つ、計算済みの保存値つきで足す（ほかの部材から離して置く）
    pit = Member(id=uuid4(), floor_id=floor_id, name="釜場1", type="KMB", width=1.0, depth=1.0, height=0.5,
                 pos_x=60, pos_y=0, pos_z=-0.25, formwork_area=3.0, concrete_volume=0.0)
    db.add(pit)
    await db.commit()
    await EstimationService.calculate_project(db, pid)
    await db.commit()

    summary = (await QuantityReadService.read_project_quantities(db, pid))["summary"]
    special = jis_round(sum(item["formwork_area"] for item in summary["special_formwork"]), 2)
    assert special > 0, summary["special_formwork"]
    rows_total = jis_round(sum(row["formwork_area"] for row in summary["by_breakdown"]), 2)
    assert summary["total_formwork"] == jis_round(rows_total + special, 2)
    assert summary["special_total"] == special
    # 独立の期待値: 型枠工事の行の合計から、別の行の区分（梁 2.00 ＋ 床板 12.00）を引いたもの
    conventional = jis_round(rows_total - 14.0, 2)
    assert summary["conventional_total"] == conventional
    assert jis_round(summary["conventional_total"] + 14.0 + special, 2) == summary["total_formwork"]

    rows = await InternalBreakdownExportService.rows(db, pid)
    assert rows["conventional_total"] == conventional and rows["special_total"] == special
    lines = _excel_lines(await InternalBreakdownExportService.export(db=db, project_id=pid, project_name="特殊型枠あり"))
    split = {line[1]: float(line[3]) for line in lines if line[1].startswith("　うち ")}
    assert split == {"　うち 在来型枠の合計": conventional, "　うち フェローデッキ": 14.0}
    data = await AuditReportService.build_report_data(db, pid, "特殊型枠あり")
    assert data["class_split_lines"] == [f"うち 在来型枠の合計: {conventional} m²", "うち フェローデッキ: 14.0 m²"]


async def test_rule_on_a_floor_without_members_is_printed_with_the_floor_name(
        async_db_session, test_organization, test_user):
    """積算の前に用意した決まり（部材がまだ無い階）も、帳票の前書きに階の名前で出る（「無い階」としない）"""
    db = async_db_session
    pid, ids = await _calculated_project(db, test_user, test_organization)
    roof = Floor(id=uuid4(), project_id=pid, name="RF", elevation=12.0)
    db.add(roof)
    await db.commit()
    rule = {"id": "r-roof", "face": "bottom", "class": "FERRO_DECK", "types": ["SLB"], "floors": [str(roof.id)]}
    await _set_settings(db, pid, {"formwork_classes": [DECK], "face_class_rules": [rule]})
    summary = (await QuantityReadService.read_project_quantities(db, pid))["summary"]
    notes = summary["face_classes"]["notes"]
    assert any("区分の決まり 1" in note and "RF" in note for note in notes), notes
    assert not any("無い階" in note for note in notes), notes


async def test_reports_of_a_project_without_classes_are_unchanged(async_db_session, test_organization, test_user):
    from src.services.audit_report_service import AuditReportService
    from src.services.internal_breakdown_export_service import InternalBreakdownExportService

    db = async_db_session
    pid, _ = await _calculated_project(db, test_user, test_organization)
    rows = await InternalBreakdownExportService.rows(db, pid)
    assert rows["separate_classes"] == [] and rows["conventional_total"] == rows["total_formwork"]
    lines = _excel_lines(await InternalBreakdownExportService.export(db=db, project_id=pid, project_name="x"))
    assert not any(cell.startswith("　うち ") for line in lines for cell in line)
    assert not any("型枠の区分（足したもの）" in cell or "区分の決まり" in cell for line in lines for cell in line)
    data = await AuditReportService.build_report_data(db, pid, "x")
    assert data["class_split_lines"] == []
    assert not any("区分" in note and "決まり" in note for note in data["calculation_rule_notes"])


async def test_member_parts_read_matches_the_rows(async_db_session, test_organization, test_user):
    """部材ごとの分け方の読み出し（GET /face-classes/members の中身）は、内訳の行と同じ分け方"""
    db = async_db_session
    pid, ids = await _calculated_project(db, test_user, test_organization,
                                         settings={"formwork_classes": [DECK], "face_class_rules": [BOTTOM_RULE]},
                                         column={"side_class": "EXPOSED"})
    saved = await _saved(db, pid)
    data = await QuantityReadService.read_face_parts(db, pid)
    by_id = {item["member_id"]: item for item in data["members"]}
    beam, slab, column = (by_id[ids[name]] for name in ("beam", "slab", "column"))
    assert (beam["side"], beam["bottom"], beam["side_source"], beam["bottom_source"]) == (
        "NORMAL", "FERRO_DECK", "default", "rule")
    assert [(p["class"], p["face"], p["area"]) for p in beam["parts"]] == [
        ("NORMAL", "side", jis_round(saved[ids["beam"]][0] - 2.0, 2)), ("FERRO_DECK", "bottom", 2.0)]
    assert beam["bottom_class_name"] == "フェローデッキ" and beam["adopted_area"] == saved[ids["beam"]][0]
    assert sum(p["area"] for p in slab["parts"]) == pytest.approx(saved[ids["slab"]][0], abs=0.005)
    # 柱: 側面は部材の指定（打放）、底面は決まりの種類に無いので側面と同じ → 分かれない
    assert (column["side"], column["bottom"], column["side_source"], column["bottom_source"]) == (
        "EXPOSED", "EXPOSED", "member", "side")
    assert [(p["class"], p["face"]) for p in column["parts"]] == [("EXPOSED", "all")]
    # 行の区分ごとの合計と、部材ごとの分の合計が一致する
    summary = (await QuantityReadService.read_project_quantities(db, pid))["summary"]
    totals: dict = {}
    for item in data["members"]:
        for part in item["parts"]:
            totals[part["class"]] = jis_round(totals.get(part["class"], 0.0) + part["area"], 2)
    assert totals == _class_areas(summary)
    assert data["summary"]["split_members"] == summary["face_classes"]["split_members"] == 2
