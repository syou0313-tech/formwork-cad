"""段階5: 組織スコープ（テナント境界）を全経路で機械確認する

## この網が要る理由（作り話ではなく実測）
段階4の検証で `POST /api/spatial-calc/validate` が見つかった。走査テストの除外リストに
「整合性の検査のみ（読み取り）」と書かれていたが事実と違い、実際は members を
UPDATE して commit し、しかも **project_id も organization_id も WHERE に無く
他プロジェクト・他組織の部材まで書き換えていた**。
1件出たなら他にもあると考えるのが妥当なので、段階5で全経路を機械で掃った。

その掃討で**新たに実測で見つけた穴が3件**（すべて本ファイルに再現テストがある）:

1. `background_tasks` に組織列が無く、`GET /api/spatial-calc/tasks/{id}` と
   `POST /api/spatial-calc/tasks/{id}/cancel` が全組織に開いていた。
   実測: A社のトークンで B社の RUNNING タスクへ cancel → 200「中止しました」、
   DB の行が RUNNING → FAILED / error='cancelled by user' に変わった。
   ＝ 他社の取込・積算を黙って殺せた。
   → `TestBackgroundTaskIsolation`

2. 部材の `grid_id_x` / `grid_id_y` を誰も検証しておらず、**他組織の通り芯ID**を
   そのまま保存できた。実害は被害者側に出る:
   自社の通り芯を削除できない（409・原因の部材は被害者の画面に存在しない）、
   自社の**案件を削除できない**（members_grid_id_x_fkey 違反で 500・案件が残る）。
   → `TestGridReferenceIsolation`

3. スナップショット復元は `data` を丸ごと受け取るため、手で書いた data 経由で
   同じ「他組織の通り芯を指す部材」を作れた。
   → `TestSnapshotRestoreDropsForeignGridRefs`

## 網の形（3層。どれか1つでは必ず漏れる）
- `TestCrossOrgWriteMatrix`  … 2組織2案件を実際に立て、**A社のトークンで B社の資源へ
  書き込み系を総当たり**する。依存の有無ではなく結果で見る（段階4の穴は「依存はある
  つもりだった」のではなく「除外理由が嘘だった」）。
- `TestWriteRouteCoverage`   … 全書込ルートが上の行列に載っていることを走査で確認する。
  新しいルートを足した瞬間に落ちる。載せない場合は**理由を1件ずつ書かせる**。
- `TestOrgScopeDependency`   … 全ルートが `get_current_org_id` を持つことを確認し、
  持たないものは理由 **＋ 実装上の根拠となる文字列（proof）** を要求する。
  proof はエンドポイント関数の実ソースに含まれていなければ落ちる
  ＝「読み取りのみ」のような**検証できない除外理由を書けなくする**。
- `TestRawSqlWritesAreScoped` … src 配下の `text(...)` を AST で全部拾い、
  WHERE にテナントの縛りが無い書込SQLは1件ずつ理由を書かせる。
  キーは SQL 本文の指紋なので、SQL を書き換えたら理由の再記入を強制される。
"""
import ast
import hashlib
import inspect
import pathlib
import re
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi.routing import APIRoute
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from src.db.models import (
    AuxiliaryItemOverride,
    BackgroundTask,
    Drawing,
    Floor,
    Grid,
    Invitation,
    LocalTrialPreparation,
    Member,
    MemberSchedule,
    Opening,
    Organization,
    Project,
    Snapshot,
    TaskStatus,
    UnitPrice,
    User,
)
from src.main import app
from src.services.harness_v2 import ui_pilot
from src.services.snapshot_service import SnapshotService

pytestmark = pytest.mark.asyncio


# =============================================================================
# フィクスチャ: 被害者(A社) と 攻撃側(B社)
# =============================================================================
#
# conftest の命名に合わせる:
#   test_organization / test_user / auth_cookies      = A社（被害者・データ持ち）
#   other_organization / other_user / other_auth_cookies = B社（攻撃側）


async def _seed_victim(db: AsyncSession, org: Organization, user: User) -> dict:
    """A社に「壊されたら困るもの」を一通り置く

    各テーブルを1行ずつ置くのは、指紋（下の FINGERPRINT_SQL）で
    「どの種類のデータが動いたか」を名指しできるようにするため。
    件数だけの指紋だと UPDATE が素通りするので、名前・寸法も文字列で連結して見る。
    """
    project = Project(id=uuid4(), name="被害者案件", organization_id=org.id,
                      created_by=user.id)
    db.add(project)
    await db.commit()

    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0,
                  story_height=3.5)
    snapshot = Snapshot(id=uuid4(), project_id=project.id, name="被害者スナップ",
                        data={"floors": []})
    drawing = Drawing(id=uuid4(), project_id=project.id, filename="victim.pdf",
                      mime="application/pdf", size_bytes=10, page_count=1,
                      path="/tmp/victim-not-a-real-file.pdf")
    schedule = MemberSchedule(id=uuid4(), project_id=project.id, floor_scope="共通",
                              symbol="VC1", member_type="COL", width=0.8, depth=0.8)
    aux = AuxiliaryItemOverride(id=uuid4(), project_id=project.id, item_name="運搬費",
                                quantity_override=1.0, reason="被害者の上書き",
                                overridden_by=user.id)
    price = UnitPrice(id=uuid4(), organization_id=org.id, item_key="CORE:NORMAL",
                      label="被害者単価", unit="m²", price=1234.0)
    # 実行中の積算タスク（他社に止められないことを見る）
    task = BackgroundTask(id=uuid4(), organization_id=org.id,
                          name=f"Calculate Quantities for Project {project.id}",
                          status=TaskStatus.RUNNING, result={"progress": 10})
    invitation = Invitation(id=uuid4(), organization_id=org.id,
                            email=f"victim-invite-{uuid4()}@example.com",
                            role="member", token=uuid4().hex, invited_by=user.id)
    # 認可より後の画像・承認・送信処理には進ませない。実在する他社の試験IDを使い、
    # 存在しないIDの404や本文不正の422で組織境界検査を素通りさせない。
    trial = LocalTrialPreparation(
        id=uuid4(), organization_id=org.id, project_id=project.id,
        floor_id=floor.id, drawing_id=drawing.id, actor_id=user.id,
        status="prepared", generation=1, manifest={"scope_fixture": True},
        contract_digest="a" * 64, input_fingerprint="b" * 64, source_snapshot={},
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    db.add_all([floor, snapshot, drawing, schedule, aux, price, task, invitation, trial])
    await db.commit()

    col = Member(id=uuid4(), floor_id=floor.id, type="COL", name="VC1",
                 width=0.8, height=3.0, depth=0.8, pos_x=1.0, pos_y=1.0, pos_z=1.5,
                 formwork_area=9.6, formwork_area_sfcgal=9.6)
    wall = Member(id=uuid4(), floor_id=floor.id, type="WAL", name="VW1",
                  width=4.0, height=3.0, depth=0.2, pos_x=5.0, pos_y=1.0, pos_z=1.5,
                  formwork_area=24.0, formwork_area_sfcgal=24.0)
    grid = Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="VX1",
                coordinate=0.0)
    db.add_all([col, wall, grid])
    await db.commit()

    opening = Opening(id=uuid4(), member_id=wall.id, type="WINDOW", name="VO1",
                      width=1.0, height=1.0, offset_x=0.0, offset_z=0.0)
    db.add(opening)
    await db.commit()

    return {
        "org_id": str(org.id), "user_id": str(user.id),
        "project_id": str(project.id), "floor_id": str(floor.id),
        "member_id": str(col.id), "wall_id": str(wall.id),
        "opening_id": str(opening.id), "grid_id": str(grid.id),
        "snapshot_id": str(snapshot.id), "drawing_id": str(drawing.id),
        "schedule_id": str(schedule.id), "task_id": str(task.id),
        "invitation_id": str(invitation.id), "trial_id": str(trial.id),
    }


async def _seed_attacker(db: AsyncSession, org: Organization, user: User) -> dict:
    """B社にも自分の案件を持たせる（自社の器＋他社の子ID の混在を試すため）"""
    project = Project(id=uuid4(), name="攻撃側案件", organization_id=org.id,
                      created_by=user.id)
    db.add(project)
    await db.commit()
    floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
    db.add(floor)
    await db.commit()
    member = Member(id=uuid4(), floor_id=floor.id, type="COL", name="AC1",
                    width=0.5, height=3.0, depth=0.5, pos_x=0.0, pos_y=0.0, pos_z=1.5)
    grid = Grid(id=uuid4(), floor_id=floor.id, axis_type="X", label="AX1",
                coordinate=0.0)
    db.add_all([member, grid])
    await db.commit()
    return {"project_id": str(project.id), "floor_id": str(floor.id),
            "member_id": str(member.id), "grid_id": str(grid.id)}


# A社の資産を1行の指紋にする。件数だけでなく値（名前・寸法・状態）も連結するので、
# 「行数は同じだが中身が書き換わった」も検出できる。
FINGERPRINT_SQL = """
SELECT
 (SELECT count(*) FROM projects WHERE organization_id = :org) AS projects,
 (SELECT count(*) FROM floors f JOIN projects p ON f.project_id=p.id
    WHERE p.organization_id=:org) AS floors,
 (SELECT count(*) FROM members m JOIN floors f ON m.floor_id=f.id
    JOIN projects p ON f.project_id=p.id WHERE p.organization_id=:org) AS members,
 (SELECT COALESCE(sum(COALESCE(m.formwork_area,0)+COALESCE(m.formwork_area_sfcgal,0)),0)
    FROM members m JOIN floors f ON m.floor_id=f.id
    JOIN projects p ON f.project_id=p.id WHERE p.organization_id=:org) AS area,
 (SELECT count(*) FROM openings o JOIN members m ON o.member_id=m.id
    JOIN floors f ON m.floor_id=f.id JOIN projects p ON f.project_id=p.id
    WHERE p.organization_id=:org) AS openings,
 (SELECT count(*) FROM grids g JOIN floors f ON g.floor_id=f.id
    JOIN projects p ON f.project_id=p.id WHERE p.organization_id=:org) AS grids,
 (SELECT count(*) FROM snapshots s JOIN projects p ON s.project_id=p.id
    WHERE p.organization_id=:org) AS snapshots,
 (SELECT count(*) FROM drawings d JOIN projects p ON d.project_id=p.id
    WHERE p.organization_id=:org) AS drawings,
 (SELECT count(*) FROM member_schedules ms JOIN projects p ON ms.project_id=p.id
    WHERE p.organization_id=:org) AS schedules,
 (SELECT count(*) FROM auxiliary_item_overrides a JOIN projects p ON a.project_id=p.id
    WHERE p.organization_id=:org) AS aux_overrides,
 (SELECT count(*) FROM unit_prices WHERE organization_id=:org) AS prices,
 (SELECT COALESCE(sum(COALESCE(price,0)),0) FROM unit_prices
    WHERE organization_id=:org) AS price_sum,
 (SELECT count(*) FROM users WHERE organization_id=:org) AS users,
 (SELECT count(*) FROM invitations WHERE organization_id=:org) AS invitations,
 (SELECT count(*) FROM organization_settings WHERE organization_id=:org) AS org_settings,
 (SELECT COALESCE(string_agg(o.name, ',' ORDER BY o.id), '') FROM organizations o
    WHERE o.id=:org) AS org_name,
 (SELECT COALESCE(string_agg(p.name || '|' || COALESCE(p.settings::text,''),
                             ',' ORDER BY p.id), '')
    FROM projects p WHERE p.organization_id=:org) AS project_state,
 (SELECT COALESCE(string_agg(f.name || '|' || COALESCE(f.story_height::text,''),
                             ',' ORDER BY f.id), '')
    FROM floors f JOIN projects p ON f.project_id=p.id
    WHERE p.organization_id=:org) AS floor_state,
 (SELECT COALESCE(string_agg(m.name || '|' || COALESCE(m.is_deleted::text,'')
                             || '|' || COALESCE(m.width::text,'')
                             || '|' || COALESCE(m.grid_id_x::text,''),
                             ',' ORDER BY m.id), '')
    FROM members m JOIN floors f ON m.floor_id=f.id JOIN projects p ON f.project_id=p.id
    WHERE p.organization_id=:org) AS member_state,
 (SELECT COALESCE(string_agg(o.name || '|' || o.width::text, ',' ORDER BY o.id), '')
    FROM openings o JOIN members m ON o.member_id=m.id JOIN floors f ON m.floor_id=f.id
    JOIN projects p ON f.project_id=p.id WHERE p.organization_id=:org) AS opening_state,
 (SELECT COALESCE(string_agg(g.label, ',' ORDER BY g.id), '') FROM grids g
    JOIN floors f ON g.floor_id=f.id JOIN projects p ON f.project_id=p.id
    WHERE p.organization_id=:org) AS grid_state,
 (SELECT COALESCE(string_agg(ms.symbol || '|' || COALESCE(ms.remarks,''),
                             ',' ORDER BY ms.id), '')
    FROM member_schedules ms JOIN projects p ON ms.project_id=p.id
    WHERE p.organization_id=:org) AS schedule_state,
 (SELECT COALESCE(string_agg(bt.status::text || '|' || COALESCE(bt.error,''),
                             ',' ORDER BY bt.id), '')
    FROM background_tasks bt WHERE bt.organization_id=:org) AS task_state,
 (SELECT count(*) FROM local_trial_preparations t
    WHERE t.organization_id=:org) AS local_trial_count,
 (SELECT COALESCE(string_agg(to_jsonb(t)::text, ',' ORDER BY t.id), '')
    FROM local_trial_preparations t WHERE t.organization_id=:org) AS local_trial_state,
 (SELECT count(*) FROM local_trial_cancellations c
    JOIN local_trial_preparations t ON t.id=c.trial_id
    WHERE t.organization_id=:org) AS local_trial_cancellation_count,
 (SELECT COALESCE(string_agg(to_jsonb(c)::text, ',' ORDER BY c.trial_id), '')
    FROM local_trial_cancellations c JOIN local_trial_preparations t ON t.id=c.trial_id
    WHERE t.organization_id=:org) AS local_trial_cancellation_state
"""


async def _fingerprint(db: AsyncSession, org_id: str) -> dict:
    return dict((await db.execute(text(FINGERPRINT_SQL),
                                  {"org": org_id})).mappings().first())


# =============================================================================
# 総当たり行列
# =============================================================================

DENIED = "denied"            # 他社の資源を指す要求。2xx で返ってはいけない
OWN_ONLY = "own_only"        # 自社の資源にしか効かない要求。2xx でよいが A社は不変

# 新規の局所試験経路は、有効な本文で組織認可の404まで到達させる。
# 422（本文不正）や409（期限・承認条件）を「他社への拒否」の代わりにしない。
LOCAL_TRIAL_ROUTES = frozenset({
    "POST /api/floors/{floor_id}/local-trial-preview",
    "POST /api/floors/{floor_id}/local-trial-preparations",
    "POST /api/floors/{floor_id}/local-trial-preparations/{trial_id}/approval",
    "POST /api/floors/{floor_id}/local-trial-preparations/{trial_id}/execute",
    "POST /api/floors/{floor_id}/local-trial-preparations/{trial_id}/revoke",
    "GET /api/floors/{floor_id}/local-trial-preparations/{trial_id}",
    "GET /api/floors/{floor_id}/local-trial-preparations/{trial_id}/images/{index}",
})

