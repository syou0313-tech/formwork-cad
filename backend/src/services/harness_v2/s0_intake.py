"""読取のハーネス v2 の S0「受付と実寸化」（決定 30・2026-12-01・板 T-V2-S0）。AI を呼ばない（費用 0）。

設計書 `harness_v2/steps.json` の S0 の手と、当てる決まり:
| 手 | すること | 決まり | 通常でない時（②）／それも無い時（③） |
|---|---|---|---|
| 0-1 受付 | 入力の一式を 1 度で（`run_inputs`）、ファイルごとの指紋（sha256）・頁数・頁の紙の大きさ（mm）を頁の台帳へ。同じ指紋は 1 つに | D3・D16 | 頁数の読めないファイルは壊れた印と差し替えの問い（I5）／止めて人に聞く |
| 0-2 種類 | 頁ごとに ① CAD から出した PDF ② JWW ③ 画像だけ（線が 1 本も無い・読まない） | D22 | 線と画像が混ざる頁は線の部分だけ本線、画像の部分は 0-4（位置と問い）・画像に掛かる文字は保留 |
| 0-3 取り出し | 線（端・太さ・線の種類・色）・曲線（制御点のまま）・塗りの形・白の塗り・文字（中身・位置・字の並びで決めた向き・大きさ）・取り出せない要素の位置と理由 | D1・D22 | 文字の取れない頁は Q5 の型の照会（読む口 text_reader があれば送る）→ 答えが無ければ I4 の問い（answer_text で確定） |
| 0-4 画像だけ | 読まない。CAD の PDF を頼む問い（I5）と差し替え待ちの印。来れば 0-1 を通り直す（`answer_replacement`） | D22・D20・D59 | 来なければ「手拾いにする」（`answer_hand_pick`・D50 の証明の 4 欄） |
| 0-4b JWW | 実寸のデータなので縮尺を飛ばす（読む処理は未作成） | D22 | PDF を書き出してもらう問い（I5・来なければ手拾い） |
| 0-4c 図の分け方 | 図の検出の塊を線の図と文・表の塊（文字だけ・表の罫線だけ・表記だけ）に分け、塊は一番近い図か頁に付ける。図の外の線と文字は頁の塊。キープランの語がある小さな図は塊「キープラン」（読まない・④）。既定は設計の順（① 枠 → ② 図名とすき間・s0_split）。線の図が図名の 2 倍を超える頁は割りすぎで、頁の図の縮尺を保留。結果（成功・仮・割りすぎ）と試した道を形で残す | D25・D56 | 分けられない頁は頁全体を 1 枚の仮（S1 の 1-3 で確かめる） |
| 0-5 縮尺 | 線の図ごとに寸法線と数字の対の 数字 ÷ 線の長さ。一番多い比を、表記の 1/N と 3% で照らす | D2・D56 | ① 寸法 1 つと表記 ② 表記だけの図は同じ頁で同じ表記の決まった図 ③ 表記も無い図は表題欄の縮尺と同じ頁の決まった図／0-6 |
| 0-4d 縮尺の要らない図 | 図名・図名の横・頁の表題（表題欄の図名・縮尺の欄）に同義語のデータベースの種類「縮尺不要」の言い回しがあり、図の中に縮尺の表記が無い図に印。0-5 は流し、決まった縮尺は残す。決まらなくても問いにせず、門の分母に入れない | D66・D56・D41 | 図の中に表記がある図（値の読めない 1/5・S=1/ も）は縮尺不要にしない（S1 の 1-3b で役目と照らし直す）。辞書に無い言い回しは人の答えで辞書の確定の行（answer_no_scale）。後の段は測る前に measure_guard（縮尺不要は止めて I1） |
| 0-6 決まらない図 | 数量に使う図で決まらない図は、すぐ聞かず後回し（決め直す手 2-4b）。0-5 の道（寸法の対・①・②・③）ごとに足りなかった物を付ける。頁ごと・同じ表記ごとの組と問いの案は残す（`scale_question_groups`） | D9・D19・D20・D56・D67・D69 | 2-4b でも決まらない図だけ S2 が組で 1 問（`answer_scale` で閉じる） |
| 0-11 仮置きの棚 | この段で使わなかった読めた物（文・表の塊の文字と数・縮尺不要の図の文字と寸法の数字と縮尺・後回しの図の比の候補・縮尺の決まった図の使わなかった文字）を「仮置き」の欄つきの記録に。行き先の初めは「未定（使う段で決める）」、後回しの経緯は別の欄 | D67・D69・D71・D16 | 使う段の手が分からない物は空けて置く（8-2b で数える） |
| 0-門 出口の門 | 数量に使う図の全部が 決まった（比べの記録つき）／後回し（決め直す手と道ごとの理由つき）／人に聞く（問いが実在）のどれか。結果は 進める／仮で進める／進めない（`gates.py`）。進めないのは行き先の無い図・比べの記録の無い確定・印の無い画像だけの頁など上流がずれる時だけで、管理宛ての I6 を出す。割合が低いだけなら仮で進める（後で詰める に原因と数） | D55・D66・D67・D69・D71 | — |
| 0-7 実寸化 | 図の線と文字を実寸 mm へ。直した寸法線の長さ＝数字（20mm 以内） | D1 | 合わない 1〜2 か所は印。半分以上合わない図は 0-6 へ戻す |
| 0-8 原点 | 図に入っている原点は使わない。S2 まで図ごとの座標（頁の左上が仮の原点） | D23 | — |
| 0-9 唯一の正 | 実寸のデータを 1 つだけ保存し、確認用の PDF はそこから書き出す | D3 | 保存し直す／できなければ全体を止める（`S0Stop`） |
| 0-10 記録 | 1 件ごとに record_schema.json の形 | D16 | 埋まらない欄は「不明」 |

決めた数（設計書に無い物。初めの値・2 現場目で見直す。理由は decided.md 2026-12-01）:
- `MIN_PAIRS` 3: 「多数の対」とみる、比のそろう寸法の数（違う数字の数で数える。表の同じ数字の繰り返しを多数にしない）
- `IMAGE_SHARE_SCAN` 0.5: 線が 1 本も無く画像が頁の半分以上を覆う頁を「画像だけ」とみる（文字の層があっても、線の無い頁は
  読み取りの文字の付いたスキャン）。線が 1 本でもあれば線の部分は本線、画像の部分は 0-4 と同じ扱い（監査 T-V2-S0c-A 11）
"""
from __future__ import annotations

import copy
import gzip
import hashlib
import io
import json
import math
import os
import re
import subprocess
import tempfile
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from xml.etree import ElementTree as ET

from src.services.harness_v2 import gates

VERSION = "harness-v2-s0-18"  # 18: 0-門 ③ 審査役（Q12）を型どおりに呼ぶ（結果の表・門の数・プログラムの検算 review_facts）・指摘は検算と照らし、計算で確かめた「ありえない」だけで止める・数で確かめられない指摘は I6 の問い（審査）で答えるまで 後で詰める・答え（answer_review・門の問いも）は保存した審査で門を数え直してから閉じる・審査役の答えは AI:Q12 の記録（監査 T-V2-S0c-A 18）。17: 0-4d は図の中の縮尺の表記を値が読めない形（1/5・S=1/・縮尺1/?）まで数え、表記があれば縮尺不要にしない（scale_marks）・辞書に無い言い回しは人の答え「縮尺の要らない図」で辞書の確定の行にし育った辞書に書く（answer_no_scale・run_s0.py --synonyms で次の流しに重ねる）・図ごとの測る契約と、縮尺不要の図を測ろうとしたら止めて I1 で聞く measure_guard（監査 T-V2-S0c-A 14）。16: 0-4c の分け方は既定で設計の順（① 枠 → ② 図名とすき間 → 頁全体の仮。図の検出 figures.py は選んだ時だけ）・結果（成功／仮／割りすぎ）と試した道を頁と図の「分け方」に形で残す・割りすぎの頁は図名の付いた図も縮尺を保留（保留前の決定は残す）・図ごとの仮原点（0-8）を図と記録に残す（監査 T-V2-S0c-A 13）。15: 0-3 曲線は弦にせず制御点のまま（curves・線の数に入れる）・白の塗りは捨てずに masks・文字の向きは語の中の字形の並び（並びの無い語だけ箱の縦横で推し出どころを残す）・取り出せない要素は位置と理由（skipped）・文字の無い頁は Q5 の型の照会 → I4 の問い（answer_text）（監査 T-V2-S0c-A 12）。14: 14: 入力の一式を 1 度で受け付け（run_inputs・同じ指紋は 1 つ）、壊れたファイル・JWW・画像だけの頁・混ざる頁の画像の部分は差し替え待ち（I5 の問い・来れば 0-1 を通り直す answer_replacement・来なければ D50 の証明の 4 欄つき手拾い answer_hand_pick）。開いている間は手拾いの確定にしない（監査 T-V2-S0c-A 10）。線が 1 本でもある頁は線を落とさず混ざる頁にし、画像の部分は 0-4 と同じ扱い・画像に掛かる文字は保留・pdftocairo が defs に置いて <use> で貼る画像を数える（監査 T-V2-S0c-A 11）。13: 線・文字・寸法の数字の持ち主（一番小さい箱の 1 つ）を縮尺の前に決め、寸法の対と表記は持ち主の図だけが使う・同じ広さの箱の重なりで持ち主が決まらない図は保留（監査 T-V2-S0c-A 2）。図の中に表記の無い図は、③ の検査を通った表題欄の 1 つの比だけを借り、図の外のほかの表記は照らさない・答えの後の実寸化は同じ持ち主で行い、後回しと門と唯一の正をそろえてから閉じる（監査 T-V2-S0c-A 3）。12: 0-5 の ① は通り芯間の寸法（両端が通り芯の線に載る）だけ・表記の無い図の照合元は確定の図だけ（仮の図どうしを互いの根拠にしない）・②③ の照合先が割れたら決めない・道の優先順と根拠を記録（監査 T-V2-S0c-A 15）。0-7 は図の全部の寸法線を 20mm ちょうどで照らし、1〜2 本は印・半分以上は戻す・その間は保留で実寸化を仮（監査 T-V2-S0c-A 16）。11: 記録の根拠の位置は実寸の bbox_mm を縮尺が確定した図だけにし、紙の上の位置は単位つきの別の欄（監査 T-V2-S0c-A 7）。10: 縮尺不要で決まらない図にも後回しの組（-r・S1 の 1-3b で戻った時だけ使う・監査 T-V2-S0c-A 19）。9: 0-門は 進める／仮で進める／進めない（D71・止めたら管理宛ての I6）・確定は比べの記録・後回しは決め直す手・問いは実在を確かめる。0-11 の棚の行き先の初めは「未定」・確定の図の使わなかった文字も棚へ（監査 T-V2-S0c-A 17・18）。8: 縮尺不要で決まらない図にも 0-6 の道ごとの理由を残す（no_scale の「戻した時の後回し」・S1 の 1-3b が使う）。7: 0-4d 縮尺の要らない図（D66・言い回しは同義語のデータベース）・0-6 の後回し（D67・道ごとの理由 D69）・0-11 仮置きの棚・0-門は行き先の無い図だけで止める（D67）。6: 監査 T-V2-S1-A 4・5（線と文字は 1 つの箱だけ・重なり・キープランの疑い・③ は表題欄の 1 つの比だけ・答えは実寸化してから閉じる）。5: 出口の門（0-門）と、線と文字だけの図の分け方（splitter="0-4c"・既定は図の検出のまま）。2: 図ごとの寸法の比の群と表記、頁の図枠の表記を残す（S1 の 1-3 が使う）。3: 文・表の塊を図から分ける（blocks）・縮尺の問いは頁ごと（D56）。4: キープランを塊にする（0-4c ④）
STAGE = "S0"
SHELF_UNDECIDED = "未定（使う段で決める）"   # 0-11 の棚の行き先の初めの値（D71。「参考として残した」は 8-2b・8-2d で決める）
PT_MM = 25.4 / 72.0                 # 紙の上の 1pt（mm）
SCALE_AGREEMENT = 0.03              # D2: 2 つの道が合うとみる差
ACTUAL_TOLERANCE_MM = 20.0          # 0-7: 直した寸法線の長さと数字の差の上限
MIN_PAIRS = 3                       # 0-5: 多数とみる、比のそろう寸法の数字の数
MIN_DIMENSION_MM = 100              # これより小さい寸法の数字は対にしない（線の長さの誤差が大きい）
MM_PER_PT_RANGE = (0.3, 200.0)      # 1/1〜1/560 程度。外れた比は対にしない
IMAGE_SHARE_SCAN = 0.5              # 線が無く、画像が頁のこの割合以上を覆う頁は画像だけ（文字の層は読み取りの文字とみる）
IMAGE_SHARE_MIXED = 0.02            # データ入りの頁で、画像がこの割合以上を覆えば「混ざる頁」
MARK_MERGE_PT = 1.0                 # これより近い交わりは 1 つの印（pt）
MARK_MERGE_SHARE = 0.3              # または字の高さのこの割合より近い交わり
SPAN_PRECISION_PT = 0.5            # 寸法線の長さを読む精度（紙の上の印の太さ・pt）。これより細かい差は線から言えない
AXIS_SLOPE = 0.02                   # 軸に平行とみる傾き
GRID_LINE_SHARE = 0.4              # 0-5 の ①: 寸法の端が、図の箱のこの割合以上を覆う直交の線（通り芯・破線は線分の和）に載れば通り芯間の寸法
GRID_END_TOL_PT = 0.6              # 0-5 の ①: 寸法の端と通り芯の線の位置の差の上限（pt）
ROUTE_ORDER = ("寸法の対", "①", "同じ頁の決まった図", "②", "③")   # 0-5 の道の優先順（記録に残す・監査 T-V2-S0c-A 15）
MAX_SEGMENTS = 600_000              # 1 頁で取り出す線分の上限（超えたら頁を止めて理由を残す）
SVG_TIMEOUT_SECONDS = 300
DRAWING_KINDS = ("plan", "section", "elevation", "detail", "column_key", "other", "mixed")   # 図の題の種類（図の検出）
BLOCK_DRAWING_MIN = 2               # 0-4c ③: 縦横でない線がこの本数以下で
BLOCK_DRAWING_SHARE = 0.02          #   全体のこの割合以下なら「線の図を持たない」（表の罫線・文字の下線だけ）
BLOCK_TABLE_WORDS_SHARE = 0.25      # 表とみる、文字の数の罫線の数に対する割合の下限（升に文字が入る）
BLOCK_NOTE_WORDS = 3                # 線の無い塊で、縮尺の表記を持ち文字がこの数以下なら「表記だけ」
BLOCK_ATTACH_SHARE = 0.08           # 文・表の塊を付ける、近い線の図までの距離（頁の短い辺に対する割合）
ANNOTATION_FRAME_MAX = 4           # 注記を囲う四辺だけの箱
TITLE_BLOCK_MIN_FIELDS = 2        # 複数の表題欄の見出しがある部分だけ、表題欄の一部とみる
KEYPLAN_WORDS = re.compile(r"キープラン|KEYPLAN|案内図|位置図", re.I)   # 0-4c ④ のキープランの語（空白を除いて照らす）
KEYPLAN_AREA_SHARE = 0.25           # 頁の一番大きい線の図に対するこの割合より小さい図だけをキープランとみる
OVERSPLIT_FACTOR = 2                # 線の図の数が図名の数（1 以上）のこの倍を超えたら割りすぎ（頁の図の縮尺を保留・caution 0-4c）
# 0-8（D23）: 図の座標の原点は S2 まで仮（図に入っている原点は使わない）
PROVISIONAL_ORIGIN = {"状態": "仮", "置き場": "頁の左上（図ごとの座標のまま）", "手": "0-8", "決める手": "2-5",
                      "理由": "図に入っている原点は使わない。S2 で通り芯が決まった後に、一番小さい番号の X 通りと Y 通りの"
                              "交点を 0,0 に置き直す（2-5）。それまでは図ごとの座標のまま持つ（D23）"}
PAPER_LONG_SIDE_MM = {"A4": 297.0, "A3": 420.0, "A2": 594.0, "A1": 841.0, "A0": 1189.0}

RECORD_KEYS = ("段", "対象", "値", "状態", "出どころ", "決まり", "理由", "根拠の位置", "AI の答え", "確かめ", "差し替え",
               "辺ごとの接する物", "頼った値", "問いの番号", "仮置き", "手拾いの証明")
REQUIRED_KEYS = ("段", "対象", "値", "状態", "出どころ", "決まり", "理由", "根拠の位置", "確かめ", "頼った値")
STATES = ("確定", "仮", "不明", "手拾い")   # record_schema.json の状態（手拾いは D50 の証明の 4 欄つき）
HAND_PICK_PROOF = ("場所", "手", "試した道", "問いと答え")   # D50 の証明の 4 欄（record_schema.json の 手拾いの証明）
REPLACE_INPUT = "I5"                # inputs.json: ファイルを差し替える（置く欄と「手拾いにする」・受付 0-1 を通り直す）
REPLACE_KINDS = {"壊れたファイル": "0-1", "JWW": "0-4b", "画像だけの頁": "0-4", "画像の部分": "0-4"}   # 差し替えの問いの種類と手
WAITING = "差し替え待ち"            # 読まない頁・ファイルの初めの状態（来れば 0-1 から通り直す・来なければ手拾い）
TEXT_INPUT = "I4"                   # inputs.json: 文字を打ち込む（0-3 の ③・文字のデータが無い頁）
TEXT_KIND = "文字の無い頁"            # 0-3 の問いの種類
TEXT_QUERY_TYPE = "Q5"               # 0-3 の ②: 文字の所だけ読む役（設計書「Q5 と同じ型」・答えは Q5 の 見えた文字・根拠）

_DIM = re.compile(r"^(?:\d{1,3}(?:,\d{3})+|\d{3,6})$")
SCALE_TEXT = re.compile(r"(?:(A[0-4])\s*[:：=]\s*)?(?:S\s*=\s*)?(?<![\d./])1\s*[/:：]\s*(\d{2,4})(?![\d/:：])")
SLOPE_WORDS = re.compile(r"勾配")
# 0-4d の「図の中に縮尺の表記がある」（監査 T-V2-S0c-A 14）: 0-5 の値（SCALE_TEXT・分母 2〜4 桁）より広く、値が読めない表記
# （分母 1 桁・空・読めない字）も表記とみる。頭（S=・SCALE・縮尺）が付く物は語の中でも、頭の無い物は語の全体が表記の時だけ
# （「スパンの1/4」のような文の中の分数は表記にしない）
_SCALE_MARK_HEAD = re.compile(r"(?:S=|SCALE[:：=]?|縮尺[:：=]?)[(（]?1[/:：]([^)）]*)")
_SCALE_MARK_ALONE = re.compile(r"^[(（]?1[/:：](\d+)[)）]?$")
_NUM = r"-?\d+(?:\.\d+)?(?:e-?\d+)?"


class S0Stop(Exception):
    """S0 を全体として止める（唯一の正が保存できない時など・0-9 の ③）"""


# ---------------------------------------------------------------------------------------------
# 0-10 記録（D16）
# ---------------------------------------------------------------------------------------------
PAPER_UNIT = "紙の上の mm（縮尺をかける前・実寸ではない）"


def evidence_location(page: str | None, bbox_pt: Iterable[float] | None = None, mm_per_pt: float | None = None,
                      bbox_mm: list[float] | None = None) -> dict[str, Any]:
    """記録の「根拠の位置」（record_schema.json: 頁・bbox_mm＝実寸 mm）。bbox_mm には実寸だけを入れる（縮尺〈1pt あたりの実寸 mm〉が
    決まって算出した時か、呼ぶ側が実寸を渡した時）。紙の上の位置は別の単位つきの欄「紙の上の位置」に残し、実寸が無い時は
    「実寸」の欄に欠けている訳を書く（監査 T-V2-S0c-A 7: 紙の上の mm を実寸の欄に入れない）"""
    box = [float(v) for v in bbox_pt] if bbox_pt is not None else None
    if box is not None and len(box) != 4:
        box = None
    real = bbox_mm
    if real is None and box is not None and mm_per_pt:
        real = [round(v * mm_per_pt, 1) for v in box]
    out: dict[str, Any] = {"頁": page, "bbox_mm": real}
    out["紙の上の位置"] = ({"bbox_pt": [round(v, 2) for v in box], "bbox": [round(v * PT_MM, 1) for v in box], "単位": PAPER_UNIT}
                      if box is not None else None)
    out["実寸"] = ("算出済み" + (f"（1pt＝{mm_per_pt:g} mm）" if mm_per_pt and bbox_mm is None else "") if real is not None else
                 ("不明（縮尺が決まる前・実寸は未算出）" if box is not None else "不明（位置を持たない値）"))
    return out


def make_record(number: str, target: str, value: Any, state: str, source: str, rules: Iterable[str], reason: str,
                page: str | None = None, bbox_mm: list[float] | None = None, check: str = "未",
                depends: Iterable[str] = (), question: str | None = None, bbox_pt: Iterable[float] | None = None,
                mm_per_pt: float | None = None) -> dict[str, Any]:
    """record_schema.json の形の 1 件（番号は「頼った値」で引くための鍵）。bbox_mm は実寸 mm だけ。紙の上の位置は bbox_pt
    （縮尺 mm_per_pt があれば実寸も算出・evidence_location）"""
    if state not in STATES:
        raise ValueError(f"状態は {STATES} のどれか: {state}")
    return {"番号": number, "段": STAGE, "対象": target, "値": value, "状態": state, "出どころ": source,
            "決まり": list(rules), "理由": reason, "根拠の位置": evidence_location(page, bbox_pt, mm_per_pt, bbox_mm),
            "AI の答え": None, "確かめ": check, "差し替え": None, "辺ごとの接する物": [], "頼った値": list(depends),
            "問いの番号": question}


def complete_record(record: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """欄のそろいを確かめ、埋まらない欄を「不明」にして返す（0-10 の ②）。戻り値 (記録, 埋めた欄)"""
    out = dict(record)
    filled = []
    for key in RECORD_KEYS:
        if key not in out:
            out[key] = None
    for key in REQUIRED_KEYS:
        value = out.get(key)
        if value is None or value == "" or (key == "決まり" and not value):
            out[key] = "不明" if key != "決まり" else ["不明"]
            filled.append(key)
    location = out.get("根拠の位置")
    if not isinstance(location, dict) or location.get("頁") in (None, ""):
        out["根拠の位置"] = ({**location, "頁": "不明"} if isinstance(location, dict) else evidence_location("不明"))
        filled.append("根拠の位置")
    if out.get("状態") not in STATES:
        out["状態"] = "不明"
        filled.append("状態")
    return out, filled


def question(number: str, kind: str, target: str, ask: str, reason: str, candidates: Iterable[Any] = (),
             stops: str = "", figures: Iterable[str] = (), where: dict[str, Any] | None = None) -> dict[str, Any]:
    """人への問い（0-1・0-4・0-4b・0-6）。答えが来たら `answer_scale`・`answer_replacement`・`answer_hand_pick` で閉じる（D19）。
    figures は 1 つの答えで閉じる図の番号（0-6 の頁ごとの 1 問・D56）。差し替えの問い（REPLACE_KINDS）は打ち込み方の型 I5
    （D59）と、差し替える物（where: ファイル・頁・位置）を持つ"""
    out = {"番号": number, "段": STAGE, "種類": kind, "対象": target, "問い": ask, "理由": reason,
           "候補": list(candidates), "止める範囲": stops, "状態": "開いている", "答え": None}
    if figures:
        out["図"] = list(figures)
    if kind in REPLACE_KINDS:
        out.update({"打ち込む型": REPLACE_INPUT, "手": REPLACE_KINDS[kind], "差し替える物": dict(where or {}),
                    "答え方": "差し替えのファイルを置く（受付 0-1 を通り直す）か「手拾いにする」"})
    if kind == TEXT_KIND:
        out.update({"打ち込む型": TEXT_INPUT, "手": "0-3", "差し替える物": dict(where or {}),
                    "答え方": "頁に見える文字（図名・縮尺・通り芯の名前・寸法の数字など）を打ち込む（answer_text）"})
    return out


def text_query(base: str, page_label: str, box: list[float] | None) -> dict[str, Any]:
    """0-3 の ②（監査 T-V2-S0c-A 12）: 線は取れたが文字のデータが無い頁を、文字の所だけ読む役に渡す型つきの照会。
    型は設計書どおり Q5 と同じ（見せる物は切り出し・答えは Q5 の 見えた文字 と 根拠。幅・せいは使わない）。
    S0 の既定は送らない（読む口 text_reader を渡した時だけ送る）。答えが無ければ I4 の問い（0-3 の ③）"""
    return {"番号": f"AQ-{base}-text", "段": STAGE, "手": "0-3", "型": TEXT_QUERY_TYPE, "役": "読む役",
            "見せる物": {"頁": page_label, "切り出し_pt": box},
            "問い": "この切り出しの文字は線で描かれています。書かれている文字を、見えたとおりに答えてください。",
            "答えの形": {"見えた文字": "str", "根拠": "str"}, "状態": "送っていない", "答え": None}


def text_answer_ok(answer: Any) -> bool:
    """読む役の答えが Q5 の形（見えた文字が空でない文字列・根拠がある）か"""
    return (isinstance(answer, dict) and isinstance(answer.get("見えた文字"), str) and answer["見えた文字"].strip() != ""
            and isinstance(answer.get("根拠"), str) and bool(answer["根拠"].strip())
            and answer.get("幅") is None and answer.get("せい") is None)


# ---------------------------------------------------------------------------------------------
# 0-1 受付
# ---------------------------------------------------------------------------------------------
def input_kind(name: str, content: bytes) -> str:
    """ファイルの種類（pdf・jww・other）。中身の頭の印を先に見て、無ければ拡張子"""
    head = content[:1024].lstrip()
    if head.startswith(b"%PDF"):
        return "pdf"
    if content[:8] == b"JwwData." or Path(name).suffix.lower() in (".jww", ".jwc", ".jws"):
        return "jww"
    return "other"


def paper_name(width_mm: float, height_mm: float) -> str | None:
    """紙の名前（長い辺が 2% の中で合う物）"""
    long_side = max(width_mm, height_mm)
    return next((name for name, side in PAPER_LONG_SIDE_MM.items() if abs(long_side - side) <= 0.02 * side), None)


def ledger_entry(name: str, content: bytes) -> dict[str, Any]:
    """1 ファイルの頁の台帳（指紋・頁数・頁ごとの紙の大きさ mm と回転）。読めないファイルは broken と理由"""
    entry: dict[str, Any] = {"file": name, "sha256": hashlib.sha256(content).hexdigest(), "bytes": len(content),
                             "kind": input_kind(name, content), "pages": None, "paper_mm": [], "broken": False,
                             "reason": None}
    if entry["kind"] == "jww":
        entry["pages"] = 1
        return entry
    if entry["kind"] != "pdf":
        entry.update(broken=True, reason="PDF でも JWW でもない")
        return entry
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(content))
        sizes = []
        for page in reader.pages:
            box = page.mediabox
            width, height = float(box.width), float(box.height)
            rotation = int(page.get("/Rotate", 0) or 0) % 360
            if rotation in (90, 270):
                width, height = height, width
            sizes.append({"width": round(width * PT_MM, 1), "height": round(height * PT_MM, 1), "rotate": rotation,
                          "paper": paper_name(width * PT_MM, height * PT_MM)})
    except Exception as exc:  # noqa: BLE001 — 壊れたファイルは印を付けて残す（0-1 の ②）
        entry.update(broken=True, reason=f"頁数が読めない（{type(exc).__name__}）")
        return entry
    entry["pages"], entry["paper_mm"] = len(sizes), sizes
    if not sizes:
        entry.update(broken=True, reason="頁数が 0")
    return entry


