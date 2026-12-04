"""python3 docs/verification/harness-v2-e2e/make_view.py 入力ディレクトリ [--out 出力ディレクトリ]"""
import argparse
import json
from pathlib import Path
import re
import resource
import subprocess
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
from src.services.harness_v2.pipeline_view import make_view


def main():
    parser = argparse.ArgumentParser(description="保存した12段から一棟の表示用のまとめ.jsonを作る")
    parser.add_argument("source", type=Path)
    parser.add_argument("--out", type=Path, help="既定は入力と同じディレクトリ")
    parser.add_argument("--commit", help="git の履歴を含まない配布物で使う、まとめを作るコードの commit")
    args = parser.parse_args()
    stamp = monotonic()
    try:
        revision = args.commit
        if revision is None:
            git = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                                 capture_output=True, text=True)
            revision = git.stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{7,64}", revision):
            raise ValueError("作った版を確認できません。--commit でこのコードの版を指定してください")
        result = make_view(args.source, args.out or args.source, revision)
        # まとめを作れたら成功（0）。問いが多すぎる印は別の欄で返し、終了値には使わない。
        result["問いが多すぎる"] = bool(result["数"]["多すぎる"])
        code = 0
    except (KeyError, ValueError, OSError) as error:
        result = {"作成できなかった理由": str(error)}
        code = 2
    result["最大メモリ_KiB"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    result["所要秒"] = round(monotonic() - stamp, 3)
    print(json.dumps(result, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
