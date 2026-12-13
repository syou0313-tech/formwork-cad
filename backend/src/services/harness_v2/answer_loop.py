"""画面に保存された答えを、通しの答えへ変換し、流し直しと表示用のまとめの作り直しまでつなぐ。

命令（docs/verification/harness-v2-e2e/answer_loop.py）と backend の背景の処理の両方から呼ぶ。
段を流す所・まとめを作る所は引数で差し替えられる（試験は偽の物を渡す）。
終了値: 0 全部通った／1 一部の答えを直せなかった（残りで流し直した）／3 途中の段か作り直しが落ちた／
        4 流し直す答えが 1 件も無かった／75 重い処理の順番待ちが時間切れ。
"""

import json
import os
import signal
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

from .pipeline_view import OPEN, STAGES, spread_bundled_answers
from .view_answers import convert_view_answers

WORKER_COMMAND = (sys.executable, "-m", "src.services.harness_v2.rerun_command")
HEAVY_FROM = "S8"
HEAVY_LOCK = Path.home() / ".claude/autorun/heavy.lock"
SNAPSHOT_LIMIT = 300 * 1024 * 1024
VIEW_FILE = "表示用のまとめ.json"


def write_json(path, value):
    path = Path(path)
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.write("\n")
    os.replace(stream.name, path)


def answers_path(out):
    out = Path(out)
    return out.parent / f"{out.name}-人の答え.json"


def stage_range(first, through):
    if first not in STAGES or through not in STAGES or STAGES.index(first) > STAGES.index(through):
        raise ValueError("流し直す段と --through の順序を確認してください")
    return list(STAGES[STAGES.index(first):STAGES.index(through) + 1])


def stage_command(pdf, out, answers, stage, replay=None, heavy_lock=HEAVY_LOCK, scripts=None):
    if scripts is None:
        if not replay:
            raise ValueError("画面の流し直しには再生元が必要です")
        command = [*WORKER_COMMAND, "step", str(pdf), str(out)]
    else:
        command = [sys.executable, str(Path(scripts) / "run_all.py"), str(pdf), "-", str(out)]
    command += ["--answers", str(answers), "--stage", stage]
    if replay:
        command += ["--replay", str(replay)]
    if heavy_lock and STAGES.index(stage) >= STAGES.index(HEAVY_FROM):
        command = ["flock", "-w", "1800", "-E", "75", str(heavy_lock), *command]
    return command


def build_commands(pdf, out, answers, first, through, replay=None, heavy_lock=HEAVY_LOCK, scripts=None):
    """実際には流さず、段ごとの命令だけを返す。第 8 段より後ろは重い処理の鍵の中で流す。"""
    return [(stage, stage_command(pdf, out, answers, stage, replay, heavy_lock, scripts))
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


def stop_group(process, grace=5.0):
    """子のプロセスグループ（flock・run_all とその子）を止める。終わらなければ強く止める。"""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(process.pid, sig)
        except ProcessLookupError:
            return
        try:
            process.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            continue


def run_group(command, **options):
    """命令を新しいプロセスグループで流し、終了値を返す。待っている間に止められたら（任務の時間切れなど）
    グループごと止めてから例外を通す。子を残さない。"""
    process = subprocess.Popen(command, start_new_session=True, **options)
    try:
        return process.wait()
    except BaseException:
        stop_group(process)
        raise


def run_subprocess(command):
    # Celery が sys.stderr を fileno のないログ用オブジェクトに置き換えても、
    # 子の標準出力は従来どおりプロセスの標準エラー出力へ送る。
    return run_group(command, stdout=2)


def make_view_subprocess(out, view_out, scripts=None):
    command = ([*WORKER_COMMAND, "view", str(out), str(view_out)] if scripts is None else
               [sys.executable, str(Path(scripts) / "make_view.py"), str(out), "--out", str(view_out)])
    return run_group(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run_answer_loop(pdf, out, summary, view_answers, *, base=None, replay=None, through="S11", view_out=None,
                    run_command=run_subprocess, build_view=None, heavy_lock=HEAVY_LOCK,
                    scripts=None):
    """答えを変換して保存し、段を順に流し、表示用のまとめを作り直す。結果の辞書を返す。

    run_command(命令) -> 終了値、build_view(通しの出力先, まとめの出力先) -> 終了値 を差し替えられる。
    まとめは「ファイルが作られ、読める」時だけ成功とする（問いが多すぎる印は別の欄で返す）。
    """
    converted = convert_view_answers(summary, view_answers, existing_answers=base or {})
    # 表示用のまとめで束ねた問いは、代表への答えを束の全部の番号へ配ってから保存する（L6）。
    spread, conflicts = spread_bundled_answers(summary, converted["答え"])
    converted["直せなかった答え"].extend(conflicts)
    report = {"直せなかった答え": converted["直せなかった答え"], "流し直す段": converted["流し直す段"],
              "流した段": [], "束に配った答え": spread, "終了値": 0}
    if converted["流し直す段"] is None:
        report.update({"終了値": 4, "理由": "流し直せる答えがありません"})
        return report
    out = Path(out)
    if scripts is None and not replay:
        raise ValueError("画面の流し直しには再生元が必要です")
    if replay and Path(replay).resolve() == out.resolve():
        raise ValueError("再生する答えの保存場所と出力先は分けてください")
    saved = answers_path(out)
    write_json(saved, converted["答え"])  # 流す前に合わせた答えを残す（出力は壊さない）。
    report["合わせた答え"] = str(saved)
    report["前"] = {"最後の段の出力": snapshot(out, through), "表示用のまとめ": summary_counts(summary)}
    for stage, command in build_commands(pdf, out, saved, converted["流し直す段"], through, replay,
                                         heavy_lock, scripts):
        if command[0] == "flock" and heavy_lock == HEAVY_LOCK:
            # 配布先の作業処理には開発環境の鍵の置き場がない。既存の鍵は作り直さない。
            HEAVY_LOCK.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        code = run_command(command)
        report["流した段"].append({"段": stage, "終了値": code})
        if code:
            report.update({"終了値": 75 if code == 75 else 3,
                           "理由": f"{stage} が終了値 {code} で止まりました"
                                   + ("（重い処理の順番待ちが時間切れ）" if code == 75 else "")})
            return report
    report["後"] = {"最後の段の出力": snapshot(out, through)}
    if view_out:
        view_out = Path(view_out)
        view_out.mkdir(parents=True, exist_ok=True)
        made = view_out / VIEW_FILE
        before = made.stat().st_mtime_ns if made.exists() else None
        code = build_view(out, view_out) if build_view else make_view_subprocess(out, view_out, scripts)
        new_summary = None
        if made.exists() and (code == 0 or made.stat().st_mtime_ns != before):
            try:
                new_summary = json.loads(made.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                new_summary = None
        report["表示用のまとめの作り直し"] = {"終了値": code, "作れた": new_summary is not None}
        if not isinstance(new_summary, dict):
            report.update({"終了値": 3, "理由": f"表示用のまとめを作れませんでした（終了値 {code}）"})
            return report
        report["後"]["表示用のまとめ"] = summary_counts(new_summary)
        report["問いが多すぎる"] = bool((new_summary.get("数") or {}).get("多すぎる"))
        report["表示用のまとめ"] = str(made)
    report["終了値"] = 1 if report["直せなかった答え"] else 0
    return report
