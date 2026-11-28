import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import config_change as C
import test_config_change

SCRIPT = Path(__file__).resolve().parents[3] / "scripts/secrets/signing_key.py"


class SigningKeyTests(unittest.TestCase):
    def test_generation_is_private_and_refuses_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "backend").mkdir()
            args = [sys.executable, str(SCRIPT), "generate", "--root", directory]
            first = subprocess.run(args, capture_output=True)
            self.assertEqual(first.returncode, 0)
            path = root / "backend/.env.jwt.local"
            original = path.read_bytes()
            value = original.split(b"=", 1)[1].strip()
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(len(value), 64)
            again = subprocess.run(args, capture_output=True)
            self.assertEqual(again.returncode, 1)
            self.assertEqual(path.read_bytes(), original)
            self.assertFalse(value in first.stdout + first.stderr + again.stdout + again.stderr)

    def test_transition_allows_only_planned_shared_signing_key_change(self):
        before, after = test_config_change.ConfigChangeTests.definitions()
        for service in C.APP:
            item = after["services"][service]
            item["environment"]["JWT_SECRET_KEY"] = "target"
        with self.assertRaises(C.Refused):
            C.transition(before, after)
        C.transition(before, after, signing_key="target")
        with self.assertRaises(C.Refused):
            C.transition(before, after, signing_key="different")
        after["services"]["backend"]["environment"]["SECRET_ENCRYPTION_KEY"] = "unexpected"
        with self.assertRaises(C.Refused):
            C.transition(before, after, signing_key="target")

    def test_saved_settings_require_a_shared_explicit_encryption_key(self):
        name = "SECRET_ENCRYPTION_KEY"
        blank = C.digest(b"")
        self.assertFalse(C.shared_encryption_key([{name: blank}, {name: blank}]))
        self.assertFalse(C.shared_encryption_key([{name: "one"}, {name: "two"}]))
        self.assertTrue(C.shared_encryption_key([{name: "explicit"}, {name: "explicit"}]))

    def test_dev_compose_uses_the_same_required_file_only_in_application_services(self):
        compose = (SCRIPT.parents[2] / "docker-compose.dev.yml").read_text()
        blocks = re.split(r"(?m)^  ([a-z][a-z-]+):\s*$", compose)
        services = dict(zip(blocks[1::2], blocks[2::2]))
        entry = "      - path: ./backend/.env.jwt.local\n        required: true"
        self.assertEqual(compose.count("./backend/.env.jwt.local"), 2)
        for service in C.APP:
            self.assertIn(entry, services[service])
