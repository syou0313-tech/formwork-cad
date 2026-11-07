#!/usr/bin/env python3
"""公共建築数量積算基準（令和5年改定）第4編第2章に基づく数量の独立照合。

使い方:
    python3 -I oracle.py <結果 JSON の保存先> [--label 修正前]
終了値: 全一致 0 / 不一致 1 / エラー 2

製品コードを import しない。標準ライブラリと HTTP API だけで動く。
期待値は standard-excerpt.txt（基準の原文）と承認済み計画の表から手計算した Decimal の定数で、
式は同じ行に文字列で残す。起動時に式と定数の一致を確かめ、製品の出力は期待値に使わない。
判定は部材別の完全一致（面積 0.01㎡、体積 0.001m³）。総量では判定しない。
接続先は隔離環境 127.0.0.1:8821 だけを許す。

使う規則（条文は standard-excerpt.txt の行番号ではなく条項で示す）:
  S1 接続: 通則(2)1)2)。梁と床板、同幅の柱と梁は「さきの部分」（梁、柱）の接続面を面積によらず引く。
     それ以外は測る面に他の部材が接する面積が 1 か所 1.0㎡ を超えたら引き、1.0㎡ 以下は引かない。
     部材の順序に関係なく判定する。1 か所は「測る面×相手の部材」の単位（判断。報告を参照）。
  S2 壁: (5)2)「階段スラブによる壁の型枠の欠除はないものとする」。階段が接していても引かない。
  S3 床板: (4)2)「型枠の数量は、コンクリートの底面の面積とする」。外周の厚みを足さない。
     柱と重なる部分は通則(2)2) の 1.0㎡ 判定に従う（1 か所 1.0㎡ 以下なら底面を減らさない）。
  S4 梁・壁の端: 通則(2)1)、(3)2)、(5)2) と計画 #4。他の部材に接している部分は拾わず、
     空いている部分（片持梁の先、袖壁の端）は拾う。端の一部だけ接する時は接していない部分だけ足す。
  S5 案件ごとの小口の選択は無い（計画 #5）。設定に値があっても数量を変えない。
  S6 基礎梁: (1)3)②。既定は側面だけ。指定した部材だけ底面を足す（bottom_face_policy=include）。
  S7 階段: (6)2)、通則(2)5)。底面＋蹴上＋踏面（側板と踊り場は入力がある時だけ計上）。
     段数・蹴上・踏面が未入力なら計算対象外で承認は 422（計画 #7）。
  S8 開口: 通則(2)3)、(1)4)。1 か所 0.5㎡ 以下は引かず、超えたら引く（変更なし）。
  V  体積: 順序は基準の区分どおり（独立基礎→基礎梁→柱→大梁→小梁→床板→壁）。あとの部分から、さきの部分との重なりを引く。
     床板と底盤は (4)1)、(1)4)①「柱との取り合い部分の欠除はない」ので柱の分を引かない。
     同じ種類の梁どうしは東西方向の梁が先、次に位置の順（基準に定めが無いので判断。報告する）。
     階段の体積は現行式の 幅×水平×高さ÷2。
  L  ロック: 計画 #8。要再計算の間と、計算できていない部材はロックできない。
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
ACCOUNT = "owner-b@audit-b.example.com"  # 合成アカウント（隔離環境の組織 b）
# 隔離環境専用の合成パスワード（監査スクリプトと同じ。実環境の認証情報ではない）
PASSWORD = "Audit-Local-2026!"
XFF = "198.51.100.73"
TASK_TIMEOUT_SECONDS = 600
BACKGROUND_SETTLE_SECONDS = 4  # 部材保存後の裏の処理が走り終わるのを待つ


def D(value):
    return Decimal(str(value))


def round_area(value):
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def round_volume(value):
    return value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)


def evaluate(expression):
    """式の文字列を Decimal で計算する（定数の書き間違いを起動時に見つけるためだけに使う）"""
    code = re.sub(r"\d+(?:\.\d+)?", lambda m: f"D('{m.group()}')", expression)
    return eval(code, {"__builtins__": {}, "D": D, "sqrt": lambda v: v.sqrt()})  # 自分で書いた定数だけを渡す


def M(key, kind, w, d, h, x, y, z, area, area_f, vol, vol_f, rule, **options):
    """1 部材。area / vol は手計算の定数、area_f / vol_f はその式。寸法は m、x y z は中心。"""
    return {
        "key": key, "type": kind, "width": D(w), "depth": D(d), "height": D(h),
        "pos_x": D(x), "pos_y": D(y), "pos_z": D(z),
        "expected_area": Decimal(area) if area is not None else None, "area_formula": area_f,
        "expected_volume": Decimal(vol) if vol is not None else None, "volume_formula": vol_f,
        "rule": rule,
        "properties": options.get("properties"),
        "bottom_face_policy": options.get("policy"),
        "openings": options.get("openings", ()),
        "expected_status": options.get("status", "calculated"),
        "geometry": options.get("geometry"),
    }


COL06 = dict(area="7.20", area_f="(0.6+0.6)*2*3.0", vol="1.080", vol_f="0.6*0.6*3.0")


def col06(key, x, y=0, rule="S1 接続は 1.0㎡ 以下なので引かない"):
    return M(key, "COL", "0.6", "0.6", "3.0", x, y, "1.5", COL06["area"], COL06["area_f"],
             COL06["vol"], COL06["vol_f"], rule)


STAIR_BASE = {"step_count": 10, "riser": 175, "tread": 300}  # 蹴上・踏面は mm（製品の入力の形。期待値の根拠ではない）
# 底 1.2×√(3.0²+1.75²)=4.1677 ＋ 蹴上 0.175×1.2×10=2.10 ＋ 踏面 0.30×1.2×10=3.60 ＝ 9.8677 → 9.87
STAIR_AREA_F = "1.2*sqrt(3.0*3.0+1.75*1.75)+0.175*1.2*10+0.30*1.2*10"
STAIR_VOL_F = "1.2*3.0*1.75/2"


def stair(key, x=0, y=0, properties=None, status="calculated"):
    return M(key, "STR", "1.2", "3.0", "1.75", x, y, "0.875", "9.87", STAIR_AREA_F, "3.150", STAIR_VOL_F,
             "S7 底面＋蹴上＋踏面（計画の表）。V 体積は現行式", properties=properties or STAIR_BASE, status=status)


# ------------------------------------------------------------
# 例（グループごとに原点を 100m 以上離す。接触は同じグループの中だけで起きる）
# ------------------------------------------------------------
GROUPS = [
    ("柱×梁 接続 1.00㎡（引かない・記録6）", [
        # 柱: 周長 8.0×3.0=24.00。接続 1.0×1.0=1.00 は 1.0㎡ 以下で引かない
        M("CONN100-COL", "COL", "2.0", "2.0", "3.0", 0, 0, "1.5", "24.00", "(2.0+2.0)*2*3.0", "12.000", "2.0*2.0*3.0",
          "S1 ちょうど 1.00㎡ は引かない"),
        # 梁: 底 1.0×4.0＋側 1.0×4.0×2＋先端 1.0×1.0。柱に接する端は拾わない
        M("CONN100-GIR", "GIR", "4.0", "1.0", "1.0", 3, 0, "2.5", "13.00", "1.0*4.0+1.0*4.0*2+1.0*1.0", "4.000", "1.0*1.0*4.0",
          "S4 先端は拾う、柱に接する端は拾わない"),
    ]),
    ("柱×梁 接続 1.02㎡（引く・記録6）", [
        M("CONN102-COL", "COL", "2.0", "2.0", "3.0", 0, 0, "1.5", "22.98", "(2.0+2.0)*2*3.0-0.85*1.2", "12.000", "2.0*2.0*3.0",
          "S1 1.02㎡ は 1.0㎡ 超なので引く（順序に関係なく判定）"),
        M("CONN102-GIR", "GIR", "4.0", "0.85", "1.2", 3, 0, "2.4", "14.02", "0.85*4.0+1.2*4.0*2+0.85*1.2", "4.080", "0.85*1.2*4.0",
          "S4 先端 1.02 を足す"),
    ]),
    ("同じ柱の両側に同じ梁（記録7）", [
        M("TWO-COL", "COL", "2.0", "2.0", "3.0", 0, 0, "1.5", "21.96", "(2.0+2.0)*2*3.0-0.85*1.2*2", "12.000", "2.0*2.0*3.0",
          "S1 2 か所とも 1.02㎡ で引く"),
        M("TWO-GIR-L", "GIR", "4.0", "0.85", "1.2", -3, 0, "2.4", "14.02", "0.85*4.0+1.2*4.0*2+0.85*1.2", "4.080", "0.85*1.2*4.0",
          "S4 先端を足す"),
        M("TWO-GIR-R", "GIR", "4.0", "0.85", "1.2", 3, 0, "2.4", "14.02", "0.85*4.0+1.2*4.0*2+0.85*1.2", "4.080", "0.85*1.2*4.0",
          "S4 先端を足す"),
    ]),
    ("柱×壁 接続 1.20㎡（記録7）", [
        M("CW-COL", "COL", "1.0", "1.0", "3.0", 0, 0, "1.5", "10.80", "(1.0+1.0)*2*3.0-0.4*3.0", "3.000", "1.0*1.0*3.0",
          "S1 1.20㎡ を引く"),
        M("CW-WAL", "WAL", "4.0", "0.4", "3.0", "2.5", 0, "1.5", "25.20", "4.0*3.0*2+0.4*3.0", "4.800", "4.0*0.4*3.0",
          "S4 袖壁の端 0.4×3.0 を足す。柱に接する端は拾わない"),
    ]),
    ("梁の下に壁 接続 1.08㎡（記録13）", [
        col06("BW-COL-1", 0, rule="S1 梁 0.28㎡・壁 0.46㎡ とも 1.0㎡ 以下"),
        col06("BW-COL-2", 6, rule="S1 梁 0.28㎡・壁 0.46㎡ とも 1.0㎡ 以下"),
        # 梁: 底 0.4×5.4=2.16＋側 0.7×5.4×2=7.56＝9.72、壁の接続 0.2×5.4=1.08 を引く
        M("BW-GIR", "GIR", "5.4", "0.4", "0.7", 3, 0, "2.65", "8.64", "0.4*5.4+0.7*5.4*2-0.2*5.4", "1.512", "0.4*0.7*5.4",
          "S1 梁の底×壁 1.08㎡ を引く"),
        M("BW-WAL", "WAL", "5.4", "0.2", "2.3", 3, 0, "1.15", "24.84", "5.4*2.3*2", "2.484", "5.4*0.2*2.3",
          "S4 両端とも柱に接する"),
    ]),
    ("小梁×大梁 接続 0.15㎡（引かない・記録13）", [
        M("SUB-GIR", "GIR", "6.0", "0.5", "0.8", 0, 0, "2.6", "13.40", "0.5*6.0+0.8*6.0*2+0.5*0.8*2", "2.400", "0.5*0.8*6.0",
          "S1 0.15㎡ は引かない。S4 両端とも空いているので足す"),
        M("SUB-BEM", "BEM", "0.3", "4.0", "0.5", 0, "2.25", "2.75", "5.35", "0.3*4.0+0.5*4.0*2+0.3*0.5", "0.600", "0.3*0.5*4.0",
          "S4 先端を足す。大梁に接する端は拾わない"),
    ]),
    ("1 か所の単位: 同じ柱の面に梁 0.72㎡ と壁 0.42㎡（合計 1.14㎡）", [
        M("ONE-COL", "COL", "2.0", "2.0", "3.0", 0, 0, "1.5", "24.00", "(2.0+2.0)*2*3.0", "12.000", "2.0*2.0*3.0",
          "S1 相手ごとに 1.0㎡ 以下なので合計せず引かない（判断）"),
        M("ONE-GIR", "GIR", "4.0", "0.8", "0.9", 3, 0, "2.55", "11.12", "0.8*4.0+0.9*4.0*2+0.8*0.9", "2.880", "0.8*0.9*4.0",
          "S1 梁の底×壁 0.8㎡ は引かない。S4 先端を足す"),
        M("ONE-WAL", "WAL", "4.0", "0.2", "2.1", 3, 0, "1.05", "17.22", "4.0*2.1*2+0.2*2.1", "1.680", "4.0*0.2*2.1",
          "S4 袖壁の端を足す"),
    ]),
    ("同幅の柱と梁 接続 0.42㎡（面積によらず引く）", [
        M("SW-COL-1", "COL", "0.6", "0.6", "3.0", 0, 0, "1.5", "6.78", "(0.6+0.6)*2*3.0-0.6*0.7", "1.080", "0.6*0.6*3.0",
          "S1 同幅は先側（柱）で引く"),
        M("SW-COL-2", "COL", "0.6", "0.6", "3.0", 6, 0, "1.5", "6.78", "(0.6+0.6)*2*3.0-0.6*0.7", "1.080", "0.6*0.6*3.0",
          "S1 同幅は先側（柱）で引く"),
        M("SW-GIR", "GIR", "5.4", "0.6", "0.7", 3, 0, "2.65", "10.80", "0.6*5.4+0.7*5.4*2", "2.268", "0.6*0.7*5.4",
          "S4 両端とも柱に接する"),
    ]),
    ("同幅の柱と梁 接続 2.00㎡", [
        M("SWL-COL", "COL", "2.0", "2.0", "3.0", 0, 0, "1.5", "22.00", "(2.0+2.0)*2*3.0-2.0*1.0", "12.000", "2.0*2.0*3.0",
          "S1 同幅は先側（柱）で引く"),
        M("SWL-GIR", "GIR", "4.0", "2.0", "1.0", 3, 0, "2.5", "18.00", "2.0*4.0+1.0*4.0*2+2.0*1.0", "8.000", "2.0*1.0*4.0",
          "S4 先端を足す"),
    ]),
    ("梁と床板 接続 0.60㎡（面積によらず引く）", [
        M("BS-GIR", "GIR", "4.0", "0.3", "0.7", 0, 0, "2.65", "6.62", "0.3*4.0+0.7*4.0*2+0.3*0.7*2-4.0*0.15", "0.840", "0.3*0.7*4.0",
          "S1 梁と床板は先側（梁）で引く。S4 両端は空いている"),
        M("BS-SLB", "SLB", "4.0", "3.0", "0.15", 0, "1.65", "2.925", "12.00", "4.0*3.0", "1.800", "4.0*3.0*0.15",
          "S3 底面だけ"),
    ]),
    ("梁と床板 接続 1.20㎡", [
        M("BSL-GIR", "GIR", "8.0", "0.3", "0.7", 0, 0, "2.65", "12.82", "0.3*8.0+0.7*8.0*2+0.3*0.7*2-8.0*0.15", "1.680", "0.3*0.7*8.0",
          "S1 梁と床板は先側（梁）で引く。S4 両端は空いている"),
        M("BSL-SLB", "SLB", "8.0", "3.0", "0.15", 0, "1.65", "2.925", "24.00", "8.0*3.0", "3.600", "8.0*3.0*0.15",
          "S3 底面だけ"),
    ]),
    ("四周を梁で受ける床（同幅の架構）", [
        *[M(f"FR-COL-{i}", "COL", "0.6", "0.6", "3.0", x, y, "1.5", "6.36", "(0.6+0.6)*2*3.0-0.6*0.7*2", "1.080", "0.6*0.6*3.0",
            "S1 同幅の梁 2 本を引く") for i, x, y in ((1, 0, 0), (2, 6, 0), (3, 0, 6), (4, 6, 6))],
        *[M(f"FR-GIR-{i}", "GIR", w, d, "0.7", x, y, "2.65", "9.99", "0.6*5.4+0.7*5.4*2-5.4*0.15", "2.268", "0.6*0.7*5.4",
            "S1 梁と床板は梁で引く") for i, w, d, x, y in
          ((1, "5.4", "0.6", 3, 0), (2, "5.4", "0.6", 3, 6), (3, "0.6", "5.4", 0, 3), (4, "0.6", "5.4", 6, 3))],
        M("FR-SLB", "SLB", "5.4", "5.4", "0.15", 3, 3, "2.925", "29.16", "5.4*5.4", "4.374", "5.4*5.4*0.15",
          "S3 底面だけ。外周の厚み 5.4×0.15×4=3.24 を足さない"),
    ]),
    ("四周を梁で受ける床（異幅。床の 4 隅が柱に 0.0225㎡ ずつ重なる。計画の +3.42㎡ の例）", [
        *[col06(f"FT-COL-{i}", x, y, "S1 梁 0.21㎡・床 0.0225㎡ とも 1.0㎡ 以下") for i, x, y in ((1, 0, 0), (2, 6, 0), (3, 0, 6), (4, 6, 6))],
        *[M(f"FT-GIR-{i}", "GIR", w, d, "0.7", x, y, "2.65", "8.37", "0.3*5.4+0.7*5.4*2-5.4*0.15", "1.134", "0.3*0.7*5.4",
            "S1 梁と床板は梁で引く") for i, w, d, x, y in
          ((1, "5.4", "0.3", 3, 0), (2, "5.4", "0.3", 3, 6), (3, "0.3", "5.4", 0, 3), (4, "0.3", "5.4", 6, 3))],
        M("FT-SLB", "SLB", "5.7", "5.7", "0.15", 3, 3, "2.925", "32.49", "5.7*5.7", "4.874", "5.7*5.7*0.15",
          "S3 底面だけ。外周 5.7×0.15×4=3.42 を足さない。隅 0.0225㎡ は 1.0㎡ 以下で引かない。V 体積は柱の分を引かない"),
    ]),
    ("床が梁芯まで重なる架構（記録13）", [
        *[col06(f"OV-COL-{i}", x, y, "S1 梁 0.28㎡・床 0.045㎡ とも 1.0㎡ 以下") for i, x, y in ((1, 0, 0), (2, 6, 0), (3, 0, 5), (4, 6, 5))],
        *[M(f"OV-GIRX-{i}", "GIR", "5.4", "0.4", "0.7", 3, y, "2.65", "8.91", "0.4*5.4+0.7*5.4*2-5.4*0.15", "1.512", "0.4*0.7*5.4",
            "S1 梁と床板は梁で引く") for i, y in ((1, 0), (2, 5))],
        *[M(f"OV-GIRY-{i}", "GIR", "0.4", "4.4", "0.7", x, "2.5", "2.65", "7.26", "0.4*4.4+0.7*4.4*2-4.4*0.15", "1.232", "0.4*0.7*4.4",
            "S1 梁と床板は梁で引く") for i, x in ((1, 0), (2, 6))],
        # 底面 6.0×5.0 から梁と重なる 5.4×0.2×2 と 4.4×0.2×2 を引く。柱の隅 0.3×0.3 は 1 か所 0.09㎡ で引かない
        M("OV-SLB", "SLB", "6.0", "5.0", "0.15", 3, "2.5", "2.925", "26.08", "6.0*5.0-5.4*0.2*2-4.4*0.2*2", "3.912",
          "(6.0*5.0-5.4*0.2*2-4.4*0.2*2)*0.15",
          "S1 梁の重なりは引く、柱の隅は 1.0㎡ 以下で引かない。S3 底面だけ。V 体積は梁の分だけ引き、柱の分を引かない"),
    ]),
    ("床板×柱 重なり 0.36㎡（引かない）", [
        M("SC036-SLB", "SLB", "5.0", "5.0", "0.15", 0, 0, "2.925", "25.00", "5.0*5.0", "3.750", "5.0*5.0*0.15",
          "S3 重なり 0.36㎡ は 1.0㎡ 以下で底面を減らさない。V 体積は柱の分を引かない"),
        col06("SC036-COL", 0, 0, "S1 柱の 1 面に床 0.6×0.15=0.09㎡"),
    ]),
    ("床板×柱 重なり 1.00㎡（境界。引かない）", [
        M("SC100-SLB", "SLB", "5.0", "5.0", "0.15", 0, 0, "2.925", "25.00", "5.0*5.0", "3.750", "5.0*5.0*0.15",
          "S3 ちょうど 1.00㎡ は引かない。V 体積は柱の分を引かない"),
        M("SC100-COL", "COL", "1.0", "1.0", "3.0", 0, 0, "1.5", "12.00", "(1.0+1.0)*2*3.0", "3.000", "1.0*1.0*3.0",
          "S1 柱の 1 面に床 1.0×0.15=0.15㎡"),
    ]),
    ("床板×柱 重なり 4.00㎡（床の底面から引く）", [
        M("SC400-SLB", "SLB", "8.0", "8.0", "0.15", 0, 0, "2.925", "60.00", "8.0*8.0-2.0*2.0", "9.600", "8.0*8.0*0.15",
          "S1 4.00㎡ は 1.0㎡ 超なので底面から引く。V 体積は柱の分を引かない"),
        M("SC400-COL", "COL", "2.0", "2.0", "3.0", 0, 0, "1.5", "24.00", "(2.0+2.0)*2*3.0", "12.000", "2.0*2.0*3.0",
          "S1 柱の 1 面に床 2.0×0.15=0.30㎡ は 1.0㎡ 以下"),
    ]),
    ("床板×柱 柱の 1 面の接続 1.20㎡（柱からも引く）", [
        M("SC120-SLB", "SLB", "8.0", "8.0", "0.6", 0, 0, "2.7", "60.00", "8.0*8.0-2.0*2.0", "38.400", "8.0*8.0*0.6",
          "S1 4.00㎡ を底面から引く。V 体積は柱の分を引かない"),
        M("SC120-COL", "COL", "2.0", "2.0", "3.0", 0, 0, "1.5", "19.20", "(2.0+2.0)*2*3.0-2.0*0.6*4", "12.000", "2.0*2.0*3.0",
          "S1 柱の各面で床の接続 2.0×0.6=1.20㎡ は 1.0㎡ 超なので 4 面とも引く"),
    ]),
    ("壁と壁の T 字 接続 0.60㎡（引かない）", [
        M("T060-WALA", "WAL", "6.0", "0.2", "3.0", 0, 0, "1.5", "37.20", "6.0*3.0*2+0.2*3.0*2", "3.600", "6.0*0.2*3.0",
          "S1 0.60㎡ は引かない。S4 両端を足す"),
        M("T060-WALB", "WAL", "0.2", "4.0", "3.0", 0, "2.1", "1.5", "24.60", "4.0*3.0*2+0.2*3.0", "2.400", "4.0*0.2*3.0",
          "S4 空いている端を足す。壁に接する端は拾わない"),
    ]),
    ("壁と壁の T 字 接続 1.20㎡（引く）", [
        M("T120-WALA", "WAL", "6.0", "0.2", "3.0", 0, 0, "1.5", "36.00", "6.0*3.0*2+0.2*3.0*2-0.4*3.0", "3.600", "6.0*0.2*3.0",
          "S1 1.20㎡ を引く（同じ種類でも順序に関係なく判定）。S4 両端を足す"),
        M("T120-WALB", "WAL", "0.4", "4.0", "3.0", 0, "2.1", "1.5", "25.20", "4.0*3.0*2+0.4*3.0", "4.800", "4.0*0.4*3.0",
          "S4 空いている端を足す"),
    ]),
    ("片持梁の先", [
        col06("CANT-COL", 0),
        M("CANT-GIR", "GIR", "3.0", "0.3", "0.7", "1.8", 0, "2.65", "5.31", "0.3*3.0+0.7*3.0*2+0.3*0.7", "0.630", "0.3*0.7*3.0",
          "S4 先端 0.3×0.7 を足す。柱に接する端は拾わない"),
    ]),
    ("袖壁の端", [
        col06("SODE-COL", 0),
        M("SODE-WAL", "WAL", "2.0", "0.2", "3.0", "1.3", 0, "1.5", "12.60", "2.0*3.0*2+0.2*3.0", "1.200", "2.0*0.2*3.0",
          "S4 端 0.2×3.0 を足す"),
    ]),
    ("梁の端の一部だけ接する", [
        col06("PB-COL-A", "-0.3", 0, "S1 梁 0.4×0.8=0.32㎡ は 1.0㎡ 以下・異幅"),
        # 梁の右端 0.4×0.8=0.32 のうち 細い柱に接する 0.2×0.8=0.16 を除いた 0.16 だけ足す
        M("PB-GIR", "GIR", "4.0", "0.4", "0.8", 2, 0, "2.6", "8.16", "0.4*4.0+0.8*4.0*2+(0.4*0.8-0.2*0.8)", "1.280", "0.4*0.8*4.0",
          "S4 端の接していない部分だけ足す"),
        M("PB-COL-B", "COL", "0.6", "0.2", "3.0", "4.3", 0, "1.5", "4.80", "(0.6+0.2)*2*3.0", "0.360", "0.6*0.2*3.0",
          "S1 梁 0.16㎡ は 1.0㎡ 以下"),
    ]),
    ("壁の端の一部だけ接する", [
        col06("PW-COL", "-0.3", 0, "S1 壁 0.6㎡ は 1.0㎡ 以下"),
        # 壁の右端 0.2×3.0=0.60 のうち 梁に接する 0.2×0.7=0.14 を除いた 0.46 だけ足す
        M("PW-WAL", "WAL", "3.0", "0.2", "3.0", "1.5", 0, "1.5", "18.46", "3.0*3.0*2+(0.2*3.0-0.2*0.7)", "1.800", "3.0*0.2*3.0",
          "S4 端の接していない部分だけ足す"),
        M("PW-GIR", "GIR", "0.4", "4.0", "0.7", "3.2", 0, "2.65", "7.76", "0.4*4.0+0.7*4.0*2+0.4*0.7*2", "1.120", "0.4*0.7*4.0",
          "S1 壁 0.14㎡ は引かない。S4 両端を足す"),
    ]),
    *[
        (f"壁の開口 {label}（0.5㎡ の規則は変えない）", [
            col06(f"{key}-COL-1", "-2.8", 0, "S1 壁 0.6㎡ は 1.0㎡ 以下"),
            col06(f"{key}-COL-2", "2.8", 0, "S1 壁 0.6㎡ は 1.0㎡ 以下"),
            M(f"{key}-WAL", "WAL", "5.0", "0.2", "3.0", 0, 0, "1.5", area, area_f, vol, vol_f, "S8。両端は柱に接する",
              openings=[{"type": "WINDOW", "name": f"{key}-O", "width": width, "height": height, "offset_x": 2.0, "offset_z": 1.0}]),
        ])
        for label, key, width, height, area, area_f, vol, vol_f in (
            ("0.50㎡", "OP050", 1.0, 0.5, "30.00", "5.0*3.0*2", "3.000", "5.0*0.2*3.0"),
            ("0.51㎡", "OP051", 1.0, 0.51, "28.98", "5.0*3.0*2-1.0*0.51*2", "2.898", "5.0*0.2*3.0-1.0*0.51*0.2"),
            ("0.49㎡", "OP049", 0.7, 0.7, "30.00", "5.0*3.0*2", "3.000", "5.0*0.2*3.0"),
        )
    ],
    ("床の開口（0.5㎡ の規則は変えない）", [
        M("OPS100-SLB", "SLB", "5.0", "4.0", "0.15", 0, 0, "2.925", "19.00", "5.0*4.0-1.0*1.0", "2.850", "(5.0*4.0-1.0*1.0)*0.15",
          "S8・S3", openings=[{"type": "OTHER", "name": "OPS100-O", "width": 1.0, "height": 1.0, "offset_x": 2.0, "offset_z": 1.5}]),
        M("OPS036-SLB", "SLB", "5.0", "4.0", "0.15", 0, 20, "2.925", "20.00", "5.0*4.0", "3.000", "5.0*4.0*0.15",
          "S8・S3", openings=[{"type": "OTHER", "name": "OPS036-O", "width": 0.6, "height": 0.6, "offset_x": 2.0, "offset_z": 1.5}]),
    ]),
    ("階段 蹴上 0.175・踏面 0.30・10 段", [stair("ST-BASE")]),
    ("階段 側板のせい 150mm と踊り場 1.2×1.5 も入力", [
        # 底 4.1677＋蹴上 2.10＋踏面 3.60＋側板 3.4731×0.15×2=1.0419＋踊り場 1.80＝12.7097
        M("ST-FULL", "STR", "1.2", "3.0", "1.75", 0, 0, "0.875", "12.71",
          f"{STAIR_AREA_F}+sqrt(3.0*3.0+1.75*1.75)*0.15*2+1.2*1.5", "3.150", STAIR_VOL_F,
          "S7 側板と踊り場は入力がある時だけ足す。V 体積は現行式",
          properties={**STAIR_BASE, "side_depth": 150, "landing_width": 1.2, "landing_depth": 1.5}),
    ]),
    ("階段×壁（壁から引かない）", [
        stair("SW-STR"),
        # 壁に接する階段 3.0×1.75=5.25㎡ は 1.0㎡ 超だが条文の例外で引かない
        M("SW-WAL", "WAL", "0.2", "5.0", "3.0", "-0.7", 0, "1.5", "31.20", "5.0*3.0*2+0.2*3.0*2", "3.000", "5.0*0.2*3.0",
          "S2 階段スラブによる壁の型枠の欠除はない。S4 両端を足す"),
    ]),
    ("基礎梁の底面 既定（足さない）", [
        M("FGD-FND-1", "FND", "2.0", "2.0", "0.8", -3, 0, "0.4", "6.40", "(2.0+2.0)*2*0.8", "3.200", "2.0*2.0*0.8",
          "S1 基礎梁 0.32㎡ は 1.0㎡ 以下"),
        M("FGD-FND-2", "FND", "2.0", "2.0", "0.8", 3, 0, "0.4", "6.40", "(2.0+2.0)*2*0.8", "3.200", "2.0*2.0*0.8",
          "S1 基礎梁 0.32㎡ は 1.0㎡ 以下"),
        M("FGD-FGB", "FGB", "4.0", "0.4", "0.8", 0, 0, "0.4", "6.40", "0.8*4.0*2", "1.280", "0.4*0.8*4.0",
          "S6 既定は側面だけ。両端は基礎に接する"),
    ]),
    ("基礎梁の底面 指定（足す）", [
        M("FGI-FND-1", "FND", "2.0", "2.0", "0.8", -3, 0, "0.4", "6.40", "(2.0+2.0)*2*0.8", "3.200", "2.0*2.0*0.8",
          "S1 基礎梁 0.32㎡ は 1.0㎡ 以下"),
        M("FGI-FND-2", "FND", "2.0", "2.0", "0.8", 3, 0, "0.4", "6.40", "(2.0+2.0)*2*0.8", "3.200", "2.0*2.0*0.8",
          "S1 基礎梁 0.32㎡ は 1.0㎡ 以下"),
        M("FGI-FGB", "FGB", "4.0", "0.4", "0.8", 0, 0, "0.4", "8.00", "0.8*4.0*2+0.4*4.0", "1.280", "0.4*0.8*4.0",
          "S6 指定した部材だけ底面を足す", policy="include"),
    ]),
    ("基礎梁の端が空いている（S4 を基礎梁へ適用する判断）", [
        M("FGF-FGB", "FGB", "5.0", "0.5", "0.9", 0, 0, "0.45", "9.90", "0.9*5.0*2+0.5*0.9*2", "2.250", "0.5*0.9*5.0",
          "S6 底面なし。S4 両端を足す（判断）"),
    ]),
    # ---- 反証（2026-11-06）で見つかった形を足した ----
    ("階段の脇の柱（階段は箱でしか形を持たないので接続の相手にしない）", [
        M("AE-STR", "STR", "1.2", "3.0", "1.75", 0, 0, "0.875", "9.87", STAIR_AREA_F, "3.150", STAIR_VOL_F,
          "S7 階段の基本", properties=STAIR_BASE),
        M("AE-COL", "COL", "1.0", "1.0", "3.0", "-1.1", 0, "1.5", "12.00", "(1.0+1.0)*2*3.0", "3.000", "1.0*1.0*3.0",
          "S2 判断: 箱の 1.0×1.75 を引かない"),
    ]),
    ("階段の上端の梁", [
        M("AF-STR", "STR", "1.6", "3.0", "1.75", 0, 0, "0.875", "13.16",
          "1.6*sqrt(3.0*3.0+1.75*1.75)+0.175*1.6*10+0.30*1.6*10", "4.200", "1.6*3.0*1.75/2",
          "S7 階段の基本", properties=STAIR_BASE),
        M("AF-GIR", "GIR", "4.0", "0.3", "0.7", 0, "1.65", "1.4", "7.22", "4.0*0.3+4.0*0.7*2+0.3*0.7*2", "0.840", "4.0*0.3*0.7",
          "S2 判断: 箱の接触を引かない。両端は空いている"),
    ]),
    ("階段が上の床板に届く", [
        M("AG-STR", "STR", "1.2", "3.0", "2.85", 0, 0, "1.425", "12.03",
          "1.2*sqrt(3.0*3.0+2.85*2.85)+0.178*1.2*16+0.19*1.2*16", "5.130", "1.2*3.0*2.85/2",
          "S7 階段の基本", properties={"step_count": 16, "riser": 178, "tread": 190}),
        M("AG-SLB", "SLB", "8.0", "8.0", "0.15", 0, 0, "2.925", "64.00", "8.0*8.0", "9.600", "8.0*8.0*0.15",
          "S2 判断: 階段の箱の平面 3.6 を底面から引かない"),
    ]),
    ("基礎梁と底盤 接続 0.90㎡（面積によらず基礎梁で引く。通則(2)2)）", [
        M("V-FGB", "FGB", "3.0", "0.4", "0.8", 0, 0, "0.4", "4.54", "3.0*0.8*2-3.0*0.3+0.4*0.8*2", "0.960", "3.0*0.4*0.8",
          "S1 基礎梁等と底盤。S6 底面なし。S4 両端は空き"),
        M("V-SLB", "SLB", "3.0", "4.0", "0.3", 0, "2.2", "0.65", "12.00", "3.0*4.0", "3.600", "3.0*4.0*0.3", "S3 底面だけ"),
    ]),
    ("基礎梁と底盤 接続 1.50㎡", [
        M("W-FGB", "FGB", "5.0", "0.4", "0.8", 0, 0, "0.4", "7.14", "5.0*0.8*2-5.0*0.3+0.4*0.8*2", "1.600", "5.0*0.4*0.8",
          "S1 基礎梁等と底盤。S6 底面なし。S4 両端は空き"),
        M("W-SLB", "SLB", "5.0", "4.0", "0.3", 0, "2.2", "0.65", "20.00", "5.0*4.0", "6.000", "5.0*4.0*0.3", "S3 底面だけ"),
    ]),
    # ---- AI の代役検証（2026-11-07）で見つかった形を足した。順序は基準の区分どおり ----
    ("基礎と基礎梁の重なり 接続 0.32㎡", [
        M("OF1-FND", "FND", "2.0", "2.0", "0.8", 0, 0, "0.4", "6.40", "(2.0+2.0)*2*0.8", "3.200", "2.0*2.0*0.8",
          "S1 基礎梁 0.4×0.8=0.32㎡ は 1.0㎡ 以下"),
        M("OF1-FGB", "FGB", "4.0", "0.4", "0.8", 2, 0, "0.4", "5.12", "3.0*0.8*2+0.4*0.8", "0.960", "0.4*0.8*3.0",
          "V 基礎がさきの部分。基礎の中の 1.0m は内法で測らない。S4 先端を足す"),
    ]),
    ("基礎と基礎梁の重なり 接続 1.20㎡", [
        M("OF2-FND", "FND", "2.0", "2.0", "0.8", 0, 0, "0.4", "5.20", "(2.0+2.0)*2*0.8-1.5*0.8", "3.200", "2.0*2.0*0.8",
          "S1 基礎梁 1.5×0.8=1.20㎡ は 1.0㎡ 超なので基礎から引く"),
        M("OF2-FGB", "FGB", "4.0", "1.5", "0.8", 2, 0, "0.4", "6.00", "3.0*0.8*2+1.5*0.8", "3.600", "1.5*0.8*3.0",
          "V 基礎の中の 1.0m は内法で測らない。S4 先端を足す"),
    ]),
    ("基礎梁どうしの十字（東西が先）", [
        M("XF-FGBX", "FGB", "6.0", "0.4", "0.8", 0, 0, "0.4", "10.24", "6.0*0.8*2+0.4*0.8*2", "1.920", "0.4*0.8*6.0",
          "V 東西の梁が先。S1 南北の梁 0.32㎡ は 1.0㎡ 以下。S4 両端を足す"),
        M("XF-FGBY", "FGB", "0.4", "6.0", "0.8", 0, 0, "0.4", "9.60", "5.6*0.8*2+0.4*0.8*2", "1.792", "0.4*0.8*5.6",
          "V 南北の梁はあとの部分で、交差の 0.4m を内法で引く。S4 両端を足す"),
    ]),
    ("大梁と小梁のT字（小梁を大梁の芯まで入力）", [
        M("TB-GIR", "GIR", "6.0", "0.4", "0.8", 0, 0, "2.6", "12.64", "6.0*0.8*2+0.4*6.0+0.4*0.8*2", "1.920", "0.4*0.8*6.0",
          "S1 小梁 0.15㎡ は 1.0㎡ 以下。S4 両端を足す"),
        M("TB-BEM", "BEM", "0.3", "4.0", "0.5", 0, 2, "2.75", "5.09", "3.8*0.5*2+0.3*3.8+0.3*0.5", "0.570", "0.3*0.5*3.8",
          "V 大梁がさきの部分で、芯までの 0.2m を内法で引く。S4 先端を足す"),
    ]),
    ("床が梁の面を越えて入力された 接続 0.45㎡（面積によらず引く）", [
        M("OB-GIR", "GIR", "3.0", "0.4", "0.7", 0, 0, "2.65", "5.51", "3.0*0.7*2-3.0*0.15+0.4*3.0+0.4*0.7*2", "0.840", "0.4*0.7*3.0",
          "S1 梁と床板は梁で引く。床が梁の中へ入っていても同じ。S4 両端を足す"),
        M("OB-SLB", "SLB", "3.0", "3.0", "0.15", 0, "1.5", "2.925", "8.40", "3.0*3.0-3.0*0.2", "1.260", "(3.0*3.0-3.0*0.2)*0.15",
          "S3 梁と重なる 0.60㎡ は底面にならない"),
    ]),
    ("基礎梁と土間 土間が基礎梁の中へ入っている（底面を拾わない）", [
        M("OG-FGB", "FGB", "3.0", "0.4", "0.8", 0, 0, "0.4", "4.99", "3.0*0.8*2-3.0*0.15+0.4*0.8*2", "0.960", "0.4*0.8*3.0",
          "S1 基礎梁等と底盤は基礎梁で引く。S4 両端を足す"),
        M("OG-SLB", "SLB", "3.0", "3.0", "0.15", 0, "1.5", "0.45", "0.00", "0", "1.260", "(3.0*3.0-3.0*0.2)*0.15",
          "(1)4)② 底盤は傾斜部分だけ。底面を拾わない設定", policy="exclude"),
    ]),
    ("基礎梁の端に同じ高さの柱（基礎梁がさき）", [
        M("FC-FGB", "FGB", "4.0", "0.6", "0.8", 2, 0, "0.4", "6.88", "4.0*0.8*2+0.6*0.8", "1.920", "0.6*0.8*4.0",
          "V 基礎梁がさきの部分。S4 柱に接する端は拾わず、先端を足す"),
        M("FC-COL", "COL", "0.6", "0.6", "0.8", 0, 0, "0.4", "0.96", "0.6*0.8+0.3*0.8*2", "0.144", "0.6*0.8*0.3",
          "V 柱はあとの部分で、基礎梁の中の面は無い。残るのは西の面と、基礎梁の外の北南 0.3m 分"),
    ]),
    ("同幅の柱と梁で、梁を柱芯まで入力した", [
        M("CUTW-COL", "COL", "0.6", "0.6", "3.0", 0, 0, "1.5", "6.78", "(0.6+0.6)*2*3.0-0.6*0.7", "1.080", "0.6*0.6*3.0",
          "S1 同幅は面積によらず先側（柱）で引く"),
        M("CUTW-GIR", "GIR", "6.0", "0.6", "0.7", 3, 0, "2.65", "11.82", "5.7*0.6+5.7*0.7*2+0.6*0.7", "2.394", "5.7*0.6*0.7",
          "S4 柱の側は接するので拾わず、先の端は空き。長さは柱で切られて 5.7"),
    ]),
    ("接続 1.005㎡ の丸めの境界（2 進の誤差で判定が割れないこと）", [
        M("R1005-COL-1", "COL", "2.0", "2.0", "3.0", 0, 0, "1.5", "23.00", "(2.0+2.0)*2*3.0-0.67*1.5", "12.000", "2.0*2.0*3.0",
          "S1 1.005 は 2 桁で 1.01。22.995 は 23.00"),
        M("R1005-GIR-1", "GIR", "4.0", "0.67", "1.5", 3, 0, "2.25", "15.69", "4.0*0.67+4.0*1.5*2+0.67*1.5", "4.020", "4.0*0.67*1.5",
          "S4 先の端は空き。15.685 は 15.69"),
        M("R1005-COL-2", "COL", "2.0", "2.0", "3.0", 30, 7, "1.5", "23.00", "(2.0+2.0)*2*3.0-0.67*1.5", "12.000", "2.0*2.0*3.0",
          "S1 位置を変えても同じ"),
        M("R1005-GIR-2", "GIR", "4.0", "0.67", "1.5", 33, 7, "2.25", "15.69", "4.0*0.67+4.0*1.5*2+0.67*1.5", "4.020", "4.0*0.67*1.5",
          "S4 位置を変えても同じ"),
        M("R1005-COL-3", "COL", "2.0", "2.0", "3.0", 61, 13, "1.5", "23.00", "(2.0+2.0)*2*3.0-0.67*1.5", "12.000", "2.0*2.0*3.0",
          "S1 位置を変えても同じ"),
        M("R1005-GIR-3", "GIR", "4.0", "0.67", "1.5", 64, 13, "2.25", "15.69", "4.0*0.67+4.0*1.5*2+0.67*1.5", "4.020", "4.0*0.67*1.5",
          "S4 位置を変えても同じ"),
    ]),
]


def settings_group(suffix):
    """案件の設定に小口の値が残っていても数量が変わらない例（S5）"""
    return [
        col06(f"SET-COL-{suffix}", 0),
        M(f"SET-GIR-{suffix}", "GIR", "3.0", "0.3", "0.7", "1.8", 0, "2.65", "5.31", "0.3*3.0+0.7*3.0*2+0.3*0.7", "0.630", "0.3*0.7*3.0",
          "S5・S4 先端を足す"),
        M(f"SET-SLB-{suffix}", "SLB", "4.0", "3.0", "0.15", 20, 0, "2.925", "12.00", "4.0*3.0", "1.800", "4.0*3.0*0.15",
          "S5・S3 底面だけ"),
        M(f"SET-WAL-{suffix}", "WAL", "3.0", "0.2", "3.0", 40, 0, "1.5", "19.20", "3.0*3.0*2+0.2*3.0*2", "1.800", "3.0*0.2*3.0",
          "S5・S4 両端を足す"),
    ]


def self_check():
    """定数と式が食い違っていたら製品に触る前に止める"""
    problems = []
    every = [m for _, members in GROUPS for m in members] + settings_group("X")
    keys = [m["key"] for m in every]
    if len(keys) != len(set(keys)):
        problems.append("部材のキーが重複しています")
    for m in every:
        if m["expected_area"] is not None and round_area(evaluate(m["area_formula"])) != m["expected_area"]:
            problems.append(f"{m['key']} 面積 {m['expected_area']} 式 {m['area_formula']} = {evaluate(m['area_formula'])}")
        if m["expected_volume"] is not None and round_volume(evaluate(m["volume_formula"])) != m["expected_volume"]:
            problems.append(f"{m['key']} 体積 {m['expected_volume']} 式 {m['volume_formula']} = {evaluate(m['volume_formula'])}")
    return problems


# ------------------------------------------------------------
# HTTP（quantity_oracle.py から写した部品）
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


def create_members(api, floor_id, members, origin=(Decimal(0), Decimal(0))):
    """部材を作る。作れない時は例外にせず記録し、その部材を不一致として扱う"""
    created = {}
    errors = {}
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
            # 輪郭は案件の原点へ平行移動して送る（WKT の座標は x y の組）
            pairs = re.findall(r"(-?[0-9.]+) (-?[0-9.]+)", member["geometry"])
            moved = ",".join(f"{Decimal(a) + origin[0]} {Decimal(b) + origin[1]}" for a, b in pairs)
            body["geometry"] = f"POLYGON(({moved}))"
        code, payload = api.request("POST", f"/api/floors/{floor_id}/members", body)
        if code not in (200, 201):
            errors[member["key"]] = f"作成が {code}: {str(payload)[:200]}"
            continue
        created[member["key"]] = payload["id"]
        for opening in member["openings"]:
            api.must("POST", f"/api/members/{payload['id']}/openings", opening)
    return created, errors


def recalculate(api, project_id):
    accepted = api.must("POST", f"/api/projects/{project_id}/calculation/recalc", ok=(202,))
    task_id = accepted["task_id"]
    deadline = time.time() + TASK_TIMEOUT_SECONDS
    while time.time() < deadline:
        time.sleep(2)
        task = api.must("GET", f"/api/spatial-calc/tasks/{task_id}")
        if task["status"] in ("COMPLETED", "FAILED"):
            if task["status"] != "COMPLETED":
                raise RuntimeError(f"再計算が完了しませんでした: {task.get('status')} {task.get('error')}")
            return task
    raise RuntimeError("再計算が時間内に終わりませんでした")


def as_decimal(value):
    """製品の数値を丸めずに Decimal へ。無い・数でない場合は None（0 に置き換えない）"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return Decimal(repr(value))


