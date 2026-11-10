"""Create an isolated overlay with only the missing, lock-verified official npm package."""
import base64, hashlib, json, os, pathlib, shutil, subprocess, tarfile, tempfile
OUT = pathlib.Path(__file__).resolve().parent
ROOT = OUT.parents[2]
FRONT = ROOT / "frontend"
NODE = pathlib.Path("/home/syou/.nvm/versions/node/v22.23.4/bin/node")
NPM = NODE.parent.parent / "lib/node_modules/npm/bin/npm-cli.js"
COPY = pathlib.Path(tempfile.mkdtemp(prefix="formwork-review-dependency-"))
for name in ("package.json", "package-lock.json"):
    shutil.copy2(FRONT / name, COPY / name)
modules = COPY / "node_modules"
modules.mkdir()
for item in (FRONT / "node_modules").iterdir():
    if item.name == ".vite":
        (modules / item.name).mkdir()
    elif item.name == "@testing-library":
        (modules / item.name).mkdir()
        for child in item.iterdir():
            if child.name != "user-event":
                (modules / item.name / child.name).symlink_to(child, target_is_directory=child.is_dir())
    else:
        (modules / item.name).symlink_to(item, target_is_directory=item.is_dir())
lock = json.loads((COPY / "package-lock.json").read_text())["packages"]["node_modules/@testing-library/user-event"]
assert lock["resolved"].startswith("https://registry.npmjs.org/@testing-library/user-event/")
command = [str(NODE), str(NPM), "pack", "@testing-library/user-event@" + lock["version"], "--ignore-scripts", "--registry=https://registry.npmjs.org", "--cache", str(COPY / "npm-cache"), "--json"]
result = subprocess.run(command, cwd=COPY, capture_output=True, text=True, timeout=120, check=True)
(OUT / "dependency-pack-output.txt").write_text(result.stdout + result.stderr)
metadata = json.loads(result.stdout)[0]
archive = COPY / metadata["filename"]
integrity = "sha512-" + base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode()
assert integrity == lock["integrity"], "npm archive differs from lock integrity"
destination = modules / "@testing-library/user-event"
destination.mkdir(parents=True)
with tarfile.open(archive) as tf:
    for member in tf.getmembers():
        path = pathlib.PurePosixPath(member.name)
        assert path.parts[0] == "package" and ".." not in path.parts
        member.name = str(pathlib.PurePosixPath(*path.parts[1:]))
        if member.name and member.name != ".":
            tf.extract(member, destination, filter="data")
(OUT / "dependency-workspace.json").write_text(json.dumps({"workspace": str(COPY), "pack_exit_code": 0, "integrity": integrity}, indent=2) + "\n")
print(COPY)
