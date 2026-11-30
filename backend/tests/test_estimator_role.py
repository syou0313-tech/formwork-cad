"""AI への指示の役・目的・判断表の行（`reading/estimator_role.py`・板 T-P1 の (2)）。

- 図ごとの読み（断面・詳細図・軸組図）の指示が、積算士の役と型枠を拾う目的で始まり、その図の種類の判断表の行を
  番号つきで持つ。出典の文は渡さない
- 判断表の写し（estimator_rules.json）が docs/ESTIMATOR_RULES.md と同じ（docs の見える環境で照合）
- 渡す番号が判断表にある。中身を変えたら版を上げる（指紋の固定）
- 読んだ結果と要求の記録に、送った指示の版が残る
- 既定（設定 READING_ESTIMATOR_ROLE_KINDS が空）は前の指示をそのまま送る（2026-11-30 第 200 回に黄金の図の組で
  3 種類とも良くならなかった）。設定で入れた種類だけに役と判断表の行が入る
"""
import importlib.util
import json
from pathlib import Path

import hashlib

import pytest

from src.config import settings
from src.services.reading import estimator_role as role
from src.services.reading import figure_reading
from src.services.reading import knowledge

# 役・番号・行の中身を変えたら VERSION を上げ、ここを新しい指紋に直す
PINNED = {
    ("estimator-role-1", "section"): "9aa75bd2338c301671962ca57ca03159cca83eacf6228f282b523ede119842be",
    ("estimator-role-1", "detail"): "4a2aa2ed695b5d3353ebed1e78f188e5215a88b7d719970a65fd0e08a3f3d00b",
    ("estimator-role-1", "elevation"): "ffbee98475041df682b18c40c0f7b827c0d11a6b1e4e446673c4fe89fb5f0b56",
}

# T-P1 の前の指示（`0b4231b1` の *_SYSTEM・頭を含む全文）。既定はこれをそのまま送る
PLAIN_SYSTEM_SHA256 = {
    "section": "3dce9c8fe3efee47452d33168cfa8948d01bccd155d2629b3e39ac12d3f8680f",
    "detail": "6b8a7d880393f946376af9604d70f09af8dab6cefdbf49bbf675720843c990b9",
    "elevation": "e8f08aaea93163d694340641addb0bc6d6a016e2a34ca22e79d7cd3cf7163583",
}


@pytest.fixture
def role_on(monkeypatch):
    monkeypatch.setattr(settings, "READING_ESTIMATOR_ROLE_KINDS", "all")


@pytest.fixture
def role_off(monkeypatch):
    monkeypatch.setattr(settings, "READING_ESTIMATOR_ROLE_KINDS", "")


# リポジトリでは backend/tests/ の 2 つ上（公開中のコンテナには docs が無い）
ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs" / "ESTIMATOR_RULES.md"
EXPORT = ROOT / "backend" / "scripts" / "export_estimator_rules.py"


def test_every_figure_kind_has_rules_and_the_rules_exist():
    assert set(role.RULES_BY_FIGURE) == set(figure_reading.PROMPTS)
    table = role.rules()
    for kind in role.RULES_BY_FIGURE:
        ids = role.rule_ids(kind)
        assert len(ids) == len(set(ids))
        assert all(rule_id in table for rule_id in ids), kind


def test_unknown_figure_kind_is_refused():
    with pytest.raises(ValueError):
        role.rule_ids("plan")


@pytest.mark.parametrize("kind", sorted(role.RULES_BY_FIGURE))
def test_prompt_starts_with_the_estimator_role_and_carries_the_rules_without_sources(kind, role_on):
    system = role.head(kind) + figure_reading.PROMPTS[kind][0]
    assert system.startswith(role.ROLE)
    assert "専門家" not in system
    block = role.prompt_block(kind)
    table = role.rules()
    for rule_id in role.rule_ids(kind):
        assert f"[{rule_id}] " in block
        assert table[rule_id]["judgement"] in block
    assert "基準:" not in block and "知識:" not in block and "拾い:" not in block   # 出典の文は渡さない


def test_role_changes_require_a_new_version(role_on):
    for kind in role.RULES_BY_FIGURE:
        assert role.fingerprint(kind) == PINNED.get((role.VERSION, kind)), (
            f"指示の役・判断の行が変わった。VERSION を上げ、PINNED に {kind}: {role.fingerprint(kind)} を足す")
        assert role.stamp(kind) == {"version": role.VERSION, "figure_kind": kind,
                                    "rules": list(role.rule_ids(kind)), "sha256": role.fingerprint(kind)}


