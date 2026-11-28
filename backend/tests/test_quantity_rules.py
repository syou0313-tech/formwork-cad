"""計算の決まりの一覧（決まり先行方式の段 0・2026-11-19）。

一覧（services/quantity_rules.py）と、決まりを使う所が同じキーの集合・同じ既定・同じ選択肢を持つことを守る
（足し忘れを落とす）。使う所:
  - 要再計算の印・監査・承認時の指紋   calculation_staleness.QUANTITY_SETTING_KEYS（一覧から作る）
  - 保存の検査（PUT /api/projects/{id}）  不正値は 422
  - 帳票の決まりの注記と値の解決          calculation_constants.QUANTITY_OPTION_*・resolve_*
「なぜそう決めたか」のメモ（quantity_rule_reasons）は一覧にある決まりのキーだけを受け付ける。
"""
from uuid import uuid4

import pytest

from src.db.models import Project
from src.services import face_classes, slope_formwork, wall_carried_beam_top
from src.services.calculation_constants import (
    QUANTITY_OPTION_CHOICES,
    QUANTITY_OPTION_DEFAULTS,
    QUANTITY_OPTION_TITLES,
    calculation_rule_notes,
    resolve_calculation_options,
    resolve_small_opening_threshold,
)
from src.services.calculation_staleness import QUANTITY_SETTING_KEYS, stale_reason_for_settings
from src.services.quantity_rules import (
    EFFECTS,
    KIND_CHOICE,
    KIND_NUMBER,
    KINDS,
    QUANTITY_RULES,
    RULE_REASON_MAX_CHARS,
    RULE_REASONS_KEY,
    RULES_BY_KEY,
)

CHOICE_RULES = [rule for rule in QUANTITY_RULES if rule.kind == KIND_CHOICE]
NUMBER_RULES = [rule for rule in QUANTITY_RULES if rule.kind == KIND_NUMBER]


def test_rules_have_unique_keys_and_known_kinds_and_effects():
    assert len(RULES_BY_KEY) == len(QUANTITY_RULES)
    for rule in QUANTITY_RULES:
        assert rule.kind in KINDS, rule.key
        assert rule.effects and set(rule.effects) <= set(EFFECTS), rule.key
        assert rule.title and rule.article, rule.key
        assert (rule.choices is not None) == (rule.kind == KIND_CHOICE), rule.key


def test_stale_setting_keys_are_built_from_the_rules():
    """要再計算の印の対象は、一覧の marks_stale の決まりと同じ（キー・表示名・順）"""
    expected = {rule.key: rule.title for rule in QUANTITY_RULES if rule.marks_stale}
    assert QUANTITY_SETTING_KEYS == expected
    assert list(QUANTITY_SETTING_KEYS) == list(expected)
    # 区分は面積を変えないので要再計算の印を立てない（専用の入口の既存の扱いと同じ）
    assert not RULES_BY_KEY[face_classes.SETTING_RULES].marks_stale
    assert face_classes.SETTING_RULES not in QUANTITY_SETTING_KEYS


def test_every_stale_rule_marks_the_project_stale_when_changed():
    for rule in QUANTITY_RULES:
        if not rule.marks_stale:
            continue
        if rule.kind == KIND_CHOICE:
            changed = next(choice for choice in rule.choices if choice != rule.default)
        else:
            changed = [{"x": 1}] if rule.kind == "list" else 9.0
        assert stale_reason_for_settings({}, {rule.key: changed}), rule.key


def test_choice_rules_match_the_options_used_by_the_report_and_the_calculation():
    """選ぶ決まりは、帳票の注記（calculation_rule_notes）と解決（resolve_calculation_options）の表と同じ集合"""
    keys = {rule.key for rule in CHOICE_RULES}
    assert keys == set(QUANTITY_OPTION_DEFAULTS) == set(QUANTITY_OPTION_CHOICES) == set(resolve_calculation_options({}))
    resolved_defaults = resolve_calculation_options({})
    for rule in CHOICE_RULES:
        assert rule.default == QUANTITY_OPTION_DEFAULTS[rule.key] == resolved_defaults[rule.key], rule.key
        assert tuple(rule.choices) == tuple(QUANTITY_OPTION_CHOICES[rule.key]), rule.key
    notes = "\n".join(calculation_rule_notes({}))
    for rule in CHOICE_RULES:
        assert QUANTITY_OPTION_TITLES[rule.key] in notes, rule.key


