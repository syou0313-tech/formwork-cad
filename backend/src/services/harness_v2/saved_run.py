"""開発用の指定案件で、読取専用の保存結果を照合して使う。保存先はサーバーだけが決める。"""

from collections import Counter
from contextlib import closing
import gzip
from hashlib import file_digest, sha256
from itertools import zip_longest
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from openpyxl import load_workbook

from src.config import settings

from . import (
    answer_loop, pipeline, pipeline_s11, pipeline_stream, pipeline_view, reading_diagnosis,
    replay_origin, rerun, rerun_command, rerun_source, s11_reports,
)

PREFIX = "reading-v2-saved-"
KEY = "saved_run"
STAGES = pipeline_view.STAGES
WRONG_FILE = "この原図と一致する保存結果を確認できません。取り込んだPDFを確かめてください"
INVALID = "保存結果の原図・版・再生元・帳票の照合ができません。保存先の設定と記録を確認してください"
PENDING = "回答の保存後は、流し直しで新しい帳票が確認できるまで取得できません"


class Rejected(ValueError):
    """固定の案内だけを画面へ返す。"""


def _require(condition, message=INVALID):
    if not condition:
        raise Rejected(message)


def _file(path):
    _require(path.resolve() == path and path.is_file())
    return path


def _digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def verify_pdf(drawing, expected):
    path = Path(drawing.path)
    _require(drawing.mime == "application/pdf" and expected and drawing.content_sha256 == expected
             and not path.is_symlink() and path.is_file() and _digest(path) == expected, WRONG_FILE)


def _paths():
    out, work = Path(settings.READING_V2_SAVED_RUN), Path(settings.READING_V2_SAVED_WORK)
    replay = rerun_source.replay_dir(out)
    for folder in (out, replay, work):
        _require(folder.is_absolute() and folder.resolve() == folder and folder != folder.parent)
    _require(out.is_dir() and replay.is_dir() and not any(
        work.is_relative_to(base) or base.is_relative_to(work) for base in (out, replay)))
    return out, replay, work


def _inputs(out, replay, fingerprint):
    # 文字列として照合する。記録にある任意のパスや、凍結前の古い再生元にはアクセスしない。
    descriptor = _file(out / rerun_source.DESCRIPTOR)
    source = json.loads(descriptor.read_bytes())[rerun.SOURCE_KEY]
    _require(source.get("原本の指紋") == fingerprint, WRONG_FILE)
    _require(source.get("通しの出力先") == str(out) and source.get("再生元") == str(replay)
             and source.get("答えの出どころ") == {stage: replay_origin.PROVIDER for stage in STAGES})
    files = [descriptor]
    answers = answer_loop.answers_path(out)
    if "今までの人の答え" in source or answers.exists():
        _require(source.get("今までの人の答え") == str(answers))
        files.append(_file(answers))
    for folder in (out, replay):
        for name, inspect in ((replay_origin.MARKER, replay_origin.marker_of),
                              (replay_origin.FROZEN_MARKER, replay_origin.is_frozen_copy)):
            marker = folder / name
            if marker.exists() or marker.is_symlink():
                files.append(_file(marker))
                inspect(folder)
    files.extend(_file(replay / f"{stage}.json") for stage in STAGES)
    return source, {str(path): _digest(path) for path in files}


