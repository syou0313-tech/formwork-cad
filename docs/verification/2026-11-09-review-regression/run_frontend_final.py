"""Recheck a frozen source snapshot with a lock-verified, isolated dependency overlay."""
import hashlib, json, os, pathlib, shutil, subprocess, time
OUT = pathlib.Path(__file__).resolve().parent
ROOT = OUT.parents[2]
FRONT = ROOT / "frontend"
BASE = pathlib.Path(json.loads((OUT / "dependency-workspace.json").read_text())["workspace"])
COPY = BASE / "final" / "frontend"
COPY.mkdir(parents=True, exist_ok=True)
if not (COPY / "node_modules").exists():
    (COPY / "node_modules").symlink_to(BASE / "node_modules", target_is_directory=True)
for name in ("package.json", "package-lock.json", "tsconfig.json", "next-env.d.ts", "next.config.mjs", "tailwind.config.js", "postcss.config.js", ".eslintrc.json", "vitest.config.ts"):
    if (FRONT / name).exists():
        shutil.copy2(FRONT / name, COPY / name)
fixture = pathlib.Path("docs/verification/2026-11-09-independent-review-ui/synthetic-backend-envelopes.json")
(COPY.parent / fixture).parent.mkdir(parents=True, exist_ok=True)
shutil.copy2(ROOT / fixture, COPY.parent / fixture)
NODE = "/home/syou/.nvm/versions/node/v22.23.4/bin/node"
assert str(COPY).startswith("/tmp/formwork-review-dependency-")
def hashes(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / "src").rglob("*") if p.is_file()}
before = hashes(FRONT)
# Synchronize changed/new source files only; no original files or installed packages are written.
shutil.copytree(FRONT / "src", COPY / "src", dirs_exist_ok=True)
if (FRONT / "public").is_dir():
    shutil.copytree(FRONT / "public", COPY / "public", dirs_exist_ok=True)
assert hashes(COPY) == before, "copy/source mismatch (including stale extra files)"
env = {**os.environ, "NEXT_TELEMETRY_DISABLED": "1", "PATH": str(pathlib.Path(NODE).parent) + ":" + os.environ["PATH"]}
checks = []
for name, args, timeout in [
    ("typegen", ["node_modules/next/dist/bin/next", "typegen"], 120),
    ("typecheck", ["node_modules/typescript/bin/tsc", "--noEmit", "--incremental", "false"], 180),
    ("lint", ["node_modules/next/dist/bin/next", "lint"], 180),
    ("tests", ["node_modules/vitest/vitest.mjs", "run"], 300),
    ("build", ["node_modules/next/dist/bin/next", "build"], 300),
]:
    start = time.monotonic()
    with (OUT / ("final-" + name + "-output.txt")).open("w") as log:
        try:
            result = subprocess.run([NODE] + args, cwd=COPY, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=timeout)
            code = result.returncode
        except subprocess.TimeoutExpired:
            code = "timeout"
    check = {"name": name, "command": [NODE] + args, "exit_code": code, "seconds": round(time.monotonic() - start, 2)}
    checks.append(check)
    print(json.dumps(check), flush=True)
report = {"workspace": str(COPY), "checks": checks, "source_hashes": before, "source_unchanged_during_checks": before == hashes(FRONT), "snapshot_unchanged_during_checks": before == hashes(COPY), "limits": ["Existing installed dependency packages reused through symlinks without package writes; only missing lock-verified user-event installed in isolated copy.", "No npm ci, real API, customer data, external AI, deployed rebuild, restart or original dependency package changes. Earlier Vitest runs wrote original .vite results cache via an initially shared symlink; the cache is now isolated. A separate production npm audit failed."]}
(OUT / "frontend-final-verification.json").write_text(json.dumps(report, indent=2) + "\n")
print(json.dumps({k: v for k, v in report.items() if k != "source_hashes"}), flush=True)
