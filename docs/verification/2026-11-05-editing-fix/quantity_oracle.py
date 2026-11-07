#!/usr/bin/env python3
"""数量の独立照合。製品コードを import せず、標準ライブラリと HTTP API だけで動く。

使い方:
    python3 quantity_oracle.py <結果 JSON の保存先> [--label 修正前]

期待値は docs/formwork_calculation_explanation.md（以下「正典」）と、そこから参照する
docs/verification/2026-10-06-product-refinement/rule-coverage.md（以下「規則表」）の規則、および
公共建築数量積算基準（令和5年改定）第4編第2章（docs/verification/2026-11-06-standard-quantities/
standard-excerpt.txt）から Decimal で手計算する。2026-11-06 の期待値の変更は同じ場所の
oracle-42-changes.md に部材ごとに記録する。製品の出力を期待値に使わない。判定は部材別だけで行い、総量の一致では判定しない。

使う規則:
  R1 丸め: 面積 0.01㎡・体積 0.001m³、四捨五入（正典 2.6）。部材ごとに丸めてから合算（正典 2.6）。
  R2 開口: 1 箇所 0.5㎡以下は控除しない、0.5㎡超は控除する（正典 2.1）。
     体積は開口面積×厚さを 1 回だけ控除し、壁の両面で 2 倍にしない（正典 2.1）。
  R3 開口見込: 型枠に加算しない（正典 2.2）。
  R4 接続（基準 通則(2)2)）: 梁と床板、同幅柱と梁は先側（梁・柱）の接続面を面積によらず控除する。
     それ以外は測る面に他の部材が接する面積が 1 か所 1.0㎡ を超えたら控除し、1.0㎡ 以下は控除しない。
     部材の順序に関係なく判定する。床板の底面と柱の重なりにも同じ判定を使う。
     1.0㎡ 超の接続はこのモデルでは使わない（2026-11-06-standard-quantities/oracle.py で確かめる）。
  R5 対象面（規則表 部材別の検証表）: 柱=周長×高さ、梁=(幅+せい×2)×長さ、壁=長さ×高さ×2、
     床板=底面。上面は計上しない（正典 2.5 の通常の柱・梁等）。
  R6 端（基準 通則(2)1)、(3)2)、(4)2)、(5)2)）: 案件ごとの選択は無い。settings.edge_face_policy は
     案件に残っていても読まない（下の build_project は読まれないことの確認を兼ねて残す）。
     床板は底面だけで外周の厚みを拾わない。梁・壁の端は他の部材に接している部分を拾わず、
     空いている部分を拾う（このモデルでは E の独立した壁の両端だけが該当する）。
  R7 体積の重なり: 柱に重なった梁・床の部分は柱側に属し、二重に数えない（正典 2.3 の
     「体積の部材優先順位」、規則表 第4編第1章第2節の内法）。柱と重なる入力の梁の長さは内法で数える。

接続先の照合は隔離環境だけを許す。稼働環境へは送らない。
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

ALLOWED_BASE = re.compile(r"^http://127\.0\.0\.1:8821$")  # 隔離環境 fwfix の API だけ
ACCOUNT = "owner-h@audit-h.example.com"  # 合成アカウント（隔離環境の組織 h）
# 隔離環境専用の合成パスワード（監査スクリプト v.py と同じ。実環境の認証情報ではない）
PASSWORD = "Audit-Local-2026!"
XFF = "198.51.100.61"
TASK_TIMEOUT_SECONDS = 600
BACKGROUND_SETTLE_SECONDS = 6  # 部材保存後の裏の処理が走り終わるのを待つ（修正前の経路用）


def D(value):
    return Decimal(str(value))


def round_area(value):
    """R1: 面積 0.01㎡ 四捨五入"""
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def round_volume(value):
    """R1: 体積 0.001m³ 四捨五入"""
    return value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


# ------------------------------------------------------------
# 部材の定義と期待値（手計算）。寸法はすべて Decimal 文字列から作る。
# width=X 方向の長さ、depth=Y 方向の長さ、height=Z 方向の長さ、
# pos_x/pos_y=中心、pos_z=階の床を 0 とした中心（spatial_queries.py 冒頭の入力の意味のみ参照）。
# ------------------------------------------------------------
MODEL = []


def add(key, floor, kind, w, d, h, x, y, z, area, volume, formula, rule, openings=()):
    """1 部材を定義する。area / volume は丸める前の手計算値。"""
    MODEL.append({
        "key": key, "floor": floor, "type": kind,
        "width": D(w), "depth": D(d), "height": D(h),
        "pos_x": D(x), "pos_y": D(y), "pos_z": D(z),
        "expected_area": round_area(area),
        "expected_volume": round_volume(volume),
        "formula": formula, "rule": rule, "openings": list(openings),
    })


COL_W, COL_D, COL_H = D("0.6"), D("0.6"), D("3.0")
COL_AREA = (COL_W + COL_D) * 2 * COL_H  # 周長 2.4 × 高さ 3.0 = 7.20㎡
COL_VOLUME = COL_W * COL_D * COL_H      # 0.6 × 0.6 × 3.0 = 1.080m³
COL_Z = COL_H / 2                       # 中心 1.5 → Z 0〜3.0

# 細い梁 0.3×0.7（上端 3.0）。柱 0.6 角とは幅が違うので同幅の例外に当たらない。
THIN_B, THIN_H = D("0.3"), D("0.7")
BEAM_Z = D("3.0") - THIN_H / 2  # 2.65 → Z 2.3〜3.0
CLEAR = D("5.4")                # 芯々 6.0 − 柱幅 0.6 = 内法 5.4
THIN_AREA = (THIN_B + THIN_H * 2) * CLEAR     # (0.3 + 1.4) × 5.4 = 9.18㎡
THIN_VOLUME = THIN_B * THIN_H * CLEAR         # 0.3 × 0.7 × 5.4 = 1.134m³
# 柱側の接続は 0.3 × 0.7 = 0.21㎡ で 1.0㎡ 以下かつ幅が違うので控除しない → 柱は 7.20㎡ のまま

# 床 0.15 厚（上端 3.0）
SLAB_T = D("0.15")
SLAB_Z = D("3.0") - SLAB_T / 2  # 2.925 → Z 2.85〜3.0

# --- 独立柱 ---------------------------------------------------
add("A-COL-ALONE", "1F", "COL", COL_W, COL_D, COL_H, 0, 0, COL_Z,
    COL_AREA, COL_VOLUME, "周長(0.6+0.6)×2 × 高さ3.0=7.20 / 0.6×0.6×3.0=1.080",
    "R5。上下面を計上しない")

# --- 柱 2 本と芯々 6.0m の梁（梁の両端が柱に 0.3m ずつ重なる）--------
for key, x in (("B-COL-1", 100), ("B-COL-2", 106)):
    add(key, "1F", "COL", COL_W, COL_D, COL_H, x, 0, COL_Z,
        COL_AREA, COL_VOLUME, "7.20 − 控除なし（梁接続 0.3×0.7=0.21㎡ ≤1.0・異幅）/ 1.080",
        "R4 1.0㎡以下は不控除")
add("B-GIR-CENTER", "1F", "GIR", "6.0", THIN_B, THIN_H, 103, 0, BEAM_Z,
    THIN_AREA, THIN_VOLUME,
    "入力長6.0、柱の内側 5.4 を数える: (0.3+0.7×2)×5.4=9.18 / 0.3×0.7×5.4=1.134",
    "R5・R7。柱に重なる 0.3m×2 は梁の型枠にも体積にも数えない")

# --- 内法の梁（柱に接するだけ。異幅）-----------------------------------
for key, x in (("C-COL-1", 100), ("C-COL-2", 106)):
    add(key, "1F", "COL", COL_W, COL_D, COL_H, x, 20, COL_Z,
        COL_AREA, COL_VOLUME, "7.20 − 控除なし（梁接続 0.21㎡ ≤1.0・異幅）/ 1.080",
        "R4 1.0㎡以下は不控除")
add("C-GIR-CLEAR", "1F", "GIR", CLEAR, THIN_B, THIN_H, 103, 20, BEAM_Z,
    THIN_AREA, THIN_VOLUME, "(0.3+0.7×2)×5.4=9.18 / 0.3×0.7×5.4=1.134", "R5")

# --- 内法の梁（柱に接するだけ。同幅）-----------------------------------
WIDE_B = D("0.6")
WIDE_CONTACT = WIDE_B * THIN_H                   # 0.6 × 0.7 = 0.42㎡
WIDE_AREA = (WIDE_B + THIN_H * 2) * CLEAR        # (0.6 + 1.4) × 5.4 = 10.80㎡
WIDE_VOLUME = WIDE_B * THIN_H * CLEAR            # 0.6 × 0.7 × 5.4 = 2.268m³
for key, x in (("D-COL-1", 100), ("D-COL-2", 106)):
    add(key, "1F", "COL", COL_W, COL_D, COL_H, x, 40, COL_Z,
        COL_AREA - WIDE_CONTACT, COL_VOLUME,
        "7.20 − 同幅梁の接続 0.6×0.7=0.42 → 6.78 / 1.080",
        "R4 同幅柱と梁は先側（柱）を面積によらず控除")
add("D-GIR-SAME-WIDTH", "1F", "GIR", CLEAR, WIDE_B, THIN_H, 103, 40, BEAM_Z,
    WIDE_AREA, WIDE_VOLUME, "(0.6+0.7×2)×5.4=10.80 / 0.6×0.7×5.4=2.268",
    "R5。同幅の接続は柱側で控除し、梁の端は柱に接するので拾わない（R6）")

# --- 壁 5.0×0.2×3.0 と開口の境界 -----------------------------------
WALL_L, WALL_T, WALL_H = D("5.0"), D("0.2"), D("3.0")
WALL_END = WALL_T * WALL_H         # 0.2 × 3.0 = 0.60㎡（端）
# 5.0 × 3.0 × 2 面 = 30.00㎡ ＋ 空いている両端 0.60 × 2 = 31.20㎡（R6）
WALL_GROSS = WALL_L * WALL_H * 2 + WALL_END * 2
WALL_VOLUME = WALL_L * WALL_T * WALL_H  # 5.0 × 0.2 × 3.0 = 3.000m³
for key, y, ow, oh, deducted in (
    # 0.50㎡ ちょうど → 控除しない
    ("E-WAL-OPEN-050", 60, "1.0", "0.5", False),
    # 0.51㎡ → 控除する: 面積 31.20 − 0.51×2 = 30.18、体積 3.000 − 0.51×0.2 = 2.898
    ("E-WAL-OPEN-051", 70, "1.0", "0.51", True),
    # 0.49㎡ → 控除しない
    ("E-WAL-OPEN-049", 80, "0.7", "0.7", False),
):
    opening_area = D(ow) * D(oh)
    area = WALL_GROSS - (opening_area * 2 if deducted else 0)
    volume = WALL_VOLUME - (opening_area * WALL_T if deducted else 0)
    formula = (f"30.00＋両端0.60×2=31.20 − 開口{opening_area}×2面={area} / 3.000 − {opening_area}×0.2={volume}" if deducted
               else f"30.00＋両端0.60×2=31.20（開口{opening_area}㎡ ≤0.5 は控除なし）/ 3.000")
    add(key, "1F", "WAL", WALL_L, WALL_T, WALL_H, 0, y, WALL_H / 2,
        area, volume, formula, "R2・R3・R6",
        # 壁の開口は下端から 1.0m、長辺の始点から 2.0m（壁の範囲内で、端や上下に接しない位置）
        [{"type": "WINDOW", "name": f"{key}-O", "width": float(ow), "height": float(oh),
          "offset_x": 2.0, "offset_z": 1.0}])

# --- 開口ありの床 5.0×4.0×0.15（周囲に接続なし）----------------------
SLAB_L, SLAB_B = D("5.0"), D("4.0")
SLAB_GROSS = SLAB_L * SLAB_B        # 底面 20.00㎡
SLAB_VOLUME = SLAB_GROSS * SLAB_T   # 20.00 × 0.15 = 3.000m³
add("F-SLB-OPEN-LARGE", "1F", "SLB", SLAB_L, SLAB_B, SLAB_T, 40, 60, SLAB_Z,
    SLAB_GROSS - D("1.0"), SLAB_VOLUME - D("1.0") * SLAB_T,
    "底面 20.00 − 開口1.0×1.0=19.00 / 3.000 − 1.0×0.15=2.850", "R2・R3・R5・R6",
    [{"type": "OTHER", "name": "F-LARGE-O", "width": 1.0, "height": 1.0, "offset_x": 2.0, "offset_z": 1.5}])
add("F-SLB-OPEN-SMALL", "1F", "SLB", SLAB_L, SLAB_B, SLAB_T, 40, 80, SLAB_Z,
    SLAB_GROSS, SLAB_VOLUME,
    "底面 20.00（開口0.6×0.6=0.36㎡ ≤0.5 は控除なし）/ 3.000", "R2・R5・R6",
    [{"type": "OTHER", "name": "F-SMALL-O", "width": 0.6, "height": 0.6, "offset_x": 2.0, "offset_z": 1.5}])

# --- 四周を梁で受ける床（同幅の架構。床は柱に点でしか接しない）-------------
# 柱芯 6.0 の 4 隅。梁 0.6×0.7 は内法 5.4。床は梁の内面に収まる 5.4×5.4。
for key, x, y in (("G-COL-1", 200, 0), ("G-COL-2", 206, 0), ("G-COL-3", 200, 6), ("G-COL-4", 206, 6)):
    add(key, "1F", "COL", COL_W, COL_D, COL_H, x, y, COL_Z,
        COL_AREA - WIDE_CONTACT * 2, COL_VOLUME,
        "7.20 − 同幅梁の接続 0.42×2 → 6.36 / 1.080", "R4 同幅柱と梁")
G_SLAB_CONTACT = CLEAR * SLAB_T  # 5.4 × 0.15 = 0.81㎡（梁の内側面の 1 面）
for key, kw, kd, x, y in (
    ("G-GIR-1", CLEAR, WIDE_B, 203, 0), ("G-GIR-2", CLEAR, WIDE_B, 203, 6),
    ("G-GIR-3", WIDE_B, CLEAR, 200, 3), ("G-GIR-4", WIDE_B, CLEAR, 206, 3),
):
    add(key, "1F", "GIR", kw, kd, THIN_H, x, y, BEAM_Z,
        WIDE_AREA - G_SLAB_CONTACT, WIDE_VOLUME,
        "10.80 − 床の接続 5.4×0.15=0.81 → 9.99 / 2.268", "R4 梁と床板は先側（梁）を控除")
add("G-SLB-ON-BEAMS", "1F", "SLB", CLEAR, CLEAR, SLAB_T, 203, 3, SLAB_Z,
    CLEAR * CLEAR, CLEAR * CLEAR * SLAB_T,
    "底面 5.4×5.4=29.16（後側なので再控除なし）/ 29.16×0.15=4.374", "R4 後側の床は再控除しない・R5")

# --- 四周を梁で受ける床（異幅の架構。床の 4 隅が柱に 0.15 角ずつ重なる）-------
# 柱 0.6 角の 4 隅、梁 0.3×0.7 は内法 5.4。床は梁の内面まで 5.7×5.7（X 0.15〜5.85）。
H_SLAB_L = D("5.7")
H_CORNER = D("0.15") * D("0.15")  # 床と柱の重なり 1 隅 0.0225㎡
for key, x, y in (("H-COL-1", 300, 0), ("H-COL-2", 306, 0), ("H-COL-3", 300, 6), ("H-COL-4", 306, 6)):
    add(key, "1F", "COL", COL_W, COL_D, COL_H, x, y, COL_Z,
        COL_AREA, COL_VOLUME,
        "7.20 − 控除なし（梁 0.21㎡・床 0.0225㎡ とも ≤1.0・異幅）/ 1.080", "R4 1.0㎡以下は不控除")
H_SLAB_CONTACT = CLEAR * SLAB_T
for key, kw, kd, x, y in (
    ("H-GIR-1", CLEAR, THIN_B, 303, 0), ("H-GIR-2", CLEAR, THIN_B, 303, 6),
    ("H-GIR-3", THIN_B, CLEAR, 300, 3), ("H-GIR-4", THIN_B, CLEAR, 306, 3),
):
    add(key, "1F", "GIR", kw, kd, THIN_H, x, y, BEAM_Z,
        THIN_AREA - H_SLAB_CONTACT, THIN_VOLUME,
        "9.18 − 床の接続 5.4×0.15=0.81 → 8.37 / 1.134", "R4 梁と床板は先側（梁）を控除")
H_SLAB_AREA = H_SLAB_L * H_SLAB_L  # 32.49㎡。隅の重なりは 1 か所 0.0225㎡ で 1.0㎡ 以下なので底面を減らさない（R4）
H_SLAB_VOLUME = H_SLAB_AREA * SLAB_T  # 32.49 × 0.15 = 4.8735m³。基準 (4)1)「柱との取り合い部分の床板の欠除はない」（2026-11-07 手で変更）
add("H-SLB-ON-BEAMS", "1F", "SLB", H_SLAB_L, H_SLAB_L, SLAB_T, 303, 3, SLAB_Z,
    H_SLAB_AREA, H_SLAB_VOLUME,
    "底面 5.7×5.7=32.49（柱の重なり 0.0225㎡×4 は各 ≤1.0 で控除なし）/ 32.49×0.15=4.874（柱の分を引かない）", "R4・R5・R7")

# --- 2 階建て（1F elevation=0、2F elevation=3.0。pos_z は階の床からの相対）------
for key, x in (("I-1F-COL-1", 400), ("I-1F-COL-2", 406)):
    add(key, "1F", "COL", COL_W, COL_D, COL_H, x, 0, COL_Z,
        COL_AREA, COL_VOLUME,
        "7.20 − 控除なし（梁 0.21㎡・床 0.0225㎡ とも ≤1.0・異幅）/ 1.080", "R4 1.0㎡以下は不控除")
add("I-1F-GIR", "1F", "GIR", CLEAR, THIN_B, THIN_H, 403, 0, BEAM_Z,
    THIN_AREA - CLEAR * SLAB_T, THIN_VOLUME,
    "9.18 − 片側の床接続 5.4×0.15=0.81 → 8.37 / 1.134", "R4 梁と床板")
I_SLAB_D = D("2.0")  # 床は梁の片側 Y 0.15〜2.15、X は柱面 400.3〜405.7
add("I-1F-SLB", "1F", "SLB", CLEAR, I_SLAB_D, SLAB_T, 403, D("1.15"), SLAB_Z,
    CLEAR * I_SLAB_D, CLEAR * I_SLAB_D * SLAB_T,
    "底面 5.4×2.0=10.80 / 10.80×0.15=1.620", "R4・R5・R6")
UP_COL_H = D("2.8")
for key, x in (("I-2F-COL-1", 400), ("I-2F-COL-2", 406)):
    add(key, "2F", "COL", COL_W, COL_D, UP_COL_H, x, 0, UP_COL_H / 2,
        (COL_W + COL_D) * 2 * UP_COL_H, COL_W * COL_D * UP_COL_H,
        "周長2.4×2.8=6.72 − 控除なし（梁 0.3×0.6=0.18㎡ ≤1.0・異幅）/ 0.6×0.6×2.8=1.008",
        "R4・R5。下階の部材と控除し合わない（規則表「階違い」）")
UP_BEAM_H = D("0.6")
add("I-2F-GIR", "2F", "GIR", CLEAR, THIN_B, UP_BEAM_H, 403, 0, UP_COL_H - UP_BEAM_H / 2,
    (THIN_B + UP_BEAM_H * 2) * CLEAR, THIN_B * UP_BEAM_H * CLEAR,
    "(0.3+0.6×2)×5.4=8.10 / 0.3×0.6×5.4=0.972", "R5")

# --- 部材単位の丸め（端数が出る独立柱を 2 本。合算の順序の確認用）----------
J_W, J_D, J_H = D("0.35"), D("0.47"), D("2.85")
J_AREA = (J_W + J_D) * 2 * J_H  # 1.64 × 2.85 = 4.674 → 4.67㎡（2 本の丸め後合計 9.34。未丸め合算なら 9.35）
J_VOLUME = J_W * J_D * J_H      # 0.35 × 0.47 × 2.85 = 0.468825 → 0.469m³
for key, x in (("J-COL-ROUND-1", 0), ("J-COL-ROUND-2", 20)):
    add(key, "1F", "COL", J_W, J_D, J_H, x, 100, J_H / 2,
        J_AREA, J_VOLUME, "周長1.64×2.85=4.674→4.67 / 0.468825→0.469", "R1 部材ごとに丸める")


# ------------------------------------------------------------
# HTTP
# ------------------------------------------------------------
class Api:
    def __init__(self, base):
        if not ALLOWED_BASE.match(base):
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


def build_project(api, name):
    project = api.must("POST", "/api/projects", {"name": name})
    project_id = project["id"]
    api.must("PUT", f"/api/projects/{project_id}", {"settings": {"edge_face_policy": "exclude"}})
    floors = {project["floors"][0]["name"]: project["floors"][0]["id"]}
    floor_2f = api.must("POST", f"/api/projects/{project_id}/floors", {"name": "2F", "elevation": 3.0})
    floors["2F"] = floor_2f["id"]

    for member in MODEL:
        created = api.must("POST", f"/api/floors/{floors[member['floor']]}/members", {
            "type": member["type"], "name": member["key"],
            "width": float(member["width"]), "depth": float(member["depth"]),
            "height": float(member["height"]),
            "pos_x": float(member["pos_x"]), "pos_y": float(member["pos_y"]),
            "pos_z": float(member["pos_z"]),
        })
        for opening in member["openings"]:
            api.must("POST", f"/api/members/{created['id']}/openings", opening)
    return project_id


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
    """製品の数値を丸めずに Decimal へ。無い・数でない場合は None（0 に置き換えない）"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return Decimal(repr(value))


