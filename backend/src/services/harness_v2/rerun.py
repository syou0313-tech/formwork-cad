"""画面で保存した答えから、読取の流し直しと表示用のまとめの差し替えまでを行う（状態は task.result の中）。

task.result の「流し直し」= {"状態": "流し直し中"|"済"|"失敗", "始めた時刻", "終えた時刻", "流す段", "理由", "直せなかった答え",
                            成功時 "結果", AI の答えが無くて止めた時 "AI の答えが無い問い"}。
task.result の「流し直しの元」= {"通しの出力先": 必須, "再生元": 必須, "今までの人の答え": 任意, ...}
（rerun_source.attach が書く。代役で流した通しは書かず、「流し直しの元を書かなかった理由」を残す）。

流し直しの回: 受け付けた時に「回」（番号）を振り、任務は自分の回の時だけ「処理を始めた時刻」を書いて流し、
自分の回の時だけ結果を書き戻す。古いとみなす目安は、処理を始めた時刻から STALE、受け付けたまま始まらない時は
始めた時刻（受付）から QUEUE_STALE。

AI の段の答えは「再生元」（保存済みの答え）からだけ取り、外部の AI は呼ばない。再生元が無い時は始めない
（run_all.py は再生元が無いと代役の答えで流れるため）。再生の記録に無い問いに来た時は「AI の答えが無い」として止め、
前のまとめを保つ（代役の答えや 0 で埋めない）。成功した時は、使った答えごとに行方（受けた・受けなかった・確認待ち・
確かめられない）を答えの記録と状態に残し、開いたまま残った問いには前の答えと理由を付ける。
"""

import json
import logging
import tempfile
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import answer_loop, replay_origin
from .answer_loop import VIEW_FILE
from .pipeline_ai import NO_RECORDED_ANSWER
from .pipeline_view import OPEN, STAGES, stage_fields
from .view_answers import convert_view_answers

try:
    from billiard.exceptions import SoftTimeLimitExceeded
except ImportError:  # celery の無い所（命令から使う時）
    class SoftTimeLimitExceeded(Exception):
        pass

logger = logging.getLogger(__name__)
TIMED_OUT = ("流し直しが時間の上限（{minutes} 分）を超えたので止めました。"
             "外部の AI は呼んでいません。前のまとめのままです")
KEY, SOURCE_KEY = "流し直し", "流し直しの元"
RUNNING, DONE, FAILED = "流し直し中", "済", "失敗"
# 流し直しは約 25 分。任務の制限時間（3 時間）を過ぎても「流し直し中」なら、落ちたものとして新しく始められる。
TASK_LIMIT_SECONDS = 3 * 3600
STALE = timedelta(seconds=TASK_LIMIT_SECONDS, minutes=10)
# 受け付けたまま処理が始まらない（キューが詰まった・任務が失われた）時の目安。後から始まった古い回は自分の回で
# ないので流さない。
QUEUE_STALE = timedelta(hours=6)
NO_SOURCE = "流し直しに要る通しの出力がこの案件にありません"
SOURCE_SKIPPED = "流し直しの元を書かなかった理由"
# 画面へ出す理由にはサーバの場所を書かない（場所はログにだけ残す）。
MISSING_SOURCE = "流し直しの元が見つかりません（{what}がありません。片付けや入れ替えで消えた可能性があります）"
NO_REPLAY = "AI の答え（保存済みの答えの記録）がこの案件に無いため流し直せません。外部の AI は呼びません"
NO_AI_ANSWER = ("AI の答えが無い問いに来たため止めました（保存済みの答えに無い問い {count} 件: {numbers}）。"
                "外部の AI は呼んでいません。前のまとめのままです")
STANDIN = ("再生元の答えを本物の AI の答えと確かめられません（{where}）。"
           "代役（開発用の作り物の答え）や出どころの分からない答えは使えないため流し直せません")
