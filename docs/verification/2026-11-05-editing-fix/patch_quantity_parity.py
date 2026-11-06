#!/usr/bin/env python3
"""保存の経路（古い PUT / 新しい PATCH）を変えても数量が変わらないことの独立照合。

製品コードを import せず、標準ライブラリと HTTP API だけで動く。期待値は下の表に Decimal の定数で書き、
起動時に同じ式を Decimal で計算し直して定数と合うことを確かめる（書き間違いの検出）。
製品の出力を期待値に使わない。判定は部材別だけで行い、総量では判定しない。

使い方:
    python3 -I patch_quantity_parity.py --mode put|patch --timing immediate|settled \
        --api http://127.0.0.1:8821 --org g --output 結果.json

終了値: 0=全部材一致 / 1=不一致あり / 2=エラー（途中で失敗した。一致扱いにしない）

手順: 間違った寸法または寸法なしで部材を作る → 正しい値へ 1 項目ずつ編集（表のセルで順に直すのと同じ）
      → timing の分だけ待つ → HTTP API から積算を実行して Celery の完了を待つ
      → 部材別に 面積・体積・計算状態・calculation_reasons の有無・保存された入力 を照合する。

timing:
    immediate  最後の編集の直後に積算する（裏の形状更新の待機中に重なる）
    settled    裏の形状更新が終わるまで 12 秒待ってから積算する（静止 1.5 秒・最長 10 秒の後）

PUT の経路: 画面の旧 updateMember と同じく、GET した部材全体に変更を重ねて送る（geometry も送り返す）。
    面積 0 の輪郭を送り返すと入力検査で 422 になる（監査 ux-flow-03）。したがって PUT では
    「寸法なし」から始められないので、その部材は --mode put の時だけ間違った寸法から始める。
    結果の start 欄に実際の始め方を残す。最終の入力と期待値は同じ。

期待値の根拠:
    正典 = docs/formwork_calculation_explanation.md
    規則表 = docs/verification/2026-10-06-product-refinement/rule-coverage.md
    R1 丸め 面積 0.01㎡・体積 0.001m³ 四捨五入、部材ごと（正典 2.6）
    R2 開口 0.5㎡超は控除。型枠は両面、体積は面積×厚さを 1 回（正典 2.1）
    R3 同幅柱と梁は先側（柱）の接続面を面積によらず控除（正典 2.3、規則表 COL）
    R4 対象面 柱=周長×高さ、梁=(幅+せい×2)×長さ、壁=長さ×高さ×2、床板=底面（規則表）
    R5 階段: 正典 2.5 は式を持たない。面の取り方は docs/2026-07-31-product-audit.md:112,
       docs/bottom-formwork-area.md:33 の記述（底板=幅×斜長、蹴上=蹴上×幅×段数、ささら=斜長×せい×2、
       踊り場=幅×奥行）に従う。体積は三角柱 幅×水平×高さ/2。式の業務確定は檀社長ヒアリング待ちと
       製品の注記にあり、ここは「保存経路で数量が変わらないこと」の照合に使う。基準適合の確認ではない。
    R6 勾配: 正典に式がない。docs/2026-08-12-competitive-assessment.md:54-56,132 の記述
       （建築数量積算基準 H/L>3/10 で上面を計測）と、床板の上面=平面積×√(1+(H/L)²) に従う。
       同じく基準適合の確認ではない。
    小口を拾う場合と 1.0㎡超の接続は業務仕様待ちなので使わない（settings.edge_face_policy=exclude）。
"""
import argparse
import datetime
import http.cookiejar
import json
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from decimal import ROUND_HALF_UP, Decimal

