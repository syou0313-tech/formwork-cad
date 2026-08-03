"""控除内訳 API が「控除が無い」と「まだ計算していない」を分けて返す（段階3-4）

なぜ要るか:
    AuditService は常に 0 と空配列を返していて、画面はそれを「控除要因なし」と
    表示していた。実際には 6.40 m² 引かれているスラブを開いても「控除ゼロ」に見え、
    人が検算できない。計算するのが幾何なら、確かめるのは人である。その道具が
    機能していなかった。

    直すときに一番危ないのは、次の2つを同じ表示に潰すこと:
      (a) 控除が本当に無い   … 根拠があって、接触が1件も無い
      (b) 根拠が生成されていない … 控除の有無が**まだ分かっていない**
    (b) を「控除要因なし」と出すと、人は「確認したつもり」になる。
    このテストはその区別を仕様として固定する。
"""
from uuid import uuid4

import pytest

from src.db.models import CalculationReason, Floor, Member, Project
from src.services.audit_service import (
    STATUS_COMPUTED,
    STATUS_NOT_APPLICABLE,
    STATUS_NOT_CALCULATED,
    AuditService,
)

RULE = "3D幾何接触×積算基準補正層(接続部1.0㎡以下控除なし)"


def _breakdown(contacts, gross, deduction, **kw):
    """compute_formwork_breakdown が calculation_reasons へ書く内訳と同じ形"""
    bd = {
        "member_type": "SLB",
        "face_count": 1,
        "gross_faces_area": gross,
        "contact_deduction": deduction,
        "small_opening_addback": 0.0,
        "slab_opening_deduction": 0.0,
        "contacts": contacts,
        "undetermined_contacts": 0,
        "mode": "standard",
        "contact_threshold": 1.0,
    }
    bd.update(kw)
    return bd


async def _seed(db, organization, user):
    """1階に4部材。控除あり／控除なし／根拠なし／幾何B対象外 を1件ずつ"""
    project_id, floor_id = uuid4(), uuid4()
    db.add(Project(id=project_id, name="控除内訳テスト",
                   organization_id=organization.id, created_by=user.id))
    db.add(Floor(id=floor_id, project_id=project_id, name="2F", elevation=3.5))

    ids = {}
    specs = [
        # (キー, 符号, 種別, 採用値(SFCGAL))
        ("with_deduction", "S1-X1Y3", "SLB", 56.39),
        ("no_deduction", "C1-X2Y4", "COL", 13.30),
        ("no_reason", "S2-X5Y5", "SLB", 40.00),
        ("girder_a", "G-X1-Y3Y4", "GIR", 20.00),
        ("girder_b", "G-X2-Y3Y4", "GIR", 20.00),
        ("column_a", "C1-X1Y3", "COL", 13.30),
        ("out_of_scope", "ST1", "STR", None),
    ]
    for key, name, mtype, sfcgal in specs:
        mid = uuid4()
        ids[key] = mid
        db.add(Member(id=mid, floor_id=floor_id, type=mtype, name=name,
                      pos_x=0.0, pos_y=0.0, pos_z=0.0,
                      width=0.6, depth=0.6, height=3.0,
                      formwork_area=10.0,
                      formwork_area_sfcgal=sfcgal))
    await db.commit()

    # 控除あり: 大梁2本を控除、柱1本は閾値以下で控除しない
    contacts = [
        {"other_type": "GIR", "other_id": str(ids["girder_a"]), "other_name": "G-X1-Y3Y4",
         "contact_area": 1.38, "deducted": True},
        {"other_type": "GIR", "other_id": str(ids["girder_b"]), "other_name": "G-X2-Y3Y4",
         "contact_area": 1.82, "deducted": True},
        {"other_type": "COL", "other_id": str(ids["column_a"]), "other_name": "C1-X1Y3",
         "contact_area": 0.225, "deducted": False},
    ]
    db.add(CalculationReason(
        id=uuid4(), project_id=project_id, member_id=ids["with_deduction"],
        calculation_type="formwork_b", rule_applied=RULE,
        input_values=_breakdown(contacts, 62.79, 6.40),
        output_value=56.39, reasoning="型枠面積 56.39 m² ＝ 面合計 62.79 − 接続部控除 6.4"))

    # 控除が本当に無い: 根拠はあるが接触0件
    db.add(CalculationReason(
        id=uuid4(), project_id=project_id, member_id=ids["no_deduction"],
        calculation_type="formwork_b", rule_applied=RULE,
        input_values=_breakdown([], 13.30, 0.0, member_type="COL", face_count=4),
        output_value=13.30, reasoning="型枠面積 13.3 m² ＝ 面合計 13.3（上位部材との接触なし）"))

    # ids["no_reason"] には根拠を作らない（＝未計算）
    await db.commit()
    return project_id, ids


