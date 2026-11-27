"""G9 の口の契約。公開環境には接続しない。"""
from pathlib import Path
import copy
from http.client import HTTPConnection
from http.server import HTTPServer
import threading
import unittest
from unittest.mock import Mock

import yaml

import loopback_rehearsal as rehearsal
from loopback_network import seal_network, validate_routes


ROOT = Path(__file__).resolve().parents[3]


class ComposePorts(unittest.TestCase):
    def test_application_ports_are_loopback_only(self):
        config = yaml.safe_load((ROOT / "docker-compose.dev.yml").read_text())
        expected = {"db": "5434:5432", "redis": "6379:6379",
                    "backend": "8800:8000", "frontend": "3800:3000"}
        for service, ports in expected.items():
            with self.subTest(service=service):
                self.assertEqual(config["services"][service]["ports"], ["127.0.0.1:" + ports])
        self.assertFalse(config["services"]["celery-worker"].get("ports"))

    def test_ngrok_management_is_loopback_only_and_opt_in_for_rehearsal(self):
        config = yaml.safe_load((ROOT / "docker-compose.dev.yml").read_text())
        self.assertNotIn("ngrok", rehearsal.selected_ports(config))
        self.assertEqual(rehearsal.selected_ports(config, include_ngrok=True)["ngrok"],
                         (4041, 4040))


class FixtureSafety(unittest.TestCase):
    def setUp(self):
        self.config = yaml.safe_load((ROOT / "docker-compose.dev.yml").read_text())
        for name, (published, target) in rehearsal.APPLICATION_PORTS.items():
            self.config["services"][name]["ports"] = [f"127.0.0.1:{published}:{target}"]
        self.ports = rehearsal.selected_ports(self.config)
        self.mapped = dict(zip(self.ports, range(28001, 28005)))
        self.images = {name: "test-image" for name in self.ports}

    def build(self, loopback=True, project="fwguard9-0123456789ab"):
        return rehearsal.fixture(self.config, project, self.ports, self.mapped, self.images, loopback)

    def test_wildcard_ipv6_and_additional_bindings_are_rejected(self):
        for entry in (["8800:8000"], ["0.0.0.0:8800:8000"], ["[::]:8800:8000"],
                      ["127.0.0.1:8800:8000", "8800:8000"]):
            with self.subTest(entry=entry):
                config = copy.deepcopy(self.config)
                config["services"]["backend"]["ports"] = entry
                with self.assertRaisesRegex(ValueError, "loopback binding"):
                    rehearsal.selected_ports(config)

    def test_extra_exposed_service_is_rejected(self):
        self.config["services"]["celery-worker"]["ports"] = ["127.0.0.1:8999:8000"]
        with self.assertRaisesRegex(ValueError, "unexpected exposed"):
            rehearsal.selected_ports(self.config)

    def test_only_port_bindings_change_between_phases(self):
        before = self.build(False)
        after = self.build(True)
        for name, service in before["services"].items():
            self.assertTrue(service["ports"][0].startswith("0.0.0.0:"))
            self.assertEqual(after["services"][name]["ports"],
                             [service["ports"][0].replace("0.0.0.0:", "127.0.0.1:", 1)])
            service["ports"] = after["services"][name]["ports"]
        self.assertEqual(before, after)

    def test_no_public_names_credentials_or_host_mounts_are_copied(self):
        self.config["services"]["backend"]["environment"] = {"SHOULD_NOT_COPY": "private-marker"}
        fixture = self.build()
        # internal網はDockerの公開口も消す。外向き経路はサービス起動前に個別に閉じる。
        self.assertFalse(fixture["networks"]["default"].get("internal", False))
        self.assertNotIn("private-marker", repr(fixture))
        for name, service in fixture["services"].items():
            self.assertNotIn("container_name", service)
            self.assertNotIn("env_file", service)
            self.assertNotIn("build", service)
            self.assertEqual(service["restart"], "no")
            if name != "db":
                self.assertNotIn("volumes", service)
                self.assertNotIn("environment", service)
        self.assertEqual(fixture["services"]["db"]["volumes"],
                         ["formwork_postgres_data:/var/lib/postgresql/data"])

    def test_every_service_waits_for_network_sealing_and_uses_local_dns(self):
        for name, service in self.build()["services"].items():
            with self.subTest(service=name):
                self.assertEqual(service.get("dns"), ["127.0.0.1"])
                self.assertEqual(service["entrypoint"][:2], ["sh", "-ec"])
                self.assertIn("/tmp/g9-network-ready", service["entrypoint"][2])
                self.assertIn('exec "$@"', service["entrypoint"][2])
                self.assertNotIn("NET_ADMIN", service.get("cap_add", []))
                self.assertEqual(service["command"], [])

    def test_guard_accepts_only_own_subnet_and_host_return_route(self):
        lines = "172.30.0.0/16 dev eth0 scope link src 172.30.0.2\n192.168.1.2 via 172.30.0.1 dev eth0"
        validate_routes(lines, "192.168.1.2", "172.30.0.0/16")
        for extra in ("default via 172.30.0.1 dev eth0", "192.0.2.0/24 via 172.30.0.1 dev eth0"):
            with self.subTest(extra=extra), self.assertRaisesRegex(RuntimeError, "unexpected routes"):
                validate_routes(lines + "\n" + extra, "192.168.1.2", "172.30.0.0/16")
        with self.assertRaisesRegex(RuntimeError, "unexpected routes"):
            validate_routes("172.30.0.0/16 dev eth0", "192.168.1.2", "172.30.0.0/16")

    def test_only_published_ports_count_as_host_bindings(self):
        binding = [{"HostIp": "127.0.0.1", "HostPort": "28001"}]
        self.assertEqual(rehearsal.published_bindings({"3000/tcp": binding, "8000/tcp": None}),
                         {"3000/tcp": binding})
        self.assertEqual(rehearsal.published_bindings({"3000/tcp": binding, "8000/tcp": binding}),
                         {"3000/tcp": binding, "8000/tcp": binding})

    def test_public_or_ambiguous_project_names_are_rejected(self):
        for name in ("formwork-cad", "fwguard9", "fwguard9-../public", "fwguard9-123"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "isolated project"):
                self.build(project=name)

    def test_storage_changes_require_review(self):
        for name, field, value in (("db", "volumes", ["/public:/var/lib/postgresql/data"]),
                                   ("redis", "volumes", ["public:/data"]),
                                   ("redis", "command", "redis-server --appendonly yes")):
            with self.subTest(name=name, field=field):
                original = copy.deepcopy(self.config)
                self.config["services"][name][field] = value
                with self.assertRaisesRegex(ValueError, "storage definition changed"):
                    self.build()
                self.config = original

    def test_ports_must_be_distinct_and_different_from_public_ports(self):
        for value in (5434, self.mapped["redis"]):
            with self.subTest(value=value):
                self.mapped["db"] = value
                with self.assertRaisesRegex(ValueError, "distinct high ports"):
                    self.build()

    def test_http_probe_never_serves_image_files(self):
        namespace = {"__name__": "probe_test"}
        exec(rehearsal.HTTP_PROBE, namespace)
        server = HTTPServer(("127.0.0.1", 0), namespace["EmptyResponse"])
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            for method, path in (("GET", "/"), ("GET", "/.env"),
                                 ("GET", "/src/main.py"), ("HEAD", "/")):
                client = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
                try:
                    client.request(method, path)
                    response = client.getresponse()
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.getheader("Content-Length"), "0")
                    self.assertEqual(response.read(), b"")
                finally:
                    client.close()
        finally:
            server.shutdown()
            thread.join(timeout=2)
            server.server_close()


