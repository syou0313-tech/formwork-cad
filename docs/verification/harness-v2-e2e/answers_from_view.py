"""表示用のまとめと画面の答えから、通しに渡す答えのファイルを作る。"""

import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
from src.services.harness_v2.view_answers import convert_view_answers


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("入力のファイルに同じ欄が複数あります")
        value[key] = item
    return value


def _read(path):
    with path.open(encoding="utf-8") as stream:
        value = json.load(stream, object_pairs_hook=_unique_object)
    if not isinstance(value, dict):
        raise ValueError("入力のファイルは名前と値の組を持つJSONで指定してください")
    return value


def _write_new(path, value):
    # 書き終えたファイルを、既存の答えを置き換えずに出力先へ置く。
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.write("\n")
        os.link(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summary", type=Path, help="表示用のまとめのJSON")
    parser.add_argument("view_answers", type=Path, help="問いの番号と画面の答え（文字列、または選んだ・理由・文字の欄）を持つJSON")
    parser.add_argument("--base", type=Path, help="既存の人の答えを読み、新しい出力に引き継ぐ")
    parser.add_argument("--out", type=Path, required=True, help="通しの --answers に渡す新しいJSON")
    args = parser.parse_args(argv)
    try:
        result = convert_view_answers(
            _read(args.summary), _read(args.view_answers),
            existing_answers=_read(args.base) if args.base else None,
        )
        _write_new(args.out, result["答え"])
    except (OSError, ValueError) as error:
        print(f"書き出せませんでした。{error}", file=sys.stderr)
        return 2
    print(json.dumps({key: result[key] for key in ("流し直す段", "直せなかった答え")}, ensure_ascii=False))
    return int(bool(result["直せなかった答え"]))


if __name__ == "__main__":
    sys.exit(main())
