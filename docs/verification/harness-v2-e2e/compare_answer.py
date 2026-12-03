"""通常入口の第1段で、採用された人の答えを一件だけ外し、同じ原図・同じ代役で差分を数える。"""
import argparse
from collections import defaultdict, deque
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from src.services.harness_v2 import pipeline
from src.services.harness_v2.pipeline_stream import stage_io


def questions(result):
    return {q["番号"]: q for parent in result["questions"] for q in parent.get("項目", [parent])}


def select_question(result, fixture, requested=None):
    accepted = result.get("人の答え", {})
    provided = fixture["人への問い"]
    eligible = [key for key, q in questions(result).items()
                if key in accepted and provided.get(key, {}).get("答え") and q["状態"] == "閉じた"]
    if requested:
        if requested not in eligible:
            raise ValueError("指定された問いには採用済みの第1段の回答がありません")
        return requested
    def priority(number):
        # 役目は人と代役の両方の回答が用意された場合に比較する。
        kind = number.rsplit("-", 1)[-1]
        role_request = "Q2-" + number.removeprefix("Q-").removesuffix("-role")
        if kind == "role" and fixture.get("AI への問い", {}).get(role_request, {}).get("答え"):
            return 0, number
        return {"split": 1, "floor": 2}.get(kind, 3), number

    return min(eligible, key=priority, default=None)


def link_input(out, baseline, name):
    if not name:
        return
    rel = Path(name)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError("受付の保存先が作業フォルダーの外を指しています")
    src = baseline / rel
    if not src.is_file():
        raise FileNotFoundError(src)
    dest = out / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.symlink_to(src)


def business(value):
    if isinstance(value, dict):
        return {k: business(v) for k, v in value.items() if k not in ("時刻", "秒")}
    if isinstance(value, list):
        return [business(v) for v in value]
    return value


def differences(first, second, key):
    a = {r[key]: r for r in first}
    b = {r[key]: r for r in second}
    if len(a) != len(first) or len(b) != len(second):
        raise ValueError(f"重複する{key}があり一意に照合できません")
    changed, timing = set(), set()
    for n in a.keys() | b.keys():
        if a.get(n) != b.get(n):
            if business(a.get(n)) == business(b.get(n)):
                timing.add(n)
            else:
                changed.add(n)
    return a, b, changed, timing


def alternate_role(with_answer, without, question, first, second):
    """同じ頁の役目を確定した人の行から、代役の試行と採用した行まで照合する。"""
    number = question["番号"]
    if question.get("種類") != "頁の役目" or number not in with_answer.get("answers", {}).get("受けた", {}):
        raise ValueError("未回答側で消えた問いの採用根拠がありません")
    selected = with_answer["人の答え"][number].get("選んだ")
    role_ids = [n for n, row in first.items() if row.get("問いの番号") == number
                and row.get("出どころ") == "人" and row["状態"] == "確定" and selected and row.get("値") == selected]
    page = next((p for p in without["pages"] if p["page"] == question.get("頁")), {})
    role = second.get(role_ids[0], {}) if len(role_ids) == 1 else {}
    kind = {"AI:Q2": "Q2", "AI:Q11": "Q11"}.get(role.get("出どころ"))
    if not (kind and role.get("状態") == page.get("役目の状態") == "仮" and role.get("値") == page.get("役目")
            and role["出どころ"] == page.get("役目の出どころ")):
        raise ValueError("人が確定した同じ頁の役目の記録で代役の仮の値を確認できません")
    trials = page.get("Q2 の試行") or []
    if not trials or trials[-1]["番号"] != role.get("問いの番号") or trials[-1]["型"] != kind or (
            trials[-1].get("結果") != "通った" or (trials[-1].get("答え") or {}).get("役目") != role["値"]):
        raise ValueError("同じ頁で役目を採用した代役の試行を確認できません")
    receipts = {r["記録"]["番号"]: r for r in without["質問の記録"]}
    related = set()
    # 形の問い直しがある場合、同一番号の保存票は最後に得た答えに対応する。
    for inquiry, trial in {t["番号"]: t for t in trials}.items():
        receipt = receipts.get(inquiry, {})
        qid = trial["型"]
        if (qid not in ("Q2", "Q11") or receipt.get("指示文", {}).get("型") != qid
                or (qid == "Q11" and receipt["指示文"].get("元の型") != "Q2")
                or (receipt.get("AI の問い") or {}).get("答え") != trial.get("答え")
                or not any(t.get("番号") == inquiry and t.get("型") == qid and not t.get("呼ばなかった")
                           for t in receipt.get("試行", ()))):
            raise ValueError("代役の頁の試行と保存した受領票が一致しません")
        for entry in receipt.get("採用した段の記録", ()):
            row = second.get(entry["番号"], {})
            if (row.get("問いの番号") == entry.get("問い") == inquiry
                    and row.get("出どころ") == entry.get("出どころ") == "AI:" + qid
                    and all(row.get(k) == entry.get(k) for k in ("状態", "確かめ", "頼った値"))):
                related.add(entry["番号"])
    if role_ids[0] not in related:
        raise ValueError("代役の受領票が同じ役目の行に結び付いていません")
    return kind + "で仮", related