# 読取 v2（開発用の読み取り）の入口（2026-12-07 L8）。開発用の案件の許可
# （ui_pilot.enabled）が無いと組織を見る前に 404 で返るため、行列ではその許可を
# 全案件に開いてから撃ち、本文不正の 422 や承認条件の 409 ではなく、組織の照合で
# 404 になることを見る。自社なら届くことは TestReadingV2CrossOrg が確かめる。
SAVED_READING_ROUTES = frozenset({
    "POST /api/projects/{project_id}/reading-v2-view/connect",
    "GET /api/projects/{project_id}/reading-v2-view/connection",
    "GET /api/projects/{project_id}/reading-v2-view/report/{format}",
})
READING_V2_ROUTES = SAVED_READING_ROUTES | frozenset({
    "POST /api/projects/{project_id}/reading-v2-pilot/start",
    "POST /api/projects/{project_id}/reading-v2-pilot/answer",
    "POST /api/projects/{project_id}/reading-v2-pilot/calculate",
    "POST /api/projects/{project_id}/reading-v2-view/questions/{number}/answer",
    "POST /api/projects/{project_id}/reading-v2-view/rerun",
    "GET /api/projects/{project_id}/reading-v2-pilot",
    "GET /api/projects/{project_id}/reading-v2-pilot/report/{edition}/{format}",
    "GET /api/projects/{project_id}/reading-v2-view",
    "GET /api/projects/{project_id}/reading-v2-view/rerun",
    "GET /api/projects/{project_id}/reading-v2-view/{kind}/{number}/crop",
})
_V2_FINGERPRINT = "e" * 64


def _open_reading_v2_pilot(monkeypatch) -> None:
    """開発用の読み取りの許可を全案件に開く（組織の照合まで要求を届かせるため）"""
    monkeypatch.setattr(ui_pilot, "enabled", lambda project_id: True)
    monkeypatch.setattr(ui_pilot, "saved_enabled", lambda project_id: True)


# **意図的に 501 を返す**ルート（2026-08-11）。保存先が無い設定画面の受け口で、
# 旧実装は保存しないまま 200 と「更新しました」を返していた（黙って嘘をつく口）。
# 501 は 5xx だが「境界の手前で落ちた事故」ではないため、ここに名前で挙げた分だけ
# 下の failures 判定から除外する。**理由を書けないルートをここへ足さないこと**
# （事故の 500 を見逃す穴になる）。保存を実装したらこの表から外す。
NOT_IMPLEMENTED_501: dict[str, str] = {
    "PUT /api/admin/settings":
        "トークン有効期限の正典は .env。DBに二重化しないと決めたため保存先が無い",
    "POST /api/admin/master-data":
        "マスタは組み込み定数。追加を受ける器が無い",
    "PUT /api/admin/ai-prompt":
        "取込の実プロンプトは ai_vision_service が持ち、この値を読む箇所が無い",
}


def _cases(v: dict, a: dict) -> list[tuple[str, str, str, dict, str]]:
    """(ルートキー, method, url, kwargs, 期待) の並び

    ルートキーは app.routes の path 表記に合わせる（下の網羅テストで突き合わせる）。
    """
    p, f, m, w = v["project_id"], v["floor_id"], v["member_id"], v["wall_id"]
    ap, af, am = a["project_id"], a["floor_id"], a["member_id"]
    trial_base = f"/api/floors/{f}/local-trial-preparations/{v['trial_id']}"
    preview = {
        "mode": "small", "drawing_id": v["drawing_id"], "page": 1,
        "source_sha256": "c" * 64, "regions": [[0.0, 0.0, 0.1, 0.1]],
        "selection_id": str(uuid4()),
    }
    trial_version = {"generation": 1, "contract_digest": "a" * 64}
    pdf = {"file": ("x.pdf", b"%PDF-1.4\n", "application/pdf")}
    dxf = {"file": ("x.dxf", b"0\nEOF\n", "application/dxf")}

    return [
        # --- 他社の原図指定・保存画像・明示承認・取消・送信 ---
        ("POST /api/floors/{floor_id}/local-trial-preview", "POST",
         f"/api/floors/{f}/local-trial-preview", {"json": preview}, DENIED),
        ("POST /api/floors/{floor_id}/local-trial-preparations", "POST",
         f"/api/floors/{f}/local-trial-preparations",
         {"json": {**preview, "preview_digest": "d" * 64}}, DENIED),
        ("POST /api/floors/{floor_id}/local-trial-preparations/{trial_id}/approval", "POST",
         trial_base + "/approval",
         {"json": {**trial_version, "api_subtotal_limit_usd": "1.00", "consent": True}}, DENIED),
        ("POST /api/floors/{floor_id}/local-trial-preparations/{trial_id}/execute", "POST",
         trial_base + "/execute", {"json": trial_version}, DENIED),
        ("POST /api/floors/{floor_id}/local-trial-preparations/{trial_id}/revoke", "POST",
         trial_base + "/revoke", {"json": {"generation": 1}}, DENIED),
        # --- 他社の階・部材・開口・通り芯を直接指す ---
        ("DELETE /api/floors/{floor_id}", "DELETE", f"/api/floors/{f}", {}, DENIED),
        ("PATCH /api/floors/{floor_id}", "PATCH", f"/api/floors/{f}",
         {"json": {"name": "侵入"}}, DENIED),
        ("POST /api/floors/{floor_id}/duplicate", "POST", f"/api/floors/{f}/duplicate",
         {"json": {"name": "侵入複製", "elevation": 9.9}}, DENIED),
        ("POST /api/floors/{floor_id}/grids", "POST", f"/api/floors/{f}/grids",
         {"json": {"axis_type": "X", "label": "HACK", "coordinate": 9.9}}, DENIED),
        ("POST /api/floors/{floor_id}/members", "POST", f"/api/floors/{f}/members",
         {"json": {"type": "COL", "name": "HACKED", "width": 1.0, "height": 1.0,
                   "depth": 1.0, "pos_x": 9.0, "pos_y": 9.0, "pos_z": 0.5}}, DENIED),
        ("POST /api/floors/{floor_id}/members/bulk", "POST",
         f"/api/floors/{f}/members/bulk",
         {"json": [{"type": "COL", "name": "HACKED2", "width": 1.0, "height": 1.0,
                    "depth": 1.0, "pos_x": 8.0, "pos_y": 8.0, "pos_z": 0.5}]}, DENIED),
        ("PATCH /api/floors/{floor_id}/members/bulk-update", "PATCH",
         f"/api/floors/{f}/members/bulk-update",
         {"json": {"member_ids": [m], "updates": {"is_deleted": True}}}, DENIED),
        ("PUT /api/grids/{grid_id}", "PUT", f"/api/grids/{v['grid_id']}",
         {"json": {"axis_type": "X", "label": "HACKED", "coordinate": 1.0}}, DENIED),
        ("DELETE /api/grids/{grid_id}", "DELETE", f"/api/grids/{v['grid_id']}", {},
         DENIED),
        ("PUT /api/members/{member_id}", "PUT", f"/api/members/{m}",
         {"json": {"type": "COL", "name": "HACKED", "width": 5.0, "height": 5.0,
                   "depth": 5.0, "pos_x": 0.0, "pos_y": 0.0, "pos_z": 0.0}}, DENIED),
        ("PATCH /api/members/{member_id}", "PATCH", f"/api/members/{m}",
         {"json": {"changes": {"name": "HACKED"}, "expected": {"name": "x"}}}, DENIED),
        ("PATCH /api/floors/{floor_id}/members/batch", "PATCH",
         f"/api/floors/{f}/members/batch",
         {"json": {"items": [{"member_id": m, "changes": {"name": "HACKED"},
                              "expected": {"name": "x"}}]}}, DENIED),
        ("DELETE /api/members/{member_id}", "DELETE", f"/api/members/{m}", {}, DENIED),
        ("POST /api/members/{member_id}/openings", "POST", f"/api/members/{w}/openings",
         {"json": {"type": "WINDOW", "name": "HACK", "width": 2.0, "height": 2.0}},
         DENIED),
        ("PUT /api/openings/{opening_id}", "PUT", f"/api/openings/{v['opening_id']}",
         {"json": {"type": "WINDOW", "name": "HACKED", "width": 3.0, "height": 3.0}},
         DENIED),
        ("DELETE /api/openings/{opening_id}", "DELETE",
         f"/api/openings/{v['opening_id']}", {}, DENIED),

        # --- 他社の案件を指す（クエリ・パスの両方） ---
        ("POST /api/operation-logs/undo", "POST",
         f"/api/operation-logs/undo?project_id={p}", {}, DENIED),
        ("PUT /api/projects/{project_id}", "PUT", f"/api/projects/{p}",
         {"json": {"name": "HACKED"}}, DENIED),
        ("DELETE /api/projects/{project_id}", "DELETE", f"/api/projects/{p}", {},
         DENIED),
        ("PUT /api/projects/{project_id}/accuracy-check", "PUT",
         f"/api/projects/{p}/accuracy-check", {"json": {"actuals": {"型枠": 1.0}}},
         DENIED),
        # 型枠の区分の一覧と決まり（2026-11-11）
        ("PUT /api/projects/{project_id}/face-classes", "PUT",
         f"/api/projects/{p}/face-classes",
         {"json": {"classes": [{"code": "FLAT_DECK", "name": "HACKED", "total": "separate"}], "rules": []}},
         DENIED),
        # 見落としの疑いへの答え（2026-11-12）
        ("PUT /api/projects/{project_id}/watch/answers", "PUT",
         f"/api/projects/{p}/watch/answers",
         {"json": {"answers": [{"key": "threshold:flag_min_m2", "answer": 1, "reason": "HACKED"}]}}, DENIED),
        # 確かめ（2026-11-29・板 T-Q0 の (4)）。他社の案件の確かめを作り直せない・答えられない
        ("POST /api/projects/{project_id}/confirmations/sync", "POST",
         f"/api/projects/{p}/confirmations/sync", {}, DENIED),
        ("PUT /api/projects/{project_id}/confirmations/{confirmation_id}/answer", "PUT",
         f"/api/projects/{p}/confirmations/{uuid4()}/answer", {"json": {"value": "yes", "basis_digest": None}}, DENIED),
        ("PUT /api/projects/{project_id}/work-zones", "PUT",
         f"/api/projects/{p}/work-zones",
         {"json": {"axis": "X", "grid": "X2", "zones": [{"name": "A", "toward": "X1"}, {"name": "B", "toward": "X3"}]}},
         DENIED),
        # 壁の区間への答え（2026-11-19・段A の A-2）
        ("PUT /api/projects/{project_id}/wall-answers", "PUT",
         f"/api/projects/{p}/wall-answers",
         {"json": {"answers": [{"floor_id": f, "line": "X1", "start": "Y1", "end": "Y2", "kind": "full"}]}}, DENIED),
        # 図面の文字を読む処理を頼む（2026-11-12・見張りの段 2）
        ("POST /api/projects/{project_id}/watch/read-words", "POST",
         f"/api/projects/{p}/watch/read-words", {}, DENIED),
        # 見張りの「直す」と「取り消す」（2026-11-13・括弧つきの梁）。他社の案件の疑いを直せない・記録を取り消せない
        ("POST /api/projects/{project_id}/watch/fixes", "POST",
         f"/api/projects/{p}/watch/fixes", {"json": {"key": "beam_tops:fix:x:1", "fingerprint": "f" * 24}}, DENIED),
        ("POST /api/projects/{project_id}/watch/fixes/{fix_id}/undo", "POST",
         f"/api/projects/{p}/watch/fixes/{'a' * 8}-0000-0000-0000-{'b' * 12}/undo", {}, DENIED),
        # 読取確認の「対象外にする」と、その取り消し（2026-11-11）
        ("POST /api/floors/{floor_id}/reading-review/dismissed", "POST",
         f"/api/floors/{f}/reading-review/dismissed",
         {"json": {"symbol": "G1", "reason": "HACKED", "all_same_symbol": True}}, DENIED),
        ("DELETE /api/floors/{floor_id}/reading-review/dismissed/{dismissed_id}", "DELETE",
         f"/api/floors/{f}/reading-review/dismissed/{'a' * 32}", {}, DENIED),
        ("POST /api/projects/{project_id}/approve", "POST", f"/api/projects/{p}/approve",
         {"json": {"safety_factor": 2.0}}, DENIED),
        ("POST /api/projects/{project_id}/drawing-coverage", "POST",
         f"/api/projects/{p}/drawing-coverage",
         {"json": {"fingerprint": "foreign", "checked": True, "note": "foreign"}}, DENIED),
        ("POST /api/projects/{project_id}/revoke-approval", "POST",
         f"/api/projects/{p}/revoke-approval", {"json": {}}, DENIED),
        ("PUT /api/projects/{project_id}/auxiliary-items/{item_name}", "PUT",
         f"/api/projects/{p}/auxiliary-items/運搬費",
         {"json": {"quantity": 999.0, "reason": "侵入"}}, DENIED),
        ("DELETE /api/projects/{project_id}/auxiliary-items/{item_name}", "DELETE",
         f"/api/projects/{p}/auxiliary-items/運搬費", {}, DENIED),
        ("POST /api/projects/{project_id}/calculation/recalc", "POST",
         f"/api/projects/{p}/calculation/recalc", {}, DENIED),
        ("POST /api/projects/{project_id}/drawings", "POST", f"/api/projects/{p}/drawings",
         {"files": pdf}, DENIED),
        ("DELETE /api/projects/{project_id}/drawings/{drawing_id}", "DELETE",
         f"/api/projects/{p}/drawings/{v['drawing_id']}", {}, DENIED),
        ("POST /api/projects/{project_id}/drawings/{drawing_id}/classify-pages", "POST",
         f"/api/projects/{p}/drawings/{v['drawing_id']}/classify-pages", {}, DENIED),
        ("POST /api/projects/{project_id}/drawings/jww-preview", "POST",
         f"/api/projects/{p}/drawings/jww-preview", {"data": {"drawing_id": str(v["drawing_id"])}}, DENIED),
        ("POST /api/projects/{project_id}/estimation/calculate", "POST",
         f"/api/projects/{p}/estimation/calculate", {}, DENIED),
        ("POST /api/projects/{project_id}/floors", "POST", f"/api/projects/{p}/floors",
         {"json": {"name": "HACKF", "elevation": 99.0}}, DENIED),
        ("POST /api/projects/{project_id}/floors/{floor_id}/import/ai", "POST",
         f"/api/projects/{p}/floors/{f}/import/ai?use_mock=true", {}, DENIED),
        ("POST /api/projects/{project_id}/floors/{floor_id}/import/ai/batch", "POST",
         f"/api/projects/{p}/floors/{f}/import/ai/batch",
         {"json": {"drawing_id": v["drawing_id"], "pages": [{"page": 1}]}}, DENIED),
        # 費用の上限で止めた取込の続き（他社の案件・自社の案件に他社の取込の番号を混ぜる）
        ("POST /api/projects/{project_id}/imports/{task_id}/continue", "POST",
         f"/api/projects/{p}/imports/{v['task_id']}/continue", {}, DENIED),
        ("POST /api/projects/{project_id}/imports/{task_id}/continue", "POST",
         f"/api/projects/{ap}/imports/{v['task_id']}/continue", {}, DENIED),
        ("POST /api/projects/{project_id}/floors/{floor_id}/import/ai/inspect", "POST",
         f"/api/projects/{p}/floors/{f}/import/ai/inspect", {"files": pdf}, DENIED),
        ("POST /api/projects/{project_id}/floors/{floor_id}/import/dxf", "POST",
         f"/api/projects/{p}/floors/{f}/import/dxf", {"files": dxf}, DENIED),
        ("POST /api/projects/{project_id}/import/schedule", "POST",
         f"/api/projects/{p}/import/schedule?drawing_id={v['drawing_id']}&page=1", {},
         DENIED),
        ("POST /api/projects/{project_id}/openings/process", "POST",
         f"/api/projects/{p}/openings/process", {}, DENIED),
        ("POST /api/projects/{project_id}/rebar/calculate", "POST",
         f"/api/projects/{p}/rebar/calculate", {"json": {"member_id": m}}, DENIED),
        ("PUT /api/projects/{project_id}/schedules/{schedule_id}", "PUT",
         f"/api/projects/{p}/schedules/{v['schedule_id']}",
         {"json": {"remarks": "HACKED"}}, DENIED),
        ("DELETE /api/projects/{project_id}/schedules/{schedule_id}", "DELETE",
         f"/api/projects/{p}/schedules/{v['schedule_id']}", {}, DENIED),
        ("DELETE /api/projects/{project_id}/schedules", "DELETE",
         f"/api/projects/{p}/schedules", {}, DENIED),
        # S8: 手動一括入力（2026-08-06）
        ("POST /api/projects/{project_id}/schedules", "POST",
         f"/api/projects/{p}/schedules",
         {"json": {"symbol": "HK1", "member_type": "COL"}}, DENIED),
        ("POST /api/projects/{project_id}/schedules/bulk", "POST",
         f"/api/projects/{p}/schedules/bulk",
         {"json": [{"symbol": "HK2", "member_type": "COL"}]}, DENIED),
        ("POST /api/projects/{project_id}/schedules/review", "POST",
         f"/api/projects/{p}/schedules/review", {"json": {"selected": {m: "a" * 64}}}, DENIED),
        ("POST /api/floors/{floor_id}/grids/bulk", "POST",
         f"/api/floors/{f}/grids/bulk",
         {"json": [{"axis_type": "X", "label": "HACKB", "coordinate": 9.9}]},
         DENIED),
        # S9: 開口の一括投入（2026-08-07）
        ("POST /api/projects/{project_id}/openings/bulk", "POST",
         f"/api/projects/{p}/openings/bulk",
         {"json": [{"member_id": w, "type": "OTHER", "name": "HK",
                    "shape": "circle", "diameter": 0.6, "count": 2}]},
         DENIED),
        # S7: 寸法オラクル照合（読み取り専用だが POST なので書込行列に載せる）
        ("POST /api/projects/{project_id}/dimension-oracle/check", "POST",
         f"/api/projects/{p}/dimension-oracle/check",
         {"files": {"file": ("x.jww", b"JwwData.x", "application/octet-stream")}},
         DENIED),
        ("POST /api/projects/{project_id}/snapshots", "POST",
         f"/api/projects/{p}/snapshots", {"json": {"name": "侵入スナップ"}}, DENIED),
        ("DELETE /api/snapshots/{snapshot_id}", "DELETE",
         f"/api/snapshots/{v['snapshot_id']}", {}, DENIED),
        ("POST /api/snapshots/{snapshot_id}/restore", "POST",
         f"/api/snapshots/{v['snapshot_id']}/restore", {}, DENIED),
        ("POST /api/ai-agent/preview", "POST", f"/api/ai-agent/preview?project_id={p}",
         {"json": {"instruction": "VC1の高さを9mに変更して"}}, DENIED),
        ("POST /api/ai-agent/restore/{snapshot_id}", "POST",
         f"/api/ai-agent/restore/{v['snapshot_id']}", {}, DENIED),
        ("POST /api/spatial-calc/calculate/quantities", "POST",
         f"/api/spatial-calc/calculate/quantities?project_id={p}", {}, DENIED),
        ("POST /api/spatial-calc/nudge", "POST",
         f"/api/spatial-calc/nudge?project_id={p}", {}, DENIED),
        ("POST /api/spatial-calc/validate", "POST",
         f"/api/spatial-calc/validate?project_id={p}", {}, DENIED),
        ("POST /api/spatial-calc/tasks/{task_id}/cancel", "POST",
         f"/api/spatial-calc/tasks/{v['task_id']}/cancel", {}, DENIED),
        ("DELETE /api/organizations/current/users/{user_id}", "DELETE",
         f"/api/organizations/current/users/{v['user_id']}", {}, DENIED),
        ("DELETE /api/invitations/{invitation_id}", "DELETE",
         f"/api/invitations/{v['invitation_id']}", {}, DENIED),

        # --- 自社の器に他社の子IDを混ぜる（2026-08-03 実測でここから穴が出た） ---
        ("POST /api/floors/{floor_id}/members", "POST", f"/api/floors/{af}/members",
         {"json": {"type": "COL", "name": "MIX1", "width": 1.0, "height": 1.0,
                   "depth": 1.0, "grid_id_x": v["grid_id"]}}, DENIED),
        ("PUT /api/members/{member_id}", "PUT", f"/api/members/{am}",
         {"json": {"type": "COL", "name": "MIX2", "width": 1.0, "height": 1.0,
                   "depth": 1.0, "grid_id_x": v["grid_id"]}}, DENIED),
        ("PATCH /api/members/{member_id}", "PATCH", f"/api/members/{am}",
         {"json": {"changes": {"grid_id_x": v["grid_id"]}, "expected": {"grid_id_x": None}}}, DENIED),
        ("PATCH /api/floors/{floor_id}/members/batch", "PATCH",
         f"/api/floors/{af}/members/batch",
         {"json": {"items": [{"member_id": m, "changes": {"name": "MIX3"},
                              "expected": {"name": "x"}}]}}, DENIED),
        ("POST /api/projects/{project_id}/rebar/calculate", "POST",
         f"/api/projects/{ap}/rebar/calculate", {"json": {"member_id": m}}, DENIED),
        ("POST /api/projects/{project_id}/floors/{floor_id}/import/dxf", "POST",
         f"/api/projects/{ap}/floors/{f}/import/dxf", {"files": dxf}, DENIED),
        ("POST /api/projects/{project_id}/floors/{floor_id}/import/ai", "POST",
         f"/api/projects/{ap}/floors/{af}/import/ai"
         f"?drawing_id={v['drawing_id']}&use_mock=true", {}, DENIED),
        ("POST /api/projects/{project_id}/floors/{floor_id}/import/ai/batch", "POST",
         f"/api/projects/{ap}/floors/{af}/import/ai/batch",
         {"json": {"drawing_id": v["drawing_id"], "pages": [{"page": 1}]}}, DENIED),
        ("POST /api/projects/{project_id}/import/schedule", "POST",
         f"/api/projects/{ap}/import/schedule?drawing_id={v['drawing_id']}&page=1", {},
         DENIED),
        ("POST /api/projects/{project_id}/drawings/{drawing_id}/classify-pages", "POST",
         f"/api/projects/{ap}/drawings/{v['drawing_id']}/classify-pages", {}, DENIED),
        ("POST /api/projects/{project_id}/drawings/jww-preview", "POST",
         f"/api/projects/{ap}/drawings/jww-preview", {"data": {"drawing_id": str(v["drawing_id"])}}, DENIED),
        ("DELETE /api/projects/{project_id}/drawings/{drawing_id}", "DELETE",
         f"/api/projects/{ap}/drawings/{v['drawing_id']}", {}, DENIED),
        ("PUT /api/projects/{project_id}/schedules/{schedule_id}", "PUT",
         f"/api/projects/{ap}/schedules/{v['schedule_id']}",
         {"json": {"remarks": "MIXED"}}, DENIED),
        ("DELETE /api/projects/{project_id}/schedules/{schedule_id}", "DELETE",
         f"/api/projects/{ap}/schedules/{v['schedule_id']}", {}, DENIED),
        # --- 読取 v2 の書く口（他社の案件ID。本文は有効な形にして組織の照合まで届かせる） ---
        ("POST /api/projects/{project_id}/reading-v2-pilot/start", "POST",
         f"/api/projects/{p}/reading-v2-pilot/start",
         {"json": {"drawing_id": v["drawing_id"], "floor_id": f}}, DENIED),
        ("POST /api/projects/{project_id}/reading-v2-pilot/answer", "POST",
         f"/api/projects/{p}/reading-v2-pilot/answer",
         {"json": {"revision": 1, "action": "confirm"}}, DENIED),
        ("POST /api/projects/{project_id}/reading-v2-pilot/calculate", "POST",
         f"/api/projects/{p}/reading-v2-pilot/calculate", {"json": {"revision": 1}}, DENIED),
        ("POST /api/projects/{project_id}/reading-v2-view/connect", "POST",
         f"/api/projects/{p}/reading-v2-view/connect", {"json": {"drawing_id": v["drawing_id"]}}, DENIED),
        ("POST /api/projects/{project_id}/reading-v2-view/questions/{number}/answer", "POST",
         f"/api/projects/{p}/reading-v2-view/questions/Q1/answer",
         {"json": {"fingerprint": _V2_FINGERPRINT, "revision": 1, "answer": "幅 400 mm"}}, DENIED),
        ("POST /api/projects/{project_id}/reading-v2-view/rerun", "POST",
         f"/api/projects/{p}/reading-v2-view/rerun", {}, DENIED),

        # --- 自社にしか効かない書込（成功してよい。A社が動かないことを見る） ---
        ("PATCH /api/floors/{floor_id}/members/bulk-update", "PATCH",
         f"/api/floors/{af}/members/bulk-update",
         {"json": {"member_ids": [m], "updates": {"is_deleted": True}}}, OWN_ONLY),
        ("POST /api/projects", "POST", "/api/projects",
         {"json": {"name": "攻撃側の新規案件"}}, OWN_ONLY),
        ("PUT /api/organizations/current", "PUT", "/api/organizations/current",
         {"json": {"name": "攻撃側に改名"}}, OWN_ONLY),
        ("PUT /api/admin/unit-prices", "PUT", "/api/admin/unit-prices",
         {"json": {"items": [{"item_key": "CORE:NORMAL", "label": "攻撃側単価",
                              "unit": "m²", "price": 99999.0}]}}, OWN_ONLY),
        ("POST /api/invitations", "POST", "/api/invitations",
         {"json": {"email": "attacker-invite@example.com", "role": "member"}},
         OWN_ONLY),
        ("PUT /api/admin/ai-config", "PUT", "/api/admin/ai-config",
         {"json": {"api_key": "AIza" + "x" * 35}}, OWN_ONLY),
        # S11: モデル名上書き（自組織の organization_settings にしか書けない）
        ("PUT /api/admin/ai-config/models", "PUT", "/api/admin/ai-config/models",
         {"json": {"model_pro": "attacker-model"}}, OWN_ONLY),
        ("DELETE /api/admin/ai-config", "DELETE", "/api/admin/ai-config", {}, OWN_ONLY),
        # AI の費用の上限と、今日だけの増額（自組織の設定・記録にしか書けない）
        ("PUT /api/admin/ai-cost/limits", "PUT", "/api/admin/ai-cost/limits",
         {"json": {"org_day": "9999"}}, OWN_ONLY),
        ("POST /api/admin/ai-cost/extend-today", "POST", "/api/admin/ai-cost/extend-today", {}, OWN_ONLY),
        ("POST /api/admin/master-data", "POST", "/api/admin/master-data",
         {"json": {"key": "K", "value": "V", "category": "member_types"}}, OWN_ONLY),
        ("PUT /api/admin/settings", "PUT", "/api/admin/settings",
         {"json": {"access_token_expire_minutes": 30,
                   "refresh_token_expire_days": 7}}, OWN_ONLY),
        ("PUT /api/admin/ai-prompt", "PUT", "/api/admin/ai-prompt?prompt=x", {},
         OWN_ONLY),
        ("POST /api/auth/password-reset/issue", "POST", "/api/auth/password-reset/issue",
         {"json": {"user_id": v["user_id"], "current_password": "password123"}}, DENIED),
        ("POST /api/auth/password/change", "POST", "/api/auth/password/change",
         {"json": {"current_password": "password123", "new_password": "Synthetic-changed-password-53"}}, OWN_ONLY),
        ("POST /api/auth/logout", "POST", "/api/auth/logout", {}, OWN_ONLY),
    ]