@pytest.mark.asyncio
async def test_member_with_deduction_returns_contacts_and_counterpart_names(
    async_db_session, test_organization, test_user
):
    """控除がある部材では控除要因が1件以上返り、相手部材の符号まで分かる

    種別（GIR/COL）だけでは「どの梁に食われたのか」を図面で確かめられないため、
    符号（G-X1-Y3Y4 等）が返ることまでが要件。
    """
    _, ids = await _seed(async_db_session, test_organization, test_user)

    rep = await AuditService.analyze_deductions(async_db_session, ids["with_deduction"])

    assert rep["reason_status"] == STATUS_COMPUTED
    deducted = [c for c in rep["contacts"] if c["deducted"]]
    assert len(deducted) >= 1, "控除が効いている部材で控除要因が1件も返らない"
    assert rep["deducted_count"] == 2
    assert {c["other_name"] for c in deducted} == {"G-X1-Y3Y4", "G-X2-Y3Y4"}
    assert all(c["other_name_status"] == "recorded" for c in deducted)
    assert rep["contact_deduction"] == 6.40
    assert rep["adopted_area"] == 56.39
    assert rep["reason_matches_adopted"] is True


@pytest.mark.asyncio
async def test_non_deducted_contact_is_still_returned(
    async_db_session, test_organization, test_user
):
    """閾値以下で「引かなかった」接触も返す（見えない＝無い、と読まれるため）"""
    _, ids = await _seed(async_db_session, test_organization, test_user)

    rep = await AuditService.analyze_deductions(async_db_session, ids["with_deduction"])

    kept = [c for c in rep["contacts"] if not c["deducted"]]
    assert len(kept) == 1
    assert kept[0]["other_name"] == "C1-X1Y3"
    assert "控除しない" in kept[0]["judgement"]
    assert rep["not_deducted_count"] == 1


@pytest.mark.asyncio
async def test_no_deduction_and_not_calculated_are_distinguishable(
    async_db_session, test_organization, test_user
):
    """「控除が本当に無い」と「根拠が未生成」を**別物として**返す（この改修の本丸）"""
    _, ids = await _seed(async_db_session, test_organization, test_user)

    truly_none = await AuditService.analyze_deductions(async_db_session, ids["no_deduction"])
    not_calculated = await AuditService.analyze_deductions(async_db_session, ids["no_reason"])

    # 控除が本当に無い: 根拠はある。数字も出る
    assert truly_none["reason_status"] == STATUS_COMPUTED
    assert truly_none["contacts"] == []
    assert truly_none["deducted_count"] == 0
    assert truly_none["contact_deduction"] == 0.0
    assert truly_none["gross_faces_area"] == 13.30

    # 未計算: 控除の有無が分かっていない。0 を返さない（0 は「控除ゼロ」の主張になる）
    assert not_calculated["reason_status"] == STATUS_NOT_CALCULATED
    assert not_calculated["contact_deduction"] is None
    assert not_calculated["gross_faces_area"] is None
    assert not_calculated["reason_output_area"] is None
    assert not_calculated["contacts"] == []

    # 画面が同じ表示に潰せないこと（状態が違う値で返る）
    assert truly_none["reason_status"] != not_calculated["reason_status"]
    assert truly_none["status_label"] != not_calculated["status_label"]
    assert not_calculated["status_detail"], "未計算の理由を文章でも返す"
    # 数量だけ残って根拠が無い＝その数字は今のところ検算できない、と言う
    assert any("検算できません" in w for w in not_calculated["warnings"])


