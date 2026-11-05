"""Check the supplement's math and model mapping without running product or DB code."""
import ast
from itertools import combinations
import importlib.util
import json
from pathlib import Path
from uuid import uuid4

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('independent_oracle', HERE/'fixed-364-volume-oracle.py')
oracle = importlib.util.module_from_spec(spec)
import sys
sys.modules[spec.name] = oracle
spec.loader.exec_module(oracle)

truth = json.loads(oracle.FIXTURE.read_text())
original = oracle.ROOT/'docs/verification/2026-08-26-jww-manual-validation/inject_and_validate.py'
tree = ast.parse(original.read_text())
names = {'fnd_name', 'col_name', 'fgb_name', '_base_spec', 'current_member_specs'}
nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
assert len(nodes) == len(names)
future = ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)
module = ast.fix_missing_locations(ast.Module(body=[future]+nodes, type_ignores=[]))
namespace = {'VALIDATION_ID': 'only-pure-spec-builder', 'EXPECTED_MEMBER_COUNT': 364}
exec(compile(module, str(original), 'exec'), namespace)
original_specs = namespace['current_member_specs'](truth, uuid4())
boxes = oracle.build_boxes(json.loads(oracle.FIXTURE.read_text(), parse_float=oracle.Decimal))
assert set(original_specs) == {b.name for b in boxes}
for box in boxes:
    source = original_specs[box.name]
    center = [source[k] for k in ('pos_x', 'pos_y', 'pos_z')]
    size = [source[k] for k in ('width', 'depth', 'height')]
    reconstructed = [center[i]-size[i]/2 for i in range(3)] + [center[i]+size[i]/2 for i in range(3)]
    assert max(abs(actual/2000-expected) for actual, expected in zip(box.bounds, reconstructed)) < 1e-9

examples = [
    ([], 0),
    ([(0,0,0,2,2,2)], 8),
    ([(0,0,0,2,2,2), (1,1,1,3,3,3)], 15),
    ([(0,0,0,2,2,2), (2,0,0,4,2,2)], 16),
    ([(0,0,0,2,2,2)]*3, 8),
    ([(0,0,0,5,5,5), (1,1,1,2,2,2)], 125),
]
for inputs, expected in examples:
    assert oracle.union_volume(inputs) == expected

checked = 0
max_cutters = 0
for target in boxes:
    if target.kind != 'COL':
        continue
    cuts = [oracle.intersection(target.bounds, other.bounds) for other in boxes
            if oracle.PRIORITY[other.kind] < oracle.PRIORITY[target.kind]]
    cuts = [b for b in cuts if b is not None]
    max_cutters = max(max_cutters, len(cuts))
    # Different algorithm: exact inclusion/exclusion, with no boundary-cell union.
    inclusion_exclusion = 0
    for count in range(1, len(cuts)+1):
        for subset in combinations(cuts, count):
            common = subset[0]
            for item in subset[1:]:
                common = oracle.intersection(common, item)
                if common is None:
                    break
            if common is not None:
                inclusion_exclusion += (-1)**(count+1)*oracle.volume(common)
    assert inclusion_exclusion == oracle.union_volume(cuts)
    checked += 1

result = {'passed': True, 'database_used': False, 'product_code_imported': False,
          'pure_fixture_input_builder_only': True, 'member_names_and_bounds_match_original': 364,
          'analytic_union_examples': len(examples),
          'independent_inclusion_exclusion_column_checks': checked,
          'maximum_positive_volume_cutters_per_column': max_cutters,
          'original_fixture_and_expected_values_modified': False}
output = HERE/'fixed-364-volume-oracle-validation.json'
assert not output.exists()
output.write_text(json.dumps(result, indent=2)+'\n')
print(json.dumps(result, indent=2))