# 表の use_mock=true が許可の 403 で素通りせず、本来の組織検査まで届くようにする
@pytest.mark.usefixtures("allow_mock_ai_import")
class TestCrossOrgWriteMatrix:
    """B社のトークンで A社の資源へ書込を総当たりし、1件も通らないことを見る"""

    async def test_no_write_reaches_the_other_organization(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
        other_organization: Organization, other_user: User,
        other_auth_cookies: dict, monkeypatch,
    ):
        _open_reading_v2_pilot(monkeypatch)
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        attacker = await _seed_attacker(async_db_session, other_organization, other_user)
        before = await _fingerprint(async_db_session, victim["org_id"])

        leaked, failures = [], []
        for key, method, url, kwargs, expectation in _cases(victim, attacker):
            resp = await client.request(method, url, cookies=other_auth_cookies,
                                        **kwargs)
            if key in LOCAL_TRIAL_ROUTES or key in READING_V2_ROUTES:
                assert resp.status_code == 404, (
                    f"{key} は他組織の資源を404で拒否する必要があります: {resp.status_code}")
            if expectation is DENIED and 200 <= resp.status_code < 300:
                leaked.append(f"{method} {url} → {resp.status_code} {resp.text[:120]}")
            if resp.status_code >= 500 and not (
                    resp.status_code == 501 and key in NOT_IMPLEMENTED_501):
                # 500 は「塞がっている」ではない。境界の手前で落ちているだけで、
                # 別の入力なら通り抜ける可能性がある（未処理の FK 違反など）。
                # 例外は NOT_IMPLEMENTED_501（意図して「できません」と答えるルート）だけ
                failures.append(f"{method} {url} → {resp.status_code}")

        assert not leaked, (
            "他組織の資源に対する書込が成功しました（テナント境界の穴）:\n  "
            + "\n  ".join(leaked))
        assert not failures, (
            "他組織の資源に対する要求が 500 で落ちました（拒否ではなく事故）:\n  "
            + "\n  ".join(failures))

        # セッションのキャッシュを捨てて DB の実体を見る
        await async_db_session.rollback()
        after = await _fingerprint(async_db_session, victim["org_id"])
        diff = {k: (before[k], after[k]) for k in before if before[k] != after[k]}
        assert not diff, f"他組織からの操作で A社のデータが変化しました: {diff}"


class TestWriteRouteCoverage:
    """全書込ルートが上の行列に載っていることを走査で確認する

    行列は手書きなので、新しいルートを足しても勝手には増えない。
    ここで機械的に突き合わせて、載っていないルートがあれば落とす。
    """

    # 行列に載せないルートと、その理由。
    # **理由が書けない除外はガードの付け忘れであって除外ではない。**
    # 段階4で「読み取りのみ」という嘘の除外理由が実害を生んだので、
    # ここに書けるのは「他社の資源を指すURLを組み立てられない」ことの説明だけにする。
    NOT_IN_MATRIX: dict[str, str] = {
        "POST /api/auth/login":
            "認証。トークンを持たない入口で、組織スコープの対象になる資源を取らない",
        "POST /api/auth/refresh":
            "認証。リフレッシュトークン本体が資格情報で、他社の資源を指すIDを取らない",
        "POST /api/auth/password/reset":
            "再設定の印そのものが資格情報。他社の利用者IDだけでは使用できない。"
            "tests/test_password_management.pyで組織・発行者権限・一回限りを確認する",
        "POST /api/invitations/accept":
            "招待の受諾。招待トークンが資格情報そのもので、"
            "他社トークンを持っている時点で招待されている。tests/test_invitations.py が担当",
        "POST /api/invitations/accept-transfer":
            "所属替えの受諾。同上（招待トークンが資格情報）。"
            "tests/test_invitations.py が担当",
        "POST /api/ai-agent/execute":
            "確認トークンが要る。トークンは preview でしか発行されず、"
            "その preview を他社案件に対して撃つ経路は行列に載っている（DENIED）",
        "POST /api/admin/ai-config/test":
            "Gemini への疎通確認のみ。DBは organization_settings を"
            "admin.organization_id で読むだけで、案件データを書かない",
        "POST /api/support/chat":
            "案内のチャット。URLにも本文にも資源のIDを取らない（context.project_id は AI への"
            "説明文に入れるだけで、DBを引かない）。読むのは自組織の AI の鍵だけで、何も書かない",
    }

    def _write_routes(self) -> set[str]:
        keys = set()
        for route in app.routes:
            if not isinstance(route, APIRoute):
                continue
            for method in sorted(route.methods - {"GET", "HEAD", "OPTIONS"}):
                keys.add(f"{method} {route.path}")
        return keys

    def _covered(self) -> set[str]:
        dummy = {k: str(uuid4()) for k in (
            "project_id", "floor_id", "member_id", "wall_id", "opening_id", "grid_id",
            "snapshot_id", "drawing_id", "schedule_id", "task_id", "user_id",
            "invitation_id", "org_id", "trial_id")}
        return {c[0] for c in _cases(dummy, dummy)}

    def test_every_write_route_is_in_the_matrix(self):
        missing = sorted(self._write_routes() - self._covered()
                         - set(self.NOT_IN_MATRIX))
        assert not missing, (
            "組織スコープの総当たり行列に載っていない書込ルートがあります。\n"
            "  対象: " + ", ".join(missing) + "\n"
            "  対処: tests/test_org_scope.py の _cases() に"
            "『他社の資源を指すURL』を足すか、\n"
            "  URLを組み立てられない理由を NOT_IN_MATRIX に**理由付きで**登録する")

    def test_matrix_has_no_stale_entries(self):
        known = self._write_routes()
        stale = sorted((self._covered() | set(self.NOT_IN_MATRIX)) - known)
        assert not stale, f"実在しないルートが行列／除外に残っています: {stale}"

    def test_exemption_reasons_are_written(self):
        thin = sorted(k for k, why in self.NOT_IN_MATRIX.items() if len(why) < 20)
        assert not thin, f"除外理由が短すぎます（説明になっていない）: {thin}"


