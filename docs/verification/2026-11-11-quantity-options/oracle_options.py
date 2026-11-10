#!/usr/bin/env python3
"""数量の選択肢（2026-11-11 計画）の独立照合。

使い方:
    python3 -I oracle_options.py <結果 JSON> --base http://127.0.0.1:8831 --profile default
    python3 -I oracle_options.py <結果 JSON> --base http://127.0.0.1:8831 --profile all
    python3 -I oracle_options.py --self-check      # 式と定数・検算だけ（HTTP なし）
    python3 -I oracle_options.py --table           # 期待値の表（Markdown）
    python3 -I oracle_options.py --audit-1106      # 11-06 の例のうち、今回の変更に関わる組を洗い出す
終了値: 全一致 0 / 不一致 1 / エラー 2

製品コード（backend/src/services/*、spatial_queries など）を import も写しもしない。標準ライブラリと HTTP API だけ。
期待値は基準の原文（../2026-11-06-standard-quantities/standard-excerpt.txt、計画 docs/plans/2026-11-11-quantity-options-plan.md
に引いた第 1 章第 2 節）と承認済みの判断から手で導いた Decimal の定数で、式は同じ行に文字列で残す。
起動時に式と定数の一致と、別の道筋の検算（外周×高さ＋引かない接続、和集合の体積）を確かめる。
判定は部材別の完全一致（面積 0.01㎡、体積 0.001m³）。総量では判定しない。
接続先は隔離環境（isolated_stack.py が作る 127.0.0.1:8831〜8839）だけを許し、ログインは isolated_stack.py が
状態ディレクトリに置いた合成アカウントで行う。

設定（projects.settings）と既定値:
  same_type_order          'ew_first'（既定）/ 'ns_first'
  cross_floor_contacts     true（既定）/ false
  foundation_beam_column   'column_through'（既定）/ 'beam_through'
  structure_type           'rahmen'（既定）/ 'wall'

この照合で使う規則（11-06 の S1〜S8・V はそのまま。下の N1〜N6 を足した）:
  S1 接続: 通則(2)1)2)。梁と床板、基礎梁等と底盤、同一幅の柱と梁等（壁式構造では壁と床板も）は「さきの部分」で
     面積によらず引く。それ以外は測る面に他の部材が接する面積が 1 か所（測る面×相手の部材）1.0㎡ を超えたら引き、
     1.0㎡ 以下は引かない。部材の順序に関係なく判定する。
  S3 床板は底面だけ。S4 梁・壁の端は、接している部分は拾わず空いている部分は拾う。S6 基礎梁は既定で底面なし。
  V  あとの部分は、さきの部分との重なりを内法で引く。切り口（さきの部分に接する面）は接続なので拾わない。
  N1 同じ種類の重なり（第2章第2節 2)・4)「さきに計測・計算した部分に属する」）: 壁・床板も梁と同じく、重なる所は
     さきに計測する 1 枚に属する。順序は ew_first なら東西に長い部材 → 南（YMin が小さい）→ 西（XMin が小さい）。
     ns_first なら南北に長い部材が先で、あとは同じ。
  N2 階をまたぐ: 別の階の部材とも、絶対高さ（階の高さ＋部材の z）で重なりと接続を判定する（基準に階で区切る定めは無い）。
     cross_floor_contacts=false なら同じ階だけ（従来）。高さが同じ階どうしは互いに相手にしない（守り）。
  N3 端数: 設計上同じ高さは同じとみなす。梁の上端 0.7+(-0.6) と床板の上端 0.1 は同じ高さで、床板の帯を残さない。
  N4 基礎梁と柱（第1章第2節 (1)3) 基礎梁＝柱間をつなぐ横架材の内法部分、(2) 基礎柱＝独立基礎上面から基礎梁上面まで）:
     column_through は柱が先で、基礎梁は柱の面から面まで。beam_through は従来（基礎梁が先で、柱を基礎梁で切る）。
  N5 壁式構造（第1章第2節 区分の但し書き、(3)2)、(4)、(5)、第2章第2節 3)、通則(2)2)）: structure_type='wall' では
     順序が 基礎→壁（壁梁を含む）→小梁→床板→階段。梁（大梁・小梁の入力とも）は壁の面から面までの小梁、床板は壁の内法、
     壁と床板の接続部は面積によらず壁で引く。壁は床板を貫く。壁と小梁の接続は通則(2)2) の列挙に無いので 1.0㎡ 判定。
  N6 底盤: bottom_face_policy='exclude' の床板は底面型枠 0（(1)4)② 底盤の型枠は傾斜部分の面積。平らなら 0）。
"""
import argparse
import datetime
import http.cookiejar
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from decimal import ROUND_HALF_UP, Decimal

HERE = Path(__file__).resolve().parent
ORACLE_1106 = HERE.parent / "2026-11-06-standard-quantities" / "oracle.py"
ALLOWED_BASE = re.compile(r"^http://127\.0\.0\.1:883[1-9]$")  # isolated_stack.py の API だけ
XFF = "198.51.100.74"
TASK_TIMEOUT_SECONDS = 900
BACKGROUND_SETTLE_SECONDS = 4

DEFAULTS = {"same_type_order": "ew_first", "cross_floor_contacts": True,
            "foundation_beam_column": "column_through", "structure_type": "rahmen"}
CHOICES = {"same_type_order": ("ew_first", "ns_first"), "cross_floor_contacts": (True, False),
           "foundation_beam_column": ("column_through", "beam_through"), "structure_type": ("rahmen", "wall")}
# 設定の組。sets は作る案件（new=今回の例、guard=同じ高さの階の守り、std1106=11-06 の例の再実行）
PROFILES = {
    "default": {"settings": {}, "sets": ("new", "guard", "std1106")},
    "explicit_default": {"settings": dict(DEFAULTS), "sets": ("new", "guard")},
    "ns_first": {"settings": {"same_type_order": "ns_first"}, "sets": ("new", "guard", "std1106")},
    "same_floor": {"settings": {"cross_floor_contacts": False}, "sets": ("new", "guard")},
    "beam_through": {"settings": {"foundation_beam_column": "beam_through"}, "sets": ("new", "guard", "std1106")},
    "wall": {"settings": {"structure_type": "wall"}, "sets": ("new", "guard")},
}
FLOORS = {"new": (("1F", 0.0), ("2F", 3.0)), "guard": (("1F", 0.0), ("1F-B", 0.0), ("2F", 3.0)),
          "std1106": (("1F", 0.0),)}


def D(value):
    return Decimal(str(value))


