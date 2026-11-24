#!/usr/bin/env python3
"""C7 本体への統合と反映の予行（2026-11-21）。公開環境の最新の退避を隔離環境へ復元し、公開中の版 → 今の枝 → 公開中の版
（戻す）→ 今の枝、と API と処理担当のコードを入れ替えて、次を確かめる。

1. どの版の起動でも DB の移行の版（alembic）が変わらない（今の枝に新しい移行が無い）。
2. 反映しただけ（再計算しない）では、DB の全部の表の中身が変わらない（起動・帳票の出力が何も書かない）。
3. 反映しただけでは、全部の案件の帳票（Excel・PDF）の数量が変わらない。変わった文の行は非公開の置き場に残し、
   ここでは案件ごとの件数と、数字を含む行の件数だけを出す（文の差は「反映後に顧客の画面で変わる所」として読む）。
   Excel に別紙を足す版は、段の置き場（結果と同じ場所）の added-sheets.json に増える別紙の名前を反映の前に書き、準備の 1 枚
   （README.md）にも書く。その時の Excel は「前からある別紙は全セル同じ・並びも同じ・増えたのは書いた別紙だけ」で判定する
   （2026-11-24 答 C-018。PDF と、戻した後の Excel の判定は変えない）。
4. 戻す（公開中の版のコードに戻して起動し直す）と、表も帳票も最初と同じになる。
5. 今の枝の API → Redis → 処理担当の往復（基準の 157 部材の案件の再計算を HTTP で頼み、終わるまで待つ）。
   これは写しの数量を変える（今の計算の版で数え直す）ので、最後に行う。変わった部材の数は C8 の材料として残す。

DB の移行を含む版（段の deploy-plan.json に MIGRATIONS がある時・2026-11-25）は、移行が無いことの代わりに次を確かめる。
 (a) DB の版が、新しい版の起動で NEW_SCHEMA へ上がり、戻し（移行のファイルを残して前の版を起こす → alembic downgrade →
     ファイルを外して起こし直す）で SCHEMA へ下がり、もう一度の反映でまた上がる。
 (b) 表の中身は、MIGRATION_TABLES に書いた列と足した表のほかは変わらない。
 (c) SAME_SQL（移行の前と後で同じ答えになる確かめ）・POST_SQL（移行の後の期待）が合う。反映の道具も同じ物を使う。
 (d) PROBE（段の置き場の試し。合成の利用者だけ）が、前の版で作った通行証が続くことなどを HTTP で確かめる。
 PROBE は表を書くので、どの段でも表と帳票の比べの後に流し、次の段は流した後の表を基準にする。

保存した文で判定だけをやり直す: python3 rehearsal.py recheck
使い方: flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 rehearsal.py <公開中の commit> <今の commit> [退避]
退避を省くと ~/backups/formwork-cad/ の一番新しい formwork_dev_*.sql.gz（毎日 12:00 の退避）を使う。
公開中のスタック（formwork-*-dev）には触れない。隔離の網は --internal。AI のキーは空。部材・案件の名前と帳票の文は
非公開の置き場（PRIVATE・権限 700）にだけ書き、この場所の結果（rehearsal-result.json）には件数と合否だけを書く。
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from migration_plan import fingerprint  # noqa: E402


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


E = load("engine", HERE.parent / "completion-condition-1" / "run_condition1.py")
X = load("export_check", HERE.parent / "2026-11-14-integrate" / "export_check.py")
E.PREFIX = "fwc7-"
E.NET = E.PREFIX + "net"
E.N = {k: E.PREFIX + k for k in ("db", "redis", "api", "worker")}
# 別の段（C4 など）から流す時は、非公開の置き場と結果の置き場を変える（2026-11-22 C4。既定は C7 のまま）
PRIVATE = Path(os.environ.get("FW_REHEARSAL_PRIVATE") or Path.home() / "backups/formwork-cad/c7-deploy-prep")
E.PRIVATE = PRIVATE
E.SCRATCH = PRIVATE / "scratch"
E.STATE = E.SCRATCH / "state.json"
E.RESULT = E.SCRATCH / "engine-result.json"  # 条件 1 の記録を片付けが書き換えないように
E.UPLOADS = None
RESULT = Path(os.environ.get("FW_REHEARSAL_RESULT") or HERE / "rehearsal-result.json")
BASE_PROJECT = E.P["45e3180f"]  # 基準の 157 部材（往復の確かめに使う）
DECIMAL = re.compile(r"\d[\d,]*\.\d+")


def tables():
    return E.psql("select format('%I.%I', schemaname, tablename) from pg_tables "
                  "where schemaname not in ('pg_catalog','information_schema') order by 1").splitlines()


PLAN = {}  # 移行を含む段だけ、main が段の deploy-plan.json を入れる


def row_text(table):
    """行の文字。移行が変えると書いた列のある表は、その列を除いた jsonb で比べる"""
    columns = (PLAN.get("MIGRATION_TABLES") or {}).get("changed", {}).get(table)
    if not columns:
        return "x::text"
    assert all(re.fullmatch(r"[a-z_]+", c) for c in columns)
    return "(to_jsonb(x) - array[" + ",".join(f"'{c}'" for c in columns) + "])::text"


def table_digests():
    """全部の表の行数と中身の指紋（行の文字の md5 を並べ替えてから md5）。行の順に依らない"""
    sql = "".join(f"select '{t}' || '|' || count(*) || '|' || md5(coalesce(string_agg(md5({row_text(t)}), '' "
                  f"order by md5({row_text(t)})), '')) from {t} x;\n" for t in tables())
    return {line.split("|")[0]: line.split("|", 1)[1] for line in E.psql(sql, timeout=1200).splitlines()}


def table_diff(a, b):
    return sorted(t for t in set(a) | set(b) if a.get(t) != b.get(t))


def restart(commit, state, keep_from=None):
    """API と処理担当を消し、指定の版のコードで起動し直す（イメージの入口 entrypoint.sh が DB の移行を流す）。
    keep_from を渡すと、その版の移行のファイルだけを残す（反映の道具の戻し方と同じ）"""
    for name in (E.N["worker"], E.N["api"]):
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=180)
    full = E.sh(["git", "-C", str(E.WORKTREE), "rev-parse", f"{commit}^{{commit}}"])
    src = E.SCRATCH / "src"
    subprocess.run(["rm", "-rf", str(src)], check=True)
    src.mkdir(mode=0o700)
    archive = subprocess.run(["git", "-C", str(E.WORKTREE), "archive", full, "backend"], capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(src)], input=archive.stdout, check=True)
    (src / "backend" / "uploads").mkdir(exist_ok=True)
    for name in PLAN.get("MIGRATIONS", []) if keep_from else []:
        (src / name).write_bytes(subprocess.run(["git", "-C", str(E.WORKTREE), "show", f"{keep_from}:{name}"],
                                                capture_output=True, check=True).stdout)
    alembic_before = E.psql("select version_num from alembic_version")
    started = time.monotonic()
    E.sh(E.base("2") + ["-d", "--name", E.N["api"], E.IMAGE, "uvicorn", "src.main:app", "--host", "0.0.0.0",
                        "--port", "8000"], timeout=120)
    E.guard()
    state["api_url"] = E.wait_health()
    api_seconds = round(time.monotonic() - started, 1)
    E.sh(E.base("3") + ["-d", "--name", E.N["worker"], E.IMAGE, "celery", "-A", "src.celery_app:celery_app", "worker",
                        "--loglevel=info", "--concurrency=2"])
    E.guard()
    for _ in range(180):
        logs = subprocess.run(["docker", "logs", E.N["worker"]], capture_output=True, text=True)
        if " ready." in logs.stdout + logs.stderr:
            break
        time.sleep(1)
    else:
        raise RuntimeError("worker not ready")
    worker_seconds = round(time.monotonic() - started, 1)
    ping = subprocess.run(["docker", "exec", E.N["api"], "celery", "-A", "src.celery_app:celery_app", "inspect", "ping",
                           "--timeout", "10"], capture_output=True, text=True, timeout=60)
    api_logs = subprocess.run(["docker", "logs", E.N["api"]], capture_output=True, text=True)
    return dict(commit=full, alembic_before=alembic_before,
                alembic_after=E.psql("select version_num from alembic_version"),
                migration_ran="Running upgrade" in api_logs.stdout + api_logs.stderr,
                api_healthy_seconds=api_seconds, worker_ready_seconds=worker_seconds,
                worker_ping_ok=ping.returncode == 0 and "pong" in ping.stdout)


def tokens():
    pids = E.psql("select id::text from projects where organization_id is not null order by 1").splitlines()
    code = E.TOKEN_CODE.replace("PROJECT_IDS", json.dumps(pids))
    auth = json.loads(E.sh(["docker", "exec", "-i", E.N["api"], "python", "-B", "-"], stdin=code).splitlines()[-1])
    return pids, {pid: auth["orgs"][auth["project_org"][pid]]["token"] for pid in pids}


def exports(label, url, pids, keys):
    """全部の案件の Excel と PDF を製品の API から出し、文を読んで非公開の置き場に残す"""
    out = PRIVATE / f"exports-{label}"
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    status, texts = {}, {}
    for pid in pids:
        names = []
        for kind, path in (("xlsx", "excel"), ("pdf", "pdf")):
            name = f"{pid[:8]}.{kind}"
            code, payload = E.call(url, keys[pid], "GET", f"/api/projects/{pid}/export/{path}", timeout=900)
            status[name] = code
            if code == 200:
                (out / name).write_bytes(payload)
                (out / name).chmod(0o600)
                names.append(name)
        if names:
            text = subprocess.run(
                ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--tmpfs", "/tmp",
                 "-v", f"{out}:/data:ro", "-i", "--entrypoint", "python", E.IMAGE, "-", *names],
                input=X.READ_FILES, capture_output=True, text=True, check=True).stdout
            texts.update(json.loads(text.splitlines()[-1]))
    E.write_private(out / "texts.json", texts)
    return status, texts


def compare_exports(label, old, new):
    """帳票の文の行を比べる。出力日の行（時刻）は比べない。PDF は頁の送りで行が動くので、行の並びでなく行の数え（多重集合）で
    比べる。数量の小数（例 12.34）が消えた・増えた数を別に数える。差の行は非公開に残し、ここでは件数だけを返す
    （2026-11-21 の 1 回目は出力日の時刻の差を「戻すと帳票が違う」と数えて落ちた）"""
    detail, summary = {}, {}
    for name in sorted(set(old) | set(new)):
        a, b = old.get(name), new.get(name)
        if a is None or b is None:
            summary[name] = {"missing_in": "old" if a is None else "new"}
            continue
        a = Counter(line for line in a if not line.startswith("出力日"))
        b = Counter(line for line in b if not line.startswith("出力日"))
        removed, added = sorted((a - b).elements()), sorted((b - a).elements())
        da = Counter(x for line in a.elements() for x in DECIMAL.findall(line))
        db = Counter(x for line in b.elements() for x in DECIMAL.findall(line))
        if removed or added:
            detail[name] = {"removed": removed, "added": added}
        summary[name] = {"lines_old": sum(a.values()), "lines_new": sum(b.values()), "removed": len(removed),
                         "added": len(added), "decimals_lost": sum((da - db).values()),
                         "decimals_gained": sum((db - da).values())}
    E.write_private(PRIVATE / f"export-diff-{label}.json", detail)
    return summary


def added_sheets():
    """反映の前に書いた「増える別紙」の名前。準備の 1 枚にも書かれていなければ止める（書かずに足した別紙を通さない）"""
    path = RESULT.parent / "added-sheets.json"
    if not path.exists():
        return []
    names = json.loads(path.read_text())
    readme = (RESULT.parent / "README.md").read_text()
    assert names and all(isinstance(n, str) and n in readme for n in names), "増える別紙が準備の 1 枚に書かれていない"
    return names


def compare_sheets(label, names):
    """前の版と新しい版の Excel の実ファイルを、別紙ごとに全セル比べる（openpyxl のある入れ物の中・読むだけ）"""
    done = subprocess.run(
        ["docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only", "--tmpfs", "/tmp",
         "-v", f"{PRIVATE}:/d:ro", "-v", f"{HERE}/compare_sheets.py:/compare_sheets.py:ro", "--entrypoint", "python", E.IMAGE,
         "/compare_sheets.py", "/d/exports-old", f"/d/exports-{label}", json.dumps(names, ensure_ascii=False)],
        capture_output=True, text=True, check=True)
    return json.loads(done.stdout.splitlines()[-1])


def quantities_unchanged(steps):
    """増える別紙を書いた版の Excel は別紙ごとの全セルの比べ、それ以外（PDF・戻した後・書いていない版）は小数の数えで判定する"""
    sheets = steps["new"].get("sheets_vs_old")
    ok = True
    for label in ("new", "rollback"):
        for name, item in steps[label]["exports_vs_old"].items():
            if item.get("missing_in"):
                ok = False
            elif sheets and label == "new" and name.endswith(".xlsx"):
                ok = ok and sheets["passed"] and sheets["detail"].get(name, {}).get("passed") is True
            else:
                ok = ok and not (item.get("decimals_lost") or item.get("decimals_gained"))
    return bool(ok)


def added_tables():
    """移行で増える表（DB の版の表も変わる）"""
    return sorted([*(PLAN.get("MIGRATION_TABLES") or {}).get("new", []), "public.alembic_version"])


def roll_back_schema():
    """反映の道具の戻し方と同じ: 移行のファイルを残した前の版が動いている所で、DB を前の版へ下げる"""
    down = subprocess.run(["docker", "exec", E.N["api"], "alembic", "downgrade", PLAN["SCHEMA"]], capture_output=True,
                          text=True, timeout=300)
    return {"exit_code": down.returncode, "schema_after": E.psql("select version_num from alembic_version")}


def sql_checks(kind):
    index = {"before": 1, "after": 2}
    if kind == "post":
        return {name: E.psql(sql) == expected for name, sql, expected in PLAN.get("POST_SQL", [])}
    return {item[0]: E.psql(item[index[kind]]) for item in PLAN.get("SAME_SQL", [])}


def judge_migration(steps):
    old, new = PLAN["SCHEMA"], PLAN["NEW_SCHEMA"]
    allowed = {"new": added_tables(), "new_again": added_tables(), "rollback": []}
    passed = lambda item: bool(item) and all(item.values())
    return {
        "alembic_as_planned": all(steps[k]["alembic_before"] == old and steps[k]["alembic_after"] == new
                                  and steps[k]["migration_ran"] for k in ("new", "new_again")),
        "rollback_schema_as_planned": (steps["rollback"]["kept_start"]["alembic_after"] == new
                                       and steps["rollback"]["kept_start"]["worker_ping_ok"]
                                       and steps["rollback"]["downgrade"]["exit_code"] == 0
                                       and steps["rollback"]["downgrade"]["schema_after"] == old
                                       and steps["rollback"]["alembic_after"] == old
                                       and not steps["rollback"]["migration_ran"]),
        "only_planned_tables_changed": all(
            steps[k].get("tables_changed_by_start") == allowed[k]
            and steps[k].get("tables_changed_by_exports", allowed[k]) == allowed[k] for k in allowed)
            and not steps["old"]["tables_changed_by_exports"]
            and steps["rollback"]["kept_start"]["tables_changed_by_start"] == added_tables()
            and steps["rollback"]["downgrade"]["tables_changed"] == added_tables(),
        "migrated_data_same": all(steps[k]["same_sql"]["passed"] for k in ("new", "new_again")),
        "post_sql_as_planned": all(passed(steps[k]["post_sql"]) for k in ("new", "new_again")),
        "probe_passed": all(passed(steps[k].get("probe")) for k in ("new", "rollback", "new_again"))
            and all(passed(steps["rollback"][k]["probe"]) for k in ("kept_start", "downgrade")) if PLAN.get("PROBE") else True,
    }


def judge_stage(result):
    checks = judge(result)
    if PLAN.get("MIGRATIONS"):
        for name in ("alembic_unchanged", "no_migration_ran", "tables_unchanged_by_start_and_exports"):
            checks.pop(name)
        checks.update(judge_migration(result["steps"]))
    return checks


def judge(result):
    steps = result["steps"]
    return {
        "alembic_unchanged": all(s.get("alembic_before", result["alembic_restored"]) == s.get("alembic_after",
                                 result["alembic_restored"]) == result["alembic_restored"] for s in steps.values()),
        "no_migration_ran": not any(s.get("migration_ran") for s in steps.values()),
        "tables_unchanged_by_start_and_exports": not any(
            s.get("tables_changed_by_start") or s.get("tables_changed_by_exports") for s in steps.values()),
        "exports_all_200": not any(s.get("export_status_not_200") for s in steps.values()),
        "worker_ping": all(s.get("worker_ping_ok") for k, s in steps.items() if k != "old"),
        "export_quantities_unchanged_by_deploy": quantities_unchanged(steps),
        "rollback_exports_identical": all(not (v.get("removed") or v.get("added") or v.get("missing_in"))
                                          for v in steps["rollback"]["exports_vs_old"].values()),
        "round_trip_completed": str(steps["new_again"]["round_trip"].get("final_status", "")).upper()
                                .endswith("COMPLETED") and not steps["new_again"]["round_trip"].get("has_error"),
    }


def recheck():
    """保存した帳票の文（非公開）で比べと判定だけをやり直す（隔離環境を立て直さない）"""
    result = json.loads(RESULT.read_text())
    if load_plan():
        assert result["migration"]["plan_fingerprint"] == fingerprint(PLAN, RESULT.parent), "予行の後に段の値が変わっている（予行をやり直す）"
    old = json.loads((PRIVATE / "exports-old" / "texts.json").read_text())
    for label in ("new", "rollback"):
        texts = json.loads((PRIVATE / f"exports-{label}" / "texts.json").read_text())
        result["steps"][label]["exports_vs_old"] = compare_exports(label, old, texts)
    names = added_sheets()
    result["steps"]["new"].pop("sheets_vs_old", None)
    if names:
        result["steps"]["new"]["sheets_vs_old"] = compare_sheets("new", names)
    result["checks"] = judge_stage(result)
    result["passed"] = all(result["checks"].values()) and not result.get("error")
    result["rechecked_at_utc"] = E.now()
    RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({k: result.get(k) for k in ("passed", "checks")}, ensure_ascii=False, indent=1))
    return 0 if result["passed"] else 1


def quantities():
    rows = E.psql("select m.id::text || '|' || coalesce(m.formwork_area::text,'') || '|' || "
                  "coalesce(m.concrete_volume::text,'') from members m join floors f on f.id = m.floor_id "
                  f"where f.project_id = '{BASE_PROJECT}' and not coalesce(m.is_deleted,false)").splitlines()
    return dict(r.split("|", 1) for r in rows)


def round_trip(url, key):
    before = quantities()
    status, body = E.call(url, key, "POST", f"/api/projects/{BASE_PROJECT}/calculation/recalc")
    record = {"post_status": status}
    if status != 202:
        record["error"] = body[:300].decode("utf-8", "replace")
        return record
    task_id, started, task = json.loads(body)["task_id"], time.monotonic(), {}
    while time.monotonic() - started < 1800:
        code, body = E.call(url, key, "GET", f"/api/spatial-calc/tasks/{task_id}", timeout=30)
        task = json.loads(body) if code == 200 else {"status": f"HTTP {code}"}
        if str(task.get("status", "")).upper().endswith(("COMPLETED", "FAILED", "CANCELLED")):
            break
        time.sleep(2)
    after = quantities()
    record.update(final_status=str(task.get("status")), has_error=bool(task.get("error")),
                  seconds=round(time.monotonic() - started, 1), members=len(after),
                  members_changed=sum(before.get(k) != v for k, v in after.items()))
    return record


def load_plan():
    """段の deploy-plan.json（結果と同じ場所）に移行が書いてあれば PLAN に入れる"""
    path = RESULT.parent / "deploy-plan.json"
    plan = json.loads(path.read_text()) if path.exists() else {}
    if plan.get("MIGRATIONS"):
        PLAN.update(plan)
    return PLAN


def main(old, new, dump=None):
    names = added_sheets()  # 流す前に読む（流した後に書き足した名前では合格にしない）
    plan = load_plan()
    E.DUMP = Path(dump) if dump else sorted((Path.home() / "backups/formwork-cad").glob("formwork_dev_*.sql.gz"))[-1]
    E.SCRATCH.mkdir(mode=0o700, parents=True, exist_ok=True)
    result = {"old": old, "new": new, "dump": E.DUMP.name, "started_at_utc": E.now(), "steps": {}}
    probe = load("stage_probe", RESULT.parent / plan["PROBE"]) if plan.get("PROBE") else None
    if plan:
        result["migration"] = {"files": sorted(plan["MIGRATIONS"]), "old_schema": plan["SCHEMA"], "new_schema": plan["NEW_SCHEMA"],
                               "plan_fingerprint": fingerprint(plan, RESULT.parent),
                               "old_commit": E.sh(["git", "-C", str(E.WORKTREE), "rev-parse", f"{old}^{{commit}}"]),
                               "new_backend_tree": E.sh(["git", "-C", str(E.WORKTREE), "rev-parse", f"{new}:backend"])}
    try:
        E.up(old)  # 復元・公開中の版での起動（入口が移行を流す）
        state = E.load_state()
        result["dump_sha256"] = state["dump_sha256"]
        result["alembic_restored"] = state["alembic_restored"]
        result["projects"] = len(E.psql("select id from projects").splitlines())
        result["members"] = sum(int(v) for v in state["member_counts"].values())
        pids, keys = tokens()  # 合成の利用者を足すのは最初の 1 回だけ（この後の表の比べの前）
        result["projects_with_org"] = len(pids)
        steps = result["steps"]
        saved = probe.prepare(E, state["api_url"]) if probe else None  # 前の版で、合成の利用者の通行証を作る
        base_tables = table_digests()
        old_status, old_texts = exports("old", state["api_url"], pids, keys)
        after_old_exports = table_digests()
        steps["old"] = {"start": "E.up", "export_status_not_200": sorted(k for k, v in old_status.items() if v != 200),
                        "tables": len(base_tables), "tables_changed_by_exports": table_diff(base_tables, after_old_exports)}
        baseline = after_old_exports
        for label, commit in (("new", new), ("rollback", old), ("new_again", new)):
            before_sql = sql_checks("before") if plan and commit == new else None
            if plan and label == "rollback":
                # 公開の戻しと同じ順: 残して起動 → 使われる → 同じ API のまま DB を下げる → 使われる → ファイルを外して起こし直す
                kept = restart(commit, state, keep_from=new)
                kept["tables_changed_by_start"] = table_diff(baseline, table_digests())
                kept["probe"] = probe.check(E, state["api_url"], "rollback_kept", saved) if probe else None
                before_down = table_digests()
                down = roll_back_schema()
                down["tables_changed"] = table_diff(before_down, table_digests())
                down["probe"] = probe.check(E, state["api_url"], "rollback_downgraded", saved) if probe else None
                baseline = table_digests()
                step = restart(commit, state)
                step.update(kept_start=kept, downgrade=down)
            else:
                step = restart(commit, state)
            if before_sql is not None:
                after_sql = sql_checks("after")
                step["same_sql"] = {"names": sorted(before_sql), "passed": bool(before_sql) and before_sql == after_sql}
                step["post_sql"] = sql_checks("post")
            step["tables_changed_by_start"] = table_diff(baseline, table_digests())
            if label != "new_again":
                status, texts = exports(label, state["api_url"], pids, keys)
                step["export_status_not_200"] = sorted(k for k, v in status.items() if v != 200)
                step["tables_changed_by_exports"] = table_diff(baseline, table_digests())
                step["exports_vs_old"] = compare_exports(label, old_texts, texts)
                if label == "new" and names:
                    step["sheets_vs_old"] = compare_sheets(label, names)
            if probe:
                step["probe"] = probe.check(E, state["api_url"], label, saved)
                baseline = table_digests()
                for name in added_tables() if label != "rollback" else []:
                    baseline.pop(name, None)  # 次の段で消える表・DB の版は、その段の判定で見る
                if label != "rollback":
                    baseline["public.alembic_version"] = after_old_exports["public.alembic_version"]
            steps[label] = step
            print(label, json.dumps({k: v for k, v in step.items() if k not in ("exports_vs_old", "sheets_vs_old")}, ensure_ascii=False),
                  flush=True)
        steps["new_again"]["round_trip"] = round_trip(state["api_url"], keys[BASE_PROJECT])
        result["checks"] = judge_stage(result)
    except BaseException as exc:  # noqa: BLE001  記録してから片付ける
        result["error"] = f"{type(exc).__name__}: {exc}"[:1500]
    finally:
        try:
            E.down()
            result["cleanup"] = E.load_state().get("down") if E.STATE.exists() else None
            if E.STATE.exists():
                E.STATE.rename(E.SCRATCH / f"state-{time.strftime('%Y%m%dT%H%M%S')}.json")
        except Exception as exc:  # noqa: BLE001
            result["cleanup_error"] = str(exc)[:500]
        result["finished_at_utc"] = E.now()
        result["passed"] = bool(result.get("checks")) and all(result["checks"].values()) and "error" not in result
        RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({k: result.get(k) for k in ("passed", "checks", "error", "cleanup")}, ensure_ascii=False, indent=1))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(recheck() if sys.argv[1:] == ["recheck"] else main(*sys.argv[1:4]))