async def _inspect(out, replay, fingerprint, progress):
    """一段ずつ読む。上流の版を通しと同じ方法で確かめ、凍結した質問の記録と突き合わせる。"""
    versions = {}
    issues = Counter()
    for index, stage in enumerate(STAGES, start=1):
        if progress:
            await progress(f"保存記録の版と再生する答えを照合しています（全{len(STAGES)}段のうち{index}段目）")
        # stage_io は単一の仕事を処理する作業プロセスの中だけで使う。
        with pipeline_stream.stage_io():
            saved = pipeline.read_json(_file(out / f"{stage}.json"))
            frozen = pipeline.read_json(replay / f"{stage}.json")
            _require(saved.get("原本の指紋") == frozen.get("原本の指紋") == fingerprint, WRONG_FILE)
            _require(saved.get("上流の版") == versions)
            _require(saved.get("答える相手") in (replay_origin.PROVIDER, replay_origin.RECORDED)
                     and saved["答える相手"] == frozen.get("答える相手")
                     and frozen.get("元の答える相手") == replay_origin.PROVIDER)
            _require("質問の記録" in saved and "質問の記録" in frozen)
            for actual, recorded in zip_longest(pipeline_stream.read_rows(saved, "質問の記録"),
                                               pipeline_stream.read_rows(frozen, "質問の記録")):
                _require(isinstance(actual, dict) and actual == recorded)
                label = reading_diagnosis.classify(actual)
                if label.startswith("再生"):
                    issues[label] += 1
            if stage == "S0":
                # 他の原図への差し替えはこの入口の対象外。
                _require(not saved.get("受付した資料")
                         and saved.get("受付の写し") == f"s0-truth-{fingerprint[:16]}.json.gz")
            if stage != "S11":
                versions.update(pipeline.stage_versions({stage: saved}))
    return issues


def _items(reader):
    reader.take(b"[")
    if reader.peek() != b"]":
        while True:
            yield reader.value(True)
            if reader.peek() == b"]":
                break
            reader.take(b",")
    reader.take(b"]")


def _check_truth(out, fingerprint, page_count):
    # 受付の写しはファイル名だけでは照合できない。全頁を一頁ずつ読み、末尾の圧縮検査まで通す。
    path = _file(out / f"s0-truth-{fingerprint[:16]}.json.gz")
    with gzip.open(path, "rb") as stream:
        reader = pipeline_view._Reader(stream)
        reader.take(b"{")
        seen = set()
        pages = 0
        while reader.peek() != b"}":
            key = reader.value(True)
            _require(key not in seen)
            seen.add(key)
            reader.take(b":")
            if key == "pages":
                for pages, page in enumerate(_items(reader), start=1):
                    _require(page["page"] == pages and len(page["size_pt"]) == 2
                             and isinstance(page["figures"], list))
            elif key == "source_sha256":
                _require(reader.value(True) == fingerprint, WRONG_FILE)
            else:
                reader.value(True)
            if reader.peek() != b"}":
                reader.take(b",")
        reader.take(b"}")
        _require(not reader.peek() and "source_sha256" in seen and pages == page_count and pages > 0)


def _check_quantities(stream, offset, details, others, totals):
    # 通しが「その他」をまとめる前の数量も含め、各明細の元の記録が同じかを確かめる。
    stream.seek(offset)
    rows = [row for row in details if row["type"] != "その他"] + others
    original = {row["根拠の記録"]: row for row in rows}
    _require(len(original) == len(rows))
    for quantity in _items(pipeline_view._Reader(stream)):
        row = original.pop(quantity["番号"], None)
        _require(row and row["状態"] == quantity["状態"]
                 and all(row[k] == v for k, v in s11_reports._detail(quantity).items()))
    _require(not original and s11_reports.amount_totals(rows) == totals == s11_reports.amount_totals(details))


def _check_pdf(path, cover, details, totals):
    # 付録の改頁は版により異なる。表紙・明細は既存の描画を使って再現し、折り返しと行順も含めて照合する。
    expected = s11_reports._pdf({"表紙": cover, "明細": details, "合計": totals, "仮": [], "手拾い": []})
    command = ["pdftotext", "-layout", "-enc", "UTF-8"]
    text = subprocess.run([*command, "-", "-"], input=expected, stdout=subprocess.PIPE, check=True).stdout
    pages = text.count(b"\f")
    _require(pages > 0)
    printed = subprocess.run([*command, "-l", str(pages), str(path), "-"],
                             stdout=subprocess.PIPE, check=True).stdout
    _require(printed == text)