@pytest.mark.skipif(not DOC.exists(), reason="docs が無い環境（公開中の dev のコンテナ・手元の CI と同じ手順の道具）。リポジトリと CI では読む")
def test_rules_copy_matches_the_estimator_rules_document():
    spec = importlib.util.spec_from_file_location("export_estimator_rules", EXPORT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected = module.render(module.rules_from_doc(DOC.read_text(encoding="utf-8")))
    current = (Path(role.__file__).with_name("estimator_rules.json")).read_text(encoding="utf-8")
    assert current == expected, "判断表を直したら python3 -I backend/scripts/export_estimator_rules.py で写しを書き直す"


def test_rules_copy_has_no_sources():
    data = json.loads(Path(role.__file__).with_name("estimator_rules.json").read_text(encoding="utf-8"))
    assert data["rows"] and all(set(row) == {"id", "part", "scene", "judgement", "status"} for row in data["rows"])


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", sorted(role.RULES_BY_FIGURE))
async def test_figure_reader_sends_role_rules_and_knowledge_and_records_the_version(kind, role_on):
    calls = []

    class _Provider:
        async def analyze_with_prompt(self, **request):
            calls.append(request)
            return {"success": True, "shapes": []}

    reader = figure_reading.SectionReader(_Provider())
    await reader(image=b"synthetic", stage="enumerate", figure_kind=kind, grid="X1",
                 knowledge=knowledge.COMMON_KNOWLEDGE, knowledge_version=knowledge.VERSION)
    prompt = calls[0]["system_prompt"]
    assert prompt.startswith(role.ROLE)
    assert role.prompt_block(kind) in prompt and knowledge.prompt_block() in prompt
    assert prompt.index(role.prompt_block(kind)) < prompt.index(knowledge.prompt_block())
    assert reader.requests[0]["prompt_version"] == role.VERSION


def test_default_sends_no_role_to_any_figure_kind():
    assert settings.READING_ESTIMATOR_ROLE_KINDS == ""
    assert role.enabled_kinds() == frozenset()
    assert role.sent_versions() == {kind: role.PLAIN_VERSION for kind in role.RULES_BY_FIGURE}


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", sorted(role.RULES_BY_FIGURE))
async def test_off_sends_the_previous_prompt_unchanged_and_records_its_version(kind, role_off):
    body = figure_reading.PROMPTS[kind][0]
    assert hashlib.sha256((role.PLAIN_HEAD + body).encode("utf-8")).hexdigest() == PLAIN_SYSTEM_SHA256[kind]
    calls = []

    class _Provider:
        async def analyze_with_prompt(self, **request):
            calls.append(request)
            return {"success": True, "shapes": []}

    reader = figure_reading.SectionReader(_Provider())
    await reader(image=b"synthetic", stage="enumerate", figure_kind=kind, grid="X1",
                 knowledge=knowledge.COMMON_KNOWLEDGE, knowledge_version=knowledge.VERSION)
    assert calls[0]["system_prompt"] == role.PLAIN_HEAD + body + knowledge.prompt_block()
    assert "積算士の判断" not in calls[0]["system_prompt"]
    assert reader.requests[0]["prompt_version"] == role.PLAIN_VERSION
    assert role.stamp(kind) == {"version": role.PLAIN_VERSION, "figure_kind": kind, "rules": [], "sha256": None}


def test_setting_turns_the_role_on_only_for_the_named_kinds(monkeypatch):
    monkeypatch.setattr(settings, "READING_ESTIMATOR_ROLE_KINDS", " section , elevation ")
    assert role.enabled_kinds() == {"section", "elevation"}
    assert role.head("section") == role.ROLE and role.head("detail") == role.PLAIN_HEAD
    assert role.system_block("detail") == "" and role.system_block("elevation") == role.prompt_block("elevation")
    assert role.sent_versions() == {"detail": role.PLAIN_VERSION, "elevation": role.VERSION, "section": role.VERSION}


def test_setting_with_an_unknown_kind_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "READING_ESTIMATOR_ROLE_KINDS", "section,plan")
    with pytest.raises(ValueError):
        role.enabled_kinds()
