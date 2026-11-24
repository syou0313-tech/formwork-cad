"""退避本体は docker の代役。原本・DB・Windows の実フォルダは使わない。"""
import contextlib
import errno
import hashlib
import importlib.util
import io
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
NOTICE = "【要対応】型枠CADの退避の写しを作れません.txt"


class BackupMirrorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "backup"
        self.mirror = self.root / "Windows mirror"
        self.alerts = self.root / "Downloads"
        self.bin = self.root / "bin"
        self.config = self.root / "config"
        for folder in (self.source, self.alerts, self.bin, self.config):
            folder.mkdir()
        self.env = {**os.environ, "FORMWORK_ENV": "dev",
                    "FORMWORK_BACKUP_DIR": str(self.source),
                    "FORMWORK_BACKUP_MIRROR_DIR": str(self.mirror),
                    "FORMWORK_ALERT_DIR": str(self.alerts),
                    "XDG_CONFIG_HOME": str(self.config), "TMPDIR": str(self.root),
                    "PATH": str(self.bin) + os.pathsep + os.environ["PATH"]}
        # コマンドを限定する。予想外の docker 命令を本物へ転送しない。
        fake = self.bin / "docker"
        fake.write_text('''#!/usr/bin/env python3
import io, os, sys, tarfile
args = sys.argv[1:]
if 'pg_dump' in args:
    if os.environ.get('FAKE_DUMP_FAIL'): sys.exit(8)
    print('CREATE TABLE public.members (id integer);')
    print('-- ' + 'synthetic backup ' * 100)
    print('-- PostgreSQL database dump complete')
elif 'python' in args:
    print('/synthetic/uploads')
elif 'psql' in args and args[-1] == 'select count(*) from drawings':
    print(1)
elif 'psql' in args and args[-1] == 'select path from drawings':
    print('/synthetic/uploads/drawings/test/00000000-0000-4000-8000-000000000001.pdf')
elif 'tar' in args:
    with tarfile.open(fileobj=sys.stdout.buffer, mode='w|gz') as archive:
        data = b'%PDF-1.4 synthetic'
        entry = tarfile.TarInfo('./drawings/test/00000000-0000-4000-8000-000000000001.pdf')
        entry.size = len(data)
        archive.addfile(entry, io.BytesIO(data))
else:
    sys.exit('Unexpected docker command (real docker is never called)')
''')
        fake.chmod(0o700)

    def backup(self, **env):
        result = subprocess.run(["bash", str(ROOT / "scripts/db_backup.sh")],
                                env={**self.env, **env}, text=True, capture_output=True)
        return result, result.stdout + result.stderr

    def module(self):
        spec = importlib.util.spec_from_file_location("backup_mirror", ROOT / "scripts/backup_mirror.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def copy(self, day="20261124"):
        """成功した退避二つを入力にする。実 DB の処理を含まない。"""
        output = io.StringIO()
        with patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stdout(output):
            code = self.module().main([str(self.source), "formwork_dev", day])
        self.assertEqual(code, 0, output.getvalue())
        return output.getvalue()

    def seed(self, day="20261124"):
        for kind, name in (("db", f"formwork_dev_{day}_120000.sql.gz"),
                           ("uploads", f"formwork_uploads_{day}_120001.tar.gz")):
            data = b"synthetic " + name.encode()
            (self.source / name).write_bytes(data)
            (self.source / f".formwork_dev-{kind}-mirror-ready").write_text(
                f"{hashlib.sha256(data).hexdigest()}  {name}\n")

    def generations(self):
        return sorted(self.mirror.glob("formwork_mirror_dev_*"))

    def test_success_copies_both_after_backup_and_retries_same_day(self):
        result, output = self.backup()
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("backup ok(DB)", output)
        self.assertIn("backup ok(図面)", output)
        self.assertEqual(len(self.generations()), 1, output)
        generation = self.generations()[0]
        for source in self.source.glob("*.gz"):
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),
                             hashlib.sha256((generation / source.name).read_bytes()).hexdigest())
        checked = subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=generation, capture_output=True)
        self.assertEqual(checked.returncode, 0, checked.stderr)
        self.assertEqual(len(checked.stdout.splitlines()), 2)
        shutil.rmtree(generation)
        result, output = self.backup()
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("skip(DB)", output)
        self.assertIn("skip(図面)", output)
        self.assertEqual(len(self.generations()), 1, output)

    def test_unconfigured_logs_one_line(self):
        result, output = self.backup(FORMWORK_BACKUP_MIRROR_DIR="")
        self.assertEqual(result.returncode, 0, output)
        self.assertEqual(output.count("写し先が未設定"), 1)
        self.assertFalse(self.mirror.exists())
        self.assertFalse(list(self.alerts.iterdir()))

    def test_config_file_works_without_cron_change_and_environment_wins(self):
        config = self.config / "formwork-cad" / "backup.env"
        config.parent.mkdir()
        config.write_text(f'FORMWORK_BACKUP_MIRROR_DIR="{self.mirror}"\n')
        del self.env["FORMWORK_BACKUP_MIRROR_DIR"]
        result, output = self.backup()
        self.assertEqual(result.returncode, 0, output)
        self.assertEqual(len(self.generations()), 1, output)
        result, output = self.backup(FORMWORK_BACKUP_MIRROR_DIR="")
        self.assertIn("写し先が未設定", output)

    def test_failed_primary_backup_is_not_mirrored(self):
        result, output = self.backup(FAKE_DUMP_FAIL="1")
        self.assertEqual(result.returncode, 1, output)
        self.assertFalse(self.mirror.exists())

    def test_unwritable_destination_does_not_fail_primary_and_notifies(self):
        self.mirror.write_text("not a directory")
        result, output = self.backup()
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("backup mirror FAILED", output)
        self.assertIn("本体の退避", (self.alerts / NOTICE).read_text())
        self.assertEqual(len(list(self.source.glob("*.gz"))), 2)

    def test_checksum_mismatch_never_publishes_or_prunes(self):
        self.seed("20261123")
        self.copy("20261123")
        previous = self.generations()
        self.seed()
        real_copy = shutil.copyfile

        def corrupt(source, target):
            real_copy(source, target)
            Path(target).write_bytes(b"corrupted in transfer")

        with patch("shutil.copyfile", side_effect=corrupt):
            output = self.copy()
        self.assertIn("SHA-256", output)
        self.assertEqual(self.generations(), previous)
        self.assertFalse(list(self.mirror.glob(".formwork_mirror_*")))
        self.assertTrue((self.alerts / NOTICE).exists())
        self.copy()
        self.assertEqual(len(self.generations()), 2)
        self.assertFalse((self.alerts / NOTICE).exists(), "成功した再試行でこの知らせだけを片付ける")

    def test_existing_corrupt_generation_is_not_overwritten(self):
        self.seed()
        self.copy()
        generation = self.generations()[0]
        archive = next(generation.glob("*.sql.gz"))
        archive.write_bytes(b"keep evidence of damage")
        output = self.copy()
        self.assertIn("SHA-256", output)
        self.assertEqual(archive.read_bytes(), b"keep evidence of damage")
        self.assertTrue((self.alerts / NOTICE).exists())

    def test_windows_notice_path_uses_configured_user(self):
        module = self.module()
        self.assertEqual(module.alert_path({}, Path("/mnt/c/Users/example person/formwork-cad-backups")),
                         Path("/mnt/c/Users/example person/Downloads") / NOTICE)

    def test_skipped_unfinished_backup_is_not_mirrored(self):
        from datetime import datetime
        today = datetime.now().strftime("%Y%m%d")
        self.seed(today)
        (self.source / ".formwork_dev-db-mirror-ready").unlink()
        result, output = self.backup()
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("skip(DB)", output)
        self.assertIn("成功確認", output)
        self.assertEqual(self.generations(), [])

    def test_changed_source_is_not_mirrored(self):
        self.seed()
        next(self.source.glob("*.sql.gz")).write_bytes(b"unfinished overwrite")
        output = self.copy()
        self.assertIn("成功確認", output)
        self.assertEqual(self.generations(), [])

    def test_notice_cleanup_failure_does_not_misreport_copy_failure(self):
        self.seed()
        real_unlink = Path.unlink

        def denied(path, *args, **kwargs):
            if path.name == NOTICE:
                raise PermissionError("cannot remove notice")
            return real_unlink(path, *args, **kwargs)

        with patch.object(Path, "unlink", denied):
            output = self.copy()
        self.assertEqual(len(self.generations()), 1)
        self.assertIn("古い知らせを消せません", output)
        self.assertNotIn("backup mirror FAILED", output)

    def test_permission_and_full_disk_failures_keep_sources_and_notify(self):
        self.seed()
        for error in (PermissionError(errno.EACCES, "Permission denied"),
                      OSError(errno.ENOSPC, "No space left on device")):
            with self.subTest(error=error), patch("shutil.copyfile", side_effect=error):
                output = self.copy()
                self.assertIn(str(error), output)
                self.assertEqual(self.generations(), [])
                self.assertEqual(len(list(self.source.glob("*.gz"))), 2)
                self.assertIn(str(error), (self.alerts / NOTICE).read_text())

    def test_notification_failure_is_logged(self):
        self.seed()
        self.env["FORMWORK_ALERT_DIR"] = str(self.root / "missing-alerts")
        with patch("shutil.copyfile", side_effect=OSError(errno.ENOSPC, "disk full")):
            output = self.copy()
        self.assertIn("知らせも置けません", output)

    def test_retains_14_owned_generations_only(self):
        self.mirror.mkdir()
        unrelated = self.mirror / "personal.txt"
        unrelated.write_text("keep")
        unowned = self.mirror / "formwork_mirror_dev_20260101_120000"
        unowned.mkdir()
        (unowned / "important.txt").write_text("keep")
        outside = self.root / "outside"
        outside.mkdir()
        (outside / "keep.txt").write_text("keep")
        link = self.mirror / "formwork_mirror_dev_20260102_120000"
        link.symlink_to(outside, target_is_directory=True)
        for day in range(1, 17):
            date = f"202611{day:02d}"
            self.seed(date)
            self.copy(date)
        owned = [p for p in self.generations() if (p / "SHA256SUMS").is_file()]
        self.assertEqual(len(owned), 14)
        self.assertEqual(owned[0].name, "formwork_mirror_dev_20261103_120001")
        self.assertTrue(unrelated.exists())
        self.assertTrue((unowned / "important.txt").exists())
        self.assertTrue(link.is_symlink())
        self.assertTrue((outside / "keep.txt").exists())


if __name__ == "__main__":
    unittest.main()