PLACEHOLDERS = {"どれでもない", "どれでもない（入力する）"}
# 答えの行方。「受けた」答えは次の流し直しで送り直さない（段の記録の人の答えに残り、まとめからは問いが消える）。
ACCEPTED, NOT_ACCEPTED, WAITING, UNKNOWN = "受けた", "受けなかった", "確認待ち", "確かめられない"
LIST_LIMIT = 50
ADMIN = "管理"  # 問いの「宛て」。管理者宛ては画面の保存で受けない（L1）ので、行方の数とは別に数える。


class Refused(Exception):
    def __init__(self, status, reason, **extra):
        super().__init__(reason)
        self.status, self.reason, self.extra = status, reason, extra


def now_text():
    return datetime.now(timezone.utc).isoformat()


def state_of(result):
    return (result or {}).get(KEY) or {"状態": "未実行"}


def is_running(result, now=None):
    """流し直し中か。処理を始めた後は処理を始めた時刻から STALE、受け付けただけなら受付から QUEUE_STALE。"""
    state = (result or {}).get(KEY) or {}
    if state.get("状態") != RUNNING:
        return False
    began = state.get("処理を始めた時刻")
    limit = STALE if began else QUEUE_STALE
    try:
        started = datetime.fromisoformat(began or state["始めた時刻"])
    except (KeyError, TypeError, ValueError):
        return True
    return (now or datetime.now(timezone.utc)) - started < limit


def owns(result, run):
    """task.result の流し直しが、この回（run）の「流し直し中」か。回の無い以前の状態は回 None が持つ。"""
    state = (result or {}).get(KEY) or {}
    return state.get("状態") == RUNNING and state.get("回") == run


def mark_started(result, run):
    """自分の回なら処理を始めた時刻を書いた新しい辞書を、そうでなければ None を返す。"""
    # 受付期限後は回答を追加できるため、遅れて届いた回で新しい回答を取り込まない。
    if not owns(result, run) or result[KEY].get("処理を始めた時刻") or not is_running(result):
        return None
    return {**result, KEY: {**result[KEY], "処理を始めた時刻": now_text()}}


def source_problem(result):
    """流し直しの元が使えない理由（使えれば None）。ファイルの有無だけを見る（代役かは prepare で見る）。"""
    source = (result or {}).get(SOURCE_KEY)
    if not isinstance(source, dict) or not source.get("通しの出力先"):
        skipped = (result or {}).get(SOURCE_SKIPPED)
        return NO_SOURCE + (f"（{skipped}）" if skipped else "")
    if not source.get("再生元"):
        return NO_REPLAY
    for what, key in (("通しの出力先", "通しの出力先"), ("再生元", "再生元")):
        if not Path(source[key]).is_dir():
            logger.warning("流し直しの元の%sがありません: %s", what, source[key])
            return MISSING_SOURCE.format(what=what)
    return None


def source_status(result):
    problem = source_problem(result)
    return {"使える": problem is None, "理由": problem}


def answers_from_entries(entries):
    """保存済みの答えの記録から {問いの番号: 画面の答え} を作る。同じ番号は後の答えが勝つ。

    「通しの答え」を持つ記録は、保存時に convert_view_answers へ渡したのと同じ形で返す。
    「入力の形」が一欄なら文字列、欄なら欄の辞書。どちらも保存時と同じ変換になる。
    「通しの答え」の無い以前の記録も、選択に原文や理由が添えられていれば欄の辞書を保つ。
    一欄だけの以前の記録は、選んだ候補か文字を文字列で返す。

    前の流し直しで通しが受けた答えは除く（段の記録の人の答えに残っている）。
    """
    answers = {}
    for entry in entries or []:
        if (entry.get("流し直し") or {}).get("結果") == ACCEPTED:
            continue
        given = entry.get("入力") or {}
        legacy_fields = (isinstance(given, dict) and "選んだ" in given and any(
            isinstance(given.get(key), str) and given[key].strip() for key in ("文字", "理由")))
        if (isinstance(entry.get("番号"), str) and isinstance(given, dict) and given
                and ("通しの答え" in entry or legacy_fields)):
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
    if problem := source_problem(result):
        raise Refused(409, problem)
    source = result[SOURCE_KEY]
    if problem := standin_replay(source["再生元"]):
        raise Refused(409, problem)
    return answers, converted, source