ALLOWED_API = re.compile(r"^http://127\.0\.0\.1:8821$")  # 隔離環境 fwfix だけ
PASSWORD = "Audit-Local-2026!"  # 隔離環境専用の合成パスワード。実環境の認証情報ではない
XFF = "198.51.100.68"
SETTLE_SECONDS = 12
TASK_TIMEOUT_SECONDS = 600
PUT_BODY_FIELDS = (
    "type", "name", "width", "height", "depth", "grid_id_x", "grid_id_y",
    "offset_x", "offset_y", "offset_z", "pos_x", "pos_y", "pos_z", "geometry",
    "is_confirmed", "is_locked", "is_deleted", "formwork_type", "location_type",
    "properties", "needs_review", "review_reason", "bottom_face_policy",
    "source_drawing_id", "source_page", "source_bbox",
)


def D(value):
    return Decimal(str(value))


def area2(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def volume3(value):
    return value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


STAIR_SLANT = D(13).sqrt()  # 水平 3.0・高さ 2.0 の斜長 √(9+4)=3.605551275...
STAIR_PROPS = {"step_count": 10, "riser": 200, "tread": 300, "side_depth": 300,
               "landing_width": 1.2, "landing_depth": 1.5}

# 階段の面積（丸め前）
STAIR_SOFFIT = D("1.2") * STAIR_SLANT      # 4.32666153...
STAIR_RISERS = D("0.2") * D("1.2") * 10    # 2.40
STAIR_SIDES = STAIR_SLANT * D("0.3") * 2   # 2.16333076...
STAIR_LANDING = D("1.2") * D("1.5")        # 1.80
STAIR_TREADS = D("0.3") * D("1.2") * 10    # 3.60（基準「踏面及び蹴上げ」。2026-11-06 に追加）

# 表の 1 行: 名前, 種別, 階の中の位置(x, y, pos_z), 最終の入力, 期待の面積・体積（定数）,
#            計算し直し（定数の検算）, 式の説明, 始め方, 編集の手順
MEMBERS = [
    {
        "key": "K-COL-ALONE", "type": "COL", "pos": (0, 0, "1.5"),
        "final": {"width": "0.6", "depth": "0.8", "height": "3.0"},
        "expected_area": Decimal("8.40"), "expected_volume": Decimal("1.440"),
        "check": ((D("0.6") + D("0.8")) * 2 * D("3.0"), D("0.6") * D("0.8") * D("3.0")),
        "formula": "2×(0.6+0.8)×3.0=8.40 / 0.6×0.8×3.0=1.440", "rule": "R1 R4",
        "start": {"patch": {"no_dimensions": True}, "put": {"width": 0.5, "depth": 0.5, "height": 2.5}},
        "edits": [{"width": 0.6}, {"depth": 0.8}, {"height": 3.0}],
    },
    {
        "key": "L-COL-1", "type": "COL", "pos": (100, 40, "1.5"),
        "final": {"width": "0.6", "depth": "0.6", "height": "3.0"},
        "expected_area": Decimal("6.78"), "expected_volume": Decimal("1.080"),
        "check": ((D("0.6") + D("0.6")) * 2 * D("3.0") - D("0.6") * D("0.7"), D("0.6") * D("0.6") * D("3.0")),
        "formula": "周長2.4×3.0=7.20 − 同幅梁の接続 0.6×0.7=0.42 → 6.78 / 1.080", "rule": "R3",
        "start": {"patch": {"width": 0.5, "depth": 0.5, "height": 2.0}, "put": {"width": 0.5, "depth": 0.5, "height": 2.0}},
        "edits": [{"height": 3.0}, {"width": 0.6}, {"depth": 0.6}],
    },
    {
        "key": "L-COL-2", "type": "COL", "pos": (106, 40, "1.5"),
        "final": {"width": "0.6", "depth": "0.6", "height": "3.0"},
        "expected_area": Decimal("6.78"), "expected_volume": Decimal("1.080"),
        "check": ((D("0.6") + D("0.6")) * 2 * D("3.0") - D("0.6") * D("0.7"), D("0.6") * D("0.6") * D("3.0")),
        "formula": "周長2.4×3.0=7.20 − 同幅梁の接続 0.6×0.7=0.42 → 6.78 / 1.080", "rule": "R3",
        "start": {"patch": {"no_dimensions": True}, "put": {"width": 0.4, "depth": 0.4, "height": 2.0}},
        "edits": [{"width": 0.6}, {"depth": 0.6}, {"height": 3.0}],
    },
    {
        "key": "L-GIR", "type": "GIR", "pos": (103, 40, "2.65"),
        "final": {"width": "5.4", "depth": "0.6", "height": "0.7"},
        "expected_area": Decimal("10.80"), "expected_volume": Decimal("2.268"),
        "check": ((D("0.6") + D("0.7") * 2) * D("5.4"), D("0.6") * D("0.7") * D("5.4")),
        "formula": "(0.6+0.7×2)×5.4=10.80 / 0.6×0.7×5.4=2.268", "rule": "R3 R4 同幅の接続は柱側で控除",
        "start": {"patch": {"width": 5.0, "depth": 0.3, "height": 0.6}, "put": {"width": 5.0, "depth": 0.3, "height": 0.6}},
        "edits": [{"width": 5.4}, {"depth": 0.6}, {"height": 0.7}],
    },
    {
        "key": "M-WAL-OPENING", "type": "WAL", "pos": (0, 60, "1.5"),
        "final": {"width": "5.0", "depth": "0.2", "height": "3.0"},
        "expected_area": Decimal("30.18"), "expected_volume": Decimal("2.898"),
        "check": (D("5.0") * D("3.0") * 2 + D("0.2") * D("3.0") * 2 - D("1.0") * D("0.51") * 2,
                  D("5.0") * D("0.2") * D("3.0") - D("1.0") * D("0.51") * D("0.2")),
        "formula": "5.0×3.0×2=30.00 + 空いた両端0.2×3.0×2=1.20 − 開口0.51×2面=30.18 / 3.000 − 0.51×0.2=2.898（端は 2026-11-06 の基準どおりの規則）", "rule": "R2 R4",
        # 開口は間違った寸法の時に付け、後から壁の寸法を直す
        "start": {"patch": {"width": 4.0, "depth": 0.2, "height": 2.5}, "put": {"width": 4.0, "depth": 0.2, "height": 2.5}},
        "opening": {"type": "WINDOW", "name": "M-O", "width": 1.0, "height": 0.51, "offset_x": 2.0, "offset_z": 1.0},
        "edits": [{"width": 5.0}, {"height": 3.0}],
    },
    {
        "key": "N-STR", "type": "STR", "pos": (200, 0, "1.0"),
        "final": {"width": "1.2", "depth": "3.0", "height": "2.0"},
        "expected_area": Decimal("14.29"), "expected_volume": Decimal("3.600"),
        "check": (STAIR_SOFFIT + STAIR_RISERS + STAIR_SIDES + STAIR_LANDING + STAIR_TREADS, D("1.2") * D("3.0") * D("2.0") / 2),
        "formula": "底板1.2×√13=4.3267 + 蹴上0.2×1.2×10=2.40 + 踏面0.3×1.2×10=3.60 + ささら√13×0.3×2=2.1633 + 踊り場1.2×1.5=1.80 = 14.29 / 1.2×3.0×2.0/2=3.600",
        "rule": "R5",
        "start": {"patch": {"no_dimensions": True}, "put": {"width": 1.0, "depth": 2.0, "height": 1.5}},
        "edits": [{"width": 1.2}, {"depth": 3.0}, {"height": 2.0}, {"properties": STAIR_PROPS}],
    },
    {
        # 蹴上の欄を空にする。旧画面は `|| 0` で 0 を保存し、新しい経路はキーを消す。
        # 2026-11-06 の基準どおりの規則で、蹴上が未入力の階段は入力不足（計算対象外）。数を 0 や確定値として扱わない。
        "key": "N-STR-RISER-BLANK", "type": "STR", "pos": (210, 0, "1.0"),
        "final": {"width": "1.2", "depth": "3.0", "height": "2.0"},
        "expected_area": Decimal("0"), "expected_volume": Decimal("0"), "expected_status": "excluded",
        "check": (D("0"), D("0")),
        "formula": "蹴上が未入力なので計算対象外（状態で判定し、数は比べない）", "rule": "R5",
        "start": {"patch": {"width": 1.2, "depth": 3.0, "height": 2.0, "properties": STAIR_PROPS},
                  "put": {"width": 1.2, "depth": 3.0, "height": 2.0, "properties": STAIR_PROPS}},
        "edits": [{"properties": {"riser": {"put": 0, "patch": None}}}],
    },
    {
        "key": "P-SLB-SLOPE", "type": "SLB", "pos": (300, 0, "2.925"),
        "final": {"width": "5.0", "depth": "4.0", "height": "0.15"},
        "expected_area": Decimal("41.54"), "expected_volume": Decimal("3.000"),
        "check": (D("5.0") * D("4.0") + D("5.0") * D("4.0") * (1 + (D("400") / D("1000")) ** 2).sqrt(),
                  D("5.0") * D("4.0") * D("0.15")),
        "formula": "底面20.00 + 上面 20.00×√(1+0.4²)=21.5407 = 41.54 / 3.000", "rule": "R4 R6 勾配 0.4 > 3/10",
        "start": {"patch": {"width": 4.0, "depth": 4.0, "height": 0.2}, "put": {"width": 4.0, "depth": 4.0, "height": 0.2}},
        "edits": [{"width": 5.0}, {"height": 0.15}, {"properties": {"slope_rise": 400, "slope_run": 1000}}],
    },
]


def self_check():
    """定数の期待値と、同じ式を Decimal で計算し直した値が合うことを確かめる"""
    for row in MEMBERS:
        area, volume = row["check"]
        if area2(area) != row["expected_area"] or volume3(volume) != row["expected_volume"]:
            raise SystemExit(f"期待値の定数と式が合いません: {row['key']} {area2(area)} {volume3(volume)}")


class Api:
    def __init__(self, base):
        if not ALLOWED_API.match(base):
            raise SystemExit(f"隔離環境以外には送りません: {base}")
        self.base = base
        self.token = None
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, method, path, body=None, timeout=120):
        headers = {"X-Forwarded-For": XFF}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=timeout) as res:
                raw, code = res.read(), res.status
        except urllib.error.HTTPError as err:
            raw, code = err.read(), err.code
        try:
            return code, json.loads(raw)
        except ValueError:
            return code, raw[:300].decode("utf-8", "replace")

    def must(self, method, path, body=None, ok=(200, 201, 202)):
        code, payload = self.request(method, path, body)
        if code not in ok:
            raise RuntimeError(f"{method} {path} が {code} を返しました: {str(payload)[:400]}")
        return payload


