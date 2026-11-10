#!/usr/bin/env python3
"""画面確認（積算の設定・底盤の提案、2026-11-11）の合成データを、隔離環境の HTTP API だけで作る・戻す・読む。

    python3 -I ui_data.py seed      <fixture.json> --record <data.json> [--base http://127.0.0.1:8831]
    python3 -I ui_data.py reset     <fixture.json> --record <data.json> --label <名前>
    python3 -I ui_data.py verify    <fixture.json> --record <data.json> --label <名前>
    python3 -I ui_data.py summarize <ui フォルダ>   # 記録をまとめて ui-results.json を作る（HTTP なし）

送り先は isolated_stack.py の API（127.0.0.1:8831〜8839）だけ。ログインは isolated_stack.py が状態ディレクトリ
（FWQO_STATE_DIR）に置いた合成アカウント（credentials.json）で行い、パスワード・トークン・Cookie の値は
どこにも書かない。製品コードは import しない（標準ライブラリと HTTP だけ）。

作るもの（すべて合成。顧客のデータは使わない）:
  案件 P「画面確認 積算の設定と底盤（合成）」  階: 1F（0.0m・案件を作ると付く階）、1F-B（0.0m）、2F（3.0m）
    1F  : FS1 床板（下端 -0.300m＝床板で最も低い・名前に FS。上に壁 W1 が立つ）、W1 壁、C1・C2 柱
    1F-B: GB1 大梁（1F の W1 と立体が重なる＝高さが同じ階の確認）、S1B 床板（properties.on_ground=true）、
          DS1 土間（on_ground=true。土間は底盤の候補にしない）
    2F  : S2 床板（上に壁 W2 が立つだけ＝候補にしない）、G1 大梁、W2 壁
  案件 Q「画面確認 承認済み（合成）」: 1F に FS9 床板と C9 柱。積算して承認（確定）する
  案件 R「画面確認 柱の無い案件（合成）」: 1F に壁 2 枚だけ（「柱が0本です」と壁式構造の確認）
seed は P と Q を積算（POST /calculation/recalc → GET /spatial-calc/tasks/{id}）し、積算準備に
calculation_settings・base_slab_candidates（FS1・S1B）・floors_share_elevation（1F・1F-B）が出ることを先に確かめる。
reset は画面の確認の前に P と R を初めの状態（設定は既定・FS1/S1B の底面型枠は自動・P は要再計算なし）へ戻す。
終了値: 成功 0 / 期待と違う 1 / エラー 2
"""
import argparse
import datetime
import http.cookiejar
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.request

ALLOWED_BASE = re.compile(r"^http://127\.0\.0\.1:883[1-9]$")  # isolated_stack.py の API だけ
XFF = "198.51.100.76"  # 文書用のアドレス（実在しない接続元。ログインの回数制限の鍵を照合用と分ける）
TASK_TIMEOUT_SECONDS = 600
SETTING_KEYS = ("structure_type", "same_type_order", "foundation_beam_column", "cross_floor_contacts")
DEFAULTS = {"structure_type": "rahmen", "same_type_order": "ew_first",
            "foundation_beam_column": "column_through", "cross_floor_contacts": True}