def round_area(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def round_volume(value):
    return value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def evaluate(expression):
    """式の文字列を Decimal で計算する（自分で書いた式だけ。定数の書き間違いを起動時に見つける）"""
    code = re.sub(r"\d+(?:\.\d+)?", lambda m: f"D('{m.group()}')", expression)
    return eval(code, {"__builtins__": {}, "D": D, "sqrt": lambda v: v.sqrt()})


def effective(settings):
    return {**DEFAULTS, **settings}


def X(area, area_f, vol, vol_f, rule):
    """期待値 1 組（面積・体積の手計算の定数と、その式と、規則の説明）"""
    return {"area": Decimal(area) if area is not None else None, "area_f": area_f,
            "vol": Decimal(vol) if vol is not None else None, "vol_f": vol_f, "rule": rule}


def M(key, kind, w, d, h, x, y, z, base, floor="1F", alt=None, **options):
    """1 部材。寸法は m、x y z は中心（z は階の床からの相対）。base は既定の期待値、alt は {(設定, 値): 期待値}"""
    return {
        "key": key, "type": kind, "floor": floor, "width": D(w), "depth": D(d), "height": D(h),
        "pos_x": D(x), "pos_y": D(y), "pos_z": D(z), "base": base, "alt": dict(alt or {}),
        "properties": options.get("properties"), "bottom_face_policy": options.get("policy"),
        "openings": options.get("openings", ()), "expected_status": options.get("status", "calculated"),
        "geometry": options.get("geometry"),
    }


def G(title, members, target, skip=(), checks=()):
    """1 つの例。target は対象の変更、skip はこの例を作らない設定の組、checks は別の道筋の検算"""
    return {"title": title, "members": members, "target": target, "skip": frozenset(skip), "checks": tuple(checks)}


def C(label, when, keys, area_f=None, vol_f=None):
    """検算: when の設定のとき、keys の部材の期待値の合計が area_f / vol_f（別の道筋で数えた値）に一致する"""
    return {"label": label, "when": dict(when), "keys": tuple(keys), "area_f": area_f, "vol_f": vol_f}


EW, NS = ("same_type_order", "ew_first"), ("same_type_order", "ns_first")
XOFF = ("cross_floor_contacts", False)
BT = ("foundation_beam_column", "beam_through")
WALL = ("structure_type", "wall")
RAHMEN_ONLY = ("wall",)  # 壁式構造では部材の順序が変わり、この例の期待値は導いていない

# ------------------------------------------------------------------------------------------------
# 今回の例（案件 new）。各例の原点は 100m 以上離す。2F は高さ 3.0m。
# ------------------------------------------------------------------------------------------------
NEW_GROUPS = [
    G("壁の T 字（南北の壁を東西の壁の芯まで入力）", [
        M("JT-WALA", "WAL", "6.0", "0.2", "3.0", 0, 0, "1.5",
          X("37.20", "6.0*3.0*2+0.2*3.0*2", "3.600", "6.0*0.2*3.0",
            "N1 東西の壁が先で全長。北面に南北の壁 0.2×3.0=0.60㎡ が接するが S1 で 1.0㎡ 以下なので引かない。両端は空き"),
          alt={NS: X("36.60", "6.0*3.0+(6.0-0.2)*3.0+0.2*3.0*2", "3.540", "6.0*0.2*3.0-0.2*0.1*3.0",
                     "N1 南北の壁が先。交差の 0.2×0.1 を内法で引き、切り口は拾わない。北面は 5.8m")}),
        M("JT-WALB", "WAL", "0.2", "4.0", "3.0", 0, "2.0", "1.5",
          X("24.00", "(4.0-0.1)*3.0*2+0.2*3.0", "2.340", "0.2*(4.0-0.1)*3.0",
            "N1 あとの部分。東西の壁の北面から 3.9m（内法）。南端は東西の壁に接して拾わず、北端は空き"),
          alt={NS: X("24.60", "4.0*3.0*2+0.2*3.0", "2.400", "0.2*4.0*3.0",
                     "N1 先で全長。両側面に東西の壁が 0.1×3.0=0.30㎡ ずつ接するが引かない。南端は東西の壁の中で拾わない")}),
    ], "N1", checks=[
        C("外周（6.0+0.2+2.9+3.9+0.2+3.9+2.9+0.2）×3.0＋引かない接続 0.60", [EW], ["JT-WALA", "JT-WALB"],
          "(6.0+0.2+2.9+3.9+0.2+3.9+2.9+0.2)*3.0+0.2*3.0", "(6.0*0.2+0.2*3.9)*3.0"),
        C("外周×3.0＋引かない接続 0.30×2", [NS], ["JT-WALA", "JT-WALB"],
          "(6.0+0.2+2.9+3.9+0.2+3.9+2.9+0.2)*3.0+0.1*3.0*2", "(6.0*0.2+0.2*3.9)*3.0"),
    ]),
    G("壁の L 字（互いの芯まで入力。外の角に 0.1×0.1 の空き）", [
        M("JL-WALA", "WAL", "6.0", "0.2", "3.0", "3.0", 0, "1.5",
          X("36.90", "6.0*3.0*2+0.2*3.0+0.1*3.0", "3.600", "6.0*0.2*3.0",
            "N1 先で全長。北面の南北の壁との接続 0.1×3.0 は引かない。西端は南北の壁に接する 0.1 を除いた 0.1×3.0 だけ拾う（S4）"),
          alt={NS: X("36.60", "6.0*3.0+(6.0-0.1)*3.0+0.2*3.0+0.1*3.0", "3.570", "6.0*0.2*3.0-0.1*0.1*3.0",
                     "N1 あとの部分。角の 0.1×0.1 を内法で引く。北面 5.9m、西端は空いている 0.1×3.0 だけ")}),
        M("JL-WALB", "WAL", "0.2", "4.0", "3.0", 0, "2.0", "1.5",
          X("24.60", "4.0*3.0+(4.0-0.1)*3.0+0.2*3.0+0.1*3.0", "2.370", "0.2*4.0*3.0-0.1*0.1*3.0",
            "N1 あとの部分。角の 0.1×0.1 を内法で引く。東面 3.9m、南端は空いている 0.1×3.0 だけ拾う"),
          alt={NS: X("24.90", "4.0*3.0*2+0.2*3.0+0.1*3.0", "2.400", "0.2*4.0*3.0",
                     "N1 先で全長。東面の東西の壁との接続 0.1×3.0 は引かない。南端は空いている 0.1×3.0 だけ")}),
    ], "N1", checks=[
        C("外周 20.4×3.0＋引かない接続 0.30", [EW], ["JL-WALA", "JL-WALB"],
          "(6.0+0.2+5.9+3.9+0.2+4.0+0.1+0.1)*3.0+0.1*3.0", "(6.0*0.2+0.2*4.0-0.1*0.1)*3.0"),
        C("外周 20.4×3.0＋引かない接続 0.30", [NS], ["JL-WALA", "JL-WALB"],
          "(6.0+0.2+5.9+3.9+0.2+4.0+0.1+0.1)*3.0+0.1*3.0", "(6.0*0.2+0.2*4.0-0.1*0.1)*3.0"),
    ]),
    G("壁の十字（2 枚を通して入力。南北の壁は厚さ 0.4）", [
        M("JX-WALA", "WAL", "6.0", "0.2", "3.0", 0, 0, "1.5",
          X("34.80", "(6.0*3.0-0.4*3.0)*2+0.2*3.0*2", "3.600", "6.0*0.2*3.0",
            "N1 先で全長。南北の面に南北の壁が 0.4×3.0=1.20㎡ ずつ接し、S1 で 1.0㎡ を超えるので引く"),
          alt={NS: X("34.80", "(6.0-0.4)*3.0*2+0.2*3.0*2", "3.360", "0.2*(6.0-0.4)*3.0",
                     "N1 あとの部分。交差の 0.4 を内法で引き 2.8m ×2。切り口は拾わない")}),
        M("JX-WALB", "WAL", "0.4", "4.0", "3.0", 0, 0, "1.5",
          X("25.20", "(4.0-0.2)*3.0*2+0.4*3.0*2", "4.560", "0.4*(4.0-0.2)*3.0",
            "N1 あとの部分。交差の 0.2 を内法で引き 1.9m ×2。両端は空き"),
          alt={NS: X("26.40", "4.0*3.0*2+0.4*3.0*2", "4.800", "0.4*4.0*3.0",
                     "N1 先で全長。東西の壁が 0.2×3.0=0.60㎡ ずつ接するが引かない")}),
    ], "N1", checks=[
        C("外周 20.0×3.0（接続 1.20 は引く）", [EW], ["JX-WALA", "JX-WALB"],
          "((2.8*2+0.2)*2+(1.9*2+0.4)*2)*3.0", "(6.0*0.2+0.4*4.0-0.4*0.2)*3.0"),
        C("外周 20.0×3.0＋引かない接続 0.60×2", [NS], ["JX-WALA", "JX-WALB"],
          "((2.8*2+0.2)*2+(1.9*2+0.4)*2)*3.0+0.2*3.0*2", "(6.0*0.2+0.4*4.0-0.4*0.2)*3.0"),
    ]),
    G("壁の十字（通り芯ごとに 4 枚を芯まで入力）", [
        *[M(key, "WAL", "3.0", "0.2", "3.0", x, 0, "1.5",
            X("18.60", "3.0*3.0*2+0.2*3.0", "1.800", "3.0*0.2*3.0",
              "N1 東西の壁が先（W1 と W2 は南の位置が同じで西が先。端どうしで接するだけ）。南北の面の 0.1×3.0 の接続は引かない。"
              "中央側の端は相手の東西の壁に接して拾わない"),
            alt={NS: X("18.00", "(3.0-0.1)*3.0*2+0.2*3.0", "1.740", "(3.0-0.1)*0.2*3.0",
                       "N1 あとの部分。南北の壁の中の 0.1 を内法で引き 2.9m。外の端は空き")})
          for key, x in (("J4-W1", "-1.5"), ("J4-W2", "1.5"))],
        *[M(key, "WAL", "0.2", "2.0", "3.0", 0, y, "1.5",
            X("12.00", "(2.0-0.1)*3.0*2+0.2*3.0", "1.140", "0.2*(2.0-0.1)*3.0",
              "N1 あとの部分。東西の壁の中の 0.1 を内法で引き 1.9m。外の端は空き"),
            alt={NS: X("12.60", "2.0*3.0*2+0.2*3.0", "1.200", "0.2*2.0*3.0",
                       "N1 南北の壁が先（W3 が南で先。W3 と W4 は端どうしで接するだけ）。東西の面の 0.1×3.0 の接続は引かない")})
          for key, y in (("J4-W3", "-1.0"), ("J4-W4", "1.0"))],
    ], "N1", checks=[
        C("外周 20.0×3.0＋引かない接続 0.30×4", [EW], ["J4-W1", "J4-W2", "J4-W3", "J4-W4"],
          "((2.9*2+0.2)*2+(1.9*2+0.2)*2)*3.0+0.1*3.0*4", "(6.0*0.2+0.2*4.0-0.2*0.2)*3.0"),
        C("外周 20.0×3.0＋引かない接続 0.30×4", [NS], ["J4-W1", "J4-W2", "J4-W3", "J4-W4"],
          "((2.9*2+0.2)*2+(1.9*2+0.2)*2)*3.0+0.1*3.0*4", "(6.0*0.2+0.2*4.0-0.2*0.2)*3.0"),
    ]),
    G("床板どうしの重なり（東西に長い床と南北に長い床・重なり 2.0×2.0）", [
        M("SO-A", "SLB", "6.0", "4.0", "0.15", 0, 0, "2.925",
          X("24.00", "6.0*4.0", "3.600", "6.0*4.0*0.15", "N1 東西に長いので先。S3 底面だけ"),
          alt={NS: X("20.00", "6.0*4.0-2.0*2.0", "3.000", "(6.0*4.0-2.0*2.0)*0.15", "N1 あとの部分。重なり 4.0㎡ を引く")}),
        M("SO-B", "SLB", "4.0", "6.0", "0.15", "3.0", "3.0", "2.925",
          X("20.00", "4.0*6.0-2.0*2.0", "3.000", "(4.0*6.0-2.0*2.0)*0.15", "N1 あとの部分。重なり 4.0㎡ を引く"),
          alt={NS: X("24.00", "4.0*6.0", "3.600", "4.0*6.0*0.15", "N1 南北に長いので先")}),
    ], "N1", checks=[
        C("和集合の面積", [EW], ["SO-A", "SO-B"], "6.0*4.0+4.0*6.0-2.0*2.0", "(6.0*4.0+4.0*6.0-2.0*2.0)*0.15"),
        C("和集合の面積", [NS], ["SO-A", "SO-B"], "6.0*4.0+4.0*6.0-2.0*2.0", "(6.0*4.0+4.0*6.0-2.0*2.0)*0.15"),
    ]),
    G("床板どうしの重なり（どちらも東西に長い。南が先）", [
        M("SO-C", "SLB", "6.0", "4.0", "0.15", 0, 0, "2.925",
          X("24.00", "6.0*4.0", "3.600", "6.0*4.0*0.15", "N1 南の位置が小さいので先（どちらの設定でも同じ）")),
        M("SO-D", "SLB", "6.0", "4.0", "0.15", "2.0", "1.0", "2.925",
          X("12.00", "6.0*4.0-4.0*3.0", "1.800", "(6.0*4.0-4.0*3.0)*0.15", "N1 あとの部分。重なり 4.0×3.0 を引く")),
    ], "N1", checks=[C("和集合の面積", [], ["SO-C", "SO-D"], "6.0*4.0*2-4.0*3.0", "(6.0*4.0*2-4.0*3.0)*0.15")]),
    G("床板どうしの重なり（南の位置が同じ。西が先）", [
        M("SO-E", "SLB", "6.0", "4.0", "0.15", 0, 0, "2.925",
          X("24.00", "6.0*4.0", "3.600", "6.0*4.0*0.15", "N1 南の位置が同じで西の位置が小さいので先")),
        M("SO-F", "SLB", "6.0", "4.0", "0.15", "2.0", 0, "2.925",
          X("8.00", "6.0*4.0-4.0*4.0", "1.200", "(6.0*4.0-4.0*4.0)*0.15", "N1 あとの部分。重なり 4.0×4.0 を引く")),
    ], "N1", checks=[C("和集合の面積", [], ["SO-E", "SO-F"], "6.0*4.0*2-4.0*4.0", "(6.0*4.0*2-4.0*4.0)*0.15")]),
    G("大梁どうしの十字（南北が先の設定は梁にも効く）", [
        M("GX-E", "GIR", "6.0", "0.4", "0.7", 0, 0, "2.65",
          X("11.36", "0.4*6.0+0.7*6.0*2+0.4*0.7*2", "1.680", "0.4*0.7*6.0",
            "N1 先で全長。側面の南北の梁 0.4×0.7=0.28㎡ は引かない。両端は空き"),
          alt={NS: X("10.64", "0.4*(6.0-0.4)+0.7*(6.0-0.4)*2+0.4*0.7*2", "1.568", "0.4*0.7*(6.0-0.4)",
                     "N1 あとの部分。交差の 0.4 を内法で引く")}),
        M("GX-N", "GIR", "0.4", "6.0", "0.7", 0, 0, "2.65",
          X("10.64", "0.4*(6.0-0.4)+0.7*(6.0-0.4)*2+0.4*0.7*2", "1.568", "0.4*0.7*(6.0-0.4)",
            "N1 あとの部分。交差の 0.4 を内法で引く"),
          alt={NS: X("11.36", "0.4*6.0+0.7*6.0*2+0.4*0.7*2", "1.680", "0.4*0.7*6.0", "N1 先で全長")}),
    ], "N1", checks=[
        C("外周 24.0×0.7＋底の和集合＋引かない接続 0.28×2", [EW], ["GX-E", "GX-N"],
          "4*(2.8*2+0.4)*0.7+(0.4*6.0*2-0.4*0.4)+0.4*0.7*2", "(0.4*6.0*2-0.4*0.4)*0.7"),
        C("外周 24.0×0.7＋底の和集合＋引かない接続 0.28×2", [NS], ["GX-E", "GX-N"],
          "4*(2.8*2+0.4)*0.7+(0.4*6.0*2-0.4*0.4)+0.4*0.7*2", "(0.4*6.0*2-0.4*0.4)*0.7"),
    ]),
    G("端数（梁の上端を 0.7+(-0.6) で作る。床板の上端は 0.1 で、梁の北半分に重なる）", [
        M("FL-GIR", "GIR", "3.0", "0.4", "0.7", 0, 0, "-0.25",
          X("5.36", "3.0*0.7*2-3.0*0.2+0.4*3.0+0.4*0.7*2", "0.840", "0.4*0.7*3.0",
            "N3 上端は床板と同じ 0.1。S1 梁と床板は梁で引く（北面 3.0×0.2）。底 0.4×3.0、両端は空き"),
          ),
        M("FL-SLB", "SLB", "3.0", "3.0", "0.2", 0, "1.5", "0.0",
          X("8.40", "3.0*3.0-3.0*0.2", "1.680", "(3.0*3.0-3.0*0.2)*0.2",
            "N3 梁の上に薄い帯を残さない。梁と重なる 3.0×0.2 は床板の底面にならない")),
    ], "N3"),
    G("1 階の壁と、2 階に登録した大梁の重なり（壁は梁の下まで）", [
        M("CF-BW-WAL", "WAL", "6.0", "0.2", "3.0", 0, 0, "1.5",
          X("28.52", "6.0*(3.0-0.7)*2+0.2*(3.0-0.7)*2", "2.760", "6.0*0.2*(3.0-0.7)",
            "N2 大梁（2F・下端 2.3）が先。壁は梁の下まで 2.3m（壁＝梁に接する内法）。両端は空き"),
          alt={XOFF: X("37.20", "6.0*3.0*2+0.2*3.0*2", "3.600", "6.0*0.2*3.0", "N2 判定しない（従来）。壁は単独")}),
        M("CF-BW-GIR", "GIR", "6.0", "0.4", "0.7", 0, 0, "-0.35",
          X("10.16", "0.4*6.0-0.2*6.0+0.7*6.0*2+0.4*0.7*2", "1.680", "0.4*0.7*6.0",
            "N2 梁の底に壁が 0.2×6.0=1.20㎡ 接し、S1 で 1.0㎡ を超えるので引く"),
          floor="2F",
          alt={XOFF: X("11.36", "0.4*6.0+0.7*6.0*2+0.4*0.7*2", "1.680", "0.4*0.7*6.0", "N2 判定しない（従来）")}),
    ], "N2", skip=RAHMEN_ONLY, checks=[
        C("和集合の体積", [], ["CF-BW-WAL", "CF-BW-GIR"], None, "6.0*0.2*3.0+0.4*0.7*6.0-0.2*0.7*6.0"),
    ]),
    G("2 階の床板が 1 階の壁に載る 接続 1.20㎡（床板の底面から引く）", [
        M("CF-R12-WAL", "WAL", "6.0", "0.2", "2.85", 0, 0, "1.425",
          X("35.34", "6.0*2.85*2+0.2*2.85*2", "3.420", "6.0*0.2*2.85", "壁の上端は床板の下端 2.85 に接するだけ。両端は空き")),
        M("CF-R12-SLB", "SLB", "8.0", "6.0", "0.15", 0, 0, "-0.075",
          X("46.80", "8.0*6.0-6.0*0.2", "7.200", "8.0*6.0*0.15",
            "N2 底面に壁が 6.0×0.2=1.20㎡ 接し、S1 で 1.0㎡ を超えるので引く"),
          floor="2F",
          alt={XOFF: X("48.00", "8.0*6.0", "7.200", "8.0*6.0*0.15", "N2 判定しない（従来）")}),
    ], "N2", skip=RAHMEN_ONLY),
    G("2 階の床板が 1 階の壁に載る 接続 0.80㎡（引かない）", [
        M("CF-R08-WAL", "WAL", "4.0", "0.2", "2.85", 0, 0, "1.425",
          X("23.94", "4.0*2.85*2+0.2*2.85*2", "2.280", "4.0*0.2*2.85", "壁の上端は床板に接するだけ。両端は空き")),
        M("CF-R08-SLB", "SLB", "8.0", "6.0", "0.15", 0, 0, "-0.075",
          X("48.00", "8.0*6.0", "7.200", "8.0*6.0*0.15", "N2 接続 4.0×0.2=0.80㎡ は S1 で 1.0㎡ 以下なので引かない"),
          floor="2F"),
    ], "N2", skip=RAHMEN_ONLY),
    G("1 階の壁を 2 階の床の上端まで入力（床板が先・壁は床板の下まで）", [
        M("CF-WT-WAL", "WAL", "6.0", "0.2", "3.0", 0, 0, "1.5",
          X("35.34", "6.0*(3.0-0.15)*2+0.2*(3.0-0.15)*2", "3.420", "6.0*0.2*(3.0-0.15)",
            "N2 床板（2F）が先（ラーメンの区分は床板→壁）。壁は床板の下まで 2.85m"),
          alt={XOFF: X("37.20", "6.0*3.0*2+0.2*3.0*2", "3.600", "6.0*0.2*3.0", "N2 判定しない（従来）")}),
        M("CF-WT-SLB", "SLB", "8.0", "6.0", "0.15", 0, 0, "-0.075",
          X("46.80", "8.0*6.0-6.0*0.2", "7.200", "8.0*6.0*0.15",
            "N2 底面に壁の切り口が 1.20㎡ 接し、1.0㎡ を超えるので引く"),
          floor="2F",
          alt={XOFF: X("48.00", "8.0*6.0", "7.200", "8.0*6.0*0.15", "N2 判定しない（従来）")}),
    ], "N2", skip=RAHMEN_ONLY, checks=[
        C("和集合の体積", [], ["CF-WT-WAL", "CF-WT-SLB"], None, "8.0*6.0*0.15+6.0*0.2*(3.0-0.15)"),
    ]),
    G("基礎梁と柱の取り合い 接続 0.48㎡（柱 0.8 角、幅 0.4 の基礎梁を柱芯まで入力）", [
        *[M(key, "COL", "0.8", "0.8", "1.5", x, 0, "-0.75",
            X("4.80", "(0.8+0.8)*2*1.5", "0.960", "0.8*0.8*1.5",
              "N4 柱を通す。基礎梁の端 0.4×1.2=0.48㎡ が接するが、異幅で 1.0㎡ 以下なので引かない"),
            alt={BT: X("4.32", "(0.8+0.8)*2*1.5-0.4*1.2", "0.768", "0.8*0.8*1.5-0.4*0.4*1.2",
                       "N4 基礎梁を通す（従来）。柱は基礎梁との重なり 0.4×0.4×1.2 を引き、基礎梁の断面 0.4×1.2 は拾わない")})
          for key, x in (("FBA-COL-1", 0), ("FBA-COL-2", "6.0"))],
        M("FBA-FGB", "FGB", "6.0", "0.4", "1.2", "3.0", 0, "-0.6",
          X("12.48", "(6.0-0.4*2)*1.2*2", "2.496", "0.4*1.2*(6.0-0.4*2)",
            "N4 柱の面から面まで 5.2m（基礎梁＝柱間の内法）。S6 底面なし。両端は柱に接して拾わない"),
          alt={BT: X("14.40", "6.0*1.2*2", "2.880", "0.4*1.2*6.0",
                     "N4 基礎梁が全長。側面のうち柱の中の 0.4×1.2=0.48㎡ は柱に接するが 1.0㎡ 以下で引かない")}),
    ], "N4", skip=RAHMEN_ONLY, checks=[
        C("和集合の体積", [], ["FBA-COL-1", "FBA-COL-2", "FBA-FGB"], None, "0.8*0.8*1.5*2+0.4*1.2*(6.0-0.8)"),
        C("和集合の体積", [BT], ["FBA-COL-1", "FBA-COL-2", "FBA-FGB"], None, "0.8*0.8*1.5*2+0.4*1.2*(6.0-0.8)"),
    ]),
    G("基礎梁と柱の取り合い 接続 1.08㎡（柱 1.0 角、幅 0.6・せい 1.8 の基礎梁を柱芯まで入力）", [
        *[M(key, "COL", "1.0", "1.0", "2.0", x, 0, "-1.0",
            X("6.92", "(1.0+1.0)*2*2.0-0.6*1.8", "2.000", "1.0*1.0*2.0",
              "N4 柱を通す。基礎梁の端 0.6×1.8=1.08㎡ が接し、S1 で 1.0㎡ を超えるので引く"),
            alt={BT: X("6.92", "(1.0+1.0)*2*2.0-0.6*1.8", "1.460", "1.0*1.0*2.0-0.5*0.6*1.8",
                       "N4 基礎梁を通す（従来）。柱は重なり 0.5×0.6×1.8 を引き、断面 0.6×1.8 は拾わない")})
          for key, x in (("FBB-COL-1", 0), ("FBB-COL-2", "6.0"))],
        M("FBB-FGB", "FGB", "6.0", "0.6", "1.8", "3.0", 0, "-0.9",
          X("18.00", "(6.0-0.5*2)*1.8*2", "5.400", "0.6*1.8*(6.0-0.5*2)",
            "N4 柱の面から面まで 5.0m。S6 底面なし。両端は柱に接して拾わない"),
          alt={BT: X("21.60", "6.0*1.8*2", "6.480", "0.6*1.8*6.0",
                     "N4 基礎梁が全長。側面のうち柱の中の 0.5×1.8=0.90㎡ は柱に接するが 1.0㎡ 以下で引かない")}),
    ], "N4", skip=RAHMEN_ONLY, checks=[
        C("和集合の体積", [], ["FBB-COL-1", "FBB-COL-2", "FBB-FGB"], None, "1.0*1.0*2.0*2+0.6*1.8*(6.0-1.0)"),
        C("和集合の体積", [BT], ["FBB-COL-1", "FBB-COL-2", "FBB-FGB"], None, "1.0*1.0*2.0*2+0.6*1.8*(6.0-1.0)"),
    ]),
    G("壁式の小さな建物（平行な壁 2 枚。床板と梁を壁芯まで入力。壁は床板の上端まで）", [
        *[M(key, "WAL", "6.0", "0.2", "3.0", 0, y, "1.5",
            X("36.09", "6.0*3.0+(6.0-0.4)*(3.0-0.15)+0.4*(3.0-0.6)+(0.1*3.0+0.1*(3.0-0.15))*2", "3.492",
              "6.0*0.2*3.0-0.4*0.1*0.6-(6.0-0.4)*0.1*0.15",
              "ラーメン（既定）: 梁→床板→壁。壁の内側半分は床板・梁の下まで（切り口は拾わない）。外側の面は全高。"
              "両端は外側半分 3.0、内側半分 2.85"),
            alt={WALL: X("36.36", "6.0*3.0+6.0*3.0-(6.0-0.4)*0.15+0.2*3.0*2", "3.600", "6.0*0.2*3.0",
                         "N5 壁が先で床板を貫く。内側の面から床板の接続 5.6×0.15=0.84㎡ を面積によらず引く。"
                         "梁の端 0.4×0.6=0.24㎡ は 1.0㎡ 以下で引かない")})
          for key, y in (("WT1-WAL-S", 0), ("WT1-WAL-N", "4.0"))],
        M("WT1-GIR", "GIR", "0.4", "4.0", "0.6", 0, "2.0", "2.7",
          X("5.20", "0.4*4.0+(4.0*0.6-4.0*0.15)*2", "0.960", "0.4*0.6*4.0",
            "ラーメン: 梁が先で壁芯まで 4.0m。側面から床板 4.0×0.15 を引く（S1）。底の壁との接続 0.04㎡ は引かない"),
          alt={WALL: X("4.94", "0.4*(4.0-0.2)+((4.0-0.2)*0.6-(4.0-0.2)*0.15)*2", "0.912", "0.4*0.6*(4.0-0.2)",
                       "N5 小梁として壁の面から面まで 3.8m。側面から床板を引く（梁と床板は面積によらず）")}),
        M("WT1-SLB", "SLB", "6.0", "4.0", "0.15", 0, "2.0", "2.925",
          X("22.40", "6.0*4.0-0.4*4.0", "3.360", "(6.0*4.0-0.4*4.0)*0.15",
            "ラーメン: 床板は梁のあと・壁の前。梁の分を引く。壁の上の帯 5.6×0.1=0.56㎡ は 1.0㎡ 以下で引かない"),
          alt={WALL: X("21.28", "(6.0-0.4)*(4.0-0.2)", "3.192", "(6.0-0.4)*(4.0-0.2)*0.15",
                       "N5 床板は壁と小梁のあと。壁の内法 3.8m から小梁の幅を除く")}),
    ], "N5", checks=[
        C("和集合の体積", [], ["WT1-WAL-S", "WT1-WAL-N", "WT1-GIR", "WT1-SLB"], None,
          "6.0*0.2*3.0*2+0.4*0.6*3.8+(6.0-0.4)*3.8*0.15"),
        C("和集合の体積", [WALL], ["WT1-WAL-S", "WT1-WAL-N", "WT1-GIR", "WT1-SLB"], None,
          "6.0*0.2*3.0*2+0.4*0.6*3.8+(6.0-0.4)*3.8*0.15"),
    ]),
    G("壁式の小さな建物（床板と梁を壁の内法で入力）", [
        *[M(key, "WAL", "6.0", "0.2", "3.0", 0, y, "1.5",
            X("37.20", "6.0*3.0*2+0.2*3.0*2", "3.600", "6.0*0.2*3.0",
              "ラーメン: 内側の面に床板 5.6×0.15=0.84㎡ と梁 0.24㎡ が接するが、どちらも 1.0㎡ 以下で引かない"),
            alt={WALL: X("36.36", "6.0*3.0*2-(6.0-0.4)*0.15+0.2*3.0*2", "3.600", "6.0*0.2*3.0",
                         "N5 壁式の壁と床板の接続 0.84㎡ は面積によらず引く（通則(2)2)）。梁の 0.24㎡ は引かない")})
          for key, y in (("WT2-WAL-S", 0), ("WT2-WAL-N", "4.0"))],
        M("WT2-GIR", "GIR", "0.4", "3.8", "0.6", 0, "2.0", "2.7",
          X("4.94", "0.4*3.8+(3.8*0.6-3.8*0.15)*2", "0.912", "0.4*0.6*3.8",
            "どちらの構造でも同じ。側面から床板を引く。両端は壁に接して拾わない")),
        M("WT2-SLB", "SLB", "6.0", "3.8", "0.15", 0, "2.0", "2.925",
          X("21.28", "6.0*3.8-0.4*3.8", "3.192", "(6.0*3.8-0.4*3.8)*0.15", "どちらの構造でも同じ。梁の分を引く")),
    ], "N5"),
    G("底盤（平らな床板。底面型枠を計上しない）と、その上に立つ壁", [
        M("BS-SLB-X", "SLB", "6.0", "5.0", "0.3", 0, 0, "-0.15",
          X("0.00", "0", "9.000", "6.0*5.0*0.3", "N6 底盤の型枠は傾斜部分だけ。平らなので 0"), policy="exclude"),
        M("BS-WAL", "WAL", "4.0", "0.2", "3.0", 0, 0, "1.5",
          X("25.20", "4.0*3.0*2+0.2*3.0*2", "2.400", "4.0*0.2*3.0", "底盤の上に立つだけ。下端は型枠ではない。両端は空き")),
        M("BS-SLB-A", "SLB", "6.0", "5.0", "0.3", "20.0", 0, "-0.15",
          X("30.00", "6.0*5.0", "9.000", "6.0*5.0*0.3", "対照: 指定なし（自動）は床板として底面を拾う")),
    ], "N6"),
]

# ------------------------------------------------------------------------------------------------
# 同じ高さの階の守り（案件 guard）。1F と 1F-B はどちらも 0.0m、2F は 3.0m。
# ------------------------------------------------------------------------------------------------
GUARD_GROUPS = [
    G("高さが同じ階どうし（1F と 1F-B）は互いに相手にしない", [
        M("EQ1-WAL", "WAL", "6.0", "0.2", "3.0", 0, 0, "1.5",
          X("37.20", "6.0*3.0*2+0.2*3.0*2", "3.600", "6.0*0.2*3.0", "N2 守り。1F-B の梁と重なっても切らない")),
        M("EQ1-GIR", "GIR", "6.0", "0.4", "0.7", 0, 0, "2.65",
          X("11.36", "0.4*6.0+0.7*6.0*2+0.4*0.7*2", "1.680", "0.4*0.7*6.0", "N2 守り。壁と接続しない"), floor="1F-B"),
    ], "N2 守り"),
    G("高さが違う階（1F-B の壁と 2F の梁）は判定する", [
        M("EQ2-WAL", "WAL", "6.0", "0.2", "3.0", 0, 0, "1.5",
          X("28.52", "6.0*(3.0-0.7)*2+0.2*(3.0-0.7)*2", "2.760", "6.0*0.2*(3.0-0.7)", "N2 守りは同じ高さの階だけ"),
          floor="1F-B",
          alt={XOFF: X("37.20", "6.0*3.0*2+0.2*3.0*2", "3.600", "6.0*0.2*3.0", "N2 判定しない（従来）")}),
        M("EQ2-GIR", "GIR", "6.0", "0.4", "0.7", 0, 0, "-0.35",
          X("10.16", "0.4*6.0-0.2*6.0+0.7*6.0*2+0.4*0.7*2", "1.680", "0.4*0.7*6.0", "N2 底の接続 1.20㎡ を引く"),
          floor="2F",
          alt={XOFF: X("11.36", "0.4*6.0+0.7*6.0*2+0.4*0.7*2", "1.680", "0.4*0.7*6.0", "N2 判定しない（従来）")}),
    ], "N2 守り", skip=RAHMEN_ONLY),
    G("同じ高さの階があっても、同じ階の中は従来どおり判定する（1F-B の中の壁と梁）", [
        M("EQ3-WAL", "WAL", "6.0", "0.2", "3.0", 0, 0, "1.5",
          X("28.52", "6.0*(3.0-0.7)*2+0.2*(3.0-0.7)*2", "2.760", "6.0*0.2*(3.0-0.7)", "同じ階。梁が先で壁は梁の下まで"),
          floor="1F-B"),
        M("EQ3-GIR", "GIR", "6.0", "0.4", "0.7", 0, 0, "2.65",
          X("10.16", "0.4*6.0-0.2*6.0+0.7*6.0*2+0.4*0.7*2", "1.680", "0.4*0.7*6.0", "同じ階。底の接続 1.20㎡ を引く"),
          floor="1F-B"),
    ], "N2 守り", skip=RAHMEN_ONLY),
]

# ------------------------------------------------------------------------------------------------
# 11-06 の例（案件 std1106）。期待値は 11-06 の oracle.py の定数をそのまま使う（基礎梁を通す・同じ階）。
# 今回の既定で値が変わる部材だけ、ここで手計算し直した値を足す。
# ------------------------------------------------------------------------------------------------
CT = ("foundation_beam_column", "column_through")
OVERRIDES_1106 = {
    # 「基礎梁の端に同じ高さの柱」: 柱 0.6 角×0.8、基礎梁 4.0×0.6×0.8（x 0〜4、柱は x -0.3〜0.3）
    "FC-FGB": {CT: X("6.40", "(4.0-0.3)*0.8*2+0.6*0.8", "1.776", "0.6*0.8*(4.0-0.3)",
                     "N4 柱を通す。基礎梁は柱の面から 3.7m。先の端 0.6×0.8 は空き。S6 底面なし")},
    "FC-COL": {CT: X("1.44", "0.6*0.8*3", "0.288", "0.6*0.6*0.8",
                     "N4 柱を通す。東面は同一幅の基礎梁の接続 0.48㎡ で、通則(2)2)「同一幅の柱と梁等」として面積によらず"
                     "柱（さきの部分）で引く（判断: 基礎梁を「梁等」に含める。含めないなら 1.92）")},
    # 「基礎梁どうしの十字（東西が先）」: 南北が先の設定で入れ替わる
    "XF-FGBX": {NS: X("9.60", "5.6*0.8*2+0.4*0.8*2", "1.792", "0.4*0.8*5.6",
                      "N1 南北が先。東西の梁はあとの部分で交差の 0.4 を内法で引く")},
    "XF-FGBY": {NS: X("10.24", "6.0*0.8*2+0.4*0.8*2", "1.920", "0.4*0.8*6.0",
                      "N1 南北が先で全長。東西の梁 0.32㎡ は引かない")},
}


def load_1106():
    spec = importlib.util.spec_from_file_location("oracle_1106", ORACLE_1106)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def std1106_groups():
    old = load_1106()
    groups = []
    for title, members in old.GROUPS:
        converted = []
        for m in members:
            base = {"area": m["expected_area"], "area_f": m["area_formula"], "vol": m["expected_volume"],
                    "vol_f": m["volume_formula"], "rule": "11-06: " + m["rule"]}
            converted.append({**{k: m[k] for k in ("key", "type", "width", "depth", "height", "pos_x", "pos_y", "pos_z",
                                                   "properties", "bottom_face_policy", "openings", "expected_status",
                                                   "geometry")},
                              "floor": "1F", "base": base, "alt": dict(OVERRIDES_1106.get(m["key"], {}))})
        groups.append(G("11-06: " + title, converted, "11-06 の回帰"))
    return groups


def group_sets():
    return {"new": NEW_GROUPS, "guard": GUARD_GROUPS, "std1106": std1106_groups()}


def expected_for(member, settings):
    """設定の組に対する部材の期待値。合う alt が 2 つ以上あって値が違う時は誤り"""
    eff = effective(settings)
    hits = [exp for (key, value), exp in member["alt"].items() if eff[key] == value]
    if len({(h["area"], h["vol"]) for h in hits}) > 1:
        raise ValueError(f"{member['key']} に設定 {eff} で合う期待値が複数あります")
    return hits[0] if hits else member["base"]


def origin_of(index):
    return Decimal((index % 6 + 1) * 100), Decimal((index // 6 + 1) * 100)


# ------------------------------------------------------------------------------------------------
# 自己検査（HTTP なし）
# ------------------------------------------------------------------------------------------------
def box(m):
    return [(m["pos_x"] - m["width"] / 2, m["pos_x"] + m["width"] / 2),
            (m["pos_y"] - m["depth"] / 2, m["pos_y"] + m["depth"] / 2),
            (m["pos_z"] - m["height"] / 2, m["pos_z"] + m["height"] / 2)]


def self_check():
    problems = []
    sets = group_sets()
    floors_ok = {name: {f for f, _ in floors} for name, floors in FLOORS.items()}
    for set_name, groups in sets.items():
        keys = [m["key"] for g in groups for m in g["members"]]
        if len(keys) != len(set(keys)):
            problems.append(f"{set_name}: 部材のキーが重複しています")
        for g in groups:
            if not g["skip"] <= set(PROFILES):
                problems.append(f"{g['title']}: 知らない設定の組 {g['skip']}")
            for m in g["members"]:
                if m["floor"] not in floors_ok[set_name]:
                    problems.append(f"{m['key']}: 案件 {set_name} に階 {m['floor']} がありません")
                for (key, value), exp in [((None, None), m["base"]), *m["alt"].items()]:
                    if key is not None and (key not in CHOICES or value not in CHOICES[key]):
                        problems.append(f"{m['key']}: 知らない設定 {key}={value}")
                    if exp["area"] is not None and round_area(evaluate(exp["area_f"])) != exp["area"]:
                        problems.append(f"{m['key']} 面積 {exp['area']} 式 {exp['area_f']} = {evaluate(exp['area_f'])}")
                    if exp["vol"] is not None and round_volume(evaluate(exp["vol_f"])) != exp["vol"]:
                        problems.append(f"{m['key']} 体積 {exp['vol']} 式 {exp['vol_f']} = {evaluate(exp['vol_f'])}")
                for name, profile in PROFILES.items():
                    try:
                        expected_for(m, profile["settings"])
                    except ValueError as err:
                        problems.append(str(err))
            by_key = {m["key"]: m for m in g["members"]}
            for c in g["checks"]:
                settings = dict(c["when"])
                exps = [expected_for(by_key[k], settings) for k in c["keys"]]
                if c["area_f"] is not None:
                    total, other = sum(e["area"] for e in exps), round_area(evaluate(c["area_f"]))
                    if total != other:
                        problems.append(f"検算 {g['title']} {c['label']} {settings}: 面積の合計 {total} ≠ {other}")
                if c["vol_f"] is not None:
                    total, other = sum(e["vol"] for e in exps), round_volume(evaluate(c["vol_f"]))
                    if total != other:
                        problems.append(f"検算 {g['title']} {c['label']} {settings}: 体積の合計 {total} ≠ {other}")
        # 例どうしは平面で 10m 以上離す（原点をずらした外接矩形で確かめる。階が違っても平面は共通）
        rects = []
        for index, g in enumerate(groups):
            ox, oy = origin_of(index)
            xs = [v + ox for m in g["members"] for v in box(m)[0]]
            ys = [v + oy for m in g["members"] for v in box(m)[1]]
            rects.append((g["title"], min(xs), max(xs), min(ys), max(ys)))
        for i, a in enumerate(rects):
            for b in rects[i + 1:]:
                gap = max(b[1] - a[2], a[1] - b[2], b[3] - a[4], a[3] - b[4])
                if gap < 10:
                    problems.append(f"{set_name}: 例「{a[0]}」と「{b[0]}」が近すぎます（{gap}m）")
    for key in OVERRIDES_1106:
        if not any(m["key"] == key for g in sets["std1106"] for m in g["members"]):
            problems.append(f"11-06 に {key} がありません")
    return problems


def audit_1106():
    """11-06 の例のうち、基礎梁と柱が接する組・同じ種類が重なる組を洗い出す（期待値は変えない）"""
    found = []
    for g in std1106_groups():
        members = g["members"]
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                ba, bb = box(a), box(b)
                gaps = [min(x[1], y[1]) - max(x[0], y[0]) for x, y in zip(ba, bb)]
                touching = all(gap >= 0 for gap in gaps) and sum(gap > 0 for gap in gaps) >= 2
                overlapping = all(gap > 0 for gap in gaps)
                kinds = {a["type"], b["type"]}
                if kinds == {"FGB", "COL"} and touching:
                    found.append({"group": g["title"], "pair": [a["key"], b["key"]], "kind": "基礎梁×柱",
                                  "overlap_volume": str(gaps[0] * gaps[1] * gaps[2]) if overlapping else "0（接するだけ）"})
                if a["type"] == b["type"] and overlapping:
                    found.append({"group": g["title"], "pair": [a["key"], b["key"]], "kind": f"同じ種類 {a['type']} の重なり",
                                  "overlap_volume": str(gaps[0] * gaps[1] * gaps[2])})
    return found


def table():
    lines = []
    for set_name, groups in group_sets().items():
        if set_name == "std1106":
            changed = [(g["title"], m) for g in groups for m in g["members"] if m["alt"]]
            lines.append("\n### 案件 std1106（11-06 の例。値が変わる部材だけ）\n")
            lines.append("| 例 | 部材 | 設定 | 面積 | 式 | 体積 | 式 |\n|---|---|---|---|---|---|---|")
            for title, m in changed:
                rows = [("11-06 の値", m["base"]), *[(f"{k}={v}", e) for (k, v), e in m["alt"].items()]]
                for label, e in rows:
                    lines.append(f"| {title} | {m['key']} | {label} | {e['area']} | `{e['area_f']}` | {e['vol']} | `{e['vol_f']}` |")
            continue
        lines.append(f"\n### 案件 {set_name}\n")
        lines.append("| 例 | 部材 | 種類・階 | 寸法 w×d×h / 中心 x,y,z | 設定 | 面積 | 式 | 体積 | 式 |\n"
                     "|---|---|---|---|---|---|---|---|---|")
        for g in groups:
            for m in g["members"]:
                rows = [("既定", m["base"]), *[(f"{k}={v}", e) for (k, v), e in m["alt"].items()]]
                for label, e in rows:
                    lines.append(f"| {g['title']} | {m['key']} | {m['type']} {m['floor']} | "
                                 f"{m['width']}×{m['depth']}×{m['height']} / {m['pos_x']},{m['pos_y']},{m['pos_z']} | "
                                 f"{label} | {e['area']} | `{e['area_f']}` | {e['vol']} | `{e['vol_f']}` |")
    return "\n".join(lines)


# ------------------------------------------------------------------------------------------------
# HTTP（11-06 の oracle.py と同じ形）
# ------------------------------------------------------------------------------------------------
class Api:
    def __init__(self, base):
        if not ALLOWED_BASE.match(base):
            raise SystemExit(f"隔離環境以外には送りません: {base}")
        self.base = base
        self.token = None
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def request(self, method, path, body=None, timeout=180):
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


def default_credentials():
    root = Path(os.environ.get("FWQO_STATE_DIR") or Path.home() / ".cache" / "formwork-cad-fwqo")
    return root / "credentials.json"


def create_members(api, floors, members, origin):
    created, errors = {}, {}
    for member in members:
        body = {
            "type": member["type"], "name": member["key"],
            "width": float(member["width"]), "depth": float(member["depth"]), "height": float(member["height"]),
            "pos_x": float(member["pos_x"] + origin[0]), "pos_y": float(member["pos_y"] + origin[1]),
            "pos_z": float(member["pos_z"]),
        }
        if member["properties"] is not None:
            body["properties"] = member["properties"]
        if member["bottom_face_policy"] is not None:
            body["bottom_face_policy"] = member["bottom_face_policy"]
        if member["geometry"] is not None:
            pairs = re.findall(r"(-?[0-9.]+) (-?[0-9.]+)", member["geometry"])
            moved = ",".join(f"{Decimal(a) + origin[0]} {Decimal(b) + origin[1]}" for a, b in pairs)
            body["geometry"] = f"POLYGON(({moved}))"
        code, payload = api.request("POST", f"/api/floors/{floors[member['floor']]}/members", body)
        if code not in (200, 201):
            errors[member["key"]] = f"作成が {code}: {str(payload)[:200]}"
            continue
        created[member["key"]] = payload["id"]
        for opening in member["openings"]:
            api.must("POST", f"/api/members/{payload['id']}/openings", opening)
    return created, errors


def recalculate(api, project_id):
    started = time.monotonic()
    accepted = api.must("POST", f"/api/projects/{project_id}/calculation/recalc", ok=(202,))
    task_id = accepted["task_id"]
    deadline = time.time() + TASK_TIMEOUT_SECONDS
    while time.time() < deadline:
        time.sleep(2)
        task = api.must("GET", f"/api/spatial-calc/tasks/{task_id}")
        if task["status"] in ("COMPLETED", "FAILED"):
            if task["status"] != "COMPLETED":
                raise RuntimeError(f"再計算が完了しませんでした: {task.get('status')} {task.get('error')}")
            return round(time.monotonic() - started, 1)
    raise RuntimeError("再計算が時間内に終わりませんでした")


def as_decimal(value):
    """製品の数値を丸めずに Decimal へ。無い・数でない場合は None（0 に置き換えない）"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return Decimal(repr(value))


def member_diagnostics(api, project_id):
    """不一致の原因を読むための補助情報。期待値にも判定にも使わない"""
    detail = api.must("GET", f"/api/projects/{project_id}")
    return detail, {
        m["name"]: {"floor": floor.get("name"), "formwork_area_a": m.get("formwork_area"),
                    "formwork_area_b": m.get("formwork_area_sfcgal"), "needs_review": m.get("needs_review"),
                    "review_reason": m.get("review_reason")}
        for floor in detail.get("floors", []) for m in floor.get("members", [])
    }


def compare(report, diagnostics, group, settings, create_errors, profile):
    by_name = {}
    for row in report.get("details") or []:
        by_name.setdefault(row.get("name"), []).append(row)
    rows = []
    for member in group["members"]:
        exp = expected_for(member, settings)
        found = by_name.get(member["key"], [])
        row = found[0] if len(found) == 1 else {}
        actual_area = as_decimal(row.get("formwork_area"))
        actual_volume = as_decimal(row.get("concrete_volume"))
        status_ok = row.get("calculation_status") == member["expected_status"]
        if member["expected_status"] == "calculated":
            area_ok = status_ok and actual_area is not None and actual_area == exp["area"]
            volume_ok = status_ok and actual_volume is not None and actual_volume == exp["vol"]
        else:
            area_ok = volume_ok = status_ok
        changed_from_base = exp is not member["base"]
        rows.append({
            "profile": profile, "group": group["title"], "target": group["target"], "key": member["key"],
            "type": member["type"], "floor": member["floor"], "expectation": "alt" if changed_from_base else "base",
            "expected_status": member["expected_status"], "calculation_status": row.get("calculation_status"),
            "expected_area": str(exp["area"]) if exp["area"] is not None else None, "product_area": row.get("formwork_area"),
            "area_difference": (str(actual_area - exp["area"]) if actual_area is not None and exp["area"] is not None else None),
            "expected_volume": str(exp["vol"]) if exp["vol"] is not None else None,
            "product_volume": row.get("concrete_volume"),
            "volume_difference": (str(actual_volume - exp["vol"]) if actual_volume is not None and exp["vol"] is not None
                                  else None),
            "area_source": row.get("area_source"),
            "match": bool(area_ok and volume_ok), "area_match": bool(area_ok), "volume_match": bool(volume_ok),
            "missing_fields": row.get("missing_fields"), "calculation_errors": row.get("calculation_errors"),
            "rows_found": len(found), "create_error": create_errors.get(member["key"]),
            "area_formula": exp["area_f"], "volume_formula": exp["vol_f"], "rule": exp["rule"],
            "diagnostic": diagnostics.get(member["key"]),
        })
    return rows


def run_set(api, profile_name, set_name, groups, suffix):
    profile = PROFILES[profile_name]
    settings = profile["settings"]
    project = api.must("POST", "/api/projects", {"name": f"数量の選択肢-{profile_name}-{set_name}-{suffix}"})
    project_id = project["id"]
    floors = {project["floors"][0]["name"]: project["floors"][0]["id"]}
    info = {"set": set_name, "project_id": project_id, "settings_sent": settings}
    if settings:
        code, payload = api.request("PUT", f"/api/projects/{project_id}", {"settings": settings})
        info["put_status"] = code
        if code >= 300:
            info["put_body"] = str(payload)[:400]
    for name, elevation in FLOORS[set_name]:
        if name in floors:
            continue
        floor = api.must("POST", f"/api/projects/{project_id}/floors", {"name": name, "elevation": elevation})
        floors[name] = floor["id"]
    create_errors, chosen = {}, []
    for index, group in enumerate(groups):
        if profile_name in group["skip"]:
            continue
        _, errors = create_members(api, floors, group["members"], origin_of(index))
        create_errors.update(errors)
        chosen.append(group)
    time.sleep(BACKGROUND_SETTLE_SECONDS)
    info["recalc_seconds"] = recalculate(api, project_id)
    report = api.must("GET", f"/api/projects/{project_id}/calculation")
    detail, diagnostics = member_diagnostics(api, project_id)
    stored = detail.get("settings") or {}
    info["settings_stored"] = {k: stored.get(k) for k in CHOICES if k in stored}
    info["floors"] = [{"name": f.get("name"), "elevation": f.get("elevation")} for f in detail.get("floors", [])]
    info["completion"] = report.get("completion")
    info["groups"] = [g["title"] for g in chosen]
    # 計算範囲の確認（要確認の印）。判定には使わず、変更の前後で何が出るかを残す
    scope = api.must("GET", f"/api/projects/{project_id}/calculation-scope")
    info["scope_summary"] = scope.get("summary")
    info["scope_issues"] = [{"code": i.get("code"), "level": i.get("level"), "member": i.get("member_name"),
                             "message": str(i.get("message_ja") or i.get("message"))[:160]}
                            for i in scope.get("issues", [])]
    rows = []
    for group in chosen:
        rows.extend(compare(report, diagnostics, group, settings, create_errors, profile_name))
    checks = []
    if settings:
        checks.append({"check": f"{profile_name}/{set_name}: 設定を保存して読み戻せる",
                       "match": info.get("put_status") == 200 and info["settings_stored"] == settings,
                       "detail": {"put_status": info.get("put_status"), "stored": info["settings_stored"]}})
    return info, rows, checks


def main():
    parser = argparse.ArgumentParser(description="数量の選択肢の独立照合（隔離環境専用）")
    parser.add_argument("output", nargs="?", help="結果 JSON の保存先")
    parser.add_argument("--base", default="http://127.0.0.1:8831", help="API の URL（isolated_stack.py の環境だけ）")
    parser.add_argument("--profile", default="default", help="設定の組（カンマ区切り、all で全部）: " + ",".join(PROFILES))
    parser.add_argument("--sets", default="", help="作る案件を絞る（new,guard,std1106 のカンマ区切り）")
    parser.add_argument("--credentials", default=str(default_credentials()), help="isolated_stack.py が置いた合成アカウント")
    parser.add_argument("--label", default="", help="結果に残す区分（修正前・修正後など）")
    parser.add_argument("--self-check", action="store_true")
    parser.add_argument("--table", action="store_true")
    parser.add_argument("--audit-1106", action="store_true")
    args = parser.parse_args()

    if args.self_check or args.table or args.audit_1106:
        problems = self_check()
        if args.table:
            print(table())
        if args.audit_1106:
            print(json.dumps(audit_1106(), ensure_ascii=False, indent=1))
        members = sum(len(g["members"]) for groups in group_sets().values() for g in groups)
        checks = sum(len(g["checks"]) for groups in group_sets().values() for g in groups)
        print(f"自己検査: 部材 {members}（案件ごとの例の部材の合計）・検算 {checks} 件・問題 {len(problems)}", file=sys.stderr)
        for p in problems:
            print("  " + p, file=sys.stderr)
        return 1 if problems else 0
    if not args.output:
        parser.error("結果 JSON の保存先が要ります")

    names = list(PROFILES) if args.profile == "all" else [p.strip() for p in args.profile.split(",") if p.strip()]
    only_sets = {s.strip() for s in args.sets.split(",") if s.strip()}
    suffix = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    result = {"label": args.label, "started_at_utc": suffix, "profiles_requested": names,
              "judgement_basis": "部材別の完全一致（面積 0.01㎡・体積 0.001m³）。総量は判定に使わない",
              "defaults": DEFAULTS}
    exit_code = 2
    try:
        unknown = [n for n in names if n not in PROFILES]
        if unknown:
            raise RuntimeError(f"知らない設定の組: {unknown}")
        problems = self_check()
        if problems:
            raise RuntimeError("手計算の定数と式・検算が一致しません: " + " / ".join(problems))
        credentials = json.loads(Path(args.credentials).read_text())
        if credentials.get("base") != args.base:
            raise RuntimeError(f"合成アカウントの環境（{credentials.get('base')}）と送り先（{args.base}）が違います")
        result["stack"] = {"stack_id": credentials.get("stack_id"), "commit": credentials.get("commit")}
        api = Api(args.base)
        login = api.must("POST", "/api/auth/login", {"email": credentials["email"], "password": credentials["password"]})
        if isinstance(login, dict) and login.get("access_token"):
            api.token = login["access_token"]
        sets = group_sets()
        rows, checks, projects = [], [], []
        for name in names:
            for set_name in PROFILES[name]["sets"]:
                if only_sets and set_name not in only_sets:
                    continue
                info, set_rows, set_checks = run_set(api, name, set_name, sets[set_name], suffix)
                info["profile"] = name
                projects.append(info)
                rows += set_rows
                checks += set_checks
                print(f"{name}/{set_name}: 部材 {len(set_rows)} 一致 {sum(r['match'] for r in set_rows)} "
                      f"再計算 {info['recalc_seconds']} 秒", file=sys.stderr)
        result["projects"] = projects
        result["members_total"] = len(rows)
        result["members"] = rows
        result["checks"] = checks
        result["mismatches"] = [f"{r['profile']}/{r['key']}" for r in rows if not r["match"]]
        result["failed_checks"] = [c["check"] for c in checks if not c["match"]]
        summary = {}
        for r in rows:
            s = summary.setdefault(r["profile"], {"members": 0, "match": 0, "mismatch_keys": []})
            s["members"] += 1
            s["match"] += int(r["match"])
            if not r["match"]:
                s["mismatch_keys"].append(r["key"])
        result["summary_by_profile"] = summary
        result["all_match"] = not result["mismatches"] and not result["failed_checks"]
        exit_code = 0 if result["all_match"] else 1
    except Exception as error:  # 失敗は失敗として保存する。一致扱いにしない
        result["all_match"] = False
        result["run_error"] = f"{type(error).__name__}: {error}"

    with open(args.output, "w", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=1)
        out.write("\n")
    members = result.get("members", [])
    print(f"部材 {len(members)} 一致 {sum(1 for r in members if r['match'])} 不一致 {len(result.get('mismatches', []))} "
          f"確認 {len(result.get('checks', []))} 失敗 {len(result.get('failed_checks', []))} エラー {result.get('run_error')}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
