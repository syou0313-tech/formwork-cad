"""積算の設定 4 つ（2026-11-11）の保存・要再計算・監査・承認の指紋・積算準備（底盤の候補・高さが同じ階）。

設定（projects.settings）と既定（基準どおり。基準に定めの無いものは判断した既定）:
  structure_type          rahmen（既定）/ wall
  same_type_order         ew_first（既定）/ ns_first
  foundation_beam_column  column_through（既定）/ beam_through
  cross_floor_contacts    true（既定）/ false
PUT /api/projects/{id} は決めた値だけを受け付け、null はキーを外して既定に戻す。不正値は 422（日本語）。
"""
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from src.db.models import Floor, Member, OperationLog, Project
from src.services.calculation_constants import (
    QUANTITY_OPTION_DEFAULTS,
    QUANTITY_OPTION_ERRORS,
    calculation_settings_summary,
)
from src.services.calculation_scope_review import build_scope_review
from src.services.calculation_staleness import QUANTITY_SETTING_KEYS, stale_reason_for_settings

CHOICES = [("structure_type", "wall"), ("structure_type", "rahmen"),
           ("same_type_order", "ns_first"), ("same_type_order", "ew_first"),
           ("foundation_beam_column", "beam_through"), ("foundation_beam_column", "column_through"),
           ("cross_floor_contacts", False), ("cross_floor_contacts", True)]
NON_DEFAULT = {"structure_type": "wall", "same_type_order": "ns_first",
               "foundation_beam_column": "beam_through", "cross_floor_contacts": False}
LABELS = {"structure_type": "構造の種類", "same_type_order": "同じ種類の部材が交わる所の順序",
          "foundation_beam_column": "基礎梁と柱の取り合い", "cross_floor_contacts": "別の階の部材との重なりの判定"}


async def _project(db, organization, user, settings=None, name="積算の設定"):
    project = Project(id=uuid4(), name=name, organization_id=organization.id,
                      created_by=user.id, settings=settings)
    db.add(project)
    await db.commit()
    return project


async def _logs(db, project_id):
    return (await db.execute(select(OperationLog).where(
        OperationLog.project_id == project_id).order_by(OperationLog.seq))).scalars().all()


# ---------------------------------------------------------------------------------------------
# 保存（PUT /api/projects/{id}）
# ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("key,value", CHOICES)
async def test_valid_value_is_saved_marked_stale_and_audited(
    client, async_db_session, test_organization, test_user, auth_cookies, key, value,
):
    db = async_db_session
    project = await _project(db, test_organization, test_user)
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {key: value}})
    assert response.status_code == 200, response.text
    assert response.json()["settings"][key] == value
    await db.refresh(project)
    assert project.settings[key] == value
    # 要再計算は計算が使う値（resolve_*）で比べる。既定と同じ値を書いただけでは数量が変わらない
    if value == QUANTITY_OPTION_DEFAULTS[key]:
        assert project.calculation_stale_at is None
    else:
        assert project.calculation_stale_at is not None
        assert project.calculation_stale_reason == f"{LABELS[key]}の変更"
    # 監査は書いた値そのものの変更を残す（未設定 → 値）
    entry = [log for log in await _logs(db, project.id) if log.action_type == "SETTINGS_UPDATE"]
    assert len(entry) == 1
    assert entry[0].old_value == {key: None} and entry[0].new_value == {key: value}


@pytest.mark.parametrize("stored", ["non_default", "default"])
@pytest.mark.parametrize("key", list(NON_DEFAULT))
async def test_null_removes_the_key_and_returns_to_the_default(
    client, async_db_session, test_organization, test_user, auth_cookies, key, stored,
):
    db = async_db_session
    value = NON_DEFAULT[key] if stored == "non_default" else QUANTITY_OPTION_DEFAULTS[key]
    project = await _project(db, test_organization, test_user, {key: value, "embedded_hardware": []})
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {key: None}})
    assert response.status_code == 200, response.text
    await db.refresh(project)
    assert key not in project.settings  # null を保存しない（計算は既定で読む）
    assert project.settings == {"embedded_hardware": []}
    # 既定と違う値を外すと数量が変わる（要再計算）。既定と同じ値を外しても数量は変わらない
    assert (project.calculation_stale_at is not None) is (stored == "non_default")
    entry = [log for log in await _logs(db, project.id) if log.action_type == "SETTINGS_UPDATE"]
    assert entry[0].old_value == {key: value} and entry[0].new_value == {key: None}
    # 外したキーをもう一度 null で送っても変更なし（要再計算・監査を増やさない）
    project.calculation_stale_at = None
    project.calculation_stale_reason = None
    await db.commit()
    before = len(await _logs(db, project.id))
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {key: None}})
    assert response.status_code == 200
    await db.refresh(project)
    assert key not in project.settings and project.calculation_stale_at is None
    assert len(await _logs(db, project.id)) == before