class NetworkOwnership(unittest.TestCase):
    def setUp(self):
        self.project = "fwguard9-0123456789ab"
        self.item = {
            "Id": "a" * 64,
            "Config": {"Labels": {"com.docker.compose.project": self.project}},
            "HostConfig": {"Dns": ["127.0.0.1"]},
            "NetworkSettings": {"Networks": {self.project + "_default": {
                "IPAddress": "172.30.0.2", "IPPrefixLen": 16, "Gateway": "172.30.0.1"}}},
        }
        self.run = Mock(return_value="172.30.0.0/16 dev eth0\n192.168.1.2 via 172.30.0.1 dev eth0")

    def seal(self):
        return seal_network(self.item, self.project, "192.168.1.2", "fixture-image",
                            self.project + "-route-db", self.run)

    def test_admin_helper_joins_only_the_verified_container(self):
        result = self.seal()
        command = self.run.call_args.args[0]
        self.assertEqual(command[command.index("--network") + 1], "container:" + "a" * 64)
        self.assertEqual(command[command.index("--cap-add") + 1], "NET_ADMIN")
        self.assertNotIn("--privileged", command)
        self.assertNotIn("host", command)
        self.assertTrue(result["ipv6_default_absent"])

    def test_foreign_container_or_network_never_runs_helper(self):
        for change in ("project", "network", "dns"):
            with self.subTest(change=change):
                item = copy.deepcopy(self.item)
                if change == "project":
                    item["Config"]["Labels"]["com.docker.compose.project"] = "formwork-cad"
                elif change == "network":
                    item["NetworkSettings"]["Networks"]["public"] = {}
                else:
                    item["HostConfig"]["Dns"] = []
                with self.assertRaises(RuntimeError):
                    seal_network(item, self.project, "192.168.1.2", "fixture-image",
                                 self.project + "-route-db", self.run)
        self.run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
