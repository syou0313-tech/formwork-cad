#!/usr/bin/env python3
"""幹の済の記録を、コミット・対象試験・測定履歴と照合する。"""
import argparse
import json
import math
import re
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_EVEN
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[3]
AUTORUN = Path.home() / ".claude/autorun"
HISTORY = "docs/verification/answer-shelf/results/history.jsonl"
RUNNER = "docs/verification/completion-condition-1/run_ci_backend.py"
JST = timezone(timedelta(hours=9))
NUMBER = r"-?[0-9][0-9,]*(?:\.[0-9]+)?"
HOLD_TEST = "docs/verification/answer-shelf/test_hold_dependency.py"
HOLD_TOOL = "docs/verification/answer-shelf/hold_dependency.py"
PICKUP = "backend/src/services/watches/pickup.py"
DOC_TESTS = {
    HOLD_TEST,
    "docs/verification/golden-figures/test_golden_score.py",
    "docs/verification/answer-shelf/test_confirm_as_read.py",
}


def git(*args):
    return subprocess.check_output(["git", "-C", str(ROOT), *args], text=True)


def ancestor(commit, tip):
    result = subprocess.run(["git", "-C", str(ROOT), "merge-base", "--is-ancestor", commit, tip])
    if result.returncode > 1:
        result.check_returncode()
    return result.returncode == 0


def stated_commits(done):
    return re.findall(r"\b[0-9a-f]{7,40}\b", done.splitlines()[0]) if done else []


def time_at(value, default_zone):
    dt = datetime.fromisoformat(value)
    return dt if dt.tzinfo else dt.replace(tzinfo=default_zone)


def eligible(record, start, end):
    at = time_at(record["at_utc"], timezone.utc)
    return (start is None or start <= at) and at <= end


def number(value):
    return Decimal(str(value).replace(",", ""))


def differences(stated, recorded):
    if recorded is None:
        return "履歴に項目なし"
    return "一致" if stated == number(recorded).quantize(stated, rounding=ROUND_HALF_EVEN) else "不一致"