def _reports(out, summary, issues):
    measured = json.loads(_file(out / "S11-測定.json").read_bytes())
    verification = measured.pop("帳票の検証")
    path = _file(out / "S11.json")
    # 大きな付録・審査記録を展開せず、検査した明細を同じ段の保存値へ結び付ける。
    root = pipeline_view._field_ranges(path, 0)
    editions = pipeline_view._field_ranges(path, root["帳票"][0])
    internal = pipeline_view._field_ranges(path, editions["社内向け"][0])
    with path.open("rb") as stream:
        read = pipeline_view._read_range
        _require(read(stream, root["原本の指紋"]) == summary["原本の指紋"]
                 and read(stream, root["通しの測定"]) == measured
                 and read(stream, root["測定"]) == measured["計算と帳票の測定"])
        details = read(stream, internal["明細"])
        totals = read(stream, internal["合計"])
        cover = read(stream, internal["表紙"])
        _check_quantities(stream, root["数量"][0], details, read(stream, internal["その他の内訳"]), totals)
    paths = {}
    for edition in pipeline_s11.EDITIONS:
        for suffix in pipeline_s11.FORMATS.values():
            path = _file(out / "S11-帳票" / f"S11-{edition}.{suffix}")
            if edition == "社内向け":
                paths[suffix] = _digest(path)
    _require(verification.get("状態") == "発行確認" and verification == pipeline_s11.inspect_reports(out, measured))
    with closing(load_workbook(out / "S11-帳票" / "S11-社内向け.xlsx", read_only=True)) as book:
        rows = book["Details"].values
        columns = (*s11_reports.DETAIL_COLUMNS, "状態", "図番")
        _require(next(rows)[:len(columns)] == columns)
        for actual, expected in zip_longest(rows, details):
            _require(actual is not None and expected is not None)
            _require(actual[:len(columns)] == tuple(None if expected[k] == "" else expected[k] for k in columns))
        _require([book["Summary"][cell].value for cell in ("B2", "B3")] == [totals["㎡"], totals["m³"]])
    _check_pdf(out / "S11-帳票" / "S11-社内向け.pdf", cover, details, totals)
    notice = "社内確認用です。提出用には使えません。"
    if issues:
        notice += "保存記録に" + "、".join(f"{k}が{n}件" for k, n in issues.items()) + "あります。"
    return {"revision": summary["版"], "files": paths, "notice": notice}


def _stage_files(folder, fingerprint):
    paths = [folder / f"{stage}.json" for stage in STAGES]
    paths.append(folder / f"s0-truth-{fingerprint[:16]}.json.gz")
    for stage in STAGES:
        parts = folder / f"{stage}-parts.json"
        if parts.exists():
            paths.append(parts)
    return paths


def _manifest(folder, fingerprint, original, task_dir):
    # 参照先は設定した原本と同一処理の前回までの出力だけ。次回は直接そのファイルを指す。
    files = {}
    for path in _stage_files(folder, fingerprint):
        target = path.resolve(strict=True)
        _require(target.name == path.name and (target.parent == original or (
            folder != original and target.parent.name == "results" and target.parent.parent.parent == task_dir)))
        _require(target.is_file() and (folder != original or path == target))
        files[path.name] = _digest(target)
    return files


async def connect(drawing, fingerprint, task_id, *, progress=None):
    verify_pdf(drawing, fingerprint)
    out, replay, work = _paths()
    source, inputs = _inputs(out, replay, fingerprint)
    _check_truth(out, fingerprint, drawing.page_count)
    stages = _manifest(out, fingerprint, out, work / str(task_id))
    issues = await _inspect(out, replay, fingerprint, progress)
    if progress:
        await progress("数量と確認事項を集計しています")
    work.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=work) as temp:
        pipeline_view.make_view(out, Path(temp), rerun_command.source_revision())
        summary = json.loads((Path(temp) / pipeline_view.NAME).read_bytes())
    _require(summary["原本の指紋"] == fingerprint, WRONG_FILE)
    if progress:
        await progress("集計と社内帳票を照合しています")
    reports = _reports(out, summary, issues)
    return {"pilot": {"drawing_id": str(drawing.id), "filename": drawing.filename, "sha256": fingerprint},
            "view_summary": summary, rerun.SOURCE_KEY: source,
            KEY: {"inputs": inputs, "stages": stages, "reports": reports}}


