#!/usr/bin/env python3
"""読み方を変えた場合の探り（外側）。中身の説明は lean_probe_inner.py。

  python3 lean_probe.py run --pdf <PDF> --page 39 --key <key-p39.json> --label p39-full [--crop x0 y0 x1 y1] [--flash]
  python3 lean_probe.py evaluate --label p39-full

run: 頁を 200dpi の画像にして隔離環境の共有の置き場へ置き、処理担当の中で lean_probe_inner.py を実行する。
evaluate: AI の答えを、符号の文字の位置（PDF の文字の層）と突き合わせる。製品のコードは使わない。
  - 梁: 答えた両端を結ぶ線の上（近く）に、その符号の文字があるか。向きが文字の向き（横書き・縦書き）と合うか。
  - 床板: 答えた範囲の中に、その符号の文字があるか。
顧客の図面と結果は repo に置かない（FWRR_PRIVATE_DIR）。
"""
import argparse
import collections
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
STATE_DIR = Path(os.environ.get("FWQO_STATE_DIR") or Path.home() / ".cache" / "formwork-cad-fwqo")
PRIVATE = Path(os.environ.get("FWRR_PRIVATE_DIR") or STATE_DIR / "trial")
BEAMS = {"GIR", "BEM", "CAN"}


def stack():
    state = json.loads((STATE_DIR / "state.json").read_text())
    shared = Path(state["work"]) / "uploads" / "probe"
    shared.mkdir(parents=True, exist_ok=True)
    shared.chmod(0o700)
    return state["names"]["worker"], shared


def run(args):
    worker, shared = stack()
    key = json.loads(Path(args.key).read_text())
    image_name = f"page-p{args.page}.png"
    if not (shared / image_name).exists():
        subprocess.run(["pdftoppm", "-q", "-r", "200", "-f", str(args.page), "-l", str(args.page), "-png",
                        "-singlefile", args.pdf, str(shared / f"page-p{args.page}")], check=True)
    labels = []
    crop = args.crop
    for index, symbol in enumerate(key["symbols"]):
        x, y = symbol["x"], symbol["y"]
        if crop:
            if not (crop[0] <= x <= crop[2] and crop[1] <= y <= crop[3]):
                continue
            x, y = (x - crop[0]) / (crop[2] - crop[0]), (y - crop[1]) / (crop[3] - crop[1])
        labels.append({"i": index, "s": symbol["text"], "x": round(x, 4), "y": round(y, 4), "r": symbol.get("r", 0)})
    job = {"label": args.label, "image": image_name, "labels": labels, "crop": crop, "use_pro": not args.flash}
    job_name = f"job-{args.label}.json"  # 同時に複数を走らせても混ざらないよう、依頼は名前ごとに分ける
    (shared / job_name).write_text(json.dumps(job, ensure_ascii=False))
    print(json.dumps({"label": args.label, "labels": len(labels), "crop": crop}, ensure_ascii=False), flush=True)
    inner = (HERE / "lean_probe_inner.py").read_text()
    done = subprocess.run(["docker", "exec", "-i", "-e", f"PROBE_JOB={job_name}", worker, "python", "-B", "-"],
                          input=inner, capture_output=True, text=True)
    usage = [line for line in done.stderr.splitlines() if "AI usage:" in line]
    print(done.stdout.strip()[-600:])
    for line in usage:
        print(line[-260:])
    if done.returncode:
        print(done.stderr[-1500:])
        return done.returncode
    PRIVATE.mkdir(parents=True, exist_ok=True)
    PRIVATE.chmod(0o700)
    for name in (f"out-{args.label}.json", f"overlay-{args.label}.png", job_name):
        source = shared / name
        if source.exists():
            target = PRIVATE / f"probe-{name}"
            shutil.copyfile(source, target)
            target.chmod(0o600)
    (PRIVATE / f"probe-usage-{args.label}.txt").write_text("\n".join(usage) + "\n")
    return 0


def on_segment(label, a, b, tolerance):
    """符号の文字が、両端を結ぶ線の近く（線に直角な向きで tolerance 以内・線の長さの範囲内）にあるか"""
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 < 1e-9:
        return False
    t = ((label["x"] - ax) * dx + (label["y"] - ay) * dy) / length2
    px, py = ax + t * dx, ay + t * dy
    distance = ((label["x"] - px) ** 2 + (label["y"] - py) ** 2) ** 0.5
    return -0.15 <= t <= 1.15 and distance <= tolerance