def measurement_rows(line, records):
    rows = []

    def compare(label, shown, actual):
        claimed = number(shown)
        displayed = "—" if actual is None else str(actual)
        rows.append((label, differences(claimed, actual), f"済 {claimed} ／ 履歴 {displayed}"))

    golden_pattern = (rf"黄金の図の組 正しく読めた ({NUMBER})／({NUMBER})（({NUMBER})%）"
                      rf"・黙って落とした ({NUMBER})・誤って言い切った ({NUMBER})(?:（上限）)?")
    golden = re.match(golden_pattern, line)
    if golden:
        count, targets, ratio, dropped, false = golden.groups()
        history = next((row["golden"] for row in reversed(records)
                        if row.get("mode") == "golden" and row.get("golden")), {})
        total = history.get("targets")
        share = history.get("correct_ratio")
        correct = history.get("correct")
        if correct is None and share is not None and total:
            # 履歴は 4 桁丸め。候補が一つに定まる場合だけ件数を復元する。
            share = number(share)
            half_step = Decimal("0.00005")
            low = math.ceil((share - half_step) * total)
            high = math.floor((share + half_step) * total)
            if low == high:
                correct = low
        compare("正しく読めた件数", count, correct)
        compare("対象の値の件数", targets, total)
        compare("正しく読めた割合（%）", ratio, number(share) * 100 if share is not None else None)
        compare("黙って落とした件数", dropped, history.get("silent_drop"))
        compare("誤って言い切った件数", false, history.get("false_assert"))
        line = line[golden.end():].removeprefix("／")

    cases = {}
    for record in records:
        for case in record.get("cases", []):
            key = case.get("case", "")
            if re.fullmatch(r"[a-z-]+-reimport-\d{8}-no-answers", key) and case.get("answer"):
                cases[key] = case
    # 現行の済の書式は構造図一式、その次にもう一方の案件。
    groups = [[value for key, value in cases.items() if key.startswith("structural-set-")],
              [value for key, value in cases.items() if not key.startswith("structural-set-")]]
    first, second = [group[0] if len(group) == 1 else {} for group in groups]

    rate_pattern = rf"[^・／]+? ({NUMBER})%（不足 ({NUMBER})㎡）"
    rate = re.match(rf"人の答えを入れない率 {rate_pattern}・{rate_pattern}", line)
    if rate:
        for index, (case, shown, shortage) in enumerate(zip((first, second), rate.groups()[::2], rate.groups()[1::2]), 1):
            answer = case.get("answer", {})
            ratio = answer.get("ratio")
            compare(f"案件 {index} の答えなしの割合（%）", shown, number(ratio) * 100 if ratio is not None else None)
            compare(f"案件 {index} の不足（㎡）", shortage, answer.get("shortfall_m2"))
        line = line[rate.end():].removeprefix("／")

    labels = ("判断表", "拾う物の一覧", "行き先の無い頁", "図面の頁と位置までたどれる部材", "印の付かない差")
    for section in re.split(r"／(?=[^0-9])", line) if line else []:
        pages = re.fullmatch(rf"行き先の無い頁 [^／・]+? ({NUMBER})／({NUMBER})・[^／・]+? ({NUMBER})／({NUMBER})", section)
        gap = re.fullmatch(rf"印の付かない差 ({NUMBER})㎡・({NUMBER})㎡", section)
        if pages:
            for index, (case, missing, total) in enumerate(zip((first, second), pages.groups()[::2], pages.groups()[1::2]), 1):
                ledger = case.get("self_flagged", {}).get("pickup", {}).get("pages", {})
                compare(f"案件 {index} の行き先の無い頁", missing, ledger.get("unsettled"))
                compare(f"案件 {index} の頁数", total, ledger.get("pages"))
        elif gap:
            for index, (case, shown) in enumerate(zip((first, second), gap.groups()), 1):
                totals = case.get("line_gaps", {}).get("totals", {})
                compare(f"案件 {index} の印の付かない差（㎡）", shown, totals.get("unmarked_m2"))
        else:
            # 未対応の指標も表に残す。案件名など元の自由記述は表示しない。
            label = next((name for name in labels if section.startswith(name)), "測定行の残り")
            claimed = "、".join(re.findall(NUMBER, section))
            rows.append((label, "履歴に項目なし", f"済 {claimed or '数値なし'} ／ 履歴 —"))
    return rows


def measurement_pairs(records, start, stamps=()):
    """同じ案件・測定モードを結び、指定された測定回を優先する。"""
    if start is None:
        return []
    groups = {}
    for record in sorted(records, key=lambda row: time_at(row["at_utc"], timezone.utc)):
        for case in record.get("cases", []):
            groups.setdefault((case["case"], record.get("mode")), []).append((record, case))
    pairs = []
    for group in groups.values():
        before = [entry for entry in group if time_at(entry[0]["at_utc"], timezone.utc) < start]
        after = [entry for entry in group if time_at(entry[0]["at_utc"], timezone.utc) >= start]
        if not after:
            continue
        baseline = before[-1] if before else after[0]
        for final in after if stamps else after[-1:]:
            if final is not baseline and (not stamps or final[0].get("stamp") in stamps):
                pairs.append((baseline[0], final[0], baseline[1], final[1]))
    return pairs