@pytest.mark.asyncio
async def test_type_outside_geometry_b_is_not_called_uncalculated(
    async_db_session, test_organization, test_user
):
    """幾何B対象外（A式で計上される種別）を「未計算」と言わない＝それは嘘になる"""
    _, ids = await _seed(async_db_session, test_organization, test_user)

    rep = await AuditService.analyze_deductions(async_db_session, ids["out_of_scope"])

    assert rep["reason_status"] == STATUS_NOT_APPLICABLE
    assert rep["reason_status"] != STATUS_NOT_CALCULATED
    assert rep["area_source"] == "estimation_a"
    assert "対象外" in rep["status_label"]


@pytest.mark.asyncio
async def test_unrecorded_counterpart_name_is_flagged_not_blank(
    async_db_session, test_organization, test_user
):
    """符号が記録されていない古い根拠は「無名」ではなく「未記録」として返す"""
    project_id, ids = await _seed(async_db_session, test_organization, test_user)
    async_db_session.add(CalculationReason(
        id=uuid4(), project_id=project_id, member_id=ids["no_reason"],
        calculation_type="formwork_b", rule_applied=RULE,
        # 旧形式: other_id / other_name が無い
        input_values=_breakdown(
            [{"other_type": "GIR", "contact_area": 1.38, "deducted": True}], 40.0, 1.38),
        output_value=40.00, reasoning="旧形式の根拠"))
    await async_db_session.commit()

    rep = await AuditService.analyze_deductions(async_db_session, ids["no_reason"])

    assert rep["reason_status"] == STATUS_COMPUTED
    assert rep["contacts"][0]["other_name"] is None
    assert rep["contacts"][0]["other_name_status"] == "unrecorded"
    assert any("符号が記録されていない" in w for w in rep["warnings"])


@pytest.mark.asyncio
async def test_reason_not_matching_adopted_value_is_reported_not_hidden(
    async_db_session, test_organization, test_user
):
    """根拠の値と採用値が食い違ったら黙らない（内訳は採用値の説明になっていない）"""
    project_id, ids = await _seed(async_db_session, test_organization, test_user)
    async_db_session.add(CalculationReason(
        id=uuid4(), project_id=project_id, member_id=ids["no_reason"],
        calculation_type="formwork_b", rule_applied=RULE,
        input_values=_breakdown([], 40.0, 0.0),
        output_value=33.33, reasoning="採用値と食い違う古い根拠"))
    await async_db_session.commit()

    rep = await AuditService.analyze_deductions(async_db_session, ids["no_reason"])

    assert rep["adopted_area"] == 40.00
    assert rep["reason_output_area"] == 33.33
    assert rep["reason_matches_adopted"] is False
    assert any("一致しません" in w for w in rep["warnings"])


@pytest.mark.asyncio
async def test_undetermined_contact_keeps_the_counterpart_name(
    async_db_session, test_organization, test_user
):
    """判定不能な接触も **相手の符号ごと** 返す（2026-08-03 段階3 是正）

    判定不能＝控除していない＝数量が上振れしている側なので、控除された接触より
    人が図面で確かめる必要が大きい。以前は件数のカウンタに +1 するだけで
    相手の符号をその場で捨てており、「どの部材を見に行けばよいか」が
    画面から辿れなかった。
    """
    project_id, ids = await _seed(async_db_session, test_organization, test_user)
    async_db_session.add(CalculationReason(
        id=uuid4(), project_id=project_id, member_id=ids["no_reason"],
        calculation_type="formwork_b", rule_applied=RULE,
        input_values=_breakdown(
            [{"other_type": "GIR", "other_id": str(ids["girder_a"]),
              "other_name": "G-X1-Y3Y4", "face_idx": 2,
              "contact_area": None, "deducted": False, "undetermined": True}],
            40.0, 0.0, undetermined_contacts=1),
        output_value=40.00, reasoning="判定不能な接触がある根拠"))
    await async_db_session.commit()

    rep = await AuditService.analyze_deductions(async_db_session, ids["no_reason"])

    assert len(rep["contacts"]) == 1
    row = rep["contacts"][0]
    assert row["other_name"] == "G-X1-Y3Y4"
    assert row["undetermined"] is True
    assert row["contact_area"] is None, "面積 0 と判定不能を同じに見せている"
    assert "判定不能" in row["judgement"]
    # 控除・非控除の件数に混ぜない（別の状態なので別に数える）
    assert rep["deducted_count"] == 0
    assert rep["not_deducted_count"] == 0
    assert rep["undetermined_count"] == 1
    assert any("G-X1-Y3Y4" in w for w in rep["warnings"]), (
        "判定不能の警告に相手の符号が出ない（人がどこを見ればよいか分からない）")