def compare(with_answer, without, number):
    first, second, delta, timing = differences(with_answer["records"], without["records"], "番号")
    seen = [*first.values(), *second.values()]
    q1, q2 = questions(with_answer), questions(without)
    if (number in without.get("人の答え", {}) or number in without.get("answers", {}).get("受けた", {})
            or q2.get(number, {}).get("状態") == "閉じた"
            or any(r.get("問いの番号") == number and r.get("出どころ") == "人" for r in second.values())):
        raise ValueError("一件外した確認に、人の答えの採用が残っています")
    alternate = set()
    if number in q2:
        after_state = q2[number]["状態"]
    else:
        after_state, alternate = alternate_role(with_answer, without, q1[number], first, second)
    expected = set()
    followers = defaultdict(set)
    for r in seen:
        if number in (r.get("問いの番号"), r.get("項目の問いの番号")):
            expected.add(r["番号"])
        for parent in r.get("頼った値", ()):
            followers[parent].add(r["番号"])
    for q in [q1[number], q2.get(number, {})]:
        expected.update(n for field in ("対象の記録", "差し替える記録") for n in q.get(field, ()))
    root_count = len(expected)
    expected.update(alternate)
    pending = deque(expected)
    while pending:
        fresh = followers[pending.popleft()] - expected
        expected.update(fresh)
        pending.extend(fresh)
    unrelated = delta - expected
    a, b, pages, timing_pages = differences(with_answer["pages"], without["pages"], "page")
    target = q1[number].get("頁")
    target_pages = set(target if isinstance(target, list) else [target])
    # 門・審査も記録グラフに含める。全体集計という理由だけでは依存外の差を免除しない。
    return {
        "回答の番号": number, "回答ありの状態": q1[number]["状態"], "回答なしの状態": after_state,
        "同じ頁の代役の受領票で確認した記録": len(alternate),
        "回答を直接参照する記録": root_count, "全記録": len(first.keys() | second.keys()),
        "回答を外した側で増加": len(second.keys() - first.keys()), "回答を外した側で減少": len(first.keys() - second.keys()),
        "変更記録": len(delta), "依存する変更記録": len(delta & expected),
        "依存外の変更記録": len(unrelated), "依存外の変更記録の番号": sorted(unrelated),
        "不変記録": len((first.keys() | second.keys()) - delta), "実行時刻または所要秒だけの差": len(timing),
        "回答ありの頁数": len(a), "回答なしの頁数": len(b), "変更頁": len(pages),
        "回答対象外の変更頁": len(pages - target_pages), "実行時刻または所要秒だけの頁差": len(timing_pages),
        "依存先だけが変わった": bool(root_count and delta and not unrelated and not (pages - target_pages)),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("baseline", type=Path, help="通常の入口でS0/S1を保存したフォルダー（読取専用）")
    parser.add_argument("answers", type=Path)
    parser.add_argument("metrics", type=Path, help="新しい小型JSON。比較用の大きい結果は自動で片付ける")
    parser.add_argument("--question")
    args = parser.parse_args()
    baseline = args.baseline.resolve()
    if args.metrics.exists():
        raise FileExistsError("出力先には新しい測定名を指定してください")
    fixture = json.loads(args.answers.read_text())
    with stage_io():
        with_answer = pipeline.read_json(baseline / "S1.json")
        if with_answer["原本の指紋"] != fixture.get("原本の指紋"):
            raise ValueError("回答集が通常測定の原図と一致しません")
        number = select_question(with_answer, fixture, args.question)
        if not number:
            result = {"状態": "未測定", "理由": "第1段に採用された用意済みの人の回答が0件"}
        else:
            del fixture["人への問い"][number]
            with tempfile.TemporaryDirectory(dir=args.metrics.parent, prefix=".s1-compare-") as temp:
                out = Path(temp)
                intake = pipeline.read_json(baseline / "S0.json")
                for n in filter(None, ("S0.json", "S8-答える相手.json", intake.get("受付の写し"), intake.get("受付した資料"))):
                    link_input(out, baseline, n)
                answers = out / "answers.json"
                answers.write_text(json.dumps(fixture, ensure_ascii=False))
                command = [sys.executable, str(Path(__file__).with_name("run_all.py")),
                           str(args.pdf), "-", str(out), "--stage", "S1", "--mock", "normal", "--answers", str(answers)]
                status = subprocess.run(command).returncode
                if not (out / "S1.json").is_file():
                    raise RuntimeError(f"通常入口が第1段を保存しませんでした。終了値 {status}")
                without = pipeline.read_json(out / "S1.json")
                if with_answer["上流の版"] != without["上流の版"] or with_answer["原本の指紋"] != without["原本の指紋"]:
                    raise ValueError("原図または受付の版が一致しません")
                result = {**compare(with_answer, without, number), "原図と受付の版": "一致",
                          "入力した回答の変更": 1, "第1段の終了値": status, "第1段の門": without["gate"]["門"],
                          "比較の範囲": "第1段の記録と頁。実行時刻・所要秒以外の項目を比較"}
    with args.metrics.open("x") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    print(json.dumps({k:v for k,v in result.items() if k != "依存外の変更記録の番号"}, ensure_ascii=False))
    return 0 if result.get("依存先だけが変わった") and result.get("第1段の終了値") == 0 else 1


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