def standin_replay(replay):
    """再生元の答えを本物の AI の答えと辿れなければ理由を、辿れれば None を返す（名前は L5 から）。

    全部の段の記録がそろい、各段の答える相手を replay_origin で辿って「指定の提供元」に行き着く事を要する。
    代役・答える相手の無い記録・辿れない「録った答え」は断る。
    """
    try:
        replay_origin.check_folder(replay, STAGES)
    except replay_origin.Untraceable as error:
        return STANDIN.format(where=str(error))
    return None


def start_state(converted):
    """受け付けた時の状態。「始めた時刻」は受付の時刻、処理を始めた時刻は任務が書く。"""
    return {"状態": RUNNING, "回": uuid.uuid4().hex, "始めた時刻": now_text(), "処理を始めた時刻": None,
            "終えた時刻": None, "流す段": converted["流し直す段"], "理由": None,
            "直せなかった答え": converted["直せなかった答え"]}


def replay_misses(out, stages):
    """流した段の質問の記録から、再生の記録に答えが無かった AI の問いの番号を集める。"""
    missing = []
    for stage in stages:
        path = Path(out) / f"{stage}.json"
        if not path.is_file():
            continue
        for _, receipt in stage_fields(path, {"質問の記録"}, set()):
            if not isinstance(receipt, dict):
                continue
            for attempt in receipt.get("試行") or ():
                reply = attempt.get("応答") if isinstance(attempt, dict) else None
                if isinstance(reply, dict) and reply.get("error_code") == NO_RECORDED_ANSWER:
                    number = attempt.get("番号") or (receipt.get("記録") or {}).get("番号")
                    if number not in missing:
                        missing.append(number)
    return missing


def _walk(question):
    yield question
    for key in ("項目", "問いの項目"):
        children = question.get(key)
        if children and not isinstance(children, (str, bytes, dict)):
            for child in children:
                if isinstance(child, dict):
                    yield from _walk(child)


def closed_in_stages(out, stages, numbers):
    """段の記録で、指定の問いの開閉と、答えで閉じた根拠があるかを返す。見つからない番号は含めない。

    {番号: {"閉じた": bool, "答えの根拠": bool}}。「状態」の欄が無い問い（束ねた親を含む）は開いているとみなし、
    同じ番号は最後に流した段の状態で決める。根拠は「答えで閉じた問い」か段の記録の「人の答え」にその番号があること。
    """
    found, evidence, wanted = {}, set(), set(numbers)
    for stage in stages:
        path = Path(out) / f"{stage}.json"
        if not wanted or not path.is_file():
            continue
        states, closed_here = {}, set()
        for key, value in stage_fields(path, {"questions", "答えで閉じた問い"}, set(), {"人の答え"}):
            if key == "答えで閉じた問い":
                if value in wanted:
                    closed_here.add(value)
            elif key == "人の答え":
                if value[0] in wanted:
                    evidence.add(value[0])
            else:
                for item in _walk(value if isinstance(value, dict) else {}):
                    if item.get("番号") in wanted:
                        states[item["番号"]] = (item.get("状態") or "開いている") not in OPEN
        evidence |= closed_here
        states.update({number: True for number in closed_here})
        found.update(states)
    return {number: {"閉じた": closed, "答えの根拠": number in evidence} for number, closed in found.items()}