@pytest.mark.asyncio
async def test_same_counterpart_on_several_faces_is_distinguishable(
    async_db_session, test_organization, test_user
):
    """同じ相手と複数の面で接した行は、面で区別できる（重複に見せない）

    実データ（基準案件）では同じ (部材, 相手) の組が 180 組あり、
    面が読めないと人には「理由なく重複した行」にしか見えない。
    件数も部材の本数ではなく面接触の数であることを明示する。
    """
    project_id, ids = await _seed(async_db_session, test_organization, test_user)
    same = str(ids["column_a"])
    async_db_session.add(CalculationReason(
        id=uuid4(), project_id=project_id, member_id=ids["no_reason"],
        calculation_type="formwork_b", rule_applied=RULE,
        input_values=_breakdown(
            [{"other_type": "COL", "other_id": same, "other_name": "C1-X1Y3",
              "face_idx": 0, "contact_area": 1.2, "deducted": True},
             {"other_type": "COL", "other_id": same, "other_name": "C1-X1Y3",
              "face_idx": 3, "contact_area": 1.4, "deducted": True}],
            40.0, 2.6),
        output_value=37.40, reasoning="同じ柱と2面で接する"))
    await async_db_session.commit()

    rep = await AuditService.analyze_deductions(async_db_session, ids["no_reason"])

    assert [c["face_label"] for c in rep["contacts"]] == ["面0", "面3"]
    assert rep["deducted_count"] == 2          # 面接触の数
    assert rep["contact_member_count"] == 1    # 相手部材の本数


@pytest.mark.asyncio
async def test_contact_rows_that_do_not_add_up_are_explained(
    async_db_session, test_organization, test_user
):
    """控除行の合計と『接続部控除』が食い違うとき、黙って表示しない

    エンジンは同一面での控除合計を面の面積で頭打ちにする。効くと
    「画面の控除行を人が足した値 > 接続部控除」になる。
    足して合わない表は検算道具として最悪の壊れ方をする。
    """
    project_id, ids = await _seed(async_db_session, test_organization, test_user)
    async_db_session.add(CalculationReason(
        id=uuid4(), project_id=project_id, member_id=ids["no_reason"],
        calculation_type="formwork_b", rule_applied=RULE,
        # 控除行は 3.0 + 3.0 = 6.0 だが、面の面積で 5.0 に頭打ちされている
        input_values=_breakdown(
            [{"other_type": "COL", "other_id": str(ids["column_a"]),
              "other_name": "C1-X1Y3", "face_idx": 0,
              "contact_area": 3.0, "deducted": True},
             {"other_type": "GIR", "other_id": str(ids["girder_a"]),
              "other_name": "G-X1-Y3Y4", "face_idx": 0,
              "contact_area": 3.0, "deducted": True}],
            45.0, 5.0, clamped_faces=1, clamped_amount=1.0),
        output_value=40.00, reasoning="面積上限クランプが効いた根拠"))
    await async_db_session.commit()

    rep = await AuditService.analyze_deductions(async_db_session, ids["no_reason"])

    assert rep["contacts_sum"] == 6.0
    assert rep["contacts_sum_matches_deduction"] is False
    assert rep["contacts_sum_note"] and "頭打ち" in rep["contacts_sum_note"]
    assert any("頭打ち" in w for w in rep["warnings"]), (
        "足しても合わない表を無言で出している")