MAIN_NAME = "画面確認 積算の設定と底盤（合成）"
APPROVED_NAME = "画面確認 承認済み（合成）"
NO_COLUMN_NAME = "画面確認 柱の無い案件（合成）"
MAIN_FLOORS = (("1F", 0.0), ("1F-B", 0.0), ("2F", 3.0))
ONE_FLOOR = (("1F", 0.0),)
# 名前, 種別, 階, 幅(x), 奥行(y), 高さ, 中心 x, 中心 y, 中心 z（階の床から）, properties
MAIN_MEMBERS = (
    ("FS1", "SLB", "1F", 6.0, 6.0, 0.3, 3.0, 3.0, -0.15, None),    # 下端 -0.300・上端 0.000
    ("W1", "WAL", "1F", 4.8, 0.2, 2.4, 3.0, 0.3, 1.2, None),       # 下端 0.000＝FS1 の上端。平面で FS1 と重なる
    ("C1", "COL", "1F", 0.6, 0.6, 2.4, 0.3, 0.3, 1.2, None),
    ("C2", "COL", "1F", 0.6, 0.6, 2.4, 5.7, 0.3, 1.2, None),
    ("GB1", "GIR", "1F-B", 4.8, 0.3, 0.6, 3.0, 0.3, 2.1, None),    # 1.800〜2.400。1F の W1 と立体が重なる
    ("S1B", "SLB", "1F-B", 6.0, 6.0, 0.15, 13.0, 3.0, -0.075, {"on_ground": True}),  # 下端 -0.150
    ("DS1", "DOM", "1F-B", 3.0, 3.0, 0.15, 11.5, 9.5, -0.075, {"on_ground": True}),  # 土間（候補にしない）
    ("S2", "SLB", "2F", 6.0, 6.0, 0.2, 3.0, 3.0, -0.1, None),      # 絶対 2.800〜3.000
    ("G1", "GIR", "2F", 4.8, 0.4, 0.6, 3.0, 0.3, -0.3, None),      # 絶対 2.400〜3.000（W1 の上端に接する）
    ("W2", "WAL", "2F", 4.8, 0.2, 2.4, 3.0, 5.7, 1.2, None),       # 絶対 3.000〜5.400。S2 の上に立つ
)
APPROVED_MEMBERS = (
    ("FS9", "SLB", "1F", 4.0, 4.0, 0.3, 2.0, 2.0, -0.15, None),
    ("C9", "COL", "1F", 0.6, 0.6, 2.4, 0.3, 0.3, 1.2, None),
)
NO_COLUMN_MEMBERS = (
    ("WR1", "WAL", "1F", 6.0, 0.2, 2.4, 3.0, 0.1, 1.2, None),
    ("WR2", "WAL", "1F", 0.2, 6.0, 2.4, 0.1, 3.0, 1.2, None),
)
CANDIDATES = ("FS1", "S1B")  # 画面で底面型枠を変える床板（reset で自動へ戻す）
FS1_REASONS = {"案件の床板で最も低く、高さ 0m（1 階の床の高さ）以下にあります（下端 -0.300m）", "名前に「FS」を含みます",
               "上に壁が立っています（W1）"}
S1B_REASONS = ["取込で地盤上の床と判定されています"]
COLUMN_HINT = "「積算の設定」で壁式構造を選んでください"


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


class Api:
    def __init__(self, base):
        if not ALLOWED_BASE.match(base):
            raise SystemExit(f"隔離環境以外には送りません: {base}")
        self.base = base
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.log = []  # 送った要求（方法・パス・状態）。本文は残さない

    def request(self, method, path, body=None, timeout=180):
        headers = {"X-Forwarded-For": XFF}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as res:
                raw, code = res.read(), res.status
        except urllib.error.HTTPError as err:
            raw, code = err.read(), err.code
        self.log.append({"method": method, "path": re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "{id}", path), "status": code})
        try:
            return code, json.loads(raw)
        except ValueError:
            return code, raw[:300].decode("utf-8", "replace")

    def must(self, method, path, body=None, ok=(200, 201, 202)):
        code, payload = self.request(method, path, body)
        if code not in ok:
            raise RuntimeError(f"{method} {path} が {code} を返しました: {str(payload)[:400]}")
        return payload


def credentials():
    root = Path(os.environ.get("FWQO_STATE_DIR") or Path.home() / ".cache" / "formwork-cad-fwqo")
    return json.loads((root / "credentials.json").read_text())


def login(base):
    cred = credentials()
    if cred.get("base") != base:
        raise RuntimeError(f"合成アカウントの環境（{cred.get('base')}）と送り先（{base}）が違います")
    api = Api(base)
    payload = api.must("POST", "/api/auth/login", {"email": cred["email"], "password": cred["password"]})
    if not (isinstance(payload, dict) and payload.get("status") == "success"):
        raise RuntimeError("合成アカウントでログインできませんでした")
    return api, {"stack_id": cred.get("stack_id"), "commit": cred.get("commit")}


