import subprocess
import sys
import unittest
from pathlib import Path

import config_change as C


class ConfigChangeTests(unittest.TestCase):
    def test_cli_routes_config_plan(self):
        result = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("c7_deploy.py")), "--config-change", "--help"],
            capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("--execute", result.stdout)

    def test_failed_postcheck_restores_and_checks_previous_definition(self):
        events = []
        report = {}
        C.transaction(
            lambda: events.append("backup"),
            lambda: events.append("apply"),
            lambda: {"ready": False},
            lambda: events.append("restore"),
            lambda: {"ready": True},
            report,
        )
        self.assertEqual(events, ["backup", "apply", "restore"])
        self.assertTrue(report["rollback_ok"])
        self.assertFalse(report["passed"])

    def test_partial_apply_failure_also_restores(self):
        def fail():
            raise RuntimeError("must never appear in report")

        report = {}
        C.transaction(lambda: None, fail, lambda: {}, lambda: None,
                      lambda: {"ready": True}, report)
        self.assertEqual(report["error"], "RuntimeError")
        self.assertTrue(report["rollback_ok"])

    def test_backup_failure_does_not_mutate(self):
        def fail():
            raise OSError()

        with self.assertRaises(OSError):
            C.transaction(fail, self.fail, self.fail, self.fail, self.fail, {})

    def test_rejects_changed_storage_or_port_number(self):
        before, after = self.definitions()
        after["services"]["db"]["volumes"] = ["different:/data"]
        with self.assertRaises(C.Refused):
            C.transition(before, after)
        before, after = self.definitions()
        after["services"]["db"]["ports"][0]["published"] = "30001"
        with self.assertRaises(C.Refused):
            C.transition(before, after)

    def test_rejects_missing_names_and_lists_only_names(self):
        before, after = self.definitions()
        changed, names = C.transition(before, after)
        self.assertEqual(changed, list(C.ORDER))
        self.assertEqual(names["backend"], sorted(C.REQUIRED))
        del after["services"]["celery-worker"]["environment"]["JWT_SECRET_KEY"]
        with self.assertRaisesRegex(C.Refused, "JWT_SECRET_KEY"):
            C.transition(before, after)

    def test_restore_failure_is_visible(self):
        def fail():
            raise OSError()

        report = {}
        C.transaction(lambda: None, lambda: None, lambda: {"ready": False},
                      fail, self.fail, report)
        self.assertFalse(report["rollback_ok"])
        self.assertEqual(report["rollback_error"], "OSError")

    def test_compose_may_represent_an_unspecified_bind_as_empty(self):
        before, after = self.definitions()
        state = {
            name: {"bindings": {"1234/tcp": [{"HostIp": "", "HostPort": "30000"}]}}
            for name in C.PORT_SERVICES
        }
        self.assertTrue(C.port_matches(before, state))
        self.assertFalse(C.port_matches(after, state))

    def test_mount_identity_ignores_display_mode_but_checks_storage(self):
        mount = {"Type": "volume", "Name": "disk", "Source": "/disk", "Destination": "/data", "RW": True}
        original = {"image": "image", "mounts": [{**mount, "Mode": ""}]}
        recreated = {"image": "image", "mounts": [{**mount, "Mode": "rw"}]}
        self.assertEqual(C.storage_signature(original), C.storage_signature(recreated))
        recreated["mounts"][0]["Name"] = "different"
        self.assertNotEqual(C.storage_signature(original), C.storage_signature(recreated))

    @staticmethod
    def definitions():
        before = {"services": {}}
        after = {"services": {}}
        for name in C.ORDER:
            old, new = {}, {}
            if name in C.PORT_SERVICES:
                port = {"target": 1234, "published": "30000", "protocol": "tcp"}
                old["ports"] = [port]
                new["ports"] = [{**port, "host_ip": "127.0.0.1"}]
            if name in C.APP:
                old["environment"] = dict.fromkeys(C.REQUIRED, "fixture")
                new["environment"] = {**old["environment"], "DEBUG": "false"}
            before["services"][name] = old
            after["services"][name] = new
        return before, after