def compare(report, diagnostics):
    details = report.get("details") or []
    by_name = {}
    for row in details:
        by_name.setdefault(row.get("name"), []).append(row)

    rows = []
    for member in MODEL:
        found = by_name.get(member["key"], [])
        row = found[0] if len(found) == 1 else {}
        actual_area = as_decimal(row.get("formwork_area"))
        actual_volume = as_decimal(row.get("concrete_volume"))
        calculated = row.get("calculation_status") == "calculated"
        area_ok = calculated and actual_area is not None and actual_area == member["expected_area"]
        volume_ok = calculated and actual_volume is not None and actual_volume == member["expected_volume"]
        rows.append({
            "key": member["key"],
            "floor": member["floor"],
            "type": member["type"],
            "expected_area": float(member["expected_area"]),
            "product_area": row.get("formwork_area"),
            "expected_volume": float(member["expected_volume"]),
            "product_volume": row.get("concrete_volume"),
            "area_source": row.get("area_source"),
            "match": bool(area_ok and volume_ok),
            "area_match": bool(area_ok),
            "volume_match": bool(volume_ok),
            "calculation_status": row.get("calculation_status"),
            "calculation_errors": row.get("calculation_errors"),
            "rows_found": len(found),
            "formula": member["formula"],
            "rule": member["rule"],
            "diagnostic": diagnostics.get(member["key"]),
        })
    known = {member["key"] for member in MODEL}
    unexpected = sorted(str(name) for name in by_name if name not in known)
    return rows, unexpected