def member_diagnostics(api, project_id):
    """不一致の原因を読むための補助情報。期待値にも判定にも使わない"""
    detail = api.must("GET", f"/api/projects/{project_id}")
    return {
        m["name"]: {"formwork_area_a": m.get("formwork_area"), "formwork_area_b": m.get("formwork_area_sfcgal"),
                    "needs_review": m.get("needs_review"), "review_reason": m.get("review_reason")}
        for floor in detail.get("floors", []) for m in floor.get("members", [])
    }


def compare(report, diagnostics, members, group, create_errors):
    by_name = {}
    for row in report.get("details") or []:
        by_name.setdefault(row.get("name"), []).append(row)
    rows = []
    for member in members:
        found = by_name.get(member["key"], [])
        row = found[0] if len(found) == 1 else {}
        actual_area = as_decimal(row.get("formwork_area"))
        actual_volume = as_decimal(row.get("concrete_volume"))
        status_ok = row.get("calculation_status") == member["expected_status"]
        if member["expected_status"] == "calculated":
            area_ok = status_ok and actual_area is not None and actual_area == member["expected_area"]
            volume_ok = status_ok and actual_volume is not None and actual_volume == member["expected_volume"]
        else:
            area_ok = volume_ok = status_ok  # 計算対象外は状態で判定する。数を 0 や確定値として読まない
        rows.append({
            "group": group, "key": member["key"], "type": member["type"],
            "expected_status": member["expected_status"], "calculation_status": row.get("calculation_status"),
            "expected_area": str(member["expected_area"]) if member["expected_area"] is not None else None,
            "product_area": row.get("formwork_area"),
            "area_difference": (str(actual_area - member["expected_area"])
                                if actual_area is not None and member["expected_area"] is not None else None),
            "expected_volume": str(member["expected_volume"]) if member["expected_volume"] is not None else None,
            "product_volume": row.get("concrete_volume"),
            "area_source": row.get("area_source"),
            "match": bool(area_ok and volume_ok), "area_match": bool(area_ok), "volume_match": bool(volume_ok),
            "missing_fields": row.get("missing_fields"), "calculation_errors": row.get("calculation_errors"),
            "rows_found": len(found), "create_error": create_errors.get(member["key"]),
            "area_formula": member["area_formula"], "volume_formula": member["volume_formula"],
            "rule": member["rule"], "diagnostic": diagnostics.get(member["key"]),
        })
    return rows


