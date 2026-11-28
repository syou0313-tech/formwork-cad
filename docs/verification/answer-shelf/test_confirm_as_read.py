"""shelf.confirm_as_read（読取をそのまま確認済みにする）の試験。画面の「まとめて確認」（useProjectStore の confirmReadings）と
同じく、1 件ずつ根拠の登録が要る部材を送らずに数えることを、わざと作った部材だけで確かめる（顧客の数字は使わない）。
ホストの python3 で: python3 -I test_confirm_as_read.py（この置き場で）"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shelf as S  # noqa: E402


def member(mid, kind, issues=()):
    return {"id": mid, "type": kind, "name": mid, "width": 1.0, "depth": 1.0, "height": 0.2, "pos_z": 0.1,
            "ai_extracted": {"level_source": "read"},
            "input_status": {"input_fingerprint": f"fp-{mid}", "missing_fields": [], "is_confirmed": False,
                             "evidence_review": {"issues": list(issues)}}}


TYPED = {"id": "a", "resolution_kind": "typed_input"}
DRAWING = {"id": "b", "resolution_kind": "drawing_evidence"}


class ConfirmAsReadTest(unittest.TestCase):
    def run_with(self, members):
        sent = []
        project = {"quantity_basis": "design", "floors": [{"id": "f1", "members": members}]}

        def call(url, token, method, path, body=None, timeout=None):
            if method == "GET":
                return 200, json.dumps(project)
            raise AssertionError(f"思わぬ要求 {method} {path}")

        class Api:
            def __init__(self, *_):
                pass

            def request(self, method, path, body, timeout=None):
                sent.extend(item["member_id"] for item in body["items"])
                return 200, {}

        saved = S.E.call, S._ConfirmApi
        S.E.call, S._ConfirmApi = call, Api
        try:
            out = S.confirm_as_read({"confirm_as_read": {"default_level": True, "set_aside": False}}, "u", "t", "p")
        finally:
            S.E.call, S._ConfirmApi = saved
        return out, sent

    def test_member_needing_drawing_evidence_is_counted_not_sent(self):
        out, sent = self.run_with([member("ok", "GIR", [TYPED]), member("slab", "SLB", [DRAWING])])
        self.assertEqual(sent, ["ok"])
        self.assertEqual(out["confirmed"], 1)
        self.assertEqual(out["failed"], 0)
        self.assertEqual(out["verdicts"], {"confirm": 1, "needs_evidence": 1})
        self.assertEqual(out["needs_evidence_by_type"], {"SLB": 1})

    def test_typed_input_issue_alone_still_confirms(self):
        out, sent = self.run_with([member("ok", "COL", [TYPED])])
        self.assertEqual(sent, ["ok"])
        self.assertEqual(out["needs_evidence_by_type"], {})

    def test_same_rule_as_the_screen(self):
        self.assertFalse(S.needs_evidence_registration({}))
        self.assertFalse(S.needs_evidence_registration(member("a", "COL", [TYPED])))
        self.assertTrue(S.needs_evidence_registration(member("b", "COL", [DRAWING])))
        self.assertTrue(S.needs_evidence_registration(member("c", "COL", [{"id": "x"}])))


if __name__ == "__main__":
    unittest.main()
