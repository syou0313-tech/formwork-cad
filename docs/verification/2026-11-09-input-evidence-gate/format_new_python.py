"""Format only new stage files; compare canonical ASTs including unchanged import sets."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
FILES = ["src/services/member_evidence_review.py", "tests/test_member_evidence_review_core.py",
         "tests/test_input_evidence_quantities.py", "tests/test_audit_report_uncertainty.py",
         "tests/test_input_evidence_integration.py"]


def canonical(source):
    tree = ast.parse(source)
    class ImportOrder(ast.NodeTransformer):
        def generic_visit(self, node):
            super().generic_visit(node)
            for field, value in ast.iter_fields(node):
                if not isinstance(value, list):
                    continue
                # Sort only adjacent import statements, never across executable statements.
                output, imports = [], []
                for item in value:
                    if isinstance(item, (ast.Import, ast.ImportFrom)):
                        item.names.sort(key=lambda alias: (alias.name, alias.asname or ""))
                        imports.append(item)
                    else:
                        output.extend(sorted(imports, key=ast.dump)); imports = []
                        output.append(item)
                output.extend(sorted(imports, key=ast.dump))
                setattr(node, field, output)
            return node
    return ast.dump(ImportOrder().visit(tree), include_attributes=False)


def snapshot():
    return {name: (ROOT / "backend" / name).read_text(encoding="utf-8") for name in FILES}


before = snapshot()
for command in (["check", "--fix", "--select", "I", "--no-cache"], ["format", "--no-cache"]):
    result = subprocess.run([sys.executable, "-m", "ruff", *command, *FILES], cwd=ROOT / "backend",
                            capture_output=True, text=True, encoding="utf-8")
    print(result.stdout + result.stderr)
    if result.returncode:
        raise SystemExit(result.returncode)
after = snapshot()
comparison = {name: {"canonical_ast_unchanged": canonical(before[name]) == canonical(after[name]),
                     "before_sha256": hashlib.sha256(before[name].encode()).hexdigest(),
                     "after_sha256": hashlib.sha256(after[name].encode()).hexdigest()} for name in FILES}
(OUT / "python-format-equivalence.json").write_text(json.dumps(comparison, indent=2) + "\n", encoding="utf-8", newline="\n")
assert all(item["canonical_ast_unchanged"] for item in comparison.values()), comparison
check = subprocess.run([sys.executable, "-m", "ruff", "check", "--no-cache", "--output-format=json", *FILES],
                       cwd=ROOT / "backend", capture_output=True, text=True, encoding="utf-8")
(OUT / "new-python-lint.json").write_text(check.stdout, encoding="utf-8", newline="\n")
print(check.stdout)
raise SystemExit(check.returncode)