def for_mode(value, mode):
    """{put: x, patch: y} の形なら mode の値を返す"""
    return value[mode] if isinstance(value, dict) and set(value) == {"put", "patch"} else value


def mode_props(props, mode):
    return {key: for_mode(val, mode) for key, val in props.items()}


def create_member(api, floor_id, row, mode):
    start = row["start"][mode]
    x, y, z = row["pos"]
    body = {"type": row["type"], "name": row["key"], "pos_x": x, "pos_y": y, "pos_z": float(z)}
    if not start.get("no_dimensions"):
        body.update({k: v for k, v in start.items() if k in ("width", "depth", "height")})
        if start.get("properties"):
            body["properties"] = dict(start["properties"])
    return api.must("POST", f"/api/floors/{floor_id}/members", body), ("寸法なし" if start.get("no_dimensions") else "間違った寸法")


def put_edit(api, member, edit, mode):
    """画面の旧 updateMember と同じ全項目送信。GET した値に変更を重ねて送る。"""
    body = {field: member.get(field) for field in PUT_BODY_FIELDS}
    for field, value in edit.items():
        if field == "properties":
            body["properties"] = {**(member.get("properties") or {}), **mode_props(value, mode)}
        else:
            body[field] = value
    return api.must("PUT", f"/api/members/{member['id']}", body)


