"""原図と任意の代役の答えで、1 棟・1 段を検証する。"""

import argparse
import base64
import hashlib
import json
import runpy
import sys
from contextlib import nullcontext
from pathlib import Path

from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s1_page_roles as s1
from src.services.harness_v2 import ai_roles, pipeline, s2_foundation, s3_stage, s4_stage, s5_stage, s6_stage


def read_json(directory, name):
    return json.loads((directory / name).read_text(encoding="utf-8"))


def read_records(directory):
    return [
        json.loads(line)
        for line in (directory / "records.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]


STAGES = {"foundation": "S2", "lists": "S3", "symbols": "S4", "supports": "S5", "shapes": "S6"}


def measure(args, *, reader=None, judge=None, reviewer=None, answers=None, previous_gate=None):
    stage = STAGES[args.stage]
    content = args.pdf.read_bytes()
    truth = s0.load_truth(args.truth)
    provider = pipeline.stage_provider(getattr(args, "mock", None), getattr(args, "replay", None),
                                       source_sha=truth["source_sha256"])
    sizes = {p["page"]: tuple(p["size_pt"]) for p in truth["pages"] if p.get("size_pt")}
    context = pipeline.PipelineAI(provider, pipeline.page_renderer(content, sizes), sizes) if provider else nullcontext()
    with context as ai:
        earlier = pipeline.review_files(S0=args.truth.parent, S1=args.roles,
                                        S2=args.foundation, S3=args.lists, S4=args.symbols, S5=args.supports)
        port = ai.for_stage(stage, previous_reviews=earlier) if ai else None
        return _measure(args, truth, content, reader=reader or port, judge=judge or port,
                        reviewer=reviewer or port, answers=answers, previous_gate=previous_gate, ai=ai)


def _measure(args, truth, content, *, reader, judge, reviewer, answers, previous_gate, ai):
    if hashlib.sha256(content).hexdigest() != truth["source_sha256"]:
        raise ValueError("原本と受付の指紋が一致しません")
    count = len(truth["pages"])
    readable = [
        p["page"] for p in truth["pages"] if not p.get("unread") and not p.get("error")
    ]
    raw = s0.extract_pages(content, readable, s0.default_word_reader(content, count))
    for p in truth["pages"]:
        if p["page"] in raw and p.get("image_parts"):
            s0.hold_image_words(raw[p["page"]])
    render_page = pipeline.page_renderer(content, {number: page.size for number, page in raw.items() if not page.error})

    def crop_image(page, bounds):
        try:
            size = raw[page].size
            return base64.b64encode(ai_roles.q7_image(render_page(page), size, bounds, ())).decode("ascii")
        except (KeyError, OSError, ValueError):
            return None

    upstream = read_records(args.truth.parent) + read_records(args.roles)
    roles = {
        "pages": read_json(args.roles, "pages.json"),
        "questions": read_json(args.roles, "questions.json"),
        "synonyms": s1.load_synonyms(args.roles / "synonyms.json"),
    }
    rechecked = args.roles / "rechecked_figures.json"
    roles["図の再検算"] = {int(key): value for key, value in pipeline.read_json(rechecked).items()} if rechecked.is_file() else {}
    tag = truth["source_sha256"][:12]
    if not any(r["番号"].startswith(f"S1-{tag}-") for r in upstream):
        raise ValueError("頁の役目が指定された受付に対応しません")
    shelves = [r for r in upstream if r.get("仮置き")]
    if args.stage == "foundation":
        result = s2_foundation.run_foundation(
            truth,
            roles,
            upstream_records=upstream,
            shelves=shelves,
            raw_pages=raw,
            scale_questions=read_json(args.truth.parent, "questions.json"),
            reader=reader,
            judge=judge,
            reviewer=reviewer,
            answers=answers,
            previous_gate=previous_gate,
        )
        forwarded = {
            key: result[key]
            for key in (
                "gate",
                "帳票の段別測定",
                "注記の原文",
                "頁の図",
                "図の土台",
                "範囲",
                "部材の工区",
                "支えの凡例",
                "リストの注記の辞書",
            )
        }
        forwarded["高さ"] = result["高さ"]["棟"]
        forwarded["標準図の寸法"] = result["注記"]["S3"]
        forwarded["原本の指紋"] = truth["source_sha256"]
        (args.out / "foundation.json").write_text(
            json.dumps(forwarded, ensure_ascii=False), encoding="utf-8"
        )
    else:
        prior = read_json(args.foundation, "foundation.json")
        if prior["原本の指紋"] != truth["source_sha256"]:
            raise ValueError("土台の記録が受付に対応しません")
        shelves.extend(
            r
            for r in read_records(args.foundation)
            if r.get("段") == "S2" and r.get("仮置き")
        )
        if args.stage == "lists":
            meaning_file = getattr(args, "meanings", None)
            meanings = [
                *prior.get("リストの注記の辞書", ()),
                *(pipeline.read_json(meaning_file) if meaning_file else ()),
            ]
            result = s3_stage.run_stage(
                truth, roles, prior, raw, shelves=shelves,
                reader=reader, judge=judge, reviewer=reviewer, answers=answers,
                previous_gate=previous_gate, meanings=meanings,
            )
            (args.out / "meanings.json").write_text(json.dumps(result["意味の辞書"], ensure_ascii=False), encoding="utf-8")
            list_handoff = {key: result[key] for key in ("gate", "断面", "既定の部材", "帳票の段別測定")}
            list_handoff["原本の指紋"] = truth["source_sha256"]
            (args.out / "lists.json").write_text(
                json.dumps(list_handoff, ensure_ascii=False), encoding="utf-8")
            (args.out / "shelves.json").write_text(
                json.dumps(result["棚"], ensure_ascii=False), encoding="utf-8")
        else:
            lists = read_json(args.lists, "lists.json")
            if lists["原本の指紋"] != truth["source_sha256"]:
                raise ValueError("リストの記録が受付に対応しません")
            prior_records = upstream + read_records(args.foundation) + read_records(args.lists)
            if args.stage == "symbols":
                result = s4_stage.run_stage(
                    truth, roles, prior, lists, raw, shelves=read_json(args.lists, "shelves.json"),
                    judge=judge, reviewer=reviewer, answers=answers, previous_gate=previous_gate, prior_records=prior_records,
                    crop_image=crop_image,
                )
                keys = ("符号", "スパン", "棚", "流し直し")
            else:
                if read_json(args.symbols, "source.json")["原本の指紋"] != truth["source_sha256"]:
                    raise ValueError("符号の記録が受付に対応しません")
                symbol_input = {key: read_json(args.symbols, f"{key}.json")
                                for key in ("gate", "符号", "スパン", "棚", "帳票の段別測定")}
                prior_records += read_records(args.symbols)
                if args.stage == "supports":
                    result = s5_stage.run_stage(
                        truth, roles, prior, lists, symbol_input, raw, judge=judge, reviewer=reviewer,
                        answers=answers, previous_gate=previous_gate, prior_records=prior_records,
                        crop_image=crop_image,
                    )
                    keys = ("支え", "梁", "基礎", "基礎の順番", "棚", "流し直し", "検算")
                else:
                    if read_json(args.supports, "source.json")["原本の指紋"] != truth["source_sha256"]:
                        raise ValueError("支えの記録が受付に対応しません")
                    support_input = {key: read_json(args.supports, f"{key}.json")
                                     for key in ("gate", "支え", "梁", "基礎", "棚", "帳票の段別測定")}
                    meanings = read_json(args.lists, "meanings.json")
                    if args.meanings:
                        meanings.extend(json.loads(args.meanings.read_text(encoding="utf-8")))
                    result = s6_stage.run_stage(
                        truth, roles, prior, lists, symbol_input, support_input, raw,
                        answers=answers, reader=reader, judge=judge, reviewer=reviewer, crop_image=crop_image,
                        previous_gate=previous_gate, meanings=meanings,
                        prior_records=prior_records + read_records(args.supports),
                    )
                    keys = ("支え", "梁", "床", "壁", "建具", "開口", "棚", "意味の辞書", "流し直し")
            for key in keys:
                (args.out / f"{key}.json").write_text(
                    json.dumps(result[key], ensure_ascii=False), encoding="utf-8")
            (args.out / "source.json").write_text(
                json.dumps({"原本の指紋": truth["source_sha256"]}), encoding="utf-8")
    if ai:
        pipeline.save_stage_receipts(args.out, STAGES[args.stage], ai, result, truth["source_sha256"])
    with (args.out / "records.jsonl").open("w", encoding="utf-8") as stream:
        for record in result["records"]:
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
    for key in ("gate", "questions", "帳票の段別測定"):
        (args.out / f"{key}.json").write_text(
            json.dumps(result[key], ensure_ascii=False, indent=2), encoding="utf-8"
        )
    summary = {
        "門": result["gate"],
        "記録": len(result["records"]),
        "記録の番号の重複": len(result["records"])
        - len({r["番号"] for r in result["records"]}),
        "記録の必須欄の不足": sum(
            not set(s0.RECORD_KEYS) <= r.keys() for r in result["records"]
        ),
        "原座標を再取得した頁": sum(not f.error for f in raw.values()),
    }
    if args.stage == "lists":
        summary.update(
            {
                "リストの頁": len(result["頁"]),
                "表": sum(r["tables"] for r in result["頁"]),
                "升目": sum(r["cells"] for r in result["頁"]),
                "断面": len(result["断面"]),
                "断面の確定": sum(r["状態"] == "確定" for r in result["断面"]),
                "注記の既定": len(result["既定の部材"]),
                "照合の件数": len(result["照合"]),
                "棚の照合": sum(
                    r["対象"] == "棚と初回の読みの照合" for r in result["records"]
                ),
            }
        )
    print(json.dumps(summary, ensure_ascii=False))
    return int(result["gate"]["門"] == "進めない")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in pipeline.STAGES:
        shared = Path(__file__).resolve().parents[1] / "harness-v2-e2e" / "run_all.py"
        return runpy.run_path(str(shared))["main"](argv[1:], single_stage=argv[0])
    parser = argparse.ArgumentParser(description=__doc__, epilog=(
        "受付から帳票までの一段を共通の保存先で実行する場合は "
        "run_stage.py S0〜S11 原図 - 出力先 を指定してください。"
    ))
    parser.add_argument("stage", choices=["foundation", "lists", "symbols", "supports", "shapes"])
    parser.add_argument("pdf", type=Path)
    parser.add_argument("truth", type=Path)
    parser.add_argument("roles", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--foundation", type=Path)
    parser.add_argument("--lists", type=Path)
    parser.add_argument("--symbols", type=Path)
    parser.add_argument("--supports", type=Path)
    provider = parser.add_mutually_exclusive_group()
    provider.add_argument("--mock", choices=("normal", "malformed", "unknown"))
    provider.add_argument("--replay", "--ai-responses", type=Path, help="番号と試行で照合する ai_calls.json")
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--meanings", type=Path)
    parser.add_argument("--previous-gate", type=Path)
    args = parser.parse_args(argv)
    if args.stage in ("lists", "symbols", "supports", "shapes") and args.foundation is None:
        parser.error("読取には土台の記録を指定してください")
    if args.stage in ("symbols", "supports", "shapes") and args.lists is None:
        parser.error("符号の読取にはリストの記録を指定してください")
    if args.stage in ("supports", "shapes") and args.symbols is None:
        parser.error("支えの読取には符号の記録を指定してください")
    if args.stage == "shapes" and args.supports is None:
        parser.error("部材の形の読取には支えの記録を指定してください")
    args.out.mkdir(parents=True, exist_ok=True)
    answers = json.loads(args.answers.read_text(encoding="utf-8")) if args.answers else None
    previous_gate = json.loads(args.previous_gate.read_text(encoding="utf-8")) if args.previous_gate else None
    return measure(args, answers=answers, previous_gate=previous_gate)


if __name__ == "__main__":
    sys.exit(main())