def recalculate(api, project_id):
    started = time.monotonic()
    accepted = api.must("POST", f"/api/projects/{project_id}/calculation/recalc", ok=(202,))
    task_id = accepted["task_id"]
    deadline = time.time() + TASK_TIMEOUT_SECONDS
    while time.time() < deadline:
        time.sleep(2)
        task = api.must("GET", f"/api/spatial-calc/tasks/{task_id}")
        if task.get("status") in ("COMPLETED", "FAILED"):
            if task["status"] != "COMPLETED":
                raise RuntimeError(f"再計算が完了しませんでした: {task.get('status')} {task.get('error')}")
            return round(time.monotonic() - started, 1)
    raise RuntimeError("再計算が時間内に終わりませんでした")


def create_project(api, name, floors, members):
    project = api.must("POST", "/api/projects", {"name": name})
    floor_ids = {project["floors"][0]["name"]: project["floors"][0]["id"]}
    default_floor = {"name": project["floors"][0]["name"], "elevation": project["floors"][0].get("elevation")}
    for floor_name, elevation in floors:
        if floor_name in floor_ids:
            continue
        floor = api.must("POST", f"/api/projects/{project['id']}/floors", {"name": floor_name, "elevation": elevation})
        floor_ids[floor_name] = floor["id"]
    member_ids = {}
    for member_name, kind, floor_name, w, d, h, x, y, z, properties in members:
        body = {"type": kind, "name": member_name, "width": w, "depth": d, "height": h,
                "pos_x": x, "pos_y": y, "pos_z": z}
        if properties is not None:
            body["properties"] = properties
        created = api.must("POST", f"/api/floors/{floor_ids[floor_name]}/members", body)
        member_ids[member_name] = created["id"]
    return {"id": project["id"], "name": project.get("name"), "default_floor": default_floor,
            "floors": floor_ids, "members": member_ids}


def project_state(api, project_id):
    """案件の設定（4 つ）・承認・要再計算・床板と土間の底面型枠"""
    detail = api.must("GET", f"/api/projects/{project_id}")
    settings = detail.get("settings") or {}
    members = {m["name"]: m for floor in detail.get("floors", []) for m in floor.get("members", [])}
    return {
        "settings_keys_stored": {k: settings[k] for k in SETTING_KEYS if k in settings},
        "status": settings.get("status"),
        "calculation_stale": detail.get("calculation_stale_at") is not None,
        "calculation_stale_reason": detail.get("calculation_stale_reason"),
        "floors": [{"name": f.get("name"), "elevation": f.get("elevation"), "members": len(f.get("members", []))}
                   for f in detail.get("floors", [])],
        "bottom_face_policy": {name: members[name].get("bottom_face_policy") for name in members
                               if members[name].get("type") in ("SLB", "SLA", "DOM")},
    }


def readiness_state(api, project_id):
    data = api.must("GET", f"/api/projects/{project_id}/readiness")
    items = {item["key"]: item for item in data.get("items", [])}
    out = {"items": [{"key": i["key"], "level": i.get("level"), "label_ja": i.get("label_ja")} for i in data.get("items", [])],
           "summary": data.get("summary"), "next_action": (data.get("next_action") or {}).get("key")}
    settings_item = items.get("calculation_settings")
    if settings_item:
        out["calculation_settings"] = {"level": settings_item.get("level"), "label_ja": settings_item.get("label_ja"),
                                       "hint_ja": settings_item.get("hint_ja"), "settings": settings_item.get("settings")}
    slab_item = items.get("base_slab_candidates")
    if slab_item:
        out["base_slab_candidates"] = {
            "level": slab_item.get("level"), "label_ja": slab_item.get("label_ja"), "count": slab_item.get("count"),
            "hint_ja": slab_item.get("hint_ja"),
            "members": [{"floor_name": m.get("floor_name"), "name": m.get("name"), "reasons": m.get("reasons")}
                        for m in slab_item.get("members") or []]}
    floors_item = items.get("floors_share_elevation")
    if floors_item:
        out["floors_share_elevation"] = {
            "level": floors_item.get("level"), "label_ja": floors_item.get("label_ja"), "count": floors_item.get("count"),
            "hint_ja": floors_item.get("hint_ja"),
            "floors": [{"name": f.get("name"), "elevation": f.get("elevation")} for f in floors_item.get("floors") or []]}
    columns_item = items.get("columns")
    if columns_item:
        out["columns"] = {"level": columns_item.get("level"), "label_ja": columns_item.get("label_ja"),
                          "hint_ja": columns_item.get("hint_ja")}
    return out