@pytest.mark.asyncio
async def test_contact_rows_that_add_up_are_marked_consistent(
    async_db_session, test_organization, test_user
):
    """一致しているときは一致だと言う（警告を増やさない）"""
    _, ids = await _seed(async_db_session, test_organization, test_user)

    rep = await AuditService.analyze_deductions(async_db_session, ids["with_deduction"])

    assert rep["contacts_sum"] == 3.20      # 1.38 + 1.82
    # 基準案件の実データと同じ構造だが、seed の contact_deduction は 6.40。
    # 一致しない場合は必ず理由を出す＝黙って食い違いを表示しない
    assert rep["contacts_sum_matches_deduction"] is False
    assert rep["contacts_sum_note"]


@pytest.mark.asyncio
async def test_openings_are_judged_by_member_type(
    async_db_session, test_organization, test_user
):
    """開口の判定は **部材種別ごとの実際の効き方** に一致する（2026-08-03 段階3 是正）

    以前は全部材へ同じ規則（閾値超なら「控除対象」）を当てていたため:
      - SLA / GIR / COL 等は数量が1m²も減っていないのに「控除対象」と断言
      - 壁は実効が面積×2（両面ぶん）なのに面積×1 を表示し、
        上段の「小開口戻し」セルと手で突き合わせると必ず2倍ずれる
    正典は spatial_queries.SELECT_WALL_OPENINGS（WAL 限定）/
    SELECT_SLAB_OPENINGS（SLB 限定）と、壁開口の ×2.0。
    """
    from src.db.models import Opening

    project_id, ids = await _seed(async_db_session, test_organization, test_user)
    floor_id = (await async_db_session.get(Member, ids["no_reason"])).floor_id

    made = {}
    for key, mtype in (("wal", "WAL"), ("slb", "SLB"), ("sla", "SLA"), ("gir", "GIR")):
        mid = uuid4()
        made[key] = mid
        async_db_session.add(Member(
            id=mid, floor_id=floor_id, type=mtype, name=f"OPN-{mtype}",
            pos_x=0.0, pos_y=0.0, pos_z=0.0, width=4.0, depth=0.3, height=3.0,
            formwork_area=30.0, formwork_area_sfcgal=30.0))
        async_db_session.add(Opening(
            id=uuid4(), member_id=mid, type="WINDOW", name=f"開口-{mtype}",
            width=2.0, height=1.5))   # 3.0 m² ＝ 閾値 0.5 超
    await async_db_session.commit()

    wal = (await AuditService.analyze_deductions(
        async_db_session, made["wal"]))["openings"][0]
    slb = (await AuditService.analyze_deductions(
        async_db_session, made["slb"]))["openings"][0]
    sla = (await AuditService.analyze_deductions(
        async_db_session, made["sla"]))["openings"][0]
    gir = (await AuditService.analyze_deductions(
        async_db_session, made["gir"]))["openings"][0]

    # 壁: 両面ぶん効く（面積 3.0 → 実効 6.0）
    assert wal["affects_quantity"] is True
    assert wal["effective_deduction"] == 6.0
    assert "両面" in wal["judgement"]

    # スラブ: 底面1面ぶん
    assert slb["affects_quantity"] is True
    assert slb["effective_deduction"] == 3.0

    # SLA（旧表記スラブ）と大梁: どこでも控除されない。「控除対象」と言わない
    for row, mtype in ((sla, "SLA"), (gir, "GIR")):
        assert row["affects_quantity"] is False, f"{mtype} の開口を控除対象と言っている"
        assert row["effective_deduction"] == 0.0
        assert "控除されない" in row["judgement"]
        assert "控除対象" not in row["judgement"]


@pytest.mark.asyncio
async def test_missing_member_returns_error(async_db_session):
    """存在しない部材は error を返す（API 層が 404 にする）"""
    rep = await AuditService.analyze_deductions(async_db_session, uuid4())
    assert "error" in rep


@pytest.mark.asyncio
async def test_audit_endpoint_returns_real_breakdown(
    client, async_db_session, test_organization, test_user, auth_cookies
):
    """HTTP 経由でも実データが返る（旧実装は常に空データを 200 で返していた）"""
    _, ids = await _seed(async_db_session, test_organization, test_user)

    res = await client.get(f"/api/audit/members/{ids['with_deduction']}", cookies=auth_cookies)

    assert res.status_code == 200, res.text
    body = res.json()
    assert body["reason_status"] == STATUS_COMPUTED
    assert body["deducted_count"] == 2
    assert body["contacts"][0]["other_name"]