def answer_fates(before, made, answers, rejected, out, stages):
    """使った答えの行方 {番号: {結果, 理由}} と、前の一覧に無かった開いている問いの番号を返す。"""
    old_numbers = {q.get("番号") for q in before.get("問い") or []}
    new_open = {q["番号"]: q for q in made.get("問い") or [] if q.get("状態") in OPEN}
    refused = {r.get("番号"): r.get("理由") for r in rejected or []}
    absent = [n for n in answers if n not in refused and n not in new_open]
    closed = closed_in_stages(out, stages, absent) if absent else {}
    fates = {}
    for number in answers:
        if number in refused:
            fates[number] = {"結果": NOT_ACCEPTED, "理由": f"答えを通しの形に直せませんでした（{refused[number]}）"}
        elif number in new_open:
            state = new_open[number]["状態"]
            fates[number] = ({"結果": NOT_ACCEPTED, "理由": "流し直しで通しが答えを受けず、問いは開いたままです"}
                             if state == "開いている" else
                             {"結果": WAITING, "理由": f"直した内容の確認を待っています（{state}）"})
        elif (closed.get(number) or {}).get("閉じた") and closed[number]["答えの根拠"]:
            fates[number] = {"結果": ACCEPTED, "理由": None}
        elif closed.get(number, {}).get("閉じた"):
            fates[number] = {"結果": UNKNOWN,
                             "理由": "段の記録では閉じていますが、答えで閉じた根拠（答えで閉じた問い・人の答え）がありません"}
        elif number in closed:
            fates[number] = {"結果": NOT_ACCEPTED,
                             "理由": "段の記録では問いが開いたままです（表示の件数の上限で一覧から外れています）"}
        else:
            fates[number] = {"結果": UNKNOWN, "理由": "新しい段の記録でこの問いの開閉を確かめられません"}
    fresh = [n for n in new_open if n not in old_numbers]
    return fates, fresh


def _annotate(made, answers, fates):
    """開いたまま残った問いに、前の答えと受けなかった理由を付ける（状態は変えない）。"""
    questions = []
    for q in made.get("問い") or []:
        fate = fates.get(q.get("番号"))
        if fate and fate["結果"] in (NOT_ACCEPTED, WAITING):
            q = {**q, "前の答え": answers[q["番号"]], "答えの扱い": fate}
        questions.append(q)
    return {**made, "問い": questions}


def result_summary(before, made, answers, fates, fresh):
    def listed(kind):
        return [{"番号": n, "答え": answers[n], "理由": f["理由"]} for n, f in fates.items() if f["結果"] == kind]

    def admin(summary):
        return [q.get("番号") for q in summary.get("問い") or [] if q.get("状態") in OPEN and q.get("宛て") == ADMIN]

    # 「開いている問い」は表示用のまとめの数（管理者宛ても含む）。管理者宛ては画面から答えられないので
    # 一覧に載った分を別に数え、前の一覧に無かった問いも利用者が答える物と分ける。
    old_counts, new_counts = before.get("数") or {}, made.get("数") or {}
    fresh_admin = set(admin(made)) & set(fresh)
    return {"前の版": before.get("版"), "新しい版": before.get("版") + 1,
            "閉じた問い": listed(ACCEPTED), "開いたままの答え": listed(NOT_ACCEPTED),
            "確認待ちの答え": listed(WAITING), "確かめられない答え": listed(UNKNOWN),
            "前の一覧に無かった問い": {"件数": len(fresh), "番号": fresh[:LIST_LIMIT],
                                "うち管理者宛て": len(fresh_admin),
                                "前の一覧が上限で切れていた": bool(old_counts.get("多すぎる"))},
            "開いている問い": {"前": old_counts.get("開いている問い"), "後": new_counts.get("開いている問い"),
                          "数え方": "表示用のまとめの回答待ち（管理者宛てを含む）"},
            "管理者宛ての問い": {"前": len(admin(before)), "後": len(admin(made)),
                          "数え方": "一覧に載った管理者宛ての開いている問い（画面からは答えない）"}}