@pytest.mark.parametrize("key,value", [
    ("structure_type", "WALL"), ("structure_type", "壁式"), ("structure_type", ""), ("structure_type", True),
    ("structure_type", ["wall"]),
    ("same_type_order", "NS_FIRST"), ("same_type_order", "north"), ("same_type_order", 1),
    ("foundation_beam_column", "column"), ("foundation_beam_column", False),
    ("cross_floor_contacts", 1), ("cross_floor_contacts", 0), ("cross_floor_contacts", "false"),
    ("cross_floor_contacts", "true"), ("cross_floor_contacts", {"on": True}),
])
async def test_invalid_value_is_rejected_with_a_japanese_message(
    client, async_db_session, test_organization, test_user, auth_cookies, key, value,
):
    db = async_db_session
    project = await _project(db, test_organization, test_user, {"same_type_order": "ns_first"})
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {key: value}})
    assert response.status_code == 422, response.text
    error = response.json()["error"]
    assert error["code"] == "VALIDATION_ERROR"
    assert error["details"]["errors"][0]["label"] == "案件の設定"
    assert error["details"]["errors"][0]["reason"] == QUANTITY_OPTION_ERRORS[key]
    assert QUANTITY_OPTION_ERRORS[key] in error["message"]
    await db.refresh(project)
    assert project.settings == {"same_type_order": "ns_first"}
    assert project.calculation_stale_at is None
    assert not await _logs(db, project.id)


def test_new_keys_are_quantity_inputs():
    """要再計算の印・監査（SETTINGS_UPDATE）・承認の指紋は QUANTITY_SETTING_KEYS で決まる。
    要再計算は計算が使う値で比べる（既定を書く・外す・不正な値を既定に直すだけでは立てない）"""
    for key, label in LABELS.items():
        assert QUANTITY_SETTING_KEYS[key] == label
        assert stale_reason_for_settings({}, {key: NON_DEFAULT[key]}) == f"{label}の変更"
        assert stale_reason_for_settings({key: NON_DEFAULT[key]}, {}) == f"{label}の変更"
        assert stale_reason_for_settings({key: NON_DEFAULT[key]}, {key: NON_DEFAULT[key]}) is None
        assert stale_reason_for_settings({}, {key: QUANTITY_OPTION_DEFAULTS[key]}) is None
        assert stale_reason_for_settings({key: QUANTITY_OPTION_DEFAULTS[key]}, {}) is None
        assert stale_reason_for_settings({key: "bogus"}, {key: QUANTITY_OPTION_DEFAULTS[key]}) is None
    # ほかの数量の入力（安全率など）は従来どおり書いた値で比べる
    assert stale_reason_for_settings({}, {"safety_factor": 1.0}) == "安全率の変更"


@pytest.mark.parametrize("key", list(NON_DEFAULT))
def test_approval_fingerprint_includes_each_option(key):
    """承認時の指紋（確定前の確認の fingerprint）は 4 つの設定の値で変わる"""
    project_id = uuid4()

    def fingerprint(settings):
        project = SimpleNamespace(id=project_id, quantity_basis="design", settings=settings,
                                  calculation_stale_at=None, calculation_stale_reason=None)
        return build_scope_review(project, [])["fingerprint"]

    assert fingerprint({}) == fingerprint({})
    assert fingerprint({key: NON_DEFAULT[key]}) != fingerprint({})
    assert fingerprint({key: NON_DEFAULT[key]}) != fingerprint({key: QUANTITY_OPTION_DEFAULTS[key]})


# ---------------------------------------------------------------------------------------------
# 積算準備（GET /api/projects/{id}/readiness）
# ---------------------------------------------------------------------------------------------
async def _readiness(client, cookies, project_id):
    response = await client.get(f"/api/projects/{project_id}/readiness", cookies=cookies)
    assert response.status_code == 200, response.text
    return {item["key"]: item for item in response.json()["items"]}


@pytest.mark.parametrize("settings", [None, {"structure_type": "wall", "cross_floor_contacts": False},
                                      {"same_type_order": "bogus"}])