def receive(files: Iterable[tuple[str, bytes]], page_answers: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """0-1: 入力の一式を 1 度で受け付ける頁の台帳。同じ指紋で同じ頁数のファイルは 1 つにまとめる（頁数が違えば別物）。
    壊れたファイルは差し替えの問い（I5・来なければ手拾い）。inputs は入力の順に、台帳の何番目か（まとめた物は先の名前）。
    page_answers は前の答え（手拾いにしたファイルは問いを出し直さない）"""
    page_answers = list(page_answers)
    entries: list[dict[str, Any]] = []
    duplicates: list[dict[str, str]] = []
    inputs: list[dict[str, Any]] = []
    seen: dict[tuple[str, Any], str] = {}
    questions: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    for name, content in files:
        entry = ledger_entry(name, content)
        key = (entry["sha256"], entry["pages"])
        if key in seen:
            inputs.append({"file": name, "sha256": entry["sha256"], "entry": None, "same_as": seen[key]})
            duplicates.append({"file": name, "same_as": seen[key]})
            records.append(make_record(f"S0-file-{entry['sha256'][:12]}-dup-{len(duplicates)}", f"ファイル {name}",
                                       {"同じ物": seen[key]}, "確定", "線", ["D3", "D16"],
                                       "中身の指紋と頁数が同じファイルが先にあるので 1 つにまとめた", page="ファイル全体",
                                       check="通った"))
            continue
        seen[key] = name
        inputs.append({"file": name, "sha256": entry["sha256"], "entry": len(entries), "same_as": None})
        entries.append(entry)
        number = f"S0-file-{entry['sha256'][:12]}"
        answered = _page_answer(page_answers, entry["sha256"], None, "ファイル全体") if entry["broken"] else None
        if answered:
            records.append(answer_record(number, f"ファイル {name}", answered, []))
        elif entry["broken"]:
            q = question(f"Q-{number}", "壊れたファイル", f"ファイル {name}",
                         f"「{name}」が読めません。図面のファイルをもう一度ください（来なければこのファイルは手拾いにし、"
                         "帳票に「読んでいないファイル」と出します）",
                         entry["reason"], stops="このファイルの全部の頁",
                         where={"ファイル": name, "sha256": entry["sha256"], "頁": None})
            questions.append(q)
            records.append(make_record(number, f"ファイル {name}", WAITING, "不明", "線", ["D3", "D16", "D22"],
                                       f"読めない: {entry['reason']}。差し替えを待つ（来なければ手拾い）",
                                       page="ファイル全体", check="通らない", question=q["番号"]))
        else:
            records.append(make_record(number, f"ファイル {name}",
                                       {"sha256": entry["sha256"], "頁数": entry["pages"], "種類": entry["kind"],
                                        "紙": [p.get("paper") for p in entry["paper_mm"]]},
                                       "確定", "線", ["D3", "D16"], "ファイルの中身から指紋・頁数・紙の大きさを読んだ",
                                       page="ファイル全体", check="通った"))
    return {"files": entries, "duplicates": duplicates, "inputs": inputs, "questions": questions, "records": records}


# ---------------------------------------------------------------------------------------------
# 0-2 入力の種類・0-3 取り出し
# ---------------------------------------------------------------------------------------------
def classify_page(lines: int, chars: int, image_share: float) -> dict[str, Any]:
    """0-2: 頁の種類（cad_pdf・image_only）と、線と画像の混ざり（mixed）。種類は必ず 1 つ。線が 1 本でもある頁は線を落とさない
    （画像が頁の大半を覆っても「混ざる頁」: 線の部分は本線、画像の部分は 0-4 と同じ扱い・監査 T-V2-S0c-A 11）"""
    if lines == 0 and chars == 0:
        return {"kind": "image_only", "mixed": False,
                "reason": "線も文字のデータも無い" + ("（画像だけ）" if image_share > 0 else "（白紙）")}
    if lines == 0 and image_share >= IMAGE_SHARE_SCAN:
        return {"kind": "image_only", "mixed": False,
                "reason": f"線が無く、画像が頁の {image_share:.0%} を覆う（スキャン。文字の層は読み取りの文字とみる）"}
    return {"kind": "cad_pdf", "mixed": image_share >= IMAGE_SHARE_MIXED,
            "reason": "線・文字のデータ入り" + (f"（画像が頁の {image_share:.0%} に混ざる）" if image_share >= IMAGE_SHARE_MIXED else "")}


def _overlaps(a: Iterable[float], b: Iterable[float]) -> bool:
    a, b = list(a), list(b)
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def hold_image_words(raw: "PageRaw") -> list[dict[str, Any]]:
    """0-2 の ②（混ざる頁）: 画像の範囲に掛かる文字は、画像から読み取った文字か CAD の文字か確かめられないので保留にし、
    頁の文字から外す（線は CAD のデータなので残す）。何度呼んでも同じ（答えの後の実寸化でも同じ文字を使う）。
    戻り値は外した文字（紙の上の pt）"""
    held, kept = [], []
    for word in raw.words:
        (held if any(_overlaps(word["bbox"], box) for box in raw.images) else kept).append(word)
    raw.words = kept
    return [{"text": w["text"], "bbox_pt": [round(v, 2) for v in w["bbox"]]} for w in held]


def image_regions(raw: "PageRaw") -> list[list[float]]:
    """画像の部分の範囲（紙の上の pt・頁の中に切った物）。読まない位置として問いと記録に残す（0-4 と同じ扱い）"""
    out = []
    for box in raw.images:
        clipped = [max(box[0], 0.0), max(box[1], 0.0), min(box[2], raw.size[0]), min(box[3], raw.size[1])]
        if clipped[2] > clipped[0] and clipped[3] > clipped[1]:
            out.append([round(v, 2) for v in clipped])
    return out


def unread_settled(mark: Any, open_numbers: Iterable[str]) -> bool:
    """読まない頁・画像の部分の印が行き先を持つか: 差し替え待ち（その問いが開いて実在）／手拾い（D50 の証明の 4 欄がそろう）
    ／差し替えた（差し替えのファイルの名前がある）。真偽だけの印や、問いの無い差し替え待ちは行き先が無い"""
    if not isinstance(mark, dict):
        return False
    state = mark.get("状態")
    if state == WAITING:
        return mark.get("問い") in set(open_numbers)
    if state == "手拾い":
        return all((mark.get("手拾いの証明") or {}).get(k) for k in HAND_PICK_PROOF)
    if state == "差し替えた":
        return bool(mark.get("差し替え"))
    return False


def page_record_number(truth, page, suffix):
    """差し替え頁も、受付した原図の記録番号で参照する。"""
    fingerprint = page.get("原図の指紋") or truth["source_sha256"]
    number = page.get("原図の頁", page["page"])
    return f"S0-{fingerprint[:12]}-p{number}-{suffix}"


def _page_answer(page_answers: Iterable[dict[str, Any]], sha: str, page: int | None, part: str) -> dict[str, Any] | None:
    """前の答え（差し替えた・手拾い）のうち、このファイルの頁と部分（頁全体・画像の部分・ファイル全体）に当たる物"""
    return next((a for a in page_answers if a.get("sha256") == sha and a.get("頁") == page and a.get("部分") == part), None)


@dataclass
class PageRaw:
    """0-3 の頁ごとの生のデータ（pt・頁の左上が原点・表示の向き）"""
    page: int
    size: tuple[float, float]
    segments: list[tuple[float, float, float, float, float, bool, str]] = field(default_factory=list)
    fills: list[tuple[tuple[float, float, float, float], str, list[tuple[float, float]]]] = field(default_factory=list)
    images: list[tuple[float, float, float, float]] = field(default_factory=list)
    words: list[dict[str, Any]] = field(default_factory=list)   # {"text", "bbox": [pt], "dir": h|v, "size": pt, "dir_source"}
    error: str | None = None
    # 監査 T-V2-S0c-A 12: 曲線は弦にせず制御点のまま（始点・制御点 2 つ・終点・太さ・破線・色）、白の塗りは捨てずに
    # 「白の塗り」（消しの面の恐れ）、字形の置き場（文字の向きを字の並びで決める）、取り出せない要素は位置と理由
    curves: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float], float, bool, str]] = \
        field(default_factory=list)
    masks: list[tuple[tuple[float, float, float, float], str, list[tuple[float, float]]]] = field(default_factory=list)
    line_dashes: dict[int, tuple[float, ...]] = field(default_factory=dict)
    fragment_patterns: dict[int, tuple[tuple[float, float], int]] | None = None
    glyphs: list[tuple[float, float]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)

    def image_share(self) -> float:
        area = self.size[0] * self.size[1]
        if area <= 0 or not self.images:
            return 0.0
        covered = sum(max(0.0, min(b[2], self.size[0]) - max(b[0], 0.0)) * max(0.0, min(b[3], self.size[1]) - max(b[1], 0.0))
                      for b in self.images)
        return min(covered / area, 1.0)


def _matrix(text: str | None) -> tuple[float, ...]:
    match = re.match(r"\s*matrix\(([^)]*)\)", text or "")
    if not match:
        return (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)
    values = [float(v) for v in re.split(r"[ ,]+", match.group(1).strip()) if v]
    return tuple(values) if len(values) == 6 else (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _compose(outer: tuple[float, ...], inner: tuple[float, ...]) -> tuple[float, ...]:
    a, b, c, d, e, f = outer
    A, B, C, D, E, F = inner
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)


def _apply(m: tuple[float, ...], x: float, y: float) -> tuple[float, float]:
    return m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5]


def _is_white(color: str) -> bool:
    text = color.strip().lower()
    if text in ("white", "#fff", "#ffffff"):
        return True
    parts = re.findall(r"([\d.]+)%", text)
    return len(parts) == 3 and all(float(v) >= 95.0 for v in parts)


def _path_points(d: str, m: tuple[float, ...]) -> tuple[list[tuple[str, tuple[float, float], tuple[Any, ...]]], list[str]]:
    """path の d を (命令, 終点, 曲線の制御点) の並びにする（Z は始点に戻る）。曲線 C は制御点 2 つを捨てない（監査
    T-V2-S0c-A 12: 弦に置き換えない）。読めない命令（M・L・C・Z 以外・数の足りない命令）は捨てずに 2 つ目の戻り値に残す"""
    tokens = re.findall(r"[A-Za-z]|" + _NUM, d)
    out: list[tuple[str, tuple[float, float], tuple[Any, ...]]] = []
    unknown: list[str] = []
    i, start = 0, None
    while i < len(tokens):
        token = tokens[i]
        if token in ("M", "L") and i + 2 < len(tokens):
            point = _apply(m, float(tokens[i + 1]), float(tokens[i + 2]))
            if token == "M":
                start = point
            out.append((token, point, ()))
            i += 3
        elif token == "C" and i + 6 < len(tokens):
            c1 = _apply(m, float(tokens[i + 1]), float(tokens[i + 2]))
            c2 = _apply(m, float(tokens[i + 3]), float(tokens[i + 4]))
            out.append(("C", _apply(m, float(tokens[i + 5]), float(tokens[i + 6])), (c1, c2)))
            i += 7
        elif token == "Z":
            if start is not None:
                out.append(("Z", start, ()))
            i += 1
        else:
            if token.isalpha() or not unknown or unknown[-1] != "数":
                unknown.append(token if token.isalpha() else "数")
            i += 1
    return out, unknown


def stroke_pattern(dash: str | None, scale: float) -> tuple[float, ...]:
    """SVG の線の模様を紙面 pt で残す。具体的な長さが読めない表記は空。"""
    try:
        return tuple(float(v) * scale for v in re.split(r"[,\s]+", (dash or "").strip()) if v)
    except ValueError:
        return ()


def stroke_kind(pattern: tuple[float, ...]) -> str:
    if len(pattern) == 4 and pattern[0] >= 2 * pattern[2] > 0:
        return "一点鎖線"
    if len(pattern) == 6 and pattern[0] >= 2 * max(pattern[2], pattern[4]) > 0:
        return "二点鎖線"
    return "破線"


def _dash_property(attributes, inherited):
    for declaration in attributes.get("style", "").split(";"):
        name, _, value = declaration.partition(":")
        if name.strip() == "stroke-dasharray":
            return value.strip()
    return attributes.get("stroke-dasharray", inherited)


def scan_page_svg(svg_path: Path, page: int) -> PageRaw:
    """pdftocairo の SVG から、線（端・太さ・破線・色）・塗りの形・画像の範囲を取り出す（文字の形の定め defs は読まない）。
    pdftocairo は画像を defs に置き <use> で貼るので、defs の画像は大きさだけ覚え、<use> の位置で範囲にする（監査 T-V2-S0c-A 11:
    これが無いと実際の PDF の画像が 1 つも数えられず、混ざる頁を見分けられない）"""
    stack: list[tuple[float, ...]] = [(1.0, 0.0, 0.0, 1.0, 0.0, 0.0)]
    dash_stack: list[str | None] = [None]
    raw = PageRaw(page=page, size=(0.0, 0.0))
    in_defs = 0
    image_defs: dict[str, tuple[float, float, float, float]] = {}

    def add_image(m: tuple[float, ...], x: float, y: float, w: float, h: float) -> None:
        corners = [_apply(m, x, y), _apply(m, x + w, y), _apply(m, x, y + h), _apply(m, x + w, y + h)]
        xs, ys = [c[0] for c in corners], [c[1] for c in corners]
        raw.images.append((min(xs), min(ys), max(xs), max(ys)))
    for event, element in ET.iterparse(str(svg_path), events=("start", "end")):
        tag = element.tag.rsplit("}", 1)[-1]
        if event == "start":
            stack.append(_compose(stack[-1], _matrix(element.attrib.get("transform"))))
            dash_stack.append(_dash_property(element.attrib, dash_stack[-1]))
            if tag == "defs":
                in_defs += 1
            elif tag == "svg" and raw.size == (0.0, 0.0):
                view = [float(v) for v in re.split(r"[ ,]+", element.attrib.get("viewBox", "0 0 0 0").strip()) if v]
                if len(view) == 4:
                    raw.size = (view[2], view[3])
            elif tag == "image":
                w, h = float(element.attrib.get("width") or 0), float(element.attrib.get("height") or 0)
                x, y = float(element.attrib.get("x") or 0), float(element.attrib.get("y") or 0)
                if in_defs or element.attrib.get("id"):
                    image_defs[element.attrib.get("id") or ""] = (x, y, w, h)
                if not in_defs:
                    add_image(stack[-1], x, y, w, h)
            elif tag == "use" and not in_defs:
                href = element.attrib.get("{http://www.w3.org/1999/xlink}href") or element.attrib.get("href") or ""
                ux, uy = float(element.attrib.get("x") or 0), float(element.attrib.get("y") or 0)
                if href.startswith("#") and href[1:] in image_defs:
                    add_image(_compose(stack[-1], (1.0, 0.0, 0.0, 1.0, ux, uy)), *image_defs[href[1:]])
                elif href.startswith("#glyph"):
                    raw.glyphs.append(_apply(stack[-1], ux, uy))   # 字形の置き場（文字の向きを字の並びで決める）
                else:
                    raw.skipped.append({"要素": f"use {href[:40]}", "位置_pt": [round(ux, 2), round(uy, 2)],
                                        "理由": "貼る先が画像でも字形でもない（取り出す処理が無い）"})
            elif tag == "path" and not in_defs:
                m = stack[-1]
                points, unknown = _path_points(element.attrib.get("d", ""), m)
                fill = element.attrib.get("fill", "none")
                stroke = element.attrib.get("stroke", "none")
                if unknown:
                    ends = [p for _c, p, _k in points]
                    raw.skipped.append({"要素": "path の命令 " + "・".join(sorted(set(unknown))),
                                        "位置_pt": ([round(min(p[0] for p in ends), 2), round(min(p[1] for p in ends), 2),
                                                    round(max(p[0] for p in ends), 2), round(max(p[1] for p in ends), 2)]
                                                   if ends else None),
                                        "理由": "M・L・C・Z 以外の命令は読めない（その命令の線は取り出していない）"})
                if fill not in ("none", "") and len(points) >= 3:
                    target = raw.masks if _is_white(fill) else raw.fills   # 白の塗りは捨てずに分ける（消しの面の恐れ）
                    shape: list[tuple[float, float]] = []
                    for command, point, _controls in points + [("M", (0.0, 0.0), ())]:
                        if command == "M" and shape:
                            if len(shape) >= 3:
                                xs, ys = [p[0] for p in shape], [p[1] for p in shape]
                                target.append(((min(xs), min(ys), max(xs), max(ys)), fill, shape))
                            shape = []
                        shape.append(point)
                if stroke not in ("none", ""):
                    scale = math.sqrt(abs(m[0] * m[3] - m[1] * m[2]))
                    width = round(float(element.attrib.get("stroke-width") or 1.0) * scale, 3)
                    dash = dash_stack[-1]
                    dashed = bool(dash) and dash != "none"
                    pattern = stroke_pattern(dash, scale) if dashed else ()
                    previous = None
                    for command, point, controls in points:
                        if command == "C" and previous is not None:
                            raw.curves.append((previous, controls[0], controls[1], point, width, dashed, stroke))
                        elif command != "M" and previous is not None and point != previous:
                            if pattern:
                                raw.line_dashes[len(raw.segments)] = pattern
                            raw.segments.append((previous[0], previous[1], point[0], point[1], width, dashed, stroke))
                        previous = point
                    if len(raw.segments) + len(raw.curves) > MAX_SEGMENTS:
                        raise S0PageError(f"頁の線が {MAX_SEGMENTS:,} 本を超える")
            elif not in_defs and tag in ("text", "pattern", "mask", "foreignObject"):
                raw.skipped.append({"要素": tag, "位置_pt": None, "理由": f"{tag} を取り出す処理が無い"})
        else:
            if tag == "defs":
                in_defs -= 1
            stack.pop()
            dash_stack.pop()
            element.clear()
    return raw


class S0PageError(Exception):
    """1 頁の取り出しの失敗（その頁だけ止めて理由を残す）"""


GLYPH_CELL_PT = 20.0                 # 字形の置き場を引く升の大きさ（pt）
GLYPH_MARGIN_PT = 0.5                # 語の箱から少しはみ出す字形の置き場も拾う（pt）
DIR_FROM_GLYPHS = "字形の並び"       # 語の中の字形の置き場の並び（PDF の描画のデータ）で決めた向き
DIR_FROM_BOX = "箱の縦横（推定）"    # 字形が 1 つ以下で並びが無い語だけ、箱の縦横から推す


def word_direction(bbox: list[float], text: str, glyphs: Iterable[tuple[float, float]] = ()) -> tuple[str, str]:
    """文字の向き（h 横書き・v 縦書きか 90 度回した字）と、その出どころ。語の箱の中の字形の置き場が 2 つ以上あれば、
    並びの伸びる向き（PDF の描画のデータ）で決める（監査 T-V2-S0c-A 12: 箱の縦横だけから推さない）。
    字形が 1 つ以下の語だけ、2 文字以上で高さが幅より大きい語を縦とみる（出どころは「推定」）"""
    points = list(glyphs)
    if len(points) >= 2:
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return ("v" if (max(ys) - min(ys)) > (max(xs) - min(xs)) else "h"), DIR_FROM_GLYPHS
    width, height = bbox[2] - bbox[0], bbox[3] - bbox[1]
    return ("v" if len(text) >= 2 and height > width * 1.2 else "h"), DIR_FROM_BOX