def patch_edit(api, member, edit, mode):
    """変更した項目と、その項目の元の値だけを送る。"""
    changes, expected = {}, {}
    for field, value in edit.items():
        if field == "properties":
            props = mode_props(value, mode)
            changes["properties"] = props
            saved = member.get("properties") or {}
            expected["properties"] = {key: saved.get(key) for key in props}
        else:
            changes[field] = value
            expected[field] = member.get(field)
    return api.must("PATCH", f"/api/members/{member['id']}", {"changes": changes, "expected": expected})


def edit_all(api, created, mode):
    """部材ごとの編集を 1 回ずつ順番に回す（表で順に打つのと同じ。部材をまたいで混ざる）"""
    send = patch_edit if mode == "patch" else put_edit
    latest = dict(created)
    steps = max(len(row["edits"]) for row in MEMBERS)
    for index in range(steps):
        for row in MEMBERS:
            if index >= len(row["edits"]):
                continue
            key = row["key"]
            base = api.must("GET", f"/api/members/{latest[key]['id']}")
            latest[key] = send(api, base, row["edits"][index], mode)
    return latest


def recalculate(api, project_id):
    accepted = api.must("POST", f"/api/projects/{project_id}/calculation/recalc", ok=(202,))
    task_id = accepted["task_id"]
    deadline = time.time() + TASK_TIMEOUT_SECONDS
    while time.time() < deadline:
        time.sleep(2)
        task = api.must("GET", f"/api/spatial-calc/tasks/{task_id}")
        if task["status"] in ("COMPLETED", "FAILED"):
            return task_id, task
    return task_id, {"status": "TIMEOUT"}