def _location(result, task_id):
    original, replay, work = _paths()
    task_dir = work / str(task_id)
    _require(task_dir.resolve() == task_dir)
    generation = result[KEY].get("generation")
    out = original
    if generation is not None:
        _require(re.fullmatch(r"run-[a-zA-Z0-9_-]+", generation))
        out = task_dir / generation / "results"
        _require(out.resolve() == out and out.is_dir())
    source = result[rerun.SOURCE_KEY]
    _require(source["通しの出力先"] == str(out) and source["再生元"] == str(replay))
    return original, replay, task_dir, out


def check_inputs(result, task_id):
    original, replay, task_dir, out = _location(result, task_id)
    source, inputs = _inputs(original, replay, result["pilot"]["sha256"])
    _require(inputs == result[KEY]["inputs"] and {**source, "通しの出力先": str(out)} == result[rerun.SOURCE_KEY])
    return original, task_dir, out


def original_answers(result, task_id):
    """回答保存時は再生記録を毎回走査せず、接続した元の回答だけを同じ場所・指紋で照合する。"""
    original, _, _, _ = _location(result, task_id)
    path = answer_loop.answers_path(original)
    source = result[rerun.SOURCE_KEY]
    inputs = result[KEY]["inputs"]
    if "今までの人の答え" not in source:
        _require(str(path) not in inputs and not path.exists())
        return {}
    _require(source["今までの人の答え"] == str(path))
    content = _file(path).read_bytes()
    _require(sha256(content).hexdigest() == inputs[str(path)])
    answers = json.loads(content)
    _require(isinstance(answers, dict) and all(isinstance(value, dict) for value in answers.values()))
    return answers


def availability(result):
    reports = result[KEY]["reports"]
    if (reports["revision"] != result["view_summary"]["版"]
            or rerun.state_of(result)["状態"] in (rerun.RUNNING, rerun.FAILED)):
        return {"取得可能": False, "理由": PENDING}
    return {"取得可能": True, "理由": reports["notice"]}


def open_report(result, task_id, suffix):
    _require(suffix in pipeline_s11.FORMATS.values() and availability(result)["取得可能"], PENDING)
    _, _, _, out = _location(result, task_id)
    path = _file(out / "S11-帳票" / f"S11-社内向け.{suffix}")
    stream = path.open("rb")
    try:
        _require(file_digest(stream, "sha256").hexdigest() == result[KEY]["reports"]["files"][suffix])
        stream.seek(0)
        return stream
    except BaseException:
        stream.close()
        raise


def execute(result, task_id, content):
    """再計算の成功と新しい帳票の検査がそろった場合だけ、呼出側が表示と保存先を一緒に切り替える。"""
    original, task_dir, previous = check_inputs(result, task_id)
    fingerprint = result["pilot"]["sha256"]
    _require(sha256(content).hexdigest() == fingerprint, WRONG_FILE)
    manifest = _manifest(previous, fingerprint, original, task_dir)
    _require(manifest == result[KEY]["stages"])
    task_dir.mkdir(mode=0o700, exist_ok=True)
    attempt = Path(tempfile.mkdtemp(prefix="run-", dir=task_dir))
    keep = False
    try:
        out = attempt / "results"
        out.mkdir(mode=0o700)
        # pipeline.save_json と s0.save_truth は同じ場所の一時ファイルを os.replace する。
        # 変更した段だけリンクから実体に置き換わる。帳票の出力先は毎回空から始める。
        for name in manifest:
            (out / name).symlink_to((previous / name).resolve(strict=True))
        source = {**result[rerun.SOURCE_KEY], "通しの出力先": str(out)}
        outcome = rerun.execute(result["view_summary"], rerun.answers_from_entries(result.get("view_answers")),
                                source, content, fingerprint)
        if outcome["状態"] != rerun.DONE:
            if not outcome.get("AI の答えが無い問い"):
                outcome["理由"] = "流し直しを確認できませんでした。前の集計と保存済みの回答を保っています。"
            return outcome
        reports = _reports(out, outcome["view_summary"], {})
        stages = _manifest(out, fingerprint, original, task_dir)
        outcome[KEY] = {**result[KEY], "stages": stages, "reports": reports, "generation": attempt.name}
        outcome[rerun.SOURCE_KEY] = source
        keep = True
        return outcome
    finally:
        if not keep:
            shutil.rmtree(attempt, ignore_errors=True)
