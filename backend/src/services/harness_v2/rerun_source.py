"""通しの出力を、画面の流し直しの元（task.result の「流し直しの元」）として持たせる。

流し直しは通しの出力先を上書きするので、AI の答え（各段の質問の記録）は別のフォルダ（再生元）へ写して凍らせる。
写すのは段ごとの「原本の指紋」「答える相手」「質問の記録」と、辿った出どころ（段の再生が読むのは指紋と質問の記録）。

書く前に、全部の段の記録がそろい、原本の指紋が読取の原図と一致し、各段の答えが本物の提供元まで辿れる
（replay_origin）ことを確かめる。代役・答える相手の無い記録・辿れない再生なら書かず、書かなかった理由を残す。
"""

import logging
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from . import replay_origin
from .answer_loop import answers_path, write_json
from .pipeline_view import STAGES, stage_fields
from .rerun import SOURCE_KEY, SOURCE_SKIPPED, now_text

DESCRIPTOR = "流し直しの元.json"
logger = logging.getLogger(__name__)


class Rejected(ValueError):
    """流し直しの元にできない通し。理由を持つ。"""


def replay_dir(out):
    out = Path(out)
    return out.parent / f"{out.name}-再生の答え"


def inspect_run(out, fingerprint):
    """通しの出力を確かめ、段ごとの答えの出どころ（replay_origin.trace の結果）を返す。使えなければ Rejected。"""
    out = Path(out)
    if not out.is_dir():
        raise Rejected("通しの出力先がありません")
    missing = [stage for stage in STAGES if not (out / f"{stage}.json").is_file()]
    if missing:
        raise Rejected("通しの段の記録が足りません（" + "、".join(missing) + "）")
    try:
        for stage in STAGES:
            values = dict(stage_fields(out / f"{stage}.json", set(), {"原本の指紋"}))
            if values.get("原本の指紋") != fingerprint:
                raise Rejected(f"{stage} の原本の指紋が読取の原図と一致しません")
        return replay_origin.check_folder(out, STAGES)
    except replay_origin.Untraceable as error:
        raise Rejected(str(error)) from error
    except (OSError, ValueError) as error:
        if isinstance(error, Rejected):
            raise
        raise Rejected(f"通しの段の記録を読めません（{type(error).__name__}）") from error


def freeze_replay(out, traced, destination=None):
    """各段の AI の答えと出どころを再生元へ写す（作り直す時は丸ごと入れ替える）。再生元のパスを返す。

    写しは識別の記録と「元の答える相手」「辿った再生元」を持ち、写し自身で本物と確かめられる
    （写しの元を辿り直さない）。保存先が任意の名前でも、通常の出力と区別できる。
    """
    out = Path(out)
    destination = Path(destination or replay_dir(out))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".replay-", dir=destination.parent) as work:
        staged = Path(work) / "staged"
        staged.mkdir()
        for stage in STAGES:
            receipts, values = [], {}
            for key, value in stage_fields(out / f"{stage}.json", {"質問の記録"}, {"原本の指紋", "答える相手"}):
                if key == "質問の記録":
                    receipts.append(value)
                else:
                    values[key] = value
            write_json(staged / f"{stage}.json", {**values, **traced[stage], "質問の記録": receipts})
        write_json(staged / replay_origin.FROZEN_MARKER,
                   {"記録の種類": replay_origin.FROZEN_FORMAT, "版": 1})
        if destination.exists():
            shutil.rmtree(destination)
        staged.rename(destination)
    return destination


def describe(out, fingerprint, *, replay=None):
    """確かめて再生元を凍らせ、「流し直しの元」の辞書を返す。使えなければ Rejected。"""
    out = Path(out).resolve()
    traced = inspect_run(out, fingerprint)
    frozen = freeze_replay(out, traced, replay)
    source = {"通しの出力先": str(out), "再生元": str(frozen), "原本の指紋": fingerprint,
              "答えの出どころ": {stage: t["元の答える相手"] for stage, t in traced.items()},
              "辿った再生元": sorted({p for t in traced.values() for p in t["辿った再生元"]}),
              "書いた時刻": now_text()}
    if answers_path(out).is_file():
        source["今までの人の答え"] = str(answers_path(out))
    return source


def attach(result, out, fingerprint, **options):
    """task.result に流し直しの元を書いた新しい辞書を返す。使えない通しなら元を外し、理由を残す。"""
    try:
        source = describe(out, fingerprint, **options)
    except (OSError, ValueError) as rejected:
        cleaned = {k: v for k, v in (result or {}).items() if k != SOURCE_KEY}
        if isinstance(rejected, Rejected):
            reason = str(rejected)
        else:
            logger.exception("流し直しの元を書けませんでした")
            reason = f"再生元を写せませんでした（{type(rejected).__name__}）"
        return {**cleaned, SOURCE_SKIPPED: reason}
    cleaned = {k: v for k, v in (result or {}).items() if k != SOURCE_SKIPPED}
    return {**cleaned, SOURCE_KEY: source}


def write_descriptor(out, fingerprint):
    """通しを流し終えた出力先に、流し直しの元（または使えない理由）を書く。run_all.py が呼ぶ。"""
    out = Path(out)
    try:
        body = {SOURCE_KEY: describe(out, fingerprint)}
    except Rejected as rejected:
        body = {SOURCE_SKIPPED: str(rejected)}
    except (OSError, ValueError) as error:
        # 写しに失敗しても通しの段は失敗にしない。使えない理由として残す。
        body = {SOURCE_SKIPPED: f"再生元を写せませんでした（{type(error).__name__}）"}
    write_json(out / DESCRIPTOR, body)
    return body