def as_decimal(value):
    """無い・数でない値は None（0 に置き換えない）"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return Decimal(repr(value))


def compare(api, project_id, report, members_after, starts):
    details = report.get("details") or []
    by_name = {}
    for row in details:
        by_name.setdefault(row.get("name"), []).append(row)
    rows = []
    for spec in MEMBERS:
        key = spec["key"]
        found = by_name.get(key, [])
        row = found[0] if len(found) == 1 else {}
        actual_area, actual_volume = as_decimal(row.get("formwork_area")), as_decimal(row.get("concrete_volume"))
        expected_status = spec.get("expected_status", "calculated")
        status_ok = row.get("calculation_status") == expected_status
        area_ok = status_ok and (expected_status != "calculated" or actual_area == spec["expected_area"])
        volume_ok = status_ok and (expected_status != "calculated" or actual_volume == spec["expected_volume"])
        member = members_after.get(key) or {}
        reasons = api.must(
            "GET", f"/api/projects/{project_id}/calculation-reasons?member_id={member.get('id')}&limit=200")
        reason_count = reasons.get("total", 0)
        inputs_ok = all(
            as_decimal(member.get(field)) == D(value) for field, value in spec["final"].items()
        ) and as_decimal(member.get("pos_z")) == D(spec["pos"][2])
        rows.append({
            "key": key, "type": spec["type"], "start": starts[key],
            "expected_area": float(spec["expected_area"]), "product_area": row.get("formwork_area"),
            "expected_volume": float(spec["expected_volume"]), "product_volume": row.get("concrete_volume"),
            "area_source": row.get("area_source"), "calculation_status": row.get("calculation_status"),
            "calculation_errors": row.get("calculation_errors"), "rows_found": len(found),
            "reason_rows": reason_count, "reasons_present": reason_count > 0,
            "saved_inputs": {f: member.get(f) for f in ("width", "depth", "height", "pos_x", "pos_y", "pos_z")},
            "saved_properties": member.get("properties"),
            "saved_geometry": member.get("geometry"), "inputs_match": inputs_ok,
            "area_match": bool(area_ok), "volume_match": bool(volume_ok),
            "match": bool(area_ok and volume_ok and reason_count > 0 and inputs_ok),
            "formula": spec["formula"], "rule": spec["rule"],
        })
    known = {spec["key"] for spec in MEMBERS}
    unexpected = sorted(str(name) for name in by_name if name not in known)
    return rows, unexpected


def main():
    parser = argparse.ArgumentParser(description="保存の経路と数量の独立照合（隔離環境専用）")
    parser.add_argument("--mode", choices=("put", "patch"), required=True)
    parser.add_argument("--timing", choices=("immediate", "settled"), required=True)
    parser.add_argument("--api", default="http://127.0.0.1:8821")
    parser.add_argument("--org", default="g", help="合成組織のキー a〜h")
    parser.add_argument("--output", help="結果 JSON の保存先。省略時は標準出力だけ")
    args = parser.parse_args()
    self_check()

    suffix = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    result = {
        "mode": args.mode, "timing": args.timing, "org": args.org,
        "project_name": f"保存経路照合-{args.mode}-{args.timing}-{suffix}",
        "judgement_basis": "部材別の完全一致（面積 0.01㎡・体積 0.001m³ に丸めた値）、計算根拠の行の有無、保存された入力。総量では判定しない",
        "members_total": len(MEMBERS),
    }
    exit_code = 2
    try:
        api = Api(args.api)
        login = api.must("POST", "/api/auth/login", {
            "email": f"owner-{args.org}@audit-{args.org}.example.com", "password": PASSWORD})
        if isinstance(login, dict) and login.get("access_token"):
            api.token = login["access_token"]

        project = api.must("POST", "/api/projects", {"name": result["project_name"]})
        project_id = project["id"]
        result["project_id"] = project_id
        api.must("PUT", f"/api/projects/{project_id}", {"settings": {"edge_face_policy": "exclude"}})
        floor_id = project["floors"][0]["id"]

        created, starts = {}, {}
        for row in MEMBERS:
            member, start_label = create_member(api, floor_id, row, args.mode)
            created[row["key"]] = member
            starts[row["key"]] = start_label
            if row.get("opening"):
                api.must("POST", f"/api/members/{member['id']}/openings", row["opening"])

        latest = edit_all(api, created, args.mode)
        result["edit_finished_at_utc"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
        if args.timing == "settled":
            time.sleep(SETTLE_SECONDS)

        task_id, task = recalculate(api, project_id)
        result["task"] = {"id": task_id, "status": task.get("status"), "error": task.get("error")}
        if task.get("status") != "COMPLETED":
            raise RuntimeError(f"積算が完了しませんでした: {task.get('status')} {task.get('error')}")

        report = api.must("GET", f"/api/projects/{project_id}/calculation")
        after = {key: api.must("GET", f"/api/members/{member['id']}") for key, member in latest.items()}
        rows, unexpected = compare(api, project_id, report, after, starts)
        result["members"] = rows
        result["unexpected_product_rows"] = unexpected
        result["completion"] = report.get("completion")
        result["mismatches"] = [row["key"] for row in rows if not row["match"]]
        result["all_match"] = not result["mismatches"] and not unexpected
        exit_code = 0 if result["all_match"] else 1
    except Exception as error:  # 失敗は失敗として残す。一致扱いにしない
        result["all_match"] = False
        result["run_error"] = f"{type(error).__name__}: {error}"

    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        with open(args.output, "w", encoding="utf-8") as out:
            out.write(text)
    print(f"{result['project_name']} 部材 {len(MEMBERS)} 一致 "
          f"{sum(1 for r in result.get('members', []) if r['match'])} "
          f"不一致 {result.get('mismatches')} エラー {result.get('run_error')}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
