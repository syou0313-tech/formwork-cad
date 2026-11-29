import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main

spec = importlib.util.spec_from_file_location("shelf", Path(__file__).with_name("shelf.py"))
shelf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(shelf)


class PreparedCheckpointTest(TestCase):
    def test_rejects_changed_identity_and_changed_dump(self):
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            dump = folder / "before-recalc.sql.gz"
            dump.write_bytes(b"isolated database")
            manifest = {
                "identity": {"input": "expected"},
                "dump_sha256": shelf.sha256(dump),
                "validated": {"watch_fixes": []},
            }
            (folder / "before-recalc.json").write_text(json.dumps(manifest))
            self.assertEqual(shelf.load_prepared(folder, manifest["identity"]), (dump, manifest))
            with self.assertRaisesRegex(RuntimeError, "入力"):
                shelf.load_prepared(folder, {"input": "changed"})
            dump.write_bytes(b"different isolated database")
            with self.assertRaisesRegex(RuntimeError, "写し"):
                shelf.load_prepared(folder, manifest["identity"])


if __name__ == "__main__":
    main()
