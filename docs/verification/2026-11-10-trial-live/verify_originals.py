"""Compare the original upload files with the pre-release backup, read-only."""
import hashlib
import json
import sys
import tarfile
from pathlib import Path

OUT = Path(__file__).resolve().parent
ROOT = OUT.parents[2]
RELEASE = Path('/home/syou/backups/formwork-cad/trial-live-20261110-0645')


def sha(stream):
    digest = hashlib.sha256()
    while chunk := stream.read(1024 * 1024):
        digest.update(chunk)
    return digest.hexdigest()


def main():
    assert len(sys.argv) == 2 and sys.argv[1] in {'before', 'after'}
    archives = list((RELEASE / 'backup').glob('formwork_uploads_*.tar.gz'))
    assert len(archives) == 1
    uploads = ROOT / 'backend/uploads'
    originals = {}
    with tarfile.open(archives[0], 'r:gz') as archive:
        for entry in archive:
            if not entry.isfile():
                continue
            relative = Path(entry.name)
            assert not relative.is_absolute() and '..' not in relative.parts
            target = uploads / relative
            assert target.resolve().is_relative_to(uploads.resolve()) and not target.is_symlink()
            stream = archive.extractfile(entry)
            expected = sha(stream)
            with target.open('rb') as current:
                assert sha(current) == expected, 'An original file differs from the backup'
            originals[str(relative)] = expected
    assert originals
    result = {'files': len(originals), 'all_backed_up_originals_unchanged': True,
              'manifest_sha256': hashlib.sha256(json.dumps(originals, sort_keys=True).encode()).hexdigest(),
              'backup_sha256': sha(archives[0].open('rb'))}
    (OUT / ('originals-' + sys.argv[1] + '.json')).write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result))


if __name__ == '__main__':
    main()