async def test_readiness_always_reports_the_calculation_settings(
    client, async_db_session, test_organization, test_user, auth_cookies, settings,
):
    project = await _project(async_db_session, test_organization, test_user, settings)
    item = (await _readiness(client, auth_cookies, project.id))["calculation_settings"]
    assert item["level"] == "ok" and item["label_ja"] == "積算の設定"
    expected_values = dict(QUANTITY_OPTION_DEFAULTS)
    if settings and "structure_type" in settings:
        expected_values.update(structure_type="wall", cross_floor_contacts=False)
    assert item["settings"] == {key: {"value": expected_values[key], "default": default}
                                for key, default in QUANTITY_OPTION_DEFAULTS.items()}
    assert list(item["settings"]) == ["structure_type", "same_type_order",
                                      "foundation_beam_column", "cross_floor_contacts", "lowest_column_bottom",
                                      "slab_beam_contact"]
    assert item["hint_ja"] == calculation_settings_summary(settings)
    assert ("壁式構造（変更）" in item["hint_ja"]) is bool(settings and "structure_type" in settings)


def _slab(floor, name, z, *, policy=None, properties=None, height=.2, x=0.0, width=6.0):
    return Member(id=uuid4(), floor_id=floor.id, type="SLB", name=name, width=width, depth=5.0,
                  height=height, pos_x=x, pos_y=0.0, pos_z=z, bottom_face_policy=policy,
                  properties=properties)


async def test_readiness_lists_base_slab_candidates_with_reasons(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    """底盤の可能性: 最も低い・地盤上のどれか。データは変えない。

    名前に手がかり（記号 FS・耐圧・底盤・基礎スラブ）のある床板は、2026-11-30 から候補（答えが要る問い）でなく、
    「既定で底盤として扱う床板」の確かめの 1 行に出る（決定 27・判断表 ER-DRW-18・test_base_slab_defaults.py）。

    「上に壁が立つ」は候補になった床板の理由に添えるだけ（上の階の床板がほぼ全部並ぶのを防ぐ）。
    土間（DOM）は計算が底面を数えないので候補にしない。人が選んだ床板（計上する／しない）は出さない。
    """
    db = async_db_session
    project = await _project(db, test_organization, test_user)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    upper = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.0)
    db.add_all([floor, upper])
    lowest = _slab(floor, "S0", -0.15, height=.3)                    # 下端 -0.300（最も低い）
    pit_wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W0", width=4.0, depth=0.2,
                      height=1.0, pos_x=0, pos_y=0, pos_z=0.5)     # 下端 0.0＝S0 の上端に立つ
    named = _slab(floor, "ｆｓ１", 0.9, x=20)                          # 全角小文字も FS とみなす
    pressure = _slab(floor, "耐圧盤A", 0.9, x=40)
    on_ground = _slab(floor, "S3", 0.9, x=60, properties={"on_ground": True})
    walled = _slab(upper, "S4", -0.1, x=80)                          # 上端 3.0（2F の床）
    wall = Member(id=uuid4(), floor_id=upper.id, type="WAL", name="W1", width=4.0, depth=0.2, height=2.8,
                  pos_x=80, pos_y=0, pos_z=1.4)                     # 下端 3.0 に立つ（S4 は候補にしない）
    plain = _slab(floor, "S5", 0.9, x=100)                           # どの条件にも当たらない
    decided = _slab(floor, "FS9", 0.9, x=120, policy="include")     # 人が「計上する」を選んだ
    doma = Member(id=uuid4(), floor_id=floor.id, type="DOM", name="FS土間", width=6.0, depth=5.0,
                  height=0.15, pos_x=140, pos_y=0.0, pos_z=-0.5)    # 土間は名前が FS でも最も低くても出さない
    db.add_all([lowest, pit_wall, named, pressure, on_ground, walled, wall, plain, decided, doma])
    await db.commit()
    slabs = (lowest, named, pressure, on_ground, walled, plain, decided, doma)
    before = {m.id: m.bottom_face_policy for m in slabs}

    readiness = await _readiness(client, auth_cookies, project.id)
    item = readiness["base_slab_candidates"]
    assert item["level"] == "warning" and item["label_ja"] == "底盤の可能性がある床板"
    assert item["hint_ja"] == ("地面に打つ底盤は底面型枠を「計上しない」に、床板として数えるものは「計上する」に"
                               "すると、この一覧から外れます（基準 第4編第2章第2節 (1)4)②）")
    members = {m["name"]: m for m in item["members"]}
    assert set(members) == {"S0", "S3"}
    assert item["count"] == 2
    # 未計算で量の分かる床板が無い時は、底面を 0㎡ と出さず「分からない」のまま（2026-11-14 レビュー）
    assert item["bottom_m2"] is None and item["bottom_unknown_count"] == 2
    assert "2 枚とも底面の量が分かりません" in item["overcount_ja"] and "約0㎡" not in item["overcount_ja"]
    assert members["S0"]["reasons"] == ["案件の床板で最も低く、高さ 0m（1 階の床の高さ）以下にあります"
                                        "（下端 -0.300m）", "上に壁が立っています（W0）"]
    assert members["S3"]["reasons"] == ["取込で地盤上の床と判定されています"]
    # 名前に手がかりのある床板は既定の 1 行へ（全角小文字の ｆｓ１ も FS とみなす・人が選んだ FS9・土間は出さない）
    defaults = readiness["base_slab_defaults"]
    assert defaults["level"] == "info" and defaults["state"] == "default"
    named_defaults = {m["name"]: m for m in defaults["members"]}
    assert set(named_defaults) == {"ｆｓ１", "耐圧盤A"} and defaults["count"] == 2
    assert named_defaults["ｆｓ１"]["reasons"][0].startswith("記号・名前に「FS」があります")
    assert named_defaults["耐圧盤A"]["reasons"][0].startswith("記号・名前に「耐圧」があります")
    assert all(m["pending"] for m in defaults["members"])   # 計算の前なので「次の計算から」
    assert members["S0"]["id"] == str(lowest.id)
    assert members["S0"]["floor_id"] == str(floor.id) and members["S0"]["floor_name"] == "1F"
    for member in slabs:
        await db.refresh(member)
        assert member.bottom_face_policy == before[member.id]  # 積算準備は部材を変えない

    # 1 クリックの操作（既存の一括変更）で「計上しない」「計上する」を付けると、候補から外れる
    response = await client.patch(f"/api/floors/{floor.id}/members/bulk-update", cookies=auth_cookies,
                                  json={"member_ids": [str(lowest.id), str(named.id)],
                                        "updates": {"bottom_face_policy": "exclude"}})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["updated_count"] == 2 and body["skipped_count"] == 0
    assert sorted(body["updated_ids"]) == sorted([str(lowest.id), str(named.id)])
    response = await client.patch(f"/api/floors/{floor.id}/members/bulk-update", cookies=auth_cookies,
                                  json={"member_ids": [str(pressure.id)],
                                        "updates": {"bottom_face_policy": "include"}})
    assert response.status_code == 200, response.text
    for member, policy in ((lowest, "exclude"), (named, "exclude"), (pressure, "include")):
        await db.refresh(member)
        assert member.bottom_face_policy == policy
    # 残った 1 枚では「1 枚とも」と言わない
    item = (await _readiness(client, auth_cookies, project.id))["base_slab_candidates"]
    assert [m["name"] for m in item["members"]] == ["S3"] and item["bottom_m2"] is None
    assert "底面の量が分かりません" in item["overcount_ja"] and "枚とも" not in item["overcount_ja"]
    remaining = (await _readiness(client, auth_cookies, project.id))["base_slab_candidates"]
    # S0 を外しても「最も低い」は人が決めた床板を含めて比べる（S0 が最も低いまま）
    assert {m["name"] for m in remaining["members"]} == {"S3"}


