"""無関係な失敗を、基盤の守りが効いた証拠として採らない。"""
import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location('reset_probes', Path(__file__).with_name('run_probes.py'))
probes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probes)


class ProbeVerdictTests(unittest.TestCase):
    def test_unrelated_teardown_failure_is_not_schema_detection(self):
        node = 'tests/test_reset_probe.py::test_90_undeclared_schema_change[index]'
        result = {'cleaned': True, 'container_exit_code': 1, 'public_containers_unchanged': True}
        evidence = {'reports': [{'nodeid': node, 'when': 'teardown', 'outcome': 'failed'}], 'schema_events': []}
        self.assertFalse(probes.verified('index', 1, result, evidence, 'unrelated failure'))

    def test_schema_detection_needs_the_expected_difference(self):
        node = 'tests/test_reset_probe.py::test_90_undeclared_schema_change[index]'
        result = {'cleaned': True, 'container_exit_code': 1, 'public_containers_unchanged': True}
        evidence = {'reports': [{'nodeid': node, 'when': 'teardown', 'outcome': 'failed'}],
                    'schema_events': [{'nodeid': node, 'unexpected': True, 'difference': {'columns': []}}]}
        self.assertFalse(probes.verified('index', 1, result, evidence, 'Undeclared DB schema change'))
        evidence['schema_events'][0]['difference'] = {'indexes': {'before': [], 'after': ['changed']}}
        self.assertTrue(probes.verified('index', 1, result, evidence, 'Undeclared DB schema change'))

    def test_a_later_test_running_invalidates_fail_stop(self):
        node = 'tests/test_reset_probe.py::test_90_undeclared_schema_change[index]'
        result = {'cleaned': True, 'container_exit_code': 1, 'public_containers_unchanged': True}
        evidence = {'reports': [{'nodeid': node, 'when': 'teardown', 'outcome': 'failed'},
                    {'nodeid': 'tests/test_reset_probe.py::test_91_must_not_run_after_schema_error',
                     'when': 'setup', 'outcome': 'passed'}],
                    'schema_events': [{'nodeid': node, 'unexpected': True, 'difference': {'indexes': {'before': [], 'after': ['changed']}}}]}
        self.assertFalse(probes.verified('index', 1, result, evidence, 'Undeclared DB schema change'))


if __name__ == '__main__':
    unittest.main()
