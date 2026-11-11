#!/usr/bin/env python3
"""DB の移行を含む反映の「戻し方」を、公開環境の控えの複製で予行する（2026-11-12・計画の追記 3 の確認 A の準備）。

  python3 rollback_rehearsal.py up <控えの .sql.gz>
  python3 rollback_rehearsal.py run <今の公開の版の commit> <反映する版の commit>
  python3 rollback_rehearsal.py down

公開中の API と処理担当は、起動のたびに entrypoint で `alembic upgrade head` を実行する。反映する版が DB の移行を
含む時、反映の後でコードだけを前の版へ戻すと、前の版の alembic は DB の版（新しい移行）を知らない。
この道具は、その時に何が起きるかと、安全な戻し方を、実際のデータの複製で確かめる。

  1. 素朴な戻し方（コードだけ戻す）: API が起動しないこと（踏んではいけない手順として記録する）
  2. 戻し方 1（コードを戻し、移行のファイルだけ残す）: 起動し、既にある案件の読み出し（部材の確認の状態・数量・
     準備の一覧）が、反映の前と 1 件も変わらないこと。DB は新しい版のまま（足した列の値は残る）
  3. 戻し方 2（その状態で `alembic downgrade <前の版>`）: 足した列が無くなり、DB の中身の要約が反映の前と同じに戻ること。
     移行のファイルを外した前の版のコードがそのまま起動し、読み出しが反映の前と同じこと

作りは gate_diff.py をそのまま使う（外へ出られない網・ポートは公開しない・公開中のスタックに触れない・読み出しは
GET だけ・AI のキーは空）。部材ごとの値は非公開の場所（FWRR_GATE_DIR。既定は intake-20261111/gate-rollback）にだけ
書く。repo の結果（rollback-rehearsal-result.json）は件数と版だけ。

「戻し方 1」の版は、前の版の木に移行のファイルだけを足した commit を、git の内部の命令で作る（枝も作業ツリーも
変えない。どの枝からも参照されないので、git の掃除でいずれ消える）。
"""
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
os.environ.setdefault("FWRR_GATE_DIR", "/home/syou/backups/formwork-cad/intake-20261111/gate-rollback")
sys.path.insert(0, str(HERE))
import gate_diff as gd  # noqa: E402

# gate_diff.py の compare・down は repo の gate-diff-result.json（確認 2 の反映の前提の記録）を書き換える。
# この予行では書き換えさせない（非公開の場所へ向ける）
gd.RESULT = gd.PRIVATE / "compare-last.json"
RESULT = HERE / "rollback-rehearsal-result.json"
VERSIONS = "backend/alembic/versions"
# 読み出しの比較で、1 件も変わってはいけない項目
ZERO_KEYS = ("projects_only_in_one", "member_gate_changed", "member_state_changed", "member_issue_text_only_changed",
             "member_other_fields_changed", "calculation_details_changed", "calculation_totals_changed_projects",
             "calculation_other_fields_changed_projects", "readiness_changed_projects", "project_fields_changed_projects",
             "floor_fields_changed_projects", "http_status_changed_projects")


def git(*args, env=None, stdin=None):
    result = subprocess.run(["git", "-C", str(gd.WORKTREE), *args], capture_output=True, text=True, check=True,
                            env={**os.environ, **(env or {})}, input=stdin)
    return result.stdout.strip()


def commit_with_migrations(old, new, files):
    """前の版の木に、反映する版の移行のファイルだけを足した commit（枝・作業ツリーは変えない）"""
    index = gd.PRIVATE / "rehearsal-index"
    if index.exists():
        index.unlink()
    env = {"GIT_INDEX_FILE": str(index)}
    try:
        git("read-tree", old, env=env)
        for name in files:
            git("update-index", "--add", "--cacheinfo", f"100644,{git('rev-parse', f'{new}:{name}')},{name}", env=env)
        tree = git("write-tree", env=env)
    finally:
        if index.exists():
            index.unlink()
    identity = {"GIT_AUTHOR_NAME": "rollback-rehearsal", "GIT_AUTHOR_EMAIL": "rehearsal@example.invalid",
                "GIT_COMMITTER_NAME": "rollback-rehearsal", "GIT_COMMITTER_EMAIL": "rehearsal@example.invalid"}
    return git("commit-tree", tree, "-p", old, "-m", "rehearsal only: previous code + new migration files", env=identity)


