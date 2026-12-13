"""保存済みの受付から今ある段を順に呼ぶ。門と人の答えは段の処理に従う。"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache, partial
from pathlib import Path
from tempfile import NamedTemporaryFile

from pdf2image.exceptions import (
    PDFInfoNotInstalledError,
    PDFPageCountError,
    PDFPopplerTimeoutError,
    PDFSyntaxError,
)

from src.services.ai_spend import Usage, rate_for, rated_cost

from . import ai_roles, gates, pipeline_replay, q8_view, reading_diagnosis
from . import s0_intake as s0
from . import s1_page_roles as s1
from . import s2_foundation as s2
from . import s2_notes
from . import s3_stage as s3
from . import s4_stage as s4
from . import s5_stage as s5
from . import s6_stage as s6
from . import s7_observations, s7_sources, s7_stage as s7
from . import s8_stage as s8
from . import s9_stage as s9
from . import s10_inputs, s10_questions, s10_stage as s10
from . import s11_stage as s11
from .pipeline_ai import MockAnswers, PipelineAI, RecordedAnswers
from .question_payload import QUESTION_IDS
from .pipeline_stream import read_rows
from .stage_parts import StageParts

STAGES = ("S0", "S1", "S2", "S3", "S4", "S5", "S6", "S7", "S8", "S9", "S10", "S11")
MODEL = "claude-sonnet-5-5"
OUTPUT_TOKENS = 1024
IMAGE_PIXELS_PER_TOKEN = 750


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path, value):
    """前の段の結果を残したまま、ファイル単位で結果を入れ替える。"""
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(value, stream, ensure_ascii=False, default=str)
            stream.write("\n")
            stream.flush()
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def read_records(path):
    with path.open(encoding="utf-8") as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _readable(truth):
    return [p["page"] for p in truth["pages"] if not p.get("unread") and not p.get("error")]


def _raw_pages(truth, content, pages=None):
    readable = _readable(truth) if pages is None else pages
    raw = s0.extract_pages(content, readable, s0.default_word_reader(content, len(truth["pages"])))
    for page in truth["pages"]:
        if page["page"] in raw and page.get("image_parts"):
            s0.hold_image_words(raw[page["page"]])
    return raw


def _intake(truth, content, intake, reviewer, answers, received=None):
    if received is None:
        records = read_records(intake.parent / "records.jsonl")
        questions = read_json(intake.parent / "questions.json")
    else:
        records, questions = received["records"], received["questions"]
    tag = truth["source_sha256"][:12]
    if received is not None:
        reviewer = None  # 原図からの受付で済んだ審査を保存した答えから数え直す。
    gate = s0.exit_gate(
        truth["pages"],
        questions,
        reviewer=reviewer,
        tag=tag,
        review=truth.get("審査") if received is not None else None,
    )
    old_review_questions = {
        p["問いの番号"] for p in (truth.get("審査") or {}).get("指摘", ()) if p.get("問いの番号")
    }
    if previous_failure := (truth.get("審査") or {}).get("失敗の問いの番号"):
        old_review_questions.add(previous_failure)
    review_questions = {q["番号"]: q for q in gate.pop("審査の問い")}
    if received is not None:
        review_questions.update(
            (q["番号"], q) for q in questions if q["番号"] in old_review_questions
        )
    for old in questions:
        if old["番号"] in review_questions and old.get("状態") in ("閉じた", "直す待ち"):
            review_questions[old["番号"]].update(
                {"状態": old["状態"], "答え": old.get("答え")},
            )
    questions = [
        q for q in questions if q["番号"] not in old_review_questions | review_questions.keys()
    ]
    questions.extend(review_questions.values())
    fresh_records = {r["番号"]: r for r in gate.pop("審査の記録")}
    truth.update({"gate": gate, "審査": gate["審査"]})
    gate = s0.exit_gate(truth["pages"], questions, review=truth["審査"])
    gate_no = f"Q-S0-{tag}-gate"
    questions = [q for q in questions if q["番号"] != gate_no]
    management = gates.management_question(gate_no, "S0", "受付の出口", gate)
    if management:
        questions.append(management)
    gate_record = next((r for r in records if r["番号"] == f"S0-{tag}-gate"), None)
    if gate_record:
        gate_record.update(
            {
                "値": gate,
                "理由": gate["理由"],
                "状態": {"進める": "確定", "仮で進める": "仮"}.get(gate["門"], "不明"),
                "確かめ": "通らない" if gate["門"] == gates.STOP else "通った",
                "問いの番号": management["番号"] if management else None,
            }
        )
    result = {
        "records": [r for r in records if r["番号"] not in fresh_records]
        + list(fresh_records.values()),
        "questions": questions,
        "gate": gate,
        "truth": truth,
    }
    raw = None
    for q in list(questions):
        item = answers.get(q["番号"])
        if item is None or q.get("状態") != "開いている":
            continue
        who = item.get("答えた人", "人")
        try:
            if q["種類"] in ("審査", "門"):
                s0.answer_review(result, q["番号"], item.get("選んだ"), item.get("理由"), who)
            elif q.get("打ち込む型") == s0.TEXT_INPUT:
                s0.answer_text(result, q["番号"], item.get("文字") or "")
            elif q["種類"] == "縮尺" and item.get("選んだ") == "縮尺の要らない図":
                s0.answer_no_scale(result, q["番号"], item.get("文字") or "", who)
            elif q["種類"] == "縮尺":
                number = item.get("分母")
                if type(number) is not int:
                    raise ValueError("縮尺の分母を整数で打ち込んでください")
                if raw is None:
                    raw = _raw_pages(truth, content)
                targets = set(q.get("図") or [q["番号"][2:-6]])
                page = next(
                    (
                        p["page"]
                        for p in truth["pages"]
                        if any(f["number"] in targets for f in p.get("figures", ()))
                    ),
                    None,
                )
                s0.answer_scale(result, q["番号"], number, raw.get(page))
            elif q.get("打ち込む型") == s0.REPLACE_INPUT and item.get("選んだ") == "手拾いにする":
                s0.answer_hand_pick(result, q["番号"])
            else:
                q["受けなかった答え"] = "受付の保存記録から適用できる答えの入口がありません"
        except (KeyError, TypeError, ValueError) as error:
            q["受けなかった答え"] = str(error)
    result["gate"] = s0.exit_gate(truth["pages"], result["questions"], review=truth["審査"])
    truth["gate"] = result["gate"]
    if gate_record:
        gate_record.update(
            {
                "値": result["gate"],
                "理由": result["gate"]["理由"],
                "状態": {gates.GO: "確定", gates.PROVISIONAL: "仮"}.get(
                    result["gate"]["門"], "不明"
                ),
                "確かめ": "通らない" if result["gate"]["門"] == gates.STOP else "通った",
            }
        )
    return result


def _shift_intake_pages(value, offset):
    """別ファイルの識別子を保ち、通しで開く頁番号だけを後ろへ移す。"""
    if isinstance(value, list):
        return [_shift_intake_pages(item, offset) for item in value]
    if not isinstance(value, dict):
        return value
    return {
        key: item + offset if key in ("page", "頁", "頁番号") and type(item) is int
        else f"p{int(item[1:]) + offset}" if key == "頁" and isinstance(item, str)
        and item.startswith("p") and item[1:].isdecimal()
        else _shift_intake_pages(item, offset)
        for key, item in value.items()
    }


def _replacement_intake(result, pdf, content, answers, ai, out):
    from pypdf import PdfWriter

    for q in list(result["questions"]):
        supplied = answers.get(q["番号"], {})
        filename = supplied.get("差し替え") if isinstance(supplied, dict) else None
        if not filename or q.get("打ち込む型") != s0.REPLACE_INPUT or q["状態"] != "開いている":
            continue
        candidate = Path(filename)
        try:
            new_content = candidate.read_bytes()
            if s0.input_kind(candidate.name, new_content) != "pdf":
                raise ValueError("差し替えには線と文字を取り出せる PDF が必要です")
            # 採用を決める前に、差し替えの図を独立に受付へ通す。
            entry = s0.ledger_entry(candidate.name, new_content)
            if entry["broken"]:
                raise ValueError("差し替えの PDF から頁を取り出せません")
            current = result["truth"]
            fingerprints = {hashlib.sha256(content).hexdigest(), (q.get("差し替える物") or {}).get("sha256")}
            if current:
                fingerprints.update(page.get("原図の指紋") for page in current["pages"])
            if entry["sha256"] in fingerprints:
                raise ValueError("同じ指紋の図面がすでに受付にあります")
            offset = len(result["truth"]["pages"]) if result["truth"] else 0
            sources = [(pdf.name, content)]
            dimensions = input_sizes(candidate.name, new_content)
            with PipelineAI(ai.capture.send, page_renderer(new_content, dimensions), dimensions,
                            receipts=ai.receipts.values(), ledger=ai.ledger, source=entry["sha256"]) as alternate:
                port = alternate.for_stage("S0")
                replacement = s0.run_inputs(
                    [(candidate.name, new_content)], reviewer=port, text_reader=port,
                )["items"][0]
            ai.receipts.update(alternate.receipts)
            ai.pending.update(alternate.pending)
            new = replacement["result"]["truth"]
            if not new or not _readable(new):
                raise ValueError("差し替えから読める線の頁を確かめられません")
            prior_truth = result["truth"]
            working = {**result, "questions": [dict(row) for row in result["questions"]],
                       "records": list(result["records"]),
                       "truth": {**prior_truth, "pages": [dict(p) for p in prior_truth["pages"]]} if prior_truth else None}
            accepted = s0.answer_replacement(sources, working, q["番号"], (candidate.name, new_content))
            answer = accepted["answer"]
            answer["答えた人"] = supplied.get("答えた人") or "人"
            if answer["頁"] is None:
                content = new_content
                working["truth"] = new
                working["records"] += replacement["records"]
                working["questions"] += replacement["questions"]
            else:
                writer = PdfWriter()
                writer.append(io.BytesIO(content))
                writer.append(io.BytesIO(new_content))
                with io.BytesIO() as combined:
                    writer.write(combined)
                    content = combined.getvalue()
                shifted = _shift_intake_pages(new["pages"], offset)
                for page, source in zip(shifted, new["pages"]):
                    page["原図の頁"] = source["page"]
                    page["原図の指紋"] = new["source_sha256"]
                working["truth"]["pages"].extend(shifted)
                working["truth"]["source_sha256"] = hashlib.sha256(content).hexdigest()
                working["records"] += _shift_intake_pages(replacement["records"], offset)
                working["questions"] += _shift_intake_pages(replacement["questions"], offset)
            for page in working["truth"]["pages"]:
                page.setdefault("原図の頁", page["page"])
                page.setdefault("原図の指紋", answer["sha256"] if answer["頁"] is not None else new["source_sha256"])
            refs = [f"S0-file-{value[:12]}" for value in (answer["sha256"], answer["差し替えの sha256"])]
            if answer["頁"] is not None:
                refs.append(f"S0-{answer['sha256'][:12]}-p{answer['頁']}-kind")
            proof = s0.answer_record(f"{q['番号']}-replacement", q["対象"], answer, refs)
            proof["値"].update({"原本の指紋": answer["sha256"], "差し替えの指紋": answer["差し替えの sha256"],
                                "頁": answer["頁"], "追加した頁": list(range(offset + 1, offset + len(new["pages"]) + 1))})
            working["records"].append(s0.complete_record(proof)[0])
            # ファイルを置き換えた場合は、旧ファイルの門を現行の問いから外す。
            if answer["頁"] is None:
                old_gates = {item["番号"] for item in working["questions"] if item["種類"] == "門"
                             and answer["sha256"][:12] in item["番号"]}
                working["questions"] = [item for item in working["questions"] if item["番号"] not in old_gates]
            working["gate"] = s0.exit_gate(working["truth"]["pages"], working["questions"],
                                            review=working["truth"].get("審査"))
            working["truth"]["gate"] = working["gate"]
            gate_record = next((r for r in reversed(working["records"]) if r["番号"].endswith("-gate")), None)
            if gate_record:
                gate_record.update({
                    "値": working["gate"], "理由": working["gate"]["理由"],
                    "状態": {gates.GO: "確定", gates.PROVISIONAL: "仮"}.get(working["gate"]["門"], "不明"),
                    "確かめ": "通らない" if working["gate"]["門"] == gates.STOP else "通った",
                    "頼った値": list(dict.fromkeys([*gate_record["頼った値"], proof["番号"]])),
                })
            result = working
        except (OSError, ValueError) as exc:
            q["受けなかった答え"] = str(exc)
    if result.get("truth") and (effective_sha := hashlib.sha256(content).hexdigest()) != hashlib.sha256(pdf.read_bytes()).hexdigest():
        snapshot = out / f"S0-input-{effective_sha}.pdf"
        if not snapshot.exists():
            with NamedTemporaryFile(dir=out, delete=False) as stream:
                temporary = Path(stream.name)
                try:
                    stream.write(content)
                    stream.flush()
                    os.replace(temporary, snapshot)
                finally:
                    temporary.unlink(missing_ok=True)
        result["受付した資料"] = snapshot.name
    return result


def _link_stage_receipts(receipts, records, questions):
    """段の参照から実際に残った記録を引く。未採用と候補を区別する。"""
    by_human = {q["番号"]: q for q in questions}
    by_human.update({item["番号"]: item for q in questions for item in q.get("項目", ())})
    for record in records:
        number = record.get("項目の問いの番号") or record.get("問いの番号")
        linked = by_human.get(number, {})
        numbers = [number, linked.get("前の問い"), record.get("依頼の番号")]
        ai_question = record.get("AI の問い")
        if isinstance(ai_question, dict):
            numbers.append(ai_question.get("番号"))
        elif isinstance(ai_question, list):
            numbers.extend(n for n in ai_question if isinstance(n, str))
        if record.get("手") == "0-3" and record["番号"].endswith("-text"):
            numbers.append(f"AQ-{record['番号']}")
        numbers.extend(r.get("番号") for r in record.get("AI の試行", ()) if isinstance(r, dict))
        number = record["番号"]
        if record.get("AI の試行") and number.endswith(("-2-11", "-2-11b", "-2-11c")):
            kind = "Q15" if number.endswith("-2-11") else "Q13"
            source = number.rsplit("-2-11", 1)[0]
            numbers.extend([f"{kind}-{source}", f"Q11-{source}"])
        for key in set(numbers).intersection(receipts):
            receipt = receipts[key]
            result = {
                "番号": number,
                "状態": record["状態"],
                "確かめ": record.get("確かめ"),
                "出どころ": record.get("出どころ"),
                "頼った値": record.get("頼った値", []),
                "問い": record.get("問いの番号"),
            }
            if record.get("対象") == q8_view.EXCLUDED_TARGET:
                result["支えの候補外"] = True
            receipt["採用した段の記録"].append(result)


def _measure(stage, gate, receipts, questions, model, output_tokens):
    asked, sent, held, received, inserted, adopted = (Counter() for _ in range(6))
    costs = dict.fromkeys(QUESTION_IDS, Decimal(0))
    rate = rate_for(model)
    for row in receipts.values():
        qid = row["指示文"]["型"]
        asked[qid] += 1
        linked = row["採用した段の記録"]
        if row["AI の問い"].get("答え") is not None:
            received[qid] += 1
            if linked:
                inserted[qid] += 1
            if any(
                r["状態"] in ("確定", "仮")
                and r["確かめ"] == "通った"
                and r["出どころ"] == f"AI:{qid}"
                and not r.get("支えの候補外")
                for r in linked
            ):
                adopted[qid] += 1
        for attempt in row["試行"]:
            kind = attempt["型"]
            if attempt.get("呼ばなかった"):
                held[kind] += 1
                continue
            sent[kind] += 1
            width, height = attempt.get("画像の画素") or (0, 0)
            pixels = (width * height + IMAGE_PIXELS_PER_TOKEN - 1) // IMAGE_PIXELS_PER_TOKEN
            # 文字をバイト数で多めに見積もり、出力は設定上限で数える。
            costs[kind] += rated_cost(Usage(attempt["文字バイト"] + pixels, output_tokens), rate)
    ratio = gate.get("決まった割合", gate.get("割合"))
    if stage == "S2":
        total = sum(value[1] for value in gate["測定"].values())
        decided = round(ratio * total)
    elif stage in {"S3", "S4", "S5"}:
        metric = {"S3": s3._EXIT, "S4": s4.EXIT, "S5": s5.EXIT}[stage]
        decided, total = gate[metric]
    elif stage == "S6" and "決まった" not in gate:
        decided, total = (sum(gate[name][index] for name in s6.METRICS) for index in (0, 1))
    else:
        decided, total = gate["決まった"], gate["全部"]
    states = {q["番号"]: q.get("状態", "開いている") for q in questions}
    return {
        "段": stage,
        "門": gate["門"],
        "決まった": decided,
        "全部": total,
        "割合": ratio,
        "後で詰める": gate.get("後で詰める", []),
        "手拾い": gate.get("手拾い", 0),
        "人への問い": sum(state == "開いている" for state in states.values()),
        "直す待ち": sum(state == "直す待ち" for state in states.values()),
        "AI判定の内訳": reading_diagnosis.counts(receipts.values()),
        "内訳": {
            qid: {
                "依頼": asked[qid],
                "試行": sent[qid],
                "送信できない": held[qid],
                "形が通った答え": received[qid],
                "段の記録に入った答え": inserted[qid],
                "段が照合して採用": adopted[qid],
                "上限寄りの費用見込み": str(costs[qid]),
            }
            for qid in sorted(QUESTION_IDS, key=lambda q: int(q[1:]))
        },
        "見込みの条件": {
            "モデル": model,
            "単価表の版": rate.version,
            "最大出力トークン": output_tokens,
        },
    }


def review_context(result):
    return result.get("審査に渡した表") or {
        "門の数": {k: v for k, v in result["gate"].items() if type(v) in (int, float, bool)},
        "検算": [],
    }


def _cause_versions(before, numbers):
    pending, found = list(numbers), {}
    if not pending:
        return found
    index = {row["番号"]: (name, row) for name, result in before.items() for row in read_rows(result, "records", indexed=True)}
    while pending:
        number = pending.pop()
        if number in found or number not in index:
            continue
        name, row = index[number]
        value = [row["状態"], row.get("値"), row.get("根拠の位置"), row.get("頼った値")]
        fingerprint = hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        found[number] = {"段": name, "指紋": fingerprint}
        pending.extend(row.get("頼った値", ()))
    return found


def _saved_cause_repairs(before, gate, answers):
    old = (gate or {}).get("原因の根拠の版", {})
    question = (gate or {}).get("管理の問い") or {}
    answer = answers.get(question.get("番号")) or {}
    if not isinstance(answer, dict) or answer.get("選んだ") != "直す":
        return None
    requested = answer.get("直した記録")
    if requested is None:
        return None
    if not isinstance(requested, list) or not requested or any(not isinstance(n, str) or n not in old for n in requested):
        return {}
    actual = _cause_versions(before, requested)
    if any(n not in actual or actual[n] == old[n] for n in requested):
        return {}
    revisions = {}
    versions = stage_versions({name: before[name] for name in {actual[n]["段"] for n in requested}})
    for number in dict.fromkeys(requested):
        name = actual[number]["段"]
        revisions.setdefault(name, {"門": before[name]["gate"]["門"], "版": versions[name],
                                    "修正した記録": []})["修正した記録"].append(number)
    return revisions


def _remember_gate_causes(result, before):
    gate = result["gate"]
    if gate["門"] == gates.STOP:
        refs = [*gate.get("原因の記録", ()), *gate.get("原因の根拠", ())]
        gate["原因の根拠の版"] = _cause_versions(before, refs)
        if question := gate.get("管理の問い"):
            question["受ける形"] = {**question["受ける形"], "直した記録": "上流で直した原因の記録番号の一覧"}
    return result


def _saved_matching_reread(out, previous_matching, fingerprint):
    """同じ原図と同じ突き合わせの版から返った検算だけを受け直す。"""
    path = out / "S9.json"
    if not previous_matching or previous_matching.get("原本の指紋") != fingerprint or not path.is_file():
        return None
    saved = read_json(path)
    if (saved.get("原本の指紋") != fingerprint
            or saved.get("上流の版", {}).get("S8") != stage_versions({"S8": previous_matching})["S8"]):
        return None
    return {"records": [row for row in saved["records"] if row.get("手") == "9-3"],
            "差し替えた記録": saved.get("差し替えた記録", ()), "questions": saved.get("questions", ())}


def _saved_stage_execution(stage, before, previous, answers, *, truth, content, pdf, intake, out, ai):
    """元の段を再実行する時は、保存された答えに限って人工知能の受領票を再生する。"""
    receipts = [r for r in previous.get("質問の記録", ()) if "記録" in r]
    source = truth["source_sha256"] if truth else hashlib.sha256(content).hexdigest()
    with PipelineAI(RecordedAnswers(receipts), ai.render, ai.sizes, receipts=receipts, source=source) as port:
        cache = out / f"{stage}-parts.json"
        if stage in ("S2", "S3", "S4", "S5", "S6", "S7"):
            port.stage_parts = StageParts(
                (r for result in before.values() for r in result["records"]), source, stage,
                previous.get("答える相手"), read_json(cache) if cache.exists() else {}, answers,
            )
        return _execute(
            stage, truth, content, pdf, intake, before, port, answers, None, out,
            symbol_settings=previous.get("符号の探索設定"), height_settings=previous.get("高さの設定"),
            shape_settings=previous.get("形の設定"), previous_result=previous,
            report_lines=previous.get("帳票の掲載行", ()), allow_management_remeasure=False, use_saved_parts=True,
        )


def _report_corrections(before, previous, answers, run):
    """個別の審査回答から元の入力を検証し、その依存先を帳票へ渡す。"""
    requests = [
        (question, reply) for question in s10._items(previous.get("questions", ()))
        if question.get("指摘") and isinstance(reply := answers.get(question["番号"]), dict)
        and reply.get("選んだ") == "直す" and reply.get("理由")
        and isinstance(reply.get("訂正した答え"), dict) and isinstance(reply.get("元の問いの番号"), str)
    ]
    if not requests:
        return before, {}
    earlier = {name: saved for name, saved in before.items() if name != "S10"}
    handoff = before["S10"]
    removed = set(handoff.get("除いた記録", ()))
    selected = {r["番号"]: r for r in handoff.get("値の記録", ())}
    book = {**{r["番号"]: r for part in earlier.values() for r in part["records"]}, **selected}
    originals = s10._normalize_questions(earlier, (), book, Counter())
    additions = deepcopy(handoff.get("追加の引き渡し", {}))
    repaired = {}
    remaining = list(s10._items(handoff.get("questions", ())))
    for review_question, reply in requests:
        origin = originals.get(reply["元の問いの番号"])
        if origin is None:
            continue
        roots = set(origin["対象の記録"])
        allowed = list(review_question.get("比較の根拠", ()))
        related = set()
        while allowed:
            number = allowed.pop()
            if number in related:
                continue
            related.add(number)
            allowed.extend(book.get(number, {}).get("頼った値", ()))
        if not roots or not roots <= related or roots & removed:
            continue
        correction = reply["訂正した答え"]
        try:
            s10_inputs.validate_answer(origin, correction)
        except ValueError:
            continue
        scope = pipeline_replay.dependent_ids(book, roots)
        plan = {"値": {"差し替える記録": sorted(roots), "流し直す順": sorted(scope - roots)}}
        refreshed = pipeline_replay.apply_question(
            earlier, plan, origin, correction, book, run, s10_inputs.native_answer, s10._figures,
        )
        if not refreshed:
            continue
        entries = {row["番号"]: row for row in refreshed["records"]}
        if not roots <= entries.keys() or not all(
            entries[n]["状態"] == "確定" and entries[n]["確かめ"] == "通った" for n in roots
        ) or any(q["番号"] == origin["番号"] for q in refreshed["questions"]):
            continue
        changed = {n for n, row in entries.items() if row["値"] != book.get(n, {}).get("値")}
        if not (changed & roots):
            continue
        selected.update(entries)
        book.update(entries)
        removed.update(refreshed["除いた記録"])
        for name, fields in refreshed["追加の引き渡し"].items():
            for key, numbers in fields.items():
                current = additions.setdefault(name, {}).get(key, ())
                additions[name][key] = list(dict.fromkeys([*current, *numbers]))
        remaining = [q for q in remaining if q["番号"] != origin["番号"]] + refreshed["questions"]
        repaired[review_question["番号"]] = {
            "段": origin["段"], "手": origin.get("手"), "修正した記録": sorted(changed),
            "元の問いの番号": origin["番号"],
        }
    if not repaired:
        return before, {}
    updated = {**handoff, "値の記録": [row for n, row in selected.items() if n not in removed],
               "除いた記録": sorted(removed), "追加の引き渡し": additions, "questions": remaining}
    stages = {**before, "S10": updated}
    stages["S9"] = {**before["S9"], "records": [
        selected.get(row["番号"], row) for row in before["S9"]["records"] if row["番号"] not in removed
    ]}
    return stages, repaired


def _reapply_height_reference(shelf, source, before, run):
    """参考の原記録を第7段の入力に戻し、元の高さの計算で採れた根拠だけを返す。"""
    step = source.get("手")
    if step not in ("7-1", "7-2", "7-3", "7-4"):
        return None
    history = {name: before[name] for name in STAGES[:7]}
    shapes = history["S6"]
    incoming = shapes.get("棚", history["S5"].get("棚", ()))
    number = shelf["番号"]
    # 梁の括弧と、断面が必要な梁の両方を、7-1 の同じ照合口で扱う。
    target = "7-1" if step == "7-2" else step
    pending = {**shelf, "仮置き": {**shelf["仮置き"], "使う段の手": target,
                                   "後の読み": None, "使用先の記録": []}}
    history["S6"] = {**shapes, "棚": [*(r for r in incoming if r["番号"] != number), pending]}
    previous = before["S7"]
    result = run("S7", history, previous, previous.get("人の答え", {}))
    if result is None:
        return None
    fresh = {r["番号"]: r for r in result["records"]}
    member = fresh.get(source["番号"])
    if not member or member.get("手") != step or member["状態"] != "確定" or member["確かめ"] != "通った":
        return None
    returned = next((r for r in result["棚"] if r["番号"] == number), None)
    disposition = (returned or {}).get("仮置き") or {}
    if (source["番号"] not in disposition.get("使用先の記録", ()) or number not in member["頼った値"]
            or not disposition.get("出どころが別か")):
        if number in member["頼った値"]:
            return None
        returned = s7_sources.compare_height_reference(pending, member)
        if returned is None:
            return None
        member = {**member, "頼った値": list(dict.fromkeys([*member["頼った値"], number]))}
    previous_rows = {r["番号"]: r for r in previous["records"]}
    affected = pipeline_replay.dependent_ids(previous_rows, [source["番号"]]) - {source["番号"]}
    if affected - fresh.keys():
        return None
    return {**returned, "再照合した部材": member, "再照合した依存": [fresh[n] for n in sorted(affected)]}


def _execute(stage, truth, content, pdf, intake, before, ai, answers, previous_gate, out, *,
             symbol_settings=None, previous_result=None, height_settings=None, shape_settings=None,
             allow_management_remeasure=True, report_lines=(), use_saved_parts=False, question_settings=None,
             restore_intake=None):
    parts = getattr(ai, "stage_parts", None) if allow_management_remeasure or use_saved_parts else None
    def run_saved(name, history, saved, submitted):
        return _saved_stage_execution(name, history, saved, submitted,
                                      truth=restore_intake() if restore_intake else truth,
                                      content=content, pdf=pdf, intake=intake, out=out, ai=ai)

    if stage == "S11":
        report_before, repairs = _report_corrections(before, previous_result or {}, answers, run_saved)
        def remeasure_reports(_first_stage, numbers):
            saved = _saved_cause_repairs(before, previous_gate, answers) or {}
            return {"保存済みの修正": {name: entry for name, entry in saved.items()
                                if set(entry["修正した記録"]).intersection(numbers)}}

        result = s11.run_saved_stages(
            report_before, ai, answers=answers, previous_gate=previous_gate, previous_result=previous_result,
            individual_repairs=repairs,
            remeasure=remeasure_reports if allow_management_remeasure else None, out=out / "S11-帳票",
        )
        return _remember_gate_causes(result, before)
    if stage == "S10":
        context = {name: s8.review_context(saved, name) for name, saved in before.items()}
        previous = previous_result or {}

        def replay_question(plan, question, response, book):
            return pipeline_replay.apply_question(
                before, plan, question, response, book, run_saved, s10_inputs.native_answer, s10._figures,
            )

        def repair_question(route, response):
            first = route["段"]
            if first not in before:
                return None
            saved = before[first]
            earlier = {name: before[name] for name in STAGES[:STAGES.index(first)]}
            targets = set(route["頼った値"])
            submitted = dict(saved.get("人の答え", {}))
            if response:
                number, correction = response.get("元の問いの番号"), response.get("訂正した答え")
                if not isinstance(correction, dict):
                    return None
                choices = s10._normalize_questions({first: saved}, (),
                    {r["番号"]: r for r in saved["records"]}, Counter())
                question = choices.get(number)
                if not question or not set(question["対象の記録"]) & targets:
                    return None
                try:
                    s10_inputs.validate_answer(question, correction)
                except ValueError:
                    return None
                submitted[number] = s10_inputs.native_answer(question, correction)
            result = run_saved(first, earlier, saved, submitted)
            if result is None:
                return None
            originals = {r["番号"]: r for part in before.values() for r in part["records"]}
            changes = {r["番号"]: r for r in result["records"] if r["番号"] in targets & originals.keys()
                       and r["状態"] == "確定" and r["確かめ"] == "通った"
                       and r["値"] != originals[r["番号"]]["値"]}
            if not changes:
                return None
            affected = pipeline_replay.dependent_ids(originals, changes) - changes.keys()

            def reexecute(name, history, previous, submitted):
                if name == first:
                    return result
                return run_saved(name, history, previous, submitted)

            refreshed = pipeline_replay.reread_dependents(before, changes, affected, reexecute)
            return {"records": [*changes.values(), *refreshed], "questions": result.get("questions", ())} if refreshed is not None else None

        notices = list(previous.get("通知の受け箱", ()))

        def queue_notice(notice):
            notices.append(notice)
            return True

        options = {"replay": replay_question, "repair": repair_question, "time_settings": s10_questions.notice_settings(),
                   "notify": queue_notice, "now": datetime.now(timezone.utc), "issue_unstamped": True,
                   **(question_settings or {})}
        result = s10.run_stage(
            *(before[name] for name in STAGES[2:10]),
            prior_stages={name: before[name] for name in STAGES[:2]},
            reviewer=s10.question_port(ai, previous_reviews=context), answers=answers,
            previous_gate=previous_gate, previous_result=previous, input_version=stage_versions(before),
            previous_reviews=context, **options,
        )
        return _remember_gate_causes({**result, "通知の受け箱": notices}, before)
    if stage == "S8":
        ask = s8.question_port(ai, previous_reviews={key: s8.review_context(value, key) for key, value in before.items()})

        def remeasure_matching(_first_stage, _cause_records):
            repaired = _saved_cause_repairs(before, previous_gate, answers)
            if repaired is not None:
                return {"保存済みの修正": repaired}
            return gates.outcome({"原因の記録を元の手で修正し、保存してください": 1}, {})

        def reapply_reference(shelf, source):
            if source.get("段") == "S7":
                return _reapply_height_reference(shelf, source, before, run_saved)
            handler = s2_notes.reapply_shelf if source.get("手") in ("2-11b", "2-11c") else s6.reapply_shelf
            adopted = handler(shelf, source)
            if adopted is None:
                return None
            original = source["番号"]
            stage_rows = {row["番号"]: row for result in before.values() for row in result["records"]}
            roots = {original}
            if handler is s2_notes.reapply_shelf:
                face = source["値"]["採用した面"]
                roots.update(row["番号"] for row in before["S6"].get("梁", ())
                             if s10._value(row).get("図") == face["図"]
                             and s10._value(row).get("符号") == face.get("部材の符号"))
            affected = pipeline_replay.dependent_ids(stage_rows, roots) - {original}
            revised = pipeline_replay.reread_dependents(
                before, {original: adopted["再照合した部材"]}, affected, run_saved,
            )
            return {**adopted, "再照合した依存": revised} if revised is not None else None

        result = s8.run_stage(
            *(before[key] for key in STAGES[2:8]), reviewer=ask, answers=answers,
            previous_gate=previous_gate, prior_records=[*before["S0"]["records"], *before["S1"]["records"]],
            remeasure=remeasure_matching if allow_management_remeasure else None,
            reapply_reference=reapply_reference,
            fingerprint=truth["source_sha256"],
            reread_result=_saved_matching_reread(out, previous_result, truth["source_sha256"]),
        )
        return _remember_gate_causes(result, before)
    if stage == "S9":
        ask = s9.question_port(ai)

        def remeasure_checks(_first_stage, _cause_records):
            repaired = _saved_cause_repairs(before, previous_gate, answers)
            if repaired is not None:
                return {"保存済みの修正": repaired}
            return gates.outcome({"原因の記録を元の手で修正し、保存してください": 1}, {})

        def replay_checks(changed, affected, *, revised_stages=None):
            history = before | (revised_stages or {})
            return pipeline_replay.reread_dependents(history, changed, affected, run_saved)

        def replay_floor(shape, number, submitted):
            saved = {**before["S6"], **shape}
            native_answers = {**saved.get("人の答え", {}), number: submitted}
            history = {stage: before[stage] for stage in STAGES[:6]}
            revised = _saved_stage_execution("S6", history, saved, native_answers, truth=truth,
                                            content=content, pdf=pdf, intake=intake, out=out, ai=ai)
            if any(q["番号"] == number and q.get("状態") == "閉じた"
                   for q in s8._question_items([revised])):
                return {**revised, "人の答え": native_answers}
            return None

        earlier = (before["S0"], before["S1"])
        result = s9.run_stage(
            *(before[name] for name in STAGES[2:9]),
            reader=ask.read, reviewer=ask, answers=answers, previous_gate=previous_gate,
            prior_records=[row for saved in earlier for row in saved["records"]],
            prior_receipts=(receipt for saved in earlier for receipt in read_rows(saved, "質問の記録")),
            previous_reviews={name: s8.review_context(saved, name) for name, saved in before.items()},
            remeasure=remeasure_checks if allow_management_remeasure else None, report_lines=report_lines,
            replay=replay_checks, replay_floor=replay_floor,
        )
        return _remember_gate_causes(result, before)
    port = ai.for_stage(stage, previous_reviews={k: review_context(v) for k, v in before.items()})
    if stage == "S0":
        if truth is not None:
            return _intake(truth, content, intake, port, answers)
        item = s0.run_inputs(
            [(pdf.name, content)], out_dirs=[out], reviewer=port, text_reader=port
        )["items"][0]
        document = item["result"]["truth"]
        if document is None:
            result = {
                "truth": None,
                "records": item["records"],
                "questions": item["questions"],
                "gate": {
                    **gates.outcome({"原図から読める頁が無い": 1}, {}),
                    "決まった": 0,
                    "全部": 0,
                    "割合": 0,
                },
            }
            for question in result["questions"]:
                submitted = answers.get(question["番号"], {})
                if question.get("打ち込む型") == s0.REPLACE_INPUT and submitted.get("選んだ") == "手拾いにする":
                    s0.answer_hand_pick(result, question["番号"])["答えた人"] = submitted.get("答えた人", "人")
            return result
        result = (
            _intake(document, content, None, None, answers, received=item)
            if answers
            else {
                "truth": document,
                "gate": document["gate"],
                "records": item["records"],
                "questions": item["questions"],
            }
        )
        if not answers:
            result["受付の写し"] = Path(item["result"]["saved"]["path"]).name
        return result
    if stage == "S1":
        return s1.run_pages(
            truth.get("source") or pdf.name,
            truth["source_sha256"],
            s0.default_word_reader(content, len(truth["pages"])),
            ai.sizes,
            s0_truth=truth,
            raw_pages=_raw_pages(truth, content)
            if any(a.get("指した") for a in answers.values())
            else None,
            skip_pages=[p for p in ai.sizes if p not in _readable(truth)],
            judge=port,
            reviewer=port,
            answers=answers,
            s0_numbers={page["page"]: s0.page_record_number(truth, page, "kind") for page in truth["pages"]},
        )
    raw = _raw_pages(truth, content)
    intake_result, roles = (before[key] for key in ("S0", "S1"))
    upstream = intake_result["records"] + roles["records"]
    shelves = [r for r in upstream if r.get("仮置き")]
    if stage == "S2":
        result = s2.run_foundation(
            truth,
            roles,
            upstream_records=upstream,
            shelves=shelves,
            raw_pages=raw,
            scale_questions=intake_result["questions"],
            reader=port,
            judge=port,
            reviewer=port,
            answers=answers,
            previous_gate=previous_gate, parts=parts,
        )
        result["高さ"] = result["高さ"]["棟"]
        result["標準図の寸法"] = result["注記"]["S3"]
        result["凡例の符号待ち"] = result["凡例"]["符号待ち"]
        result["図別の縮尺再検算"] = {
            number: {k: v for k, v in row.items() if k not in ("figure", "records")}
            for number, row in result["縮尺"].items()
        }
        return _handoff(
            result,
            "帳票の段別測定",
            "注記の原文",
            "頁の図",
            "図の土台",
            "範囲",
            "部材の工区",
            "高さ",
            "標準図の寸法",
            "支えの凡例",
            "凡例の符号待ち",
            "図の役目",
            "図別の縮尺再検算",
            "リストの注記の辞書",
            "注記",
        )
    foundation = before["S2"]
    if stage == "S3":
        previous = previous_result or {}
        accepted = {r["番号"] for r in previous.get("records", ()) if r["状態"] == "確定"}
        learned = [entry for entry in previous.get("意味の辞書", ())
                   if entry.get("状態") == "確定" and entry.get("適用図")
                   and entry.get("根拠の記録") in accepted
                   and (question := entry.get("問いの番号")) in answers
                   and answers[question] == previous.get("人の答え", {}).get(question)]
        shelves.extend(r for r in foundation["records"] if r.get("段") == "S2" and r.get("仮置き"))
        result = s3.run_stage(
            truth,
            roles,
            foundation,
            raw,
            shelves=shelves,
            reader=port,
            judge=port,
            reviewer=port,
            answers=answers,
            previous_gate=previous_gate,
            meanings=[*foundation.get("リストの注記の辞書", ()), *learned],
            legend_judge=ai.for_stage("S2"), parts=parts,
        )
        return _handoff(result, "断面", "既定の部材", "照合", "帳票の段別測定", "棚", "意味の辞書",
                        "凡例の再照合", "表の境界からの追跡")
    lists = before["S3"]
    upstream = list(
        {r["番号"]: r for r in (*upstream, *foundation["records"], *lists["records"])}.values()
    )
    def crop_image(page, bounds):
        try:
            return base64.b64encode(
                ai_roles.q7_image(ai.render(page), ai.sizes[page], bounds, ())
            ).decode("ascii")
        except (KeyError, OSError, ValueError):
            return None

    def remeasure(first_stage, cause_records):
        repaired = _saved_cause_repairs(before, previous_gate, answers)
        if repaired is not None:
            return {"保存済みの修正": repaired}
        branches = dict(before)
        if first_stage not in STAGES or first_stage == "S0":
            return gates.outcome({"受付を測り直すには原図の差し替えが必要": len(cause_records)}, {})
        start = STAGES.index(first_stage)
        stop = STAGES.index(stage)
        revisions = {}
        for name in STAGES[start:stop]:
            prior = before[name]
            material = {key: branches[key] for key in STAGES[:STAGES.index(name)]}
            revised = _execute(name, truth, content, pdf, intake, material, ai,
                               prior.get("人の答え", {}), None, out,
                               symbol_settings=prior.get("符号の探索設定"),
                               shape_settings=prior.get("形の設定"), previous_result=prior,
                               allow_management_remeasure=False)
            branches[name] = {**prior, **revised}
            revisions[name] = {"門": revised["gate"]["門"], "版": stage_versions({name: revised})[name]}
            if revised["gate"]["門"] == gates.STOP:
                return {**revised["gate"], "再測定した段": revisions}
        filtered_answers = {number: answer for number, answer in answers.items() if number != f"Q-{stage}-gate"}
        current = _execute(stage, truth, content, pdf, intake, branches, ai, filtered_answers, None, out,
                           symbol_settings=symbol_settings, height_settings=height_settings,
                           shape_settings=shape_settings,
                           allow_management_remeasure=False)
        if stage == "S7":
            current["gate"]["再測定した段"] = revisions
            active = stage_versions({name: before[name] for name in revisions})
            if any(trace["版"] != active[name] for name, trace in revisions.items()):
                return {**gates.outcome({"原因段の再測定と保存済みの版が異なる": 1}, {}),
                        "再測定した段": revisions}
            return current
        return {**current["gate"], "再測定した段": revisions}

    remeasure_route = remeasure if allow_management_remeasure else None
    if stage == "S4":
        return s4.run_stage(
            truth,
            roles,
            foundation,
            lists,
            raw,
            shelves=lists["棚"],
            judge=port,
            reviewer=port,
            answers=answers,
            previous_gate=previous_gate,
            prior_records=upstream, parts=parts,
            crop_image=crop_image, **(symbol_settings or {}),
        )
    symbols = before["S4"]
    if stage == "S5":
        result = s5.run_stage(
            truth,
            roles,
            foundation,
            lists,
            symbols,
            raw,
            judge=port,
            reviewer=port,
            answers=answers,
            previous_gate=previous_gate,
            prior_records=upstream + symbols["records"], parts=parts, remeasure=remeasure_route,
        )
        return _remember_gate_causes(result, before)
    supports = before["S5"]

    if stage == "S7":
        shape, evidence = s7_observations.connect(truth, foundation, roles, before["S6"], raw)
        ask = s7.question_port(ai, floor_step_prompt=True)
        result = s7.run_stage(
            foundation, lists, supports, shape, symbol_result=symbols,
            reader=ask, reviewer=ask, answers=answers, previous_gate=previous_gate,
            prior_records=[*upstream, *symbols["records"], *evidence],
            remeasure=remeasure_route, previous_height_records=(previous_result or {}).get("records", ()),
            parts=parts,
            **(height_settings or {}),
        )
        result["records"] = list({row["番号"]: row for row in [*evidence, *result["records"]]}.values())
        return _remember_gate_causes(result, before)

    result = s6.run_stage(
        truth,
        roles,
        foundation,
        lists,
        symbols,
        supports,
        raw,
        reader=port,
        judge=port,
        reviewer=port,
        answers=answers, parts=parts,
        previous_gate=previous_gate,
        prior_records=upstream + symbols["records"] + supports["records"],
        meanings=lists["意味の辞書"],
        evidence={"窓の仮の高さの既定": (shape_settings or {}).get("窓の仮の高さの既定")},
        crop_image=crop_image, remeasure=remeasure_route,
        previous_records=(previous_result or {}).get("records", ()),
    )
    return _remember_gate_causes(result, before)


def _handoff(result, *keys):
    return {k: result[k] for k in ("gate", "records", "questions", *keys)}


def input_sizes(name, content):
    return {
        i: (page["width"] / s0.PT_MM, page["height"] / s0.PT_MM)
        for i, page in enumerate(s0.ledger_entry(name, content).get("paper_mm", []), 1)
    }


def page_renderer(content, sizes):
    @lru_cache(maxsize=4)
    def render(page):
        try:
            return ai_roles.render_pdf_page(content, sizes[page])(page)
        except (
            PDFInfoNotInstalledError,
            PDFPageCountError,
            PDFPopplerTimeoutError,
            PDFSyntaxError,
            IndexError,
        ) as error:
            raise ValueError(f"原図の切り出しを描けません（{type(error).__name__}）") from error

    render.region = partial(q8_view.render_region, content)
    return render


def stage_receipts(ai, result):
    receipts = ai.receipts
    for row in receipts.values():
        row["採用した段の記録"] = []
    _link_stage_receipts(receipts, result["records"], result["questions"])
    return {key: row for key, row in receipts.items() if key in ai.pending or row["採用した段の記録"]}


def review_summary(receipts):
    review = {}
    for receipt in receipts.values():
        if receipt["指示文"]["型"] != "Q12":
            continue
        shown = receipt["資料"]["shown"]
        for key in ("表", "検算"):
            if key in shown:
                review.setdefault(key, []).extend(shown[key])
        if "門の数" in shown:
            review.setdefault("門の数", {}).update(shown["門の数"])
    if "Q12-S7-gate" in receipts:
        # 区分別の審査は累積。別の内容は残し、同じ行は次段へ一度だけ渡す。
        for key in ("表", "検算"):
            unique = {json.dumps(row, sort_keys=True, ensure_ascii=False): row for row in review.get(key, ())}
            review[key] = list(unique.values())
        review["区分の審査を含む"] = True
    return review


def replace_intake_inputs(sources, intake_result, submitted):
    """I5 から返った一式を原本ごとの入力へ戻し、差し替えの記録を残す。"""
    inputs = [(path.name, path.read_bytes()) for _, path in sources]
    paths = list(sources)
    answers, history = [], []
    for (label, _original), item in zip(sources, intake_result["items"]):
        result = {
            **(item["result"] or {}),
            "questions": item["questions"],
            "records": item["records"],
        }
        for number, response in submitted.get(label, {}).items():
            if not response.get("差し替え"):
                continue
            replacement = Path(response["差し替え"])
            try:
                content = replacement.read_bytes()
                if s0.input_kind(replacement.name, content) != "pdf":
                    raise ValueError("差し替えるファイルは PDF を指定してください")
                record = s0.answer_replacement(inputs, result, number, (replacement.name, content))
            except (OSError, ValueError) as error:
                for q in item["questions"]:
                    if q["番号"] == number:
                        q["受けなかった答え"] = str(error)
                continue
            answer = record["answer"]
            inputs = record["inputs"]
            answers.append(answer)
            q = next(q for q in item["questions"] if q["番号"] == number)
            page_replacement = answer["頁"] is not None
            if page_replacement:
                paths.append(
                    (f"{label}-replacement-{answer['差し替えの sha256'][:12]}", replacement)
                )
            else:
                paths = [(tag, replacement if tag == label else path) for tag, path in paths]
            history.append(
                (
                    label,
                    q,
                    s0.answer_record(
                        f"S0-{answer['sha256'][:12]}-replacement-{number}",
                        q["対象"],
                        answer,
                        [f"S0-file-{answer['差し替えの sha256'][:12]}"],
                    ),
                )
            )
    return paths, answers, history


def review_files(**sources):
    """個別の実行コマンドが保存した前段の表を引く。"""
    result = {}
    for stage, directory in sources.items():
        if directory:
            path = directory / "ai_review.json"
            if path.is_file():
                result[stage] = read_json(path)
    return result


def stage_provider(mock=None, replay=None, *, source_sha=None):
    if replay:
        saved = read_json(replay)
        if not isinstance(saved, dict) or saved.get("原本の指紋") != source_sha:
            raise ValueError("再生に使う応答と原図の指紋が一致しません")
        return RecordedAnswers(saved["質問の記録"])
    return MockAnswers(mock) if mock else None


def save_stage_receipts(out, stage, ai, result, source_sha):
    receipts = stage_receipts(ai, result)
    save_json(
        out / "ai_calls.json",
        {
            "原本の指紋": source_sha,
            "質問の記録": list(receipts.values()),
        },
    )
    save_json(out / "ai_review.json", review_summary(receipts))
    save_json(
        out / "ai_measurement.json",
        _measure(stage, result["gate"], receipts, result["questions"], MODEL, OUTPUT_TOKENS),
    )


def _keep_answer_history(result, old, receipts, submitted):
    """訂正で再照会が不要になっても、以前の答えと差し替え元を残す。"""
    historical = {row["記録"]["番号"]: row for row in old.get("前の質問の記録", ())}
    for row in old.get("質問の記録", ()):
        number = row["記録"]["番号"]
        if number not in receipts:
            historical[number] = row
    if historical:
        result["前の質問の記録"] = list(historical.values())
    previous = {row["番号"]: row for row in old.get("records", ())}
    for row in result["records"]:
        before = previous.get(row["番号"])
        if not before:
            continue
        history, old_history = row.get("差し替え"), before.get("差し替え")
        if (
            isinstance(history, dict)
            and isinstance(old_history, dict)
            and {k: v for k, v in history.items() if k != "時刻"}
            == {k: v for k, v in old_history.items() if k != "時刻"}
            and {k: v for k, v in row.items() if k != "差し替え"}
            == {k: v for k, v in before.items() if k != "差し替え"}
        ):
            row["差し替え"] = old_history
        answer_number = row.get("項目の問いの番号") or row.get("問いの番号")
        if row["出どころ"] != "人" or answer_number not in submitted:
            continue
        if before.get("値") == row.get("値") and before.get("状態") == row.get("状態"):
            if before.get("差し替え"):
                row["差し替え"] = before["差し替え"]
        elif not row.get("差し替え"):
            row["差し替え"] = {
                "前の値": before.get("値"),
                "前の状態": before.get("状態"),
                "時刻": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }


def stage_versions(before):
    # 結果に使う記録と問いだけを比べる。費用・送信元の情報は流し直しに関係しない。
    versions = {}
    for stage, result in before.items():
        data = [result["records"], result["questions"]]
        if replacements := result.get("差し替えた記録"):
            data.append(replacements)
        versions[stage] = hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    return versions


def _saved_human_answers(questions, submitted):
    return {
        q["番号"]: ({**submitted[q["番号"]], **q["答えの範囲"]}
                  if q.get("答えの範囲") else submitted[q["番号"]])
        for group in questions for q in group.get("項目", (group,))
        if q["番号"] in submitted and (q.get("状態") in ("閉じた", "直す待ち") or q.get("競合した答え"))
    }


def _intake_file_answers(questions, submitted):
    answers = {}
    for question in questions:
        number = question["番号"]
        if (question.get("打ち込む型") != s0.REPLACE_INPUT or question["状態"] != "開いている"
                or not isinstance(answer := submitted.get(number), dict)):
            continue
        try:
            s10_inputs.validate_answer({**question, "入力の型": s0.REPLACE_INPUT}, answer)
        except ValueError:
            continue
        answers[number] = {**answer, "差し替え": answer.get("差し替え") or answer.get("ファイル")}
    return answers


def _intake_receipts(result, intake):
    closed = [q for q in read_rows(intake, "questions") if q["状態"] == "閉じた" and isinstance(q.get("答え"), dict)]
    evidence = {row["番号"]: row for row in read_rows(intake, "records")} if closed else {}
    for q in closed:
        number = q["番号"]
        proof = evidence.get(f"{number}-replacement") or next(
            (row for row in evidence.values()
             if row.get("問いの番号") == number and row["状態"] == "手拾い"), None,
        )
        if not proof:
            continue
        answer = {**(proof["値"] if isinstance(proof["値"], dict) else {}), **q["答え"]}
        recorded = s0.complete_record(s10._record(
            f"S10-intake-answer-{number}", "10-2", q["対象"], answer, "確定",
            "受付で確かめた資料の扱いの答え", source="人", refs=[proof["番号"]], question=number,
        ))[0]
        result["records"].append(recorded)
        result["手ごとの記録"]["10-2"].append(recorded)
        result["人の答え"][number] = answer
        result["答えの記録"][number] = {
            "段": "S0", "元の問いの番号": [number], "答え": answer,
            "答えた人": answer.get("答えた人", "人"), "時刻": answer.get("時刻"), "根拠の記録": proof["番号"],
            "閉じた問い": [number], "差し替えた値": {}, "計画の記録": recorded["番号"],
        }
        result["答えで閉じた問い"].append(number)
    result["答えで閉じた問い"] = sorted(set(result["答えで閉じた問い"]))
    result["測定"]["答えで閉じた問いの件数"] = len(result["答えで閉じた問い"])


def _withdraw_saved_reports(out, fingerprint):
    saved = out / "S11.json"
    if saved.is_file() and read_json(saved).get("原本の指紋") == fingerprint:
        s11.withdraw_reports(out / "S11-帳票")


def run_stage(
    stage,
    pdf,
    intake,
    out,
    *,
    answers=None,
    replay=None,
    mock="normal",
    transport=None,
    ledger=None,
    model=MODEL,
    output_tokens=OUTPUT_TOKENS,
    symbol_settings=None,
    height_settings=None,
    shape_settings=None,
    report_lines=None,
    question_settings=None,
):
    """一棟・一段を処理し、後続の段と再実行が読める状態を保存する。"""
    content = pdf.read_bytes()
    sha = hashlib.sha256(content).hexdigest()
    before = {}
    intake_replaced = False
    provider_options = dict(transport=transport, replay=replay, mock=mock, ledger=ledger,
                            model=model, output_tokens=output_tokens)
    for prior in STAGES[: STAGES.index(stage)]:
        path = out / f"{prior}.json"
        upstream_stopped = any(item["gate"]["門"] == gates.STOP for item in before.values())
        previous = read_json(path) if path.exists() else None
        if previous and previous["原本の指紋"] != sha:
            raise ValueError(f"{prior} の原本が一致しません")
        stale = not previous or ((intake_replaced or "上流の版" in previous)
                                 and previous.get("上流の版") != stage_versions(before))
        if prior == "S6" and not stale and not s6.contour_inventory_current(before["S5"], previous):
            if stage == "S11":
                _withdraw_saved_reports(out, sha)
            raise ValueError("支えの輪郭の扱いが変わりました。S6 から順に流し直してください")
        if stage == "S10" and stale and upstream_stopped:
            before[prior] = {"records": [], "questions": [], "gate": {"門": gates.PROVISIONAL}, "実行待ち": True}
            continue
        if stage == "S10" and intake_replaced and stale:
            run_stage(prior, pdf, intake, out, **provider_options)
            previous = read_json(path)
            stale = False
        if stage == "S11" and stale:
            _withdraw_saved_reports(out, sha)
        if previous is None:
            raise FileNotFoundError(path)
        if stale:
            raise ValueError(f"{prior} より前の記録が変わりました。上流から順に流し直してください")
        stopped_before = previous["gate"]["門"] == gates.STOP and stage not in ("S10", "S11")
        if stopped_before:
            raise ValueError(f"{prior} の門が止まっています")
        if stage == "S10" and prior == "S0":
            if answers and (intake_answers := _intake_file_answers(read_rows(previous, "questions"), answers)):
                run_stage("S0", pdf, intake, out, answers=intake_answers, **provider_options)
                previous = read_json(path)
            intake_replaced = any(row["番号"].endswith("-replacement") for row in read_rows(previous, "records"))
        before[prior] = previous
    # 受付の図形は元の圧縮保存を使う。答えで図形を変更した時だけ新しい写しを持つ。
    saved_intake = before.get("S0", {})
    intake_path = out / saved_intake["受付の写し"] if saved_intake.get("受付の写し") else intake
    if saved_intake.get("受付した資料"):
        content = (out / saved_intake["受付した資料"]).read_bytes()
    restore_intake = None
    if stage in ("S10", "S11") and saved_intake.get("受付の写し"):
        # この段で使うのは頁の寸法。再読に備え、照合した時と同じ圧縮済みの写しを持つ。
        restore_intake = partial(s0.decode_truth, intake_path.read_bytes())
        truth = restore_intake()
    else:
        truth = s0.load_truth(intake_path) if intake_path else None
    if "S1" in before:
        roles = before["S1"]
        roles["図の再検算"] = {int(k): v for k, v in (roles.get("図の再検算") or {}).items()}
    if truth and hashlib.sha256(content).hexdigest() != truth["source_sha256"]:
        raise ValueError("原図と受付の指紋が一致しません")
    if truth:
        sizes = {p["page"]: tuple(p["size_pt"]) for p in truth["pages"] if p.get("size_pt")}
    elif stage in ("S10", "S11"):
        sizes = {}
    else:
        if stage != "S0":
            raise ValueError("受付の実寸の記録が必要です")
        sizes = input_sizes(pdf.name, content)

    if restore_intake:
        truth = None

    target = out / f"{stage}.json"
    old = read_json(target) if target.exists() else {}
    if old and old["原本の指紋"] != sha:
        raise ValueError("出力先に別の原図の記録があります")
    submitted = dict(old.get("人の答え", {}))
    for number, answer in (answers or {}).items():
        previous = submitted.get(number)
        if (isinstance(previous, dict) and isinstance(answer, dict) and answer
                and all(key in previous and previous[key] == value for key, value in answer.items())):
            # 同じ答えを再送した時は、前に照合した表や図の範囲を残す。
            continue
        submitted[number] = answer
    if replay:
        saved = read_json(replay / f"{stage}.json")
        if saved["原本の指紋"] != sha:
            raise ValueError("再生する答えは原図が一致する必要があります")
        provider = RecordedAnswers(saved["質問の記録"])
    else:
        provider = transport or MockAnswers(mock)

    source_kind = "録った答え" if replay else "指定の提供元" if transport else f"代役:{mock}"
    old_answers = old.get("人の答え", {})
    changes = {number for number, value in submitted.items() if old_answers.get(number) != value}
    versions = stage_versions(before)
    settings = dict(symbol_settings if symbol_settings is not None else old.get("符号の探索設定", {}))
    heights = dict(height_settings if height_settings is not None else old.get("高さの設定", {}))
    shapes = dict(shape_settings if shape_settings is not None else old.get("形の設定", {}))
    listing = list(report_lines if report_lines is not None else old.get("帳票の掲載行", ()))
    same_inputs = bool(old and old.get("上流の版") == versions and old.get("答える相手") == source_kind
                       and (stage != "S1" or old.get("version") == s1.VERSION)
                       and (stage != "S4" or settings == old.get("符号の探索設定", {}))
                       and (stage != "S7" or heights == old.get("高さの設定", {}))
                       and (stage != "S6" or (shapes == old.get("形の設定", {})
                                              and s6.contour_inventory_current(before["S5"], old)))
                       and (stage != "S9" or listing == old.get("帳票の掲載行", [])))
    floor_questions = {q["番号"] for q in old.get("questions", ()) if q.get("種類") == "階"}
    measure_path = out / f"{stage}-測定.json"
    cache = old.get("質問の記録", ()) if not replay and old.get("答える相手") == source_kind else ()
    retry_unsent = {row["記録"]["番号"] for row in cache if ledger and ledger.retry_unsent(row)}
    if retry_unsent:
        cache = [row for row in cache if row["記録"]["番号"] not in retry_unsent]
        same_inputs = False
    if stage == "S2" and any(row["指示文"]["型"] == "Q3" and row["AI の問い"].get("答え") is not None
                              and not row.get("採用した段の記録") for row in cache):
        # 縮尺を確かめる前の試行を捨てていた版の保存結果を、元の試行から作り直す。
        same_inputs = False
    if same_inputs and not changes and answers and not replay and stage not in ("S10", "S11"):
        measurement = old["通しの測定"]
        if not measure_path.exists():
            save_json(measure_path, measurement)
        return measurement
    with PipelineAI(
        provider, page_renderer(content, sizes), sizes, receipts=cache, ledger=ledger,
        source=hashlib.sha256(content).hexdigest()
    ) as ai:
        parts_path = out / f"{stage}-parts.json"
        if stage in ("S2", "S3", "S4", "S5", "S6", "S7"):
            ai.stage_parts = StageParts(
                (row for result in before.values() for row in result["records"]),
                hashlib.sha256(content).hexdigest(), stage, source_kind, read_json(parts_path) if parts_path.exists() and not retry_unsent else {}, submitted,
            )
        replacements = stage == "S0" and any(
            isinstance(value, dict) and value.get("差し替え") for value in submitted.values()
        )
        if stage == "S1" and same_inputs and changes and changes <= floor_questions:
            port = ai.for_stage(stage, previous_reviews={key: review_context(value) for key, value in before.items()})
            result = s1.recalculate_floors(old, changes, submitted, sizes, truth.get("source") or pdf.name,
                                           truth["source_sha256"][:12], port)
            # 履歴の照合には更新前の保存値を使う。
            old = read_json(target)
        elif replacements and old and not any(
            number in old_answers and submitted[number].get("差し替え") for number in changes
            if isinstance(submitted[number], dict)
        ):
            previous_truth = s0.load_truth(out / old["受付の写し"]) if old.get("受付の写し") else truth
            if old.get("受付した資料"):
                content = (out / old["受付した資料"]).read_bytes()
            result = {**old, "truth": previous_truth}
        else:
            result = _execute(stage, truth, content, pdf, intake, before, ai, submitted, old.get("gate"), out,
                              symbol_settings=settings, previous_result=old if same_inputs or stage in ("S6", "S11") else None,
                              height_settings=heights, shape_settings=shapes, report_lines=listing,
                              **({"question_settings": question_settings} if stage == "S10" else {}),
                              **({"restore_intake": restore_intake} if restore_intake else {}))
        if replacements:
            result = _replacement_intake(result, pdf, content, submitted, ai, out)
            additional = {number: answer for number, answer in submitted.items()
                          if isinstance(answer, dict) and not answer.get("差し替え")}
            if additional and result["truth"]:
                effective = (out / result["受付した資料"]).read_bytes() if result.get("受付した資料") else content
                updated = _intake(result["truth"], effective, None, None, additional, received=result)
                result.update(updated)
        receipts = stage_receipts(ai, result)
        measurement = _measure(
            stage, result["gate"], receipts, result["questions"], model, output_tokens
        )
    if stage == "S7":
        measurement["高さの測定"] = result["測定"]
        result["高さの設定"] = heights
    if stage == "S8":
        measurement["割合"] = result["gate"]["決まった割合"]["割合"]
        measurement["突き合わせの測定"] = result["測定"]
        submitted.update(result["人の答え"])
    if stage == "S9":
        result["帳票の掲載行"] = listing
        measurement["割合"] = result["gate"]["決まった割合"]["割合"]
        measurement["検算の測定"] = result["測定"]
        submitted.update({q["番号"]: q["答え"] for q in result["答えた問い"]})
    if stage == "S6":
        result["形の設定"] = shapes
    if stage == "S11":
        measurement["計算と帳票の測定"] = result["測定"]
        submitted.update(result["人の答え"])
    _keep_answer_history(result, old, receipts, submitted)
    if stage == "S10":
        _intake_receipts(result, saved_intake)
        measurement["人への質問の測定"] = result["測定"]
    elif stage != "S11":
        result["人の答え"] = _saved_human_answers(result["questions"], submitted)
    if stage == "S4":
        result["符号の探索設定"] = settings
    if stage == "S0":
        intake_truth = result.pop("truth")
        if intake_truth is not None and (
            result["人の答え"] or (intake is None and not result.get("受付の写し"))
        ):
            result["受付の写し"] = Path(s0.save_truth(intake_truth, out)["path"]).name
    result.update(
        {
            "上流の版": versions,
            "原本の指紋": sha,
            "答える相手": source_kind,
            "質問の記録": list(receipts.values()),
            "審査に渡した表": review_summary(receipts),
            "通しの測定": measurement,
        }
    )
    if replay:
        # 録った答えの出どころ。画面の流し直しの元にする時、ここを辿って本物の AI の答えか確かめる。
        result["再生元"] = str(Path(replay).resolve())
    save_json(target, result)
    if getattr(ai, "stage_parts", None):
        save_json(parts_path, ai.stage_parts.output)
    save_json(measure_path, measurement)
    return measurement
