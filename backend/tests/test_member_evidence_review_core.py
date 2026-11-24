"""Synthetic evidence-gate core regressions; runnable with unittest, no DB/AI.

python -B backend/tests/test_member_evidence_review_core.py
"""

import asyncio
import hashlib
import json
import os
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    os.environ.update(
        DATABASE_URL="postgresql+asyncpg://synthetic:synthetic@127.0.0.1:1/formwork_test_evidence_core",
        DEBUG="true",
        JWT_SECRET_KEY="synthetic-only",
        GEMINI_API_KEY="",
        ANTHROPIC_API_KEY="",
        OPENAI_API_KEY="",
    )

from fastapi import HTTPException

from src.services.extraction_validation_service import ExtractionValidationService
from src.services.member_evidence_review import (
    RESOLUTIONS_KEY,
    REVISION_KEY,
    attach_evidence_source_contexts,
    evidence_issues,
    invalidate_evidence_resolutions,
    invalidate_source_input,
    register_evidence_resolutions,
    source_context,
)
from src.services.member_input_review import (
    build_input_status,
    confirm_input,
    human_properties,
    input_fingerprint,
)


def fixture(unresolved=None):
    drawing_id = uuid4()
    return SimpleNamespace(
        id=uuid4(),
        floor_id=uuid4(),
        name="SYNTHETIC F2",
        type="FND",
        width=0.8,
        depth=1.6,
        height=0.45,
        pos_x=2.0,
        pos_y=3.0,
        pos_z=0.0,
        offset_z=0.0,
        source_drawing_id=drawing_id,
        source_page=1,
        source_bbox=[0.1, 0.1, 0.2, 0.2],
        ai_extracted={
            "input_evidence": {
                # 根拠の登録が要る項目（記録の問題。照合の印では片付けない＝2026-11-12 の確認 C の後も同じ）
                "unresolved_fields": ["tile.input_evidence", "dimension_candidates.truncated", "unresolved_fields.truncated"]
                if unresolved is None
                else unresolved
            }
        },
        properties={
            "input_review": {
                "basis": "design",
                "note": "Synthetic original drawing reference",
                "dimensions_checked": True,
                "position_checked": True,
                "level_reference": "center",
                "level_datum": "floor",
                "level_value_m": 0.0,
            }
        },
        is_confirmed=False,
        needs_review=True,
        review_source=None,
        _evidence_source_context={
            "valid": True,
            "drawing_id": str(drawing_id),
            "project_id": str(uuid4()),
            "page_count": 2,
            "content_sha256": "a" * 64,
            "content_validation_version": "synthetic-v1",
        },
    )


def submit(member, issue_ids=None):
    issues = evidence_issues(member)
    if issue_ids is None:
        issue_ids = [item["id"] for item in issues if item["resolution_kind"] == "drawing_evidence"]
    requests = [
        {
            "issue_id": issue_id,
            "note": "Original: target F2 at X4/Y1; X=.8m, Y=1.6m; synthetic",
            "source_drawing_id": member.source_drawing_id,
            "source_page": member.source_page,
        }
        for issue_id in issue_ids
    ]
    register_evidence_resolutions(member, requests, input_fingerprint(member), uuid4())