def test_number_rule_defaults_match_the_resolvers():
    assert RULES_BY_KEY["small_opening_threshold_m2"].default == resolve_small_opening_threshold({})
    assert RULES_BY_KEY["slope_top_n"].default == slope_formwork.resolve_slope_n({}) == slope_formwork.SLOPE_TOP_N_DEFAULT
    assert (RULES_BY_KEY["wall_carried_top_floor_band_m"].default == wall_carried_beam_top.resolve_floor_band({})
            == wall_carried_beam_top.FLOOR_BAND_DEFAULT)


async def _project(db, organization, user, settings=None):
    project = Project(id=uuid4(), name="決まりの一覧", organization_id=organization.id,
                      created_by=user.id, settings=settings)
    db.add(project)
    await db.commit()
    return project


@pytest.mark.parametrize("rule", CHOICE_RULES + NUMBER_RULES, ids=lambda rule: rule.key)
async def test_put_rejects_an_invalid_value_for_every_choice_and_number_rule(
    client, async_db_session, test_organization, test_user, auth_cookies, rule,
):
    """一覧の選ぶ決まり・数値の決まりはどれも、保存の検査で不正値を 422 にする（検査の足し忘れを落とす）"""
    project = await _project(async_db_session, test_organization, test_user)
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {rule.key: "決まりに無い値" if rule.kind == KIND_CHOICE else -1}})
    assert response.status_code == 422, (rule.key, response.text)


async def test_rule_reasons_are_saved_trimmed_and_removed_by_null(
    client, async_db_session, test_organization, test_user, auth_cookies,
):
    project = await _project(async_db_session, test_organization, test_user)
    reasons = {"structure_type": "  構造図の特記にラーメン構造とある  "}
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {RULE_REASONS_KEY: reasons}})
    assert response.status_code == 200, response.text
    assert response.json()["settings"][RULE_REASONS_KEY] == {"structure_type": "構造図の特記にラーメン構造とある"}
    # 理由のメモは計算の入力ではない（要再計算の印を立てない）
    assert response.json()["calculation_stale_at"] is None

    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {RULE_REASONS_KEY: None}})
    assert response.status_code == 200, response.text
    assert RULE_REASONS_KEY not in (response.json()["settings"] or {})


@pytest.mark.parametrize("factor,status", [(0.49, 422), (2.01, 422), (True, 422), ("abc", 422),
                                           (0.5, 200), (2.0, 200), ("1.1", 200)])
async def test_put_safety_factor_uses_the_same_range_as_approval(
    client, async_db_session, test_organization, test_user, auth_cookies, factor, status,
):
    """安全率は承認（0.5〜2.0）と同じ範囲だけを保存する（区分ごとの合計がこの値を掛ける）"""
    project = await _project(async_db_session, test_organization, test_user)
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {"safety_factor": factor}})
    assert response.status_code == status, response.text
    if status == 200:
        assert response.json()["settings"]["safety_factor"] == float(factor)


@pytest.mark.parametrize("reasons", [
    {"unknown_rule": "一覧に無い決まり"},
    {"structure_type": ""},
    {"structure_type": "   "},
    {"structure_type": 3},
    {"structure_type": "あ" * (RULE_REASON_MAX_CHARS + 1)},
    ["structure_type"],
], ids=["unknown-key", "empty", "blank", "not-text", "too-long", "not-a-mapping"])
async def test_rule_reasons_reject_unknown_keys_and_bad_text(
    client, async_db_session, test_organization, test_user, auth_cookies, reasons,
):
    project = await _project(async_db_session, test_organization, test_user)
    response = await client.put(f"/api/projects/{project.id}", cookies=auth_cookies,
                                json={"settings": {RULE_REASONS_KEY: reasons}})
    assert response.status_code == 422, response.text