def paired_measurement_rows(line, records, start, comparisons):
    """対象の測定回を明記した前後比較を照合する。"""
    run_list = re.search(r"（answer-shelf runs ((?:\d{8}T\d{6}Z・)*\d{8}T\d{6}Z)([^）]*)）$", line)
    if not run_list:
        return None
    claims = line[:run_list.start()]
    stamps = run_list[1].split("・")
    ratios = re.findall(rf"(?:^|・)([^・]+?) 比(?:（[^）]*）)?[ 	]*({NUMBER})% → ({NUMBER})%", claims)
    if len(ratios) != len(stamps) or len(set(stamps)) != len(stamps):
        return [("前後の測定", "未検証", "割合と測定回の対応を確認できない")]

    def compare(label, shown, old, new):
        expected = [number(value) for value in shown]
        actual = [old, new]
        statuses = [differences(value, observed) for value, observed in zip(expected, actual)]
        status = ("不一致" if "不一致" in statuses else
                  "未測定" if None in actual else "一致")
        display = " → ".join(str(value) if value is not None else "未測定" for value in actual)
        delta = f"・差 {number(new) - number(old)}" if None not in actual else ""
        rows.append((label, status, f"済 {expected[0]} → {expected[1]} ／ 履歴 {display}{delta}"))

    rows = []
    pairs = measurement_pairs(records, start, stamps)
    provisional = {}
    for index, ((name, low, high), stamp) in enumerate(zip(ratios, stamps), 1):
        label = f"案件 {index}"
        matches = [pair for pair in pairs if pair[1]["stamp"] == stamp]
        if len(matches) != 1:
            rows.append((label, "未検証", "同じ案件・測定方法の前後行を一意に確認できない"))
            continue
        before, after, old, new = matches[0]
        rows.append((f"{label} の測定回", "一致", f"{before['stamp']} → {after['stamp']}"))
        answers = [case.get("answer", {}) for case in (old, new)]
        compare(f"{label} の割合（%）", (low, high),
                *(number(a["ratio"]) * 100 if a.get("ratio") is not None else None for a in answers))
        shortages = [a.get("shortfall_m2") for a in answers]
        if None not in shortages:
            rows.append((f"{label} の不足（㎡）", "一致",
                         f"履歴 {shortages[0]} → {shortages[1]}・差 {number(shortages[1]) - number(shortages[0])}"))
        escaped = re.escape(name)
        for title, key, section in (("未計算の件数", "no_value", claims.split("・戻った部材", 1)[0]),
                                    ("印の付かない差（㎡）", "unmarked_m2", claims.partition("印の付かない差 ")[2])):
            found = re.search(rf"{escaped} ({NUMBER}) → ({NUMBER})", section)
            if found:
                values = [case.get("members", {}) if key == "no_value" else
                          case.get("line_gaps", {}).get("totals", {}) for case in (old, new)]
                compare(f"{label} の{title}", found.groups(), *(value.get(key) for value in values))
        if "・hold_dependency.py" in run_list[2]:
            provisional[name] = comparisons(label, before, after, old, new, rows)

    imported = re.search(rf"取込の道の誤って言い切った ({NUMBER}) → ({NUMBER})", claims)
    if imported:
        readings = [(time_at(row["at_utc"], timezone.utc), row["golden"]["import"]["false_assert"])
                    for row in records if row.get("golden", {}).get("import", {}).get("false_assert") is not None]
        before = [value for at, value in readings if start is not None and at < start]
        after = [value for at, value in readings if start is not None and at >= start]
        compare("取込の道の誤って言い切った件数", imported.groups(),
                before[-1] if before else None, after[-1] if after else None)
    hold = re.search(rf"戻った部材のうち.*?）({NUMBER})（([^）]+) は全部 仮）", claims)
    if hold:
        expected = [(name, count) for name, count in re.findall(rf"([^・（）]+?) ({NUMBER})", hold[2])]
        for index, (name, _, _) in enumerate(ratios, 1):
            count = dict(expected).get(name)
            observed = provisional.get(name)
            if count is not None and observed is not None:
                for title, stated, actual in (("仮で戻った件数", count, observed[0]),
                                             ("食い違いに接し確定で戻った件数", hold[1], observed[1])):
                    rows.append((f"案件 {index} の{title}", differences(number(stated), actual),
                                 f"済 {stated} ／ 写し {actual}"))
    return rows