def merge_record(path, key, data):
    path = Path(path)
    current = json.loads(path.read_text()) if path.exists() else {}
    current[key] = data
    path.write_text(json.dumps(current, ensure_ascii=False, indent=1) + "\n")


def check(results, name, passed, detail=None):
    results.append({"check": name, "passed": bool(passed), "detail": detail})
    return passed


def candidate_names(ready):
    return sorted(m["name"] for m in (ready.get("base_slab_candidates") or {}).get("members", []))


# ------------------------------------------------------------------------------------------------ seed
def seed(args):
    api, stack = login(args.base)
    record = {"started_at_utc": now(), "stack": stack, "checks": []}
    checks = record["checks"]
    main = create_project(api, MAIN_NAME, MAIN_FLOORS, MAIN_MEMBERS)
    record["main_before_recalc"] = {"readiness": readiness_state(api, main["id"])}  # 参考（積算の前）
    record["main_recalc_seconds"] = recalculate(api, main["id"])
    state = project_state(api, main["id"])
    ready = readiness_state(api, main["id"])
    record["main_after_recalc"] = {"project": state, "readiness": ready}
    check(checks, "案件を作ると付く階は 1F・0.0m", main["default_floor"] == {"name": "1F", "elevation": 0.0},
          main["default_floor"])
    check(checks, "積算の後は要再計算でない", not state["calculation_stale"], state["calculation_stale_reason"])
    settings_item = ready.get("calculation_settings") or {}
    check(checks, "積算準備に calculation_settings（4 つとも既定）",
          settings_item.get("label_ja") == "積算の設定" and settings_item.get("settings") is not None
          and all((settings_item["settings"].get(k) or {}).get("value") == DEFAULTS[k]
                  and (settings_item["settings"].get(k) or {}).get("default") == DEFAULTS[k] for k in SETTING_KEYS),
          settings_item)
    slab_item = ready.get("base_slab_candidates") or {}
    by_name = {m["name"]: m for m in slab_item.get("members", [])}
    check(checks, "積算準備に base_slab_candidates（床板の FS1・S1B の 2 件。土間 DS1 と壁が立つだけの S2 は出ない）",
          slab_item.get("label_ja") == "底盤の可能性がある床板" and slab_item.get("count") == 2
          and candidate_names(ready) == ["FS1", "S1B"], {"count": slab_item.get("count"), "names": candidate_names(ready)})
    check(checks, "FS1 の理由（最も低い・名前に FS・上に壁 W1 を添える）",
          set((by_name.get("FS1") or {}).get("reasons") or []) == FS1_REASONS, (by_name.get("FS1") or {}).get("reasons"))
    check(checks, "S1B の理由（地盤上）", (by_name.get("S1B") or {}).get("reasons") == S1B_REASONS,
          (by_name.get("S1B") or {}).get("reasons"))
    floors_item = ready.get("floors_share_elevation") or {}
    check(checks, "積算準備に floors_share_elevation（立体が重なる 1F・1F-B）",
          floors_item.get("label_ja") == "高さが同じ階があります" and floors_item.get("count") == 2
          and sorted(f["name"] for f in floors_item.get("floors", [])) == ["1F", "1F-B"], floors_item)
    check(checks, "柱がある案件に「柱が0本です」は出ない", "columns" not in ready, ready.get("columns"))

    # 補助（API の契約 5.1）: 既定と同じ値を書く・外すだけでは要再計算にしない
    code, _ = api.request("PUT", f"/api/projects/{main['id']}", {"settings": {"structure_type": "rahmen"}})
    after_explicit = project_state(api, main["id"])
    code2, _ = api.request("PUT", f"/api/projects/{main['id']}", {"settings": {"structure_type": None}})
    after_remove = project_state(api, main["id"])
    record["contract_explicit_default"] = {"put_explicit_default_status": code, "after_explicit_default": after_explicit,
                                           "put_null_status": code2, "after_null": after_remove}
    check(checks, "既定と同じ値を明示しても要再計算にならない（5.1）",
          code == 200 and after_explicit["settings_keys_stored"] == {"structure_type": "rahmen"}
          and not after_explicit["calculation_stale"], after_explicit)
    check(checks, "既定と同じ値のキーを外しても要再計算にならない（5.1）",
          code2 == 200 and after_remove["settings_keys_stored"] == {} and not after_remove["calculation_stale"],
          after_remove)

    # 柱の無い案件（ラーメン構造のままなら「柱が0本です」が積算の設定を案内する文で出る）
    no_column = create_project(api, NO_COLUMN_NAME, ONE_FLOOR, NO_COLUMN_MEMBERS)
    no_column_ready = readiness_state(api, no_column["id"])
    record["no_column_readiness"] = no_column_ready
    columns = no_column_ready.get("columns") or {}
    check(checks, "柱の無い案件（ラーメン構造）に「柱が0本です」が積算の設定を案内する文で出る",
          columns.get("label_ja") == "柱が0本です" and columns.get("level") == "warning"
          and COLUMN_HINT in (columns.get("hint_ja") or ""), columns)

    # 承認済みの案件（積算 → 対応範囲 → 承認）
    approved = create_project(api, APPROVED_NAME, ONE_FLOOR, APPROVED_MEMBERS)
    record["approved_recalc_seconds"] = recalculate(api, approved["id"])
    scope = api.must("GET", f"/api/projects/{approved['id']}/calculation-scope")
    blockers = [{"code": i.get("code"), "member": i.get("member_name"), "message": i.get("message_ja")}
                for i in scope.get("issues", []) if i.get("level") == "blocker"]
    record["approved_scope"] = {"summary": scope.get("summary"), "blockers": blockers,
                                "issues": [{"code": i.get("code"), "level": i.get("level"), "member": i.get("member_name")}
                                           for i in scope.get("issues", [])]}
    approval = {"attempted": False}
    if not blockers:
        body = {"safety_factor": 1.0, "comment": "画面確認（合成データ）", "scope_fingerprint": scope["fingerprint"]}
        if (scope.get("summary") or {}).get("requires_scope_review"):
            body["scope_review"] = {"fingerprint": scope["fingerprint"], "reason": "合成データの画面確認のため（数量の検算は対象外）"}
        code, payload = api.request("POST", f"/api/projects/{approved['id']}/approve", body)
        approval = {"attempted": True, "status": code, "body": str(payload)[:300] if code != 200 else None,
                    "with_scope_review": "scope_review" in body}
    record["approval"] = approval
    approved_state = project_state(api, approved["id"])
    record["approved_state"] = approved_state
    is_approved = approved_state["status"] == "approved"
    check(checks, "案件 Q を承認（確定）できた", is_approved, approval)
    if is_approved:
        code, payload = api.request("PUT", f"/api/projects/{approved['id']}",
                                    {"settings": {"same_type_order": "ns_first"}})
        after = project_state(api, approved["id"])
        record["approved_put_settings"] = {"status": code, "detail": str(payload)[:300],
                                           "settings_after": after["settings_keys_stored"]}
        check(checks, "承認済みの案件の積算の設定は API が 409 で断り、値は変わらない",
              code == 409 and after["settings_keys_stored"] == {}, record["approved_put_settings"])
        record["approved_readiness"] = readiness_state(api, approved["id"])

    fixture = {"created_at_utc": now(), "base": args.base, "stack": stack, "main": main, "approved": approved,
               "approved_ok": is_approved, "no_column": no_column, "candidates": list(CANDIDATES), "defaults": DEFAULTS}
    Path(args.fixture).write_text(json.dumps(fixture, ensure_ascii=False, indent=1) + "\n")
    record["fixture"] = str(Path(args.fixture).name)
    record["requests"] = api.log
    record["finished_at_utc"] = now()
    record["passed"] = all(c["passed"] for c in checks)
    merge_record(args.record, "seed", record)
    return record