def execute(summary, answers, source, pdf_bytes, fingerprint, *, loop=None, **loop_args):
    """流し直して新しいまとめを作る。結果の辞書（状態・理由・直せなかった答え・view_summary など）を返す。"""
    loop = loop or answer_loop.run_answer_loop
    outcome = {"状態": FAILED, "理由": None, "直せなかった答え": [], "view_summary": None, "流す段": None,
               "答えの行方": {}, "結果": None}
    try:
        out = Path(source["通しの出力先"])
        if not out.is_dir():
            logger.warning("流し直しの元の通しの出力先がありません: %s", out)
            raise Refused(409, MISSING_SOURCE.format(what="通しの出力先"))
        if not source.get("再生元"):
            raise Refused(409, NO_REPLAY)
        if not Path(source["再生元"]).is_dir():
            logger.warning("流し直しの元の再生元がありません: %s", source["再生元"])
            raise Refused(409, MISSING_SOURCE.format(what="再生元"))
        if problem := standin_replay(source["再生元"]):
            raise Refused(409, problem)
        with tempfile.TemporaryDirectory(prefix="formwork-rerun-") as work:
            pdf = Path(work) / "原図.pdf"
            pdf.write_bytes(pdf_bytes)
            base = None
            if source.get("今までの人の答え"):
                base = json.loads(Path(source["今までの人の答え"]).read_text(encoding="utf-8"))
            report = loop(pdf, out, summary, answers, base=base, replay=source["再生元"],
                          view_out=Path(work) / "view", **loop_args)
            outcome["直せなかった答え"] = report.get("直せなかった答え", [])
            outcome["流す段"] = report.get("流し直す段")
            stages = [row["段"] for row in report.get("流した段") or [] if row.get("段") in STAGES]
            # 段が通っても落ちても、再生の記録に無い問いがあれば理由はそれ（代役や 0 で埋めた結果を出さない）。
            missing = replay_misses(out, stages)
            if missing:
                shown = "、".join(map(str, missing[:10])) + ("ほか" if len(missing) > 10 else "")
                outcome["理由"] = NO_AI_ANSWER.format(count=len(missing), numbers=shown)
                outcome["AI の答えが無い問い"] = missing
                return outcome
            if report.get("終了値") not in (0, 1):
                outcome["理由"] = report.get("理由") or f"流し直しが終了値 {report.get('終了値')} で止まりました"
                return outcome
            made = json.loads((Path(work) / "view" / VIEW_FILE).read_text(encoding="utf-8"))
        if made.get("原本の指紋") != fingerprint:
            outcome["理由"] = "作り直したまとめの図面の指紋が元の図面と一致しません"
            return outcome
        fates, fresh = answer_fates(summary, made, answers, outcome["直せなかった答え"], out, stages)
        outcome.update({"状態": DONE, "view_summary": {**_annotate(made, answers, fates), "版": summary["版"] + 1},
                        "答えの行方": fates, "結果": result_summary(summary, made, answers, fates, fresh)})
    except Refused as error:
        outcome["理由"] = error.reason
    except SoftTimeLimitExceeded:
        raise  # 任務の時間切れは任務が受けて、自分の回の時に失敗を書き戻す（子は run_group が止めている）。
    except (OSError, ValueError, KeyError) as error:
        logger.exception("流し直しの途中で止まりました")
        outcome["理由"] = f"流し直しの途中で止まりました（{type(error).__name__}）"
    except Exception:
        logger.exception("流し直しに失敗しました")
        outcome["理由"] = "流し直しの処理に失敗しました"
    return outcome


def mark_entries(entries, fates, version):
    """流し直しで使った答えの記録に、行方と版を書き足す。既に受けた記録は変えない。"""
    marked = []
    for entry in entries or []:
        fate = fates.get(entry.get("番号"))
        if fate and (entry.get("流し直し") or {}).get("結果") != ACCEPTED:
            entry = {**entry, "流し直し": {**fate, "版": version}}
        marked.append(entry)
    return marked


def apply_outcome(result, outcome):
    """結果を task.result に反映した新しい辞書を返す。失敗時は前のまとめと答えの記録を保つ。"""
    previous = result.get(KEY) or {}
    state = {"状態": outcome["状態"], "回": previous.get("回"), "始めた時刻": previous.get("始めた時刻"),
             "処理を始めた時刻": previous.get("処理を始めた時刻"), "終えた時刻": now_text(),
             "流す段": outcome.get("流す段") or previous.get("流す段"), "理由": outcome["理由"],
             "直せなかった答え": outcome["直せなかった答え"]}
    for key in ("結果", "AI の答えが無い問い"):
        if outcome.get(key):
            state[key] = outcome[key]
    merged = {**result, KEY: state}
    if outcome["状態"] == DONE:
        merged["view_summary"] = outcome["view_summary"]
        merged["view_answers"] = mark_entries(result.get("view_answers"), outcome.get("答えの行方") or {},
                                              outcome["view_summary"]["版"])
    return merged