def changed_tests(commit):
    paths = git("diff-tree", "--root", "--no-commit-id", "--name-only", "--diff-filter=ACMRT",
                "-r", commit).splitlines()
    return [path for path in paths if re.search(r"(?:^|/)(?:test_[^/]+\.py|[^/]+\.(?:test|spec)\.[^/]+)$", path)]


def compare_snapshots(commit, label, before, after, old, new, rows):
    paths = []
    for record, case in ((before, old), (after, new)):
        stamp, ref, key = record["stamp"], record["commit"][:7], case["case"]
        if not re.fullmatch(r"\d{8}T\d{6}Z", stamp) or not re.fullmatch(r"[a-z0-9_-]+", key):
            rows.append((f"{label} の写し", "未検証", "写しの識別子が不正"))
            return None
        paths.append(Path.home() / "backups/formwork-cad/answer-shelf/snapshots" /
                     key / f"after-calc-{stamp}-{ref}.sql.gz")
    if not all(path.is_file() for path in paths):
        rows.append((f"{label} の写し", "未検証", "前後の写しを確認できない"))
        return None

    with TemporaryDirectory(prefix="formwork-independent-hold-") as directory:
        snapshot = Path(directory)
        for path in (HOLD_TOOL, PICKUP):
            target = snapshot / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(git("show", f"{commit}:{path}"), encoding="utf-8")
        result = subprocess.run([sys.executable, "-IB", HOLD_TOOL, *paths], cwd=snapshot,
                                capture_output=True, text=True)
        # 道具の出力には個別の部材情報があるため、必要な集計だけを表示する。
        try:
            leaks = json.loads(result.stdout)["returned_calculated_touching_or_unshaped"]
        except (ValueError, KeyError):
            rows.append((f"{label} の写し", "未検証", f"依存の確認 終了値 {result.returncode}"))
            return None
        if result.returncode not in (0, 1):
            rows.append((f"{label} の写し", "未検証", f"依存の確認 終了値 {result.returncode}"))
            return None
        # 道具の接続別集計から外れる食い違いの当事者も、状態の集計に含める。
        count = subprocess.run(
            [sys.executable, "-IB", "-c",
             """import sys
from pathlib import Path

sys.path.insert(0, str(Path(sys.argv[1]).parent))
from hold_dependency import read_snapshot, status

before, after = map(read_snapshot, map(Path, sys.argv[2:]))
print(sum(key in before and status(before[key]) == "excluded" and status(member) == "provisional"
          for key, member in after.items()))
""",
             HOLD_TOOL, *paths], cwd=snapshot, capture_output=True, text=True)
    if count.returncode or not count.stdout.strip().isdigit():
        rows.append((f"{label} の写し", "未検証", f"状態の確認 終了値 {count.returncode}"))
        return None
    rows.append((f"{label} の写し", "一致" if result.returncode == 0 else "不一致",
                 f"依存の確認 終了値 {result.returncode}・写し 2 件"))
    return int(count.stdout), leaks


def script_result(path, code, stdout, stderr):
    if path == HOLD_TEST:
        passed = len(re.findall(r"^ok test_\w+$", stdout, re.M))
        return ("合格" if code == 0 and passed else "不合格", f"終了値 {code}・{passed} 件")
    count = re.search(r"Ran (\d+) tests?\b", stderr)
    passed = code == 0 and count and int(count[1]) and re.search(r"^OK$", stderr, re.M)
    return ("合格" if passed else "不合格",
            f"終了値 {code}・{count[1] + ' 件' if count else '件数不明'}")


