"""conftest の設定・振分けを依存の無いホストでも検査する。DBの保証は reset_probe.py。"""
import ast
import os
from pathlib import Path
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]


def function(name):
    tree = ast.parse((ROOT / 'backend/tests/conftest.py').read_text())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    namespace = {'os': os, 'ValueError': ValueError}
    exec(compile(ast.Module(body=[node], type_ignores=[]), '<conftest>', 'exec'), namespace)
    return namespace[name]


class ResetContract(unittest.TestCase):
    def test_legacy_default_and_one_environment_switch(self):
        mode = function('_test_reset_mode')
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(mode(), 'recreate')
            os.environ['FW_TEST_DB_RESET_MODE'] = 'truncate'
            self.assertEqual(mode(), 'truncate')
            os.environ['FW_TEST_DB_RESET_MODE'] = 'recreate'
            self.assertEqual(mode(), 'recreate')

    def test_unknown_or_empty_mode_is_not_silently_accepted(self):
        mode = function('_test_reset_mode')
        for value in ('', 'truncat', 'TRUNCATE'):
            with self.subTest(value=value), patch.dict(os.environ, {'FW_TEST_DB_RESET_MODE': value}):
                with self.assertRaises(ValueError):
                    mode()


if __name__ == '__main__':
    unittest.main()
