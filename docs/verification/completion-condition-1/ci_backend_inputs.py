"""Repository files read by backend tests, shared by both isolated runners."""
import hashlib
import shutil

REPO_INPUTS = ("docker-compose.prod.yml", ".env.prod.example",
               "docs/production-deploy.md", "scripts/db_backup.sh",
               "docker-compose.dev.yml", ".gitignore", "scripts/rotate_encryption_key.sh")
DOC_INPUTS = ("docs/DRAWING_CONVENTIONS.md", "docs/PICKUP_LIST.md")
# Some branches do not yet contain the rotation tool. Its absence is evidence,
# never permission to omit tests. Required inputs still fail if missing.
OPTIONAL_INPUTS = frozenset({"scripts/rotate_encryption_key.sh"})
INPUT_CHANGED_EXIT_CODE = 86  # Outside pytest's exit codes 0-5.


class InputChangedError(ValueError):
    pass


def sha_or_missing(path):
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


def input_hashes(root, names):
    hashes = {}
    for name in names:
        digest = sha_or_missing(root / name)
        if digest is None and name not in OPTIONAL_INPUTS:
            raise FileNotFoundError(f"必須の試験入力が無い: {name}")
        hashes[name] = digest
    return hashes


def freeze_inputs(root, snapshot, names=REPO_INPUTS):
    for name in names:
        source, destination = root / name, snapshot / name
        if name in OPTIONAL_INPUTS and not source.exists():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    return input_hashes(snapshot, names)


def changed_inputs(expected, *roots):
    # Comparing None also rejects a file created after an absent-input snapshot.
    return [name for name, digest in expected.items()
            if any(sha_or_missing(root / name) != digest for root in roots)]
