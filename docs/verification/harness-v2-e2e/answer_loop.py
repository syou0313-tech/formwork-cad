"""画面に保存された答えを、通しの答えへ変換し、流し直しと表示用のまとめの作り直しまでつなぐ。

answer_loop.py 原図.pdf 通しの出力先/A 表示用のまとめ.json 画面の答え.json --base 今までの人の答え.json
               [--replay dir] [--through S11] [--view-out dir]

画面の答え.json は {問いの番号: 画面で打つ文字} の形。結果は標準出力に JSON で返す。
段の出力は標準エラーへ回し、標準出力は結果の JSON だけにする。
終了値: 0 全部通った／1 一部の答えを直せなかった（残りで流し直した）／2 入力の問題／3 途中の段か作り直しが落ちた／
        4 流し直す答えが 1 件も無かった／75 重い処理の順番待ちが時間切れ。
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from src.services.harness_v2.answer_loop import run_answer_loop  # noqa: E402
from src.services.harness_v2.pipeline_view import STAGES  # noqa: E402


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("入力のファイルに同じ欄が複数あります")
        value[key] = item
    return value


def _read(path):
    with Path(path).open(encoding="utf-8") as stream:
        value = json.load(stream, object_pairs_hook=_unique_object)
    if not isinstance(value, dict):
        raise ValueError("入力のファイルは名前と値の組を持つJSONで指定してください")
    return value


def run(args):
    """ファイルを読み、中身は backend の関数（services/harness_v2/answer_loop.py）に任せる。"""
    return run_answer_loop(args.pdf, args.out, _read(args.summary), _read(args.view_answers),
                           base=_read(args.base) if args.base else {}, replay=args.replay,
                           through=args.through, view_out=args.view_out, scripts=HERE)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("out", type=Path, help="通しの出力先（A）")
    parser.add_argument("summary", type=Path, help="表示用のまとめ.json")
    parser.add_argument("view_answers", type=Path, help="問いの番号と画面の答え（文字列、または選んだ・理由・文字の欄）のJSON")
    parser.add_argument("--base", type=Path, help="今までの人の答え")
    parser.add_argument("--replay", type=Path)
    parser.add_argument("--through", default="S11", choices=STAGES)
    parser.add_argument("--view-out", type=Path)
    args = parser.parse_args(argv)
    try:
        report = run(args)
    except (OSError, ValueError) as error:
        report = {"終了値": 2, "理由": str(error)}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report["終了値"]


if __name__ == "__main__":
    sys.exit(main())
