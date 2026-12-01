"""保存済みの受付から今ある段を順に呼ぶ。門と人の答えは段の処理に従う。"""

from __future__ import annotations

import hashlib
import json
import os
from collections import Counter
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile

from pdf2image.exceptions import (
    PDFInfoNotInstalledError,
    PDFPageCountError,
    PDFPopplerTimeoutError,
    PDFSyntaxError,
)

from src.services.ai_spend import Usage, rate_for, rated_cost

from . import ai_roles, gates, s2_grid, s2_zones
from . import s0_intake as s0
from . import s1_page_roles as s1
from . import s2_foundation as s2
from . import s3_stage as s3
from . import s4_stage as s4
from . import s5_stage as s5
from .pipeline_ai import MockAnswers, PipelineAI, RecordedAnswers
from .question_payload import QUESTION_IDS

STAGES = ("S0", "S1", "S2", "S3", "S4", "S5")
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


def _intake(truth, content, intake, reviewer, answers):
    records = read_records(intake.parent / "records.jsonl")
    questions = read_json(intake.parent / "questions.json")
    tag = truth["source_sha256"][:12]
    gate = s0.exit_gate(truth["pages"], questions, reviewer=reviewer, tag=tag)
    old_review_questions = {
        p["問いの番号"] for p in (truth.get("審査") or {}).get("指摘", ()) if p.get("問いの番号")
    }
    review_questions = {q["番号"]: q for q in gate.pop("審査の問い")}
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


def _link_stage_receipts(receipts, records, questions):
    """段の参照から実際に残った記録を引く。未採用と候補を区別する。"""
    by_human = {q["番号"]: q for q in questions}
    for record in records:
        linked = by_human.get(record.get("問いの番号"), {})
        numbers = [record.get("問いの番号"), linked.get("前の問い")]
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
    else:
        decided, total = gate["決まった"], gate["全部"]
    states = {q["番号"]: q.get("状態", "開いている") for q in questions}
    return {
        "段": stage,
        "門": gate["門"],
        "決まった": decided,
        "全部": total,
        "割合": ratio,
        "人への問い": sum(state == "開いている" for state in states.values()),
        "直す待ち": sum(state == "直す待ち" for state in states.values()),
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


def _foundation_materials(truth, roles):
    edited = roles.get("図の再検算") or {}
    pages = [edited.get(p["page"], p) for p in truth["pages"]]
    figures = {
        f["number"]: f for page in pages for f in page.get("figures", []) + page.get("blocks", [])
    }
    zones = {row["番号"]: row for row in s2_zones.zone_sources(pages, roles["pages"])}

    @lru_cache(maxsize=8)
    def figure_raw(number):
        return s2_grid.figure_raw(figures[number])

    def prepare(request):
        qid = request.get("元の型", request["型"])
        if qid == "Q4":
            row = zones.get(request["番号"].split("-", 1)[1])
            if row and row["種類"] == "注記":
                (figure,) = row["図"]
                source = figure_raw(figure)
                # 位置が一意に対応する文字から段落の切り出しを作る。
                if request["型"] == "Q11":
                    return {**request, "図": figure, "切り出し_pt": row["範囲_紙pt"]}
                boxes = [w["bbox"] for w in source.words if w["text"] in row["文字"]]
                if boxes:
                    return {**request, "図": figure, "切り出し_pt": s0._union(boxes)}
        if qid == "Q15":
            row = request["資料"]
            number = row["番号"].rsplit("-pair-", 1)[0].rsplit("-line-", 1)[0]
            if number in figures and row.get("線"):
                segments = figure_raw(number).segments
                lines = [
                    [line[:2], line[2:4]]
                    for i in row["線"]
                    if 0 <= i < len(segments)
                    for line in [segments[i]]
                ]
                if lines:
                    return {**request, "図": number, "重ねる線": [{"色": "赤", "線_紙pt": lines}]}
        return request

    return prepare


def _execute(stage, truth, content, intake, before, ai, answers, previous_gate):
    port = ai.for_stage(stage)
    if stage == "S0":
        return _intake(truth, content, intake, port, answers)
    if stage == "S1":
        return s1.run_pages(
            truth.get("source") or intake.name,
            truth["source_sha256"],
            s0.default_word_reader(content, len(truth["pages"])),
            ai.sizes,
            s0_truth=truth,
            skip_pages=[p for p in ai.sizes if p not in _readable(truth)],
            judge=port,
            reviewer=port,
            answers=answers,
            s0_numbers={p: f"S0-{truth['source_sha256'][:12]}-p{p}-kind" for p in ai.sizes},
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
            previous_gate=previous_gate,
        )
        result["高さ"] = result["高さ"]["棟"]
        result["標準図の寸法"] = result["注記"]["S3"]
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
        )
    foundation = before["S2"]
    if stage == "S3":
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
        )
        return _handoff(result, "断面", "既定の部材", "帳票の段別測定", "棚", "意味の辞書")
    lists = before["S3"]
    upstream = list(
        {r["番号"]: r for r in (*upstream, *foundation["records"], *lists["records"])}.values()
    )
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
            prior_records=upstream,
        )
    symbols = before["S4"]
    return s5.run_stage(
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
        prior_records=upstream + symbols["records"],
    )


