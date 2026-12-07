"""画面で保存した答えから、読取の流し直しと表示用のまとめの差し替えまでを行う（状態は task.result の中）。

task.result の「流し直し」= {"状態": "流し直し中"|"済"|"失敗", "始めた時刻", "終えた時刻", "流す段", "理由", "直せなかった答え"}。
task.result の「流し直しの元」= {"通しの出力先": 必須, "再生元": 任意, "今までの人の答え": 任意}（読取の処理が持たせる）。
"""

import json
import logging
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .answer_loop import VIEW_FILE, run_answer_loop
from .view_answers import convert_view_answers

logger = logging.getLogger(__name__)
KEY, SOURCE_KEY = "流し直し", "流し直しの元"
RUNNING, DONE, FAILED = "流し直し中", "済", "失敗"
STALE = timedelta(hours=3)  # 流し直しは約 25 分。これを超えた「流し直し中」は落ちたものとして新しく始められる。
NO_SOURCE = "流し直しに要る通しの出力がこの案件にありません"
PLACEHOLDERS = {"どれでもない", "どれでもない（入力する）"}


class Refused(Exception):
    def __init__(self, status, reason, **extra):
        super().__init__(reason)
        self.status, self.reason, self.extra = status, reason, extra


def now_text():
    return datetime.now(timezone.utc).isoformat()


def state_of(result):
    return (result or {}).get(KEY) or {"状態": "未実行"}


def is_running(result, now=None):
    state = (result or {}).get(KEY) or {}
    if state.get("状態") != RUNNING:
        return False
    try:
        started = datetime.fromisoformat(state["始めた時刻"])
    except (KeyError, TypeError, ValueError):
        return True
    return (now or datetime.now(timezone.utc)) - started < STALE


def answers_from_entries(entries):
    """保存済みの答えの記録から {問いの番号: 画面の答え} を作る。同じ番号は後の答えが勝つ。

    「通しの答え」を持つ記録は、保存時に convert_view_answers へ渡したのと同じ形で返す。
    「入力の形」が一欄なら文字列、欄なら欄の辞書。どちらも保存時と同じ変換になる。
    「通しの答え」の無い以前の記録は、以前と同じく選んだ候補か文字を文字列で返す。
    """
    answers = {}
    for entry in entries or []:
        given = entry.get("入力") or {}
        if isinstance(entry.get("番号"), str) and "通しの答え" in entry and isinstance(given, dict) and given:
            single = entry.get("入力の形") == "一欄" and set(given) == {"文字"}
            answers[entry["番号"]] = given["文字"] if single else dict(given)
            continue
        chosen = given.get("選んだ")
        text = chosen if chosen is not None and chosen not in PLACEHOLDERS else given.get("文字")
        if isinstance(entry.get("番号"), str) and isinstance(text, str):
            answers[entry["番号"]] = text
    return answers


def prepare(result, summary):
    """流し直しを始めてよいか確かめ、(画面の答え, 変換結果, 元) を返す。だめなら Refused。"""
    answers = answers_from_entries(result.get("view_answers"))
    if not answers:
        raise Refused(409, "保存済みの答えが 1 件もありません")
    try:
        converted = convert_view_answers(summary, answers)
    except ValueError as error:
        raise Refused(422, str(error)) from error
    if converted["流し直す段"] is None:
        raise Refused(422, "流し直せる答えがありません", **{"直せなかった答え": converted["直せなかった答え"]})
    source = result.get(SOURCE_KEY)
    if not isinstance(source, dict) or not source.get("通しの出力先"):
        raise Refused(409, NO_SOURCE)
    return answers, converted, source


def start_state(converted):
    return {"状態": RUNNING, "始めた時刻": now_text(), "終えた時刻": None, "流す段": converted["流し直す段"],
            "理由": None, "直せなかった答え": converted["直せなかった答え"]}


def execute(summary, answers, source, pdf_bytes, fingerprint, *, loop=run_answer_loop, **loop_args):
    """流し直して新しいまとめを作る。結果の辞書（状態・理由・直せなかった答え・view_summary）を返す。"""
    outcome = {"状態": FAILED, "理由": None, "直せなかった答え": [], "view_summary": None, "流す段": None}
    try:
        out = Path(source["通しの出力先"])
        if not out.is_dir():
            raise Refused(409, NO_SOURCE)
        with tempfile.TemporaryDirectory(prefix="formwork-rerun-") as work:
            pdf = Path(work) / "原図.pdf"
            pdf.write_bytes(pdf_bytes)
            base = None
            if source.get("今までの人の答え"):
                base = json.loads(Path(source["今までの人の答え"]).read_text(encoding="utf-8"))
            report = loop(pdf, out, summary, answers, base=base, replay=source.get("再生元"),
                          view_out=Path(work) / "view", **loop_args)
            outcome["直せなかった答え"] = report.get("直せなかった答え", [])
            outcome["流す段"] = report.get("流し直す段")
            if report.get("終了値") not in (0, 1):
                outcome["理由"] = report.get("理由") or f"流し直しが終了値 {report.get('終了値')} で止まりました"
                return outcome
            made = json.loads((Path(work) / "view" / VIEW_FILE).read_text(encoding="utf-8"))
        if made.get("原本の指紋") != fingerprint:
            outcome["理由"] = "作り直したまとめの図面の指紋が元の図面と一致しません"
            return outcome
        outcome.update({"状態": DONE, "view_summary": {**made, "版": summary["版"] + 1}})
    except Refused as error:
        outcome["理由"] = error.reason
    except (OSError, ValueError, KeyError) as error:
        outcome["理由"] = f"流し直しの途中で止まりました（{error}）"
    except Exception:
        logger.exception("流し直しに失敗しました")
        outcome["理由"] = "流し直しの処理に失敗しました"
    return outcome


def apply_outcome(result, outcome):
    """結果を task.result に反映した新しい辞書を返す。失敗時は前のまとめを保つ。"""
    previous = result.get(KEY) or {}
    state = {"状態": outcome["状態"], "始めた時刻": previous.get("始めた時刻"), "終えた時刻": now_text(),
             "流す段": outcome.get("流す段") or previous.get("流す段"), "理由": outcome["理由"],
             "直せなかった答え": outcome["直せなかった答え"]}
    merged = {**result, KEY: state}
    if outcome["状態"] == DONE:
        merged["view_summary"] = outcome["view_summary"]
    return merged