class TestOrgScopeDependency:
    """全ルートが組織の縛りを持つことを、依存グラフ＋実ソースで確認する

    依存の有無だけでは判定しない（段階4の穴は依存があっても WHERE に効いていなかった）。
    `get_current_org_id` を持たないルートには、
    **実装のどこで組織を絞っているかを指す文字列（proof）** を書かせ、
    その文字列がエンドポイント関数の実ソースに無ければ落とす。
    """

    # ルートキー → (理由, proof)
    #   proof … エンドポイント関数のソースに必ず含まれる文字列。組織の絞り込みを指す。
    #   None  … 組織に属するデータを一切触らないルート（その旨を理由に書く）
    EXEMPT: dict[str, tuple[str, str | None]] = {
        "GET /": ("API のバージョン文字列を返すだけ。DBセッションも取らない", None),
        "GET /api/health": ("死活監視。SELECT 1 だけで業務データのテーブルを触らない", None),
        "GET /api/master-data":
            ("部材種別・優先度の組み込み定数を返すだけで組織に属さない", None),
        # proof=None（＝組織に属するデータを一切触らない）とは書けない。
        # login は users を、refresh は refresh_tokens を実際に引く。
        # 2026-08-04 に除外理由の裏取り語彙を models.py から機械生成したところ、
        # この2件が「触らないはずのテナント資源に言及」で落ちた（＝理由が不正確だった）。
        # 触らないのではなく「ここが組織を決める側」なので、その決め手を proof に置く
        "POST /api/auth/login":
            ("認証。ここが組織を決める側で、絞り込む対象がまだ存在しない。"
             "引くのは users 1行だけで、案件データには触らない",
             "func.lower(User.email)"),
        "POST /api/auth/refresh":
            ("認証。署名と世代を確認した利用者で絞り、通行証のハッシュから保存行を決める側。"
             "利用者と更新用通行証だけを引く",
             "RefreshToken.user_id == user.id"),
        "POST /api/auth/logout":
            ("自分のリフレッシュトークンを失効させるだけで案件データを触らない",
             "current_user"),
        "POST /api/auth/password/reset":
            ("再設定の印が組織を決める資格情報。発行時に組織を縛り、使用時にも"
             "同じ組織の発行者と対象者を引き、ハッシュ・世代・権限を照合する",
             "record.organization_id"),
        "GET /api/auth/me": ("認証済みの自分自身を返すだけで、他の行を一切引かない",
                             "current_user"),
        "GET /api/invitations/verify/{token}":
            ("招待トークンの検証。トークン自体が資格情報で、"
             "認証前に呼ばれるため組織を絞る材料が無い", "Invitation.token == token"),
        "POST /api/invitations/accept":
            ("招待の受諾。所属先は招待行が決める", "invitation.organization_id"),
        "POST /api/invitations/accept-transfer":
            ("所属替えの受諾。移動先は招待行が決める", "invitation.organization_id"),
        # 管理系は require_admin が返す User の organization_id で絞っている。
        # get_current_org_id を通していないだけで、絞り込み自体は実在する。
        "GET /api/admin/users":
            ("require_admin が返す User の organization_id で自組織の利用者だけを引く",
             "User.organization_id == admin.organization_id"),
        "GET /api/admin/stats":
            ("集計6本すべてを admin.organization_id で絞っている（利用者・案件・部材・積算）",
             "org_id = admin.organization_id"),
        "GET /api/admin/ai-config":
            ("自組織のAI設定だけを読む（鍵本体は返さずマスク表示のみ）",
             "admin.organization_id"),
        "PUT /api/admin/ai-config":
            ("自組織のAI設定だけを書く（organization_settings の主キーに組織が入る）",
             "admin.organization_id"),
        "DELETE /api/admin/ai-config":
            ("自組織のAI設定だけを消す（他組織の鍵には届かない）",
             "admin.organization_id"),
        "PUT /api/admin/ai-config/models":
            ("自組織のモデル名上書きだけを書く（organization_settings の主キーに組織が入る）",
             "admin.organization_id"),
        "GET /api/admin/ai-cost":
            ("自組織の AI の費用の記録と上限だけを読む（金額と回数。案件名は返さない）",
             "admin.organization_id"),
        "PUT /api/admin/ai-cost/limits":
            ("自組織の上限だけを書く（organization_settings の主キーに組織が入る）",
             "admin.organization_id"),
        "POST /api/admin/ai-cost/extend-today":
            ("自組織の今日の上限だけを増やす（記録の組織と名前に admin の組織が入る）",
             "admin.organization_id"),
        "POST /api/admin/ai-config/test":
            ("自組織の鍵を読んで Gemini へ疎通確認するだけ。案件データを書かない",
             "admin.organization_id"),
        "GET /api/admin/unit-prices":
            ("自組織の単価マスタだけを既定カタログとマージして返す",
             "admin.organization_id"),
        "PUT /api/admin/unit-prices":
            ("自組織の単価マスタだけを upsert する（unit_prices は組織で一意）",
             "admin.organization_id"),
        "GET /api/admin/settings":
            ("プロセスの設定値（トークン有効期限）を返すだけでDBの行を読まない", None),
        "PUT /api/admin/settings":
            ("未実装。501 で断りDBには1行も書かない（2026-08-11: 旧実装は保存せず200を返していた）", None),
        "GET /api/admin/master-data":
            ("組み込み定数を返すだけで、組織に属する行を読まない", None),
        "POST /api/admin/master-data":
            ("未実装。501 で断りDBには1行も書かない（2026-08-11: 旧実装は保存せず200を返していた）", None),
        "GET /api/admin/ai-prompt":
            ("組み込みの既定プロンプト文字列を返すだけでDBを触らない", None),
        "PUT /api/admin/ai-prompt":
            ("未実装。501 で断りDBには1行も書かない（2026-08-11: 旧実装は保存せず200を返していた）", None),
    }

    def _routes(self) -> dict[str, APIRoute]:
        out = {}
        for route in app.routes:
            if not isinstance(route, APIRoute):
                continue
            for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
                out[f"{method} {route.path}"] = route
        return out

    @staticmethod
    def _has_org_dep(route: APIRoute) -> bool:
        from src.api.deps import get_current_org_id
        seen, stack = set(), list(route.dependant.dependencies)
        while stack:
            dep = stack.pop()
            call = getattr(dep, "call", None)
            if call is not None:
                if call is get_current_org_id:
                    return True
                if id(call) in seen:
                    continue
                seen.add(id(call))
            stack.extend(getattr(dep, "dependencies", []))
        return False

    def test_every_route_is_classified(self):
        unclassified = sorted(
            key for key, route in self._routes().items()
            if not self._has_org_dep(route) and key not in self.EXEMPT)
        assert not unclassified, (
            "組織スコープの依存も除外理由も無いルートがあります。\n"
            "  対象: " + ", ".join(unclassified) + "\n"
            "  対処: get_current_org_id を Depends で足すか、\n"
            "  EXEMPT に (理由, proof) を登録する"
            "（proof は実装のどこで組織を絞っているかを指す文字列）")

    def test_exempt_list_has_no_stale_entries(self):
        stale = sorted(set(self.EXEMPT) - set(self._routes()))
        assert not stale, f"EXEMPT に実在しないルートが残っています: {stale}"

    def test_exempt_proofs_exist_in_the_source(self):
        """除外理由に書いた「ここで絞っている」が実装に本当にあるか

        これが段階4の再発防止の核心。ルートの実ソースを読んで proof を探すので、
        絞り込みを消した／リネームした瞬間に落ちる。
        除外理由の文章だけを信じない。
        """
        routes = self._routes()
        broken = []
        for key, (reason, proof) in self.EXEMPT.items():
            assert len(reason) >= 15, f"{key}: 除外理由が説明になっていません"
            if proof is None:
                continue
            route = routes.get(key)
            if route is None:
                continue  # stale は上のテストが見る
            src = inspect.getsource(route.endpoint)
            if proof not in src:
                broken.append(f"{key}: proof '{proof}' が実装に見当たりません")
        assert not broken, (
            "除外理由の根拠が実装から消えています（除外が空証文になっています）:\n  "
            + "\n  ".join(broken))

    def test_exempt_entries_without_proof_do_not_touch_tenant_tables(self):
        """proof=None（組織データを触らない）と書いたルートが本当に触っていないか

        テナントを持つモデル名・テーブル名が実ソースに出てきたら、
        「触らない」という理由が事実と違う。
        """
        # models.py の __tablename__ 全部（22テーブル）を機械で拾い、
        # 対応するモデル名も足す。手書きの語彙リストは実測で 22 中 8 しか
        # 覆っておらず、grids / users / invitations / organization_settings 等が
        # 抜けていた（＝admin 系の proof=None がそれらを触り始めても緑のまま）
        table_names = set(re.findall(r'__tablename__\s*=\s*["\'](\w+)["\']',
                                     (_SRC / "db" / "models.py").read_text(encoding="utf-8")))
        assert len(table_names) >= 20, f"テーブル名の抽出が壊れている: {sorted(table_names)}"
        model_names = set(re.findall(r"^class (\w+)\(Base\):",
                                     (_SRC / "db" / "models.py").read_text(encoding="utf-8"),
                                     flags=re.MULTILINE))
        # 組織そのものは「自組織の設定を返す」除外理由で正当に言及されるので外す
        table_names -= {"organizations"}
        model_names -= {"Organization"}
        tenant_tokens = tuple(sorted(table_names | {f"{m}(" for m in model_names}))
        routes = self._routes()
        liars = []
        for key, (_reason, proof) in self.EXEMPT.items():
            if proof is not None or key not in routes:
                continue
            src = inspect.getsource(routes[key].endpoint)
            hit = [t for t in tenant_tokens if t in src]
            if hit:
                liars.append(f"{key}: 触らないはずのテナント資源に言及 {hit}")
        assert not liars, (
            "「組織データを触らない」という除外理由が事実と違います:\n  "
            + "\n  ".join(liars))


# =============================================================================
# 生SQL の走査
# =============================================================================

_SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
# 本番経路のみを見る（src/tests/ と src/scripts/ は使い捨ての検証スクリプト）
_SCANNED_DIRS = ("api", "services", "tasks", "db")
_WRITE_RE = re.compile(r"\b(UPDATE|DELETE\s+FROM|INSERT\s+INTO|TRUNCATE)\b", re.I)
# WHERE にこれが出ていれば案件／組織で閉じている（floors 経由も含む）
_SCOPE_RE = re.compile(r"organization_id|project_id|floor_id|:pid|:oid|:org", re.I)
_WHERE_RE = re.compile(r"\bWHERE\b", re.I)


def _where_clause(sql: str) -> str:
    """SQL の WHERE 以降だけを返す（WHERE が無ければ空文字）

    2026-08-04 の敵対検証で見つかった false negative の修理:
        旧実装は `_SCOPE_RE.search(flat)` と **SQL 本文全体**に対して照合していた。
        コメントには「WHERE にこれが出ていれば案件／組織で閉じている」と書いてあるのに、
        実装は WHERE 節を切り出していなかった。そのため

            UPDATE snapshots SET project_id = :p WHERE id = :sid

        のように **SET 句や列名に scope 語が出るだけの無縛り書込**が
        「縛りあり」と判定され、理由の記入すら要求されずに素通りした
        （実測で検出されないことを確認）。この段が潰そうとした
        「検証しようのない除外が実害を生む」の再発そのものだった。

    WHERE より後ろを丸ごと見るので、`AND floor_id IN (SELECT ... project_id = :pid)`
    のような副問い合わせ経由の縛りは今までどおり拾える。
    逆に WHERE を持たない INSERT は空文字になり、必ず理由の記入を要求する
    （INSERT のテナント性は投入値で決まり、静的走査では確かめられないため）。
    """
    match = _WHERE_RE.search(sql)
    return sql[match.end():] if match else ""