def columns():
    return sorted(gd.psql("select column_name from information_schema.columns where table_schema = 'public' "
                          "and table_name = 'members' and column_name in ('side_class', 'bottom_class')").splitlines())


def indexes():
    """計算根拠の表の索引の名前（確認 B の移行は、部材で引く索引を足す）"""
    return sorted(gd.psql("select indexname from pg_indexes where schemaname = 'public' "
                          "and tablename = 'calculation_reasons'").splitlines())


def summary(label_a, label_b):
    gd.compare(label_a, label_b)
    out = json.loads((gd.PRIVATE / f"compare-{label_a}-{label_b}.json").read_text())["summary"]
    return {"projects": out["projects"], "members": out["members"], "calculation_details": out["calculation_details"],
            "same_data_for_both": out["same_data_for_both"], "changed": {key: out[key] for key in ZERO_KEYS},
            "unchanged": all(out[key] == 0 for key in ZERO_KEYS),
            "a_alembic": out["a"]["alembic"], "b_alembic": out["b"]["alembic"]}


def alembic_downgrade(commit, revision):
    """その版のコードで `alembic downgrade <版>` だけを実行する（entrypoint は通さない＝公開環境の docker exec と同じ）"""
    src = gd.PRIVATE / "src-downgrade"
    subprocess.run(["rm", "-rf", str(src)], check=True)
    src.mkdir(mode=0o700)
    try:
        archive = subprocess.run(["git", "-C", str(gd.WORKTREE), "archive", commit, "backend"], capture_output=True, check=True)
        subprocess.run(["tar", "-x", "-C", str(src)], input=archive.stdout, check=True)
        (src / "backend" / "uploads").mkdir(exist_ok=True)
        args = gd.api_args(src / "backend")
        run = subprocess.run(args + ["--rm", "--name", gd.PREFIX + "downgrade", "--entrypoint", "alembic", gd.IMAGE,
                                     "downgrade", revision], capture_output=True, text=True, timeout=300)
        gd.guard()
        return {"exit_code": run.returncode, "output_tail": (run.stdout + run.stderr)[-600:]}
    finally:
        subprocess.run(["rm", "-rf", str(src)], check=True)