def _handoff(result, *keys):
    return {k: result[k] for k in ("gate", "records", "questions", *keys)}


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
):
    """一棟・一段を処理し、後続の段と再実行が読める状態を保存する。"""
    content = pdf.read_bytes()
    sha = hashlib.sha256(content).hexdigest()
    before = {}
    for prior in STAGES[: STAGES.index(stage)]:
        previous = read_json(out / f"{prior}.json")
        if previous["原本の指紋"] != sha or previous["gate"]["門"] == gates.STOP:
            raise ValueError(f"{prior} の原本が一致しないか、門が止まっています")
        before[prior] = previous
    # 受付の図形は元の圧縮保存を使う。答えで図形を変更した時だけ新しい写しを持つ。
    saved_intake = before.get("S0", {})
    truth = saved_intake.get("truth") or s0.load_truth(
        out / saved_intake["受付の写し"] if saved_intake.get("受付の写し") else intake
    )
    if "S1" in before:
        roles = before["S1"]
        roles["図の再検算"] = {int(k): v for k, v in (roles.get("図の再検算") or {}).items()}
    if sha != truth["source_sha256"]:
        raise ValueError("原図と受付の指紋が一致しません")
    sizes = {p["page"]: tuple(p["size_pt"]) for p in truth["pages"] if p.get("size_pt")}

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

    target = out / f"{stage}.json"
    old = read_json(target) if target.exists() else {}
    if old and old["原本の指紋"] != sha:
        raise ValueError("出力先に別の原図の記録があります")
    submitted = {**old.get("人の答え", {}), **(answers or {})}
    if replay:
        saved = read_json(replay / f"{stage}.json")
        if saved["原本の指紋"] != sha:
            raise ValueError("再生する答えは原図が一致する必要があります")
        provider = RecordedAnswers(saved["質問の記録"])
    else:
        provider = transport or MockAnswers(mock)

    source_kind = "録った答え" if replay else "指定の提供元" if transport else f"代役:{mock}"
    cache = old.get("質問の記録", ()) if not replay and old.get("答える相手") == source_kind else ()
    prepare = _foundation_materials(truth, before["S1"]) if stage == "S2" else None
    with PipelineAI(provider, render, sizes, receipts=cache, ledger=ledger, prepare=prepare) as ai:
        result = _execute(stage, truth, content, intake, before, ai, submitted, old.get("gate"))
        receipts = {k: ai.receipts[k] for k in ai.pending}
        for row in receipts.values():
            row["採用した段の記録"] = []
        _link_stage_receipts(receipts, result["records"], result["questions"])
        measurement = _measure(
            stage, result["gate"], receipts, result["questions"], model, output_tokens
        )
    result["人の答え"] = {
        q["番号"]: submitted[q["番号"]]
        for q in result["questions"]
        if q["番号"] in submitted and q.get("状態") in ("閉じた", "直す待ち")
    }
    if stage == "S0":
        intake_truth = result.pop("truth")
        if result["人の答え"]:
            result["受付の写し"] = Path(s0.save_truth(intake_truth, out)["path"]).name
    result.update(
        {
            "原本の指紋": sha,
            "答える相手": source_kind,
            "質問の記録": list(receipts.values()),
            "通しの測定": measurement,
        }
    )
    save_json(target, result)
    save_json(out / f"{stage}-測定.json", measurement)
    return measurement