def run_tests(label, commit, paths):
    backend = [p for p in paths if re.fullmatch(r"backend/tests/[\w./-]+\.py", p)]
    docs = [p for p in paths if p in DOC_TESTS]
    rows = [(f"試験 {p}", "未検証", "実行方法の登録なし") for p in paths if p not in backend + docs]
    if not (backend or docs):
        return rows
    with TemporaryDirectory(prefix="formwork-independent-") as directory:
        snapshot = Path(directory)
        archive = snapshot / "snapshot.tar"
        with archive.open("wb") as handle:
            subprocess.run(["git", "-C", str(ROOT), "archive", commit], stdout=handle, check=True)
        subprocess.run(["tar", "-xf", str(archive), "-C", directory], check=True)
        if HOLD_TEST in docs and not all((snapshot / path).is_file() for path in (HOLD_TOOL, PICKUP)):
            rows.append((f"試験 {HOLD_TEST} ({commit[:7]})", "未検証", "一時コピーに依存ファイルなし"))
            docs.remove(HOLD_TEST)
        # 隔離試験の既存ランナーは履歴を記録するため、書き込み先も一時コピー内にする。
        subprocess.run(["git", "init", "-q", directory], check=True)
        (snapshot / ".git/HEAD").write_text(commit + "\n", encoding="utf-8")
        (snapshot / ".git/objects/info/alternates").write_text(
            git("rev-parse", "--path-format=absolute", "--git-path", "objects").strip() + "\n",
            encoding="utf-8",
        )
        subprocess.run(["git", "-C", directory, "read-tree", commit], check=True)
        commands = []
        if backend:
            commands.append(("隔離の対象試験", [sys.executable, "-B", RUNNER, label,
                                                *[p.removeprefix("backend/") for p in backend]]))
        commands.extend((p, [sys.executable, "-IB", p]) for p in docs)
        for name, command in commands:
            if name != HOLD_TEST:
                command = ["bash", str(AUTORUN / "heavy-yield.sh"), *command]
            result = subprocess.run(command, cwd=directory, capture_output=True, text=True)
            code = result.returncode
            if code == 75:
                rows.append((f"試験 {name} ({commit[:7]})", "未検証", "終了値 75・待ち時間の上限"))
                continue
            if name == "隔離の対象試験" and code == 0:
                lines = result.stdout.splitlines()
                report = json.loads(lines[-1]) if lines else {}
                code = report.get("exit_code")
                summary = report.get("summary_line") or "件数不明"
                clean = report.get("cleaned") is True
                status = "合格" if code == 0 and clean and re.search(r"\b[1-9]\d* passed\b", summary) and "skipped" not in summary else "不合格"
                detail = f"終了値 {code}・{summary.strip('= ')}・隔離容器の後片付け {'済' if clean else '未確認'}"
            else:
                status, detail = script_result(name, code, result.stdout, result.stderr)
            rows.append((f"試験 {name} ({commit[:7]})", status, detail))
    return rows