def run(old, new):
    state = gd.load_state()
    old_full, new_full = git("rev-parse", f"{old}^{{commit}}"), git("rev-parse", f"{new}^{{commit}}")
    old_head = state["alembic_restored"]
    files = [name for name in git("diff", "--name-only", "--diff-filter=A", old_full, new_full, "--", VERSIONS).splitlines()
             if name.endswith(".py")]
    changed = git("diff", "--name-only", "--diff-filter=a", old_full, new_full, "--", VERSIONS).splitlines()
    assert files and not changed, f"移行のファイルは足すだけの想定: added={files} changed={changed}"
    out = {"started_at_utc": gd.now(), "dump_sha256": state["dump_sha256"], "old_commit": old_full, "new_commit": new_full,
           "old_alembic": old_head, "migration_files_added": files, "projects": state["projects"], "members": state["members"]}

    # 反映の前（前の版・前の DB）
    gd.snap("old", old_full)
    baseline = json.loads((gd.PRIVATE / "snap-old.json").read_text())
    out["baseline"] = {"alembic": baseline["alembic_after_start"], "content_md5": baseline["after"]["content_md5"]}
    assert baseline["alembic_after_start"] == old_head and columns() == []
    out["baseline"]["indexes_on_calculation_reasons"] = indexes()

    # 反映（反映する版の起動で DB の移行が走る）
    gd.snap("new", new_full)
    new_head = gd.psql("select version_num from alembic_version")
    out["after_deploy"] = {"alembic": new_head, "columns": columns(), "indexes_on_calculation_reasons": indexes()}
    assert new_head != old_head and out["after_deploy"]["columns"] == ["bottom_class", "side_class"]
    # 反映する版で、既にある案件の読み出しが変わらないこと（反映の直前にも、その時の退避で取り直す）
    out["after_deploy"]["existing_projects_vs_before"] = summary("old", "new")

    # 1. 素朴な戻し方: コードだけ前の版へ戻す → 起動しないはず
    try:
        gd.snap("naive", old_full)
        out["naive_rollback"] = {"api_starts": True}
    except RuntimeError as error:
        text = str(error)
        out["naive_rollback"] = {"api_starts": False, "mentions_unknown_revision": "Can't locate revision" in text,
                                 "error_tail": text[-400:]}
    assert gd.psql("select version_num from alembic_version") == new_head, "素朴な戻し方で DB の版が動いた"

    # 2. 戻し方 1: コードを戻し、移行のファイルだけ残す（DB は新しい版のまま）
    kept = commit_with_migrations(old_full, new_full, files)
    out["keep_files_commit_differs_from_old_only_by"] = git("diff", "--name-only", old_full, kept).splitlines()
    assert out["keep_files_commit_differs_from_old_only_by"] == files
    gd.snap("keepfile", kept)
    out["rollback_1_keep_migration_files"] = {"alembic": gd.psql("select version_num from alembic_version"),
                                              "columns": columns(), "indexes_on_calculation_reasons": indexes(),
                                              **summary("old", "keepfile")}

    # 3. 戻し方 2: その状態で downgrade → 前の版のコード（移行のファイルなし）がそのまま起動する
    out["downgrade"] = alembic_downgrade(kept, old_head)
    out["downgrade"].update(alembic=gd.psql("select version_num from alembic_version"), columns=columns(),
                            indexes_on_calculation_reasons=indexes())
    gd.snap("oldagain", old_full)
    again = json.loads((gd.PRIVATE / "snap-oldagain.json").read_text())
    out["rollback_2_downgrade_then_old_code"] = {
        "alembic": again["alembic_after_start"],
        "content_md5_same_as_before_deploy": again["after"]["content_md5"] == baseline["after"]["content_md5"],
        "row_counts_same_as_before_deploy": again["after"]["row_counts"] == baseline["after"]["row_counts"],
        **summary("old", "oldagain")}

    out["passed"] = bool(
        out["naive_rollback"]["api_starts"] is False
        and out["rollback_1_keep_migration_files"]["alembic"] == new_head
        and out["rollback_1_keep_migration_files"]["unchanged"]
        and out["rollback_1_keep_migration_files"]["same_data_for_both"]
        and out["downgrade"]["exit_code"] == 0 and out["downgrade"]["alembic"] == old_head
        and out["downgrade"]["columns"] == []
        and out["downgrade"]["indexes_on_calculation_reasons"] == out["baseline"]["indexes_on_calculation_reasons"]
        and out["after_deploy"]["existing_projects_vs_before"]["unchanged"]
        and out["rollback_2_downgrade_then_old_code"]["alembic"] == old_head
        and out["rollback_2_downgrade_then_old_code"]["unchanged"]
        and out["rollback_2_downgrade_then_old_code"]["content_md5_same_as_before_deploy"]
        and out["rollback_2_downgrade_then_old_code"]["row_counts_same_as_before_deploy"])
    out["finished_at_utc"] = gd.now()
    RESULT.write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    print("=== 結果 ===")
    print(json.dumps({key: out[key] for key in ("after_deploy", "naive_rollback", "rollback_1_keep_migration_files",
                                                 "downgrade", "rollback_2_downgrade_then_old_code", "passed")},
                     ensure_ascii=False, indent=1))
    sys.exit(0 if out["passed"] else 1)


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else ""
    if command == "up" and len(sys.argv) == 3:
        gd.up(sys.argv[2])
    elif command == "run" and len(sys.argv) == 4:
        run(sys.argv[2], sys.argv[3])
    elif command == "down":
        gd.down()
        if RESULT.exists() and (gd.PRIVATE / "state-finished.json").exists():
            result = json.loads(RESULT.read_text())
            result["cleanup"] = json.loads((gd.PRIVATE / "state-finished.json").read_text()).get("down")
            RESULT.write_text(json.dumps(result, ensure_ascii=False, indent=1) + "\n")
    else:
        sys.exit(__doc__)
