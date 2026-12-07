"""通しの出力を、画面の流し直しの元（task.result の「流し直しの元」）として持たせる。

流し直しは通しの出力先を上書きするので、AI の答え（各段の質問の記録）は別のフォルダ（再生元）へ写して凍らせる。
写すのは段ごとの「原本の指紋」「答える相手」「質問の記録」と S8-答える相手.json だけ（段の再生が読むのはこれだけ）。

書く前に、全部の段の記録がそろい、原本の指紋が読取の原図と一致し、代役（開発用の作り物の答え）で流した通しで
ないことを確かめる。代役なら書かず、書かなかった理由を残す（画面は理由付きで流し直しを断る）。
"""

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from .answer_loop import answers_path, write_json
from .pipeline_view import STAGES, stage_fields
from .rerun import SOURCE_KEY, SOURCE_SKIPPED, now_text

DESCRIPTOR = "流し直しの元.json"
MARKER = "S8-答える相手.json"
STANDIN_PREFIX = "代役:"


class Rejected(ValueError):
    """流し直しの元にできない通し。理由を持つ。"""


def replay_dir(out):
    out = Path(out)
    return out.parent / f"{out.name}-再生の答え"


def inspect_run(out, fingerprint):
    """通しの出力を確かめ、段ごとの答える相手を返す。使えなければ Rejected。"""
    out = Path(out)
    if not out.is_dir():
        raise Rejected(f"通しの出力先 {out} がありません")
    missing = [stage for stage in STAGES if not (out / f"{stage}.json").is_file()]
    if missing:
        raise Rejected("通しの段の記録が足りません（" + "、".join(missing) + "）")
    origins = {}
    for stage in STAGES:
        values = dict(stage_fields(out / f"{stage}.json", set(), {"原本の指紋", "答える相手"}))
        if values.get("原本の指紋") != fingerprint:
            raise Rejected(f"{stage} の原本の指紋が読取の原図と一致しません")
        origin = values.get("答える相手")
        if isinstance(origin, str) and origin.startswith(STANDIN_PREFIX):
            raise Rejected(f"代役で流した通しです（{stage} の答える相手が「{origin}」）")
        origins[stage] = origin
    marker = out / MARKER
    if marker.is_file():
        bound = json.loads(marker.read_text(encoding="utf-8"))
        if not isinstance(bound, dict) or "代役" in bound:
            raise Rejected(f"代役で流した通しです（{MARKER} の答える相手が代役）")
    return origins


def freeze_replay(out, destination=None):
    """各段の AI の答えを再生元へ写す（作り直す時は丸ごと入れ替える）。再生元のパスを返す。"""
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
            write_json(staged / f"{stage}.json", {**values, "質問の記録": receipts})
        if (out / MARKER).is_file():
            shutil.copyfile(out / MARKER, staged / MARKER)
        if destination.exists():
            shutil.rmtree(destination)
        staged.rename(destination)
    return destination


def describe(out, fingerprint, *, replay=None):
    """確かめて再生元を凍らせ、「流し直しの元」の辞書を返す。使えなければ Rejected。"""
    out = Path(out).resolve()
    origins = inspect_run(out, fingerprint)
    frozen = freeze_replay(out, replay)
    source = {"通しの出力先": str(out), "再生元": str(frozen), "原本の指紋": fingerprint,
              "答える相手": origins, "書いた時刻": now_text()}
    if answers_path(out).is_file():
        source["今までの人の答え"] = str(answers_path(out))
    return source


def attach(result, out, fingerprint, **options):
    """task.result に流し直しの元を書いた新しい辞書を返す。使えない通しなら元を外し、理由を残す。"""
    try:
        source = describe(out, fingerprint, **options)
    except Rejected as rejected:
        cleaned = {k: v for k, v in (result or {}).items() if k != SOURCE_KEY}
        return {**cleaned, SOURCE_SKIPPED: str(rejected)}
    cleaned = {k: v for k, v in (result or {}).items() if k != SOURCE_SKIPPED}
    return {**cleaned, SOURCE_KEY: source}


def write_descriptor(out, fingerprint):
    """通しを流し終えた出力先に、流し直しの元（または使えない理由）を書く。run_all.py が呼ぶ。"""
    out = Path(out)
    try:
        body = {SOURCE_KEY: describe(out, fingerprint)}
    except Rejected as rejected:
        body = {SOURCE_SKIPPED: str(rejected)}
    write_json(out / DESCRIPTOR, body)
    return body
