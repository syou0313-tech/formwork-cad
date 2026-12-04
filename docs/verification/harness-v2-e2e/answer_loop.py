"""画面に保存された答えを、通しの答えへ変換し、流し直しと表示用のまとめの作り直しまでつなぐ。

answer_loop.py 原図.pdf 通しの出力先/A 表示用のまとめ.json 画面の答え.json --base 今までの人の答え.json
               [--replay dir] [--through S11] [--view-out dir]

画面の答え.json は {問いの番号: 画面で打つ文字} の形。結果は標準出力に JSON で返す。
段の出力は標準エラーへ回し、標準出力は結果の JSON だけにする。
終了値: 0 全部通った／1 一部の答えを直せなかった（残りで流し直した）／2 入力の問題／3 途中の段が落ちた／
        4 流し直す答えが 1 件も無かった／75 重い処理の順番待ちが時間切れ。
"""

import argparse
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from src.services.harness_v2.pipeline_view import OPEN, STAGES  # noqa: E402
from src.services.harness_v2.view_answers import convert_view_answers  # noqa: E402

HEAVY_FROM = "S8"
HEAVY_LOCK = Path.home() / ".claude/autorun/heavy.lock"
SNAPSHOT_LIMIT = 300 * 1024 * 1024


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


def _write(path, value):
    path = Path(path)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    os.replace(stream.name, path)


def answers_path(out):
    return out.parent / f"{out.name}-人の答え.json"


def stage_range(first, through):
    if first not in STAGES or through not in STAGES or STAGES.index(first) > STAGES.index(through):
        raise ValueError("流し直す段と --through の順序を確認してください")
    return list(STAGES[STAGES.index(first):STAGES.index(through) + 1])


def stage_command(pdf, out, answers, stage, replay=None, heavy=False):
    command = [sys.executable, str(HERE / "run_all.py"), str(pdf), "-", str(out),
               "--answers", str(answers), "--stage", stage]
    if replay:
        command += ["--replay", str(replay)]
    if heavy:
        command = ["flock", "-w", "1800", "-E", "75", str(HEAVY_LOCK), *command]
    return command


def build_commands(pdf, out, answers, first, through, replay=None):
    """実際には流さず、段ごとの命令だけを返す。第 8 段より後ろは重い処理の鍵の中で流す。"""
    return [(stage, stage_command(pdf, out, answers, stage, replay,
                                  STAGES.index(stage) >= STAGES.index(HEAVY_FROM)))
            for stage in stage_range(first, through)]


def snapshot(out, stage):
    """段の出力の記録・問いの数。大きい出力（第 10・11 段）は読まない。"""
    path = Path(out) / f"{stage}.json"
    if not path.exists() or path.stat().st_size > SNAPSHOT_LIMIT:
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    questions = data.get("questions") or []
    return {"段": stage, "問い": len(questions),
            "開いている問い": sum(q.get("状態") in OPEN for q in questions),
            "行の状態": dict(Counter(r.get("状態") for r in data.get("records") or []))}


def summary_counts(summary):
    return {"開いている問い": sum(q.get("状態") in OPEN for q in summary.get("問い") or []),
            "行の状態": dict(Counter(r.get("状態") for r in summary.get("行") or []))}


def run(args):
    summary, view_answers = _read(args.summary), _read(args.view_answers)
    base = _read(args.base) if args.base else {}
    converted = convert_view_answers(summary, view_answers, existing_answers=base)
    report = {"直せなかった答え": converted["直せなかった答え"], "流し直す段": converted["流し直す段"],
              "流した段": [], "終了値": 0}
    if converted["流し直す段"] is None:
        report.update({"終了値": 4, "理由": "流し直せる答えがありません"})
        return report
    # 流す前に合わせた答えを保存する（出力は壊さず、答えだけ先に残す）。
    saved = answers_path(args.out)
    _write(saved, converted["答え"])
    report["合わせた答え"] = str(saved)
    first = converted["流し直す段"]
    report["前"] = {"最後の段の出力": snapshot(args.out, args.through), "表示用のまとめ": summary_counts(summary)}
    for stage, command in build_commands(args.pdf, args.out, saved, first, args.through, args.replay):
        done = subprocess.run(command, check=False, stdout=sys.stderr)
        report["流した段"].append({"段": stage, "終了値": done.returncode})
        if done.returncode:
            report.update({"終了値": 75 if done.returncode == 75 else 3,
                           "理由": f"{stage} が終了値 {done.returncode} で止まりました"
                                   + ("（重い処理の順番待ちが時間切れ）" if done.returncode == 75 else "")})
            return report
    report["後"] = {"最後の段の出力": snapshot(args.out, args.through)}
    if args.view_out:
        args.view_out.mkdir(parents=True, exist_ok=True)
        view = subprocess.run([sys.executable, str(HERE / "make_view.py"), str(args.out), "--out", str(args.view_out)],
                              check=False, capture_output=True, text=True)
        report["表示用のまとめの作り直し"] = {"終了値": view.returncode}
        made = args.view_out / "表示用のまとめ.json"
        if view.returncode == 0 and made.exists():
            report["後"]["表示用のまとめ"] = summary_counts(json.loads(made.read_text(encoding="utf-8")))
        elif view.returncode:
            report.update({"終了値": 3, "理由": f"表示用のまとめの作り直しが終了値 {view.returncode} で止まりました"})
            return report
    report["終了値"] = 1 if report["直せなかった答え"] else 0
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("out", type=Path, help="通しの出力先（A）")
    parser.add_argument("summary", type=Path, help="表示用のまとめ.json")
    parser.add_argument("view_answers", type=Path, help="問いの番号と画面の文字列のJSON")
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