def main():
    parser = argparse.ArgumentParser(description="数量の独立照合（隔離環境専用）")
    parser.add_argument("output", help="結果 JSON の保存先")
    parser.add_argument("--base", default="http://127.0.0.1:8821", help="API の URL（隔離環境のみ）")
    parser.add_argument("--label", default="", help="結果に残す区分（修正前・修正後など）")
    args = parser.parse_args()

    suffix = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    result = {
        "label": args.label,
        "project_name": f"数量基準照合-{suffix}",
        "started_at_utc": suffix,
        "settings": {"edge_face_policy": "exclude"},
        "judgement_basis": "部材別の完全一致（面積は 0.01㎡・体積は 0.001m³ に丸めた値）。総量は参考で判定に使わない",
        "members_total": len(MODEL),
    }
    exit_code = 2
    try:
        api = Api(args.base)
        login = api.must("POST", "/api/auth/login", {"email": ACCOUNT, "password": PASSWORD})
        if isinstance(login, dict) and login.get("access_token"):
            api.token = login["access_token"]

        project_id = build_project(api, result["project_name"])
        result["project_id"] = project_id
        time.sleep(BACKGROUND_SETTLE_SECONDS)

        task_id, task = recalculate(api, project_id)
        result["task"] = {"id": task_id, "status": task.get("status"), "error": task.get("error")}
        if task.get("status") != "COMPLETED":
            raise RuntimeError(f"再計算が完了しませんでした: {task.get('status')} {task.get('error')}")

        report = api.must("GET", f"/api/projects/{project_id}/calculation")
        # 不一致の原因を読むための補助情報。期待値にも判定にも使わない。
        detail = api.must("GET", f"/api/projects/{project_id}")
        diagnostics = {
            m["name"]: {"formwork_area_a": m.get("formwork_area"), "formwork_area_b": m.get("formwork_area_sfcgal"),
                        "needs_review": m.get("needs_review"), "review_reason": m.get("review_reason")}
            for floor in detail.get("floors", []) for m in floor.get("members", [])
        }
        rows, unexpected = compare(report, diagnostics)
        result["members"] = rows
        result["unexpected_product_rows"] = unexpected
        result["completion"] = report.get("completion")

        # 部材単位で丸めてから合算した値。参考の照合で、部材別の判定の代わりにしない。
        result["totals_reference"] = {
            "expected_area_sum_of_rounded": float(sum(m["expected_area"] for m in MODEL)),
            "product_total_area": report.get("total_formwork_area"),
            "expected_volume_sum_of_rounded": float(sum(m["expected_volume"] for m in MODEL)),
            "product_total_volume": report.get("total_concrete_volume"),
        }
        mismatches = [row["key"] for row in rows if not row["match"]]
        result["mismatches"] = mismatches
        result["all_match"] = not mismatches and not unexpected
        exit_code = 0 if result["all_match"] else 1
    except Exception as error:  # 失敗は失敗として保存する。一致扱いにしない
        result["all_match"] = False
        result["run_error"] = f"{type(error).__name__}: {error}"

    with open(args.output, "w", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
        out.write("\n")

    print(f"{result.get('project_name')} 部材 {len(MODEL)} 一致 "
          f"{sum(1 for r in result.get('members', []) if r['match'])} "
          f"不一致 {result.get('mismatches')} エラー {result.get('run_error')}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