async def test_lowest_slab_reason_compares_all_slabs(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    """人が「計上しない」を選んだ底盤が最も低い時、その上の床板を「最も低い」とは言わない"""
    db = async_db_session
    project = await _project(db, test_organization, test_user)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(floor)
    db.add_all([_slab(floor, "B1", -0.15, height=.3, policy="exclude"), _slab(floor, "S1", 0.9, x=20)])
    await db.commit()
    assert "base_slab_candidates" not in await _readiness(client, auth_cookies, project.id)


async def test_lowest_slab_above_the_ground_level_is_not_a_candidate(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    """最も低い床板でも、下端が高さ 0m より上なら宙に浮いた床板なので候補にしない。

    2 階だけを入力した案件（階の高さ 3.5・床板は階の高さの位置で下端 3.32）と、階を積み重ねた案件の
    1 階の上の床板（下端 3.32）。地面の高さの床板（下端 -0.15）は候補に残る。
    """
    db = async_db_session
    upper_only = await _project(db, test_organization, test_user, name="2 階だけ")
    floor_2f = Floor(id=uuid4(), project_id=upper_only.id, name="2F", elevation=3.5)
    db.add(floor_2f)
    db.add(_slab(floor_2f, "S1", -0.09, height=.18))                   # 下端 3.32
    await db.commit()
    assert "base_slab_candidates" not in await _readiness(client, auth_cookies, upper_only.id)

    stacked = await _project(db, test_organization, test_user, name="積み重ねた階")
    f1 = Floor(id=uuid4(), project_id=stacked.id, name="1F", elevation=0.0)
    f2 = Floor(id=uuid4(), project_id=stacked.id, name="2F", elevation=3.5)
    db.add_all([f1, f2])
    db.add_all([_slab(f1, "S1F上", 3.41, height=.18),                   # 1F の上の床板（下端 3.32）
                _slab(f2, "S2F上", 3.41, height=.18, x=20)])            # 2F の上の床板（下端 6.82）
    await db.commit()
    assert "base_slab_candidates" not in await _readiness(client, auth_cookies, stacked.id)

    db.add(_slab(f1, "1階の床", -0.075, height=.15, x=40))              # 地面の高さの床板（下端 -0.150）
    await db.commit()
    item = (await _readiness(client, auth_cookies, stacked.id))["base_slab_candidates"]
    assert [m["name"] for m in item["members"]] == ["1階の床"]
    assert item["members"][0]["reasons"] == [
        "案件の床板で最も低く、高さ 0m（1 階の床の高さ）以下にあります（下端 -0.150m）"]


async def test_readiness_names_floors_sharing_an_elevation(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    """高さが同じで、部材（立体の外接箱）が実際に交わる階だけを出す（確定前の確認と同じ判定）。

    1F と 1F-B（高さ 0.0004＝1mm に丸めて同じ）は壁と梁が重なる。2F と別棟（高さ 3.0）は
    高さが同じでも部材が離れているので出さない（重ならない別棟を同じ高さの階にした案件）。
    """
    from src.services.spatial_calculation_service_v2 import SpatialCalculationServiceV2 as Spatial
    db = async_db_session
    project = await _project(db, test_organization, test_user)
    f1 = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    f1b = Floor(id=uuid4(), project_id=project.id, name="1F-B", elevation=0.0004)
    f2 = Floor(id=uuid4(), project_id=project.id, name="2F", elevation=3.0)
    annex = Floor(id=uuid4(), project_id=project.id, name="別棟", elevation=3.0)
    db.add_all([f1, f1b, f2, annex])
    db.add_all([
        Member(id=uuid4(), floor_id=f1.id, type="WAL", name="W1", width=6, depth=.2, height=3,
               pos_x=3, pos_y=0, pos_z=1.5),
        Member(id=uuid4(), floor_id=f1b.id, type="GIR", name="G1", width=6, depth=.4, height=.7,
               pos_x=3, pos_y=0, pos_z=2.65),                       # W1 と重なる
        Member(id=uuid4(), floor_id=f2.id, type="WAL", name="W2", width=6, depth=.2, height=3,
               pos_x=3, pos_y=0, pos_z=1.5),
        Member(id=uuid4(), floor_id=annex.id, type="WAL", name="W9", width=6, depth=.2, height=3,
               pos_x=100, pos_y=0, pos_z=1.5),                      # 離れている
    ])
    await db.commit()
    await Spatial.generate_polygons_from_params(db, project.id)
    await Spatial.generate_solids(db, project.id)

    item = (await _readiness(client, auth_cookies, project.id))["floors_share_elevation"]
    assert item["level"] == "warning" and item["label_ja"] == "高さが同じ階があります"
    assert item["hint_ja"] == "これらの階どうしは重なりの判定から外しています。階の高さを確かめてください"
    assert [(f["name"], f["elevation"]) for f in item["floors"]] == [("1F", 0.0), ("1F-B", 0.0004)]
    assert item["count"] == 2
    assert all(set(f) == {"id", "name", "elevation"} for f in item["floors"])
    assert {f["id"] for f in item["floors"]} == {str(f1.id), str(f1b.id)}
    # 別の階との判定をしない設定では、どの階どうしも判定しないので出さない
    project.settings = {"cross_floor_contacts": False}
    await db.commit()
    assert "floors_share_elevation" not in await _readiness(client, auth_cookies, project.id)


async def test_readiness_no_columns_warning_follows_the_structure_type(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    """柱が 0 本の警告は、壁式構造を選んだ案件には出さない（壁式構造は柱が無いのが普通）"""
    db = async_db_session
    project = await _project(db, test_organization, test_user)
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(floor)
    db.add(Member(id=uuid4(), floor_id=floor.id, type="WAL", name="W1", width=6, depth=.2, height=3,
                  pos_x=3, pos_y=0, pos_z=1.5))
    await db.commit()
    item = (await _readiness(client, auth_cookies, project.id))["columns"]
    assert item["level"] == "warning" and item["label_ja"] == "柱が0本です"
    assert item["hint_ja"].startswith("壁式構造なら「積算の設定」で壁式構造を選んでください")
    project.settings = {"structure_type": "wall"}
    await db.commit()
    assert "columns" not in await _readiness(client, auth_cookies, project.id)