# ------------------------------------------------------------------------------------------------ reset / verify
def reset(args):
    fixture = json.loads(Path(args.fixture).read_text())
    api, _stack = login(fixture["base"])
    main, no_column = fixture["main"], fixture["no_column"]
    record = {"started_at_utc": now(), "label": args.label, "actions": [], "checks": []}
    before = project_state(api, main["id"])
    record["before"] = before
    by_floor = {}
    for name in CANDIDATES:
        if before["bottom_face_policy"].get(name) is not None:
            floor_name = next(floor for member, _kind, floor, *_rest in MAIN_MEMBERS if member == name)
            by_floor.setdefault(main["floors"][floor_name], []).append(main["members"][name])
    for floor_id, member_ids in by_floor.items():
        result = api.must("PATCH", f"/api/floors/{floor_id}/members/bulk-update",
                          {"member_ids": member_ids, "updates": {"bottom_face_policy": None}})
        record["actions"].append({"bulk_update_null": len(member_ids), "updated_count": result.get("updated_count")})
    for project, key in ((main, "main"), (no_column, "no_column")):
        stored = [k for k in SETTING_KEYS if k in project_state(api, project["id"])["settings_keys_stored"]]
        if stored:
            api.must("PUT", f"/api/projects/{project['id']}", {"settings": {k: None for k in stored}})
            record["actions"].append({"settings_reset": key, "keys": stored})
    record["recalc_seconds"] = recalculate(api, main["id"])
    after = project_state(api, main["id"])
    ready = readiness_state(api, main["id"])
    no_column_after = project_state(api, no_column["id"])
    no_column_ready = readiness_state(api, no_column["id"])
    record["after"] = {"project": after, "readiness": ready, "no_column": no_column_after,
                       "no_column_readiness": no_column_ready}
    check(record["checks"], "P の設定は既定（4 つとも書かれていない）", after["settings_keys_stored"] == {},
          after["settings_keys_stored"])
    check(record["checks"], "P は要再計算でない", not after["calculation_stale"], after["calculation_stale_reason"])
    check(record["checks"], "FS1・S1B の底面型枠は自動（NULL）",
          all(after["bottom_face_policy"].get(n) is None for n in CANDIDATES), after["bottom_face_policy"])
    check(record["checks"], "底盤の候補は FS1・S1B", candidate_names(ready) == ["FS1", "S1B"], candidate_names(ready))
    check(record["checks"], "高さが同じ階は 1F・1F-B",
          sorted(f["name"] for f in (ready.get("floors_share_elevation") or {}).get("floors", [])) == ["1F", "1F-B"],
          ready.get("floors_share_elevation"))
    check(record["checks"], "R の設定は既定で「柱が0本です」が出る",
          no_column_after["settings_keys_stored"] == {} and (no_column_ready.get("columns") or {}).get("label_ja") == "柱が0本です",
          {"settings": no_column_after["settings_keys_stored"], "columns": no_column_ready.get("columns")})
    record["requests"] = api.log
    record["finished_at_utc"] = now()
    record["passed"] = all(c["passed"] for c in record["checks"])
    merge_record(args.record, f"reset:{args.label}", record)
    return record