def check(task_id, assigned_override):
    board = json.loads((AUTORUN / "board/tasks.json").read_text(encoding="utf-8"))
    tasks = board if isinstance(board, list) else board["tasks"]
    task = next((item for item in tasks if item["id"] == task_id), None)
    if task is None or task.get("status") != "done":
        return [("板", "未検証", "済の作業を指定する")]
    done = (AUTORUN / f"state/formwork/logs/board-done-{task_id}.txt").read_text(encoding="utf-8")
    refs = stated_commits(done)
    if not refs:
        return [("コミット", "未検証", "済の記録の先頭行にコミットがない")]
    tip = git("rev-parse", "refs/heads/feat/wall-bands").strip()
    commits = []
    rows = []
    for ref in dict.fromkeys(refs):
        resolved = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--verify", "--quiet",
                                   f"{ref}^{{commit}}"], capture_output=True, text=True)
        commit = resolved.stdout.strip()
        if resolved.returncode or not ancestor(commit, tip):
            rows.append((f"コミット {ref}", "不一致", "幹の履歴で確認できない"))
            continue
        rows.append((f"コミット {ref}", "一致", "feat/wall-bands に含まれる"))
        if commit not in commits:
            commits.append(commit)
    if not commits or not commits[0].startswith(refs[0]):
        return rows
    primary = commits[0]
    if any(not ancestor(commit, primary) for commit in commits[1:]):
        return rows + [("関連コミット", "不一致", "済のコミットの履歴に含まれない")]

    assigned = task.get("assigned_at") or assigned_override
    start = time_at(assigned, JST) if assigned else None
    end = time_at(task["done_at"], JST)
    if start is None:
        rows.append(("割り当て時刻", "未検証", "板に記録なし。以下の数値照合は暫定"))
    elif start > end:
        return rows + [("割り当て時刻", "不一致", "済の時刻より後")]
    else:
        rows.append(("割り当て時刻", "一致", start.isoformat()))

    measurement = re.findall(r"^測定[:：][ \t]*(\S.*)$", done, flags=re.M)
    if len(measurement) != 1:
        rows.append(("測定行", "未検証", f"測定行が {len(measurement)} 件"))
    else:
        source = f"{primary}:{HISTORY}"
        exists = subprocess.run(["git", "-C", str(ROOT), "cat-file", "-e", source],
                                capture_output=True).returncode == 0
        history = git("show", source) if exists else ""
        candidates = []
        before_assignment = []
        paired = "（answer-shelf runs " in measurement[0]
        invalid = 0
        for line in history.splitlines():
            if not line.strip():
                continue
            try:
                record = json.loads(line, parse_float=Decimal)
                ref = record.get("commit", "")
                if not eligible(record, None if paired else start, end) or not re.fullmatch(r"[0-9a-f]{7,40}", ref):
                    continue
                if ancestor(ref, primary):
                    target = candidates if eligible(record, start, end) else before_assignment
                    target.append(record)
            except (AttributeError, KeyError, TypeError, ValueError, subprocess.CalledProcessError):
                invalid += 1
        if invalid:
            rows.append(("履歴の読み取り", "未検証", f"形式またはコミットを確認できない行 {invalid} 件"))
        candidates.sort(key=lambda row: time_at(row["at_utc"], timezone.utc))
        rows.append(("測定履歴", "一致" if candidates and start else "未検証",
                     f"{len(candidates)} 行（済のコミットに保存された履歴・対象時刻・祖先で選別）"))
        before_assignment.sort(key=lambda row: time_at(row["at_utc"], timezone.utc))
        measured = paired_measurement_rows(
            measurement[0], before_assignment + candidates, start,
            lambda *args: compare_snapshots(primary, *args),
        )
        if measured is None:
            measured = measurement_rows(measurement[0], candidates)
        for label, status, detail in measured:
            rows.append((label, "暫定一致" if start is None and status == "一致" else status, detail))

    tested = 0
    # 先頭の済コミットで試験が追加・変更された場合はその版を実行する。
    # 記録が明示する関連コミットにも対象試験がある場合は、それぞれの版を使う。
    for commit in commits:
        paths = changed_tests(commit)
        if paths:
            rows.extend(run_tests(task_id.replace("-", ""), commit, paths))
            tested += len(paths)
    if not tested:
        rows.append(("対象試験", "未検証", "記録に明示されたコミットに変更済みの試験なし"))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", help="板の作業 ID")
    parser.add_argument("--assigned-at", help="板に欠けている割り当て時刻を一次記録から指定（ISO 8601、時差なしは日本時間）")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]*", args.task):
        parser.error("作業 ID は英数字とハイフンで指定")
    try:
        rows = check(args.task, args.assigned_at)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        rows = [("入力または実行", "未検証", f"照合に失敗（{type(error).__name__}）")]
    print(f"作業 {args.task}\n\n| 項目 | 判定 | 根拠 |\n| --- | --- | --- |")
    for row in rows:
        print("| " + " | ".join(part.replace("|", "\\|") for part in row) + " |")
    return int(any(status not in {"一致", "合格"} for _, status, _ in rows))


if __name__ == "__main__":
    sys.exit(main())
