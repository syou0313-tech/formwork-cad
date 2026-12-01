"""実際の AI を呼ばず、1 棟ずつ S2 を流す。S0・S1 は同じ取込の記録を指定する。"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, "/app")
from src.services.harness_v2 import s0_intake, s1_page_roles, s2_foundation  # noqa: E402


def records_in(directory):
    with (directory / "records.jsonl").open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def read(directory, file):
    return json.loads((directory / file).read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("truth", type=Path)
    parser.add_argument("s1", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pdf", type=Path)
    parser.add_argument("--answers", type=Path)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--mock", choices=("normal", "malformed", "unknown"))
    source.add_argument("--replay", type=Path)
    args = parser.parse_args()
    if args.pdf:
        import runpy
        stage_command = Path(__file__).resolve().parents[1] / "harness-v2-s3" / "run_stage.py"
        forwarded = ["foundation", str(args.pdf), str(args.truth), str(args.s1), str(args.output)]
        for key in ("mock", "replay", "answers"):
            if value := getattr(args, key):
                forwarded += [f"--{key}", str(value)]
        sys.argv = [str(stage_command), *forwarded]
        runpy.run_path(str(stage_command), run_name="__main__")
    if args.mock or args.replay or args.answers:
        parser.error("答えを渡す場合は --pdf に原図を指定してください")
    truth = s0_intake.load_truth(args.truth)
    s0_records = records_in(args.truth.parent)
    s1_records = records_in(args.s1)
    rows = read(args.s1, "pages.json")
    tag = truth["source_sha256"][:12]
    s0_figures = {f["number"] for p in truth["pages"] for f in p.get("figures", [])}
    s1_figures = {f["s0"] for p in rows for f in p.get("図", []) if f.get("s0")}
    if (not any(r["番号"].startswith(f"S1-{tag}-") for r in s1_records)
            or s1_figures - s0_figures or {p["page"] for p in rows} != {p["page"] for p in truth["pages"]}):
        parser.error("S1 の記録が指定された S0 の取込と一致しません")
    s1 = {"pages": rows, "questions": read(args.s1, "questions.json"),
          "synonyms": s1_page_roles.load_synonyms(args.s1 / "synonyms.json")}
    s2 = s2_foundation.run_foundation(
        truth, s1, shelves=[r for r in s0_records + s1_records if r.get("仮置き")],
        upstream_records=s0_records + s1_records,
        scale_questions=read(args.truth.parent, "questions.json"),
    )
    args.output.mkdir(parents=True, exist_ok=True)
    details = {
        "gate": s2["gate"],
        "高さ": s2["高さ"]["summary"],
        "図の土台": sorted(s2["図の土台"]["渡す図"]),
        "標準図の仕分け": len(s2["注記"]["標準図"]),
        "標準図の設計寸法": len(s2["注記"]["S3"]),
        "凡例の台帳": len(s2["凡例"]["台帳"]),
    }
    (args.output / "summary.json").write_text(json.dumps(details, ensure_ascii=False, indent=2), encoding="utf-8")
    (args.output / "questions.json").write_text(json.dumps(s2["questions"], ensure_ascii=False, indent=2), encoding="utf-8")
    with (args.output / "records.jsonl").open("w", encoding="utf-8") as handle:
        for record in s2["records"]:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    (args.output / "foundation.json").write_text(json.dumps({
        "図": s2["図の土台"]["渡す図"], "交点": s2["交点"], "斜めの通り芯": s2["斜めの通り芯"], "高さ": s2["高さ"]["棟"], "凡例": s2["凡例"]["台帳"],
        "凡例の候補": s2["凡例"]["候補"], "決まり": s2["注記"]["台帳"], "決まりの候補": s2["注記"]["候補"],
        "S3": s2["注記"]["S3"],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(s2["gate"], ensure_ascii=False))
    return int(s2["gate"]["門"] == "進めない")


if __name__ == "__main__":
    sys.exit(main())
