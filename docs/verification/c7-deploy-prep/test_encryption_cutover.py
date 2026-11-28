import copy
import tempfile
import unittest
from pathlib import Path

import config_change as C
import test_config_change


class EncryptionCutoverTests(unittest.TestCase):
    def test_only_the_shared_explicit_encryption_key_can_change(self):
        before, _ = test_config_change.ConfigChangeTests.definitions()
        after = copy.deepcopy(before)
        for name in C.APP:
            after["services"][name]["environment"]["SECRET_ENCRYPTION_KEY"] = "fixture"
        with self.assertRaises(C.Refused):
            C.transition(before, after)
        C.transition(before, after, encryption_key="fixture")
        after["services"]["backend"]["environment"]["DEBUG"] = "false"
        with self.assertRaises(C.Refused):
            C.transition(before, after, encryption_key="fixture")
        del after["services"]["backend"]["environment"]["DEBUG"]
        for name in C.APP:
            after["services"][name]["environment"]["JWT_SECRET_KEY"] = "different"
        with self.assertRaises(C.Refused):
            C.transition(before, after, encryption_key="fixture")

    def test_encryption_only_cutover_can_preserve_the_existing_signing_default(self):
        before, _ = test_config_change.ConfigChangeTests.definitions()
        for name in C.APP:
            del before["services"][name]["environment"]["JWT_SECRET_KEY"]
        after = copy.deepcopy(before)
        for name in C.APP:
            after["services"][name]["environment"]["SECRET_ENCRYPTION_KEY"] = "fixture"
        services, _ = C.transition(before, after, encryption_key="fixture")
        self.assertEqual(services, list(C.APP))

    def test_encryption_file_has_only_one_setting_and_private_permissions(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "private.env"
            value = "f" * 64
            path.write_text("SECRET_ENCRYPTION_KEY=" + value + "\n")
            path.chmod(0o644)
            with self.assertRaises(C.Refused):
                C.read_encryption_key(path)
            path.chmod(0o600)
            self.assertTrue(C.read_encryption_key(path) == value)
            path.write_text(path.read_text() + "DEBUG=false\n")
            with self.assertRaises(C.Refused):
                C.read_encryption_key(path)

    def test_rotation_input_must_be_entirely_in_the_expected_state(self):
        C.require_rotation_state(dict(total=2, source_count=2, target_count=0, verified=2), 2, rotated=False)
        C.require_rotation_state(dict(total=2, source_count=0, target_count=2, verified=2), 2, rotated=True)
        with self.assertRaises(C.Refused):
            C.require_rotation_state(dict(total=2, source_count=1, target_count=1, verified=2), 2, rotated=False)