def scope_of(api, project_id):
    return api.must("GET", f"/api/projects/{project_id}/calculation-scope")


def approve(api, project_id):
    """承認の要求。案件が確認を求める場合は合成の確認理由を付ける"""
    scope = scope_of(api, project_id)
    body = {"safety_factor": 1.0, "scope_fingerprint": scope["fingerprint"]}
    if scope["summary"].get("requires_scope_review"):
        body["scope_review"] = {"fingerprint": scope["fingerprint"], "reason": "独立照合の合成案件"}
    return api.request("POST", f"/api/projects/{project_id}/approve", body)


def new_project(api, name):
    project = api.must("POST", "/api/projects", {"name": name})
    return project["id"], project["floors"][0]["id"]


def check(name, ok, detail, rule):
    return {"check": name, "match": bool(ok), "detail": detail, "rule": rule}


def run_main_project(api, suffix):
    project_id, floor_id = new_project(api, f"基準照合-主-{suffix}")
    create_errors = {}
    # 同じ案件の中で原点を 100m 以上離す。設定は未設定のまま（計画の「未設定」案件の例）
    for index, (_, members) in enumerate(GROUPS):
        origin = (Decimal((index % 6 + 1) * 100), Decimal((index // 6 + 1) * 100))
        _, errors = create_members(api, floor_id, members, origin)
        create_errors.update(errors)
    time.sleep(BACKGROUND_SETTLE_SECONDS)
    recalculate(api, project_id)
    report = api.must("GET", f"/api/projects/{project_id}/calculation")
    diagnostics = member_diagnostics(api, project_id)
    rows = []
    for group, members in GROUPS:
        rows.extend(compare(report, diagnostics, members, group, create_errors))
    # 階段の側板・踊り場が未入力の部材には要確認の印が要る（計画 #7）。どの経路で出すかは問わない
    scope = scope_of(api, project_id)
    base = next((r for r in report.get("details") or [] if r.get("name") == "ST-BASE"), {})
    in_scope = [i for i in scope.get("issues", []) if i.get("member_name") == "ST-BASE"]
    marked = bool(diagnostics.get("ST-BASE", {}).get("needs_review") or base.get("quantity_notes")
                  or base.get("calculation_errors") or in_scope)
    checks = [check("階段 側板・踊り場が未入力で要確認の印", marked,
                    {"needs_review": diagnostics.get("ST-BASE", {}).get("needs_review"),
                     "quantity_notes": base.get("quantity_notes"), "calculation_errors": base.get("calculation_errors"),
                     "scope_issues": [i.get("code") for i in in_scope]}, "S7")]
    return project_id, rows, checks, report.get("completion")


def run_settings_project(api, suffix, policy):
    """保存済みの小口の設定を読まないこと（S5）"""
    tag = {"include": "INC", "exclude": "EXC"}[policy]
    project_id, floor_id = new_project(api, f"基準照合-設定{policy}-{suffix}")
    # 設定を受け付けなくなっていても、この照合の結論（数量が変わらない）には影響しない
    code, _ = api.request("PUT", f"/api/projects/{project_id}", {"settings": {"edge_face_policy": policy}})
    members = settings_group(tag)
    _, errors = create_members(api, floor_id, members)
    time.sleep(BACKGROUND_SETTLE_SECONDS)
    recalculate(api, project_id)
    report = api.must("GET", f"/api/projects/{project_id}/calculation")
    return project_id, compare(report, member_diagnostics(api, project_id), members,
                               f"設定 {policy} が残っていても同じ数量（PUT は {code}）", errors)


def run_stair_missing(api, suffix):
    """段数・蹴上・踏面が未入力: 計算対象外、承認 422、ロック不可（S7、L）"""
    rows, checks = [], []
    for label, key, removed in (("段数", "STM-STEP", "step_count"), ("蹴上", "STM-RISER", "riser"), ("踏面", "STM-TREAD", "tread")):
        project_id, floor_id = new_project(api, f"基準照合-階段{label}未入力-{suffix}")
        props = {k: v for k, v in STAIR_BASE.items() if k != removed}
        member = M(key, "STR", "1.2", "3.0", "1.75", 0, 0, "0.875", None, None, None, None,
                   f"S7 {label}が未入力なら計算対象外", properties=props, status="excluded")
        _, errors = create_members(api, floor_id, [member])
        time.sleep(BACKGROUND_SETTLE_SECONDS)
        recalculate(api, project_id)
        report = api.must("GET", f"/api/projects/{project_id}/calculation")
        rows.extend(compare(report, member_diagnostics(api, project_id), [member], f"階段で{label}が未入力", errors))
        checks.append(check(f"階段で{label}が未入力の時 完了扱いにしない",
                            (report.get("completion") or {}).get("status") == "partial", report.get("completion"), "S7"))
        code, payload = approve(api, project_id)
        # 「入力変更後の数量が未計算」の 422 は別の理由なので、ここでは合格にしない
        checks.append(check(f"階段で{label}が未入力の時 承認は 422", code == 422 and "入力変更後" not in str(payload),
                            {"status": code, "body": str(payload)[:300]}, "S7"))

    # ロックの確認は別の案件で行う（ロックの保存が要再計算を立て、上の承認の判定を別の理由で止めるため）
    project_id, floor_id = new_project(api, f"基準照合-階段未入力ロック-{suffix}")
    member = M("STM-LOCK", "STR", "1.2", "3.0", "1.75", 0, 0, "0.875", None, None, None, None,
               "L 計算できていない部材はロックできない", properties={"riser": 175, "tread": 300}, status="excluded")
    created, _ = create_members(api, floor_id, [member])
    time.sleep(BACKGROUND_SETTLE_SECONDS)
    recalculate(api, project_id)
    lock_code, lock_body = api.request("PATCH", f"/api/members/{created['STM-LOCK']}",
                                       {"changes": {"is_locked": True}, "expected": {"is_locked": False}})
    checks.append(check("階段で段数が未入力の時 ロックできない", 400 <= lock_code < 500,
                        {"status": lock_code, "body": str(lock_body)[:200]}, "L 計算できていない部材"))
    return rows, checks


def run_stair_control(api, suffix):
    """対照: 必要な入力がある階段は承認できる。上の 422 が別の理由ではないことの確認"""
    rows, checks = [], []
    for label, key, props in (
            ("全入力", "STC-FULL", {**STAIR_BASE, "side_depth": 150, "landing_width": 1.2, "landing_depth": 1.5}),
            ("側板・踊り場が未入力", "STC-BASE", STAIR_BASE)):
        project_id, floor_id = new_project(api, f"基準照合-階段対照{label}-{suffix}")
        member = stair(key, properties=props)
        if key == "STC-FULL":
            member = M(key, "STR", "1.2", "3.0", "1.75", 0, 0, "0.875", "12.71",
                       f"{STAIR_AREA_F}+sqrt(3.0*3.0+1.75*1.75)*0.15*2+1.2*1.5", "3.150", STAIR_VOL_F,
                       "S7 全入力", properties=props)
        _, errors = create_members(api, floor_id, [member])
        time.sleep(BACKGROUND_SETTLE_SECONDS)
        recalculate(api, project_id)
        report = api.must("GET", f"/api/projects/{project_id}/calculation")
        rows.extend(compare(report, member_diagnostics(api, project_id), [member], f"階段の対照 {label}", errors))
        code, payload = approve(api, project_id)
        checks.append(check(f"階段 {label} は承認できる", 200 <= code < 300,
                            {"status": code, "body": str(payload)[:300]}, "S7 止まるのは段数・蹴上・踏面の不足だけ"))
    return rows, checks


def run_lock(api, suffix):
    """記録14: 高さ 3.0→4.0 の直後にロックできず、再計算で 9.60 になる（L）"""
    rows, checks = [], []
    project_id, floor_id = new_project(api, f"基準照合-ロック-{suffix}")
    expected_after = [
        M("LOCK-PUT", "COL", "0.6", "0.6", "4.0", 0, 0, "2.0", "9.60", "(0.6+0.6)*2*4.0", "1.440", "0.6*0.6*4.0", "L 新しい寸法の数量"),
        M("LOCK-PATCH", "COL", "0.6", "0.6", "4.0", 20, 0, "2.0", "9.60", "(0.6+0.6)*2*4.0", "1.440", "0.6*0.6*4.0", "L 新しい寸法の数量"),
    ]
    created, _ = create_members(api, floor_id, [col06("LOCK-PUT", 0), col06("LOCK-PATCH", 20)])
    time.sleep(BACKGROUND_SETTLE_SECONDS)
    recalculate(api, project_id)

    keys = ("type", "name", "width", "height", "depth", "pos_x", "pos_y", "pos_z",
            "offset_x", "offset_y", "offset_z", "geometry")
    put_id, patch_id = created["LOCK-PUT"], created["LOCK-PATCH"]
    current = api.must("GET", f"/api/members/{put_id}")
    api.must("PUT", f"/api/members/{put_id}", {**{k: current[k] for k in keys}, "height": 4.0, "pos_z": 2.0})
    api.must("PATCH", f"/api/members/{patch_id}",
             {"changes": {"height": 4.0, "pos_z": 2.0}, "expected": {"height": 3.0, "pos_z": 1.5}})
    time.sleep(BACKGROUND_SETTLE_SECONDS)

    current = api.must("GET", f"/api/members/{put_id}")
    put_code, put_body = api.request("PUT", f"/api/members/{put_id}", {**{k: current[k] for k in keys}, "is_locked": True})
    checks.append(check("要再計算の間は PUT でロックできない", 400 <= put_code < 500,
                        {"status": put_code, "body": str(put_body)[:200]}, "L"))
    patch_code, patch_body = api.request("PATCH", f"/api/members/{patch_id}",
                                         {"changes": {"is_locked": True}, "expected": {"is_locked": False}})
    checks.append(check("要再計算の間は PATCH でロックできない", 400 <= patch_code < 500,
                        {"status": patch_code, "body": str(patch_body)[:200]}, "L"))

    recalculate(api, project_id)
    report = api.must("GET", f"/api/projects/{project_id}/calculation")
    rows.extend(compare(report, member_diagnostics(api, project_id), expected_after, "高さ 3.0→4.0 の後の再計算", {}))

    relock_code, relock_body = api.request("PATCH", f"/api/members/{patch_id}",
                                           {"changes": {"is_locked": True},
                                            "expected": {"is_locked": bool(patch_code < 300)}})
    checks.append(check("再計算の後はロックできる", 200 <= relock_code < 300,
                        {"status": relock_code, "body": str(relock_body)[:200]}, "L"))
    return rows, checks


def main():
    parser = argparse.ArgumentParser(description="数量基準の独立照合（隔離環境専用）")
    parser.add_argument("output", help="結果 JSON の保存先")
    parser.add_argument("--base", default="http://127.0.0.1:8821", help="API の URL（隔離環境のみ）")
    parser.add_argument("--label", default="", help="結果に残す区分（修正前・修正後など）")
    args = parser.parse_args()

    suffix = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    result = {
        "label": args.label, "started_at_utc": suffix,
        "judgement_basis": "部材別の完全一致（面積 0.01㎡・体積 0.001m³）。総量は判定に使わない",
    }
    exit_code = 2
    try:
        problems = self_check()
        if problems:
            raise RuntimeError("手計算の定数と式が一致しません: " + " / ".join(problems))
        api = Api(args.base)
        login = api.must("POST", "/api/auth/login", {"email": ACCOUNT, "password": PASSWORD})  # 1 回だけ
        if isinstance(login, dict) and login.get("access_token"):
            api.token = login["access_token"]

        rows, checks = [], []
        project_id, main_rows, main_checks, completion = run_main_project(api, suffix)
        result["main_project_id"] = project_id
        result["main_completion"] = completion
        rows += main_rows
        checks += main_checks
        for policy in ("include", "exclude"):
            _, policy_rows = run_settings_project(api, suffix, policy)
            rows += policy_rows
        for runner in (run_stair_missing, run_stair_control, run_lock):
            runner_rows, runner_checks = runner(api, suffix)
            rows += runner_rows
            checks += runner_checks

        result["members_total"] = len(rows)
        result["members"] = rows
        result["checks"] = checks
        mismatches = [row["key"] for row in rows if not row["match"]]
        failed_checks = [c["check"] for c in checks if not c["match"]]
        result["mismatches"] = mismatches
        result["failed_checks"] = failed_checks
        result["all_match"] = not mismatches and not failed_checks
        exit_code = 0 if result["all_match"] else 1
    except Exception as error:  # 失敗は失敗として保存する。一致扱いにしない
        result["all_match"] = False
        result["run_error"] = f"{type(error).__name__}: {error}"

    with open(args.output, "w", encoding="utf-8") as out:
        json.dump(result, out, ensure_ascii=False, indent=2)
        out.write("\n")

    members = result.get("members", [])
    print(f"部材 {len(members)} 一致 {sum(1 for r in members if r['match'])} 不一致 {len(result.get('mismatches', []))} "
          f"確認 {len(result.get('checks', []))} 失敗 {len(result.get('failed_checks', []))} エラー {result.get('run_error')}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