def _text_callable_names(tree: ast.AST) -> set[str]:
    """このモジュールで `sqlalchemy.text` を指している呼び名を全部集める

    旧実装は関数名が literally 'text' か 'sa_text' のときだけ拾っていたため、

        from sqlalchemy import text as sql_text

    のような別名 import をすると、その SQL は **走査の母数にすら入らなかった**
    （＝「text() を N 件全部見た」という主張ごと崩れる）。
    実測で src/tasks/calculation_tasks.py（sql_text）と
    src/services/internal_breakdown_export_service.py（_sql_text）の2本が
    走査から丸ごと漏れていた。
    """
    names = {"text", "sa_text"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("sqlalchemy"):
            for alias in node.names:
                if alias.name == "text":
                    names.add(alias.asname or alias.name)
    return names


def _image_draw_names(tree: ast.AST) -> set[str]:
    """`X = ImageDraw.Draw(...)` で Pillow の描画面を指している呼び名を集める

    走査は `.text(...)` という名前の呼び出しを全部 SQL の候補として拾うため、
    画像に文字を描く `draw.text((x, y), "FG1")` まで「静的に読めない SQL」と数えていた
    （2026-12-07 L8: 読取 v2 の切り出し図 ai_roles / q7_view / question_payload の4か所、
    それ以前は jww_preprocess_service をファイル丸ごと REVIEWED に載せて逃がしていた）。
    動的 SQL の REVIEWED のキーはファイル名だけなので、ファイル丸ごとの除外は
    同じファイルに後から足した本物の動的 SQL まで黙って通す穴になる。
    描画面と分かる呼び名だけを外し、それ以外の `.text(...)` は今までどおり拾う。
    """
    names = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
            continue
        func = node.value.func
        is_draw = ((isinstance(func, ast.Attribute) and func.attr == "Draw"
                    and isinstance(func.value, ast.Name) and func.value.id == "ImageDraw")
                   or (isinstance(func, ast.Name) and func.id == "Draw"))
        if is_draw:
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
    return names


def _sql_literal(node: ast.AST) -> str | None:
    """text(...) の第1引数が静的に決まるなら文字列にする（f-string の穴は {?}）"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(str(v.value) if isinstance(v, ast.Constant) else "{?}"
                       for v in node.values)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _sql_literal(node.left), _sql_literal(node.right)
        if left is not None and right is not None:
            return left + right
    return None


def _enclosing_function(parents: dict, node: ast.AST) -> str:
    cur = node
    while cur in parents:
        cur = parents[cur]
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur.name
    return "<module>"


def _collect_raw_sql() -> tuple[list[tuple[str, str, int]], int, int]:
    """(要レビューのキー, 表示用SQL, 行番号) と 全体件数・書込件数"""
    found, total, writes = [], 0, 0
    files = [p for d in _SCANNED_DIRS for p in sorted((_SRC / d).rglob("*.py"))]
    for path in files:
        rel = str(path.relative_to(_SRC.parent))
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
        text_names = _text_callable_names(tree)
        draw_names = _image_draw_names(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            if name not in text_names or not node.args:
                continue
            if (isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name)
                    and node.func.value.id in draw_names):
                continue  # Pillow の描画面に文字を描く呼び出し。SQL ではない
            total += 1
            sql = _sql_literal(node.args[0])
            if sql is None:
                # 静的に読めない＝走査では安全と言えない。人が理由を書く
                found.append((rel, "<動的に組み立てたSQL>", node.lineno))
                continue
            flat = " ".join(sql.split())
            if not _WRITE_RE.search(flat):
                continue
            writes += 1
            # 縛りは **WHERE 節にあるか**で見る。本文全体を見ると
            # SET 句や列名に project_id が出るだけで通ってしまう
            if _SCOPE_RE.search(_where_clause(flat)):
                continue
            key = (f"{rel}::{_enclosing_function(parents, node)}::"
                   f"{hashlib.sha1(flat.encode()).hexdigest()[:10]}")
            found.append((key, flat, node.lineno))
    return found, total, writes


# ORM の一括書込（bulk update / delete）も生SQL と同じ扱いで掃く。
# 旧走査は text() だけを見ており、`sa_update(Member).where(...)` /
# `delete(Member)` のような ORM 経由の一括書込は **機械では一度も見ていなかった**
# （報告にあった「別途 grep で確認した」は人手の一回限りで、回帰の網ではない）。
_BULK_WRITE_FUNCS = ("update", "sa_update", "delete", "sa_delete")


def _outermost_call(parents: dict, node: ast.Call) -> ast.AST:
    """`update(X).where(...).values(...)` の一番外側の Call を返す"""
    outer: ast.AST = node
    cur: ast.AST = node
    while cur in parents:
        parent = parents[cur]
        if isinstance(parent, ast.Attribute):
            cur = parent
            continue
        if isinstance(parent, ast.Call) and parent.func is cur:
            outer = parent
            cur = parent
            continue
        break
    return outer


def _collect_orm_bulk_writes() -> tuple[list[tuple[str, str, int]], int]:
    """(要レビューのキー, 表示用の式, 行番号) と 走査した bulk 書込の総数"""
    found, total = [], 0
    files = [p for d in _SCANNED_DIRS for p in sorted((_SRC / d).rglob("*.py"))]
    for path in files:
        rel = str(path.relative_to(_SRC.parent))
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            name = getattr(node.func, "id", None)
            if name not in _BULK_WRITE_FUNCS:
                continue
            model = getattr(node.args[0], "id", None)
            # 第1引数がモデルクラス（大文字始まり）のときだけ ORM の一括書込とみなす。
            # dict.update() や list.remove() のような同名メソッドを拾わないため
            if not model or not model[:1].isupper():
                continue
            total += 1
            expr = ast.unparse(_outermost_call(parents, node))
            flat = " ".join(expr.split())
            if _SCOPE_RE.search(flat):
                continue
            key = (f"{rel}::{_enclosing_function(parents, node)}::"
                   f"{hashlib.sha1(flat.encode()).hexdigest()[:10]}")
            found.append((key, flat, node.lineno))
    return found, total


class TestRawSqlWritesAreScoped:
    """生SQL の書込に「案件／組織の縛り」があるか。無いものは1件ずつ理由を書かせる

    キーは **SQL 本文の指紋**なので、SQL を書き換えたら理由の再記入を強制される。
    「昔は安全だった SQL の説明が、書き換わった SQL に付いたまま残る」を防ぐ。
    """

    # WHERE にテナントの縛りが無い書込SQL → その行が他組織に届かない理由。
    # 「呼び出し元が絞っている」と書く場合は、**どの SELECT / 依存が絞っているか**を
    # 名指しする（名指しできないなら、それは絞れていないということ）。
    REVIEWED: dict[str, str] = {
        "src/services/lowest_column_records.py::<module>::e429b59bb8":
            "最下階の柱の決めの行（calculation_type='lowest_column'）の INSERT。:pid は record_column_decisions の呼び出し元"
            "（形の計算の流れ・案件の組織は呼び出し側で検証済み）から、:mid は同じ関数の load_placement の"
            "『JOIN floors f ... WHERE f.project_id = :pid』の行から取る。案件の外の部材には書かない",
        "src/api/ai_agent_api.py::restore_from_snapshot::3719ef1f29":
            "member_id は直前の SELECT（member_snapshots ms JOIN projects p ON ... "
            "AND p.organization_id = :org_id）から取る。他組織のスナップショットは 404",
        "src/api/members.py":
            "_deform() が受け取る4本の UPDATE。文字列は呼び出し側の f-string で、"
            "いずれも WHERE に floor_id = :floor（require_member_editable と "
            "verify_member_access で組織検証済みの部材の階）を持つ",
        "src/api/operation_log.py::undo_last_operation::06e702b248":
            "target_id は operation_logs を project_id = :project_id で絞った行から取る。"
            "その project_id は verify_project_access で組織検証済み",
        "src/api/operation_log.py::undo_last_operation::6ca27b131c":
            "同上（開口の削除）。対象は組織検証済み案件の操作ログが指す行だけ",
        "src/api/operation_log.py::undo_last_operation::72c9787e9f":
            "同上（開口の更新）。対象は組織検証済み案件の操作ログが指す行だけ",
        "src/services/ai_agent.py::execute_action::6ac21fe91f":
            "plan.target_id は find_member_by_name の "
            "『JOIN floors f ON ... WHERE f.project_id = :project_id』から取る。"
            "project_id は API 側 _verify_project_org で組織検証済み",
        "src/services/coordinate_resolver_service.py::resolve_coordinates::12f1affe4a":
            "UPDATEの動的scopeは同関数で必ず floor_id IN "
            "(SELECT id FROM floors WHERE project_id=:project_id) と未ロック・未確認・未削除を要求。"
            "任意のfloor_id/member_ids条件はこれにANDで加えるだけで、他案件へ広がらない",
        "src/services/estimation_service.py::calculate_project::87ff952f6c":
            "mid は同関数の部材取得 SELECT（JOIN floors f ... WHERE f.project_id = :pid）"
            "から取る。案件外の部材はループに入らない。"
            "2026-11-09 原図根拠未解決の数量はNULL、他の計算失敗は従来の0を保存する"
            "SET値の分岐を追加。古いB採用防止のformwork_area_sfcgal=NULL、"
            "WHERE id=:midとMEMBER_WRITABLE_PREDICATEによる手動/承認ロック除外は維持",
        "src/services/estimation_service.py::calculate_project::23acbbf17c":
            "同上（積算結果の書き戻し）。対象は :pid で引いた部材だけ"
            "（2026-10-06 入力確認理由の生存CASEを追加。WHERE id=:midと書込ロック条件は維持）",
        "src/services/estimation_service.py::calculate_project::421626a863":
            "同上（仮に計算した部材の書き戻し・2026-11-29 板 T-X0 の (2)）。mid は :pid で引いた部材だけ"
            "（WHERE id=:mid と書込ロック条件 MEMBER_WRITABLE_PREDICATE は他の 2 つと同じ）",
        "src/services/opening_service.py::process_openings::fb37903c79":
            "opening.id は『SELECT ... FROM openings WHERE member_id = :member_id』から取る。"
            "member_id は API 側（openings/members）で組織検証済み",
        "src/services/opening_service.py::update_opening_wkt::1732971a58":
            "呼び出し元 build_opening_geometries が "
            "『JOIN floors f ... WHERE f.project_id = :project_id』で引いた開口だけを渡す",
        "src/services/rebar_service.py::calculate_member_rebar::f6a084ca3b":
            "member_id は api/calculation_detail の "
            "『WHERE m.id = :member_id AND f.project_id = :project_id』で検証済み。"
            "他案件の部材は 404（実測: 段階5 の総当たりで確認）",
        "src/services/spatial_calculation_service_v2.py::"
        "_fallback_diff_by_type::7615d06977":
            "切り取りに使う各直方体の開口も、絞り込んだ部材 s.id に o.member_id=s.id で結び付けたものだけ。"
            "t_id は find_sql の『JOIN floors f ... WHERE f.project_id = :project_id』で限定。"
            "s_ids は pick_subs の対象t_idと同じ案件（sq.partner_floor_sql の fs.project_id = ft.project_id。"
            "2026-11-11 に同一floorから、同じ階か高さの違う階へ広げた）・対象type・未削除・正寸法の主キー集合。"
            "全cut配列へ変更後もUPDATE先は同じt_id、引くsolidはこのs_idsのみ",
        "src/services/spatial_calculation_service_v2.py::"
        "calculate_net_geometries_optimized::4ca228d695":
            "切り取りに使う各直方体の開口も、絞り込んだ部材 s.id に o.member_id=s.id で結び付けたものだけ。"
            "UPDATE先の t_id は同じループの find_sql『JOIN floors f ... WHERE f.project_id = :project_id』"
            "で引いた部材だけ。引く solid の s は sq.partner_floor_sql（fs.project_id = ft.project_id）で"
            "同じ案件の部材に限る（2026-11-11 に s.floor_id = members.floor_id から置き換え。f-string の中なので"
            "走査には見えない）。2026-11-12 に相手の絞り込みを s.type から順序の区分（sq.member_order_kind_sql・"
            "底盤の床板は BSE）に変えた。案件の縛りは変えていない",
        "src/services/spatial_calculation_service_v2.py::"
        "calculate_net_geometries_optimized::d95aed89cd":
            "w_id は直前の wall_op_sql の JOIN floors f / WHERE f.project_id = :project_id "
            "で限定した壁の主キー。subtract_wall_openings の UPDATE も同じ w_id だけを更新する",
        "src/services/spatial_calculation_service_v2.py::"
        "calculate_net_geometries_batch::d95aed89cd":
            "バッチ版の wall_op_sql も JOIN floors f / WHERE f.project_id = :project_id "
            "で壁の主キーを限定し、subtract_wall_openings の UPDATE はその同じ w_id だけを更新する",
        "src/db/migrate_snapshot.py":
            "単体実行の移行スクリプト（CREATE TABLE IF NOT EXISTS）。"
            "アプリの経路から呼ばれず、行も触らない",
        "src/db/queries/spatial_queries.py::<module>::5357fda002":
            "モジュール定数（UPDATE_FORMWORK_RESULT）。実行するのは "
            "spatial_calculation_service_v2 で、:m は project_id で引いた部材IDのみ"
            "（2026-10-06 入力確認理由の生存CASE追加。IDの由来と書込ロック条件は維持）",
        "src/db/queries/spatial_queries.py::<module>::e2615e47ae":
            "開口減算開始時のTRUNCATEは同一DB接続のpg_temp.wall_prism_resultsだけ。"
            "前案件の生成証跡を消去し、業務テーブルや他接続の行は変更しない",
        "src/db/queries/spatial_queries.py::<module>::f718dd9d07":
            "axis_box_difference の書込先は同一接続の pg_temp.axis_box_results と "
            "pg_temp.validated_axis_boxes のみ。後者は閉殻を検査した箱の EWKB 自体を主キーにし、取引終了時に消す。"
            "業務テーブルを読書きせず、引数 target/cuts の完全 EWKB と妥当な閉殻の生成結果を記録する。"
            "再利用時は hash に加え target と順序付き cuts の EWKB 全一致が必要。"
            "案件別業務 UPDATE の対象は既存 project_id 限定呼出側のまま",
        "src/db/queries/spatial_queries.py::<module>::2dfcbfb702":
            "subtract_wall_openings内のINSERT/ON CONFLICTはpg_temp.wall_prism_resultsだけ。"
            "wall_op_sqlのJOIN floors f/WHERE f.project_id=:project_idで限定した壁と開口から"
            "資格確認済みprismを生成し、そのexact EWKBと2D面積×厚みだけを接続内へ記録する。"
            "業務membersのUPDATE先は呼出側の同じw_idのままで、検証はhashとEWKB両方の一致が必要。"
            "複数prismを別閉殻へ分け、適格外を共通iterative_3d_diffへ渡す変更も幾何処理だけで範囲不変",
        "src/db/queries/spatial_queries.py::<module>::664c36d192":
            "モジュール定数。:ids は refresh_cluster_geometry の project_id 絞り込み SELECT の"
            "部材と、IDENTIFY_VICTIM_MEMBERS（編集した部材と同じ案件 fv.project_id = fe.project_id の部材。"
            "2026-11-11 に同じ floor_id から広げた）の結果。:calc_task_name は案件 ID を含む"
            "完全一致の名前、:pid は同じ案件で、再計算と重なる時や取り込み済みの時に書かないための条件にだけ使う",
        "src/db/queries/spatial_queries.py::<module>::07ee67652d":
            "切り取りに使う各直方体の開口も、絞り込んだ部材 s.id に o.member_id=s.id で結び付けたものだけ。"
            "モジュール定数。:tid は refresh_cluster_geometry の project_id 絞り込み SELECT から"
            "得た部材のみ。:s_ids は FIND_CLUSTER_SUBTRAHEND_IDS（対象と同じ案件 fs.project_id = ft.project_id。"
            "2026-11-11 に同一 floor_id から広げた）の結果。"
            ":calc_task_name は案件 ID を含む完全一致の名前、:pid は同じ案件で、再計算と重なる時や"
            "取り込み済みの時に書かないための条件にだけ使う",
        "src/db/queries/spatial_queries.py::<module>::e306320cec":
            "モジュール定数。:ids は update_member の verify_member_access が組織で検証した部材か、"
            "_save_member_patches が assert_project_editable と require_*_editable で組織を確かめた部材のみ",
        "src/db/queries/spatial_queries.py::<module>::9c0f511a1e":
            "モジュール定数。:member_ids は project_id 絞り込み SELECT の結果",
        "src/db/queries/spatial_queries.py":
            "CALC_FACE_CONTACTS 系のテンプレート組み立て（読み取り）。"
            "テンプレート本文は scope_members / opening_faces の f.project_id = :project_id で閉じ、"
            "相手も box_flags（同じ案件の部材だけ）から選ぶ",

        # ------------------------------------------------------------------
        # WHERE を持たない INSERT（2026-08-04 の走査強化で新たに要記入になった分）。
        # 旧走査は SQL 本文全体を見ていたため、列名に project_id が出るだけで
        # 「縛りあり」と誤判定して素通りしていた。INSERT のテナント性は
        # **投入値**で決まるので、どこで検証された値が入るのかを名指しする。
        # ------------------------------------------------------------------
        "src/api/ai_agent_api.py::create_snapshot::d39c189178":
            "WHERE の無い INSERT。:project_id は呼び出し元 execute_ai_action が "
            "_verify_project_org(db, project_id, org_id) を通した後の値で、"
            ":member_id は同案件の plan.target_id（他組織の案件は 404）",
        "src/services/opening_service.py::log_calculation_reason::0618854e49":
            "WHERE の無い INSERT（計算根拠ログ）。:project_id / :member_id は "
            "呼び出し元 process_openings / estimation_service.calculate_project が "
            "『JOIN floors f ... WHERE f.project_id = :pid』で引いた集合の値のみ",
        "src/services/operation_log_service.py::<module>::cd90048f8e":
            "WHERE の無い INSERT（監査ログ）。:project_id は build_entry の引数で、"
            "呼び出し側の API が verify_project_access / require_project_editable で"
            "組織検証した project_id をそのまま渡す",
        "src/services/operation_log_service.py::<module>::b56b4a4f21":
            "WHERE の無い INSERT（組織監査証跡・案件削除に耐える S6）。"
            ":organization_id は api/projects.delete_project が "
            "Depends(get_current_org_id) で得た自組織のIDのみ。"
            ":project_id は FK を張らない生値（削除後も残ることが存在理由）で、"
            "同関数が組織検証済みの案件から渡す",
        "src/services/quota_service.py::log_usage::3b9fa775df":
            "WHERE の無い UPSERT。:org_id は呼び出し元が "
            "Depends(get_current_org_id) で得た自組織のIDのみ。"
            "ON CONFLICT (organization_id, year_month) なので他組織の行には触れない",
        "src/services/settings_service.py::set_secret::509c8b20d8":
            "WHERE の無い UPSERT。:oid は api/admin.py が admin.organization_id "
            "（＝ログイン中の利用者自身の組織）を渡す。"
            "ON CONFLICT (organization_id, key) なので他組織の行には触れない",
        "src/db/models.py":
            "SQL実行ではなくBackgroundTaskのpartial unique Indexへ渡すpredicate metadata。"
            "organization_idと完全task nameをunique keyにし、PENDING/RUNNINGの"
            "積算taskだけをDB制約で1行へ限定する",
    }

    # ORM の一括書込（bulk update / delete）で WHERE にテナントの縛りが無いもの。
    # 生SQL と同じ規律で1件ずつ理由を書かせる（2026-08-04 に走査を新設）。
    REVIEWED_BULK: dict[str, str] = {
        "src/api/auth_passwords.py::_set_password::c281583e6e":
            "RefreshTokenは利用者に属する。本人認証と現在のパスワード、または管理者が"
            "同じ組織へ発行した一回限りの印を検証してロックしたuser.idだけを失効させる",
        "src/tasks/task_recovery.py::_mark_interrupted::3092af65ba":
            "処理担当の内部回収。_recover_stopped_tasks / _fail_pending_start がDBから"
            "状態と時刻を再検査し、行ロックと所有ロックを得たBackgroundTask主キーだけを更新する。"
            "利用者が任意の組織を指定するAPIではなく、全組織の停止した仕事を回収する",
        "src/tasks/task_recovery.py::_heartbeat::b25e54ad1f":
            "RecoverableTaskが配送されたtask_record_id / task_db_idをBackgroundTaskLeaseへ渡す。"
            "__enter__で所有ロックを得た同じself.task_idのRUNNING行だけへ心拍を書く",
        "src/tasks/task_recovery.py::__enter__::67c779c824":
            "RecoverableTaskの配送引数から決めたself.task_idについて所有ロックを得た後、"
            "同じ主キーのPENDING行だけを取得する。別の主キーを推測せず他の配送と排他する",
        "src/api/auth.py::login_access_token::688a3ac1cf":
            "RefreshToken は組織ではなく利用者に属する。WHERE は user_id = 本人 + "
            "期限切れのみで、他人の行にも他組織の業務データにも届かない",
        "src/api/auth.py::refresh_access_token::38b894e64e":
            "token_record は署名・世代を検証した user.id と Cookie のSHA-256で絞った行。"
            "その主キーだけを回転時に削除し、他の利用者の通行証には届かない",
        "src/api/auth.py::logout::2dc02e79b1":
            "get_current_user で認証した current_user.id に属する更新用通行証だけを失効させる",
        "src/api/auth.py::logout::e10e8adc11":
            "get_current_user で認証した current_user.id の世代だけを原子的に進める。"
            "要求から他人の利用者IDを指定することはできない",
        "src/api/calculation.py::recalculate::71022bd457":
            "old_autos は直前の SELECT（Snapshot.project_id == project_id かつ "
            "name='自動保存 (再計算前)' を 5世代残して offset）の結果。"
            "project_id は同ルートの require_project_editable で組織検証済み",
        "src/services/drawing_service.py::delete_record_and_files::1fd6cbf3dc":
            "呼び出し元 api/drawings.delete_drawing が _verify_project と "
            "DrawingService.get_for_project(drawing_id, project_id) で組織・案件を検証し、"
            "その結果のDrawing主キー1行だけを削除する",
        "src/api/operation_log.py::undo_last_operation::c51d6c22da":
            "row.target_id は operation_logs を project_id = :project_id で絞った行から取る。"
            "その project_id は verify_project_access で組織検証済み",
        "src/services/task_progress.py::report::82982c3558":
            "自分が作った BackgroundTask 1行の進捗更新（WHERE は自タスクの主キー）。"
            "行の organization_id は作成時に刻まれ、読み取りは _own_task_or_404 が絞る。"
            "PENDING/RUNNINGだけを更新して中止・終端済み行も保持する",
        "src/tasks/calculation_tasks.py::run::74a3542d8b":
            "頁分類タスクの終了記録。WHERE はAPIが作成してworkerへ渡したtask_db_idと "
            "RUNNING状態の積で、自タスク1行だけを更新する",
        "src/tasks/calculation_tasks.py::run::964694f0c1":
            "一括取込タスクの終了記録。WHERE はAPIが作成してworkerへ渡したtask_db_idと "
            "RUNNING状態の積で、自タスク1行だけを更新する",
        "src/tasks/calculation_tasks.py::complete_running_ai_import_task::0d60dd18b0":
            "APIが自組織のBackgroundTask作成時に採番してworkerへ渡したtask_db_idと "
            "RUNNING状態の積で、自タスク1行だけを成功・業務失敗へ終端する",
        "src/tasks/calculation_tasks.py::claim_pending_background_task::cf7567b9e9":
            "APIが自組織のBackgroundTask作成時に採番してCeleryへ渡したtask_db_idの "
            "主キー1行を、PENDINGの場合だけRUNNINGへ原子的に進める",
        "src/tasks/calculation_tasks.py::mark_failed::d2764ac9ff":
            "APIが自組織のBackgroundTask作成時に採番してworkerへ渡したtask_db_idと "
            "PENDING/RUNNING状態の積で、自タスク1行だけを失敗終端する",
        "src/tasks/calculation_tasks.py::mark_failed::ef23ee56ea":
            "頁分類・一括取込の失敗記録。APIが作成してworkerへ渡したtask_db_idと "
            "PENDING/RUNNING状態の積で、自タスク1行だけを更新する",
        "src/services/task_progress.py::note::e3a348edac":
            "自タスク1行の ai_note 差し替え（WHERE は自分の _task_db_id 主キー）。"
            "report() と同じ絞りで、PENDING/RUNNINGだけを更新する",
        "src/tasks/calculation_tasks.py::complete_running_background_task::3f002ce9e1":
            "APIが自組織のBackgroundTask作成時に採番してworkerへ渡したtask_db_idと "
            "RUNNING状態の積で、自タスク1行だけをCOMPLETEDへ原子的に進める。"
            "task_db_id無しの旧形式配送はこのhelperを呼ばない",
        "src/tasks/calculation_tasks.py::fail_active_background_task::02ab684664":
            "APIが自組織のBackgroundTask作成時に採番してworkerへ渡したtask_db_idと "
            "PENDING/RUNNING状態の積で、自タスク1行だけをFAILEDへ原子的に進める。"
            "task_db_id無しの旧形式配送はこのhelperを呼ばない",
    }

    def test_unscoped_raw_writes_have_a_written_reason(self):
        found, total, writes = _collect_raw_sql()
        unreviewed = [(k, sql, ln) for k, sql, ln in found if k not in self.REVIEWED]
        assert not unreviewed, (
            f"WHERE にテナントの縛りが無い生SQL（走査対象 text() {total} 件・"
            f"うち書込 {writes} 件）に理由がありません:\n  "
            + "\n  ".join(f"{k}  (L{ln})\n      {sql[:160]}"
                          for k, sql, ln in unreviewed)
            + "\n  対処: WHERE に project_id / organization_id の縛りを足すか、\n"
              "  tests/test_org_scope.py の REVIEWED に"
              "『どの SELECT が絞っているか』を名指しで書く")

    def test_reviewed_entries_are_not_stale(self):
        """SQL を書き換えた／消したのに理由だけ残っている状態を落とす"""
        found, _, _ = _collect_raw_sql()
        stale = sorted(set(self.REVIEWED) - {k for k, _, _ in found})
        assert not stale, (
            "REVIEWED に、いまのコードに存在しない生SQLの理由が残っています"
            "（SQLを書き換えたら理由も書き直す）:\n  " + "\n  ".join(stale))

    def test_reasons_name_their_guard(self):
        """理由が「安全です」だけで終わっていないこと

        段階4の穴は『整合性の検査のみ（読み取り）』という、検証しようのない
        一言の除外理由から生まれた。最低限、どこで絞っているかを書かせる。
        """
        thin = sorted(k for k, why in {**self.REVIEWED, **self.REVIEWED_BULK}.items()
                      if len(why) < 30)
        assert not thin, f"理由が短すぎて検証できません: {thin}"

    # ------------------------------------------------------------------
    # 走査そのものが壊れていないことの確認（母数の主張を守る）
    # ------------------------------------------------------------------

    def test_scope_check_looks_at_the_where_clause_only(self):
        """SET 句や列名に scope 語が出るだけの無縛り書込を「縛りあり」と誤判定しないこと

        2026-08-04 の実測: 旧実装は SQL 本文全体を見ていたため
            UPDATE snapshots SET project_id = :p WHERE id = :sid
        が検出されなかった（＝全組織のスナップショットを書き換えられる形が素通り）。
        """
        assert not _SCOPE_RE.search(_where_clause(
            "UPDATE snapshots SET project_id = :p WHERE id = :sid"))
        assert _SCOPE_RE.search(_where_clause(
            "UPDATE snapshots SET name = 'x' WHERE project_id = :pid"))
        # 副問い合わせ経由の縛りは今までどおり拾えること（過剰検出にしない）
        assert _SCOPE_RE.search(_where_clause(
            "UPDATE members SET x = 1 WHERE floor_id IN "
            "(SELECT id FROM floors WHERE project_id = :pid)"))
        # WHERE を持たない INSERT は「縛り無し」＝理由の記入対象
        assert _where_clause("INSERT INTO t (project_id) VALUES (:pid)") == ""

    def test_alias_imported_text_is_still_scanned(self):
        """`from sqlalchemy import text as X` の別名でも走査対象に入ること

        旧実装は関数名が literally 'text' / 'sa_text' のときだけ拾っており、
        別名 import した SQL は **走査の母数にすら入らなかった**
        （＝「text() を N 件全部見た」という主張ごと崩れる）。
        """
        tree = ast.parse("from sqlalchemy import text as sql_text\n"
                         "q = sql_text('UPDATE t SET a=1 WHERE id=:i')\n")
        assert "sql_text" in _text_callable_names(tree)
        # 実コードでも別名が実在する（この2本は旧走査から漏れていた）
        aliased = []
        for d in _SCANNED_DIRS:
            for path in sorted((_SRC / d).rglob("*.py")):
                names = _text_callable_names(ast.parse(path.read_text(encoding="utf-8")))
                extra = names - {"text", "sa_text"}
                if extra:
                    aliased.append((str(path.relative_to(_SRC.parent)), sorted(extra)))
        assert aliased, (
            "別名 import が1件も無い。この確認が意味を失っているので、"
            "走査側（_text_callable_names）を消してよいか検討すること")


    def test_image_draw_text_is_not_sql_but_other_text_still_is(self):
        """Pillow の描画面の `.text()` だけを外し、本物の動的 SQL は数え続けること（2026-12-07 L8）"""
        tree = ast.parse(
            "from PIL import ImageDraw\n"
            "from sqlalchemy import text\n"
            "draw = ImageDraw.Draw(image)\n"
            "draw.text((1, 2), label)\n"
            "q = text(sql)\n"
            "other.text(sql)\n")
        # other は描画面と分からないので外さない（other.text(sql) は今までどおり数える）
        assert _image_draw_names(tree) == {"draw"}
        # 実コードの描画面（読取 v2 の切り出し図と JWW の文字描き）を描画面と見ていること
        for rel, name in (("services/harness_v2/ai_roles.py", "draw"),
                          ("services/harness_v2/q7_view.py", "mask"),
                          ("services/harness_v2/question_payload.py", "draw"),
                          ("services/jww_preprocess_service.py", "text_draw")):
            tree = ast.parse((_SRC / rel).read_text(encoding="utf-8"))
            assert name in _image_draw_names(tree), rel


class TestOrmBulkWritesAreScoped:
    """ORM の一括書込（update(Model) / delete(Model)）にも同じ規律を掛ける

    旧走査は `text(...)` だけを見ていたため、`sa_update(Member).where(...)` や
    `delete(Member)` のような ORM 経由の一括書込は **機械では一度も見ていなかった**。
    新しい無縛りの bulk update を足しても、その関数がテスト行列の対象ルートから
    呼ばれない限り誰も落とせない状態だった。
    """

    def test_unscoped_orm_bulk_writes_have_a_written_reason(self):
        found, total = _collect_orm_bulk_writes()
        unreviewed = [(k, expr, ln) for k, expr, ln in found
                      if k not in TestRawSqlWritesAreScoped.REVIEWED_BULK]
        assert not unreviewed, (
            f"WHERE にテナントの縛りが無い ORM 一括書込（走査 {total} 件）に"
            f"理由がありません:\n  "
            + "\n  ".join(f"{k}  (L{ln})\n      {expr[:160]}"
                          for k, expr, ln in unreviewed)
            + "\n  対処: .where() に project_id / organization_id を足すか、\n"
              "  tests/test_org_scope.py の REVIEWED_BULK に"
              "『どの SELECT / 依存が絞っているか』を名指しで書く")

    def test_reviewed_bulk_entries_are_not_stale(self):
        found, _ = _collect_orm_bulk_writes()
        stale = sorted(set(TestRawSqlWritesAreScoped.REVIEWED_BULK)
                       - {k for k, _, _ in found})
        assert not stale, (
            "REVIEWED_BULK に、いまのコードに存在しない一括書込の理由が残っています:\n  "
            + "\n  ".join(stale))

    def test_scan_actually_sees_bulk_writes(self):
        """走査が0件（＝実質無効）になっていないこと"""
        _, total = _collect_orm_bulk_writes()
        assert total >= 20, f"ORM 一括書込の走査件数が少なすぎる: {total}"


# =============================================================================
# 今回見つけた穴の再現テスト（塞ぐ前に再現したもの）
# =============================================================================

class TestBackgroundTaskIsolation:
    """穴1: 他組織の非同期タスクを読めた／中止できた

    修正前の実測（2026-08-03）:
        GET  /api/spatial-calc/tasks/{他社のtask_id} → 200（result まで返る）
        POST /api/spatial-calc/tasks/{他社のtask_id}/cancel → 200「中止しました」
        DB: status RUNNING → FAILED, error='cancelled by user'
    """

    async def test_other_org_cannot_read_task(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
        other_organization: Organization, other_user: User,
        other_auth_cookies: dict,
    ):
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        resp = await client.get(f"/api/spatial-calc/tasks/{victim['task_id']}",
                                cookies=other_auth_cookies)
        assert resp.status_code == 404, resp.text

    async def test_other_org_cannot_cancel_task(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
        other_organization: Organization, other_user: User,
        other_auth_cookies: dict,
    ):
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        resp = await client.post(
            f"/api/spatial-calc/tasks/{victim['task_id']}/cancel",
            cookies=other_auth_cookies)
        assert resp.status_code == 404, resp.text

        await async_db_session.rollback()
        row = (await async_db_session.execute(text(
            "SELECT status::text AS status, error FROM background_tasks WHERE id = :t"),
            {"t": victim["task_id"]})).mappings().first()
        assert row["status"] == "RUNNING", "他組織の操作でタスクが止まりました"
        assert row["error"] is None

    async def test_own_org_can_still_cancel(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """塞いだ結果、正規の利用者まで中止できなくなっていないこと"""
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        resp = await client.post(
            f"/api/spatial-calc/tasks/{victim['task_id']}/cancel", cookies=auth_cookies)
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "FAILED"

    def test_every_background_task_creation_stamps_the_organization(self):
        """作る側（organization_id を刻む側）にも網を張る

        2026-08-04 の変異試験で見つかった穴:
            src/api/{calculation,spatial_calc,import_routes}.py の
            BackgroundTask 生成5箇所から `organization_id=org_id` を全部削っても
            test_org_scope.py は **27 passed のまま緑**だった。
            読む側（_own_task_or_404）だけを守っていて、刻む側が無保護だった。

        刻み忘れると organization_id が NULL になり、
        _own_task_or_404 の仕様どおり **作成者本人にも 404** を返す。
        ジョブは裏で走り続けるので、画面には「タスクが見つかりません」だけが出て
        原因が見えない＝この段が潰そうとした沈黙が別の形で復活する。
        """
        creations: list[tuple[str, int, bool]] = []
        for path in sorted(_SRC.rglob("*.py")):
            if path.name == "models.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if (isinstance(node, ast.Call)
                        and getattr(node.func, "id", None) == "BackgroundTask"):
                    kwargs = {kw.arg for kw in node.keywords}
                    creations.append((str(path.relative_to(_SRC.parent)),
                                      node.lineno, "organization_id" in kwargs))

        assert creations, "BackgroundTask の生成箇所が1件も見つからない（走査が壊れている）"
        missing = [f"{rel}:{line}" for rel, line, ok in creations if not ok]
        assert not missing, (
            "BackgroundTask を作るのに organization_id を刻んでいない箇所があります"
            "（その行は organization_id=NULL になり、作成者本人にも 404 になります）:\n  "
            + "\n  ".join(missing))

    async def test_created_task_is_visible_to_its_creator(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """API 経由で実際に作られたタスク行に組織が入っていること（刻み忘れの実測）

        上の静的走査だけだと「キーワード引数はあるが値が None」を捕まえられないので、
        本物のルートを叩いて DB の行と応答の両方を見る。
        """
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        # _seed_victim の RUNNING 同名taskをそのままにすると、active dedupe が
        # 正しく既存行を返すだけになり、「新規作成時にorgを刻む」目的を検証できない。
        await async_db_session.execute(
            text(
                "UPDATE background_tasks SET status = 'COMPLETED' "
                "WHERE id = :task_id"
            ),
            {"task_id": victim["task_id"]},
        )
        await async_db_session.commit()
        # rollback で属性が expire すると再読込（＝別の IO）が走るので、先に控える
        expected_org = str(test_organization.id)
        with (
            patch(
                "src.services.snapshot_service.SnapshotService.build_project_data",
                new=AsyncMock(return_value={"floors": [], "schema_version": 2}),
            ),
            patch(
                "src.tasks.calculation_tasks.calculate_project_geometries"
            ) as celery_task,
        ):
            resp = await client.post(
                "/api/spatial-calc/calculate/quantities",
                params={"project_id": victim["project_id"]},
                cookies=auth_cookies,
            )
        assert resp.status_code in (200, 202), resp.text
        task_id = resp.json().get("task_id")
        assert task_id, resp.text
        assert task_id != victim["task_id"], "既存terminal taskを誤って再利用しています"
        celery_task.apply_async.assert_called_once()

        await async_db_session.rollback()
        row = (await async_db_session.execute(text(
            "SELECT organization_id::text AS org FROM background_tasks WHERE id = :t"),
            {"t": task_id})).mappings().first()
        assert row is not None, "作ったはずのタスク行が無い"
        assert row["org"] == expected_org, (
            f"作成したタスクに組織が刻まれていません（organization_id={row['org']}）。"
            "この行は作成者本人にも 404 になります")

        # 作った本人には見えること（刻み忘れの実害はここに出る）
        got = await client.get(f"/api/spatial-calc/tasks/{task_id}", cookies=auth_cookies)
        assert got.status_code == 200, (
            f"自分で作ったタスクが自分に {got.status_code} です: {got.text}")

    async def test_task_without_organization_is_not_readable(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """列を足す前から在る行（organization_id が NULL）は誰にも見せない

        「誰のものか分からない行」を自組織のものとして見せる方が危ない。
        移行時の backfill で埋まらなかった行はここに落ちる。
        """
        orphan = BackgroundTask(id=uuid4(), organization_id=None,
                                name="legacy-task", status=TaskStatus.RUNNING)
        async_db_session.add(orphan)
        await async_db_session.commit()
        resp = await client.get(f"/api/spatial-calc/tasks/{orphan.id}",
                                cookies=auth_cookies)
        assert resp.status_code == 404, resp.text


class TestGridReferenceIsolation:
    """穴2: 他組織の通り芯を指す部材を作れ、被害者が自分のデータを消せなくなった

    修正前の実測（2026-08-03）:
        [1] POST /api/floors/{B社の階}/members {"grid_id_x": A社の通り芯} → 200
        [2] DB: 部材の所有組織=B社 / 通り芯の所有組織=A社
        [3] A社が自社の通り芯を削除 → 409「参照している部材があるため削除できません」
        [4] A社が自社の案件を削除   → 500（members_grid_id_x_fkey 違反）・案件が残る
    """

    async def test_foreign_grid_reference_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
        other_organization: Organization, other_user: User,
        other_auth_cookies: dict,
    ):
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        attacker = await _seed_attacker(async_db_session, other_organization, other_user)

        resp = await client.post(
            f"/api/floors/{attacker['floor_id']}/members", cookies=other_auth_cookies,
            json={"type": "COL", "name": "PLANT", "width": 1.0, "height": 1.0,
                  "depth": 1.0, "grid_id_x": victim["grid_id"]})
        assert resp.status_code == 404, resp.text

        await async_db_session.rollback()
        planted = (await async_db_session.execute(text(
            "SELECT count(*) FROM members WHERE grid_id_x = :g"),
            {"g": victim["grid_id"]})).scalar()
        assert planted == 0, "他組織の通り芯を指す部材が保存されました"

    async def test_foreign_grid_reference_is_rejected_on_update(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
        other_organization: Organization, other_user: User,
        other_auth_cookies: dict,
    ):
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        attacker = await _seed_attacker(async_db_session, other_organization, other_user)

        resp = await client.put(
            f"/api/members/{attacker['member_id']}", cookies=other_auth_cookies,
            json={"type": "COL", "name": "PLANT2", "width": 1.0, "height": 1.0,
                  "depth": 1.0, "grid_id_y": victim["grid_id"]})
        assert resp.status_code == 404, resp.text

    async def test_grid_from_another_floor_of_the_same_project_is_rejected(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """同じ組織・同じ案件でも「別の階の通り芯」は指せない

        組織一致だけを条件にすると、社内の別案件・別階の通り芯を指す行が作れて
        同じ『消せない案件』が起きる。通り芯は階に属するので判定は階で行う。
        """
        from uuid import UUID as _UUID
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        second = Floor(id=uuid4(), project_id=_UUID(victim["project_id"]), name="2F",
                       elevation=3.5)
        async_db_session.add(second)
        await async_db_session.commit()

        resp = await client.post(
            f"/api/floors/{second.id}/members", cookies=auth_cookies,
            json={"type": "COL", "name": "CROSSFLOOR", "width": 1.0, "height": 1.0,
                  "depth": 1.0, "grid_id_x": victim["grid_id"]})
        assert resp.status_code == 404, resp.text

    async def test_owner_can_still_delete_own_grid_and_project(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
        other_organization: Organization, other_user: User,
        auth_cookies: dict, other_auth_cookies: dict,
    ):
        """他社が植え付けを試みたあとでも、A社は自分のデータを消せる"""
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        attacker = await _seed_attacker(async_db_session, other_organization, other_user)

        await client.post(
            f"/api/floors/{attacker['floor_id']}/members", cookies=other_auth_cookies,
            json={"type": "COL", "name": "PLANT", "width": 1.0, "height": 1.0,
                  "depth": 1.0, "grid_id_x": victim["grid_id"]})

        grid_resp = await client.delete(f"/api/grids/{victim['grid_id']}",
                                        cookies=auth_cookies)
        assert grid_resp.status_code == 200, grid_resp.text

        proj_resp = await client.delete(f"/api/projects/{victim['project_id']}",
                                        cookies=auth_cookies)
        assert proj_resp.status_code == 200, proj_resp.text

    async def test_legitimate_grid_reference_still_works(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
    ):
        """同じ階の通り芯を指す正規の使い方を壊していないこと"""
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        resp = await client.post(
            f"/api/floors/{victim['floor_id']}/members", cookies=auth_cookies,
            json={"type": "COL", "name": "OK1", "width": 1.0, "height": 1.0,
                  "depth": 1.0, "grid_id_x": victim["grid_id"]})
        assert resp.status_code == 200, resp.text
        assert resp.json()["grid_id_x"] == victim["grid_id"]


class TestSnapshotRestoreDropsForeignGridRefs:
    """穴3: スナップショットの data 経由でも同じ参照を植えられた

    POST /projects/{id}/snapshots は data を丸ごと受け取るため、
    手で書いた data の grid_id_x に他組織の通り芯IDを入れて復元できた。
    復元は「このスナップショットに入っている通り芯」以外への参照を落とす。
    """

    async def test_restore_drops_references_to_grids_outside_the_snapshot(
        self, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
        other_organization: Organization, other_user: User,
    ):
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        attacker = await _seed_attacker(async_db_session, other_organization, other_user)

        crafted = {
            "floors": [{
                "id": str(uuid4()), "name": "1F", "elevation": 0.0,
                "grids": [],
                "members": [{
                    "id": str(uuid4()), "type": "COL", "name": "SNAP_PLANT",
                    "width": 0.5, "depth": 0.5, "height": 3.0,
                    "pos_x": 0.0, "pos_y": 0.0, "pos_z": 1.5,
                    # 他組織（A社）の通り芯を指す
                    "grid_id_x": victim["grid_id"],
                    "openings": [],
                }],
            }],
        }
        stats = await SnapshotService.restore_project_data(
            async_db_session, attacker["project_id"], crafted)

        assert stats["dropped_grid_refs"] == 1, stats
        planted = (await async_db_session.execute(text(
            "SELECT count(*) FROM members WHERE grid_id_x = :g"),
            {"g": victim["grid_id"]})).scalar()
        assert planted == 0, "復元経由で他組織の通り芯を指す部材が入りました"

    async def test_restore_keeps_references_to_grids_inside_the_snapshot(
        self, async_db_session: AsyncSession,
        other_organization: Organization, other_user: User,
    ):
        """正規のスナップショット（自分の通り芯を含む）では紐付けが残ること"""
        attacker = await _seed_attacker(async_db_session, other_organization, other_user)
        floor_id, grid_id, member_id = str(uuid4()), str(uuid4()), str(uuid4())
        data = {
            "floors": [{
                "id": floor_id, "name": "1F", "elevation": 0.0,
                "grids": [{"id": grid_id, "axis_type": "X", "label": "X1",
                           "coordinate": 0.0}],
                "members": [{
                    "id": member_id, "type": "COL", "name": "OK",
                    "width": 0.5, "depth": 0.5, "height": 3.0,
                    "pos_x": 0.0, "pos_y": 0.0, "pos_z": 1.5,
                    "grid_id_x": grid_id, "openings": [],
                }],
            }],
        }
        stats = await SnapshotService.restore_project_data(
            async_db_session, attacker["project_id"], data)
        assert stats["dropped_grid_refs"] == 0, stats
        kept = (await async_db_session.execute(text(
            "SELECT count(*) FROM members WHERE grid_id_x = :g"),
            {"g": grid_id})).scalar()
        assert kept == 1


# =============================================================================
# 読み取り経路
# =============================================================================
#
# 書き込みの汚染ほど重くはないが、図面・部材名・数量・進捗メッセージは
# そのまま顧客の見積内容なので、他社に見えてよいものは1つも無い。
# 「2xx で返ったか」だけでなく **応答本文に被害者の識別子が混ざっていないか**も見る
# （一覧系は 200 で正しいので、中身を見ないと漏れを検出できない）。

_VICTIM_MARKERS = ("被害者", "VC1", "VW1", "VX1", "VO1", "victim.pdf")


def _read_cases(v: dict, a: dict) -> list[tuple[str, str, str]]:
    """(ルートキー, url, 期待)"""
    p, f, m, w = v["project_id"], v["floor_id"], v["member_id"], v["wall_id"]
    ap = a["project_id"]
    trial_base = f"/api/floors/{f}/local-trial-preparations/{v['trial_id']}"
    return [
        ("GET /api/floors/{floor_id}/local-trial-preparations/{trial_id}",
         trial_base, DENIED),
        ("GET /api/floors/{floor_id}/local-trial-preparations/{trial_id}/images/{index}",
         trial_base + "/images/0", DENIED),
        ("GET /api/audit/members/{member_id}", f"/api/audit/members/{m}", DENIED),
        ("GET /api/floors/{floor_id}/grids", f"/api/floors/{f}/grids", DENIED),
        ("GET /api/floors/{floor_id}/members", f"/api/floors/{f}/members", DENIED),
        ("GET /api/floors/{floor_id}/reading-review", f"/api/floors/{f}/reading-review", DENIED),
        ("GET /api/members/{member_id}", f"/api/members/{m}", DENIED),
        ("GET /api/members/{member_id}/openings", f"/api/members/{w}/openings", DENIED),
        ("GET /api/operation-logs", f"/api/operation-logs?project_id={p}", DENIED),
        ("GET /api/projects/{project_id}", f"/api/projects/{p}", DENIED),
        ("GET /api/projects/{project_id}/accuracy-check",
         f"/api/projects/{p}/accuracy-check", DENIED),
        ("GET /api/projects/{project_id}/face-classes",
         f"/api/projects/{p}/face-classes", DENIED),
        ("GET /api/projects/{project_id}/face-classes/members",
         f"/api/projects/{p}/face-classes/members", DENIED),
        ("GET /api/projects/{project_id}/watch",
         f"/api/projects/{p}/watch", DENIED),
        # 確かめの一覧と図面の質疑の一覧（2026-11-29・板 T-Q0 の (4)）
        ("GET /api/projects/{project_id}/confirmations",
         f"/api/projects/{p}/confirmations", DENIED),
        ("GET /api/projects/{project_id}/confirmations/drawing-queries",
         f"/api/projects/{p}/confirmations/drawing-queries", DENIED),
        ("GET /api/projects/{project_id}/work-zones",
         f"/api/projects/{p}/work-zones", DENIED),
        ("GET /api/projects/{project_id}/value-sources",
         f"/api/projects/{p}/value-sources", DENIED),
        ("GET /api/projects/{project_id}/auxiliary-items",
         f"/api/projects/{p}/auxiliary-items", DENIED),
        ("GET /api/projects/{project_id}/takeoff-review",
         f"/api/projects/{p}/takeoff-review", DENIED),
        ("GET /api/projects/{project_id}/calculation",
         f"/api/projects/{p}/calculation", DENIED),
        ("GET /api/projects/{project_id}/quantities/bottom-formwork",
         f"/api/projects/{p}/quantities/bottom-formwork", DENIED),
        # S10: 走行中タスク一覧（result に案件名・警告文が入るため読み取りも他社に見せない）
        ("GET /api/projects/{project_id}/tasks/active",
         f"/api/projects/{p}/tasks/active", DENIED),
        ("GET /api/projects/{project_id}/calculation-reasons",
         f"/api/projects/{p}/calculation-reasons", DENIED),
        ("GET /api/projects/{project_id}/calculation/stream",
         f"/api/projects/{p}/calculation/stream", DENIED),
        ("GET /api/projects/{project_id}/drawings", f"/api/projects/{p}/drawings",
         DENIED),
        ("GET /api/projects/{project_id}/drawings/{drawing_id}/pages/{page}/image",
         f"/api/projects/{p}/drawings/{v['drawing_id']}/pages/1/image", DENIED),
        ("GET /api/projects/{project_id}/drawings/{drawing_id}/pages/{page}/image",
         f"/api/projects/{ap}/drawings/{v['drawing_id']}/pages/1/image", DENIED),
        ("GET /api/projects/{project_id}/drawings/{drawing_id}/pages/{page}/thumbnail",
         f"/api/projects/{p}/drawings/{v['drawing_id']}/pages/1/thumbnail", DENIED),
        ("GET /api/projects/{project_id}/drawings/{drawing_id}/pages/{page}/thumbnail",
         f"/api/projects/{ap}/drawings/{v['drawing_id']}/pages/1/thumbnail", DENIED),
        ("GET /api/projects/{project_id}/drawings/{drawing_id}/reading-plan",
         f"/api/projects/{p}/drawings/{v['drawing_id']}/reading-plan", DENIED),
        ("GET /api/projects/{project_id}/drawings/{drawing_id}/reading-plan",
         f"/api/projects/{ap}/drawings/{v['drawing_id']}/reading-plan", DENIED),
        ("GET /api/projects/{project_id}/export/audit-report",
         f"/api/projects/{p}/export/audit-report", DENIED),
        ("GET /api/projects/{project_id}/export/calculation-report",
         f"/api/projects/{p}/export/calculation-report", DENIED),
        ("GET /api/projects/{project_id}/export/internal-breakdown",
         f"/api/projects/{p}/export/internal-breakdown", DENIED),
        ("GET /api/projects/{project_id}/export/internal-breakdown/rows",
         f"/api/projects/{p}/export/internal-breakdown/rows", DENIED),
        ("GET /api/projects/{project_id}/export/mlit/{report_type}",
         f"/api/projects/{p}/export/mlit/summary", DENIED),
        ("GET /api/projects/{project_id}/export/{format}",
         f"/api/projects/{p}/export/excel", DENIED),
        ("GET /api/projects/{project_id}/readiness", f"/api/projects/{p}/readiness",
         DENIED),
        ("GET /api/projects/{project_id}/calculation-scope", f"/api/projects/{p}/calculation-scope",
         DENIED),
        ("GET /api/projects/{project_id}/drawing-coverage", f"/api/projects/{p}/drawing-coverage",
         DENIED),
        # C4（2026-11-21〜22）: 壁の質問の表と質問の一覧（読むだけ）。他社の案件は 404
        ("GET /api/projects/{project_id}/wall-questions", f"/api/projects/{p}/wall-questions",
         DENIED),
        ("GET /api/projects/{project_id}/questions", f"/api/projects/{p}/questions",
         DENIED),
        ("GET /api/projects/{project_id}/schedules", f"/api/projects/{p}/schedules",
         DENIED),
        ("GET /api/projects/{project_id}/schedules/review", f"/api/projects/{p}/schedules/review",
         DENIED),
        ("GET /api/projects/{project_id}/snapshots", f"/api/projects/{p}/snapshots",
         DENIED),
        ("GET /api/spatial-calc/floors/{floor_id}/net-geometries",
         f"/api/spatial-calc/floors/{f}/net-geometries", DENIED),
        ("GET /api/spatial-calc/tasks/{task_id}",
         f"/api/spatial-calc/tasks/{v['task_id']}", DENIED),
        # 読取 v2（開発用の読み取り）の読む口。他社の案件IDは 404
        ("GET /api/projects/{project_id}/reading-v2-pilot",
         f"/api/projects/{p}/reading-v2-pilot", DENIED),
        ("GET /api/projects/{project_id}/reading-v2-pilot/report/{edition}/{format}",
         f"/api/projects/{p}/reading-v2-pilot/report/draft/xlsx?revision=1", DENIED),
        ("GET /api/projects/{project_id}/reading-v2-view",
         f"/api/projects/{p}/reading-v2-view", DENIED),
        ("GET /api/projects/{project_id}/reading-v2-view/connection",
         f"/api/projects/{p}/reading-v2-view/connection", DENIED),
        ("GET /api/projects/{project_id}/reading-v2-view/report/{format}",
         f"/api/projects/{p}/reading-v2-view/report/xlsx?fingerprint={_V2_FINGERPRINT}&revision=1", DENIED),
        ("GET /api/projects/{project_id}/reading-v2-view/rerun",
         f"/api/projects/{p}/reading-v2-view/rerun", DENIED),
        ("GET /api/projects/{project_id}/reading-v2-view/{kind}/{number}/crop",
         f"/api/projects/{p}/reading-v2-view/questions/Q1/crop"
         f"?fingerprint={_V2_FINGERPRINT}&revision=1", DENIED),

        # 一覧系は 200 で正しい。中身に被害者が混ざっていないことを見る
        ("GET /api/projects", "/api/projects", OWN_ONLY),
        ("GET /api/invitations", "/api/invitations", OWN_ONLY),
        ("GET /api/organizations/current", "/api/organizations/current", OWN_ONLY),
        ("GET /api/organizations/current/users", "/api/organizations/current/users",
         OWN_ONLY),
        ("GET /api/admin/users", "/api/admin/users", OWN_ONLY),
        ("GET /api/admin/unit-prices", "/api/admin/unit-prices", OWN_ONLY),
        ("GET /api/admin/ai-config", "/api/admin/ai-config", OWN_ONLY),
        ("GET /api/admin/ai-cost", "/api/admin/ai-cost", OWN_ONLY),
        ("GET /api/auth/me", "/api/auth/me", OWN_ONLY),
        # 組織監査証跡（S6）。実データ入りの分離検証は
        # tests/test_org_audit_logs.py::TestOrgAuditEventsApi が担当
        ("GET /api/audit/organizations/audit-events",
         "/api/audit/organizations/audit-events", OWN_ONLY),
    ]


class TestCrossOrgReadMatrix:
    """B社のトークンで A社の資源を読めないこと（一覧の中身まで見る）"""

    async def test_no_read_reaches_the_other_organization(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
        other_organization: Organization, other_user: User,
        other_auth_cookies: dict, monkeypatch,
    ):
        _open_reading_v2_pilot(monkeypatch)
        victim = await _seed_victim(async_db_session, test_organization, test_user)
        attacker = await _seed_attacker(async_db_session, other_organization, other_user)
        ids = [victim[k] for k in ("project_id", "floor_id", "member_id", "wall_id",
                                   "opening_id", "grid_id", "snapshot_id",
                                   "drawing_id", "schedule_id", "task_id", "trial_id")]
        before = await _fingerprint(async_db_session, victim["org_id"])

        served, leaked, crashed = [], [], []
        for key, url, expectation in _read_cases(victim, attacker):
            resp = await client.get(url, cookies=other_auth_cookies)
            if key in LOCAL_TRIAL_ROUTES or key in READING_V2_ROUTES:
                assert resp.status_code == 404, (
                    f"{key} は他組織の資源を404で拒否する必要があります: {resp.status_code}")
            if expectation is DENIED and 200 <= resp.status_code < 300:
                served.append(f"GET {url} → {resp.status_code}")
            # 500 は「拒否」ではなく境界の手前での事故。入力を変えれば通り抜け得るので
            # 書込行列と同じ基準で失格にする（2026-08-04 まで読取側にだけこの判定が無く、
            # 組織照合ブロックを 500 に変える変異が緑のまま通過していた）
            if resp.status_code >= 500:
                crashed.append(f"GET {url} → {resp.status_code} {resp.text[:160]}")
            if 200 <= resp.status_code < 300:
                body = resp.content
                hits = [t for t in (*ids, *_VICTIM_MARKERS)
                        if t.encode("utf-8") in body]
                if hits:
                    leaked.append(f"GET {url} の本文に A社の識別子: {hits}")

        assert not served, (
            "他組織の資源に対する読み取りが成功しました:\n  " + "\n  ".join(served))
        assert not leaked, (
            "応答本文に他組織のデータが混ざっています:\n  " + "\n  ".join(leaked))
        assert not crashed, (
            "他組織の資源を指す読み取りが 5xx で落ちました"
            "（拒否ではなく事故。入力次第で通り抜け得る）:\n  " + "\n  ".join(crashed))
        # 状態GETも期限に応じて世代を進め得る。他社の準備・取消を変えていないか確認する。
        await async_db_session.rollback()
        after = await _fingerprint(async_db_session, victim["org_id"])
        changed = {key: (before[key], after[key]) for key in before
                   if key.startswith("local_trial_") and before[key] != after[key]}
        assert not changed, f"他組織からの読取で局所試験の記録が変化しました: {changed}"

    async def test_aggregates_do_not_count_the_other_organization(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User,
        other_organization: Organization, other_user: User,
        other_auth_cookies: dict,
    ):
        """集計API は識別子を返さないので、件数そのものを突き合わせる

        /api/admin/stats が全組織を数えていると、他社の案件数・部材数という
        営業上の情報がそのまま漏れる（本文検査では捕まらない種類の漏れ）。
        """
        await _seed_victim(async_db_session, test_organization, test_user)
        await _seed_attacker(async_db_session, other_organization, other_user)

        stats = (await client.get("/api/admin/stats",
                                  cookies=other_auth_cookies)).json()
        assert stats["total_projects"] == 1, stats   # B社の案件だけ
        assert stats["total_members"] == 1, stats    # B社の部材だけ
        assert stats["total_users"] == 1, stats      # B社の利用者だけ


class TestReadingV2CrossOrg:
    """読取 v2 の入口。 自社の記録には届き、他社の案件IDでは 404 で拒まれる（2026-12-07 L8）

    行列（_cases / _read_cases）の 404 は「許可の無い案件だから 404」でも緑になり得る。
    ここでは開発用の案件の許可をその案件だけに開き、完了した読み取りと表示用のまとめを
    実際に置いたうえで、同じ URL が自社には 200、他社には 404 になることを見る。
    """

    async def _seed(self, db: AsyncSession, org: Organization, user: User) -> dict:
        project = Project(id=uuid4(), name="被害者の読取案件", organization_id=org.id,
                          created_by=user.id)
        db.add(project)
        await db.commit()
        floor = Floor(id=uuid4(), project_id=project.id, name="1F", elevation=0.0)
        drawing = Drawing(id=uuid4(), project_id=project.id, filename="victim.pdf",
                          mime="application/pdf", size_bytes=10, page_count=1,
                          path="/tmp/victim-not-a-real-file.pdf",
                          content_sha256=_V2_FINGERPRINT)
        pilot = {"drawing_id": str(drawing.id), "sha256": _V2_FINGERPRINT, "revision": 1,
                 "source": {"状態": "仮", "番号": "VC1"}}
        summary = {"版": 1, "原本の指紋": _V2_FINGERPRINT, "行": [], "数": {"開いている問い": 1},
                   "問い": [{"番号": "Q1", "状態": "開いている", "入力の型": "I3",
                            "候補": ["VC1"], "問いの文": "被害者の問い"}]}
        task = BackgroundTask(id=uuid4(), organization_id=org.id,
                              name=f"{ui_pilot.READ_TASK_PREFIX}{project.id}",
                              status=TaskStatus.COMPLETED,
                              result={"pilot": pilot, "view_summary": summary})
        db.add_all([floor, drawing, task])
        await db.commit()
        return {"project_id": project.id, "floor_id": str(floor.id),
                "drawing_id": str(drawing.id), "task_id": task.id, "summary": summary}

    async def test_own_reaches_the_record_and_other_org_gets_404(
        self, client: AsyncClient, async_db_session: AsyncSession,
        test_organization: Organization, test_user: User, auth_cookies: dict,
        other_organization: Organization, other_user: User, other_auth_cookies: dict,
        monkeypatch,
    ):
        seeded = await self._seed(async_db_session, test_organization, test_user)
        await _seed_attacker(async_db_session, other_organization, other_user)
        attacker_org = other_organization.id  # rollback 後に ORM の属性を読まない
        monkeypatch.setattr(ui_pilot, "enabled",
                            lambda project_id: project_id == seeded["project_id"])
        p = seeded["project_id"]

        # 自社なら同じ URL で記録に届く（404 が許可の無さから来ていないことの確かめ）
        own = await client.get(f"/api/projects/{p}/reading-v2-view", cookies=auth_cookies)
        assert own.status_code == 200, own.text
        assert own.json() == seeded["summary"]
        own_status = await client.get(f"/api/projects/{p}/reading-v2-pilot", cookies=auth_cookies)
        assert own_status.status_code == 200, own_status.text
        assert own_status.json()["pilot"]["drawing_id"] == seeded["drawing_id"]

        monkeypatch.setattr(ui_pilot, "saved_enabled", lambda project_id: project_id == p)
        connection = await client.get(f"/api/projects/{p}/reading-v2-view/connection", cookies=auth_cookies)
        assert connection.status_code == 200 and connection.json()["status"] == "idle"

        v = {"project_id": str(p), "floor_id": seeded["floor_id"],
             "drawing_id": seeded["drawing_id"]}
        # 読取 v2 以外の資源IDは使わないので、行列の組み立てに要る分だけ乱数で埋める
        dummy = {k: str(uuid4()) for k in (
            "project_id", "floor_id", "member_id", "wall_id", "opening_id", "grid_id",
            "snapshot_id", "drawing_id", "schedule_id", "task_id", "user_id",
            "invitation_id", "org_id", "trial_id")}
        writes = [(k, m, u, kw) for k, m, u, kw, _ in _cases({**dummy, **v}, dummy)
                  if k in READING_V2_ROUTES]
        reads = [(k, "GET", u, {}) for k, u, _ in _read_cases({**dummy, **v}, dummy)
                 if k in READING_V2_ROUTES]
        assert {k for k, *_ in writes + reads} == READING_V2_ROUTES

        before = (await async_db_session.execute(text(
            "SELECT status::text, result::text FROM background_tasks WHERE id = :i"),
            {"i": seeded["task_id"]})).one()
        wrong = []
        for key, method, url, kwargs in writes + reads:
            # 通常の表示と、保存結果の接続を許可した場合の入口をそれぞれ通す。
            monkeypatch.setattr(ui_pilot, "saved_enabled",
                                lambda project_id, saved=key in SAVED_READING_ROUTES: saved and project_id == p)
            resp = await client.request(method, url, cookies=other_auth_cookies, **kwargs)
            body = resp.content
            if resp.status_code != 404 or "被害者".encode() in body or _V2_FINGERPRINT.encode() in body:
                wrong.append(f"{key} → {resp.status_code} {resp.text[:120]}")
        assert not wrong, "他社の案件IDで 404 にならない読取 v2 の入口:\n  " + "\n  ".join(wrong)

        await async_db_session.rollback()
        after = (await async_db_session.execute(text(
            "SELECT status::text, result::text FROM background_tasks WHERE id = :i"),
            {"i": seeded["task_id"]})).one()
        assert tuple(after) == tuple(before), "他社からの要求で読み取りの記録が変わりました"
        started = (await async_db_session.execute(text(
            "SELECT count(*) FROM background_tasks WHERE organization_id = :o"),
            {"o": attacker_org})).scalar_one()
        assert started == 0, "他社の要求で読み取り・計算の仕事が作られました"


class TestReadRouteCoverage:
    """全読み取りルートが上の行列に載っていることを走査で確認する"""

    NOT_IN_MATRIX: dict[str, str] = {
        "GET /api/ai/status":
            "URL に他組織を指定する口が無い。組織はログイン中の利用者から決まり、自組織の状態だけを返す",
        "GET /": "API のバージョン文字列を返すだけで、組織に属する行を読まない",
        "GET /api/health": "死活監視。SELECT 1 だけで業務データのテーブルを読まない",
        "GET /api/master-data": "部材種別・優先度の組み込み定数。組織に属さない",
        "GET /api/admin/settings": "プロセスの設定値（トークン有効期限）。DBを読まない",
        "GET /api/admin/master-data": "組み込み定数を返すだけで、組織の行を読まない",
        "GET /api/admin/ai-prompt": "組み込みの既定プロンプト文字列。DBを読まない",
        "GET /api/admin/stats":
            "識別子を返さない集計API。件数で突き合わせる専用テスト"
            "（test_aggregates_do_not_count_the_other_organization）が担当",
        "GET /api/invitations/verify/{token}":
            "招待トークンの検証。トークン自体が資格情報で、"
            "持っている時点で招待された本人。tests/test_invitations.py が担当",
    }

    def _read_routes(self) -> set[str]:
        return {f"GET {route.path}" for route in app.routes
                if isinstance(route, APIRoute) and "GET" in route.methods}

    def _covered(self) -> set[str]:
        dummy = {k: str(uuid4()) for k in (
            "project_id", "floor_id", "member_id", "wall_id", "opening_id", "grid_id",
            "snapshot_id", "drawing_id", "schedule_id", "task_id", "user_id",
            "invitation_id", "org_id", "trial_id")}
        return {c[0] for c in _read_cases(dummy, dummy)}

    def test_every_read_route_is_in_the_matrix(self):
        missing = sorted(self._read_routes() - self._covered()
                         - set(self.NOT_IN_MATRIX))
        assert not missing, (
            "組織スコープの読み取り行列に載っていないルートがあります。\n"
            "  対象: " + ", ".join(missing) + "\n"
            "  対処: _read_cases() に足すか、NOT_IN_MATRIX に理由付きで登録する")

    def test_matrix_has_no_stale_entries(self):
        known = self._read_routes()
        stale = sorted((self._covered() | set(self.NOT_IN_MATRIX)) - known)
        assert not stale, f"実在しない読み取りルートが残っています: {stale}"

    def test_exemption_reasons_are_written(self):
        thin = sorted(k for k, why in self.NOT_IN_MATRIX.items() if len(why) < 20)
        assert not thin, f"除外理由が短すぎます: {thin}"
