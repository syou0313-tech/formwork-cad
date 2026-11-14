"""同じ退避を既存の隔離再計算へ2回渡し、公開版と候補を部材別に比べる。

数量の比較自体は completion-condition-1/run_condition1.py を再利用する。
公開DBは読まず、渡された退避だけを戻す。結果に案件総数と除外理由を残す。
"""
import argparse
from contextlib import contextmanager
import datetime
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import signal
import uuid

HERE = Path(__file__).resolve().parent
SOURCE = HERE.parent / "completion-condition-1/run_condition1.py"


class ComparisonStopped(BaseException):
    """通信処理のexcept Exceptionに吸収させず、後始末まで伝える中断。"""


@contextmanager
def comparison_guard(private, seconds):
    """二重起動を拒否し、期限や中断でも専用環境の後始末を通す。"""
    private.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (private / "regression.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("別の比較が実行中です。二重起動しません") from error
        stopping = {"cleaning": False, "signal": None}

        def stop(number, _frame):
            stopping["signal"] = number
            if not stopping["cleaning"]:
                raise ComparisonStopped(f"比較を中断して専用環境を片付けます: {signal.Signals(number).name}")

        old_handlers = {number: signal.signal(number, stop)
                        for number in (signal.SIGALRM, signal.SIGTERM, signal.SIGINT)}
        signal.alarm(seconds)
        try:
            yield stopping
        finally:
            signal.alarm(0)
            for number, handler in old_handlers.items():
                signal.signal(number, handler)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("--dump", type=Path, required=True)
    parser.add_argument("--result", default="live-regress-result.json")
    parser.add_argument("--timeout-seconds", type=int, default=10800)
    args = parser.parse_args()
    assert args.timeout_seconds > 0
    private = Path.home() / "backups/formwork-cad/after-v19-deploy"
    with comparison_guard(private, args.timeout_seconds) as stopping:
        compare(args, private, stopping)


def compare(args, private, stopping):
    spec = importlib.util.spec_from_file_location("after_v19_regression", SOURCE)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    commits = [runner.sh(["git", "-C", str(runner.WORKTREE), "rev-parse", ref]) for ref in (args.old, args.new)]
    runner.DUMP = args.dump.resolve(strict=True)
    runner.RESULT = HERE / args.result
    assert not runner.RESULT.exists(), "既存の比較を上書きしない。--resultで別名を指定する"
    runner.PRIVATE = private / "regression"
    assert not runner.PRIVATE.exists() or not any(runner.PRIVATE.iterdir()), \
        "比較明細の保存先に既存記録がある。先の記録を保全し、別実行の保存先と反映入口を揃えてから実行する"
    runner.FORCE_FULL = set(runner.FORCE_FULL) | {"regression"}
    runner.SCRATCH = private / ("regression-" + uuid.uuid4().hex[:8])
    runner.STATE = runner.SCRATCH / "state.json"
    prefix = "fwc1-avreg-" + uuid.uuid4().hex[:8]
    runner.N = {key: prefix + "-" + key for key in runner.N}
    runner.NET = prefix + "-net"
    # 強制終了でロックが解放されても、残った容器を見ずに別の比較を始めない。
    # 失敗時の再実行は、この開始記録と専用資源を主担当が照合・保全してから行う。
    start_record = private / "regression-start.json"
    with start_record.open("x") as handle:
        json.dump({"pid": os.getpid(), "started_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   "commits": commits, "dump": str(runner.DUMP), "result": str(runner.RESULT),
                   "scratch": str(runner.SCRATCH), "containers": runner.N, "network": runner.NET,
                   "timeout_seconds": args.timeout_seconds}, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    inventories, successes, image_ids = {}, {}, {}
    for commit in commits:
        try:
            runner.up(commit)
            image_ids[commit[:7]] = runner.load_state()["image_ids"]
            rows = json.loads(runner.psql("""
                SELECT coalesce(json_agg(x), '[]'::json) FROM (
                  SELECT p.id, p.organization_id IS NOT NULL AS has_organization,
                    count(m.id) FILTER (WHERE NOT coalesce(m.is_deleted, false)) AS members
                  FROM projects p LEFT JOIN floors f ON f.project_id = p.id
                    LEFT JOIN members m ON m.floor_id = f.id GROUP BY p.id ORDER BY p.id
                ) x
            """))
            runner.write_private(runner.SCRATCH / f"inventory-{commit[:7]}.json", rows)
            inventories[commit[:7]] = {
                "total_projects": len(rows),
                "compared_projects": sum(row["has_organization"] and row["members"] > 0 for row in rows),
                "excluded_no_members": sum(row["members"] == 0 for row in rows),
                "excluded_no_organization_with_members": sum(not row["has_organization"] and row["members"] > 0 for row in rows),
            }
            runner.run("regression")
            record = json.loads((runner.PRIVATE / f"product-regression-{commit[:7]}.json").read_text())["record"]
            projects = record["projects"]
            assert len(projects) == inventories[commit[:7]]["compared_projects"]
            assert projects and all(item.get("final_status") == "COMPLETED" and
                item.get("result_status") == "success" and item.get("forced_full_calculation") is True
                and not item.get("has_error") for item in projects.values()), \
                "一部更新・失敗・未完了を、正常な数量比較に使わない"
            successes[commit[:7]] = len(projects)
        finally:
            # 後始末の途中では中断を保留し、専用容器・網を回収してから失敗を返す。
            stopping["cleaning"] = True
            try:
                runner.down()
            finally:
                stopping["cleaning"] = False
            if stopping["signal"] is not None:
                raise ComparisonStopped("比較の期限または中断を受け、専用環境を片付けました")
        state = runner.load_state()
        assert state["down"]["public_unchanged"] and state["down"]["image_unchanged"]
        assert not state["down"]["containers_left"] and not state["down"]["networks_left"]
        runner.STATE.rename(runner.SCRATCH / f"state-{commit[:7]}.json")
    assert len({json.dumps(value, sort_keys=True) for value in inventories.values()}) == 1
    assert len({json.dumps(value, sort_keys=True) for value in image_ids.values()}) == 1
    runner.regress(*commits)
    report = json.loads(runner.RESULT.read_text())
    report["inventory_by_commit"] = inventories
    report["successful_calculations_by_commit"] = successes
    report["all_result_success"] = True
    report["all_forced_full_calculation"] = True
    report["image_ids_by_commit"] = image_ids
    report["private_detail"] = str(runner.PRIVATE / "regression-detail.json")
    report["isolated_run_directory"] = str(runner.SCRATCH)
    report["start_record"] = str(start_record)
    report["timeout_seconds"] = args.timeout_seconds
    runner.RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    assert report["regression"]["changed_members"] == 0, "数量の差があるため、記録を残して停止します"
    print(json.dumps({"result": str(runner.RESULT), "inventory": inventories,
                      "changed_members": report["regression"]["changed_members"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