def _glyph_index(glyphs: Iterable[tuple[float, float]]) -> dict[tuple[int, int], list[tuple[float, float]]]:
    index: dict[tuple[int, int], list[tuple[float, float]]] = {}
    for x, y in glyphs:
        index.setdefault((int(x // GLYPH_CELL_PT), int(y // GLYPH_CELL_PT)), []).append((x, y))
    return index


def _glyphs_in(index: dict[tuple[int, int], list[tuple[float, float]]], bbox: list[float]) -> list[tuple[float, float]]:
    x0, y0, x1, y1 = bbox[0] - GLYPH_MARGIN_PT, bbox[1] - GLYPH_MARGIN_PT, bbox[2] + GLYPH_MARGIN_PT, bbox[3] + GLYPH_MARGIN_PT
    out = []
    for cx in range(int(x0 // GLYPH_CELL_PT), int(x1 // GLYPH_CELL_PT) + 1):
        for cy in range(int(y0 // GLYPH_CELL_PT), int(y1 // GLYPH_CELL_PT) + 1):
            out.extend(p for p in index.get((cx, cy), ()) if x0 <= p[0] <= x1 and y0 <= p[1] <= y1)
    return out


def words_in_pt(words: list[dict[str, Any]], size: tuple[float, float],
                glyphs: Iterable[tuple[float, float]] = ()) -> list[dict[str, Any]]:
    """取込と同じ形の語（頁に対する割合の bbox_2d）を pt の bbox と向き・大きさにする。glyphs（scan_page_svg の字形の
    置き場）があれば、向きは語の中の字の並びで決める（dir_source に出どころ）"""
    index = _glyph_index(glyphs)
    out = []
    for word in words:
        box = word.get("bbox_2d")
        text = str(word.get("text") or "")
        if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        bbox = [box[0] * size[0], box[1] * size[1], box[2] * size[0], box[3] * size[1]]
        direction, source = word_direction(bbox, text, _glyphs_in(index, bbox) if index else ())
        out.append({"text": text, "bbox": bbox, "dir": direction, "dir_source": source,
                    "size": (bbox[3] - bbox[1]) if direction == "h" else (bbox[2] - bbox[0])})
    return out


def extract_pages(content: bytes, pages: Iterable[int], words_by_page: dict[int, list[dict[str, Any]]]) -> dict[int, PageRaw]:
    """0-3: 頁ごとに pdftocairo で線・塗り・画像を、文字は pdftotext の語（words_by_page）を取り出す。頁の失敗は error に残す"""
    out: dict[int, PageRaw] = {}
    with tempfile.TemporaryDirectory(prefix="harness-v2-s0-") as directory:
        source = Path(directory) / "source.pdf"
        source.write_bytes(content)
        for page in pages:
            target = Path(directory) / f"page-{page}.svg"
            try:
                subprocess.run(["pdftocairo", "-svg", "-f", str(page), "-l", str(page), str(source), str(target)],
                               check=True, timeout=SVG_TIMEOUT_SECONDS, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
                raw = scan_page_svg(target, page)
            except subprocess.TimeoutExpired:
                raw = PageRaw(page=page, size=(0.0, 0.0), error=f"頁を {SVG_TIMEOUT_SECONDS} 秒で線にできない")
            except (OSError, subprocess.SubprocessError, ET.ParseError, S0PageError) as exc:
                raw = PageRaw(page=page, size=(0.0, 0.0), error=f"頁の線を取り出せない（{exc}）")
            finally:
                target.unlink(missing_ok=True)
            raw.words = words_in_pt(words_by_page.get(page) or [], raw.size, raw.glyphs) if raw.size[0] else []
            out[page] = raw
    return out


# ---------------------------------------------------------------------------------------------
# 0-5 縮尺（D2）
# ---------------------------------------------------------------------------------------------
def dimension_value(text: str) -> int | None:
    """寸法の数字（mm）。「3,600」「7200」。MIN_DIMENSION_MM 未満・寸法の形でない文字は None"""
    value = unicodedata.normalize("NFKC", text or "").strip()
    if not _DIM.match(value):
        return None
    number = int(value.replace(",", ""))
    return number if number >= MIN_DIMENSION_MM else None


def _swap(points: tuple[float, ...]) -> tuple[float, ...]:
    return tuple(points[i ^ 1] for i in range(len(points)))


ROUND_MARK_ASPECT = 1.5
DIMENSION_STOP_MAX_PT = 1.0
POLYGON_STOP_END_REACH = 1.5
DIMENSION_ROW_TOL_PT = 0.15


def _round_mark_paths(curves):
    """閉じた四つの弧の開始位置と外形を返す。"""
    for i, (a, b, c, d) in enumerate(zip(curves, curves[1:], curves[2:], curves[3:])):
        if not (a[3] == b[0] and b[3] == c[0] and c[3] == d[0] and d[3] == a[0]):
            continue
        xs, ys = zip(a[0], b[0], c[0], d[0])
        box = min(xs), min(ys), max(xs), max(ys)
        w, h = box[2] - box[0], box[3] - box[1]
        if 0 < min(w, h) and max(w, h) <= ROUND_MARK_ASPECT * min(w, h):
            yield i, box


def _closed_round_marks(curves):
    return (box for _, box in _round_mark_paths(curves))


def _polygon_stops(segments):
    """八角形で描かれた小さな止め印を拾う。寸法線が丸の手前で切れていても中心を使う。"""
    for start in range(len(segments) - 7):
        first = segments[start]
        if max(abs(first[2] - first[0]), abs(first[3] - first[1])) > DIMENSION_STOP_MAX_PT:
            continue
        sides = segments[start:start + 8]
        if any(a[2:4] != b[:2] for a, b in zip(sides, sides[1:] + sides[:1])):
            continue
        turns = [(a[2] - a[0]) * (b[3] - b[1]) - (a[3] - a[1]) * (b[2] - b[0])
                 for a, b in zip(sides, sides[1:] + sides[:1])]
        if not (all(t > 0 for t in turns) or all(t < 0 for t in turns)):
            continue
        xs, ys = zip(*(s[:2] for s in sides))
        w, h = max(xs) - min(xs), max(ys) - min(ys)
        if 0 < min(w, h) and max(w, h) <= min(DIMENSION_STOP_MAX_PT, ROUND_MARK_ASPECT * min(w, h)):
            yield ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, max(w, h) / 2,
                   POLYGON_STOP_END_REACH * max(w, h))


def dimension_pairs(raw: PageRaw) -> list[dict[str, Any]]:
    """寸法線（両端に印のある線）と数字の対。小さな丸が両端にある寸法線はその中心同士を使う。
    丸で確かめられなければ、近くの同じ向きの線で数字の両側にある「交わる印」（交点・塗り・線の端）を使う。
    戻り値は {value, span_pt, mm_per_pt, axis, text_bbox, line[x0,y0,x1,y1]} の一覧（pt）"""
    out: list[dict[str, Any]] = []
    stops = [((a + c) / 2, (b + d) / 2, max(c - a, d - b) / 2, max(c - a, d - b) / 2)
             for a, b, c, d in _closed_round_marks(raw.curves)
             if max(c - a, d - b) <= DIMENSION_STOP_MAX_PT]
    stops.extend(_polygon_stops(raw.segments))
    for axis in ("h", "v"):
        numbers = []
        for word in raw.words:
            if word["dir"] != axis:
                continue
            value = dimension_value(word["text"])
            if value is None:
                continue
            box = word["bbox"] if axis == "h" else list(_swap(tuple(word["bbox"])))
            numbers.append((value, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2, box[2] - box[0], box[3] - box[1], word))
        if not numbers:
            continue
        segs = [s[:4] if axis == "h" else _swap(s[:4]) for s in raw.segments]
        fills = [f[0] if axis == "h" else _swap(f[0]) for f in raw.fills]
        out.extend(_pairs_on_axis(numbers, segs, fills, axis,
                                  stops if axis == "h" else [(y, x, r, reach) for x, y, r, reach in stops]))
    return out


def _marked_dimension_bodies(rows, stops):
    """寸法線の両端に接する丸の中心を使う。隣の寸法列の補助線や途中の交点を端にしない。"""
    cells = defaultdict(list)
    for x, y, radius, reach in stops:
        cells[math.floor(x), math.floor(y)].append((x, y, radius, reach))

    def stop_at(x, y):
        limit = POLYGON_STOP_END_REACH * DIMENSION_STOP_MAX_PT
        candidates = (
            (math.hypot(sx - x, sy - y), sx, abs(sx - x) > radius)
            for i in range(math.floor(x - limit), math.floor(x + limit) + 1)
            for j in range(math.floor(y - DIMENSION_STOP_MAX_PT), math.floor(y + DIMENSION_STOP_MAX_PT) + 1)
            for sx, sy, radius, reach in cells.get((i, j), ())
            if abs(sx - x) <= reach and abs(sy - y) <= radius
        )
        return min(candidates, default=(None, None, False))[1:]

    marked = defaultdict(list)
    for row, segments in rows.items():
        for a, b, y in segments:
            left, left_trimmed = stop_at(a, y)
            right, right_trimmed = stop_at(b, y)
            if left is not None and right is not None and left < right:
                marked[row].append((left, right, y, left_trimmed or right_trimmed))
    return marked


def _pairs_on_axis(numbers, segs, fills, axis: str, stops=()) -> list[dict[str, Any]]:
    rows: dict[int, list[tuple[float, float, float]]] = defaultdict(list)
    cells: dict[int, list[tuple[float, float, float, float]]] = defaultdict(list)
    for x0, y0, x1, y1 in segs:
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        if dx > 0 and dy <= AXIS_SLOPE * dx:
            y = (y0 + y1) / 2
            rows[int(math.floor(y))].append((min(x0, x1), max(x0, x1), y))
        elif dx + dy > 0:
            for cell in range(int(math.floor(min(x0, x1) / 4)), int(math.floor(max(x0, x1) / 4)) + 1):
                cells[cell].append((x0, y0, x1, y1))
    fill_cells: dict[int, list[tuple[float, float, float, float]]] = defaultdict(list)
    for box in fills:
        if box[2] - box[0] <= 20 and box[3] - box[1] <= 20:          # 印になる小さな塗り（黒丸・矢じり）だけ
            for cell in range(int(math.floor(box[0] / 4)), int(math.floor(box[2] / 4)) + 1):
                fill_cells[cell].append(box)
    marked_bodies = _marked_dimension_bodies(rows, stops) if stops else {}
    out = []
    for value, cx, cy, tw, th, word in numbers:
        th = max(th, 0.5)
        best = None
        nearby = range(math.floor(cy - 2.5 * th), math.floor(cy + 2.5 * th) + 1)
        for row in nearby:
            for xa, xb, y in rows.get(row, ()):
                offset = abs(y - cy)
                if xa <= cx <= xb and offset <= 2.5 * th and (best is None or offset < best[0]):
                    best = (offset, xa, xb, y)
        if best is None:
            continue
        # 横書きの下辺、縦に回した文字の左辺が寸法線に向く。丸で両端を根拠づけられる線だけを優先する。
        facing = word["bbox"][3] if axis == "h" else word["bbox"][0]
        marked = min(((abs(y - facing), a, b, y) for row in nearby
                      for a, b, y, trimmed in marked_bodies.get(row, ())
                      if a <= cx <= b and abs(cx - (a + b) / 2) <= tw / 2
                      and (not trimmed or abs(y - best[3]) <= DIMENSION_ROW_TOL_PT)
                      and b - a >= 0.6 * tw and abs(y - facing) <= th),
                     default=None)
        if marked is not None:
            _, a, b, y = marked
            span = b - a
            ratio = value / span
            if MM_PER_PT_RANGE[0] <= ratio <= MM_PER_PT_RANGE[1]:
                line = (a, y, b, y) if axis == "h" else (y, a, y, b)
                out.append({"value": value, "span_pt": round(span, 3), "mm_per_pt": ratio, "axis": axis,
                            "text_bbox": [round(v, 2) for v in word["bbox"]],
                            "line": [round(v, 3) for v in line], "端の出どころ": "寸法線の両端の丸"})
                continue
        _offset, a, b, y = best
        changed = True
        while changed:                       # 同じ高さに続く線（寸法の連なり）を伸ばす
            changed = False
            for row in (int(math.floor(y)) - 1, int(math.floor(y)), int(math.floor(y)) + 1):
                for xa, xb, yy in rows.get(row, ()):
                    if abs(yy - y) <= DIMENSION_ROW_TOL_PT and xa <= b + th and xb >= a - th and (xa < a or xb > b):
                        a, b, changed = min(a, xa), max(b, xb), True
        tol = max(0.3 * th, 0.6)
        marks = {a, b}
        seen = set()
        for cell in range(int(math.floor((a - tol) / 4)), int(math.floor((b + tol) / 4)) + 1):
            for seg in cells.get(cell, ()):
                if seg in seen:
                    continue
                seen.add(seg)
                x0, y0, x1, y1 = seg
                low, high = min(y0, y1), max(y0, y1)
                if high < y - tol or low > y + tol:
                    continue
                if abs(y1 - y0) < 1e-9:
                    x = (x0 + x1) / 2
                elif low <= y <= high:
                    x = x0 + (x1 - x0) * (y - y0) / (y1 - y0)
                else:                                  # 線の手前で止まる印（端が線から tol の中）
                    x = x0 if abs(y0 - y) <= abs(y1 - y) else x1
                if a - tol <= x <= b + tol:
                    marks.add(x)
            for box in fill_cells.get(cell, ()):
                if box[1] - tol <= y <= box[3] + tol:
                    marks.add((box[0] + box[2]) / 2)
        marks = merge_marks(marks, max(MARK_MERGE_PT, MARK_MERGE_SHARE * th))
        left = [x for x in marks if x < cx - 0.25 * tw]
        right = [x for x in marks if x > cx + 0.25 * tw]
        if not left or not right:
            continue
        x0, x1 = max(left), min(right)
        span = x1 - x0
        if span < 0.6 * tw or span <= 0:
            continue
        ratio = value / span
        if not (MM_PER_PT_RANGE[0] <= ratio <= MM_PER_PT_RANGE[1]):
            continue
        line = (x0, y, x1, y) if axis == "h" else (y, x0, y, x1)
        out.append({"value": value, "span_pt": round(span, 3), "mm_per_pt": ratio, "axis": axis,
                    "text_bbox": [round(v, 2) for v in word["bbox"]], "line": [round(v, 3) for v in line]})
    return out


def merge_marks(marks: Iterable[float], gap: float) -> list[float]:
    """近い交わり（1 つの印が 2 本の線で描かれた形・印の太さ）を、その中ほどの 1 つの印にまとめる"""
    out: list[list[float]] = []
    for x in sorted(marks):
        if out and x - out[-1][-1] <= gap:
            out[-1].append(x)
        else:
            out.append([x])
    return [(group[0] + group[-1]) / 2 for group in out]


def _agree(value: float, reference: float) -> bool:
    return abs(value - reference) <= SCALE_AGREEMENT * reference


def fits(pair: dict[str, Any], mm_per_pt: float, tolerance_mm: float | None = None) -> bool:
    """寸法の数字が、その比で直した線の長さと合うか。tolerance_mm を渡さない時（0-5 の比の群）は、数字の 3%（D2）と
    線の長さを読む精度（SPAN_PRECISION_PT・紙の上の線の端の太さ）の大きい方。渡した時（0-7 の 20mm）はその mm ちょうど"""
    if tolerance_mm is not None:            # 0-7 の 20mm はそのまま（紙の上の精度で広げない・監査 T-V2-S0c-A 16）
        return abs(pair["value"] - pair["span_pt"] * mm_per_pt) <= tolerance_mm
    limit = SCALE_AGREEMENT * pair["value"]
    return abs(pair["value"] - pair["span_pt"] * mm_per_pt) <= max(limit, mm_per_pt * SPAN_PRECISION_PT)


def fitted_ratio(pairs: list[dict[str, Any]]) -> float:
    """数字 ＝ 比 × 線の長さ の原点を通る最小二乗（Σ数字×長さ ÷ Σ長さ²）。線の長さの読みの誤りは長さによらず
    ほぼ一定（印の太さ）なので、長い寸法線ほど比を正しく言える"""
    return sum(p["value"] * p["span_pt"] for p in pairs) / sum(p["span_pt"] ** 2 for p in pairs)


def scale_clusters(pairs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """比のそろう対の群。比は群の最小二乗（fitted_ratio・長い寸法線ほど効く）。強さは違う数字の数・対の数の順
    （表の同じ数字の繰り返しを多数にしない）"""
    seeds = sorted({round(p["mm_per_pt"], 3) for p in pairs})
    candidates = []
    for seed in seeds:
        ratio = seed
        members: list[int] = []
        for _round in range(3):
            members = [i for i, p in enumerate(pairs) if fits(p, ratio)]
            if not members:
                break
            ratio = fitted_ratio([pairs[i] for i in members])
        if members:
            candidates.append((len({pairs[i]["value"] for i in members}), len(members), ratio, members))
    candidates.sort(key=lambda c: (-c[0], -c[1], c[2]))
    groups: list[dict[str, Any]] = []
    used: set[int] = set()
    for _values, _count, ratio, members in candidates:
        free = [i for i in members if i not in used]
        if not free or any(_agree(ratio, g["mm_per_pt"]) for g in groups):
            continue
        used.update(free)
        ratio = fitted_ratio([pairs[i] for i in free])
        groups.append({"mm_per_pt": round(ratio, 5), "pairs": len(free),
                       "values": len({pairs[i]["value"] for i in free}), "members": free,
                       "longest_pt": round(max(pairs[i]["span_pt"] for i in free), 2)})
    groups.sort(key=lambda g: (-g["values"], -g["pairs"]))
    return groups


def notation_values(words: list[dict[str, Any]], page_paper: str | None, page_long_mm: float,
                    original_paper: str | None) -> list[dict[str, Any]]:
    """表記の 1/N（「1/50」「S=1:30」「A3：1/400」）を、この頁の mm/pt にする。紙の名前つきはその紙の上の縮尺
    （頁より大きい紙の縮尺は縮めた倍で直す）。紙の名前の無い表記は、図枠が元の紙を書いていれば元の紙の縮尺とみる"""
    found: dict[float, dict[str, Any]] = {}
    for word in words:
        text = unicodedata.normalize("NFKC", str(word.get("text") or "")).replace(" ", "")
        for match in SCALE_TEXT.finditer(text):
            if SLOPE_WORDS.search(text[max(0, match.start() - 6):match.start()]):
                continue
            paper = match.group(1) or original_paper or page_paper
            factor = (PAPER_LONG_SIDE_MM[paper] / page_long_mm) if paper in PAPER_LONG_SIDE_MM and page_long_mm else 1.0
            denominator = int(match.group(2))
            value = round(denominator * PT_MM * factor, 5)
            found.setdefault(value, {"mm_per_pt": value, "text": match.group(0), "paper": paper,
                                     "bbox": word.get("bbox")})
    return list(found.values())


def scale_marks(words: Iterable[dict[str, Any]], title: str | None = None) -> list[dict[str, Any]]:
    """0-4d（D66・監査 T-V2-S0c-A 14）: 図の中（と図名）の縮尺の表記。値が読めない表記（1/5・S=1/・縮尺1/?）も入れる。
    値を読めた＝0-5 が使う形（分母 2〜4 桁）。勾配（「勾配1/100」）は表記にしない。縮尺不要の印は、これが 1 つでもある図に付けない"""
    found: dict[str, dict[str, Any]] = {}
    texts = [str(w.get("text") or "") for w in words] + ([str(title)] if title else [])
    for raw_text in texts:
        text = unicodedata.normalize("NFKC", raw_text).replace(" ", "").replace("　", "").upper()
        if not text:
            continue
        hits = [(m.start(), m.group(0), m.group(1)) for m in _SCALE_MARK_HEAD.finditer(text)]
        if not hits and (m := _SCALE_MARK_ALONE.match(text)):
            hits = [(0, m.group(0), m.group(1))]
        for start, mark, rest in hits:
            if SLOPE_WORDS.search(text[max(0, start - 6):start]):
                continue
            digits = re.match(r"\d+", rest or "")
            denominator = int(digits.group(0)) if digits else None
            readable = bool(SCALE_TEXT.search(mark) and denominator and 10 <= denominator <= 9999)
            found.setdefault(mark, {"text": mark, "値を読めた": readable, "分母": denominator})
    return list(found.values())


def original_paper_of(words: list[dict[str, Any]], page_paper: str | None) -> str | None:
    """図枠に書かれた、頁と違う紙の名前（「A1：1/200 A3：1/400」の A1）。いちばん多い物"""
    from collections import Counter

    papers: Counter = Counter()
    for word in words:
        text = unicodedata.normalize("NFKC", str(word.get("text") or "")).replace(" ", "")
        for match in SCALE_TEXT.finditer(text):
            if match.group(1) and match.group(1) != page_paper:
                papers[match.group(1)] += 1
        for match in re.finditer(r"^(A[0-4])\s*[:：=]?$", text):      # 紙の名前だけの語（通り芯の YA2 などは除く）
            if match.group(1) != page_paper:
                papers[match.group(1)] += 1
    return papers.most_common(1)[0][0] if papers else None


def decide_scale(pairs: list[dict[str, Any]], notes: list[dict[str, Any]],
                 neighbours: Iterable[float] = ()) -> dict[str, Any]:
    neighbours = list(neighbours)
    """0-5 の決め方（純な関数）。戻り値 {state 確定|不明, mm_per_pt, basis, reason, candidates, cluster}
    - 多数の対（MIN_PAIRS 以上の数字）の一番多い比が、表記と 3% で合う → 確定
    - 表記が無ければ同じ頁のほかの図（neighbours）と照らす → 合えば確定
    - 対が少ない（・同じ強さの群が 2 つ）図は、表記と合う群があれば確定（寸法 1 つと表記）
    - それ以外は不明（候補つき・人に聞く 0-6）。表記だけでは決めない（D2）"""
    clusters = scale_clusters(pairs)
    note_values = [n["mm_per_pt"] for n in notes]
    candidates = [{"mm_per_pt": c["mm_per_pt"], "from": "寸法の対", "values": c["values"], "pairs": c["pairs"]}
                  for c in clusters[:3]] + [{"mm_per_pt": n["mm_per_pt"], "from": "表記", "text": n["text"]} for n in notes]
    out: dict[str, Any] = {"state": "不明", "mm_per_pt": None, "basis": None, "candidates": candidates, "cluster": None}
    top = clusters[0] if clusters else None
    tied = top is not None and len(clusters) > 1 and (clusters[1]["values"], clusters[1]["pairs"]) == (top["values"], top["pairs"])
    if top and top["values"] >= MIN_PAIRS and not tied:
        hits = [n for n in note_values if _agree(top["mm_per_pt"], n)]
        if hits:
            return {**out, "state": "確定", "mm_per_pt": top["mm_per_pt"], "basis": "寸法の対と表記", "cluster": top, "比較した比_mm_per_紙pt": hits[0],
                    "reason": f"寸法の数字 {top['values']} 種・{top['pairs']} 対の比が表記と 3% の中で合う"}
        if note_values:
            return {**out, "cluster": top,
                    "reason": f"寸法の対の比 {top['mm_per_pt']:.4g}mm/pt と表記が 3% より離れる（縮尺の取り違えの恐れ）"}
        near = [v for v in neighbours if _agree(top["mm_per_pt"], v)]
        if near:
            return {**out, "state": "確定", "mm_per_pt": top["mm_per_pt"], "basis": "寸法の対と同じ頁のほかの図",
                    "cluster": top, "比較した比_mm_per_紙pt": near[0], "reason": f"表記が無く、寸法の対 {top['values']} 種の比が同じ頁のほかの図と 3% の中で合う"}
        return {**out, "cluster": top, "reason": "表記が無く、同じ頁に照らせる図も無い（寸法の対の道だけ）"}
    if clusters and note_values:
        # ① は通り芯間の寸法 1 つと表記（設計書 0-5）。表記と合う群に、両端が通り芯の線に載る寸法が無ければ決めない
        hits = [c for c in clusters if any(_agree(c["mm_per_pt"], n) for n in note_values)]
        grid_hits = [(c, [pairs[i] for i in c["members"] if pairs[i].get("grid")]) for c in hits]
        grid_hits = [(c, g) for c, g in grid_hits if g]
        if any(not _agree(a["mm_per_pt"], b["mm_per_pt"]) for a, _ in grid_hits for b, _ in grid_hits):
            return {**out, "reason": "表記と合う通り芯間の比が複数あり競合"}
        if grid_hits:
            hit, grid = grid_hits[0]
            note = next(n for n in notes if _agree(hit["mm_per_pt"], n["mm_per_pt"]))
            return {**out, "state": "確定", "mm_per_pt": hit["mm_per_pt"], "basis": "寸法の対（少ない）と表記",
                    "cluster": hit, "比較した比_mm_per_紙pt": note["mm_per_pt"], "根拠": {"通り芯間の寸法": [p["value"] for p in grid], "表記": note.get("text")},
                    "reason": f"通り芯間の寸法 {len(grid)} 本（{'・'.join(str(p['value']) for p in grid[:3])}）の比が"
                              f"表記「{note.get('text')}」と 3% の中で合う（0-5 の ①）"}
        if hits:
            return {**out, "reason": "① を通さない: 表記と合う寸法はあるが、両端が通り芯の線に載る寸法が無い"
                                     "（通り芯間と確かめられない・2-4b で通り芯から決め直す）"}
        return {**out, "reason": "寸法の対が少なく、表記とも合わない"}
    if clusters:
        matches = [(c, v) for c in clusters for v in neighbours if _agree(c["mm_per_pt"], v)]
        if any(not _agree(a["mm_per_pt"], b["mm_per_pt"]) for a, _ in matches for b, _ in matches):
            return {**out, "reason": "同じ頁の図と合う寸法の対の比が複数あり競合"}
        if matches:
            cluster, near = matches[0]
            return {**out, "state": "確定", "mm_per_pt": cluster["mm_per_pt"], "basis": "寸法の対（少ない）と同じ頁のほかの図",
                    "cluster": cluster, "比較した比_mm_per_紙pt": near, "reason": "表記が無く、寸法の対の比が同じ頁のほかの図と 3% の中で合う"}
        return {**out, "reason": "寸法の対が少なく、表記も照らせる図も無い"}
    if note_values:
        return {**out, "reason": "寸法線と数字の対が無い（表記だけでは決めない・D2）"}
    return {**out, "reason": "寸法線と数字の対も、縮尺の表記も無い"}


# ---------------------------------------------------------------------------------------------
# 0-7 実寸化
# ---------------------------------------------------------------------------------------------
ACTUAL_MARK_MAX = 2                 # 0-7: 1 図でこの数までの合わない寸法線は、その線だけ印を付けて 9-1 の検算へ
ACTUAL_MARK_REASON = "印を付けた寸法線"


def check_actual(pairs: list[dict[str, Any]], mm_per_pt: float, *, grid_axes=None) -> dict[str, Any]:
    """0-7 の確かめ（設計書 0-7・D1）: 図の全部の寸法線（両端の印と数字の対＝根拠のある寸法線）を、直した長さと数字の差
    ACTUAL_TOLERANCE_MM ちょうどで照らす（選んだ比の群だけにしない・紙の上の精度で広げない・監査 T-V2-S0c-A 16）。
    合わない線が 1〜2 本 → その線だけ印（9-1 の検算へ）。半分以上 → 縮尺の取り違え（0-6 へ戻す）。
    3 本以上で半分未満でも、確かめた通り芯間が 3 か所以上あり全て合う時は印（C-024）。
    通り芯の根拠がまだ無い受付では従来どおり保留し、土台で再検算する。"""
    intervals = defaultdict(list)
    mismatched = []
    for pair in pairs:
        agrees = fits(pair, mm_per_pt, ACTUAL_TOLERANCE_MM)
        axes = (grid_axes or {}).get(pair.get("axis"), ())
        line = pair["line"]
        i = int(pair.get("axis") == "v")
        names = [
            [number for pos, number in axes if abs(pos - end) <= GRID_END_TOL_PT]
            for end in (line[i], line[i + 2])
        ]
        # 離れた別の数字との仮の対は、不一致の一覧に残すが、通り芯間の根拠にはしない。
        box = pair.get("text_bbox")
        cross = 1 - i
        near = box is None or min(abs(line[cross] - edge) for edge in (box[cross], box[cross + 2])) <= box[cross + 2] - box[cross]
        if near and len(names[0]) == len(names[1]) == 1 and names[0] != names[1]:
            middle = (line[i] + line[i + 2]) / 2
            centered = box is None or box[i] <= middle <= box[i + 2]
            intervals[tuple(sorted((names[0][0], names[1][0])))].append((centered, agrees))
        if not agrees:
            mismatched.append(pair)
    grid_mismatches = 0
    for readings in intervals.values():
        # 同じ区間の中央に寸法があれば、端に寄った文字との組は別の寸法の可能性がある。
        # その組も不一致一覧には残す。中央の寸法に食い違いがあれば通り芯の確認を待つ。
        centered = [agrees for is_centered, agrees in readings if is_centered]
        grid_mismatches += (centered or [agrees for _, agrees in readings]).count(False)
    back = bool(pairs) and len(mismatched) * 2 >= len(pairs)
    grid_confirmed = len(intervals) >= MIN_PAIRS and not grid_mismatches
    held = not back and len(mismatched) > ACTUAL_MARK_MAX and not grid_confirmed
    lines = [{"value": p["value"], "actual_mm": round(p["span_pt"] * mm_per_pt, 1),
              "diff_mm": round(p["span_pt"] * mm_per_pt - p["value"], 1), "line": p["line"],
              "寸法文字の範囲_紙pt": p.get("text_bbox")} for p in mismatched]
    marks = [] if held or back else [{**line, "採る値_mm": line["value"], "検算の手": "9-1"} for line in lines]
    return {"checked": len(pairs), "mismatched": len(mismatched), "back_to_question": back, "held": held,
            "tolerance_mm": ACTUAL_TOLERANCE_MM,
            "marks": marks, "保留": lines if held else [], "合わない線": lines,
            "通り芯間の寸法": {"箇所": len(intervals), "不一致": grid_mismatches},
            "通り芯間の根拠": sorted(intervals),
            "適用した決定": "C-024" if grid_confirmed and not back and len(mismatched) > ACTUAL_MARK_MAX else None,
            "result": "戻す" if back else "保留" if held else "印" if mismatched else "合う"}


def grid_index(raw: PageRaw) -> dict[str, dict[int, list[tuple[float, float, float]]]]:
    """縦の線（x ごと）と横の線（y ごと）の索引（mark_grid_pairs が使う・頁に 1 回）。値は (位置, 始まり, 終わり)"""
    index: dict[str, dict[int, list[tuple[float, float, float]]]] = {"v": defaultdict(list), "h": defaultdict(list)}
    for seg in raw.segments:
        a, b, c, d = seg[:4]
        dx, dy = abs(c - a), abs(d - b)
        if dy > 0 and dx <= AXIS_SLOPE * dy:
            at = (a + c) / 2
            index["v"][int(math.floor(at))].append((at, min(b, d), max(b, d)))
        elif dx > 0 and dy <= AXIS_SLOPE * dx:
            at = (b + d) / 2
            index["h"][int(math.floor(at))].append((at, min(a, c), max(a, c)))
    return index


def mark_grid_pairs(index: dict[str, dict[int, list[tuple[float, float, float]]]], pairs: list[dict[str, Any]],
                    box: Iterable[float]) -> int:
    """0-5 の ①（設計書「通り芯間の寸法 1 つと表記」）: 寸法線の両端が、図の箱の中で箱の GRID_LINE_SHARE 以上を
    覆う直交の線（通り芯の線。破線・一点鎖線は同じ位置の線分の和）に載る対に grid=True を付ける。数を返す。
    index は grid_index(raw)"""
    x0, y0, x1, y1 = box
    cache: dict[tuple[str, float], bool] = {}

    def on_grid(across: str, at: float) -> bool:
        key = (across, round(at, 1))
        if key not in cache:
            low, high = (y0, y1) if across == "v" else (x0, x1)
            spans = sorted((max(lo, low), min(hi, high))
                           for cell in range(int(math.floor(at - GRID_END_TOL_PT)), int(math.floor(at + GRID_END_TOL_PT)) + 1)
                           for pos, lo, hi in index[across].get(cell, ())
                           if abs(pos - at) <= GRID_END_TOL_PT and min(hi, high) > max(lo, low))
            covered, end = 0.0, None
            for lo, hi in spans:
                if end is None or lo > end:
                    covered, end = covered + hi - lo, hi
                elif hi > end:
                    covered, end = covered + hi - end, hi
            cache[key] = high > low and covered >= GRID_LINE_SHARE * (high - low)
        return cache[key]

    count = 0
    for pair in pairs:
        line = pair["line"]
        if pair["axis"] == "h":          # 横の寸法線の両端は縦の通り芯（line は x0, y, x1, y）
            grid = on_grid("v", line[0]) and on_grid("v", line[2])
        else:                            # 縦の寸法線（line は x, y0, x, y1）の両端は横の通り芯
            grid = on_grid("h", line[1]) and on_grid("h", line[3])
        pair["grid"] = grid
        count += grid
    return count


MARK_MIN_PAPER_MM = 2.0            # 端の丸の大きさ（外形の短い辺）の下限
SMALL_NAMED_MARK_MIN_PAPER_MM = 1.0 # 文字と閉じた円の両方がある場合
MARK_MAX_PAPER_MM = 30.0           # 端の丸の大きさ（外形の長い辺）の上限
MARK_MAX_ASPECT = 3.0        # 丸（長丸を含む）の縦横の比の上限
MARK_JOIN_PAPER_MM = 1.5           # 1 つの丸とみる曲線どうしの離れの上限（長丸は弧 2 つと直線 2 本）


def grid_mark_candidates(curves: Iterable[Any], words: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """端の丸（円・長丸）: 近い曲線（MARK_JOIN_PAPER_MM の中）をまとめ、外形が MARK_MIN_PAPER_MM〜MARK_MAX_PAPER_MM・縦横の比が
    MARK_MAX_ASPECT 以下の物。中の文字（中心が外形の中の語）を左から並べて持つ。戻り値は {box, center, text}（pt）"""
    join = MARK_JOIN_PAPER_MM / PT_MM
    curves = list(curves)
    boxes = []
    closed = list(_round_mark_paths(curves))
    closed_indices = {j for start, _ in closed for j in range(start, start + 4)}
    for i, c in enumerate(curves):
        if i in closed_indices:
            continue
        xs, ys = [p[0] for p in c[:4]], [p[1] for p in c[:4]]
        boxes.append([min(xs), min(ys), max(xs), max(ys)])
    groups: list[list[float]] = []
    for b in sorted(boxes):
        for g in groups:
            if b[0] <= g[2] + join and b[2] >= g[0] - join and b[1] <= g[3] + join and b[3] >= g[1] - join:
                g[:] = [min(g[0], b[0]), min(g[1], b[1]), max(g[2], b[2]), max(g[3], b[3])]
                break
        else:
            groups.append(list(b))
    out = []
    for g in sorted([*groups, *(list(box) for _, box in closed)]):
        w, h = (g[2] - g[0]) * PT_MM, (g[3] - g[1]) * PT_MM
        if min(w, h) < MARK_MIN_PAPER_MM or max(w, h) > MARK_MAX_PAPER_MM or max(w, h) > MARK_MAX_ASPECT * min(w, h):
            continue
        inside = sorted((wd for wd in words
                         if g[0] <= (wd["bbox"][0] + wd["bbox"][2]) / 2 <= g[2]
                         and g[1] <= (wd["bbox"][1] + wd["bbox"][3]) / 2 <= g[3]), key=lambda wd: wd["bbox"][0])
        out.append({"box": g, "center": ((g[0] + g[2]) / 2, (g[1] + g[3]) / 2),
                    "text": "".join(wd["text"] for wd in inside), "words": len(inside)})
    for _, (a, b, c, d) in closed:
        diameter = min(c - a, d - b) * PT_MM
        if not SMALL_NAMED_MARK_MIN_PAPER_MM <= diameter < MARK_MIN_PAPER_MM:
            continue
        inside = _words_in(words, (a, b, c, d))
        labels = [w["text"] for w in inside
                  if re.fullmatch(r"[A-Za-z]{1,3}\d{1,3}(?:[a-z]|['’′]+)?|[A-Za-z]", w["text"])]
        if len(labels) == 1:
            out.append({"box": [a, b, c, d], "center": ((a + c) / 2, (b + d) / 2),
                        "text": labels[0], "words": len(inside), "小径": True})
    return out



def grid_mark_evidence(marks: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"範囲_紙pt": m["box"], "中心_紙pt": m["center"], "文字": m["text"], "語数": m["words"],
             **({"小径": True} if m.get("小径") else {})} for m in marks]


DASH_FRAGMENT_MIN_COUNT = 5
DASH_FRAGMENT_MAX_PT = 12.0
DASH_FRAGMENT_COORD_PT = 0.06
DASH_FRAGMENT_LENGTH_RATIO = 0.10
DASH_FRAGMENT_ANGLE_DEG = 0.01


def _dash_end_fragments(pieces, runs):
    """同じ間隔で続く端の線片を拾い、別の列ともつながる線片は保留する。"""
    occupied = {i for start, stop, _ in runs for i in range(start, stop)}
    candidates = defaultdict(list)
    tails = []
    for start, stop, pattern in runs:
        first = pieces[start][2]
        length, gap = pattern
        tolerance = max(DASH_FRAGMENT_COORD_PT, gap * DASH_FRAGMENT_LENGTH_RATIO)
        for edge, direction in ((start, -1), (stop - 1, 1)):
            trail = []
            current = edge
            other = current + direction
            while 0 <= other < len(pieces) and other not in occupied:
                lo, hi, index = pieces[other]
                if direction < 0:
                    measured = pieces[current][0] - hi
                else:
                    measured = lo - pieces[current][1]
                if abs(measured - gap) > tolerance or hi - lo > length + gap:
                    break
                trail.append(index)
                candidates[index].append(first)
                current, other = other, other + direction
            tails.append((first, pattern, trail))
    additions = {}
    for first, pattern, trail in tails:
        for index in trail:
            if len(candidates[index]) != 1:
                break
            additions[index] = (pattern, first)
    for index in candidates.keys() - additions.keys():
        additions[index] = (None, index)
    return additions


def fragment_dash_patterns(segments, *, diagonal_only=False, extend_ends=False):
    """同色・同じ太さ・同一直線上の短線が、長さも間隔も等しく続く場合の模様。"""
    groups = defaultdict(list)
    for i, (x0, y0, x1, y1, width, dashed, color) in enumerate(segments):
        if dashed:
            continue
        coordinates = (
            (x0, x1, y0, y1, "h"), (y0, y1, x0, x1, "v")
        )
        if diagonal_only:
            dx, dy = x1 - x0, y1 - y0
            if min(abs(dx), abs(dy)) <= DASH_FRAGMENT_COORD_PT or math.hypot(dx, dy) > DASH_FRAGMENT_MAX_PT:
                continue
            degree = math.degrees(math.atan2(dy, dx)) % 180
            bearing = round(degree / DASH_FRAGMENT_ANGLE_DEG)
            t = math.radians(bearing * DASH_FRAGMENT_ANGLE_DEG)
            c, s = math.cos(t), math.sin(t)
            coordinates = ((c * x0 + s * y0, c * x1 + s * y1, c * y0 - s * x0, c * y1 - s * x1, bearing),)
        for start, end, cross0, cross1, axis in coordinates:
            length = abs(end - start)
            if DASH_FRAGMENT_COORD_PT < length <= DASH_FRAGMENT_MAX_PT and abs(cross1 - cross0) <= DASH_FRAGMENT_COORD_PT:
                key = (axis, round((cross0 + cross1) / (2 * DASH_FRAGMENT_COORD_PT)), width, color)
                groups[key].append((min(start, end), max(start, end), i))
    patterns = {}
    for pieces in groups.values():
        if len(pieces) < DASH_FRAGMENT_MIN_COUNT:
            continue
        pieces.sort()
        start = 0
        expected_gap = None
        runs = []
        for j in range(1, len(pieces) + 1):
            length = pieces[start][1] - pieces[start][0]
            if j < len(pieces):
                lo, hi, _ = pieces[j]
                gap = lo - pieces[j - 1][1]
                length_ok = abs(hi - lo - length) <= max(DASH_FRAGMENT_COORD_PT, length * DASH_FRAGMENT_LENGTH_RATIO)
                gap_ok = DASH_FRAGMENT_COORD_PT < gap <= DASH_FRAGMENT_MAX_PT and (
                    expected_gap is None or abs(gap - expected_gap) <= max(
                        DASH_FRAGMENT_COORD_PT, expected_gap * DASH_FRAGMENT_LENGTH_RATIO
                    )
                )
                if length_ok and gap_ok:
                    expected_gap = gap if expected_gap is None else expected_gap
                    continue
            if j - start >= DASH_FRAGMENT_MIN_COUNT:
                pattern = round(length, 3), round(expected_gap, 3)
                for _, _, index in pieces[start:j]:
                    patterns[index] = (pattern, pieces[start][2])
                runs.append((start, j, pattern))
            start, expected_gap = j, None
        if extend_ends and runs:
            patterns.update(_dash_end_fragments(pieces, runs))
    return patterns


def to_actual(raw: PageRaw, box: tuple[float, float, float, float] | None, mm_per_pt: float,
              outside_of: Iterable[Any] | None = None, owners: dict[str, list[Any]] | None = None,
              owner: str | None = None) -> dict[str, Any]:
    """図の範囲（pt）の中の線・塗り・文字を実寸 mm にする（原点は頁の左上・仮置き 0-8）。
    outside_of を渡すと、その範囲のどれにも入らない物（頁の塊「図の外」）。
    owners（page_figures の 1 つだけの持ち主・線 segments／塗り fills／文字 words の並び）を渡すと、
    持ち主が owner の物だけ（重なる箱で同じ線を 2 つの図に入れない・監査 T-V2-S1-A 4。owner=None は図の外）"""
    others = [b for b in (outside_of or []) if b]

    def inside(x: float, y: float) -> bool:
        if outside_of is not None:
            return not any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in others)
        return box is None or (box[0] <= x <= box[2] and box[1] <= y <= box[3])

    def keep(kind: str, i: int, x: float, y: float) -> bool:
        if owners is not None and kind in owners:
            return owners[kind][i] == owner
        return inside(x, y)

    k = mm_per_pt
    lines = []
    line_styles = []
    if raw.fragment_patterns is None:
        raw.fragment_patterns = fragment_dash_patterns(raw.segments)
    for i, s in enumerate(raw.segments):
        if not keep("segments", i, (s[0] + s[2]) / 2, (s[1] + s[3]) / 2):
            continue
        if pattern := raw.line_dashes.get(i):
            line_styles.append({"線の番号": len(lines), "種類": stroke_kind(pattern), "模様_紙pt": list(pattern)})
        fragment = raw.fragment_patterns.get(i)
        if fragment:
            line_styles.append({"線の番号": len(lines), "種類": "破線", "模様_紙pt": list(fragment[0]),
                                "出どころ": "等間隔の線片"})
        lines.append([round(v * k, 1) for v in s[:4]] + [round(s[4] * PT_MM, 3), s[5] or bool(fragment), s[6]])
    fills = [{"points": [[round(x * k, 1), round(y * k, 1)] for x, y in f[2]], "color": f[1]}
             for i, f in enumerate(raw.fills) if keep("fills", i, (f[0][0] + f[0][2]) / 2, (f[0][1] + f[0][3]) / 2)]
    texts = [{"text": w["text"], "bbox_mm": [round(v * k, 1) for v in w["bbox"]], "dir": w["dir"],
              "dir_source": w.get("dir_source") or DIR_FROM_BOX, "size_mm": round(w["size"] * PT_MM, 2)}
             for i, w in enumerate(raw.words) if keep("words", i, (w["bbox"][0] + w["bbox"][2]) / 2,
                                                       (w["bbox"][1] + w["bbox"][3]) / 2)]
    # 曲線は制御点のまま（始点・制御点 2 つ・終点）・白の塗りは消しの面の恐れとして別に（監査 T-V2-S0c-A 12）
    curves = [{"points": [[round(x * k, 1), round(y * k, 1)] for x, y in c[:4]], "width_mm": round(c[4] * PT_MM, 3),
               "dashed": c[5], "color": c[6]}
              for i, c in enumerate(raw.curves) if keep("curves", i, (c[0][0] + c[3][0]) / 2, (c[0][1] + c[3][1]) / 2)]
    masks = [{"points": [[round(x * k, 1), round(y * k, 1)] for x, y in f[2]], "color": f[1]}
             for i, f in enumerate(raw.masks) if keep("masks", i, (f[0][0] + f[0][2]) / 2, (f[0][1] + f[0][3]) / 2)]
    paper_curves = [[(x / k, y / k) for x, y in curve["points"]] for curve in curves]
    paper_words = [{"text": word["text"], "bbox": [v / k for v in word["bbox_mm"]]} for word in texts] if curves else []
    marks = grid_mark_evidence(grid_mark_candidates(paper_curves, paper_words))
    return {"lines": lines, "fills": fills, "texts": texts, "curves": curves, "masks": masks,
            "line_styles": line_styles, "grid_marks": marks}


# ---------------------------------------------------------------------------------------------
# 0-9 唯一の正（D3）
# ---------------------------------------------------------------------------------------------
def save_truth(truth: dict[str, Any], directory: Path, writer: Callable[[Path, bytes], None] | None = None) -> dict[str, Any]:
    """実寸のデータを 1 つだけ保存する（指紋ごとの名前・置き換えは一時のファイルから入れ替え）。
    失敗したら同じデータで 1 度だけ保存し直し、それでも失敗したら S0Stop（全体を止める）"""
    payload = gzip.compress(json.dumps(truth, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), mtime=0)
    digest = hashlib.sha256(payload).hexdigest()
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"s0-truth-{truth['source_sha256'][:16]}.json.gz"

    def write(path: Path, data: bytes) -> None:
        temp = path.with_suffix(path.suffix + ".tmp")
        temp.write_bytes(data)
        os.replace(temp, path)

    write_once = writer or write
    last: Exception | None = None
    for _attempt in range(2):
        try:
            write_once(target, payload)
            if hashlib.sha256(target.read_bytes()).hexdigest() == digest:
                return {"path": str(target), "sha256": digest, "bytes": len(payload)}
            last = OSError("保存した中身の指紋が合わない")
        except OSError as exc:
            last = exc
    raise S0Stop(f"唯一の正を保存できない（{last}）")


def decode_truth(compressed: bytes) -> dict[str, Any]:
    return json.loads(gzip.decompress(compressed).decode("utf-8"))


def load_truth(path: Path) -> dict[str, Any]:
    return decode_truth(Path(path).read_bytes())


def export_check_pdf(truth: dict[str, Any], page: int, out_path: Path, background_png: bytes | None = None) -> Path:
    """確認用の PDF（D3）。唯一の正の実寸の線を、図ごとの縮尺で頁の上に戻して描く（元の頁の画像があれば下に敷く）。
    PDF は書き出す物で、直すのは唯一の正の側"""
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    entry = next(p for p in truth["pages"] if p["page"] == page)
    width, height = entry["size_pt"]
    pdf = canvas.Canvas(str(out_path), pagesize=(width, height))
    if background_png:
        pdf.drawImage(ImageReader(io.BytesIO(background_png)), 0, 0, width=width, height=height)
    for figure in entry.get("figures") or []:
        k = figure.get("mm_per_pt")
        if not k:
            continue
        pdf.setStrokeColorRGB(0.85, 0.1, 0.1)
        for x0, y0, x1, y1, *_rest in figure["data"]["lines"]:
            pdf.line(x0 / k, height - y0 / k, x1 / k, height - y1 / k)
        if figure.get("bbox_pt"):
            bx = figure["bbox_pt"]
            pdf.setFillColorRGB(0.85, 0.1, 0.1)
            pdf.drawString(bx[0] + 2, height - bx[1] - 9, f"{figure['number']} 1/{figure.get('scale_on_page')}")
    pdf.showPage()
    pdf.save()
    return out_path


# ---------------------------------------------------------------------------------------------
# 図の範囲（頁の中の図の検出を使う）・S0 の全体
# ---------------------------------------------------------------------------------------------
def default_figure_finder(pdf_path: Path, page: int, words: list[dict[str, Any]]) -> dict[str, Any]:
    from src.services.reading.figures import figures_on_page

    return figures_on_page(pdf_path, page, words)


def default_word_reader(content: bytes, pages: int) -> dict[int, list[dict[str, Any]]]:
    from src.services.watches.drawing_words import document_words

    return document_words(content, pages)


def _figure_boxes(found: dict[str, Any], size: tuple[float, float]) -> tuple[list[dict[str, Any]], str | None]:
    """図の検出の結果から、範囲の分かる図（pt）。検出できない頁は頁全体を 1 つの図にする（理由つき）"""
    figures = [f for f in (found.get("figures") or []) if f.get("bbox")]
    if found.get("status") == "ok" and figures:
        return [{"bbox": tuple(f["bbox"]), "kind": f.get("kind"), "title": f.get("title"),
                 "title_bbox": f.get("title_bbox")} for f in figures], None
    reason = found.get("reason") or "頁の中に図の塊が見つからない"
    return [{"bbox": (0.0, 0.0, size[0], size[1]), "kind": "page", "title": None, "title_bbox": None}], reason


def _words_in(words: list[dict[str, Any]], box: tuple[float, float, float, float], margin: float = 0.0):
    return [w for w in words if box[0] - margin <= (w["bbox"][0] + w["bbox"][2]) / 2 <= box[2] + margin
            and box[1] - margin <= (w["bbox"][1] + w["bbox"][3]) / 2 <= box[3] + margin]


def block_kind(content: dict[str, Any], pairs: list[dict[str, Any]], own_notes: list[dict[str, Any]],
               kind: str | None) -> str | None:
    """0-4c の ③（D56）: 線の図を持たない塊の種類（文字だけ・表記だけ・表の罫線だけ）。線の図なら None。
    - 寸法の対がある塊は線の図
    - 線の無い塊は、表記だけ（文字が BLOCK_NOTE_WORDS 以下で縮尺の表記を持つ）か文字だけ（題が図の名でも）
    - 縦横でない線（斜め・曲線のかけら）が BLOCK_DRAWING_MIN 本と全体の BLOCK_DRAWING_SHARE を超えれば線の図
    - 縦横の線だけの塊は、図の題（伏図・断面図など）か図の中の縮尺の表記があるか、升に入る文字が罫線の
      BLOCK_TABLE_WORDS_SHARE 未満なら線の図、それ以外は表の罫線だけ"""
    if pairs:
        return None
    if content["lines"] == 0:
        return "表記だけ" if own_notes and content["words"] <= BLOCK_NOTE_WORDS else "文字だけ"
    if content["drawing_lines"] > max(BLOCK_DRAWING_MIN, BLOCK_DRAWING_SHARE * content["lines"]):
        return None
    if kind in DRAWING_KINDS or own_notes or content["words"] < BLOCK_TABLE_WORDS_SHARE * content["lines"]:
        return None
    return "表の罫線だけ"


def _area(box: Iterable[float]) -> float:
    x0, y0, x1, y1 = box
    return max(x1 - x0, 0.0) * max(y1 - y0, 0.0)


def _axis_aligned(segment) -> bool:
    dx, dy = abs(segment[2] - segment[0]), abs(segment[3] - segment[1])
    return dx <= AXIS_SLOPE * dy or dy <= AXIS_SLOPE * dx


def _centre_in(box, x: float, y: float) -> bool:
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def region_content(raw: PageRaw, box: tuple[float, float, float, float]) -> dict[str, Any]:
    """塊の中の線（中点で数える）・縦横でない線・文字の数"""
    segments = [s for s in raw.segments if _centre_in(box, (s[0] + s[2]) / 2, (s[1] + s[3]) / 2)]
    return {"lines": len(segments), "drawing_lines": sum(1 for s in segments if not _axis_aligned(s)),
            "words": len(_words_in(raw.words, box))}


def _box_distance(a, b) -> float:
    dx = max(b[0] - a[2], a[0] - b[2], 0.0)
    dy = max(b[1] - a[3], a[1] - b[3], 0.0)
    return (dx * dx + dy * dy) ** 0.5


def _page_annotation(figure, words, content, pairs, title_block):
    """図の寸法を持たない領域だけ、文字と描画の根拠で付記として扱う。"""
    if pairs:
        return None
    if title_block["範囲_pt"] and _box_distance(figure["bbox"], title_block["範囲_pt"]) == 0:
        from src.services.harness_v2 import s1_page_roles as s1

        fields = {kind for w in words if (kind := s1._label_kind(w["text"]))}
        if len(fields) >= TITLE_BLOCK_MIN_FIELDS and fields & {"図名", "縮尺", "図番"}:
            return "表題欄"
    if figure.get("title"):
        return None
    labels = {unicodedata.normalize("NFKC", str(w["text"])).strip() for w in words}
    if labels and labels <= {"X", "Y", "X軸", "Y軸", "0", "O"} and labels & {"X", "X軸"} and labels & {"Y", "Y軸"}:
        return "座標記号"
    if "凡例" in labels and not scale_marks(words):
        return "凡例"
    if content["lines"] <= ANNOTATION_FRAME_MAX and not content["drawing_lines"] and not scale_marks(words):
        if any(label.endswith("注記") for label in labels):
            return "注記"
    return None


def scale_question_groups(figures: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """0-6（D56）: 決まらない線の図を、同じ頁の中で同じ表記ごと（図の中の表記・表題欄の表記・表記なし）にまとめる。
    1 つの組に 1 問。denominator は問いに出す縮尺の案（表記の 1/N。表記が無ければ一番強い寸法の組・無ければ None）"""
    groups: dict[tuple, dict[str, Any]] = {}
    for figure in figures:
        if figure["decision"]["state"] != "不明":
            continue
        clusters = scale_clusters(figure["pairs"])
        measured = clusters[0]["mm_per_pt"] if clusters else None
        if figure["own_notes"]:
            key = ("図の中", tuple(sorted(round(n["mm_per_pt"], 3) for n in figure["own_notes"])))
            proposal, text = figure["own_notes"][0]["mm_per_pt"], figure["own_notes"][0]["text"]
        elif figure["sheet_notes"]:
            key = ("表題欄", tuple(sorted(round(n["mm_per_pt"], 3) for n in figure["sheet_notes"])))
            proposal, text = figure["sheet_notes"][0]["mm_per_pt"], figure["sheet_notes"][0]["text"]
        else:
            key, text = ("表記なし",), None
            proposal = measured
        notation_key = key
        if text is None or (measured and not _agree(measured, proposal)):
            key += (round(measured / PT_MM) if measured else None,)
        group = groups.setdefault(key, {"key": key, "notation_key": notation_key,
                                        "notation": text, "figures": [],
                                        "denominator": round(proposal / PT_MM) if proposal else None})
        group["figures"].append(figure)
    return list(groups.values())


def defer_groups(figures: list[dict[str, Any]], base: str, page_label: str) -> list[dict[str, Any]]:
    """0-6（D67・D69・D56）: 後回しの図を、頁ごと・同じ表記ごとの組（1 組 1 問の案）にする。組の名前と案は図の
    deferred にも付ける。縮尺不要の図で決まらない図（no_scale の「戻した時の後回し」）も別の組（-r）にしておく:
    S1 の 1-3b で数量に使う図に戻った時に、その組で後回しになる（組の無い後回しを作らない・監査 T-V2-S0c-A 19）"""
    plans: list[dict[str, Any]] = []
    sets = (("g", [f for f in figures if f.get("deferred")], lambda f: f["deferred"], False),
            ("r", [f for f in figures if (f.get("no_scale") or {}).get("戻した時の後回し")],
             lambda f: f["no_scale"]["戻した時の後回し"], True))
    for prefix, members_of_set, plan_of, restored in sets:
        indices, divisions = {}, Counter()
        for group in scale_question_groups(members_of_set):
            key = group["notation_key"]
            index = indices.setdefault(key, len(indices) + 1)
            divisions[key] += 1
            suffix = f"-part{divisions[key]}" if divisions[key] > 1 else ""
            members = group["figures"]
            names = "・".join(str(f["index"]) for f in members)
            if group["denominator"]:
                ask = (f"{page_label} の 図 {len(members)} 枚（図 {names}）は 1/{group['denominator']} でよいですか"
                       "（違えば、この頁の上で 1/いくつか）")
            else:
                ask = f"{page_label} の 図 {len(members)} 枚（図 {names}）の縮尺を教えてください（この頁の上で 1/いくつか）"
            candidates = list(dict.fromkeys(f"1/{round(c['mm_per_pt'] / PT_MM)}（{c['from']}）"
                                            for f in members for c in f["decision"]["candidates"]))
            plan = {"組": f"Q-{base}-scale-{prefix}{index}{suffix}", "図": [f["number"] for f in members], "案": group["denominator"],
                    "問いの案": ask, "候補": candidates,
                    "聞く時": ("S1 の 1-3b で数量に使う図に戻り、S2 の 2-4b でも決まらなかった時だけ" if restored
                             else "S2 の 2-4b でも決まらなかった時だけ"),
                    "縮尺不要から戻した時だけ": restored,
                    # 縮尺の数のほかの答え（0-4d の ②・D41）: 辞書に無い言い回しの模式図は、人が「縮尺の要らない図」と答えると
                    # その言い回しが辞書の確定の行になる（answer_no_scale）
                    "ほかの答え": [NO_SCALE_ANSWER]}
            plans.append(plan)
            for f in members:
                plan_of(f)["組"] = plan["組"]
                plan_of(f)["案"] = group["denominator"]
    return plans


def _distinct_scales(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """表記を 3% で合う物ごとに 1 つにする（「A1：1/200 A3：1/400」は縮めた倍で直すと同じ 1 つ）"""
    out: list[dict[str, Any]] = []
    for note in notes:
        if not any(_agree(note["mm_per_pt"], o["mm_per_pt"]) for o in out):
            out.append(note)
    return out


def title_block_scale(raw: PageRaw, paper: str | None, page_long_mm: float, original: str | None) -> dict[str, Any]:
    """0-5 の ③ の表題欄の縮尺（D25・D56・監査 T-V2-S1-A 5）。表題欄は S1 の 1-1 と同じ探し方（見出しの欄を
    右下 → 四隅 → 下端・右端）で 1 つだけ選び、「縮尺」の見出しの値（無ければ表題欄の範囲の中の表記）だけを採る。
    状態: 一つ（3% で合う 1 つの比）／競合（違う比が 2 つ以上・③ に使わない）／無い（表題欄に縮尺が無い）／表題欄が無い"""
    from src.services.harness_v2 import s1_page_roles as s1

    width, height = raw.size
    words = [{"text": w["text"], "bbox_2d": [w["bbox"][0] / width, w["bbox"][1] / height,
                                             w["bbox"][2] / width, w["bbox"][3] / height]} for w in raw.words]
    found = s1.title_fields(s1._boxes(words, raw.size), raw.size)
    area = found["area_pt"]
    if not area:
        return {"状態": "表題欄が無い", "範囲_pt": None, "欄": None, "notes": [], "図名の語": [], "縮尺の語": [],
                "理由": "表題欄の見出し（図名・図番・縮尺など）が頁の隅にも端の帯にも無い"}
    words_of = {"図名の語": list(found["parts"].get("図名") or []), "縮尺の語": list(found["parts"].get("縮尺") or [])}
    area = [round(v, 2) for v in area]
    if found["parts"].get("縮尺"):
        # 紙の名前だけの語（「A1」「A3：」）は次の縮尺の語に付ける（「A1 1/200 A3 1/400」の 1/400 に A1 の倍を掛けない）
        texts, pending = [], None
        for text in found["parts"]["縮尺"]:
            key = unicodedata.normalize("NFKC", str(text)).replace(" ", "")
            if m := re.fullmatch(r"(A[0-4])[:：=]?", key):
                pending = m.group(1)
                continue
            texts.append(f"{pending}:{key}" if pending and SCALE_TEXT.search(key) and not SCALE_TEXT.search(key).group(1)
                         else key)
            pending = None
        notes = notation_values([{"text": t, "bbox": area} for t in texts], paper, page_long_mm, original)
        where = "縮尺の欄"
    else:
        notes = notation_values(_words_in(raw.words, tuple(area), margin=2.0), paper, page_long_mm, original)
        where = "表題欄の範囲"
    distinct = _distinct_scales(notes)
    shown = "・".join(f"1/{round(n['mm_per_pt'] / PT_MM)}" for n in distinct)
    if not distinct:
        return {"状態": "無い", "範囲_pt": area, "欄": where, "notes": [], **words_of,
                "理由": f"表題欄（{where}）に縮尺の表記が無い"}
    if len(distinct) > 1:
        return {"状態": "競合", "範囲_pt": area, "欄": where, "notes": distinct, **words_of,
                "理由": f"表題欄（{where}）の縮尺が {len(distinct)} つ（{shown}）あり、どれがこの図か決められない"}
    return {"状態": "一つ", "範囲_pt": area, "欄": where, "notes": distinct, **words_of,
            "理由": f"表題欄（{where}）の縮尺 {shown}"}


def region_owners(raw: PageRaw, regions: list[tuple[Any, Any]],
                  points: Iterable[tuple[float, float]] = ()) -> tuple[dict[str, list[Any]], list[dict[str, Any]]]:
    """0-4c の確かめ（監査 T-V2-S1-A 4）: 線・塗り・文字を、中心が入る一番小さい箱（同じ広さなら先の箱）の
    1 つだけに入れる。戻り値 (owners, overlaps)。owners は種類ごとの持ち主の番号の並び（どれにも入らない物は None）。
    points（寸法の数字の中心など）を渡すと owners["points"] に同じ決まりの持ち主を入れる。
    owners["tied"] は種類ごとの「同じ広さの箱が 2 つ以上重なり、持ち主が 1 つに決まらない」印（縮尺の根拠に使わない・
    監査 T-V2-S0c-A 2）。overlaps は 2 つ以上の箱に入る物があった箱の組ごとの {図, 入れた先, 重なる範囲_pt, 線, 文字, 決まらない}"""
    order = sorted(range(len(regions)), key=lambda i: (_area(regions[i][1]), i))
    pairs: dict[tuple[int, int], dict[str, int]] = {}
    tied: dict[str, list[bool]] = {"segments": [], "fills": [], "words": [], "points": [], "curves": [], "masks": []}

    def owner_of(kind: str, store: str, x: float, y: float) -> Any:
        hits = [i for i in order if _centre_in(regions[i][1], x, y)]
        tie = len(hits) > 1 and abs(_area(regions[hits[0]][1]) - _area(regions[hits[1]][1])) <= 1e-6
        tied[store].append(tie)
        for other in hits[1:]:
            counts = pairs.setdefault((hits[0], other), {"線": 0, "文字": 0, "塗り": 0, "点": 0, "決まらない": 0})
            counts[kind] += 1
            counts["決まらない"] += 1 if tie else 0
        return regions[hits[0]][0] if hits else None

    owners = {"segments": [owner_of("線", "segments", (s[0] + s[2]) / 2, (s[1] + s[3]) / 2) for s in raw.segments],
              "fills": [owner_of("塗り", "fills", (f[0][0] + f[0][2]) / 2, (f[0][1] + f[0][3]) / 2) for f in raw.fills],
              "words": [owner_of("文字", "words", (w["bbox"][0] + w["bbox"][2]) / 2, (w["bbox"][1] + w["bbox"][3]) / 2)
                        for w in raw.words],
              "points": [owner_of("点", "points", x, y) for x, y in points]}
    owners["curves"] = [owner_of("線", "curves", (c[0][0] + c[3][0]) / 2, (c[0][1] + c[3][1]) / 2) for c in raw.curves]
    owners["masks"] = [owner_of("塗り", "masks", (f[0][0] + f[0][2]) / 2, (f[0][1] + f[0][3]) / 2) for f in raw.masks]
    owners["tied"] = tied
    overlaps = []
    for (a, b), counts in pairs.items():
        ba, bb = regions[a][1], regions[b][1]
        counts = {k: v for k, v in counts.items() if k != "点"}
        overlaps.append({"図": [regions[a][0], regions[b][0]], "入れた先": regions[a][0],
                         "重なる範囲_pt": [round(max(ba[0], bb[0]), 2), round(max(ba[1], bb[1]), 2),
                                        round(min(ba[2], bb[2]), 2), round(min(ba[3], bb[3]), 2)], **counts})
    return owners, overlaps


def _rename_owners(owners: dict[str, Any], overlaps: list[dict[str, Any]],
                   names: dict[Any, str]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """region_owners の持ち主（index）を番号（-f・-b）に置き換える"""
    out = {k: [names.get(v) if v is not None else None for v in values] for k, values in owners.items() if k != "tied"}
    out["tied"] = owners["tied"]
    return out, [{**o, "図": [names[o["図"][0]], names[o["図"][1]]], "入れた先": names[o["入れた先"]]} for o in overlaps]


def page_owners(raw: PageRaw, page_truth: dict[str, Any], points=()) -> dict[str, Any]:
    """保存した頁の図と塊（番号の末尾の index の順）から、page_figures と同じ持ち主を作り直す（答えの後の実寸化・
    監査 T-V2-S0c-A 3）"""
    regions = []
    for item in list(page_truth.get("figures") or []) + list(page_truth.get("blocks") or []):
        m = re.search(r"-[fb](\d+)$", str(item.get("number") or ""))
        if m and item.get("bbox_pt") and int(m.group(1)) > 0:
            regions.append((int(m.group(1)), item["number"], tuple(item["bbox_pt"])))
    regions.sort()
    owners, _ = region_owners(raw, [(number, box) for _index, number, box in regions], points=points)
    return owners


def dimension_points(pairs):
    for pair in pairs:
        x0, y0, x1, y1 = pair["text_bbox"]
        ax, ay, bx, by = pair["line"]
        yield (x0 + x1) / 2, (y0 + y1) / 2
        yield ax, ay
        yield bx, by


def owned_dimensions(pairs, owners):
    """寸法の文字と線の両端が、同じ一意の図に属する対だけを照合に使う。"""
    by_owner, held = defaultdict(list), Counter()
    for i, pair in enumerate(pairs):
        start = i * 3
        text, left, right = owners["points"][start:start + 3]
        if text is None:
            continue
        if text == left == right and not any(owners["tied"]["points"][start:start + 3]):
            by_owner[text].append(pair)
        else:
            held[text] += 1
    return by_owner, held


KEYPLAN_PART_CHARS = 6               # 0-4c ④: 2 語に割れたキープランの語（「KEY」「PLAN」）とみる、1 語の文字の数の上限


def _split_label_pairs(words: list[dict[str, Any]]) -> list[tuple[str, list[float]]]:
    """同じ行で隣り合う短い 2 語（KEYPLAN_PART_CHARS 以下・すき間が字の高さの 3 倍以下）をつないだ語と位置。
    長い注記の文どうしをつないで「…位置」＋「図５」を「位置図」と読まない"""
    short = sorted((w for w in words if len(str(w["text"]).strip()) <= KEYPLAN_PART_CHARS),
                   key=lambda w: ((w["bbox"][1] + w["bbox"][3]) / 2, w["bbox"][0]))
    out = []
    for a in short:
        h = max(a["bbox"][3] - a["bbox"][1], 0.1)
        for b in short:
            gap = b["bbox"][0] - a["bbox"][2]
            if b is not a and -0.2 * h <= gap <= 3.0 * h \
                    and abs((a["bbox"][1] + a["bbox"][3]) / 2 - (b["bbox"][1] + b["bbox"][3]) / 2) <= 0.5 * h:
                out.append((str(a["text"]) + str(b["text"]),
                            [a["bbox"][0], min(a["bbox"][1], b["bbox"][1]), b["bbox"][2], max(a["bbox"][3], b["bbox"][3])]))
    return out


def page_figures(raw: PageRaw, figures: list[dict[str, Any]], paper: str | None, number_prefix: str,
                 no_scale_db: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """0-4c〜0-7 の 1 頁分（D56）。図の検出の塊を、線の図と文・表の塊に分け（0-4c）、線の図ごとに縮尺を決める
    （0-5 の寸法の対・① 寸法 1 つと表記・同じ頁のほかの図・② 同じ表記の決まった図・③ 表題欄の縮尺と決まった図）。
    続けて 0-4d（縮尺の要らない図の印・no_scale_db は同義語のデータベースの行・既定は s1_synonyms.json）と、
    0-6 の後回し（数量に使う図で決まらない図に、0-5 の道ごとの足りなかった物を付ける・D67・D69）。
    戻り値 {figures（線の図）, blocks（文・表の塊）, outside（どの塊にも入らない線と文字）, titles, oversplit}"""
    pairs = dimension_pairs(raw)
    page_long_mm = max(raw.size) * PT_MM
    original = original_paper_of(raw.words, paper)
    title_block = title_block_scale(raw, paper, page_long_mm, original)
    # 0-4c の一意の所属を、縮尺を決める前に決める（監査 T-V2-S0c-A 2）: 線・文字・寸法の数字を、中心が入る一番小さい箱の
    # 1 つだけに入れ、寸法の対と表記はその持ち主の図だけが使う（重なる箱で、片方の寸法で別の図まで確定させない）。
    # 同じ広さの箱が重なって持ち主が決まらない数字・文字は、どの図の縮尺の根拠にも使わず、触れた図を保留にする
    by_index, raw_overlaps = region_owners(raw, [(i, f["bbox"]) for i, f in enumerate(figures, 1)],
                                           points=dimension_points(pairs))
    word_owner = {id(w): (o, t) for w, o, t in zip(raw.words, by_index["words"], by_index["tied"]["words"])}
    pairs_by_owner, held_pairs = owned_dimensions(pairs, by_index)
    segments_by_owner = defaultdict(list)
    for segment, owner in zip(raw.segments, by_index["segments"]):
        segments_by_owner[owner].append(segment)
    inside_any = set()
    out: list[dict[str, Any]] = []
    blocks: list[dict[str, Any]] = []
    for index, figure in enumerate(figures, 1):
        box = figure["bbox"]
        mine = [dict(p) for p in pairs_by_owner[index]]
        own_words = [w for w in raw.words if word_owner[id(w)] == (index, False)]
        held = held_pairs[index] + sum(1 for w in raw.words if word_owner[id(w)] == (index, True))
        title_words: list[str] = []
        if figure.get("title_bbox"):
            tb = figure["title_bbox"]
            # 図名の帯の文字は、どの箱にも入らない文字か、この図の文字だけ（ほかの図の表記を借りない）
            strip = [w for w in _words_in(raw.words, (tb[0], tb[1], tb[2] + (tb[3] - tb[1]) * 12, tb[3]), margin=2.0)
                     if word_owner[id(w)][0] in (None, index) and not word_owner[id(w)][1]]
            seen = {id(w) for w in own_words}
            own_words += [w for w in strip if id(w) not in seen]
            title_words = [str(w["text"]) for w in strip]
        inside_any.update(id(w) for w in own_words)
        inside_any.update(id(w) for w in raw.words if word_owner[id(w)][0] == index)
        own = notation_values(own_words, paper, page_long_mm, original)
        content = region_content(raw, box)
        segments = segments_by_owner[index]
        owned_content = {"lines": len(segments), "drawing_lines": sum(not _axis_aligned(s) for s in segments)}
        kind = _page_annotation(figure, own_words, owned_content, mine, title_block) or block_kind(
            content, mine, own, figure.get("kind"))
        entry = {"index": index, "bbox_pt": [round(v, 2) for v in box], "kind": figure.get("kind"),
                 "title": figure.get("title"), "content": content, "how": figure.get("how")}
        if kind:
            blocks.append({**entry, "number": f"{number_prefix}-b{index}", "block_kind": kind,
                           "own_notes": [{"text": n["text"], "mm_per_pt": n["mm_per_pt"]} for n in own]})
            continue
        keyword, where = None, None
        for t, box_of in [(figure.get("title") or "", figure.get("title_bbox")),
                          *((str(w["text"]), w["bbox"]) for w in own_words), *_split_label_pairs(own_words)]:
            if m := KEYPLAN_WORDS.search(unicodedata.normalize("NFKC", str(t)).replace(" ", "")):
                keyword, where = m.group(0).upper(), box_of
                break
        out.append({**entry, "number": f"{number_prefix}-f{index}", "pairs": mine, "notes": own, "title_words": title_words,
                    "own_notes": [{"text": n["text"], "mm_per_pt": n["mm_per_pt"]} for n in own],
                    "scale_marks": scale_marks(own_words, figure.get("title")), "keyplan_word": keyword,
                    "keyplan_at": [round(v, 2) for v in (where or box)], "所属の保留": held})
    # 0-4c の ④（D25）: キープラン（頁の一番大きい線の図の KEYPLAN_AREA_SHARE 未満の小さな図で、図名か中の文字に
    # キープランの語がある）は読む図から外し、塊「キープラン」として一番近い図に付ける（縮尺を求めない・問いにしない）。
    # 語があっても外せない図（頁の図が 1 枚・大きな図）は、黙って読ませず「キープランの疑い」を語の位置つきで
    # S1 の 1-3 へ渡す（そこで人に確かめるまで読まない・監査 T-V2-S1-A 4）
    largest = max((_area(f["bbox_pt"]) for f in out), default=0.0)
    for figure in list(out):
        keyword, at = figure.pop("keyplan_word"), figure.pop("keyplan_at")
        figure["keyplan_suspect"] = None
        if not keyword:
            continue
        share = _area(figure["bbox_pt"]) / largest if largest else 1.0
        if len(out) > 1 and share < KEYPLAN_AREA_SHARE:
            out.remove(figure)
            blocks.append({k: figure[k] for k in ("index", "bbox_pt", "kind", "title", "content", "own_notes")}
                          | {"number": f"{number_prefix}-b{figure['index']}", "block_kind": "キープラン",
                             "keyplan_word": keyword})
        else:
            figure["keyplan_suspect"] = {
                "語": keyword, "位置_pt": at,
                "理由": ("頁の線の図が 1 枚だけで、ほかの図と大きさを比べられない" if len(out) == 1 else
                         f"頁の一番大きい線の図の {share:.0%}（{KEYPLAN_AREA_SHARE:.0%} 以上）で、小さなキープランとみなせない")
                        + f"。図の中か図名に「{keyword}」がある（伏図の中のキープランなら部材が二重になる）"}
    # 文・表の塊は一番近い線の図（BLOCK_ATTACH_SHARE の中）か頁に付ける（縮尺を求めない・問いにしない）
    reach = BLOCK_ATTACH_SHARE * min(raw.size)
    for block in blocks:
        near = [(_box_distance(block["bbox_pt"], f["bbox_pt"]), f["number"]) for f in out]
        near = [item for item in near if item[0] <= reach]
        block["attached_to"] = min(near)[1] if near else "頁"
    # 0-4c の確かめ: 頁の全部の線と文字が、どれか 1 つの図か塊に入る（入らない物は頁の塊「図の外」に入れる）。
    # 重なる箱では一番小さい箱だけに入れ、重なりを位置つきで残す（監査 T-V2-S1-A 4）
    regions = [(f["number"], f["bbox_pt"]) for f in out] + [(b["number"], b["bbox_pt"]) for b in blocks]
    owners, overlaps = _rename_owners(by_index, raw_overlaps, {x["index"]: x["number"] for x in out + blocks})
    owned: dict[str, dict[str, int]] = {"lines": {n: 0 for n, _ in regions}, "words": {n: 0 for n, _ in regions}}
    for key, kind in (("lines", "segments"), ("words", "words")):
        for number in owners[kind]:
            if number is not None:
                owned[key][number] += 1
    outside = {"lines": owners["segments"].count(None), "words": owners["words"].count(None)}
    titles = sum(bool(f["title"]) for f in out)
    oversplit = len(out) > OVERSPLIT_FACTOR * max(titles, 1)
    sheet_words = [w for w in raw.words if id(w) not in inside_any]
    sheet_notes = notation_values(sheet_words, paper, page_long_mm, original)
    grids = grid_index(raw) if out else None
    for figure in out:
        mark_grid_pairs(grids, figure["pairs"], figure["bbox_pt"])
        figure["sheet_notes"] = [{"text": n["text"], "mm_per_pt": n["mm_per_pt"]} for n in sheet_notes]
        if figure["notes"]:
            figure["notes_from"] = "図の中"
        elif title_block["状態"] == "一つ":
            # 図の中に表記が無い図は、表題欄を借りる時だけ ③ と同じ検査（実際の表題欄の 1 つの比）を通した表記を使う。
            # 図の外のほかの表記（どの図にも属さない文字）は寸法の対と照らさない（監査 T-V2-S0c-A 3）
            figure["notes"], figure["notes_from"] = title_block["notes"], "表題欄"
        else:
            figure["notes_from"] = None
        figure["decision"] = {**decide_scale(figure["pairs"], figure["notes"])}
        if figure["所属の保留"]:
            # 持ち主が決まらない数字・文字がある図は、縮尺を決めずに保留（後回し・監査 T-V2-S0c-A 2）
            figure["decision"] = {**figure["decision"], "state": "不明", "mm_per_pt": None, "basis": None, "cluster": None,
                                  "reason": f"持ち主が一つに決まらない寸法線と数字の組・文字が {figure['所属の保留']} ある"
                                            "（どの図の縮尺の根拠にもしない・0-4c の一意の所属。S1 の 1-3 で分け方を確かめる）"}
        figure["分け方の保留"] = None
        decision = figure["decision"]
        if oversplit and not (
            figure["title"] and not figure["所属の保留"] and decision["state"] == "確定"
            and figure["notes_from"] == "図の中" and decision["cluster"]
            and decision["cluster"]["values"] >= MIN_PAIRS
            and not check_actual(figure["pairs"], decision["mm_per_pt"])["mismatched"]
            and not any(
                other is not figure and _box_distance(figure["bbox_pt"], other["bbox_pt"]) == 0
                for other in out
            )
        ):
            # 0-4c の頁の警報は残し、題・図内の寸法と表記・境界を個別に検算できない図だけ止める。
            held_why = (f"頁の線の図 {len(out)} が図名 {titles} の {OVERSPLIT_FACTOR} 倍を超える（割りすぎ）。"
                        "分け方が確かめられるまで、この図の縮尺を決めない（0-4c・S1 の 1-3 で確かめる）")
            figure["分け方の保留"] = held_why
            before = figure["decision"]
            figure["decision"] = {**before, "state": "不明", "mm_per_pt": None, "basis": None, "cluster": None,
                                  "保留前の決定": {"state": before.get("state"), "mm_per_pt": before.get("mm_per_pt"),
                                                  "basis": before.get("basis")},
                                  "reason": held_why}
    def check_decided(figures: Iterable[dict[str, Any]]) -> None:
        """0-7 の確かめ（図の全部の寸法線・監査 T-V2-S0c-A 16）。半分以上合わない図は 0-6 へ戻す"""
        for figure in figures:
            decision = figure["decision"]
            if decision["state"] != "確定":
                continue
            decision["route"] = {"寸法の対（少ない）と表記": "①", "寸法の対（少ない）と同じ頁のほかの図": "同じ頁の決まった図",
                                 "寸法の対と同じ頁のほかの図": "同じ頁の決まった図"}.get(decision["basis"], "寸法の対")
            decision["優先順"] = list(ROUTE_ORDER)
            check = check_actual(figure["pairs"], decision["mm_per_pt"])
            figure["check"] = check
            if check["back_to_question"]:
                figure["decision"] = {**decision, "state": "不明", "route": None,
                                      "reason": f"直した寸法線の {check['mismatched']}／{check['checked']} が数字と合わない"
                                                f"（縮尺の取り違えの恐れ・0-7 から 0-6 へ戻した）"}

    check_decided(out)
    # 表記で照らせない図は、同じ頁の縮尺の決まった図（寸法の対と表記の 2 つの道で決まり、0-7 を通った図だけ）と照らす。
    # 決まっていない図どうしを互いの根拠にしない（仮の 2 図が互いを根拠に確定しない・監査 T-V2-S0c-A 15）
    anchors = [f for f in out if f["decision"]["state"] == "確定" and not f["check"]["held"]]
    joined = []
    for figure in out:
        if figure["decision"]["state"] == "確定" or not anchors or figure["所属の保留"] or figure["分け方の保留"]:
            continue
        again = decide_scale(figure["pairs"], figure["notes"], [f["decision"]["mm_per_pt"] for f in anchors])
        if again["state"] == "確定":
            source = next(f for f in anchors if _agree(again["mm_per_pt"], f["decision"]["mm_per_pt"]))
            figure["decision"] = {**again, "source_figure": source["number"],
                                  "根拠": {"寸法の対": again["cluster"]["values"], "照らした図": source["number"]}}
            joined.append(figure)
    check_decided(joined)
    # 0-5 の ②・③（D56）: 寸法の対で決まらない図を、同じ頁の決まった図で決める。決まった図が増えれば繰り返す
    changed = True
    while changed:
        changed = False
        decided = [f for f in out if f["decision"]["state"] == "確定" and not f["check"]["held"]]
        for figure in out:
            if figure["decision"]["state"] == "確定" or figure["所属の保留"] or figure["分け方の保留"]:
                continue
            if figure["own_notes"]:
                route, label = "②", "同じ頁で同じ表記の決まった図"
                hits = [(n, f) for n in figure["own_notes"] for f in decided
                        if any(_agree(n["mm_per_pt"], m["mm_per_pt"]) for m in f["own_notes"])
                        and _agree(n["mm_per_pt"], f["decision"]["mm_per_pt"])]
            else:
                # ③ は実際の表題欄の 1 つの比だけ（図の外のほかの表記・食い違う比では決めない・監査 T-V2-S1-A 5）
                route, label = "③", "表題欄の縮尺と同じ頁の決まった図"
                hits = [(n, f) for n in (title_block["notes"] if title_block["状態"] == "一つ" else []) for f in decided
                        if _agree(n["mm_per_pt"], f["decision"]["mm_per_pt"])]
                if title_block["状態"] != "一つ" and "③" not in figure["decision"]["reason"]:
                    figure["decision"] = {**figure["decision"], "reason": figure["decision"]["reason"]
                                          + f"（③ を通さない: {title_block['理由']}"
                                          + ("・競合" if title_block["状態"] == "競合" else "") + "）"}
            if not hits:
                continue
            # 照合先が 2 つ以上の比に割れる時は、最初の 1 つを採らずに決めない（競合は後回しへ・監査 T-V2-S0c-A 15）
            ratios: list[float] = []
            for _note, f in hits:
                if not any(_agree(f["decision"]["mm_per_pt"], r) for r in ratios):
                    ratios.append(f["decision"]["mm_per_pt"])
            if len(ratios) > 1:
                if "競合" not in figure["decision"]["reason"]:
                    figure["decision"] = {**figure["decision"], "reason": figure["decision"]["reason"]
                                          + f"（{route} で決めない: 照合先の決まった図が "
                                          + "・".join(f"1/{round(r / PT_MM)}" for r in ratios) + " に割れて競合）"}
                continue
            note, source = hits[0]
            k = source["decision"]["mm_per_pt"]
            check = check_actual(figure["pairs"], k)
            if figure["pairs"]:
                if check["back_to_question"]:
                    refusal = (f"{route} の比 1/{round(k / PT_MM)} と図の中の寸法線の {check['mismatched']}"
                               f"／{check['checked']} が合わない（{route} で決めない）")
                    if refusal not in figure["decision"]["reason"]:     # 前の道の理由（① を通さない など）を消さずに足す
                        figure["decision"] = {**figure["decision"], "reason": figure["decision"]["reason"] + f"（{refusal}）"}
                    continue
            figure["check"] = check
            figure["decision"] = {**figure["decision"], "state": "確定", "mm_per_pt": k, "basis": label, "route": route,
                                  "cluster": None, "source_figure": source["number"], "比較した比_mm_per_紙pt": note["mm_per_pt"],
                                  "根拠": {"表記": note["text"], "照らした図": source["number"],
                                         "照合先": [f["number"] for _n, f in hits]}, "優先順": list(ROUTE_ORDER),
                                  "reason": f"表記「{note['text']}」が、同じ頁の決まった図 {source['index']}"
                                            f"（1/{round(k / PT_MM)}）と 3% の中で合う（0-5 の {route}）"}
            changed = True
    # 0-4d（D66）: 縮尺の要らない図の印（0-5 は流した後に付ける＝決まった縮尺は捨てない）。0-6（D67・D69）:
    # 数量に使う図で決まらない図は、すぐ聞かずに後回し（決め直す手 2-4b）にし、道ごとの足りなかった物を付ける
    rows = no_scale_rows(no_scale_db)
    decided_here = [f for f in out if f["decision"]["state"] == "確定"]
    for figure in out:
        figure["no_scale"] = no_scale_mark(figure, title_block, rows)
        skip = bool(figure["no_scale"] and figure["no_scale"]["縮尺不要"])
        plan = None if figure["decision"]["state"] == "確定" else {
            "決め直す手": DEFER_STEP, "道ごとの理由": defer_reasons(figure, title_block, decided_here)}
        figure["deferred"] = None if skip else plan
        if skip and plan:
            # 縮尺不要の図で決まらない図も、道ごとの足りなかった物を残す（S1 の 1-3b で数量に使う図に戻った時の後回し）
            figure["no_scale"]["戻した時の後回し"] = plan
    return {"figures": out, "blocks": blocks, "outside": outside, "titles": titles, "oversplit": oversplit,
            "sheet_notes": [{"text": n["text"], "mm_per_pt": n["mm_per_pt"]} for n in sheet_notes],
            "title_block": {k: v for k, v in title_block.items() if k != "notes"}
            | {"縮尺": [{"text": n["text"], "mm_per_pt": n["mm_per_pt"]} for n in title_block["notes"]]},
            "owners": owners, "owned": owned, "overlaps": overlaps}


# ---------------------------------------------------------------------------------------------
# 0-4d 縮尺の要らない図（D66・D56・D41）と 0-6 の後回し（D67・D69）
# ---------------------------------------------------------------------------------------------
NO_SCALE_KIND = "縮尺不要"            # 同義語のデータベース（s1_synonyms.json）の種類。言い回しはコードに書かない
DEFER_STEP = "2-4b 通り芯間の寸法"    # 0-6 の後回しの図を決め直す手（S2）
ROUTES = ("寸法の対", "①", "②", "③")  # 0-5 の道（後回しには道ごとに足りなかった物を必ず付ける・D69）
_NUMBER_TEXT = re.compile(r"^[-+]?\d+(?:[.,]\d+)*$")


def no_scale_rows(db: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """0-4d の言い回し（同義語のデータベースの種類「縮尺不要」・状態「確定」の行）。長い言い回しから照らす"""
    from src.services.harness_v2 import s1_page_roles as s1

    rows = s1.load_synonyms() if db is None else db
    return sorted((r for r in rows if r.get("種類") == NO_SCALE_KIND and r.get("状態") == "確定"),
                  key=lambda r: -len(s1.norm(r["言い回し"])))


def no_scale_mark(figure: dict[str, Any], title_block: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """0-4d: 図名（と図名の横の語）か頁の表題（表題欄の図名・縮尺の欄）に縮尺の要らない図の言い回しがあり、
    かつ図の中に縮尺の表記が無い図を「縮尺不要」にする。言い回しがあっても図の中に表記がある図は縮尺不要にしない
    （0-5 に回す・伏図や詳細図を誤って外さない）。当たらなければ None"""
    from src.services.harness_v2 import s1_page_roles as s1

    title_words = [str(t) for t in figure.get("title_words") or []]
    page_words = [str(t) for t in title_block.get("図名の語") or []]
    places = [("図名", figure.get("title")), ("図名の横", "".join(title_words)),
              ("頁の表題", "".join(page_words)), ("表題欄の縮尺の欄", "".join(str(t) for t in title_block.get("縮尺の語") or []))]
    for where, text in places:
        key = s1.norm(text).upper()
        if not key:
            continue
        row = next((r for r in rows if s1.norm(r["言い回し"]).upper() in key), None)
        if row is None:
            continue
        hit = {"言い回し": row["言い回し"], "当たった所": where, "文字": text}
        # 図の中の表記は、値が読めない形（1/5・S=1/）も数える（監査 T-V2-S0c-A 14・0-4d の ②）
        shown = list(dict.fromkeys([n["text"] for n in figure.get("own_notes") or []]
                                   + [m["text"] for m in figure.get("scale_marks") or []]))
        if shown:
            unread = [m["text"] for m in figure.get("scale_marks") or [] if not m.get("値を読めた")]
            return {**hit, "縮尺不要": False, "表記": shown,
                    "理由": f"{where}「{text}」に「{row['言い回し']}」があるが、図の中に縮尺の表記"
                            f"（{'・'.join(shown)}）がある（縮尺不要にせず 0-5 に回す"
                            + (f"。値の読めない表記 {'・'.join(unread)} も表記に数えた" if unread else "") + "）"}
        return {**hit, "縮尺不要": True,
                "理由": f"{where}「{text}」に縮尺の要らない図の言い回し「{row['言い回し']}」があり、図の中に縮尺の表記が無い"
                        "（D66。決まらなくても問いにせず、出口の門の分母に入れない。S1 の 1-3b で役目と照らし直す）"}
    return None


NO_SCALE_ANSWER = "縮尺の要らない図（図名の言い回しを打ち込む・I4・辞書の確定の行になる）"
MEASURE_INPUT = "I1"                 # inputs.json: 数を打ち込む（縮尺不要の図から長さを測ろうとした時・0-4d）
MEASURE_KIND = "縮尺不要の図の長さ"


def measure_contract(figure: dict[str, Any]) -> dict[str, Any]:
    """0-4d の契約（D66・監査 T-V2-S0c-A 14）: この図から長さを測ってよいか。後の段は測る前に measure_guard を呼ぶ"""
    if (figure.get("no_scale") or {}).get("縮尺不要"):
        return {"測る": "止める", "打ち込む型": MEASURE_INPUT, "呼ぶ物": "s0_intake.measure_guard",
                "理由": "縮尺の要らない図（D66）。長さを測らず、止めて人に数を打ち込んでもらう（中の文字は読む）"}
    if figure.get("state") == "確定":
        return {"測る": "測る", "打ち込む型": None, "呼ぶ物": "s0_intake.measure_guard", "理由": "縮尺が確定した図"}
    return {"測る": "仮", "打ち込む型": None, "呼ぶ物": "s0_intake.measure_guard",
            "理由": "縮尺が決まっていない図（後回し・2-4b で決め直す）。測った長さは仮"}


def measure_guard(figure: dict[str, Any], step: str, target: str) -> dict[str, Any] | None:
    """0-4d の契約（D66・監査 T-V2-S0c-A 14）: 後の段（step）がこの図から長さ（target）を測る前に呼ぶ。縮尺不要の図は
    測らずに止め、I1（数を打ち込む）の問いを返す（呼んだ側は問いを足し、その値を測った長さで埋めない）。測ってよければ None。
    候補は図に書いてある数の文字（寸法の数字）"""
    mark = figure.get("no_scale") or {}
    if not mark.get("縮尺不要"):
        return None
    number = figure.get("number")
    title = f"「{figure['title']}」" if figure.get("title") else ""
    q = question(f"Q-{number}-measure-{step}", MEASURE_KIND, f"図 {number}{title}",
                 f"図 {number}{title}は縮尺の要らない図（{mark.get('言い回し')}）なので、{target}を測らずに止めました。"
                 f"{target}の数を打ち込んでください（書いてある寸法の数字が候補）",
                 f"0-4d（D66）: 縮尺の要らない図から長さを測らない。{step} が {target}を求めた",
                 candidates=numbers_in((figure.get("data") or {}).get("texts") or []), stops=f"図 {number} の {target}")
    q.update({"打ち込む型": MEASURE_INPUT, "手": step})
    return q


def learn_no_scale_phrase(db: list[dict[str, Any]], phrase: str, who: str, source: str,
                          day: str | None = None) -> dict[str, Any]:
    """0-4d の ②（D41・監査 T-V2-S0c-A 14）: 人の答え（縮尺の要らない図）の言い回しを、辞書の種類「縮尺不要」の確定の行にする。
    同じ言い回しの行があれば確定にし（前の状態は履歴）、無ければ足す。その行を返す"""
    from src.services.harness_v2 import s1_page_roles as s1

    today = day or datetime.now(timezone.utc).date().isoformat()
    key = s1.norm(phrase)
    for row in db:
        if row.get("種類") == NO_SCALE_KIND and s1.norm(row["言い回し"]) == key:
            if row.get("状態") != "確定":
                row.setdefault("履歴", []).append({k: row[k] for k in ("状態", "確かめた人", "日付") if k in row})
                row.update({"状態": "確定", "確かめた人": who, "日付": today, "出どころの案件": source})
            return row
    row = {"言い回し": phrase.strip(), "照らし方": "含む", "役目": NO_SCALE_KIND, "種類": NO_SCALE_KIND, "状態": "確定",
           "出どころの案件": source, "確かめた人": who, "日付": today}
    db.append(row)
    return row


def answer_no_scale(result: dict[str, Any], question_number: str, phrase: str, who: str,
                    synonyms_path: Path | None = None, out_dir: Path | None = None, day: str | None = None) -> dict[str, Any]:
    """0-6 の縮尺の問いへの「縮尺の要らない図」の答え（0-4d の ②・D41・D66・監査 T-V2-S0c-A 14）。辞書に無い言い回しで
    後回しになった図に縮尺不要の印を付け（数量に使わない・門の分母から外す・測る契約は止める）、打ち込まれた言い回しを
    辞書の確定の行にして育った辞書（synonyms_path・次の流しは置き場の辞書に merge_synonyms で重ねて no_scale_db に渡す）に書く。
    言い回しは、問いの図の図名・図名の横・頁の表題のどれかに含まれる物だけ（次の流しで当たらない行を作らない）。門を数え直し、
    唯一の正を保存し直してから問いを閉じる。答えられない時は何も変えない（KeyError／ValueError）"""
    from src.services.harness_v2 import s1_page_roles as s1

    q = next((x for x in result["questions"] if x["番号"] == question_number), None)
    if q is None or q["種類"] != "縮尺":
        raise KeyError(f"縮尺の問いが無い: {question_number}")
    if q["状態"] == "閉じた":
        return result
    key = s1.norm(phrase).upper()
    if not key:
        raise ValueError("言い回しが空（縮尺の要らない図の言い回しを打ち込む）")
    numbers = set(q.get("図") or [question_number[len("Q-"):-len("-scale")]])
    truth = result.get("truth") or {}
    targets = [(page, figure) for page in truth.get("pages", []) for figure in page.get("figures", [])
               if figure["number"] in numbers]
    if not targets:
        raise ValueError(f"問い {question_number} の図が唯一の正に無い（答えを閉じない）")
    for page, figure in targets:
        places = [figure.get("title"), "".join(str(t) for t in figure.get("title_words") or []),
                  "".join(str(t) for t in (page.get("title_block") or {}).get("図名の語") or [])]
        if not any(key in s1.norm(p).upper() for p in places if p):
            raise ValueError(f"言い回し「{phrase}」が図 {figure['number']} の図名・図名の横・頁の表題に無い"
                             "（辞書に入れても次の流しで当たらない）")
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    source = f"人の答え（問い {question_number}・0-4d の ②）"
    mark = {"言い回し": phrase.strip(), "当たった所": "人の答え", "文字": phrase.strip(), "縮尺不要": True, "問い": question_number,
            "理由": f"人が縮尺の要らない図と答えた（問い {question_number}）。言い回し「{phrase.strip()}」を辞書の確定の行にした"
                    "（D41・D66。決まらなくても問いにせず、出口の門の分母に入れない）"}
    # 1) 辞書（育った辞書のファイル）を先に書く。書けなければ何も変えない
    db = s1.load_synonyms(synonyms_path) if synonyms_path is not None and Path(synonyms_path).exists() else []
    row = learn_no_scale_phrase(db, phrase, who, source, day)
    new_truth = copy.deepcopy(truth)
    befores: dict[str, dict[str, Any]] = {}
    for page in new_truth["pages"]:
        for figure in page.get("figures", []):
            if figure["number"] in numbers:
                befores[figure["number"]] = {"deferred": figure.get("deferred"), "数量に使う": figure.get("数量に使う", True)}
                figure.update({"no_scale": dict(mark), "数量に使う": False, "deferred": None, "question": question_number,
                               "答え": {"問い": question_number, "縮尺不要": True, "言い回し": phrase.strip(), "時刻": now,
                                       "前の後回し": (figure.get("deferred") or {}).get("決め直す手")}})
                figure["測る契約"] = measure_contract(figure)
    closed = {**q, "状態": "閉じた", "答え": f"縮尺の要らない図（言い回し「{phrase.strip()}」）"}
    gate_all = exit_gate(new_truth["pages"], [closed if x is q else x for x in result["questions"]],
                         review=new_truth.get("審査"))   # 審査は呼び直さず保存した物で数える
    gate = {k: gate_all[k] for k in (truth.get("gate") or gate_all) if k in gate_all}
    new_truth["gate"] = gate
    directory = out_dir if out_dir is not None else (Path(result["saved"]["path"]).parent if result.get("saved") else None)
    saved = save_truth(new_truth, directory) if directory is not None else None
    if synonyms_path is not None:
        s1.save_synonyms(db, Path(synonyms_path))
    # 2) 全部そろった後で元の result に入れ、最後に問いを閉じる
    truth.clear()
    truth.update(new_truth)
    result["truth"] = truth
    for record in result["records"]:
        if record.get("番号") in {f"{n}-scale" for n in numbers}:
            record["差し替え"] = {"前の値": record["値"], "前の状態": record["状態"], "時刻": now}
            record.update({"値": {"縮尺不要": True, "言い回し": phrase.strip()}, "状態": "確定", "出どころ": "人",
                           "理由": mark["理由"], "確かめ": "通った"})
    summary = result.get("summary")
    if summary is not None:
        summary["gate"] = gate
        for number, before in befores.items():
            if before["数量に使う"]:
                summary["no_scale"] = summary.get("no_scale", 0) + 1
                phrases = summary.setdefault("no_scale_phrases", {})
                phrases[phrase.strip()] = phrases.get(phrase.strip(), 0) + 1
            if before["deferred"]:
                summary["deferred"] = max(summary.get("deferred", 0) - 1, 0)
    sha = truth.get("source_sha256") or ""
    for record in result["records"]:
        if record.get("番号") == f"S0-{sha[:12]}-gate":
            record["差し替え"] = {"前の値": record["値"], "前の状態": record["状態"], "時刻": now}
            record.update({"値": gate, "状態": {gates.GO: "確定", gates.PROVISIONAL: "仮"}.get(gate["門"], "不明"),
                           "理由": gate["理由"] + f"（問い {question_number} の答えの後に数え直した）",
                           "確かめ": "通らない" if gate["門"] == gates.STOP else "通った"})
        if saved is not None and record.get("番号") == f"S0-{sha[:12]}-truth":
            record["値"] = saved
    if saved is not None:
        result["saved"] = saved
    result.setdefault("learned_synonyms", []).append(dict(row))
    q.update({"状態": "閉じた", "答え": closed["答え"]})
    return result


def defer_reasons(figure: dict[str, Any], title_block: dict[str, Any], decided: list[dict[str, Any]]) -> dict[str, str]:
    """0-6 の後回し（D69）: 0-5 の道（寸法の対・①・②・③）ごとに、何が足りなかったか。割りすぎの頁の図は、どの道も
    分け方の保留で止めた（道を通す前に止めた理由を全部の道に書く・監査 T-V2-S0c-A 13）"""
    if figure.get("分け方の保留"):
        return {route: figure["分け方の保留"] for route in ("寸法の対", "①", "②", "③")}
    clusters = scale_clusters(figure["pairs"])
    top = clusters[0] if clusters else None
    reason = figure["decision"].get("reason") or ""
    others = [f for f in decided if f is not figure]
    if figure.get("所属の保留") or figure.get("分け方の保留"):
        pair = reason
    elif not figure["pairs"]:
        pair = "寸法線と数字の対が 1 つも無い"
    elif "0-7" in reason:
        pair = reason
    elif top["values"] < MIN_PAIRS:
        pair = f"比のそろう寸法の数字が {top['values']} 種（多数とみる {MIN_PAIRS} 種に足りない）"
    else:
        pair = (f"寸法の比 1/{round(top['mm_per_pt'] / PT_MM)}（数字 {top['values']} 種）はそろうが、"
                "照らす 2 つ目の道（表記・同じ頁の決まった図）と 3% で合わない")
    notes = figure.get("notes") or []
    if figure.get("所属の保留") or figure.get("分け方の保留"):
        one = reason
    elif not figure["pairs"]:
        one = "寸法の対が無い（① は寸法 1 つと表記で照らす道）"
    elif not notes:
        one = "照らす縮尺の表記が図の中にも、表題欄（1 つの比）にも無い（図の外のほかの表記は照らさない）"
    elif "① を通さない" in reason:
        one = reason
    else:
        one = "寸法の比と表記（" + "・".join(n["text"] for n in notes[:3]) + "）が 3% で合わない"
    if not figure.get("own_notes"):
        two = "図の中に縮尺の表記が無い（② は表記だけの図の道）"
    elif "② の比" in reason or "② で決めない" in reason:
        two = reason
    elif not others:
        two = "同じ頁に縮尺の決まった図が無い"
    else:
        two = "同じ頁の決まった図に、同じ表記で比の合う図が無い"
    if figure.get("own_notes"):
        three = "図の中に縮尺の表記がある（③ は表記も無い図の道）"
    elif "③ の比" in reason or "③ で決めない" in reason:
        three = reason
    elif title_block.get("状態") != "一つ":
        three = title_block.get("理由") or "表題欄の縮尺が 1 つに決まらない"
    elif not others:
        three = "表題欄の縮尺はあるが、同じ頁に縮尺の決まった図が無い"
    else:
        three = "表題欄の縮尺と比の合う決まった図が同じ頁に無い"
    return {"寸法の対": pair, "①": one, "②": two, "③": three}


def shelf_record(number: str, target: str, first_read: Any, read_by: str, use_step: str, why: str, reason: str,
                 page: str, bbox_pt: list[float] | None, depends: Iterable[str], source: str = "線+文字",
                 rules: Iterable[str] = ("D67", "D16"), deferral: dict[str, Any] | None = None,
                 mm_per_pt: float | None = None) -> dict[str, Any]:
    """0-11 仮置きの棚の 1 件（D67・D69・D71）。record_schema.json の「仮置き」の欄つき。棚の物は数量に直に入れない。
    行き先の初めは「未定（使う段で決める）」（D71）。why は棚に置いた訳（使う段の見込み）、deferral は後回しの経緯
    （決め直す手と道ごとの理由。行き先とは別に持つ・監査 T-V2-S0c-A 17）"""
    record = make_record(number, target, first_read, "仮", source, rules, reason, page=page, bbox_pt=bbox_pt,
                         mm_per_pt=mm_per_pt, check="未", depends=depends)
    record["仮置き"] = {"読んだ段と手": read_by, "最初の読み": first_read, "使う段の手": use_step, "後の読み": None,
                       "行き先": SHELF_UNDECIDED, "出どころが別か": None, "置いた訳": why}
    if deferral is not None:
        record["仮置き"]["後回しの経緯"] = deferral
    return record


def numbers_in(texts: Iterable[dict[str, Any]]) -> list[str]:
    """文字のうち数の形の物（表の数・寸法の数字・かぶりなど）。棚に置く最初の読み"""
    return [t["text"] for t in texts if _NUMBER_TEXT.match(unicodedata.normalize("NFKC", str(t["text"])).strip())]


# 線画の文字は照合用の文字層が無い。原図の字形・小さな筆画だけを候補にし、人が原図を見て字面を確かめる。
TEXT_STROKE_MAX_PT = 20.0
TEXT_CROP_PADDING_PT = 2.0


def transcription_regions(raw: PageRaw) -> list[list[float]]:
    from .s0_split import components

    marks = [([x, y, x, y], True) for x, y in raw.glyphs]
    for x, y, xx, yy, *_ in raw.segments:
        if 0 < math.hypot(xx - x, yy - y) <= TEXT_STROKE_MAX_PT:
            marks.append(([min(x, xx), min(y, yy), max(x, xx), max(y, yy)], False))
    for box, *_ in raw.fills:
        if max(box[2] - box[0], box[3] - box[1]) <= TEXT_STROKE_MAX_PT:
            marks.append((box, False))
    for curve in raw.curves:
        box = _union([(*point, *point) for point in curve[:4]])
        if max(box[2] - box[0], box[3] - box[1]) <= TEXT_STROKE_MAX_PT:
            marks.append((box, False))

    candidates = PageRaw(raw.page, raw.size, words=[{"bbox": box} for box, _ in marks])
    regions = []
    for group in components(candidates, set()):
        glyph = any(marks[i][1] for i in group["words"])
        x, y, xx, yy = group["bbox"]
        if not glyph and (len(group["words"]) < 2 or min(xx - x, yy - y) > TEXT_STROKE_MAX_PT):
            continue
        pad = TEXT_STROKE_MAX_PT if glyph else TEXT_CROP_PADDING_PT
        crop = [max(0, x - pad), max(0, y - pad), min(raw.size[0], xx + pad), min(raw.size[1], yy + pad)]
        if crop[0] >= crop[2] or crop[1] >= crop[3]:
            continue
        if any(crop[0] < b[2] and b[0] < crop[2] and crop[1] < b[3] and b[1] < crop[3] for b in raw.images):
            continue
        regions.append(crop)
    return sorted(regions, key=lambda b: (b[1], b[0]))


def text_route(base, page_label, raw, sha, page, name, page_answers, text_reader,
               records, questions, queries, summary):
    """0-3。字の候補の範囲単位で照会し、転記と照合する文字層が無い場合の人への問いを残す。"""
    answered = {a["問い"]: a for a in page_answers
                if a.get("sha256") == sha and a.get("頁") == page and a.get("部分") == "文字"}
    # 以前の版で人が頁全体の文字を入力しているときは、その答えを引き継ぐ。
    boxes = [] if f"Q-{base}-text" in answered else transcription_regions(raw)
    routes = []
    for index, box in enumerate(boxes or [None], 1):
        prefix = f"{base}-region-{index}" if box else base
        number, human = f"{prefix}-text", f"Q-{prefix}-text"
        target = f"{page_label} の文字" if box is None else f"{page_label} の文字候補 {index}"
        refs = [f"{base}-raw"]
        if prior := answered.get(human):
            record = make_record(number, target, prior["文字"], "確定", "人", ["D22", "D41"],
                                 "人が原図の文字を打ち込んだ", page=page_label, bbox_pt=box,
                                 check="通った", depends=refs, question=human)
            if "字面の照合" in prior:
                record["字面の照合"] = prior["字面の照合"]
            records.append(record)
            routes.append({"状態": "人が打ち込んだ", "問い": human, "文字": prior["文字"]})
            continue
        query = text_query(prefix, page_label, box)
        query.update({"頁": page, "図": page_label, "原本の指紋": sha, "頼った値": refs})
        queries.append(query)
        reply = None
        if box is None:
            why = "文字の位置を特定できないため、切り出しを送っていない"
        elif text_reader is None:
            why = "文字の切り出しを読む役の答えが無い"
        else:
            summary["ai_calls"] += 1
            query["状態"] = "送った"
            try:
                reply = text_reader(query)
            except Exception as exc:
                query["失敗"] = f"{type(exc).__name__}: {exc}"[:200]
            query["答え"] = reply
            why = query.get("失敗") or "切り出しの転記と照合できる文字のデータが無い"
            query["状態"] = "答えあり" if text_answer_ok(reply) else "答えが使えない"
        text = reply["見えた文字"].strip() if text_answer_ok(reply) else None
        q = question(human, TEXT_KIND, target, f"{target}を原図で確かめて打ち込んでください", why,
                     [text] if text else [], stops="この箇所の文字",
                     where={"ファイル": name, "sha256": sha, "頁": page, "部分": "文字", "bbox_pt": box})
        questions.append(q)
        record = make_record(number, target, text, "仮" if text else "不明", "AI:Q5" if text else "文字",
                             ["D22", "D59"], why, page=page_label, bbox_pt=box, check="未", depends=refs, question=human)
        if query["状態"] != "送っていない":
            q["前の問い"] = query["番号"]
            record.update({"AI の答え": reply, "AI の問い": {"番号": query["番号"], "型": "Q5"}})
        records.append(record)
        routes.append({"状態": "人に聞く", "照会": query["番号"], "問い": human, "打ち込む型": TEXT_INPUT})
    return routes[0] if len(routes) == 1 else {"箇所": routes}


def answer_text(result: dict[str, Any], question_number: str, text: str) -> dict[str, Any]:
    """I4 の答え（0-3 の ③）: 文字のデータが無い頁に人が打ち込んだ文字を、記録（確定・出どころ 人）と頁の道の印へ入れて
    問いを閉じる。空の文字は受けない（問いは開いたまま ValueError）。戻り値は答え（流し直しの page_answers）"""
    q = next((x for x in result.get("questions") or [] if x.get("番号") == question_number), None)
    if q is None or q.get("種類") != TEXT_KIND or q.get("打ち込む型") != TEXT_INPUT:
        raise ValueError(f"問い {question_number} は文字を打ち込む問い（{TEXT_INPUT}）でない")
    if q.get("状態", "開いている") != "開いている":
        raise ValueError(f"問い {question_number} は閉じている")
    value = (text or "").strip()
    if not value:
        raise ValueError(f"打ち込んだ文字が空（問い {question_number} は開いたまま）")
    where = q.get("差し替える物") or {}
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    answer = {"問い": question_number, "手": "0-3", "sha256": where.get("sha256"), "頁": where.get("頁"), "部分": "文字",
              "文字": value, "時刻": now}
    truth = result.get("truth") or {}
    new_truth = copy.deepcopy(truth) if truth.get("pages") is not None else None
    page = next((p for p in (new_truth or {}).get("pages") or [] if p.get("page") == where.get("頁")), None)
    if page is not None:
        route = page.setdefault("text_route", {})
        for item in route.get("箇所", [route]):
            if item.get("問い") == question_number:
                item.update({"状態": "人が打ち込んだ", "文字": value})
    if q.get("候補"):
        transcription = q["候補"][0]
        answer["字面の照合"] = {"転記": transcription, "原図を見た人の文字": value, "一致": transcription == value}
    # 唯一の正をそろえて保存してから元の result を変える（保存できなければ S0Stop で何も変えず、問いは開いたまま）
    saved = (save_truth(new_truth, Path(result["saved"]["path"]).parent)
             if result.get("saved") and new_truth is not None else None)
    if new_truth is not None:
        result["truth"] = new_truth
    if saved is not None:
        result["saved"] = saved
    for index, record in enumerate(result.get("records") or []):
        if record.get("問いの番号") == question_number and record.get("状態") in ("仮", "不明"):
            updated = dict(record)
            if "字面の照合" in answer:
                updated["字面の照合"] = answer["字面の照合"]
            updated.update({"値": value, "状態": "確定", "出どころ": "人", "確かめ": "通った",
                            "理由": f"文字のデータが無い頁に、人が文字を打ち込んだ（問い {question_number}・I4）",
                            "差し替え": {"前の値": record["値"], "前の状態": record["状態"], "時刻": now}})
            result["records"][index] = updated
        if saved is not None and record.get("番号") == f"S0-{str(where.get('sha256') or '')[:12]}-truth":
            record["値"] = saved
    q.update({"状態": "閉じた", "答え": answer})
    return answer


def run_document(name: str, content: bytes, out_dir: Path | None = None,
                 figure_finder: Callable[[Path, int, list[dict[str, Any]]], dict[str, Any]] | None = None,
                 word_reader: Callable[[bytes, int], dict[int, list[dict[str, Any]]]] | None = None,
                 entry: dict[str, Any] | None = None,
                 reviewer: Callable[[dict[str, Any]], Any] | None = None, splitter: str = "0-4c",
                 no_scale_db: list[dict[str, Any]] | None = None,
                 page_answers: Iterable[dict[str, Any]] = (),
                 text_reader: Callable[[dict[str, Any]], Any] | None = None) -> dict[str, Any]:
    """1 ファイルの S0（0-2〜0-11・0-門）。戻り値は {ledger, pages, questions, records, truth, summary}。AI は呼ばない。
    no_scale_db は 0-4d の言い回しの行（既定は同義語のデータベース s1_synonyms.json）。page_answers は前の差し替えの問いの
    答え（`answer_replacement`・`answer_hand_pick`・`answer_text` の answer。流し直しで同じ問いを出し直さない・D19）。
    text_reader は 0-3 の ② の読む役（型つきの照会を受けて Q5 の形の答えを返す口・既定は送らない）"""
    page_answers = list(page_answers)
    entry = entry or ledger_entry(name, content)
    sha = entry["sha256"]
    questions: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    queries: list[dict[str, Any]] = []      # AI への型つきの照会（0-3 の ②）。送らなかった物も残す
    truth: dict[str, Any] = {"version": VERSION, "source": name, "source_sha256": sha,
                             "made_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "origin": "頁の左上（仮置き・D23 で S2 の後に置き直す）", "pages": []}
    summary = {"file": name, "pages": entry.get("pages") or 0, "cad_pdf": 0, "image_only": 0, "mixed": 0, "jww": 0,
               "page_errors": 0, "figures": 0, "decided": 0, "undecided": 0, "blocks": 0, "oversplit_pages": 0,
               "scale_questions": 0, "routes": {}, "no_text_pages": 0, "ai_calls": 0, "actual_held": 0, "actual_marked": 0,
               "overlap_pages": 0, "overlaps": 0, "keyplan_suspects": 0, "title_block": {},
               "no_scale": 0, "no_scale_decided": 0, "no_scale_phrases": {}, "no_scale_kept": 0,
               "deferred": 0, "deferred_with_reasons": 0, "deferred_groups": 0, "deferred_groups_if_restored": 0, "shelf": 0, "shelf_kinds": {},
               "scales": [], "split_results": {}, "split_held_figures": 0, "provisional_origin_figures": 0}
    file_number = f"S0-file-{sha[:12]}"
    if entry["kind"] == "jww":
        records.append(make_record(f"S0-{sha[:12]}-kind", f"ファイル {name} の種類", "jww", "確定", "線", ["D22"],
                                   "JWW のファイル（分岐・縮尺と実寸化を飛ばす）", page="ファイル全体", check="通った",
                                   depends=[file_number]))
        answered = _page_answer(page_answers, sha, None, "ファイル全体")
        if answered:
            records.append(answer_record(f"S0-{sha[:12]}-unread", f"ファイル {name} の読み", answered, [file_number]))
        else:
            q = question(f"Q-S0-{sha[:12]}-jww", "JWW", f"ファイル {name}",
                         f"「{name}」は JWW です。JWW から書き出した PDF をください（JWW を読む処理はまだありません。"
                         "来なければこのファイルは手拾いにし、帳票に「読んでいないファイル」と出します）",
                         "JWW は分岐（0-4b）。読む処理ができるまでは PDF に書き出してもらって本線に乗せる",
                         stops="このファイル", where={"ファイル": name, "sha256": sha, "頁": None})
            questions.append(q)
            records.append(make_record(f"S0-{sha[:12]}-unread", f"ファイル {name} の読み", WAITING, "不明", "線",
                                       ["D22", "D20"], "JWW を読む処理がまだ無い（0-4b）。書き出した PDF を待つ（来なければ手拾い）",
                                       page="ファイル全体", check="未", depends=[f"S0-{sha[:12]}-kind"], question=q["番号"]))
        summary["jww"] = 1
        return {"ledger": entry, "pages": [], "questions": questions, "records": records, "truth": None, "summary": summary}
    if entry.get("broken"):
        return {"ledger": entry, "pages": [], "questions": questions, "records": records, "truth": None, "summary": summary}
    reader = word_reader or default_word_reader
    words_by_page = reader(content, entry["pages"])
    page_numbers = list(range(1, entry["pages"] + 1))
    raws = extract_pages(content, page_numbers, words_by_page)
    pages_out = []
    with tempfile.TemporaryDirectory(prefix="harness-v2-s0-fig-") as directory:
        pdf_path = Path(directory) / "source.pdf"
        pdf_path.write_bytes(content)
        for page in page_numbers:
            raw = raws[page]
            paper = (entry["paper_mm"][page - 1] or {}).get("paper") if page - 1 < len(entry["paper_mm"]) else None
            page_label = f"{name}#p{page}"
            base = f"S0-{sha[:12]}-p{page}"
            if raw.error:
                summary["page_errors"] += 1
                q = question(f"Q-{base}", "取り出せない頁", page_label, f"{page_label} の線を取り出せません。図面を確かめてください",
                             raw.error, stops="この頁")
                questions.append(q)
                records.append(make_record(f"{base}-raw", f"{page_label} の生のデータ", None, "不明", "線", ["D1", "D22"],
                                           raw.error, page=page_label, check="通らない", depends=[file_number],
                                           question=q["番号"]))
                truth["pages"].append({"page": page, "size_pt": list(raw.size), "kind": None, "error": raw.error,
                                       "figures": [], "question": q["番号"]})
                continue
            kind = classify_page(len(raw.segments) + len(raw.curves), sum(len(w["text"]) for w in raw.words),
                                 raw.image_share())
            summary["mixed" if kind["mixed"] else kind["kind"]] += 1
            if kind["mixed"]:
                summary["cad_pdf"] += 1
            records.append(make_record(f"{base}-kind", f"{page_label} の種類", kind["kind"], "確定", "線", ["D22"],
                                       kind["reason"], page=page_label, check="通った", depends=[file_number]))
            page_truth: dict[str, Any] = {"page": page, "size_pt": [round(v, 3) for v in raw.size], "paper": paper,
                                          "kind": kind["kind"], "mixed": kind["mixed"], "figures": [],
                                          "counts": {"lines": len(raw.segments), "curves": len(raw.curves),
                                                     "fills": len(raw.fills), "white_fills": len(raw.masks),
                                                     "words": len(raw.words), "images": len(raw.images),
                                                     "words_dir_by_box": sum(1 for w in raw.words
                                                                             if w.get("dir_source") != DIR_FROM_GLYPHS),
                                                     "skipped": len(raw.skipped)}}
            records.append(make_record(f"{base}-raw", f"{page_label} の生のデータ", page_truth["counts"], "確定", "線",
                                       ["D1", "D22"], "頁の線・曲線（制御点のまま）・塗り・白の塗り・文字・画像を取り出した数"
                                       "（文字の向きは字形の並び・並びの無い語だけ箱の縦横で推した数も）", page=page_label,
                                       check="通った", depends=[f"{base}-kind"]))
            if raw.skipped:
                # 0-3: 取り出せない要素は捨てずに、位置と理由を残す（監査 T-V2-S0c-A 12）
                page_truth["skipped"] = raw.skipped[:200]
                summary["skipped_elements"] = summary.get("skipped_elements", 0) + len(raw.skipped)
                records.append(make_record(f"{base}-skipped", f"{page_label} の取り出せない要素",
                                           {"数": len(raw.skipped), "種類": sorted({x["要素"] for x in raw.skipped})[:20]},
                                           "不明", "線", ["D1", "D22"], "取り出す処理の無い要素（位置と理由は唯一の正の"
                                           " skipped）。その要素の線・文字は図の読みに入っていない", page=page_label,
                                           bbox_pt=_union([x["位置_pt"] for x in raw.skipped
                                                           if isinstance(x.get("位置_pt"), list) and len(x["位置_pt"]) == 4]),
                                           check="未", depends=[f"{base}-raw"]))
            if kind["kind"] == "image_only":
                answered = _page_answer(page_answers, sha, page, "頁全体")
                if answered:
                    records.append(answer_record(f"{base}-unread", f"{page_label} の読み", answered, [f"{base}-kind"]))
                    page_truth["unread"] = unread_mark(answered)
                else:
                    q = question(f"Q-{base}-scan", "画像だけの頁", page_label,
                                 f"{page_label} は画像だけ（スキャン）の頁です。CAD から出した PDF（か JWW）をください。"
                                 "来なければこの頁は手拾いにし、帳票に「読んでいない頁」と出します",
                                 kind["reason"], stops="この頁（手拾いの印）",
                                 where={"ファイル": name, "sha256": sha, "頁": page, "部分": "頁全体"})
                    questions.append(q)
                    records.append(make_record(f"{base}-unread", f"{page_label} の読み", WAITING, "不明", "線",
                                               ["D22", "D20"], f"画像だけの頁は読まない（D22・{kind['reason']}）。"
                                               "差し替えを待つ（来なければ手拾い・0-4）", page=page_label,
                                               check="未", depends=[f"{base}-kind"], question=q["番号"]))
                    page_truth["unread"] = {"状態": WAITING, "問い": q["番号"], "手": "0-4", "範囲": "頁全体",
                                            "理由": kind["reason"]}
                truth["pages"].append(page_truth)
                continue
            if kind["mixed"]:
                # 0-2 の ②（監査 T-V2-S0c-A 11）: 線の部分は本線で読む。画像の部分は 0-4 と同じ扱い（読まない位置と差し替えの
                # 問い）。画像に掛かる文字は画像から読み取った文字か確かめられないので保留にし、図の読みに使わない
                held = hold_image_words(raw)
                regions = image_regions(raw)
                answered = _page_answer(page_answers, sha, page, "画像の部分")
                part: dict[str, Any] = {"手": "0-4", "位置_pt": regions, "保留の文字": held, "理由": kind["reason"]}
                if answered:
                    records.append(answer_record(f"{base}-image", f"{page_label} の画像の部分", answered, [f"{base}-kind"]))
                    part.update(unread_mark(answered))
                else:
                    q = question(f"Q-{base}-image", "画像の部分", page_label,
                                 f"{page_label} の画像の部分（{len(regions)} か所）は読んでいません（線の部分は読みます）。"
                                 "画像の部分を CAD から出した PDF（か JWW）でください。来なければ画像の部分は手拾いにし、"
                                 "帳票に「読んでいない部分」と出します",
                                 kind["reason"], stops="この頁の画像の部分（手拾いの印）",
                                 where={"ファイル": name, "sha256": sha, "頁": page, "部分": "画像の部分",
                                        "位置_pt": regions})
                    questions.append(q)
                    part.update({"状態": WAITING, "問い": q["番号"]})
                    records.append(make_record(f"{base}-image", f"{page_label} の画像の部分", WAITING, "不明", "線",
                                               ["D22", "D20"], f"画像の部分 {len(regions)} か所は読まない（D22）。差し替えを"
                                               "待つ（来なければ手拾い・0-4）", page=page_label,
                                               bbox_pt=_union(regions), check="未", depends=[f"{base}-kind"],
                                               question=q["番号"]))
                if held:
                    records.append(make_record(f"{base}-heldtext", f"{page_label} の画像に掛かる文字",
                                               {"保留の文字": len(held), "例": [w["text"] for w in held[:5]]}, "不明", "文字",
                                               ["D22", "D1"], "画像に掛かる文字は、画像から読み取った文字か CAD の文字か"
                                               "確かめられないので保留にした（図の読みに使わない）", page=page_label,
                                               bbox_pt=_union([w["bbox_pt"] for w in held]), check="未",
                                               depends=[f"{base}-image"]))
                page_truth["image_parts"] = part
                summary["image_parts"] = summary.get("image_parts", 0) + len(regions)
                summary["held_words"] = summary.get("held_words", 0) + len(held)
            if not raw.words:
                # 0-3 の ②③（監査 T-V2-S0c-A 12）: 文字の所だけ読む役への型つきの照会 → 答えが無ければ I4 の問い
                summary["no_text_pages"] += 1
                page_truth["text_route"] = text_route(base, page_label, raw, sha, page, name, page_answers,
                                                      text_reader, records, questions, queries, summary)
            if splitter == "0-4c":
                # 既定: 設計の順（① 枠 → ② 図名とすき間 → 分けられなければ頁全体を仮・監査 T-V2-S0c-A 13）
                from src.services.harness_v2.s0_split import split_page

                cut = split_page(raw)
                boxes, how, how_reason = cut["regions"], cut["how"], cut["reason"]
                fallback = how_reason
                tried = cut["試した道"]
            else:                             # 選んだ時だけ: 図の検出（figures.py の画像の塊・設計の順の外）
                found = (figure_finder or default_figure_finder)(pdf_path, page, words_by_page.get(page) or [])
                boxes, fallback = _figure_boxes(found, raw.size)
                how, how_reason = (fallback and "頁全体（仮）") or "図の検出", fallback
                tried = [{"道": "図の検出", "領域": 0 if fallback else len(boxes)}] + (
                    [{"道": "頁全体（仮）", "領域": 1}] if fallback else [])
            split = page_figures(raw, boxes, paper, base, no_scale_db=no_scale_db)
            figures = split["figures"]
            page_truth["sheet_notes"] = split["sheet_notes"]
            page_truth["title_block"] = split["title_block"]
            page_truth["original_paper"] = original_paper_of(raw.words, paper)
            owners = split["owners"]
            suspects = [f for f in figures if f.get("keyplan_suspect")]
            # 分け方の結果（監査 T-V2-S0c-A 13）: 割りすぎ（頁の図の縮尺を保留）／仮（頁全体・重なる箱・キープランの疑い）／成功
            split_result = ("割りすぎ" if split["oversplit"] else
                            "仮" if (fallback or split["overlaps"] or suspects) else "成功")
            provisional = split_result != "成功"
            held_by_split = sum(1 for f in figures if f.get("分け方の保留"))
            # 0-4c 図の分け方（D25・D56）: 線の図と文・表の塊。どの塊にも入らない線と文字は頁の塊「図の外」
            page_truth["split"] = {"線の図": len(figures), "文・表の塊": len(split["blocks"]), "図名": split["titles"],
                                   "図の外の線": split["outside"]["lines"], "図の外の文字": split["outside"]["words"],
                                   "割りすぎの恐れ": split["oversplit"], "図の範囲": how,
                                   "結果": split_result, "試した道": tried, "分け方": splitter if splitter == "0-4c" else "図の検出",
                                   "保留した図": held_by_split,
                                   "分けられない理由": how_reason,
                                   "重なる箱": len(split["overlaps"]), "重なり": split["overlaps"],
                                   "キープランの疑い": len(suspects),
                                   "表題欄の縮尺": split["title_block"]["状態"]}
            page_truth["blocks"] = []
            summary["blocks"] += len(split["blocks"])
            summary["oversplit_pages"] += 1 if split["oversplit"] else 0
            summary["split_held_figures"] = summary.get("split_held_figures", 0) + held_by_split
            summary["split_results"][split_result] = summary["split_results"].get(split_result, 0) + 1
            summary["overlap_pages"] += 1 if split["overlaps"] else 0
            summary["overlaps"] += len(split["overlaps"])
            summary["keyplan_suspects"] += len(suspects)
            tb = split["title_block"]["状態"]
            summary["title_block"][tb] = summary["title_block"].get(tb, 0) + 1
            for block in split["blocks"]:
                page_truth["blocks"].append({"number": block["number"], "bbox_pt": block["bbox_pt"], "kind": block["kind"],
                                             "title": block["title"], "block_kind": block["block_kind"],
                                             "attached_to": block["attached_to"], "content": block["content"],
                                             "own_notes": block["own_notes"],
                                             "data": to_actual(raw, tuple(block["bbox_pt"]), PT_MM, owners=owners,
                                                               owner=block["number"]),
                                             "data_unit": "紙の上の mm（文・表の塊は縮尺を求めない）"})
                records.append(make_record(f"{block['number']}-split", f"{page_label} の塊 {block['index']}",
                                           {"種類": block["block_kind"], "付けた先": block["attached_to"],
                                            **{"線": block["content"]["lines"], "縦横でない線": block["content"]["drawing_lines"],
                                               "文字": block["content"]["words"]}},
                                           "確定", "線+文字", ["D25", "D56"],
                                           (f"頁の一番大きい線の図の {KEYPLAN_AREA_SHARE:.0%} 未満の小さな図に「"
                                            f"{block['keyplan_word']}」の文字がある。読む図から外し（読むと部材が二重になる"
                                            "・0-4c の ④）、縮尺を求めず問いにしない") if block["block_kind"] == "キープラン" else
                                           f"線の図を持たない塊（{block['block_kind']}）。図に数えず、縮尺を求めず問いにしない",
                                           page=page_label, bbox_pt=block["bbox_pt"], check="通った", depends=[f"{base}-raw"]))
            if split["outside"]["lines"] or split["outside"]["words"]:
                inside = [f["bbox_pt"] for f in figures] + [b["bbox_pt"] for b in split["blocks"]]
                page_truth["blocks"].append({"number": f"{base}-b0", "bbox_pt": None, "kind": None, "title": None,
                                             "block_kind": "図の外", "attached_to": "頁", "content": split["outside"],
                                             "own_notes": [], "data": to_actual(raw, None, PT_MM, outside_of=inside,
                                                                                 owners=owners, owner=None),
                                             "data_unit": "紙の上の mm（図の外の線と文字・表題欄を含む）"})
            why = [f"線の図 {len(figures)} が図名 {split['titles']} の {OVERSPLIT_FACTOR} 倍を超える（割りすぎ。"
                   f"この頁の線の図 {held_by_split} の縮尺を保留した）"] if split["oversplit"] else []
            why += [f"枠もすき間も無く分けられない（{how_reason}）。頁全体を 1 枚の図として仮に扱う"] if fallback else []
            why += [f"重なる箱 {len(split['overlaps'])} 組（重なる範囲の線と文字は小さい方の箱だけに入れた・"
                    + "；".join(f"{o['入れた先']} と {o['図'][1]} の {o['重なる範囲_pt']}" for o in split["overlaps"][:3])
                    + "）"] if split["overlaps"] else []
            why += [f"キープランの疑い {len(suspects)} 図（"
                    + "；".join(f"{f['number']} の「{f['keyplan_suspect']['語']}」{f['keyplan_suspect']['位置_pt']}"
                                for f in suspects[:3]) + "）"] if suspects else []
            records.append(make_record(f"{base}-split", f"{page_label} の図の分け方",
                                       {k: v for k, v in page_truth["split"].items() if k != "重なり"},
                                       "仮" if provisional else "確定", "線", ["D25", "D56"],
                                       ("・".join(why) + "。S1 の 1-3 で分け方を確かめる") if provisional else
                                       f"線の図 {len(figures)}・文・表の塊 {len(split['blocks'])}・図の外の線 "
                                       f"{split['outside']['lines']}・文字 {split['outside']['words']}（頁の塊に入れた）"
                                       "・どの線と文字も 1 つの図か塊にだけ入る",
                                       page=page_label, check="通らない" if provisional else "通った",
                                       depends=[f"{base}-raw"]))
            # 0-6（D67・D69）: 数量に使う図で決まらない図は、すぐ人に聞かず後回し（決め直す手 2-4b）。頁ごと・同じ表記ごとの
            # 組と問いの案は残し、2-4b でも決まらなかった図だけ S2 がその組で 1 問にする（D56）
            asked: dict[str, str] = {}
            page_truth["deferred_groups"] = defer_groups(figures, base, page_label)
            summary["deferred_groups"] += sum(1 for plan in page_truth["deferred_groups"] if not plan["縮尺不要から戻した時だけ"])
            summary["deferred_groups_if_restored"] += sum(1 for plan in page_truth["deferred_groups"]
                                                          if plan["縮尺不要から戻した時だけ"])
            for figure in figures:
                summary["figures"] += 1
                decision = figure["decision"]
                k = decision["mm_per_pt"]
                k_real = k if decision["state"] == "確定" else None   # 記録の実寸は縮尺が確定した図だけ（監査 T-V2-S0c-A 7）
                label = f"{page_label} の図 {figure['index']}" + (f"「{figure['title']}」" if figure.get("title") else "")
                figure_truth = {"number": figure["number"], "bbox_pt": figure["bbox_pt"], "kind": figure["kind"],
                                "title": figure["title"], "mm_per_pt": k,
                                "scale_on_page": round(k / PT_MM) if k else None, "state": decision["state"],
                                "basis": decision["basis"], "route": decision.get("route"),
                                "figure_range": fallback or figure.get("how") or "図の検出", "content": figure["content"],
                                # 0-4c の分け方を形で渡す（S1 は文字列で判定しない・監査 T-V2-S0c-A 13）
                                "分け方": {"道": "頁全体" if fallback else (figure.get("how") or "図の検出"),
                                          "結果": split_result, "分けられた": not fallback,
                                          "保留": figure.get("分け方の保留")},
                                # 0-8（D23）: 図の座標は頁の左上を仮の原点にしたまま S2 へ渡す（S2 の 2-5 で置き直す）
                                "原点": dict(PROVISIONAL_ORIGIN),
                                "clusters": [{k: c[k] for k in ("mm_per_pt", "values", "pairs")}
                                             for c in scale_clusters(figure["pairs"])[:3]],
                                "own_notes": figure["own_notes"], "keyplan_suspect": figure.get("keyplan_suspect"),
                                "notes_from": figure.get("notes_from"), "所属の保留": figure.get("所属の保留", 0),
                                "no_scale": figure.get("no_scale"), "deferred": figure.get("deferred"),
                                "数量に使う": not (figure.get("no_scale") or {}).get("縮尺不要"),
                                "scale_marks": figure.get("scale_marks") or [], "title_words": figure.get("title_words") or []}
                figure_truth["check"] = figure.get("check")
                if decision["state"] == "確定":
                    figure_truth["縮尺の比較"] = {
                        "番号": f"{figure['number']}-scale", "比_mm_per_紙pt": k,
                        "比較した比_mm_per_紙pt": decision["比較した比_mm_per_紙pt"],
                        "図": figure["number"], "根拠": decision.get("根拠") or {"照合": decision["reason"]},
                    }
                # 0-4d の契約（監査 T-V2-S0c-A 14）: 後の段は図から長さを測る前に measure_guard を呼ぶ（縮尺不要は止めて I1）
                figure_truth["測る契約"] = measure_contract(figure_truth)
                mark = figure.get("no_scale")
                if mark:
                    if mark["縮尺不要"]:
                        summary["no_scale"] += 1
                        summary["no_scale_phrases"][mark["言い回し"]] = summary["no_scale_phrases"].get(mark["言い回し"], 0) + 1
                        summary["no_scale_decided"] += 1 if decision["state"] == "確定" else 0
                    else:
                        summary["no_scale_kept"] += 1
                    records.append(make_record(f"{figure['number']}-noscale", f"{label} の縮尺の要否",
                                               {"縮尺不要": mark["縮尺不要"], "言い回し": mark["言い回し"],
                                                "当たった所": mark["当たった所"]},
                                               "仮", "文字", ["D66", "D41"], mark["理由"], page=page_label, bbox_pt=figure["bbox_pt"], mm_per_pt=k_real,
                                               check="未", depends=[f"{base}-split"]))
                if decision["state"] == "確定":
                    summary["decided"] += 1
                    summary["routes"][decision["route"]] = summary["routes"].get(decision["route"], 0) + 1
                    summary["scales"].append({"page": page, "figure": figure["index"], "scale_on_page": round(k / PT_MM),
                                              "basis": decision["basis"], "route": decision["route"]})
                    figure_truth["data"] = to_actual(raw, tuple(figure["bbox_pt"]), k, owners=owners, owner=figure["number"])
                    check = figure.get("check") or {}
                    depends = [f"{base}-split"] + ([f"{decision['source_figure']}-scale"]
                                                   if decision.get("source_figure") else [])
                    records.append(make_record(f"{figure['number']}-scale", f"{label} の縮尺",
                                               {"mm_per_pt": k, "頁の上の縮尺": f"1/{round(k / PT_MM)}",
                                                "決めた道": decision["route"], "比較": figure_truth["縮尺の比較"]}, "確定",
                                               "線" if "表記" not in (decision["basis"] or "") else "線+文字", ["D2", "D56"],
                                               decision["reason"], page=page_label, bbox_pt=figure["bbox_pt"], mm_per_pt=k_real,
                                               check="通った", depends=depends))
                    held = bool(check.get("held"))
                    if held:
                        summary["actual_held"] += 1
                    summary["actual_marked"] += len(check.get("marks", []))
                    records.append(make_record(f"{figure['number']}-actual", f"{label} の実寸化",
                                               {"線": len(figure_truth["data"]["lines"]),
                                                "文字": len(figure_truth["data"]["texts"]),
                                                "線種": figure_truth["data"]["line_styles"],
                                                "丸の候補": figure_truth["data"]["grid_marks"],
                                                "照らした寸法線": check.get("checked", 0),
                                                "印を付けた寸法線": check.get("marks", []),
                                                "保留の寸法線": check.get("保留", [])},
                                               "仮" if held else "確定", "線", ["D1", "D23"],
                                               f"寸法線 {check.get('checked', 0)} 本のうち {check.get('mismatched', 0)} 本が"
                                               f" 数字と {ACTUAL_TOLERANCE_MM:.0f}mm より離れる（{ACTUAL_MARK_MAX} 本を超え半分に届かない"
                                               f"＝合わない線を保留にして実寸化を仮にする・0-7）"
                                               if held else
                                               f"寸法線 {check.get('checked', 0)} 本のうち {check.get('mismatched', 0)} 本が"
                                               f" 数字と {ACTUAL_TOLERANCE_MM:.0f}mm より離れる（印を付けて 9-1 の検算へ）"
                                               if check.get("mismatched") else
                                               f"寸法線 {check.get('checked', 0)} 本が数字と {ACTUAL_TOLERANCE_MM:.0f}mm の中で合う",
                                               page=page_label, bbox_pt=figure["bbox_pt"], mm_per_pt=k_real,
                                               check="通った" if not check.get("mismatched") else "通らない",
                                               depends=[f"{figure['number']}-scale"]))
                else:
                    summary["undecided"] += 1
                    figure_truth["data"] = to_actual(raw, tuple(figure["bbox_pt"]), PT_MM, owners=owners,
                                                     owner=figure["number"])
                    figure_truth["data_unit"] = "紙の上の mm（縮尺が決まるまで）"
                    figure_truth["pairs"] = figure["pairs"]
                    figure_truth["question"] = asked.get(figure["number"])
                    deferred = figure.get("deferred")
                    if deferred:
                        summary["deferred"] += 1
                        reasons = deferred["道ごとの理由"]
                        summary["deferred_with_reasons"] += 1 if all(reasons.get(r) for r in ROUTES) else 0
                        proposal = deferred.get("案")
                        records.append(make_record(
                            f"{figure['number']}-scale", f"{label} の縮尺",
                            {"案": f"1/{proposal}" if proposal else None, "後回し": deferred["決め直す手"],
                             "道ごとの理由": reasons, "組": deferred.get("組")},
                            "仮" if proposal else "不明", "線", ["D2", "D56", "D67", "D69"],
                            f"0-5 の道で決まらない（{decision['reason']}）。すぐ聞かず後回し（{deferred['決め直す手']}）。"
                            "この図と、この図に頼る値は仮", page=page_label, bbox_pt=figure["bbox_pt"], mm_per_pt=k_real, check="未",
                            depends=[f"{base}-split"]))
                    else:
                        records.append(make_record(f"{figure['number']}-scale", f"{label} の縮尺", None, "不明", "線",
                                                   ["D2", "D66"], f"縮尺不要の図（{mark['言い回し']}）。{decision['reason']}"
                                                   "。決まらなくても問いにしない（D66）", page=page_label, bbox_pt=figure["bbox_pt"], mm_per_pt=k_real,
                                                   check="未", depends=[f"{base}-split", f"{figure['number']}-noscale"]))
                page_truth["figures"].append(figure_truth)
                summary["provisional_origin_figures"] += 1
            # 0-11 仮置きの棚（D67・D69）: この段で使わなかった読めた物を捨てずに置く
            for item in shelf_items(page_truth, page_label):
                records.append(item)
                kind = item["仮置き"]["使う段の手"] or "未定"
                summary["shelf"] += 1
                summary["shelf_kinds"][kind] = summary["shelf_kinds"].get(kind, 0) + 1
            truth["pages"].append(page_truth)
    if summary["provisional_origin_figures"]:
        # 0-8（D23）: 図に入っている原点は使わず、図ごとの座標（頁の左上が仮の原点）のまま S2 へ渡す。仮原点の図を数で残し、
        # S2 の 2-5 が通り芯の交点に置き直すまで「仮」（監査 T-V2-S0c-A 13）
        records.append(make_record(f"{file_number}-origin", f"{name} の図どうしの原点",
                                   {"仮原点の図": summary["provisional_origin_figures"], **PROVISIONAL_ORIGIN},
                                   "仮", "線", ["D23"], PROVISIONAL_ORIGIN["理由"], check="未",
                                   depends=[f"{file_number}"]))
    gate = exit_gate(truth["pages"], questions, reviewer=reviewer, tag=sha[:12], target=f"ファイル {name}")
    # 0-門 ③ の審査: 数で確かめられない指摘の I6 の問いと、審査役の答えの記録（監査 T-V2-S0c-A 18）。審査は唯一の正に
    # 残し、答えの後の数え直しで審査役を呼び直さない
    questions.extend(gate.pop("審査の問い"))
    records.extend(gate.pop("審査の記録"))
    truth["審査"] = gate["審査"]
    summary["shelf_check"] = shelf_check(truth["pages"])
    summary["gate"] = {k: gate[k] for k in ("全部", "決まった", "条件を満たす", "割合", "後回し", "後回しの道ごとの理由",
                                            "縮尺不要", "縮尺不要で決まった", "行き先の無い図", "比べの記録の無い確定", "仮",
                                            "人に聞く", "手拾い", "差し替え待ち", "読んでいない頁と画像の部分", "門", "進める",
                                            "上流がずれる原因", "後で詰める", "理由",
                                            "原因の候補", "決まらない図の多い頁", "審査役", "審査")}
    truth["gate"] = summary["gate"]
    # 門で止まった段は管理（翔さん）宛ての I6（inputs.json）。答えるまで開いたまま
    stop_q = gates.management_question(f"Q-S0-{sha[:12]}-gate", STAGE, f"ファイル {name} の S0", gate)
    if stop_q:
        questions.append(stop_q)
    records.append(make_record(f"S0-{sha[:12]}-gate", f"ファイル {name} の S0 の出口の門", summary["gate"],
                               {gates.GO: "確定", gates.PROVISIONAL: "仮"}.get(gate["門"], "不明"), "線",
                               ["D55", "D56", "D16", "D20", "D71"], gate["理由"],
                               page="ファイル全体", check="通らない" if gate["門"] == gates.STOP else "通った",
                               depends=[file_number], question=stop_q["番号"] if stop_q else None))
    records = [complete_record(r)[0] for r in records]
    saved = save_truth(truth, out_dir) if out_dir is not None else None
    if saved:
        records.append(complete_record(make_record(f"S0-{sha[:12]}-truth", f"ファイル {name} の唯一の正", saved, "確定", "線",
                                                   ["D3"], "実寸のデータを 1 つだけ保存した（確認用の PDF はここから書き出す）",
                                                   page="ファイル全体", check="通った", depends=[file_number]))[0])
    summary["questions"] = len(questions)
    return {"ledger": entry, "questions": questions, "records": records, "truth": truth, "saved": saved,
            "summary": summary, "ai_queries": queries}


# ---------------------------------------------------------------------------------------------
# 0-1・0-4・0-4b の答え（I5: ファイルを差し替える／手拾いにする・D50・D59）
# ---------------------------------------------------------------------------------------------
def _union(boxes: Iterable[Iterable[float]]) -> list[float] | None:
    boxes = [list(b) for b in boxes]
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def unread_mark(answer: dict[str, Any]) -> dict[str, Any]:
    """答え（差し替えた・手拾い）を頁の印（page_truth の unread・image_parts）にする"""
    return {"状態": answer["答え"], "問い": answer["問い"], "手": answer.get("手"), "差し替え": answer.get("差し替え"),
            "手拾いの証明": answer.get("手拾いの証明")}


def answer_record(number: str, target: str, answer: dict[str, Any], depends: Iterable[str]) -> dict[str, Any]:
    """差し替えの問いの答えの記録。手拾いは状態「手拾い」と D50 の証明の 4 欄、差し替えは人の答えの確定"""
    where = answer.get("場所") or {}
    page = where.get("頁") or "ファイル全体"
    box = _union(where.get("位置_pt") or []) if isinstance(where.get("位置_pt"), list) else None
    if answer["答え"] == "手拾い":
        record = make_record(number, target, "手拾い（読んでいない）", "手拾い", "人", ["D22", "D20", "D50"],
                             f"差し替えが来なかったので手拾いにした（問い {answer['問い']}）。帳票に「読んでいない」と出す",
                             page=page, bbox_pt=box, check="通った", depends=depends, question=answer["問い"])
        record["手拾いの証明"] = dict(answer["手拾いの証明"])
        return record
    return make_record(number, target, {"差し替え": answer["差し替え"], "sha256": answer.get("差し替えの sha256")}, "確定",
                       "人", ["D22", "D3"], f"差し替えのファイル「{answer['差し替え']}」が来た（問い {answer['問い']}）。"
                       "受付（0-1）から通り直して読む", page=page, bbox_pt=box, check="通った", depends=depends,
                       question=answer["問い"])


def _open_replace_question(result: dict[str, Any], question_number: str) -> dict[str, Any]:
    q = next((x for x in result.get("questions") or [] if x.get("番号") == question_number), None)
    if q is None:
        raise ValueError(f"問い {question_number} が無い")
    if q.get("打ち込む型") != REPLACE_INPUT or q.get("種類") not in REPLACE_KINDS:
        raise ValueError(f"問い {question_number} は差し替えの問い（{REPLACE_INPUT}）でない")
    if q.get("状態", "開いている") != "開いている":
        raise ValueError(f"問い {question_number} は閉じている")
    return q


def _settle_replace(result: dict[str, Any], q: dict[str, Any], answer: dict[str, Any], out_dir: Path | None,
                    now: str) -> None:
    """答えを頁の印・記録・門・唯一の正へ入れ、最後に問いを閉じる。保存できなければ何も変えない（S0Stop・answer_scale と同じ）"""
    where = q.get("差し替える物") or {}
    truth = result.get("truth") or {}
    part = where.get("部分")
    key = {"頁全体": "unread", "画像の部分": "image_parts"}.get(part)
    closed = {**q, "状態": "閉じた", "答え": answer}
    new_truth, gate = None, None
    if key and truth.get("pages") is not None:
        new_truth = copy.deepcopy(truth)
        page = next((p for p in new_truth["pages"] if p.get("page") == where.get("頁")), None)
        if page is None:
            raise ValueError(f"問い {q['番号']} の頁 {where.get('頁')} が唯一の正に無い（答えを閉じない）")
        page[key] = {**(page.get(key) or {}), **unread_mark(answer)}
        gate_all = exit_gate(new_truth["pages"], [closed if x is q else x for x in result["questions"]],
                         review=new_truth.get("審査"))   # 審査は呼び直さず保存した物で数える
        gate = {k: gate_all[k] for k in (truth.get("gate") or gate_all) if k in gate_all}
        new_truth["gate"] = gate
    directory = out_dir if out_dir is not None else (Path(result["saved"]["path"]).parent if result.get("saved") else None)
    saved = save_truth(new_truth, directory) if directory is not None and new_truth is not None else None
    # ここから元の result を変える
    for index, record in enumerate(result.get("records") or []):
        if record.get("問いの番号") == q["番号"] and record.get("段") == STAGE and record.get("値") == WAITING:
            updated = complete_record(answer_record(record["番号"], record["対象"], answer, record.get("頼った値") or []))[0]
            updated["差し替え"] = {"前の値": record["値"], "前の状態": record["状態"], "時刻": now}
            result["records"][index] = updated
    if new_truth is not None:
        page = next(p for p in truth["pages"] if p.get("page") == where.get("頁"))
        page[key] = {**(page.get(key) or {}), **unread_mark(answer)}
        truth["gate"] = gate
        summary = result.get("summary")
        if summary is not None:
            summary["gate"] = gate
        sha = truth.get("source_sha256") or ""
        for record in result["records"]:
            if record.get("番号") == f"S0-{sha[:12]}-gate":
                record["差し替え"] = {"前の値": record["値"], "前の状態": record["状態"], "時刻": now}
                record.update({"値": gate, "状態": {gates.GO: "確定", gates.PROVISIONAL: "仮"}.get(gate["門"], "不明"),
                               "理由": gate["理由"] + f"（問い {q['番号']} の答えの後に数え直した）",
                               "確かめ": "通らない" if gate["門"] == gates.STOP else "通った"})
            if saved is not None and record.get("番号") == f"S0-{sha[:12]}-truth":
                record["値"] = saved
    if saved is not None:
        result["saved"] = saved
    q.update({"状態": "閉じた", "答え": answer})


def _answer_base(q: dict[str, Any], now: str) -> dict[str, Any]:
    where = q.get("差し替える物") or {}
    page = where.get("頁")
    return {"問い": q["番号"], "手": q.get("手"), "sha256": where.get("sha256"), "頁": page,
            "部分": where.get("部分") or ("ファイル全体" if page is None else "頁全体"), "時刻": now,
            "場所": {"ファイル": where.get("ファイル"), "頁": f"{where.get('ファイル')}#p{page}" if page else "ファイル全体",
                     "位置_pt": where.get("位置_pt") or "頁全体"}}


def answer_hand_pick(result: dict[str, Any], question_number: str, out_dir: Path | None = None) -> dict[str, Any]:
    """I5 の「手拾いにする」（0-4 の ③・D50）: 差し替えが来ない頁・画像の部分・ファイルを手拾いにする。証明の 4 欄（場所・手・
    試した道・問いと答え）を記録に付け、頁の印・門・唯一の正をそろえてから問いを閉じる。戻り値は答え（流し直しの page_answers）"""
    q = _open_replace_question(result, question_number)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    answer = _answer_base(q, now)
    usual = {"画像だけの頁": f"線・文字のデータが無い（{q.get('理由')}）",
             "画像の部分": f"画像の部分は線・文字のデータでない（{q.get('理由')}）",
             "壊れたファイル": f"ファイルが読めない（{q.get('理由')}）",
             "JWW": "JWW を読む処理がまだ無い（0-4b）"}[q["種類"]]
    answer.update({"答え": "手拾い", "差し替え": None, "手拾いの証明": {
        "場所": answer["場所"], "手": q.get("手"),
        "試した道": [f"通常の道（CAD から出した PDF の線・文字のデータで読む）: {usual}",
                   f"通常でない時の道（差し替えのファイルを頼む・問い {q['番号']}）: 差し替えが来なかった",
                   "それも無い時の扱い（0-4）: 手拾いにし、帳票に「読んでいない」と出す"],
        "問いと答え": f"{q['番号']}: 「手拾いにする」（{q.get('問い')}）"}})
    _settle_replace(result, q, answer, out_dir, now)
    return answer


def answer_replacement(inputs: list[tuple[str, bytes]], result: dict[str, Any], question_number: str,
                       replacement: tuple[str, bytes], out_dir: Path | None = None) -> dict[str, Any]:
    """I5 の「ファイルを置く」（0-1 の ②・0-4・0-4b）: 差し替えのファイルを入力の一式に入れ、受付（0-1）を通り直す。
    ファイルの問い（壊れた・JWW）はそのファイルと入れ替え、頁と画像の部分の問いは差し替えのファイルを足して元の頁に
    「差し替えた」の印を付ける。差し替えのファイルも読めなければ問いを開いたまま ValueError。
    戻り値 {answer（流し直しの page_answers）, inputs（新しい一式）, received（0-1 の通り直し）}"""
    q = _open_replace_question(result, question_number)
    new_name, new_content = replacement
    new_entry = ledger_entry(new_name, new_content)
    if new_entry["broken"]:
        raise ValueError(f"差し替えの「{new_name}」も読めない（{new_entry['reason']}・問い {question_number} は開いたまま）")
    where = q.get("差し替える物") or {}
    if where.get("頁") is None:
        names = [n for n, _c in inputs]
        if where.get("ファイル") not in names:
            raise ValueError(f"問い {question_number} のファイル「{where.get('ファイル')}」が入力の一式に無い")
        new_inputs = [(new_name, new_content) if n == where.get("ファイル") else (n, c) for n, c in inputs]
    else:
        new_inputs = list(inputs) + [(new_name, new_content)]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    answer = _answer_base(q, now)
    answer.update({"答え": "差し替えた", "差し替え": new_name, "差し替えの sha256": new_entry["sha256"], "手拾いの証明": None})
    received = receive(new_inputs)
    _settle_replace(result, q, answer, out_dir, now)
    return {"answer": answer, "inputs": new_inputs, "received": received}


def run_inputs(files: list[tuple[str, bytes]], out_dirs: list[Path | None] | None = None, splitter: str = "0-4c",
               page_answers: Iterable[dict[str, Any]] = (), roles_for=None, **options: Any) -> dict[str, Any]:
    """入口（0-1〜0-門）: 入力の一式を 1 度で受け付け（同じ指紋は 1 つ）、まとめた後のファイルごとに run_document を流す
    （監査 T-V2-S0c-A 10）。壊れたファイル・JWW は唯一の正を作らず（truth=None）、差し替えの問い（I5）を返す。
    戻り値 {received, items: 入力の順に {file, same_as, result（まとめた物は None）, questions, records}}"""
    page_answers = list(page_answers)
    received = receive(files, page_answers=page_answers)
    items = []
    for index, ((name, content), slot) in enumerate(zip(files, received["inputs"])):
        if slot["entry"] is None:
            items.append({"file": name, "same_as": slot["same_as"], "result": None, "questions": [], "records": []})
            continue
        entry = received["files"][slot["entry"]]
        own = f"S0-file-{entry['sha256'][:12]}"          # 受付の記録と問いは指紋で引く（同じ名前の別ファイルと混ぜない）
        out_dir = out_dirs[index] if out_dirs else None
        roles = roles_for(index, entry, content) if roles_for else {}
        result = run_document(name, content, out_dir=out_dir, entry=entry, splitter=splitter,
                              page_answers=page_answers, **{**options, **roles})
        items.append({"file": name, "same_as": None, "result": result,
                      "questions": [q for q in received["questions"] if q.get("番号") == f"Q-{own}"] + result["questions"],
                      "records": [r for r in received["records"] if str(r.get("番号")).startswith(own)] + result["records"]})
    return {"received": received, "items": items}


def _gate_cause(figure: dict[str, Any]) -> str:
    """決まらない線の図の、原因の候補の分類（記録の数で上流を調べる手がかり）"""
    values = max((c.get("values") or 0 for c in figure.get("clusters") or []), default=0)
    if (figure.get("分け方") or {}).get("保留"):
        return "割りすぎの頁で縮尺を保留した（S1 の 1-3 で分け方を確かめる）"
    if figure.get("own_notes"):
        return "図の中の表記はあるが寸法の対で照らせない"
    if values >= MIN_PAIRS:
        return "寸法の対の比はそろうが表記と照らせない（同じ頁に決まった図も無い）"
    if values:
        return "寸法の対が少なく、図の中の表記も無い"
    return "寸法の対も図の中の表記も無い"


def used_texts(figure: dict[str, Any]) -> list[bool]:
    """確定の図の文字のうち、S0 で使った物（縮尺の表記と、寸法の数字＝0-5 の比・0-7 の検算に使う）の印。
    並びは figure["data"]["texts"] と同じ。使わなかった文字（注記・符号・図名など）は 0-11 の棚に置く"""
    notes = {n.get("text") for n in figure.get("own_notes") or []}
    return [t.get("text") in notes or dimension_value(t.get("text") or "") is not None
            for t in (figure.get("data") or {}).get("texts") or []]


def shelf_items(page_truth: dict[str, Any], page_label: str) -> list[dict[str, Any]]:
    """0-11 仮置きの棚（D67・D69・D71）: 頁の、この段で使わなかった読めた物（文・表の塊の文字と数・縮尺不要の図の文字と
    寸法の数字と決まった縮尺・後回しの図の比の候補・縮尺の決まった図の使わなかった文字）を棚の記録にする。
    置いた物には「棚」に番号を付ける。行き先の初めは全部「未定（使う段で決める）」"""
    out: list[dict[str, Any]] = []
    for block in page_truth.get("blocks") or []:
        texts = (block.get("data") or {}).get("texts") or []
        number = f"{block['number']}-shelf"
        first = {"種類": block["block_kind"], "文字の数": len(texts), "数": numbers_in(texts),
                 "置き場": f"唯一の正の {page_truth['page']} 頁の塊 {block['number']}"}
        bbox = block.get("bbox_pt") or None
        out.append(shelf_record(number, f"{page_label} の塊 {block['number']}（{block['block_kind']}）の文字と数", first,
                                "S0 0-3・0-4c", "", "文・表の塊。使う段の手は後の段で決め、8-2b で行き先を数える",
                                "線の図を持たない塊の文字と数（表の数・注記や特記の文）。S0 では使わない",
                                page_label, bbox, [block["number"].rsplit("-", 1)[0] + "-split"], source="文字"))
        block["棚"] = number
    for figure in page_truth.get("figures") or []:
        texts = (figure.get("data") or {}).get("texts") or []
        number = f"{figure['number']}-shelf"
        bbox = figure["bbox_pt"]
        split = figure["number"].rsplit("-", 1)[0] + "-split"
        if not figure.get("数量に使う", True):
            first = {"縮尺": f"1/{figure['scale_on_page']}" if figure.get("state") == "確定" else None,
                     "文字の数": len(texts), "数": numbers_in(texts),
                     "置き場": f"唯一の正の {page_truth['page']} 頁の図 {figure['number']}"}
            out.append(shelf_record(number, f"{page_label} の縮尺不要の図 {figure['number']} の文字と寸法の数字", first,
                                    "S0 0-4d・0-5", "2-11c",
                                    "縮尺不要の図。書いてある寸法の数字と文字は S2 の 2-11c で S3 へ渡す。線を測った長さは"
                                    "使わない（D69）",
                                    "縮尺不要の図（D66）。決まった縮尺は拾えていた実績として残す（1-3b で数量に使う図に戻れば使う）",
                                    page_label, bbox, [split, f"{figure['number']}-noscale"], rules=("D66", "D67", "D69", "D16")))
            figure["棚"] = number
        elif figure.get("state") != "確定" and figure.get("deferred"):
            deferred = figure["deferred"]
            first = {"比の候補": [f"1/{round(c['mm_per_pt'] / PT_MM)}（寸法の数字 {c['values']} 種）"
                                  for c in figure.get("clusters") or []],
                     "案": f"1/{deferred['案']}" if deferred.get("案") else None, "数": numbers_in(texts),
                     "置き場": f"唯一の正の {page_truth['page']} 頁の図 {figure['number']}（紙の上の mm）"}
            out.append(shelf_record(number, f"{page_label} の後回しの図 {figure['number']} の縮尺の手がかり", first,
                                    "S0 0-5", (deferred.get("決め直す手") or "").split()[0] if deferred.get("決め直す手") else "",
                                    "0-5 の道で縮尺が決まらない数量に使う図（D67）。比の候補と寸法の数字を 2-4b に渡す",
                                    "後回しの図の縮尺の手がかり。行き先は使う段で決める（後回しの経緯は別の欄）",
                                    page_label, bbox, [split, f"{figure['number']}-scale"], source="線",
                                    rules=("D67", "D69", "D16"),
                                    deferral={"決め直す手": deferred.get("決め直す手"),
                                              "道ごとの理由": dict(deferred.get("道ごとの理由") or {}),
                                              "組": deferred.get("組")}))
            figure["棚"] = number
        elif figure.get("state") == "確定":
            # 縮尺が決まった図でも、S0 で使ったのは縮尺の表記と寸法の数字だけ。ほかの文字は 1 件ずつ位置つきで棚へ
            marks = used_texts(figure)
            ratio = figure.get("mm_per_pt")
            unused = [{"文字": t.get("text"), "bbox_mm": t.get("bbox_mm"), "並び": i,
                       "bbox_紙pt": [v / ratio for v in t["bbox_mm"]] if ratio and t.get("bbox_mm") else None}
                      for i, (t, used) in enumerate(zip(texts, marks)) if not used]
            figure["文字の使い道"] = {"使った": sum(marks), "棚": len(unused)}
            if not unused:
                continue
            first = {"文字": unused, "置き場": f"唯一の正の {page_truth['page']} 頁の図 {figure['number']} の文字（実寸 mm）"}
            out.append(shelf_record(f"{number}-texts", f"{page_label} の図 {figure['number']} の S0 で使わなかった文字",
                                    first, "S0 0-3・0-9", "",
                                    "縮尺の決まった図の、縮尺の表記と寸法の数字でない文字（注記・符号・図名など）。使う段の手は後の"
                                    "段で決め、8-2b で行き先を数える",
                                    "S0 は縮尺の表記と寸法の数字だけを使う。ほかの文字は捨てずに棚へ（監査 T-V2-S0c-A 17）",
                                    page_label, bbox, [f"{figure['number']}-actual"], source="文字",
                                    mm_per_pt=figure.get("mm_per_pt")))
            figure["棚"] = f"{number}-texts"
    return out


def shelf_check(pages: list[dict[str, Any]]) -> dict[str, Any]:
    """0-11 の確かめ: 読めた物（線の図と塊）の全部が、この段で使ったか棚に置いたか。縮尺の決まった図は、文字ごとに
    使った（縮尺の表記・寸法の数字）か棚に置いたかを数える（図を使っただけで文字を網羅から外さない）"""
    items = [(f, "図") for p in pages for f in p.get("figures") or []] + [(b, "塊") for p in pages for b in p.get("blocks") or []]
    used = [x for x, kind in items if kind == "図" and x.get("state") == "確定" and x.get("数量に使う", True)]
    shelved = [x for x, _ in items if x.get("棚") and x not in used]
    neither = [x["number"] for x, _ in items if x not in used and not x.get("棚")]
    texts_total = texts_used = texts_shelved = 0
    texts_neither: list[str] = []
    for figure in used:
        n = len((figure.get("data") or {}).get("texts") or [])
        ways = figure.get("文字の使い道") or {"使った": 0, "棚": 0}
        texts_total += n
        texts_used += ways["使った"]
        texts_shelved += ways["棚"] if figure.get("棚") else 0
        if ways["使った"] + (ways["棚"] if figure.get("棚") else 0) != n:
            texts_neither.append(figure["number"])
    return {"図と塊": len(items), "使った": len(used), "棚": len(shelved), "どちらでもない": neither,
            "確定の図の文字": texts_total, "文字を使った": texts_used, "文字を棚に置いた": texts_shelved,
            "文字がどちらでもない図": texts_neither}


# 0-5 の 2 つの道を比べて決めた時の「照らした物」（decide_scale と ①〜③ の道が書く basis の全部）
COMPARED_BASES = frozenset({"寸法の対と表記", "寸法の対と同じ頁のほかの図", "寸法の対（少ない）と表記",
                            "寸法の対（少ない）と同じ頁のほかの図", "同じ頁で同じ表記の決まった図",
                            "表題欄の縮尺と同じ頁の決まった図",
                            "人の答え"})   # 人の答え（answer_scale・D19）は人が確かめた縮尺なので比べの記録に数える


def _decided_with_comparison(figure: dict[str, Any], answered: dict[str, Any]) -> bool:
    """図と比較元、または図と閉じた回答を照合する（D55・D69）。"""
    basis = figure.get("basis")
    ratio = figure.get("mm_per_pt")
    if not figure.get("route") or basis not in COMPARED_BASES or not ratio or ratio <= 0:
        return False
    number = figure["number"]
    if basis == "人の答え":
        evidence = figure.get("答え") or {}
        q = answered.get(evidence.get("問い")) or {}
        denominator = figure.get("scale_on_page")
        return bool(denominator and q.get("答え") == evidence.get("縮尺") == f"1/{denominator}"
                    and (number in q["図"] if q.get("図") else figure.get("question") == q.get("番号"))
                    and _agree(ratio, denominator * PT_MM))
    comparison = figure.get("縮尺の比較") or {}
    other = comparison.get("比較した比_mm_per_紙pt")
    return bool(comparison.get("図") == number and comparison.get("番号") == f"{number}-scale"
                and comparison.get("根拠") and comparison.get("比_mm_per_紙pt") == ratio
                and isinstance(other, (float, int)) and _agree(ratio, other))


def exit_gate(pages: list[dict[str, Any]], questions: Iterable[dict[str, Any]] = (),
              reviewer: Callable[[dict[str, Any]], Any] | None = None,
              min_ratio: float = gates.EXIT_MIN_RATIO, max_open: int = gates.EXIT_MAX_OPEN,
              tag: str = "x", target: str = "", review: dict[str, Any] | None = None) -> dict[str, Any]:
    """0-門（D55・D66・D67・D69・D71）: 出口の条件を数量に使う線の図だけで数える（文・表の塊と縮尺不要の図は分母に入れない）。
    条件 = 数量に使う図の全部が、縮尺が決まった（2 つの道の比べの記録つき）／後回し（決め直す手と 0-5 の道ごとの理由つき）
    ／人に聞く（その図を閉じる開いた問いが questions に実在する）のどれかに入っている。画像だけの頁と混ざる頁の画像の部分は
    差し替え待ち（問いが実在）・手拾い（D50 の証明の 4 欄）・差し替えた のどれか（監査 T-V2-S0c-A 10・11）。
    結果は 3 つ（D71）: どれにも入らない図・比べの記録の無い確定・印の無い画像の頁と画像の部分・問いの無い取り出せない頁・線を
    取り出せた頁が 0 は、次の段に渡す縮尺と実寸が変わり得るので「進めない」。それ以外で、決まった割合が min_ratio
    未満か、後回し・人に聞く・手拾い・仮の分け方の件数が max_open を超える時は「仮で進める」（後で詰める に原因と数）。
    ③ reviewer（審査役 Q12）は渡された時だけ、Q12 の型で結果の表・門の数・プログラムの検算（review_facts）を見せて呼ぶ。
    指摘は 1 つずつプログラムが検算と照らし（check_review_point）、計算で確かめた「ありえない」だけで止める（上流がずれる）。
    数で確かめられない指摘は捨てずに I6 の問い（審査）にし、答えるまで「後で詰める」に数える。人が「直す」と答えた指摘は
    直すまで止める。審査役の答えは AI:Q12 の記録にそのまま残す（D16）。review（前に保存した審査）を渡すと、審査役を
    呼ばずに今の問いの状態で数え直す（答えの後の数え直し）。結果は gate の「審査」「審査の問い」「審査の記録」（監査
    T-V2-S0c-A 18）"""
    questions = [q for q in questions if isinstance(q, dict)]
    questions = list(questions)
    answered = {q["番号"]: q for q in questions if q.get("種類") == "縮尺" and q.get("状態") == "閉じた"}
    open_q = [q for q in questions if q.get("状態", "開いている") == "開いている"]
    open_numbers = {q["番号"] for q in open_q}
    figure_question = {f: q["番号"] for q in open_q for f in q.get("図") or []}
    scale_questions = [q for q in open_q if q.get("種類") == "縮尺"]
    figures = [f for p in pages for f in p.get("figures") or []]
    quantity = [f for f in figures if f.get("数量に使う", True)]
    no_scale = [f for f in figures if not f.get("数量に使う", True)]
    total = len(quantity)
    decided_all = [f for f in quantity if f.get("state") == "確定"]
    no_comparison = [f["number"] for f in decided_all if not _decided_with_comparison(f, answered)]
    decided = len(decided_all) - len(no_comparison)
    open_ = [f for f in quantity if f.get("state") != "確定"]
    deferred = [f for f in open_ if f.get("deferred")]
    reasoned = [f for f in deferred if (f["deferred"].get("決め直す手") or "").strip()
                and all(((f["deferred"].get("道ごとの理由") or {}).get(r)) for r in ROUTES)]
    asked = [f for f in open_ if f not in reasoned
             and (f.get("question") in open_numbers or f["number"] in figure_question)]
    nowhere = [f["number"] for f in open_ if f not in reasoned and f not in asked]
    scans = [p for p in pages if p.get("kind") == "image_only"]
    scans_unmarked = [p["page"] for p in scans if not unread_settled(p.get("unread"), open_numbers)]
    parts = [p for p in pages if p.get("image_parts")]
    parts_unmarked = [p["page"] for p in parts if not unread_settled(p.get("image_parts"), open_numbers)]
    unread_marks = [p.get("unread") for p in scans] + [p.get("image_parts") for p in parts]
    hand_picked = sum(1 for m in unread_marks if isinstance(m, dict) and m.get("状態") == "手拾い")
    waiting = sum(1 for m in unread_marks if isinstance(m, dict) and m.get("状態") == WAITING)
    errors = [p for p in pages if p.get("error")]
    errors_unasked = [p["page"] for p in errors if p.get("question") not in open_numbers]
    extracted = [p for p in pages if not p.get("error")]
    split_provisional = sum(1 for p in pages if (p.get("split") or {}).get("割りすぎの恐れ")
                            or (p.get("split") or {}).get("図の範囲") == "頁全体（仮）"
                            or (p.get("split") or {}).get("重なる箱") or (p.get("split") or {}).get("キープランの疑い"))
    ratio = decided / total if total else 0.0
    causes: dict[str, int] = {}
    for f in open_:
        key = _gate_cause(f)
        causes[key] = causes.get(key, 0) + 1
    by_page: dict[int, int] = {}
    for p in pages:
        n = sum(1 for f in p.get("figures") or [] if f.get("state") != "確定" and f.get("数量に使う", True))
        if n:
            by_page[p["page"]] = n
    if split_provisional:
        causes["図の分け方が仮（割りすぎの恐れ・頁全体・重なる箱・キープランの疑い）の頁"] = split_provisional
    upstream = {"行き先の無い図（決まった・後回し・人に聞く のどれにも入らない）": len(nowhere),
                "比べの記録の無い確定の図（縮尺が変わり得る）": len(no_comparison),
                "手拾いの印の無い画像だけの頁": len(scans_unmarked),
                "差し替え待ちか手拾いの印の無い画像の部分": len(parts_unmarked),
                "問いの無い取り出せない頁": len(errors_unasked),
                "線を取り出せた頁が 0（入力が無いか全部が取り出せない）": 0 if extracted else 1}
    opened = len(deferred) + len(scale_questions) + waiting + hand_picked + len(errors) + split_provisional
    shortfall: dict[str, int] = {}
    if total and ratio < min_ratio:
        shortfall[f"縮尺が決まらない数量に使う図（決まった割合 {ratio:.1%} が {min_ratio:.0%} 未満）"] = total - decided
    if not total and extracted:
        shortfall["数量に使う線の図が 0（文・表の塊と縮尺不要の図だけ）"] = 1
    if opened > max_open:
        shortfall[f"後回し・人に聞く・手拾い・仮の分け方が {max_open} を超える"] = opened
    if deferred:
        shortfall["後回しの図（S2 の 2-4b で決め直す）"] = len(deferred)
    if errors and not errors_unasked:
        shortfall["取り出せない頁（人に聞いている）"] = len(errors)
    shortfall[ACTUAL_MARK_REASON] = sum(len((f.get("check") or {}).get("marks", ())) for f in quantity)
    result = gates.outcome(upstream, shortfall)
    reason_ok = "全部に道ごとの理由つき" if len(reasoned) == len(deferred) else f"{len(deferred) - len(reasoned)} 図に理由か決め直す手が無い"
    reason_head = (f"数量に使う図 {total}（縮尺不要 {len(no_scale)} を分母から外した）のうち縮尺が決まった図 {decided}（{ratio:.1%}）"
              f"・後回し {len(deferred)}（{reason_ok}）・人に聞く {len(scale_questions)} 問・行き先の無い図 {len(nowhere)}"
              f"・仮の分け方の頁 {split_provisional}・読んでいない頁と画像の部分 {len(unread_marks)}（差し替え待ち {waiting}"
              f"・手拾い {hand_picked}）")
    reason = reason_head + _gate_tail(result)
    gate = {"段": STAGE, "条件": "数量に使う図の全部が 決まった（比べの記録つき）／後回し（決め直す手と道ごとの理由つき）／人に聞く"
                                 "（問いが実在）のどれか（縮尺不要は分母に入れない）／画像だけの頁と画像の部分が差し替え待ち"
                                 "（問いが実在）か手拾い（証明の 4 欄）か差し替えた",
            "全部": total, "決まった": decided, "条件を満たす": total - len(nowhere) - len(no_comparison),
            "割合": round(ratio, 4), "後回し": len(deferred), "後回しの道ごとの理由": reason_ok,
            "縮尺不要": len(no_scale), "縮尺不要で決まった": sum(1 for f in no_scale if f.get("state") == "確定"),
            "行き先の無い図": nowhere, "印の無い図": nowhere, "比べの記録の無い確定": no_comparison,
            "仮": split_provisional, "人に聞く": len(scale_questions), "手拾い": hand_picked, "差し替え待ち": waiting,
            "読んでいない頁と画像の部分": len(unread_marks),
            "印の無い画像の頁": scans_unmarked, "印の無い画像の部分": parts_unmarked,
            "取り出せない頁": [p["page"] for p in errors], "問いの無い取り出せない頁": errors_unasked,
            "線を取り出せた頁": len(extracted), "頁": len(pages),
            "上限": {"割合": min_ratio, "件数": max_open}, **result, "理由": reason,
            "原因の候補": sorted(causes.items(), key=lambda kv: -kv[1]),
            "決まらない図の多い頁": sorted(by_page.items(), key=lambda kv: -kv[1])[:10],
            "審査役": "呼んでいない（AI なし）"}
    # 0-門 ③ 審査（D55・D38・Q12）。審査役が見るのは数を数えた後の門（数え直す前）と結果の表と検算
    asked_review: list[dict[str, Any]] = []
    review_records: list[dict[str, Any]] = []
    if reviewer is not None:
        review, asked_review, review_records = _review(reviewer, gate, figures, tag, target)
    review = review or {"呼んだ": False}
    if review.get("呼んだ"):
        gate["審査役"] = "呼んだ（Q12）" + ("" if reviewer is not None else "・保存した審査で数え直した")
    states = {q.get("番号"): q.get("状態", "開いている") for q in questions}
    if review.get("呼んだ"):
        points = review.get("指摘") or []
        passed = sum(1 for p in points if p.get("確かめ") == "通った")
        to_fix = sum(1 for p in points if p.get("問いの番号") and states.get(p["問いの番号"]) == FIX_WAITING)
        people = sum(1 for p in points if p.get("確かめ") == "未"
                     and states.get(p.get("問いの番号"), "開いている") == "開いている")
        review = {**review, "人へ": people, "直す待ち": to_fix}
        upstream["審査役の指摘を計算で確かめた（ありえない所）"] = passed
        upstream["人が直すと答えた審査の指摘（直す待ち）"] = to_fix
        shortfall["審査役の指摘（数で確かめられない・人に聞いている）"] = people
        failure_question = review.get("失敗の問いの番号")
        if review.get("失敗") and states.get(failure_question) != "閉じた":
            shortfall["審査役の答えが得られない（審査なし）"] = 1
        result = gates.outcome(upstream, shortfall)
        gate.update(result)
        gate["理由"] = (reason_head + f"・審査役の指摘 {len(points)}（数で通った {passed}・数え直して違う "
                                      f"{review.get('数え直して違う', 0)}・人へ {people}・直す待ち {to_fix}"
                                      + ("・審査役の答えなし" if review.get("失敗") else "") + "）" + _gate_tail(result))
    gate.update({"審査": review, "審査の問い": asked_review, "審査の記録": review_records})
    return gate


def _gate_tail(result: dict[str, Any]) -> str:
    return (f"。門: {result['門']}"
            + ("（" + "・".join(f"{k} {v}" for k, v in result["上流がずれる原因"]) + "）" if result["上流がずれる原因"] else ""))


# ---------------------------------------------------------------------------------------------
# 0-門 ③ 審査役（Q12・D38・D55）の指摘の検算と I6（監査 T-V2-S0c-A 18）
# ---------------------------------------------------------------------------------------------
_Q12 = json.loads((Path(__file__).with_name("prompts") / "Q12.json").read_text(encoding="utf-8"))
STAGE_NAME = "受付と実寸化"          # stages.json の S0 の名前
Q12_PROMPT = _Q12["prompt"].replace("{段の名前}", STAGE_NAME)
FIX_WAITING = "直す待ち"              # I6 で「直す」と答えた問い（直すまで開いたまま・門は止める）
REVIEW_KINDS = ("行き先の無い図", "比べの記録の無い確定", "印の無い画像の頁", "印の無い画像の部分",
                "問いの無い取り出せない頁", "線を取り出せた頁が 0")   # S0 のプログラムが数で白黒を付ける種類（検算）
REVIEW_SHOWN = ("条件", "全部", "決まった", "条件を満たす", "割合", "後回し", "人に聞く", "手拾い", "仮", "縮尺不要", "門")


def review_facts(gate: dict[str, Any]) -> list[dict[str, Any]]:
    """門の数から、数で白黒の付く「ありえない所」を 1 行ずつ（審査役に見せる検算・指摘を照らす相手）"""
    out = []
    for number in gate.get("行き先の無い図") or []:
        out.append({"何": "行き先の無い図", "行": number, "数字": "行き先 0",
                    "理由": "決まった・後回し（決め直す手と道ごとの理由つき）・人に聞く（問いが実在）のどれにも入らない",
                    "止める範囲": f"{number} の縮尺と実寸"})
    for number in gate.get("比べの記録の無い確定") or []:
        out.append({"何": "比べの記録の無い確定", "行": number, "数字": "比べの記録 0",
                    "理由": "縮尺を確定にしたが 2 つの道を比べた記録が無い（縮尺が変わり得る）", "止める範囲": f"{number} の縮尺と実寸"})
    for key, what in (("印の無い画像の頁", "差し替え待ちの問いも手拾いの印も無い画像だけの頁"),
                      ("印の無い画像の部分", "差し替え待ちの問いも手拾いの印も無い画像の部分"),
                      ("問いの無い取り出せない頁", "取り出せないのに問いが無い頁")):
        for page in gate.get(key) or []:
            out.append({"何": key, "行": f"頁 {page}", "数字": "印 0" if "印" in key else "問い 0", "理由": what,
                        "止める範囲": f"頁 {page}"})
    if "線を取り出せた頁" in gate and not gate["線を取り出せた頁"]:
        out.append({"何": "線を取り出せた頁が 0", "行": "全体", "数字": f"取り出せた頁 0／{gate.get('頁', 0)}",
                    "理由": "入力が無いか、全部が取り出せない", "止める範囲": "S0 の全部"})
    return out


def _plain(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).replace(" ", "").replace("　", "")


def check_review_point(point: dict[str, Any], facts: list[dict[str, Any]]) -> tuple[str, dict[str, Any] | None]:
    """審査役の指摘 1 つをプログラムの検算で確かめる（Q12 の check・after.json の Q12）。
    通った＝プログラムが数える種類で、同じ行の検算があり、指摘の数字がその検算の数字にある／通らない＝プログラムが数える
    種類だが、数え直すとその行・数字の事実が無い（捨てる）／未＝プログラムが数えない種類か、数字が無い（人へ I6）"""
    kind = _plain(point.get("合わない相手"))
    said = re.findall(r"\d+", _plain(point.get("数字")))
    if kind not in REVIEW_KINDS or not said:
        return "未", None
    for fact in facts:
        if fact["何"] == kind and _plain(fact["行"]) == _plain(point.get("行")) \
                and set(said) <= set(re.findall(r"\d+", _plain(fact["数字"]))):
            return "通った", fact
    return "通らない", None


def _review(reviewer: Callable[[dict[str, Any]], Any], gate: dict[str, Any], figures: list[dict[str, Any]], tag: str,
            target: str) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """審査役を Q12 の型で呼び、指摘を検算で確かめ、数で確かめられない指摘を I6 の問いにし、答えを記録に残す"""
    facts = review_facts(gate)
    table = [{"番号": f["number"], "状態": f.get("state"), "数量に使う": f.get("数量に使う", True),
              "頁の上の縮尺": f.get("scale_on_page"), "決めた道": f.get("route"), "照らした物": f.get("basis"),
              "後回し": bool(f.get("deferred")), "問い": f.get("question")} for f in figures]
    number = f"Q12-S0-{tag}"
    answer, _attempts = gates.review_attempts(reviewer, {
        "型": "Q12", "番号": number, "役": "審査役", "問い": Q12_PROMPT, "表": table,
        "検算": facts,
        "門の数": {k: gate[k] for k in REVIEW_SHOWN if k in gate}})
    error = answer.get("失敗")
    where = target or "このファイル"
    points: list[dict[str, Any]] = []
    asked: list[dict[str, Any]] = []
    findings = getattr(answer, "findings", None)
    if findings is None:
        findings = [{"指摘": raw} for raw in answer.get("ありえない", []) if isinstance(raw, dict)]
    for finding in findings:
        point = finding["指摘"]
        if "確かめ" in finding:
            verdict, fact = finding["確かめ"], finding["検算"]
        else:
            verdict, fact = check_review_point(point, facts)
        item = {**{k: point.get(k) for k in ("行", "数字", "合わない相手", "理由")}, "確かめ": verdict,
                "当たった検算": fact["行"] if fact else None, "問いの番号": None}
        points.append(item)
        if verdict == "未":
            q = question(f"Q-S0-{tag}-review-{len(points)}", "審査", f"{where} の{STAGE_NAME}",
                         f"審査役の指摘（数で確かめられない）: {point.get('行')}・{point.get('数字')}・"
                         f"{point.get('合わない相手')}・{point.get('理由')}。図面を確かめてください",
                         "プログラムの検算に当たらない指摘は捨てずに人へ（after.json の Q12「通らない時」）",
                         candidates=gates.I6_CHOICES, stops="なし（答えるまで 後で詰める に数える）")
            q.update({"手": "0-門", "入力の型": "I6",
                      "受ける形": {"選んだ": list(gates.I6_CHOICES), "理由": "空は受けない（直す時は、どこを直すか）"}})
            item["問いの番号"] = q["番号"]
            asked.append(q)
    counts = {k: sum(1 for p in points if p["確かめ"] == v) for k, v in
              (("数で通った", "通った"), ("数え直して違う", "通らない"), ("人へ", "未"))}
    review = {"呼んだ": True, "番号": number, "指摘": points, "検算": facts, "失敗": error, **counts}
    if error:
        q = gates.review_failure_question(number, STAGE, "0-門", f"{where} の{STAGE_NAME}", error)
        asked.append(q)
        review["失敗の問いの番号"] = q["番号"]
        rec = make_record(f"S0-{tag}-review-ai", f"{where} の審査役（Q12）", None, "不明", "AI:Q12", ["D38", "D55", "D16"],
                          f"審査役の答えが得られない（{error}）", page="ファイル全体", check="通らない", question=q["番号"])
    else:
        rec = make_record(f"S0-{tag}-review-ai", f"{where} の審査役（Q12）の指摘",
                          [{k: p[k] for k in ("行", "数字", "合わない相手", "確かめ", "当たった検算", "問いの番号")}
                           for p in points], "仮", "AI:Q12", ["D38", "D55", "D16"],
                          f"指摘 {len(points)}（数で通った {counts['数で通った']}・数え直して違う {counts['数え直して違う']}"
                          f"・人へ {counts['人へ']}）", page="ファイル全体", check="未" if counts["人へ"] else "通った",
                          question=number)
    rec["AI の答え"] = answer
    return review, asked, [complete_record(rec)[0]]


def answer_review(result: dict[str, Any], question_number: str, chosen: str, reason: str, who: str,
                  out_dir: Path | None = None) -> dict[str, Any]:
    """0-門 の I6 の答え（inputs.json の I6・D59）: 審査の問い（数で確かめられない指摘）と、門で止まった管理宛ての問い。
    このままでよい＝理由つきで閉じる／直す＝どこを直すかを残し「直す待ち」（直すまで門は止める）。審査の問いは、
    保存した審査（truth の「審査」）で門を数え直し、門の記録と唯一の正をそろえてから問いを閉じる（D19・answer_scale と同じ）"""
    q = next((x for x in result.get("questions") or [] if x.get("番号") == question_number), None)
    if q is None or q.get("種類") not in ("審査", "門"):
        raise KeyError(f"I6 の問い（審査・門）が無い: {question_number}")
    answer = gates.i6_answer(chosen, reason, who)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    state = "閉じた" if chosen == "このままでよい" else FIX_WAITING
    truth = result.get("truth") or {}
    gate = None
    if q["種類"] == "審査" and truth.get("pages") is not None:
        after = [{**x, "状態": state, "答え": answer} if x is q else x for x in result["questions"]]
        gate_all = exit_gate(truth["pages"], after, review=truth.get("審査"))
        gate = {k: gate_all[k] for k in (truth.get("gate") or gate_all) if k in gate_all}
        directory = out_dir if out_dir is not None else (Path(result["saved"]["path"]).parent if result.get("saved") else None)
        if directory is not None:
            result["saved"] = save_truth({**truth, "gate": gate}, directory)   # 保存できなければ S0Stop（問いを閉じない）
        truth["gate"] = gate
        if result.get("summary") is not None:
            result["summary"]["gate"] = gate
        sha = truth.get("source_sha256") or ""
        for record in result.get("records") or []:
            if record.get("番号") == f"S0-{sha[:12]}-gate":
                record["差し替え"] = {"前の値": record.get("値"), "前の状態": record.get("状態"), "時刻": now}
                record.update({"値": gate, "状態": {gates.GO: "確定", gates.PROVISIONAL: "仮"}.get(gate["門"], "不明"),
                               "理由": gate["理由"] + f"（問い {question_number} の答えの後に数え直した）",
                               "確かめ": "通らない" if gate["門"] == gates.STOP else "通った"})
            if result.get("saved") and record.get("番号") == f"S0-{sha[:12]}-truth":
                record["値"] = result["saved"]
    for record in result.get("records") or []:
        if record.get("問いの番号") == question_number:
            record["人の確かめ"] = answer
    for point in (truth.get("審査") or {}).get("指摘") or []:
        if point.get("問いの番号") == question_number:
            point["人の確かめ"] = {"答え": chosen, "理由": answer["理由"]}
    result.setdefault("records", []).append(complete_record(make_record(
        f"{question_number}-answer", q.get("対象") or "S0 の門", answer, "確定", "人",
        ["D55", "D59", "D19"], f"I6 の答え（{chosen}）: {answer['理由']}", page="ファイル全体",
        check="通った" if chosen == "このままでよい" else "通らない", question=question_number))[0])
    q.update({"状態": state, "答え": answer})
    return result


def answer_scale(result: dict[str, Any], question_number: str, denominator: int, raw: PageRaw | None = None,
                 out_dir: Path | None = None, *, grid_axes_by_figure=None) -> dict[str, Any]:
    """0-6 の答え（D19・D56）: 縮尺の問いを閉じ、その問いの図（頁ごと・同じ表記の組）の縮尺の記録を人の答えで
    差し替える（その図に頼る値だけ流し直す）。raw（その頁の生のデータ）で図の実寸化をやり直す。実寸化は page_figures と
    同じ一意の所属（重なる箱の線は小さい方の図だけ）で行い、後回しを答えに置き換え、門を数え直し、唯一の正（0-9）を
    保存し直してから問いを閉じる（監査 T-V2-S0c-A 3）。保存先は out_dir か、前に保存した result["saved"] の置き場。
    raw が無い・別の頁の時と、保存できない時は何も変えない（ValueError／S0Stop。紙の上の mm のまま「確定」にしない・
    監査 T-V2-S1-A 5）"""
    q = next((x for x in result["questions"] if x["番号"] == question_number), None)
    if q is None or q["種類"] != "縮尺":
        raise KeyError(f"縮尺の問いが無い: {question_number}")
    if q["状態"] == "閉じた":
        return result
    if denominator <= 0:
        raise ValueError("縮尺の分母は正の数")
    k = round(denominator * PT_MM, 5)
    numbers = set(q.get("図") or [question_number[len("Q-"):-len("-scale")]])
    truth = result.get("truth") or {}
    targets = [(page, figure) for page in truth.get("pages", []) for figure in page.get("figures", [])
               if figure["number"] in numbers]
    if targets and raw is None:
        raise ValueError(f"問い {question_number} の図を実寸にする頁の生のデータが無い（答えを閉じない）")
    if raw is not None and any(page.get("page") != raw.page for page, _ in targets):
        raise ValueError(f"問い {question_number} の図の頁と、渡された生のデータの頁 {raw.page} が違う（答えを閉じない）")
    if any((f.get("分け方") or {}).get("保留") or f.get("所属の保留") for _, f in targets):
        q["受けなかった答え"] = {"理由": "先に図の境目と寸法線の所属を確かめてください"}
        return result
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    # 1) 先に全部を計算する（元の result はまだ変えない）
    owners_of = {}
    pairs = dimension_pairs(raw) if targets else []
    checks = {}
    updates: dict[str, dict[str, Any]] = {}
    for page, figure in targets:
        if id(page) not in owners_of:
            owners = page_owners(raw, page, dimension_points(pairs))
            owners_of[id(page)] = (owners, *owned_dimensions(pairs, owners))
        owners, by_owner, held = owners_of[id(page)]
        owned_pairs = by_owner[figure["number"]]
        if held[figure["number"]] or (q.get("実寸の再確認") and not owned_pairs):
            q["受けなかった答え"] = {"理由": "元の寸法線と数字の所属を確かめてから縮尺を入力してください"}
            return result
        check = check_actual(owned_pairs, k, grid_axes=(grid_axes_by_figure or {}).get(figure["number"]))
        checks[figure["number"]] = check
        data = to_actual(raw, tuple(figure["bbox_pt"]), k, owners=owners, owner=figure["number"])
        before = {"state": figure.get("state"), "deferred": figure.get("deferred")}
        updates[figure["number"]] = {"page": page.get("page"), "before": before, "fields": {
            "mm_per_pt": k, "scale_on_page": denominator, "state": "確定", "basis": "人の答え", "route": "人",
            "data": data, "check": check, "deferred": None, "question": question_number,
            "答え": {"問い": question_number, "縮尺": f"1/{denominator}", "時刻": now,
                    "前の状態": before["state"], "前の後回し": (before["deferred"] or {}).get("決め直す手")}}}

    if any(check["back_to_question"] or check["held"] for check in checks.values()):
        q["受けなかった答え"] = {"答え": f"1/{denominator}", "検算": checks,
                                "理由": "図面の寸法と合わないため、縮尺を確かめてください"}
        return result

    def apply(pages: list[dict[str, Any]]) -> None:
        for page in pages:
            for figure in page.get("figures", []):
                if figure["number"] in updates:
                    figure.update(updates[figure["number"]]["fields"])
                    figure.pop("data_unit", None)

    closed = {**q, "状態": "閉じた", "答え": f"1/{denominator}"}
    gate = None
    new_truth = None
    if truth.get("pages") is not None:
        new_truth = copy.deepcopy(truth)
        apply(new_truth["pages"])
        gate_all = exit_gate(new_truth["pages"], [closed if x is q else x for x in result["questions"]],
                         review=new_truth.get("審査"))   # 審査は呼び直さず保存した物で数える
        gate = {key: gate_all[key] for key in (truth.get("gate") or gate_all) if key in gate_all}
        new_truth["gate"] = gate
    directory = out_dir if out_dir is not None else (Path(result["saved"]["path"]).parent if result.get("saved") else None)
    saved = save_truth(new_truth, directory) if directory is not None and new_truth is not None else None
    # 2) 全部そろった後で元の result に入れ、最後に問いを閉じる
    for record in result["records"]:
        if record.get("番号") in {f"{n}-scale" for n in numbers}:
            record["差し替え"] = {"前の値": record["値"], "前の状態": record["状態"], "時刻": now}
            record.update({"値": {"mm_per_pt": k, "頁の上の縮尺": f"1/{denominator}", "決めた道": "人"}, "状態": "確定",
                           "出どころ": "人", "理由": f"人の答え（問い {question_number}）", "確かめ": "通った"})
    if truth.get("pages") is not None:
        apply(truth["pages"])
    for number, update in updates.items():
        data = update["fields"]["data"]
        record_number = f"{number}-actual"
        result["records"] = [r for r in result["records"] if r.get("番号") != record_number]
        result["records"].append(complete_record(make_record(
            record_number, f"図 {number} の実寸化", {"線": len(data["lines"]), "文字": len(data["texts"]), "検算": checks[number]},
            "確定", "線", ["D1", "D23", "D19", "D25"],
            f"人の答えの縮尺 1/{denominator} で実寸にした（問い {question_number}・重なる箱の線と文字は小さい方の図だけ）",
            page=f"p{update['page']}", check="通った", depends=[f"{number}-scale"]))[0])
    summary = result.get("summary")
    if gate is not None:
        truth["gate"] = gate
        if summary is not None:
            summary["gate"] = gate
            for update in updates.values():
                if update["before"]["state"] != "確定":
                    summary["decided"] = summary.get("decided", 0) + 1
                    summary["undecided"] = max(summary.get("undecided", 0) - 1, 0)
                    if update["before"]["deferred"]:
                        summary["deferred"] = max(summary.get("deferred", 0) - 1, 0)
        sha = truth.get("source_sha256") or ""
        for record in result["records"]:
            if record.get("番号") == f"S0-{sha[:12]}-gate":
                record["差し替え"] = {"前の値": record["値"], "前の状態": record["状態"], "時刻": now}
                record.update({"値": gate, "状態": {gates.GO: "確定", gates.PROVISIONAL: "仮"}.get(gate["門"], "不明"),
                               "理由": gate["理由"] + f"（問い {question_number} の答えの後に数え直した）",
                               "確かめ": "通らない" if gate["門"] == gates.STOP else "通った"})
    if saved is not None:
        result["saved"] = saved
        sha = truth.get("source_sha256") or ""
        for record in result["records"]:
            if record.get("番号") == f"S0-{sha[:12]}-truth":
                record["値"] = saved
    q.update({"状態": "閉じた", "答え": f"1/{denominator}"})
    return result
