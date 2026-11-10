"""Fixed-policy arithmetic, actual bytes and adversarial provider responses; no HTTP."""
import base64
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import io
import json
import unittest
from unittest.mock import patch

from PIL import Image

from src.services.local_trial_policy import (
    EVIDENCE_CHECKED_AT, EVIDENCE_VALID_UNTIL, build_trial_policy, build_trial_payload,
    canonical_sha256, compare_independent_results, inspect_trial_image,
    require_trial_policy_current, validate_trial_policy, validate_trial_result,
)


def png(size=(100, 80), format="PNG"):
    out = io.BytesIO()
    Image.new("RGB", size, "white").save(out, format=format)
    return out.getvalue()


def observations():
    return {"classification": "foundation", "observations": [
        {"text": "F2 300", "bbox_px": [1, 2, 70, 60], "uncertain": True}],
        "warnings": ["unit uncertain"]}


def response(body=None):
    return {"id": "synthetic", "stop_reason": "end_turn", "content": [
        {"type": "thinking", "thinking": "synthetic", "signature": "synthetic"},
        {"type": "text", "text": json.dumps(body if body is not None else observations())}]}


class LocalTrialPolicyTests(unittest.TestCase):
    def test_costs_match_independent_integer_arithmetic(self):
        # Expected values written directly, not obtained from production helpers.
        for count, total in ((1, "22.83968"), (2, "45.67936"), (3, "68.51904"), (4, "91.35872")):
            with self.subTest(count=count):
                policy = build_trial_policy(count)
                self.assertEqual(policy["total_limit_usd"], total)
                self.assertEqual(policy["per_region_limit_usd"], "22.83968")
                self.assertEqual([s["per_attempt_limit_usd"] for s in policy["stages"]],
                                 ["10.4096", "10.4096", "2.02048"])
                self.assertEqual(policy["maximum_attempts"], count * 3)
                self.assertIsNone(policy["actual_cost_estimate_usd"])
                self.assertIsNone(policy["invoice_total_limit"])
                self.assertFalse(policy["approval_granted"])
                self.assertEqual(policy["live_attempts_authorized"], 0)

    def test_invalid_counts(self):
        for count in (None, True, False, 0, -1, 5, 1.0, "1", [], {}):
            with self.subTest(count=count), self.assertRaises(ValueError):
                build_trial_policy(count)

    def test_policy_is_detached_and_all_fixed_claims_are_validated(self):
        original = build_trial_policy(1)
        for mutate in (
            lambda p: p.update(total_limit_usd="1"),
            lambda p: p.update(retries=1),
            lambda p: p.update(live_attempts_authorized=3),
            lambda p: p.update(inference_geo="us"),
            lambda p: p.update(stream=True),
            lambda p: p.update(extra=True),
            lambda p: p["image"].update(max_width=10000),
            lambda p: p["stages"][0].update(max_input_tokens=16384),
            lambda p: p["stages"][0].update(model="claude-fable-5-2"),
            lambda p: p["evidence"].update(valid_until="2099-01-01T00:00:00+00:00"),
        ):
            changed = deepcopy(original)
            mutate(changed)
            changed["digest"] = canonical_sha256({k: v for k, v in changed.items() if k != "digest"})
            with self.assertRaises(ValueError):
                validate_trial_policy(changed)
        checked = validate_trial_policy(original)
        checked["stages"].clear()
        self.assertEqual(len(original["stages"]), 3)

    def test_policy_dates_are_aware_exact_and_expire_without_renewal(self):
        policy = build_trial_policy(1)
        begin, end = map(datetime.fromisoformat, (EVIDENCE_CHECKED_AT, EVIDENCE_VALID_UNTIL))
        require_trial_policy_current(policy, begin)
        require_trial_policy_current(policy, end - timedelta(microseconds=1))
        for now in (begin - timedelta(microseconds=1), end, end + timedelta(days=1), datetime(2026, 11, 10), None):
            with self.assertRaises(ValueError):
                require_trial_policy_current(policy, now)

    def test_real_payload_has_only_fixed_per_call_input_and_preserves_png_bytes(self):
        raw = png()
        policy = build_trial_policy(2)
        payloads = [build_trial_payload(policy, 1, stage, raw)
                    for stage in ("extract", "independent_reread", "classify")]
        self.assertEqual([p["max_tokens"] for p in payloads], [8192, 8192, 2048])
        self.assertEqual([p["model"] for p in payloads],
                         ["claude-fable-5-1", "claude-fable-5-1", "claude-sonnet-5-5"])
        for payload in payloads:
            self.assertEqual(set(payload), {"model", "max_tokens", "system", "stream", "service_tier",
                "inference_geo", "thinking", "output_config", "messages"})
            self.assertEqual(payload["thinking"], {"type": "adaptive"})
            self.assertEqual(payload["service_tier"], "standard_only")
            self.assertEqual(payload["inference_geo"], "global")
            self.assertFalse(payload["stream"])
            self.assertEqual(len(payload["messages"]), 1)
            blocks = payload["messages"][0]["content"]
            self.assertEqual(len(blocks), 2)
            self.assertEqual(blocks[0]["transformations"], {"oversized_image": "error"})
            self.assertEqual(base64.b64decode(blocks[0]["source"]["data"]), raw)
            self.assertEqual(payload["output_config"]["format"]["schema"], policy["provider_result_schema"])
        self.assertNotEqual(payloads[0]["messages"][0]["content"][1], payloads[1]["messages"][0]["content"][1])
        self.assertNotIn("F2 300", json.dumps(payloads[1]))

    def test_provider_schema_omits_unsupported_bounds_without_weakening_local_result_checks(self):
        policy = build_trial_policy(1)
        local = policy["result_schema"]["properties"]["observations"]["items"]["properties"]["bbox_px"]
        self.assertEqual((local["minItems"], local["maxItems"]), (4, 4))
        sent = build_trial_payload(policy, 0, "extract", png())["output_config"]["format"]["schema"]
        self.assertNotIn('"minItems"', json.dumps(sent))
        self.assertNotIn('"maxItems"', json.dumps(sent))
        for count in (0, 3, 5):
            body = observations()
            body["observations"][0]["bbox_px"] = list(range(count))
            with self.assertRaisesRegex(ValueError, "integer_pixel_bbox_required"):
                validate_trial_result(response(body), 100, 80)
        changed = deepcopy(policy)
        changed["provider_result_schema"]["properties"]["warnings"]["type"] = "string"
        changed["digest"] = canonical_sha256({key: value for key, value in changed.items() if key != "digest"})
        with self.assertRaisesRegex(ValueError, "trial_policy_changed"):
            validate_trial_policy(changed)

    def test_payload_cannot_expand_region_or_stage(self):
        policy, raw = build_trial_policy(1), png()
        for index, stage in ((True, "extract"), (1, "extract"), (-1, "extract"), (0, "repair"), (0, None)):
            with self.assertRaises(ValueError):
                build_trial_payload(policy, index, stage, raw)

    def test_png_dimensions_byte_integrity_and_nonimage_rejection(self):
        raw = png((1792, 1792))
        inspected = inspect_trial_image(raw)
        self.assertEqual((inspected["width"], inspected["height"]), (1792, 1792))
        for image in (b"", b"fake png", raw[:60], png((1793, 1)), png(format="JPEG"),
                      b"x" * (5 * 1024 * 1024 + 1), bytearray(raw)):
            with self.assertRaises(ValueError):
                inspect_trial_image(image)

    def test_animated_png_rejected(self):
        out = io.BytesIO()
        Image.new("RGB", (10, 10), "red").save(out, format="PNG", save_all=True,
            append_images=[Image.new("RGB", (10, 10), "blue")], duration=100)
        with self.assertRaisesRegex(ValueError, "single_frame"):
            inspect_trial_image(out.getvalue())

    def test_no_file_credentials_or_network_dependency(self):
        raw = png()
        with patch("builtins.open", side_effect=AssertionError("no files")):
            policy = build_trial_policy(1)
            build_trial_payload(policy, 0, "extract", raw)
            validate_trial_result(response(), 100, 80)

    def test_result_preserves_text_bbox_uncertainty_and_warnings_without_adoption(self):
        expected = observations()
        parsed = validate_trial_result(response(expected), 100, 80)
        self.assertEqual(parsed, expected)
        parsed["observations"][0]["text"] = "changed"
        self.assertEqual(expected["observations"][0]["text"], "F2 300")

    def test_incomplete_refused_tool_extra_and_duplicate_json_fail_closed(self):
        for reason in (None, "max_tokens", "model_context_window_exceeded", "refusal", "tool_use"):
            raw = response(); raw["stop_reason"] = reason
            with self.assertRaises(ValueError): validate_trial_result(raw, 100, 80)
        for content in ([], [{"type": "tool_use", "name": "extra"}], [{"type": []}],
                        [{"type": "text", "text": "{}"}, {"type": "text", "text": "{}"}],
                        [{"type": "text", "text": '{"classification":"unknown","classification":"other"}'}],
                        [{"type": "text", "text": '```json\n{}\n```'}],
                        [{"type": "text", "text": '{"observations":NaN}'}]):
            with self.assertRaises(ValueError):
                validate_trial_result({"stop_reason": "end_turn", "content": content}, 100, 80)

    def test_bbox_and_uncertainty_are_strict(self):
        for box in ([0, 0, 101, 80], [-1, 0, 10, 10], [1, 1, 1, 3],
                    [0, 0, 10.0, 10], [False, 0, 10, 10], [0, 0, 10]):
            body = observations(); body["observations"][0]["bbox_px"] = box
            with self.assertRaises(ValueError): validate_trial_result(response(body), 100, 80)
        for uncertainty in (None, "false", 0):
            body = observations(); body["observations"][0]["uncertain"] = uncertainty
            with self.assertRaises(ValueError): validate_trial_result(response(body), 100, 80)
        body = observations(); body["quantity"] = 12
        with self.assertRaises(ValueError): validate_trial_result(response(body), 100, 80)

    def test_independent_disagreement_is_retained_and_never_adopted(self):
        first, second = observations(), observations()
        second["observations"][0]["text"] = "F2 800"
        result = compare_independent_results(first, second, width=100, height=80)
        self.assertTrue(result["mismatch"])
        self.assertTrue(result["requires_review"])
        self.assertTrue(result["uncertain"])
        self.assertEqual(result["first"], first)
        self.assertEqual(result["independent_reread"], second)
        self.assertFalse(result["human_confirmed"])
        self.assertFalse(result["quantity_adoption_permitted"])

    def test_agreement_does_not_erase_uncertainty_or_empty_unknown(self):
        empty_text = observations()
        empty_text["warnings"] = []
        empty_text["observations"][0].update(text="  ", uncertain=False)
        for body in (observations(), empty_text, {"classification": "unknown", "observations": [], "warnings": []}):
            result = compare_independent_results(body, body, width=100, height=80)
            self.assertFalse(result["mismatch"])
            self.assertTrue(result["requires_review"])
            self.assertFalse(result["quantity_adoption_permitted"])


if __name__ == "__main__":
    unittest.main()
