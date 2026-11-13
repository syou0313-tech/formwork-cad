"""案 B（床板の天端の凡例）・1 階の床の段（床の候補・基礎梁と床板の間）・控除条件の直し 1（v17）を、公開中の dev スタックへ
反映する（A＋B＋v17・1 回の反映）。

計算の直し（形の計算の版が上がる・全部の案件の再計算の比べを前提にする）と画面の入れ替え（見張りの欄の床の候補）を
両方扱う ../completion-condition-1/deploy_contact_fixes.py をそのまま使い、次の 2 つだけを足す（2026-11-14）:
- 動いている API と処理担当が、見張りの版（watches.WATCH_VERSION）と見張りの入口（直す・取り消す）を読み込んでいること
- 反映の後に、公開中の全部の案件で見張りが失敗なく流れること（読むだけ・案件の名前は書かない）。反映の前に同じ数え方で
  数えた疑いの数と並べて残す（同じでない時は止めずに記録し、壁打ちへ報告する）

退避・前提の確かめ・止める順（API → 処理担当）・早送り・起こす順（処理担当 → API）・画面の入れ替え・戻し方は
deploy_contact_fixes.py と同じ。DB の移行は無い（起点 03fdae5 から backend/alembic は変わらない）。

承認: 反映の計画（plan mode で翔さんが承認・壁打ちの照合の後）。承認の前は --backup も --check も流さない。

  python3 deploy_slab_legend.py --backup --private /home/syou/backups/formwork-cad/slab-legend-deploy
  python3 deploy_slab_legend.py --check  <共通の引数>
  python3 deploy_slab_legend.py --apply  <共通の引数>

共通の引数（値は反映の計画に書く。比べに使った退避が反映の直前と違う時は、直前の退避で全部の案件の比べをやり直す）:
  --base 03fdae5 --branch feat/slab-legend --private /home/syou/backups/formwork-cad/slab-legend-deploy \
  --regression ../2026-11-13-slab-legend/live-regress-result.json --regression-dump <比べに使った退避> --expect-changed 0 \
  --expect-algorithm geometry-v17-slab-on-beam-top --expect-contact-gap 0.002 \
  --old-frontend-tag formwork-cad-frontend:slab-3446eed --old-frontend-id <その ID> \
  --frontend-image <実画面で確かめたイメージ ID> --frontend-commit <そのイメージを作った commit> \
  --full-label <全体試験のラベル> --label slablegend --plan "<承認の文>"
"""
import importlib.util
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASE_TOOL = HERE.parent / "completion-condition-1" / "deploy_contact_fixes.py"
spec = importlib.util.spec_from_file_location("deploy_contact_fixes", BASE_TOOL)
assert spec and spec.loader, BASE_TOOL
D = importlib.util.module_from_spec(spec)
spec.loader.exec_module(D)

_base_loaded_parts = D.loaded_parts
_base_postcheck = D.postcheck
_base_preflight = D.preflight


def expected_watch_version():
    """反映する枝の見張りの版（core.py の WATCH_VERSION）"""
    text = D.command(["git", "-C", str(D.WORKTREE), "show", f"{D.FEATURE_BRANCH}:backend/src/services/watches/core.py"])
    found = re.search(r'^WATCH_VERSION = "([^"]+)"', text, re.MULTILINE)
    assert found, "反映する枝の core.py に WATCH_VERSION が無い"
    return found.group(1)


def expected_routes():
    """反映する枝の見張りの入口（読む・答える・直す・取り消す）"""
    return {"/projects/{project_id}/watch", "/projects/{project_id}/watch/answers",
            "/projects/{project_id}/watch/fixes", "/projects/{project_id}/watch/fixes/{fix_id}/undo"}


def loaded_parts(container):
    """deploy_contact_fixes の部品に、見張りの版と入口を足す（処理の中から聞く）"""
    parts = _base_loaded_parts(container)
    code = ("import json; import src.services.watches as watches; import src.api.watch as watch_api; "
            "print(json.dumps({'watch_version': watches.WATCH_VERSION, "
            "'watch_routes': sorted(route.path for route in watch_api.router.routes)}))")
    parts.update(json.loads(D.command(["docker", "exec", container, "python", "-c", code]).splitlines()[-1]))
    return parts


def watch_all_projects():
    """公開中の全部の案件で見張りを流し、失敗の数と疑いの数を数える（読むだけ・最後に rollback・名前は書かない）"""
    code = '''import asyncio, json
from sqlalchemy import select
from src.db.session import async_session_maker
from src.db.models import Project
from src.services.watches.service import run_watches
async def main():
    out = []
    async with async_session_maker() as db:
        for project in (await db.execute(select(Project))).scalars().all():
            result = await run_watches(db, project)
            totals = result.get("totals") or {}
            kinds = {}
            for row in result.get("suspicions") or []:
                kinds[row.get("kind")] = kinds.get(row.get("kind"), 0) + 1
            out.append({"error": result.get("error"), "count": totals.get("count"),
                        "unresolved": totals.get("unresolved"), "kinds": kinds})
        await db.rollback()
    print(json.dumps(out))
asyncio.run(main())
'''
    rows = json.loads(D.command(["docker", "exec", "-i", "formwork-backend-dev", "python", "-"], input=code).splitlines()[-1])
    kinds = {}
    for row in rows:
        for kind, count in (row.get("kinds") or {}).items():
            kinds[kind] = kinds.get(kind, 0) + count
    return {"projects": len(rows), "errors": sum(1 for r in rows if r["error"]),
            "suspicions": sum(r["count"] or 0 for r in rows), "unresolved": sum(r["unresolved"] or 0 for r in rows),
            "kinds": dict(sorted(kinds.items()))}


def preflight(arguments):
    facts = _base_preflight(arguments)
    # 反映の前の公開中の版で、見張りの数を数えておく（反映の後と並べる）
    try:
        facts["watch_before"] = watch_all_projects()
    except Exception as error:  # 前の版で数えられなくても反映の前提ではない（記録だけ）
        facts["watch_before"] = {"error": f"{type(error).__name__}: {error}"}
    return facts


def postcheck(report):
    _base_postcheck(report)          # deploy_contact_fixes の確かめ（失敗なら ここで止まる）
    checks = {}
    parts = report.get("loaded_parts") or {}
    checks["watch_parts_loaded"] = bool(parts) and all(
        item.get("watch_version") == expected_watch_version() and expected_routes() <= set(item.get("watch_routes") or [])
        for item in parts.values())
    report["watch_all_projects"] = after = watch_all_projects()
    checks["watch_runs_on_every_project"] = after["projects"] > 0 and after["errors"] == 0
    before = report["preflight"].get("watch_before") or {}
    report["watch_same_as_before"] = (before.get("suspicions") == after["suspicions"]
                                      and before.get("unresolved") == after["unresolved"]
                                      and before.get("kinds") == after["kinds"])
    report["watch_checks"] = checks
    assert all(checks.values()), "反映後の見張りの確かめに失敗: " + ", ".join(n for n, p in checks.items() if not p)


D.loaded_parts = loaded_parts
D.preflight = preflight
D.postcheck = postcheck

if __name__ == "__main__":
    D.main()