class EvidenceReviewCoreTests(unittest.TestCase):
    def test_positive_dimensions_and_generic_checks_do_not_resolve_record_problems(self):
        # 記録の問題（候補の食い違い・入りきらなかった記録）は、照合の印では解決しない。1 件ずつ根拠の登録が要る。
        # AI が読めなかった項目は、2026-11-12（確認 C）から照合の印で解決する（test_assumed_level_evidence.py）
        m = fixture()
        state = build_input_status(m, "design")
        self.assertTrue(state["quantity_blocking"])
        self.assertFalse(state["can_confirm"])
        self.assertEqual(state["evidence_review"]["pending_count"], 3)
        with self.assertRaises(HTTPException):
            confirm_input(m, uuid4(), "design")

    def test_raw_evidence_preserved_and_confirmation_hash_not_circular(self):
        m = fixture()
        raw, fingerprint = deepcopy(m.ai_extracted), input_fingerprint(m)
        submit(m)
        self.assertEqual(m.ai_extracted, raw)
        self.assertEqual(input_fingerprint(m), fingerprint)
        self.assertTrue(build_input_status(m)["can_confirm"])
        confirm_input(m, uuid4(), "design")
        self.assertEqual(input_fingerprint(m), fingerprint)
        self.assertTrue(build_input_status(m, "design")["is_confirmed"])

    def test_partial_resolution_leaves_other_items_blocking(self):
        m = fixture()
        submit(m, [evidence_issues(m)[0]["id"]])
        self.assertEqual(build_input_status(m)["evidence_review"]["pending_count"], 2)

    def test_stable_ids_survive_dimension_and_order_changes(self):
        m = fixture()
        ids = {issue["id"] for issue in evidence_issues(m)}
        m.width = 1.6
        m.ai_extracted["input_evidence"]["unresolved_fields"].reverse()
        self.assertEqual(ids, {issue["id"] for issue in evidence_issues(m)})

    def test_unknown_and_duplicate_issues_are_rejected_atomically(self):
        for ids in (["missing"], ["same", "same"]):
            m = fixture()
            actual = evidence_issues(m)[0]["id"]
            ids = [actual, actual] if ids[0] == "same" else ids
            with self.assertRaises(HTTPException) as error:
                submit(m, ids)
            self.assertEqual(error.exception.status_code, 422)
            self.assertNotIn(RESOLUTIONS_KEY, m.properties)

    def test_stale_token_is_rejected(self):
        m = fixture()
        old = input_fingerprint(m)
        m.width = 1.6
        with self.assertRaises(HTTPException) as error:
            register_evidence_resolutions(m, [], old, uuid4())
        self.assertEqual(error.exception.status_code, 409)

    def test_dimension_position_semantic_and_source_changes_stale_proof(self):
        for field, value in (
            ("width", 1.6),
            ("depth", 0.8),
            ("height", 0.5),
            ("pos_x", 9.0),
            ("name", "another"),
            ("source_page", 2),
            ("floor_id", uuid4()),
        ):
            with self.subTest(field=field):
                m = fixture()
                submit(m)
                setattr(m, field, value)
                state = build_input_status(m)
                self.assertTrue(state["quantity_blocking"])
                self.assertTrue(
                    all(i["state"] == "stale" for i in state["evidence_review"]["issues"])
                )
        m = fixture()
        submit(m)
        m.properties["input_review"]["note"] += " revised"
        self.assertTrue(build_input_status(m)["quantity_blocking"])

    def test_all_raw_provenance_changes_invalidate_fingerprint(self):
        for key in ("input_evidence_alternatives", "schedule_evidence", "plan_read"):
            m = fixture()
            old = input_fingerprint(m)
            m.ai_extracted[key] = {"changed": "synthetic"}
            self.assertNotEqual(input_fingerprint(m), old)

    def test_checkboxes_do_not_change_evidence_context(self):
        m = fixture()
        submit(m)
        old = input_fingerprint(m)
        m.properties["input_review"]["dimensions_checked"] = False
        self.assertEqual(old, input_fingerprint(m))
        self.assertFalse(build_input_status(m)["quantity_blocking"])
        self.assertFalse(build_input_status(m)["can_confirm"])

    def test_direct_client_stamp_new_or_modified_is_rejected(self):
        m = fixture()
        with self.assertRaises(HTTPException):
            human_properties({RESOLUTIONS_KEY: {"fake": {"user_id": "forged"}}})
        submit(m)
        echoed = human_properties(deepcopy(m.properties), m.properties)
        self.assertEqual(echoed[RESOLUTIONS_KEY], m.properties[RESOLUTIONS_KEY])
        forged = deepcopy(m.properties)
        first = next(iter(forged[RESOLUTIONS_KEY]))
        forged[RESOLUTIONS_KEY][first]["context_fingerprint"] = "forged"
        with self.assertRaises(HTTPException):
            human_properties(forged, m.properties)

    def test_drawing_deleted_changed_or_not_hydrated_blocks(self):
        for context in (None, {"valid": False}, {"content_sha256": "b" * 64}):
            m = fixture()
            submit(m)
            if context and "content_sha256" in context:
                m._evidence_source_context.update(context)
            else:
                m._evidence_source_context = context
            self.assertTrue(build_input_status(m)["quantity_blocking"])

    def test_invalid_source_page_or_metadata_is_rejected(self):
        for key, value in (
            ("page_count", None),
            ("page_count", "2"),
            ("content_sha256", None),
            ("valid", False),
            ("drawing_id", str(uuid4())),
        ):
            m = fixture()
            m._evidence_source_context[key] = value
            self.assertIsNone(source_context(m))
            with self.assertRaises(HTTPException):
                submit(m)

    def test_wrong_drawing_and_page_cannot_attest(self):
        for field, value in (("source_page", 2), ("source_drawing_id", uuid4())):
            m = fixture()
            req = {
                "issue_id": evidence_issues(m)[0]["id"],
                "note": "specific source",
                "source_drawing_id": m.source_drawing_id,
                "source_page": 1,
                field: value,
            }
            with self.assertRaises(HTTPException):
                register_evidence_resolutions(m, [req], input_fingerprint(m), uuid4())

    def test_invalidation_survives_reverting_inputs(self):
        m = fixture()
        submit(m)
        m.width = 1.6
        invalidate_evidence_resolutions(m)
        m.width = 0.8
        self.assertTrue(build_input_status(m)["quantity_blocking"])
        submit(m)
        self.assertFalse(build_input_status(m)["quantity_blocking"])

    def test_manual_nonambiguous_and_typed_level_remain_compatible(self):
        m = fixture([])
        m.ai_extracted = None
        m.source_drawing_id = None
        m._evidence_source_context = None
        self.assertTrue(build_input_status(m)["can_confirm"])
        m = fixture(["level.reference", "level.datum", "level.value_m", "variable_height"])
        m.properties["input_review"]["shape_note"] = "Synthetic separate shape check"
        self.assertFalse(build_input_status(m)["quantity_blocking"])
        self.assertTrue(build_input_status(m)["can_confirm"])

    def test_same_basis_candidates_need_item_evidence(self):
        m = fixture(["dimensions.basis"])
        m.ai_extracted["input_evidence"]["dimension_candidates"] = [
            {"basis": "design", "width": 0.8, "depth": 1.6, "height": 0.45},
            {"basis": "design", "width": 1.6, "depth": 0.8, "height": 0.45},
        ]
        self.assertTrue(build_input_status(m)["quantity_blocking"])
        conflict = next(i for i in evidence_issues(m) if i["code"] == "dimensions.same_basis_conflict")
        # 候補の中身を文に出す（どれとどれが食い違っているか分からずに確かめさせない・2026-11-24）。まとめての印では片付かない
        self.assertEqual(conflict["message"], "同じ採用区分に異なる寸法候補があります"
                                              "（幅 0.8・長さ 1.6・高さ 0.45 ／ 幅 1.6・長さ 0.8・高さ 0.45）")
        # 梁の候補の奥行は断面のせい（長さと取り違えない）
        m.type = "FGB"
        m.ai_extracted["input_evidence"]["dimension_candidates"] = [
            {"basis": "design", "width": 0.4, "depth": 0.75, "height": 0.75, "top_m": -0.08},
            {"basis": "design", "width": 0.4, "depth": None, "height": 0.8}]
        self.assertIn("（幅 0.4・せい 0.75・天端 -0.08 ／ 幅 0.4・せい 0.8）", [
            i["message"] for i in evidence_issues(m) if i["code"] == "dimensions.same_basis_conflict"][0])
        m = fixture(["dimensions.basis"])
        m.ai_extracted["input_evidence"]["dimension_candidates"] = [
            {"basis": "design", "width": 0.8, "depth": 1.6, "height": 0.45},
            {"basis": "design", "width": 1.6, "depth": 0.8, "height": 0.45},
        ]
        self.assertEqual((conflict["resolution_kind"], conflict["resolved"]), ("drawing_evidence", False))
        submit(m)
        self.assertFalse(build_input_status(m)["quantity_blocking"])

    def test_design_vs_shop_unique_candidate_can_use_typed_choice(self):
        m = fixture(["dimensions.basis"])
        m.ai_extracted["input_evidence"]["dimension_candidates"] = [
            {"basis": "design", "width": 0.8, "depth": 1.6, "height": 0.45},
            {"basis": "shop", "width": 0.82, "depth": 1.62, "height": 0.45},
        ]
        self.assertFalse(build_input_status(m)["quantity_blocking"])
        # 選んだ区分の候補と採用の寸法が一致している間は、照合の印が無くても解決（選んだことが根拠）
        m.properties["input_review"]["dimensions_checked"] = False
        self.assertFalse(build_input_status(m)["quantity_blocking"])
        # 採用の寸法が候補と違う時は、人が寸法を原図と照合した印が要る（2026-11-12 の確認 C。
        # それまでは専用入力の項目のまま解決できなかった。登録できたのは区分を custom にした時だけ）
        m.width = 1.6
        self.assertTrue(build_input_status(m)["quantity_blocking"])
        m.properties["input_review"]["dimensions_checked"] = True
        self.assertFalse(build_input_status(m)["quantity_blocking"])

    def test_cross_reference_same_basis_conflict_is_visible(self):
        m = fixture([])
        m.ai_extracted["input_evidence"]["dimension_candidates"] = [
            {"basis": "design", "width": 0.8, "depth": 1.6, "height": 0.45}
        ]
        m.ai_extracted["input_evidence_alternatives"] = [
            {
                "dimension_candidates": [
                    {"basis": "design", "width": 1.6, "depth": 0.8, "height": 0.45}
                ]
            }
        ]
        self.assertTrue(build_input_status(m)["quantity_blocking"])

    def test_plan_and_schedule_conflicts_do_not_require_alternatives(self):
        for name in ("plan_read", "schedule_evidence"):
            for nested in (False, True):
                m = fixture([])
                m.ai_extracted["input_evidence"]["dimension_candidates"] = [
                    {"basis": "design", "width": 0.8, "depth": 1.6, "height": 0.45}
                ]
                evidence = {
                    "dimension_candidates": [
                        {"basis": "design", "width": 1.6, "depth": 0.8, "height": 0.45}
                    ]
                }
                m.ai_extracted[name] = {"input_evidence": evidence} if nested else evidence
                self.assertTrue(build_input_status(m)["quantity_blocking"])

    def test_unknown_candidate_basis_cannot_hide_behind_empty_unresolved_list(self):
        for basis in (None, "unknown"):
            m = fixture([])
            m.ai_extracted["input_evidence"]["dimension_candidates"] = [
                {"basis": basis, "width": 0.8, "depth": 1.6, "height": 0.45}
            ]
            # 採用区分の分からない候補は、AI が未解決に挙げていなくても項目になる
            codes = [issue["code"] for issue in evidence_issues(m)]
            self.assertIn("dimensions.basis", codes)
            if basis is None:
                # 区分の欄が壊れている候補は、記録の問題。照合の印では解決しない（1 件ずつ根拠の登録が要る）
                self.assertIn("dimension_candidates.malformed", codes)
                self.assertTrue(build_input_status(m)["quantity_blocking"])
                continue
            # 2026-11-12（確認 C）: 人が寸法を原図と照合した印と採用区分の選択で解決する。印が無ければ止める
            self.assertFalse(build_input_status(m)["quantity_blocking"])
            m.properties["input_review"]["dimensions_checked"] = False
            self.assertTrue(build_input_status(m)["quantity_blocking"])
            m.properties["input_review"]["dimensions_checked"] = True
            del m.properties["input_review"]["basis"]
            self.assertTrue(build_input_status(m)["quantity_blocking"])

    def test_nonpositive_candidate_dimension_is_not_validated_by_saved_positive(self):
        for dimension in ("width", "depth", "height"):
            for invalid in (0, -1):
                m = fixture([])
                candidate = {
                    "basis": "design",
                    "width": 0.8,
                    "depth": 1.6,
                    "height": 0.45,
                    "top_m": -0.35,
                }
                candidate[dimension] = invalid
                m.ai_extracted["input_evidence"]["dimension_candidates"] = [candidate]
                self.assertTrue(build_input_status(m)["quantity_blocking"])
        m = fixture([])
        m.ai_extracted["input_evidence"]["dimension_candidates"] = [
            {"basis": "design", "width": 0.8, "depth": 1.6, "height": 0.45, "top_m": -0.35}
        ]
        self.assertFalse(build_input_status(m)["quantity_blocking"])

    def test_restore_issues_new_revision_even_for_identical_historical_values(self):
        m = fixture()
        submit(m)
        confirm_input(m, uuid4(), "design")
        historical = deepcopy(vars(m))
        token = input_fingerprint(m)
        self.assertTrue(invalidate_source_input(m))
        first_revision = m.properties[REVISION_KEY]
        self.assertFalse(build_input_status(m, "design")["is_confirmed"])
        self.assertNotEqual(token, input_fingerprint(m))
        restored = deepcopy(historical)
        self.assertTrue(invalidate_source_input(restored))
        self.assertNotEqual(first_revision, restored["properties"][REVISION_KEY])
        self.assertFalse(build_input_status(restored, "design")["is_confirmed"])
        self.assertTrue(build_input_status(restored)["quantity_blocking"])
        self.assertEqual(restored["ai_extracted"], historical["ai_extracted"])

    def test_indirect_invalidation_does_not_change_ordinary_manual_row(self):
        manual = {
            "width": 0.8,
            "height": 0.45,
            "depth": 1.6,
            "is_confirmed": True,
            "properties": {"count": 2},
        }
        old = deepcopy(manual)
        self.assertFalse(invalidate_source_input(manual))
        self.assertEqual(manual, old)

    def test_outline_revision_is_server_managed_and_changes_context_without_dimensions(self):
        m = fixture()
        token = input_fingerprint(m)
        invalidate_evidence_resolutions(m, bump_revision=True)
        self.assertNotEqual(token, input_fingerprint(m))
        with self.assertRaises(HTTPException):
            human_properties({REVISION_KEY: "forged"}, m.properties)
        self.assertEqual(
            human_properties({}, m.properties)[REVISION_KEY], m.properties[REVISION_KEY]
        )

    def test_malformed_candidate_values_are_issues_not_crashes(self):
        for value in ("bad", True, float("inf"), {}, []):
            m = fixture(["dimensions.basis"])
            m.ai_extracted["input_evidence"]["dimension_candidates"] = [
                {"basis": "design", "width": value, "depth": 1.6, "height": 0.45}
            ]
            self.assertTrue(build_input_status(m)["quantity_blocking"])
        m.ai_extracted["input_evidence"]["dimension_candidates"][0]["basis"] = {}
        self.assertTrue(build_input_status(m)["quantity_blocking"])

    def test_typed_only_hydration_does_not_change_confirmation_context(self):
        from unittest.mock import AsyncMock

        m = fixture(["level.reference", "level.datum", "level.value_m"])
        del m._evidence_source_context
        db = AsyncMock()
        before = input_fingerprint(m)
        asyncio.run(attach_evidence_source_contexts(db, [m], uuid4(), include_unresolved=True))
        db.execute.assert_not_called()
        confirm_input(m, uuid4(), "design")
        data = deepcopy(vars(m))
        asyncio.run(attach_evidence_source_contexts(db, [data], uuid4()))
        self.assertEqual(input_fingerprint(data), before)
        self.assertTrue(build_input_status(data, "design")["is_confirmed"])
        self.assertEqual(m.properties["input_confirmation"]["version"], 2)

    def test_legacy_manual_only_has_safe_fingerprint_fallback(self):
        from src.services.member_input_review import _NUMERIC_FIELDS, INPUT_FIELDS

        m = fixture([])
        m.ai_extracted = None
        m.source_drawing_id = None
        m.source_page = None
        m.source_bbox = None
        del m._evidence_source_context
        data = {}
        for key in INPUT_FIELDS:
            if key in ("id", "floor_id"):
                continue
            value = getattr(m, key, None)
            data[key] = float(value) if key in _NUMERIC_FIELDS and value is not None else value
        data["properties"] = deepcopy(m.properties)
        data["evidence"] = None
        old = hashlib.sha256(
            json.dumps(
                data, sort_keys=True, ensure_ascii=False, default=str, separators=(",", ":")
            ).encode()
        ).hexdigest()
        m.properties["input_confirmation"] = {
            "version": 1,
            "fingerprint": old,
            "quantity_basis": "design",
        }
        m.is_confirmed = True
        self.assertTrue(build_input_status(m, "design")["is_confirmed"])
        m.ai_extracted = {"plan_read": {"height": 0.45}}
        self.assertFalse(build_input_status(m, "design")["is_confirmed"])

    def test_normalizer_retains_malformed_overflow_and_raw(self):
        for raw in (
            [f"issue-{i}" for i in range(33)],
            "depth",
            ["depth", {"field": "width"}],
            ["x" * 101],
        ):
            source = {
                "width": 0.8,
                "depth": 1.6,
                "height": 0.45,
                "input_evidence": {"unresolved_fields": raw},
            }
            before = deepcopy(source)
            normalized = ExtractionValidationService.normalize_input_evidence(source)
            self.assertEqual(source, before)
            self.assertEqual(normalized["raw_input_evidence"], before["input_evidence"])
            self.assertTrue(
                any(
                    code in normalized["unresolved_fields"]
                    for code in ("unresolved_fields.malformed", "unresolved_fields.truncated")
                )
            )
            m = fixture([])
            m.ai_extracted["input_evidence"] = normalized
            self.assertTrue(build_input_status(m)["quantity_blocking"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