def verify(args):
    fixture = json.loads(Path(args.fixture).read_text())
    api, _stack = login(fixture["base"])
    record = {"at_utc": now(), "label": args.label,
              "main": {"project": project_state(api, fixture["main"]["id"]),
                       "readiness": readiness_state(api, fixture["main"]["id"])},
              "approved": {"project": project_state(api, fixture["approved"]["id"])},
              "no_column": {"project": project_state(api, fixture["no_column"]["id"]),
                            "readiness": readiness_state(api, fixture["no_column"]["id"])}}
    record["requests"] = api.log
    merge_record(args.record, f"verify:{args.label}", record)
    return record


# ------------------------------------------------------------------------------------------------ summarize
def summarize(args):
    folder = Path(args.folder)

    def load(name):
        return json.loads((folder / name).read_text()) if (folder / name).exists() else None

    data, stack, image, gates = load("data.json") or {}, load("stack.json") or {}, load("image.json") or {}, load("gates.json")
    browsers = {path.stem.split("-", 1)[1]: json.loads(path.read_text()) for path in sorted(folder.glob("browser-*.json"))}
    up, down = stack.get("up") or {}, stack.get("down") or {}
    summary = {"made_at_utc": now(), "image": image,
               "stack": {"up_commit": up.get("commit"), "up_image_ids": up.get("image_ids"),
                         "alembic_at_head": up.get("alembic_at_head"), "worker_ping": up.get("worker_ping"),
                         "down_clean": down.get("clean")},
               "data": {}, "browser": {}, "gates": gates}
    for key, value in data.items():
        if isinstance(value, dict) and "checks" in value:
            summary["data"][key] = {"passed": value.get("passed"), "checks": len(value["checks"]),
                                    "failed": [c["check"] for c in value["checks"] if not c["passed"]]}
        elif key.startswith("error:"):
            summary["data"][key] = value
    totals = {"checks": 0, "failed": 0, "page_errors": 0, "unexpected_writes": 0, "allowed_writes": 0,
              "api_4xx_5xx": 0, "external_blocked": 0}
    for width, report in browsers.items():
        failed = [c["name"] for c in report.get("checks", []) if not c.get("passed")]
        allowed = [r for r in report.get("non_get_requests", []) if r.get("allowed")]
        summary["browser"][width] = {
            "exit_code": report.get("exit_code"), "checks": len(report.get("checks", [])), "failed": failed,
            "page_errors": len(report.get("page_errors", [])), "unexpected_writes": len(report.get("unexpected_writes", [])),
            "allowed_writes": [f"{r['method']} {r['path']}（{r['allowed']}）" for r in allowed],
            "api_4xx_5xx": report.get("api_failures", []), "external_blocked": len(report.get("external_blocked", [])),
            "source_unchanged": report.get("source_unchanged"), "image_source": report.get("image_source"),
            "screenshots": report.get("screenshots", [])}
        totals["checks"] += len(report.get("checks", []))
        totals["failed"] += len(failed)
        totals["page_errors"] += len(report.get("page_errors", []))
        totals["unexpected_writes"] += len(report.get("unexpected_writes", []))
        totals["allowed_writes"] += len(allowed)
        totals["api_4xx_5xx"] += len(report.get("api_failures", []))
        totals["external_blocked"] += len(report.get("external_blocked", []))
    summary["totals"] = totals
    regression = load("regression.json")
    if regression:
        summary["regression"] = {
            "exit_code": regression.get("exit_code"), "checks": len(regression.get("checks", [])),
            "failed": [f"{c['width']} {c['name']}" for c in regression.get("checks", []) if not c.get("passed")],
            "page_errors": len(regression.get("page_errors", [])), "unexpected_writes": len(regression.get("unexpected_writes", [])),
            "api_4xx_5xx": regression.get("api_failures", []), "non_get_requests": regression.get("non_get_requests", []),
            "source_unchanged": regression.get("source_unchanged"), "matches_commit": regression.get("matches_commit"),
            "stack": {"up_commit": ((load("stack-regression.json") or {}).get("up") or {}).get("commit"),
                      "down_clean": ((load("stack-regression.json") or {}).get("down") or {}).get("clean")}}
    (folder / "ui-results.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n")
    print(json.dumps({"totals": totals, "browser": {w: {k: v for k, v in b.items() if k in ("exit_code", "checks", "failed")}
                                                    for w, b in summary["browser"].items()}}, ensure_ascii=False))
    return summary


def main():
    parser = argparse.ArgumentParser(description="画面確認の合成データ（隔離環境専用）")
    sub = parser.add_subparsers(dest="action", required=True)
    for name in ("seed", "reset", "verify"):
        p = sub.add_parser(name)
        p.add_argument("fixture")
        p.add_argument("--record", required=True)
        if name == "seed":
            p.add_argument("--base", default="http://127.0.0.1:8831")
        else:
            p.add_argument("--label", required=True)
    p = sub.add_parser("summarize")
    p.add_argument("folder")
    args = parser.parse_args()
    if args.action == "summarize":
        summarize(args)
        return 0
    try:
        result = {"seed": seed, "reset": reset, "verify": verify}[args.action](args)
    except Exception as error:  # 失敗は失敗として残す
        merge_record(args.record, f"error:{args.action}:{getattr(args, 'label', '')}",
                     {"at_utc": now(), "error": f"{type(error).__name__}: {error}"})
        print(f"エラー: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    failed = [c["check"] for c in result.get("checks", []) if not c["passed"]]
    print(json.dumps({"action": args.action, "checks": len(result.get("checks", [])), "failed": failed},
                     ensure_ascii=False))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