def expected_kind(symbol):
    """符号の頭文字から見た種類（この図面の凡例の付け方。答えの種類と比べる目安）"""
    bare = re.sub(r"^[\[<【(〔]|[\]>】)〕]$", "", symbol)
    if re.match(r"^(sb|sP|sCG|sCb|SB|SG|SCB|SCb|SCG|sp)\d", bare):
        return "STL"
    if re.match(r"^(CS)\d", bare):
        return "CAN|SLB"
    if re.match(r"^(CB|cb|CG|CPG|PCG)\d", bare):
        return "CAN|GIR|BEM"
    if re.match(r"^(FS|S)\d", bare):
        return "SLB"
    if re.match(r"^(W|EW)\d", bare):
        return "WAL"
    if re.match(r"^(b|Fb|cFb|wb)\d", bare):
        return "BEM"
    if re.match(r"^(B|G|PG|FB|FG|FCG|EB)\d", bare):
        return "GIR"
    return None


def evaluate(args):
    out = json.loads((PRIVATE / f"probe-out-{args.label}.json").read_text())
    job = json.loads((PRIVATE / f"probe-job-{args.label}.json").read_text())
    labels = {label["i"]: label for label in job["labels"]}
    members = out.get("members") or []
    answered = {}
    for member in members:
        if isinstance(member, dict) and member.get("i") in labels and member["i"] not in answered:
            answered[member["i"]] = member
    counts = collections.Counter()
    by_type = collections.Counter()
    kind_agree = collections.Counter()
    direction_agree = collections.Counter()
    bad = []
    for index, label in labels.items():
        member = answered.get(index)
        if member is None:
            counts["no_answer"] += 1
            continue
        kind = member.get("t")
        by_type[kind] += 1
        expected = expected_kind(label["s"])
        if expected:
            kind_agree["agree" if kind in expected.split("|") else "differ"] += 1
        a, b = member.get("a"), member.get("b")
        valid = (isinstance(a, list) and isinstance(b, list) and len(a) == 2 and len(b) == 2
                 and all(isinstance(v, (int, float)) for v in a + b))
        if kind in ("UNK", "NOT"):
            counts[kind.lower()] += 1
            continue
        if not valid:
            counts["no_position"] += 1
            continue
        if kind == "SLB":
            inside = (min(a[0], b[0]) - 0.005 <= label["x"] <= max(a[0], b[0]) + 0.005
                      and min(a[1], b[1]) - 0.005 <= label["y"] <= max(a[1], b[1]) + 0.005)
            counts["slab_label_inside" if inside else "slab_label_outside"] += 1
            if not inside:
                bad.append({"i": index, "s": label["s"], "t": kind})
            continue
        ok = on_segment(label, a, b, args.tolerance)
        counts["line_passes_label" if ok else "line_misses_label"] += 1
        if not ok:
            bad.append({"i": index, "s": label["s"], "t": kind, "label": [label["x"], label["y"]], "a": a, "b": b})
        if kind in BEAMS and member.get("d") in ("X", "Y"):
            drawn = "X" if abs(a[0] - b[0]) >= abs(a[1] - b[1]) else "Y"
            direction_agree["d_matches_line" if drawn == member["d"] else "d_differs_from_line"] += 1
            direction_agree["text_orientation_agrees" if (label["r"] == 1) == (drawn == "Y")
                            else "text_orientation_differs"] += 1
    extra = [m.get("i") for m in members if isinstance(m, dict) and m.get("i") not in labels]
    placed = counts["line_passes_label"] + counts["line_misses_label"] + counts["slab_label_inside"] + counts["slab_label_outside"]
    good = counts["line_passes_label"] + counts["slab_label_inside"]
    report = {"label": args.label, "success": out.get("success"), "error_code": out.get("error_code"),
              "elapsed_seconds": out.get("elapsed_seconds"), "labels": len(labels), "answered": len(answered),
              "answers_not_in_list": len(extra), "grid_x": len(out.get("grid_x") or []), "grid_y": len(out.get("grid_y") or []),
              "counts": dict(counts), "placed": placed, "consistent_with_label_position": good,
              "consistent_rate_of_all_labels": round(good / len(labels), 4) if labels else None,
              "by_type": dict(by_type.most_common()), "kind_vs_prefix": dict(kind_agree),
              "direction": dict(direction_agree), "inconsistent_examples": bad[:12]}
    print(json.dumps(report, ensure_ascii=False, indent=1))
    path = PRIVATE / f"probe-eval-{args.label}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n")
    path.chmod(0o600)
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_run = sub.add_parser("run")
    p_run.add_argument("--pdf", required=True)
    p_run.add_argument("--page", type=int, required=True)
    p_run.add_argument("--key", required=True)
    p_run.add_argument("--label", required=True)
    p_run.add_argument("--crop", type=float, nargs=4)
    p_run.add_argument("--flash", action="store_true", help="軽い方のモデルで試す")
    p_eval = sub.add_parser("evaluate")
    p_eval.add_argument("--label", required=True)
    p_eval.add_argument("--tolerance", type=float, default=0.02)
    args = parser.parse_args()
    return {"run": run, "evaluate": evaluate}[args.command](args)


if __name__ == "__main__":
    sys.exit(main())
