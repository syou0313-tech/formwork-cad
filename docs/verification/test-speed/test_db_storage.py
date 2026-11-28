import unittest

from measure_db_storage import with_tmpfs


class DbStorageMount(unittest.TestCase):
    def command(self, name, image="db-image"):
        return ["docker", "run", "-d", "--rm", "--name", name, image]

    def test_mount_only_changes_isolated_candidate_database(self):
        command = self.command("fwgroups-s14-tmpfs-abc-g1-db")
        self.assertEqual(
            with_tmpfs(command, "db-image"),
            [*command[:-1], "--tmpfs", "/var/lib/postgresql/data:rw,size=1g", command[-1]],
        )

    def test_other_containers_keep_the_original_command(self):
        commands = [
            self.command("formwork-db-dev"),
            self.command("fwgroups-s14-volume-abc-g1-db"),
            self.command("fwgroups-s14-tmpfs-abc-g1-redis"),
            self.command("fwgroups-s14-tmpfs-abc-g1-db", "other-image"),
            ["docker", "network", "create", "fwgroups-s14-tmpfs-abc-g1-net"],
        ]
        for command in commands:
            with self.subTest(command=command):
                self.assertIs(with_tmpfs(command, "db-image"), command)
