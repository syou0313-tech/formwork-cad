"""読取のハーネス v2 の S1「頁の役目」（決定 30・2026-12-01・板 T-V2-S1）。AI は判断する役の Q2・Q16 と審査役の Q12 で、
どちらも差し替えられる口（judge・reviewer）。渡さなければ呼ばない（費用 0）。

設計書 `harness_v2/steps.json` の S1 の手と、当てる決まり:
| 手 | すること | 決まり | 通常でない時（②）／それも無い時（③） |
|---|---|---|---|
| 1-1 表題欄 | 欄の見出し（図名・図面番号・設計年月日・縮尺・改訂）の右と下の文字を値にする | — | 図名の欄が空なら図面リストを図番で引く（下の注）→ 頁の端の帯の一番大きい図名らしい文字 → 頁全体の一番大きい図名らしい文字／図名なしで 1-6 へ |
| 1-2 図名の辞書 | 同義語のデータベース（`s1_synonyms.json`）で役目を引き、図の中身の形（伏図・リスト・軸組図は符号らしい語の数）で確かめる | D24 | 引けない・中身と食い違う頁は 1-6 |
| 1-3 図の分け方の確かめ | 設計書 v2.51 の 1-3（分けるのは S0 の 0-4c・キープランも S0 の ④ で塊にした）。図ごとに図名と役目を付ける（図の題を辞書で引く・題の無い図は頁の役目を仮に）。1 枚の図の中に、一番強い組の半分以上の数字の種類がある 2 つ目の寸法の組があり、縮尺が 15% 以上離れれば分け方が違うとみて人に「1 枚の図ですか」。図を検出できない頁は頁ごとに 1 問。題の無い図は、線の端が図名の付いた図の線とつながれば隣の図の一部（その図名と役目）、近くの図名の付いた図と縮尺が違えば別の図、近くに図名の付いた図が無ければ別の図（仮）、どれでも決まらなければ頁ごとに 1 問（図名の数だけの候補と「別の図」） | D25・D2 | 違う時と図を検出できない頁は人に「ここで分かれていますか」 |
| 1-3b 縮尺不要の確かめ | S0 の 0-4d で縮尺不要にした図の役目（図の役目・無ければ頁の役目）が数量に使う図（`QUANTITY_ROLES`）なら縮尺不要を外す。S0 で決まった縮尺はそのまま使い、決まらなければ S0 が残した道ごとの理由で 0-6 の後回し（2-4b）。数量に使わない役目なら縮尺不要のまま | D66・D56 | 役目の決まらない頁（1-6 で人に回った頁）の図は縮尺不要のまま仮にし、役目が決まった流し直しで確かめ直す |
| 1-4 階 | 図名の階の言い回しをデータベースで引く。伏図の階は床の階で、支える柱は 1 つ下の階。1-3 の図がある時は図ごと（図の題の階 → 頁の階が 1 つならその階）。柱の位置の照らしは S2 の後（確かめ「未」） | D26・D24 | 伏図・伏図の図に階が無い時は、図番の連番・図の中の高さの記号（辞書の種類「高さの記号」）・頁の並びから根拠つきの候補を出して人に聞く（I3・仮にしない・答え `answer_floor` まで読まない）。階の辞書は確定の行だけで引き、候補の行（`add_floor_candidate`）は問いの根拠の候補にだけ使って、人の答えで確定する（`confirm_floor_phrase`・次の流しは育った辞書で問いなし）。Q16 が候補を出した場合も人が確かめるまで使わない |
| 1-5 版 | 同じ図番が 2 枚以上なら改訂の欄の日付の新しい物、無ければ版の記号の並び（設計年月日だけでは選ばない）。Q2 より先 | D27 | 比べられない・日付と記号が食い違う時は人に聞き、答えまで読まない |
| 1-6 辞書に無い図名 | Q2（judge・実際の AI は ai_roles.make_judge）に選ばせ、答えを「候補」の行としてデータベースに足す。候補で決まった役目は仮。図名の文字は切り出しの文字データと照らし（照合と受理を分ける）、図番は組と番号で前後の頁と照らす。同じ言い回しの行と違う答えは、その行の見直しの候補（履歴つき） | D14・D18・D24・D54 | 「不明」・図名の文字が合わない・図番の前後（同じ組で同じ役目）や同じ図名の並びと食い違う答えは人に聞く |
| 1-7 審査 | 伏図の無い階・リストの無い組・同じ階の伏図が 2 枚をプログラムが数で挙げる（止める範囲つき）。Q12（reviewer・実際の AI は ai_roles.make_reviewer）には表の数字と検算だけを見せ、指摘は種類・行・数字でプログラムが確かめる | D6・D38 | 確かめられない指摘は捨てずに人への問い・数え直して違う指摘は記録だけ |
| 1-8 記録 | 1 件ごとに record_schema.json の形（段 S1）。根拠の位置の bbox_mm は確定の縮尺の図だけの実寸、紙の上の位置は単位つきの別の欄（`s0.evidence_location`）。AI の問いの番号ごとの開閉と依存は `ai_questions`（監査 T-V2-S0c-A 7） | D16 | 埋まらない欄は「不明」 |
| 1-門 出口の門 | 行き先の無い頁 0・数量に使う役目の図に縮尺不要 0 を x／y で測る（分母は読む頁・古い版は外す）。人に聞くは役目の無い頁と開いている問い（境目・題の無い図・階・版・審査）。結果は 進める／仮で進める／進めない（`gates.py`・D71）: 読む頁が 0・役目も問いも無い頁・手拾いの証明の欠け・1-3b の後に残った縮尺不要は「進めない」（管理宛ての I6）、割合が EXIT_MIN_RATIO 未満か件数が EXIT_MAX_OPEN を超えるだけなら「仮で進める」。1-7 の審査の数を門の記録に結ぶ | D55・D38・D6・D16・D20・D50・D71 | 進めない時は上流から原因を調べる |

決めた事（設計書に無い・decided.md 2026-12-01）:
- 1-1 の ② の前に「図面リストを図番で引く」を足した。表題欄に図番があって図名の欄が空の頁（岐阜の 4 頁）は、同じ組の
  図面リストの頁の行が図名の正。積算士も図面リストで引く。プログラムだけで決まる（AI も推測も使わない）。
- 出口の門の EXIT_MAX_OPEN は設計書に既定が無いので 20（人に何十問も聞く前に止める）。EXIT_MIN_RATIO は設計書の既定 95%。
- 初めの辞書の行は、製品の既存の図の種類の決まり（`reading/figures.py`）と設計書の例から作り、状態は確定（出どころに書いた）。
"""
from __future__ import annotations

import json
from collections import Counter
from dataclasses import replace
import re
import unicodedata
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from src.services.harness_v2 import gates
from src.services.harness_v2 import s0_intake as s0

# 15: 門で数えた問いと手拾いの根拠を実在する記録からたどれるようにする。
VERSION = "harness-v2-s1-15"  # 14: 1-3 は S0 の図の「分け方」（道・結果・分けられた・保留）を形で引き、文字列「図の検出」だけで分けられたかを決めない・割りすぎは頁の「結果」で見る（監査 T-V2-S0c-A 13）。13: 階の辞書は確定の行だけで引き候補の行は問いの根拠にして答えで確定（監査 4）・根拠の位置は実寸と紙の上を分け AI の問いの台帳を出す（監査 7）・人が指した図とキープランの範囲を除いた図は流し直すまで読まない（監査 8・T-V2-S0c-A）。12: 1-3b 読まない頁の縮尺不要の図の題を照らす（数量の図題は矛盾の保留で聞く・版待ちは仮）・戻した図は後回しの組つき（監査 T-V2-S0c-A 19）。11: 見えたとおりの字面は切り出しの原文と一字一句（空白だけ除く）・原文と整形値を分けて残す・形の問い直しは同じ問いに通算 1 回・審査役の例外は不明の記録へ（監査 T-V2-S0c-A 6）。10: 1-門は 進める／仮で進める／進めない（D71・gates.py・止めたら管理宛ての I6）・行き先の無い頁は役目も問いも無い頁・1-3b の残りと審査の数を門に結ぶ（監査 T-V2-S0c-A 9）。9: 1-3b 縮尺不要の確かめ（D66・数量に使う役目の図の縮尺不要を外す・決まらなければ後回し）。8: 監査 T-V2-S1-A 6（1-4 図ごとの階・根拠つきの階の候補・階の答えの入口）。 7: 監査 T-V2-S1-A 8（1-6 の図番の並び・図名の文字の照合・辞書の見直しの候補）。 6: 監査 T-V2-S1-A 4（割りすぎの頁の題の無い図・キープランの疑いを聞く）。 2: 1-3 図の分け方の確かめ（設計書 v2.48）・3: Q2・Q12 を実際の AI で呼ぶ口（ai_roles.py）
#                               4: 監査 T-V2-S1-A の 7・10・11・13（版を Q2 の前に・審査の指摘を行と数字で確かめる・記録・門）
#                               5: 監査 T-V2-S1-A の 1・2・3（表題欄を右下 → 四隅 → 下端・右端の順に 1 つの欄・図面リストの食い違いを
#                                  人へ・中身の確かめを符号の並び方で・線の端の接点を実際の距離で・確かめられない分け方を仮に）
STAGE = "S1"
SYNONYMS_PATH = Path(__file__).with_name("s1_synonyms.json")

# 設計書 prompts/Q2.json・Q12.json の写し（この置き場の prompts/・版 v2.51）。型に無い問いは作らない（D14）
_Q2 = json.loads((Path(__file__).with_name("prompts") / "Q2.json").read_text(encoding="utf-8"))
_Q12 = json.loads((Path(__file__).with_name("prompts") / "Q12.json").read_text(encoding="utf-8"))
Q2_CHOICES = list(_Q2["choices"])
Q2_PROMPT = _Q2["prompt"]
Q12_PROMPT = _Q12["prompt"].replace("{段の名前}", "頁の役目")
PLAN_ROLES = ("基礎伏図", "床伏図・梁伏図")
NOT_READ = "型枠に関係しない"
# 1-3b（D66）: 数量に使う図の役目（設計書の「伏図・軸組図・断面リスト・詳細図」を Q2 の選択肢に当てた物。
# 断面図は寸法を測る図なので入れる。工区図・特記仕様・型枠に関係しない は数量を測らない・decided.md 2026-12-01）
QUANTITY_ROLES = ("基礎伏図", "床伏図・梁伏図", "柱・梁・基礎リスト", "断面図", "軸組図", "詳細図")

# 表題欄の見出し（NFKC・空白なし・大文字）。「その他」は値にしない見出し
LABELS = {
    "図名": ("図名", "図面名称", "図面名", "TITLE", "DRAWINGTITLE", "DRAWINGNAME"),
    "図番": ("図面番号", "図番", "DWGNO", "DWG.NO", "DWG.NO.", "DRAWINGNO", "DRAWINGNO."),
    "日付": ("設計年月日", "年月日", "日付", "作成日", "作成年月日", "DATE"),
    "版": ("改訂", "改訂記号", "版", "REV", "REV.", "REVISION"),
    "縮尺": ("縮尺", "SCALE"),
    "工事名": ("工事名", "工事名称", "件名", "PROJECT"),
    "その他": ("図面分類番号", "ファイル番号", "設計者", "管理建築士", "会社名", "事務所名"),
}
EXIT_MIN_RATIO = gates.EXIT_MIN_RATIO   # 1-門（D55）: 決まった割合の下限（設計書の既定）
EXIT_MAX_OPEN = gates.EXIT_MAX_OPEN     # 1-門: 仮と人に聞く頁の数の上限（設計書に既定が無い・decided.md）
VALUE_RIGHT_REACH = 25.0      # 見出しの右で値とみる距離（見出しの文字の高さの倍数）
VALUE_ROW_SHARE = 1.2         # 見出しと同じ行とみる、中心の高さの差（文字の高さの倍数）
VALUE_BELOW_REACH = 3.0       # 見出しの下で値とみる距離（文字の高さの倍数）
VALUE_BELOW_SPREAD = 10.0     # 見出しの下の値が右へはみ出してよい幅（文字の高さの倍数）
LABEL_CLUSTER_SHARE = 0.15    # 表題欄の見出しが固まるとみる距離（頁の長い辺に対する割合）
TITLE_MAX_CHARS = 40          # これより長い文字は注記の文（図名にしない）
TITLE_TAILS = ("図", "リスト", "表", "書")
EDGE_SHARE = 0.15             # 頁の端の帯（1-1 の ②）の幅（頁に対する割合）
CORNER_SHARE = 1 / 3          # 頁の隅の枠（1-1 の ②）の大きさ（頁の辺に対する割合）
MEMBER_SYMBOLS_PLAN = 5       # 伏図とみる、符号らしい語の数（1-2 の中身の確かめ）
MEMBER_SYMBOLS_LIST = 3       # リスト・軸組図とみる数
_MEMBER = re.compile(r"^[A-Z]{1,4}\d{1,3}[A-Z]?$")
_GRID_NAME = re.compile(r"^[XY][A-Z]?\d{1,3}[A-Z]?$")   # 通り芯の名前（X1・Y12・XA7）。部材の符号に X・Y で始まる物は無いとみる
LAYOUT_LINE_TOL = 1.0         # 同じ行・列とみる中心のずれ（符号の文字の高さの中央値の倍数）
TABLE_LINE_SHARE = 0.5        # 表とみる、1 本の行か列に並ぶ符号の割合
TABLE_MAX_LINES = 2           # 表とみる、行か列の少ない方の数の上限（見出しの行か列）
PLAN_MIN_LINES = 3            # 伏図とみる、符号の行と列の数の下限
_NUMBER_TOKEN = re.compile(r"^[A-Z]{1,4}-?\d{1,4}[A-Z]?$")
_NUMBER_HEAD = re.compile(r"^[A-Z]{1,4}-$")
_DIGITS = re.compile(r"^\d{1,4}$")
_SUFFIX = re.compile(r"(（[^）]*）|\([^)]*\)|【[^】]*】|\[[^\]]*\])+$")
_KANJI = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def norm(text: Any) -> str:
    return unicodedata.normalize("NFKC", str(text or "")).replace(" ", "").replace("　", "").replace("‐", "-") \
        .replace("−", "-").replace("―", "-")


def _label_kind(text: str) -> str | None:
    key = norm(text).upper()
    for kind, words in LABELS.items():
        if key in words:
            return kind
    return None


def _boxes(words: Iterable[dict[str, Any]], size: tuple[float, float]) -> list[dict[str, Any]]:
    """語を pt の箱に。縦書き（縦に長い語）の文字の大きさは幅"""
    width, height = size
    out = []
    for word in words or []:
        box = word.get("bbox_2d")
        text = norm(word.get("text"))
        if not text or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        x0, y0, x1, y1 = (float(v) for v in box)
        b = {"text": text, "raw": str(word.get("text")), "x0": x0 * width, "y0": y0 * height, "x1": x1 * width, "y1": y1 * height, "frac": (x0, y0, x1, y1)}
        b["h"] = max(b["y1"] - b["y0"], 0.1)
        vertical = len(text) > 1 and (b["y1"] - b["y0"]) > 1.5 * (b["x1"] - b["x0"])
        b["size"] = (b["x1"] - b["x0"]) if vertical else b["h"]
        out.append(b)
    return out


# ---------------------------------------------------------------------------------------------
# 0. 記録と問い（D16・段 S1）
# ---------------------------------------------------------------------------------------------
def record(number: str, target: str, value: Any, state: str, source: str, rules: Iterable[str], reason: str,
           page: str | None, check: str = "未", depends: Iterable[str] = (), question: str | None = None,
           ai_answer: Any = None, bbox_pt: list[float] | None = None, mm_per_pt: float | None = None) -> dict[str, Any]:
    """bbox_pt は根拠の位置（紙の上の pt）。紙の上の位置は「紙の上の位置」の欄（単位つき）に残し、実寸の bbox_mm は縮尺
    mm_per_pt が決まった図だけ算出する（決まらなければ空にして「実寸」の欄に訳・s0.evidence_location・監査 T-V2-S0c-A 7）。
    値が辞書で、その中の欄が空なら「不明」にする（1-8 の ②・監査 T-V2-S1-A 11）"""
    if isinstance(value, dict):
        value = {k: ("不明" if v is None or v == "" else v) for k, v in value.items()}
    out = s0.make_record(number, target, value, state, source, rules, reason, page=page, check=check,
                         depends=depends, question=question, bbox_pt=bbox_pt, mm_per_pt=mm_per_pt)
    out["段"] = STAGE
    out["AI の答え"] = ai_answer
    return s0.complete_record(out)[0]


def real_mm_per_pt(figure: dict[str, Any] | None) -> float | None:
    """記録の実寸に使う縮尺（1pt あたりの実寸 mm）。S0 で縮尺が「確定」した図だけ（仮・不明・縮尺不要は None＝実寸は欠測）。
    S1 の図（split の item）は S0 の図の縮尺（item["縮尺"]＝頁の上の縮尺の分母・縮尺の状態）から"""
    if not figure:
        return None
    if figure.get("state") == "確定" and figure.get("mm_per_pt"):
        return float(figure["mm_per_pt"])
    if figure.get("縮尺の状態") == "確定" and figure.get("縮尺"):
        return float(figure["縮尺"]) * s0.PT_MM
    return None


def question(number: str, kind: str, target: str, ask: str, reason: str, candidates: Iterable[Any] = (),
             stops: str = "", form: str | None = None) -> dict[str, Any]:
    """form は人が打ち込む形（inputs.json の I1〜I7・D59）"""
    out = s0.question(number, kind, target, ask, reason, candidates, stops)
    out["段"] = STAGE
    if form:
        out["入力の型"] = form
    return out


# ---------------------------------------------------------------------------------------------
# 1-1 表題欄
# ---------------------------------------------------------------------------------------------
def _labels(boxes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """見出しの語。「図」「名」が並んだ 2 語は 1 つの「図名」の見出し"""
    labels = []
    for b in boxes:
        kind = _label_kind(b["text"])
        if kind:
            labels.append({**b, "kind": kind, "parts": [id(b)]})
    for a in boxes:
        if a["text"] != "図":
            continue
        for c in boxes:
            if c["text"] == "名" and abs((c["y0"] + c["y1"]) / 2 - (a["y0"] + a["y1"]) / 2) < a["h"] * 0.6 \
                    and 0 <= c["x0"] - a["x1"] < a["h"] * 2:
                labels.append({**a, "text": "図名", "x1": c["x1"], "kind": "図名", "parts": [id(a), id(c)]})
    return labels


REGIONS = ("右下", "左下", "右上", "左上", "下端", "右端")   # 1-1 の表題欄を探す順（設計書 1-1 の ②: 右下 → 四隅 → 下端・右端）


def _region(label: dict[str, Any], size: tuple[float, float]) -> str | None:
    """見出しの中心がある枠（隅は頁の辺の CORNER_SHARE・端の帯は EDGE_SHARE）。どの枠にも無ければ None（表題欄とみない）"""
    width, height = size
    cx, cy = (label["x0"] + label["x1"]) / 2 / width, (label["y0"] + label["y1"]) / 2 / height
    right, left = cx >= 1 - CORNER_SHARE, cx <= CORNER_SHARE
    bottom, top = cy >= 1 - CORNER_SHARE, cy <= CORNER_SHARE
    for name, inside in (("右下", right and bottom), ("左下", left and bottom), ("右上", right and top), ("左上", left and top),
                         ("下端", cy >= 1 - EDGE_SHARE), ("右端", cx >= 1 - EDGE_SHARE)):
        if inside:
            return name
    return None


def _title_block_labels(labels: list[dict[str, Any]], size: tuple[float, float]) -> list[dict[str, Any]]:
    """表題欄の見出しだけを残す（監査 T-V2-S1-A 1: 頁の全体から種類ごとに別の場所を選ばない）。
    見出しを、近い（LABEL_CLUSTER_SHARE）か同じ端の帯（下端・右端）に並ぶ物どうしで 1 つの欄にまとめ、
    右下 → 左下 → 右上 → 左上 → 下端 → 右端 の順に、見出しの種類が 2 つ以上そろう欄を探す（無ければ 1 つの欄）。
    欄の中で同じ種類の見出しが何か所にもある時は、ほかの種類の見出しが近くに一番多くそろう物"""
    if not labels:
        return []
    width, height = size
    reach = LABEL_CLUSTER_SHARE * max(size)

    def near(a: dict[str, Any], b: dict[str, Any]) -> bool:
        return abs(a["x0"] - b["x0"]) <= reach and abs(a["y0"] - b["y0"]) <= reach

    def band(a: dict[str, Any]) -> str | None:
        cx, cy = (a["x0"] + a["x1"]) / 2 / width, (a["y0"] + a["y1"]) / 2 / height
        return "下端" if cy >= 1 - EDGE_SHARE else ("右端" if cx >= 1 - EDGE_SHARE else None)

    parent = list(range(len(labels)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, a in enumerate(labels):
        for j in range(i + 1, len(labels)):
            b = labels[j]
            if near(a, b) or (band(a) is not None and band(a) == band(b)):
                parent[find(i)] = find(j)
    clusters: dict[int, list[dict[str, Any]]] = {}
    for i, label in enumerate(labels):
        clusters.setdefault(find(i), []).append(label)
    ranked = []
    for members in clusters.values():
        regions = [r for r in (_region(m, size) for m in members) if r]
        if not regions:
            continue
        kinds = {m["kind"] for m in members if m["kind"] != "その他"}
        ranked.append((0 if len(kinds) >= 2 else 1, min(REGIONS.index(r) for r in regions), -len(kinds), members))
    if not ranked:
        return []
    chosen = min(ranked, key=lambda t: t[:3])[3]

    def score(label: dict[str, Any]) -> int:
        return len({o["kind"] for o in chosen if o["kind"] != label["kind"] and near(o, label)})

    out = []
    for kind in {label["kind"] for label in chosen}:
        mine = [(score(label), label) for label in chosen if label["kind"] == kind]
        best = max(sc for sc, _ in mine)
        out += [label for sc, label in mine if sc == best]
    return out


def _score(label: dict[str, Any], b: dict[str, Any], labels: list[dict[str, Any]]) -> float | None:
    """見出し label の値として語 b を採る近さ（小さいほど近い）。値にならなければ None"""
    h = label["h"]
    cy_l, cy_b = (label["y0"] + label["y1"]) / 2, (b["y0"] + b["y1"]) / 2
    dx = b["x0"] - label["x1"]
    if abs(cy_b - cy_l) <= VALUE_ROW_SHARE * h and -0.5 * h <= dx <= VALUE_RIGHT_REACH * h:
        blocking = [o for o in labels if o is not label and abs((o["y0"] + o["y1"]) / 2 - cy_l) <= VALUE_ROW_SHARE * h
                    and label["x1"] <= o["x0"] < b["x0"]]
        if not blocking:
            return dx + 2 * abs(cy_b - cy_l)
    dy = b["y0"] - label["y1"]
    if -0.2 * h <= dy <= VALUE_BELOW_REACH * h and b["x1"] > label["x0"] and b["x0"] < label["x1"] + VALUE_BELOW_SPREAD * h:
        return dy + 0.5 * abs(b["x0"] - label["x0"]) + h          # 同じ行の右を下より先に
    return None


def _join(parts: list[dict[str, Any]], key: str = "text") -> str:
    return "".join(p[key] for p in sorted(parts, key=lambda p: (round(p["y0"] / max(p["h"], 1.0)), p["x0"])))


def literal_text(text: Any) -> str:
    """一字一句の照合に使う字面（after.json ①）。空白は字でないので除き、ほかの字は整形しない（全角と半角は別の字）"""
    return re.sub(r"\s", "", str(text or ""))


def literal_match(said: Any, target: dict[str, Any]) -> bool:
    """「見えたとおり」の欄と照らす文字の照合。target={文字, 一字一句}。一字一句が偽（切り出しの原文が無く、整形した値しか
    無い時）は整形した値どうしで比べる（監査 T-V2-S0c-A 6）"""
    if target.get("一字一句"):
        return literal_text(said) == literal_text(target["文字"])
    return norm(said) == norm(target["文字"])


def literal_target(row: dict[str, Any]) -> dict[str, Any] | None:
    """頁の図名を照らす相手。切り出しの原文があれば一字一句、図面リストなど整形した値しか無ければ整形して比べる"""
    if row.get("図名の原文"):
        where = {"表題欄": "表題欄の切り出し"}.get(row.get("図名の出どころ"), row.get("図名の出どころ") or "頁")
        return {"文字": row["図名の原文"], "一字一句": True, "相手": f"{where}の文字（原文）"}
    if row.get("図名"):
        return {"文字": row["図名"], "一字一句": False, "相手": f"{row.get('図名の出どころ') or '頁'}の図名（整形した値）"}
    return None


def title_fields(boxes: list[dict[str, Any]], size: tuple[float, float]) -> dict[str, Any]:
    """見出しごとの値と、見出しの並ぶ範囲（表題欄の範囲・pt）"""
    every = _labels(boxes)
    used = {i for label in every for i in label["parts"]}
    labels = _title_block_labels(every, size)
    values: dict[int, list[dict[str, Any]]] = {}
    for b in boxes:
        if id(b) in used:
            continue
        scored = [(s, i) for i, label in enumerate(labels) if (s := _score(label, b, labels)) is not None]
        if scored:
            values.setdefault(min(scored)[1], []).append(b)
    fields: dict[str, Any] = {}
    raw: dict[str, str] = {}
    parts: dict[str, list[str]] = {}
    for i, label in enumerate(labels):
        if label["kind"] == "その他" or i not in values:
            continue
        fields.setdefault(label["kind"], _join(values[i]))
        raw.setdefault(label["kind"], _join(values[i], "raw"))
        parts.setdefault(label["kind"], [p["text"] for p in sorted(values[i], key=lambda p: (round(p["y0"] / max(p["h"], 1.0)), p["x0"]))])
    area = None
    if labels:
        area = [min(b["x0"] for b in labels), min(b["y0"] for b in labels),
                max(max(b["x1"] for b in labels), *(v["x1"] for vs in values.values() for v in vs)),
                max(max(b["y1"] for b in labels), *(v["y1"] for vs in values.values() for v in vs))]
    return {"fields": fields, "labels": sorted({label["kind"] for label in labels}), "area_pt": area,
            "parts": parts, "raw": raw}       # raw: 見出しごとの値の原文（整形しない・after.json ① の一字一句）。parts: 見出しごとの値の語（つながない・S0 の ③ が縮尺の表記を 1 語ずつ読む）


def _title_like(text: str, db: list[dict[str, Any]]) -> bool:
    """図名らしい文字: 辞書で引けて、図の種類の語（辞書の末尾の言い回し・図・リスト・表・書）で終わる
    （「下部地盤改良」のような注記の語を図名にしない）"""
    tail = stem(text)
    if not tail or len(tail) > TITLE_MAX_CHARS or lookup_role(text, db) is None:
        return False
    ends = [norm(r["言い回し"]) for r in db if r["種類"] == "図名" and r["照らし方"] in ("末尾", "一致")]
    return tail.endswith(TITLE_TAILS) or any(tail.endswith(e) for e in ends)


def read_title_block(words: list[dict[str, Any]], size: tuple[float, float], drawing_list: dict[str, str] | None = None,
                     synonyms: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """1-1。{図名, 図名の出どころ, 図番, 日付, 版, 縮尺の表記, 工事名, 表題欄の範囲}"""
    db = synonyms if synonyms is not None else load_synonyms()
    boxes = _boxes(words, size)
    found = title_fields(boxes, size)
    fields = found["fields"]
    out = {"図名": fields.get("図名") or None, "図名の出どころ": "表題欄" if fields.get("図名") else None,
           "図名の原文": found["raw"].get("図名") if fields.get("図名") else None,
           "図番": fields.get("図番") or None, "日付": fields.get("日付") or None, "版": fields.get("版") or None,
           "縮尺の表記": fields.get("縮尺") or None, "工事名": fields.get("工事名") or None,
           "表題欄の範囲": found["area_pt"], "表題欄の見出し": found["labels"]}
    if out["図名"]:
        return out
    if out["図番"] and drawing_list and drawing_list.get(norm(out["図番"]).upper()):
        out.update({"図名": drawing_list[norm(out["図番"]).upper()], "図名の出どころ": "図面リスト"})
        return out
    width, height = size
    titles = [b for b in boxes if _title_like(b["text"], db)]
    edge = [b for b in titles if b["x0"] >= (1 - EDGE_SHARE) * width or b["y0"] >= (1 - EDGE_SHARE) * height
            or b["x1"] <= EDGE_SHARE * width or b["y1"] <= EDGE_SHARE * height]
    for group, source in ((edge, "頁の端の一番大きい図名"), (titles, "頁の中の一番大きい図名")):
        if group:
            best = max(group, key=lambda b: b["size"])
            out.update({"図名": best["text"], "図名の出どころ": source, "図名の原文": best["raw"]})
            return out
    return out


def parse_drawing_list(words: list[dict[str, Any]], size: tuple[float, float]) -> dict[str, str]:
    """図面リストの頁の行 → {図番: 図名}（同じ図番の 2 つ目の行は採らない。食い違いは drawing_list_rows と merge_drawing_lists）"""
    out: dict[str, str] = {}
    for number, name in drawing_list_rows(words, size):
        out.setdefault(number, name)
    return out


def merge_drawing_lists(rows_by_page: dict[int, list[tuple[str, str]]]) -> tuple[dict[str, str], dict[str, dict[str, list[int]]]]:
    """何頁かの図面リストの行 → ({図番: 図名}, {食い違う図番: {図名: [頁]}})。同じ図番に別の図名がある時は、どちらも採らず
    根拠（図名ごとの頁）を残して人に回す（監査 T-V2-S1-A 1: 後のリストで黙って上書きしない）"""
    listed: dict[str, dict[str, list[int]]] = {}
    for page in sorted(rows_by_page):
        for number, name in rows_by_page[page]:
            pages = listed.setdefault(number, {}).setdefault(name, [])
            if page not in pages:
                pages.append(page)
    table = {number: next(iter(names)) for number, names in listed.items() if len(names) == 1}
    return table, {number: names for number, names in listed.items() if len(names) > 1}


def drawing_list_rows(words: list[dict[str, Any]], size: tuple[float, float]) -> list[tuple[str, str]]:
    """図面リストの頁の行 → [(図番, 図名)]。図番は「ST-」「001」と 2 語に分かれる事がある。通し番号（数だけ）は名前を切る"""
    boxes = sorted(_boxes(words, size), key=lambda b: (b["y0"] + b["y1"]) / 2)
    rows: list[list[dict[str, Any]]] = []
    for b in boxes:
        cy = (b["y0"] + b["y1"]) / 2
        if rows and abs(cy - rows[-1][0]["cy"]) < 0.5 * rows[-1][0]["h"]:
            rows[-1].append({**b, "cy": cy})
        else:
            rows.append([{**b, "cy": cy}])
    out: list[tuple[str, str]] = []
    for row in rows:
        tokens = [b["text"] for b in sorted(row, key=lambda b: b["x0"])]
        i, number, name = 0, None, []

        def close():
            if number and name:
                out.append((number, "".join(name)))

        while i < len(tokens):
            t = tokens[i].upper()
            if _NUMBER_HEAD.match(t) and i + 1 < len(tokens) and _DIGITS.match(tokens[i + 1]):
                close()
                number, name, i = t + tokens[i + 1], [], i + 2
                continue
            if _NUMBER_TOKEN.match(t) and "-" in t:
                close()
                number, name, i = t, [], i + 1
                continue
            if _DIGITS.match(t):
                close()
                number, name, i = None, [], i + 1
                continue
            if number:
                name.append(tokens[i])
            i += 1
        close()
    return out


# ---------------------------------------------------------------------------------------------
# 1-2 図名の辞書（同義語のデータベース・D24）
# ---------------------------------------------------------------------------------------------
_NUMBER_KEY = re.compile(r"^([A-Z]*)-?(\d{1,4})[A-Z]?$")


def drawing_number_key(text: Any) -> tuple[str, int] | None:
    """図番 → (組, 番号)。「ST-001」→ ("ST", 1)・「S011」→ ("S", 11)。数の無い図番は None（1-6 の図番の並び・監査 T-V2-S1-A 8）"""
    match = _NUMBER_KEY.match(norm(text).upper())
    return (match.group(1), int(match.group(2))) if match else None


def number_neighbors(row: dict[str, Any], known: list[dict[str, Any]], role: str) -> dict[str, Any]:
    """1-6 の確かめ（Q2 の check「同じ図番の並びと矛盾しないか」）。同じ組の図番で、役目の決まった頁のうち番号が一つ前と
    一つ後の頁を見る。前と後が同じ役目なのに答えが違う役目なら矛盾（片方だけ・組が違う・図番が無い時は矛盾にしない）"""
    key = drawing_number_key(row.get("図番"))
    if key is None:
        return {"組": None, "前": None, "後": None, "矛盾": False}
    same = [(k[1], r) for r in known if r is not row and r.get("役目")
            and (k := drawing_number_key(r.get("図番"))) is not None and k[0] == key[0] and k[1] != key[1]]
    before = max((x for x in same if x[0] < key[1]), key=lambda x: x[0], default=None)
    after = min((x for x in same if x[0] > key[1]), key=lambda x: x[0], default=None)
    side = {name: ({"図番": x[1]["図番"], "役目": x[1]["役目"]} if x else None) for name, x in (("前", before), ("後", after))}
    conflict = bool(before and after and before[1]["役目"] == after[1]["役目"] and before[1]["役目"] != role)
    return {"組": key[0], **side, "矛盾": conflict}


def load_synonyms(path: Path | None = None) -> list[dict[str, Any]]:
    """辞書の行。置き場の辞書（{"rows": [...]}）と、流しが残した育った辞書（同じ形・前の版の行の並びだけの形も読む）"""
    data = json.loads((path or SYNONYMS_PATH).read_text(encoding="utf-8"))
    return deepcopy(data["rows"] if isinstance(data, dict) else data)


def _row_key(row: dict[str, Any]) -> tuple[str, str, str]:
    return row["種類"], norm(row["言い回し"]), row["照らし方"]


def merge_synonyms(base: list[dict[str, Any]], learned: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """前の流しで育った辞書（AI の候補・人が確かめた確定・見直しの候補・履歴）を、今の置き場の辞書に重ねる（監査 T-V2-S1-A 9:
    確かめた行を次の流しで使う）。同じ種類・言い回し・照らし方の行は育った側を採り、置き場にしか無い行（後から足した言い回し）は残す"""
    learned_by = {_row_key(r): r for r in learned}
    out = [deepcopy(learned_by.pop(_row_key(r), r)) for r in base]
    seen = {_row_key(r) for r in base}
    out += [deepcopy(r) for r in learned if _row_key(r) not in seen]
    return out


def save_synonyms(db: list[dict[str, Any]], path: Path) -> None:
    """育った辞書を置き場の辞書と同じ形で書く（次の流しの run_s1.py --synonyms が読む）"""
    base = json.loads(SYNONYMS_PATH.read_text(encoding="utf-8"))
    path.write_text(json.dumps({"version": base["version"], "note": "流しで育った辞書（置き場の辞書に merge_synonyms で重ねて使う）",
                                "rows": db}, ensure_ascii=False, indent=1), encoding="utf-8")


def confirm_synonym_file(path: Path, phrase: str, role: str, who: str, day: str | None = None) -> dict[str, Any] | None:
    """人の答え（この図名はこの役目）を育った辞書のファイルに書き戻す。確定にした行を返す（言い回しの行が無ければ None・何も書かない）"""
    db = load_synonyms(path)
    if role not in Q2_CHOICES or role == "不明":
        raise ValueError(f"役目「{role}」は選択肢に無い")
    if not any(r["種類"] == "図名" and norm(r["言い回し"]) == stem(phrase) for r in db):
        return None
    confirm_synonym(db, phrase, role, who, day)
    save_synonyms(db, path)
    return next(r for r in db if r["種類"] == "図名" and norm(r["言い回し"]) == stem(phrase))


def stem(name: str | None) -> str:
    """図名の末尾の番号・注記（「（1）」「【参考図】」）を外した物"""
    return _SUFFIX.sub("", norm(name))


def lookup_role(name: str | None, db: list[dict[str, Any]]) -> dict[str, Any] | None:
    """図名 → 辞書の行。型枠に関係しない行（含む）を先に、次に末尾が一番長く合う行、最後に含む行"""
    text = stem(name)
    if not text:
        return None
    rows = [r for r in db if r["種類"] == "図名"]
    for row in rows:
        if row["役目"] == NOT_READ and row["照らし方"] == "含む" and norm(row["言い回し"]) in text:
            return row
    exact = [r for r in rows if r["照らし方"] == "一致" and norm(r["言い回し"]) == text]
    if exact:
        return exact[-1]
    tails = [r for r in rows if r["照らし方"] == "末尾" and text.endswith(norm(r["言い回し"]))]
    if tails:
        return max(tails, key=lambda r: len(norm(r["言い回し"])))
    contains = [r for r in rows if r["照らし方"] == "含む" and norm(r["言い回し"]) in text]
    return max(contains, key=lambda r: len(norm(r["言い回し"]))) if contains else None


def shadowed_role(name: str | None, db: list[dict[str, Any]]) -> dict[str, Any] | None:
    """「型枠に関係しない」の行（含む）で引けた図名が、それより長い言い回しで読む役目の行（一致・末尾）にも合う時の、その行。
    中身がその役目の形なら食い違いとして 1-6 へ回す（監査 T-V2-S1-A 2: 部分一致で図の全体を黙って外さない）"""
    hit = lookup_role(name, db)
    if not hit or hit["役目"] != NOT_READ or hit["照らし方"] != "含む":
        return None
    text = stem(name)
    rows = [r for r in db if r["種類"] == "図名" and r["役目"] != NOT_READ and len(norm(r["言い回し"])) > len(norm(hit["言い回し"]))
            and ((r["照らし方"] == "一致" and norm(r["言い回し"]) == text)
                 or (r["照らし方"] == "末尾" and text.endswith(norm(r["言い回し"]))))]
    return max(rows, key=lambda r: len(norm(r["言い回し"]))) if rows else None


def add_candidate(db: list[dict[str, Any]], name: str, role: str, project: str, day: str | None = None) -> list[dict[str, Any]]:
    """1-6: AI の答えを「候補」の行として足す。同じ言い回しの行があれば行は足さず、役目が違う時だけ、その行の
    「見直しの候補」に答えを積む（既存の行は書き換えない・人が確かめる時に前の役目を履歴に残す・監査 T-V2-S1-A 8）"""
    phrase = stem(name)
    same = [r for r in db if norm(r["言い回し"]) == phrase and r["種類"] == "図名"]
    if same:
        for row in same:
            if row["役目"] != role and not any(c["役目"] == role for c in row.get("見直しの候補") or []):
                row.setdefault("見直しの候補", []).append({"役目": role, "出どころの案件": project, "確かめた人": "AI:Q2",
                                                      "日付": day or date.today().isoformat()})
        return db
    db.append({"言い回し": phrase, "照らし方": "一致", "役目": role, "種類": "図名", "状態": "候補",
               "出どころの案件": project, "確かめた人": "AI:Q2", "日付": day or date.today().isoformat()})
    return db


def confirm_synonym(db: list[dict[str, Any]], phrase: str, role: str, who: str, day: str | None = None) -> list[dict[str, Any]]:
    """人が確かめた候補の行を確定にする（人が直したら直した役目で確定）。前の役目・状態と見直しの候補は「履歴」に残す"""
    for row in db:
        if row["種類"] == "図名" and norm(row["言い回し"]) == stem(phrase):
            before = {k: row[k] for k in ("役目", "状態", "確かめた人", "日付") if k in row}
            if row.get("見直しの候補"):
                before["見直しの候補"] = row.pop("見直しの候補")
            row.setdefault("履歴", []).append(before)
            row.update({"役目": role, "状態": "確定", "確かめた人": who, "日付": day or date.today().isoformat()})
    return db


def _symbol_points(words: list[dict[str, Any]], skip_area: list[float] | None = None) -> list[tuple[float, float, float]]:
    """部材の符号らしい語の中心と文字の高さ（頁に対する割合）。通り芯の名前（X1・Y2・XA7 の形）と、表題欄の中の語
    （図番など）は数えない（監査 T-V2-S1-A 2）"""
    out = []
    for word in words or []:
        text = norm(word.get("text")).upper()
        box = word.get("bbox_2d")
        if not _MEMBER.match(text) or _GRID_NAME.match(text) or not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        x0, y0, x1, y1 = (float(v) for v in box)
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        if skip_area and skip_area[0] <= cx <= skip_area[2] and skip_area[1] <= cy <= skip_area[3]:
            continue
        out.append((cx, cy, max(y1 - y0, 0.002)))
    return out


def _line_groups(values: list[float], tol: float) -> list[int]:
    """1 次元の値を tol の中で並ぶ組に分けた、組ごとの数"""
    groups: list[list[float]] = []
    for v in sorted(values):
        if groups and v - groups[-1][-1] <= tol:
            groups[-1].append(v)
        else:
            groups.append([v])
    return [len(g) for g in groups]


def symbol_layout(words: list[dict[str, Any]], skip_area: list[float] | None = None) -> dict[str, Any]:
    """符号らしい語の並び方。行（同じ高さ）と列（同じ横の位置）の数と、1 本の行か列に並ぶ一番多い割合"""
    points = _symbol_points(words, skip_area)
    if not points:
        return {"符号": 0, "行": 0, "列": 0, "1 本に並ぶ割合": 0.0}
    tol = sorted(h for _, _, h in points)[len(points) // 2] * LAYOUT_LINE_TOL
    rows = _line_groups([cy for _, cy, _ in points], tol)
    cols = _line_groups([cx for cx, _, _ in points], tol)
    return {"符号": len(points), "行": len(rows), "列": len(cols),
            "1 本に並ぶ割合": round(max(max(rows), max(cols)) / len(points), 3)}


def content_check(role: str, words: list[dict[str, Any]], skip_area: list[float] | None = None) -> dict[str, Any]:
    """引けた役目を図の中身の形で確かめる（1-2・D24）。通った: True／False（食い違い → 1-6）／None（確かめられない・未確認）。
    符号の数だけでなく並び方を見る（監査 T-V2-S1-A 2）: 伏図は符号が面に散らばる（行も列も 3 以上・1 本に並ぶのは半分未満）、
    表は符号が 1 本の行か列に半分以上並ぶ。通り芯の名前と表題欄の中の語（図番）は数えない。skip_area は表題欄の範囲（頁に対する割合）"""
    lay = symbol_layout(words, skip_area)
    n, share = lay["符号"], lay["1 本に並ぶ割合"]
    shape = f"符号らしい語 {n}・行 {lay['行']}・列 {lay['列']}・1 本に並ぶ割合 {share:.0%}"
    table = n >= MEMBER_SYMBOLS_LIST and share >= TABLE_LINE_SHARE and min(lay["行"], lay["列"]) <= TABLE_MAX_LINES
    spread = lay["行"] >= PLAN_MIN_LINES and lay["列"] >= PLAN_MIN_LINES and share < TABLE_LINE_SHARE
    if role in PLAN_ROLES:
        if n < MEMBER_SYMBOLS_PLAN:
            return {"通った": False, "理由": f"{shape}（伏図は {MEMBER_SYMBOLS_PLAN} 以上）", "並び": lay}
        if table:
            return {"通った": False, "理由": f"{shape}（符号が表のように 1 本に並ぶ・伏図は面に散らばる）", "並び": lay}
        if spread:
            return {"通った": True, "理由": f"{shape}（符号が面に散らばる）", "並び": lay}
        return {"通った": None, "理由": f"{shape}（散らばりも表の並びも言えない・未確認）", "並び": lay}
    if role == "柱・梁・基礎リスト":
        if n < MEMBER_SYMBOLS_LIST:
            return {"通った": False, "理由": f"{shape}（リストは {MEMBER_SYMBOLS_LIST} 以上）", "並び": lay}
        if table:
            return {"通った": True, "理由": f"{shape}（符号が表の行か列に並ぶ）", "並び": lay}
        return {"通った": None, "理由": f"{shape}（表の行か列の並びが見えない・未確認）", "並び": lay}
    if role == "軸組図":
        passed = False if n < MEMBER_SYMBOLS_LIST else (True if lay["行"] >= 2 else None)
        return {"通った": passed, "理由": f"{shape}（軸組図は {MEMBER_SYMBOLS_LIST} 以上が 2 つ以上の高さに並ぶ）", "並び": lay}
    return {"通った": None, "理由": "中身の形の確かめの無い役目（未確認）", "並び": lay}


# ---------------------------------------------------------------------------------------------
# 1-4 階（D26）
# ---------------------------------------------------------------------------------------------
def _floor_regex(phrase: str) -> re.Pattern[str]:
    body = re.escape(norm(phrase).upper()).replace(r"\{N\}", r"(?P<n>\d+|[一二三四五六七八九十]+)")
    latin = bool(re.search(r"[A-Z]", phrase.replace("{N}", "")))
    return re.compile((r"(?<![A-Z])" if latin else "") + body + (r"(?![A-Z])" if latin else ""))


def _number(text: str) -> int:
    if text.isdigit():
        return int(text)
    if text.startswith("十"):
        return 10 + _KANJI.get(text[1:], 0) if len(text) > 1 else 10
    if "十" in text:
        tens, _, ones = text.partition("十")
        return _KANJI[tens] * 10 + (_KANJI.get(ones, 0) if ones else 0)
    return _KANJI[text]


def _confirmed(row: dict[str, Any]) -> bool:
    return row.get("状態", "確定") == "確定"


def _floor_matches(name: str | None, rows: Iterable[dict[str, Any]]) -> list[tuple[int, int, str, dict[str, Any]]]:
    text = norm(name).upper()
    hits: list[tuple[int, int, str, dict[str, Any]]] = []
    taken: list[tuple[int, int]] = []
    for row in sorted(rows, key=lambda r: -len(r["言い回し"])):
        for match in _floor_regex(row["言い回し"]).finditer(text):
            if any(match.start() < e and s < match.end() for s, e in taken):
                continue
            value = row["役目"]
            if "{N}" in value:
                value = value.replace("{N}", str(_number(match.group("n"))))
            taken.append((match.start(), match.end()))
            hits.append((match.start(), match.end(), value, row))
    return sorted(hits, key=lambda h: (h[0], h[1]))


def floors_of(name: str | None, db: list[dict[str, Any]]) -> list[str]:
    """図名の中の階（出てくる順）。長い言い回しを先に取り、重ならない物だけ。
    引くのは確定の行だけ（候補の行〈AI が書いた・人の確かめ待ち〉は階を決める根拠にしない・D24・D26・監査 T-V2-S0c-A 4）"""
    return [v for _s, _e, v, _r in _floor_matches(name, (r for r in db if r["種類"] == "階" and _confirmed(r)))]


def floor_phrase_candidates(name: str | None, db: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """図名に合う、階の辞書の候補の行（確定でない行）。階の問いの根拠つきの候補にだけ使い、答えで確定する（D24 と同じ育て方）"""
    rows = [r for r in db if r["種類"] == "階" and not _confirmed(r)]
    return [{"階": v, "言い回し": r["言い回し"], "書いた": r.get("確かめた人"), "出どころの案件": r.get("出どころの案件")}
            for _s, _e, v, r in _floor_matches(name, rows)]


def add_floor_candidate(db: list[dict[str, Any]], phrase: str, floor: str, project: str, who: str,
                        day: str | None = None) -> list[dict[str, Any]]:
    """1-4 の通常の道（D26「引けない時は AI が候補を書き込み」）: 階の言い回しを「候補」の行として足す。候補の行は階を決めない
    （floors_of は引かない）。同じ言い回しの行があれば足さない。"""
    if floor_rank(floor) is None:
        raise ValueError(f"階は 基礎・B1階・1階…・R階・PH階 の形: {floor}")
    phrase = norm(phrase)
    if not phrase or any(r["種類"] == "階" and norm(r["言い回し"]) == phrase for r in db):
        return db
    db.append({"言い回し": phrase, "照らし方": "含む", "役目": floor, "種類": "階", "状態": "候補",
               "出どころの案件": project, "確かめた人": who, "日付": day or date.today().isoformat()})
    return db


def confirm_floor_phrase(db: list[dict[str, Any]], phrase: str, floor: str, who: str, day: str | None = None) -> dict[str, Any] | None:
    """人が答えた階で、階の辞書の候補の行を確定にする（人が直したら直した階で確定・前の階と状態は履歴に）。
    次の流しは育った辞書（run_pages の synonyms）を重ねれば、同じ言い回しの図名を問いなしで決める。行が無ければ None"""
    for row in db:
        if row["種類"] == "階" and norm(row["言い回し"]) == norm(phrase):
            if _confirmed(row) and row["役目"] == floor:
                return row
            row.setdefault("履歴", []).append({k: row[k] for k in ("役目", "状態", "確かめた人", "日付") if k in row})
            row.update({"役目": floor, "状態": "確定", "確かめた人": who, "日付": day or date.today().isoformat()})
            return row
    return None


def supporting_columns(floor: str, top: int | None) -> str:
    """伏図の床の階 → それを支える柱（N 階床は N−1 階の柱の頭。基礎は 1 階の柱の足元。R は最上階の柱の頭）"""
    if floor == "基礎":
        return "1階の柱（足元）"
    m = re.fullmatch(r"(\d+)階", floor)
    if m:
        n = int(m.group(1))
        return "基礎の柱（頭）" if n == 1 else f"{n - 1}階の柱（頭）"
    m = re.fullmatch(r"B(\d+)階", floor)
    if m:
        return f"B{int(m.group(1)) + 1}階の柱（頭）"
    if floor in ("R階", "PH階") or floor.startswith("PH"):
        if floor == "PHR階":
            return "PH階の柱（頭）"
        return f"{top}階の柱（頭）" if top else "最上階の柱（頭）"
    return "不明"


LEVEL_MARK_MIN = 2   # 図の中の高さの記号（2FL・3SL）を階の候補にする、同じ階の記号の数の下限（1 つだけの記号は基準の高さの注記とみる）


def floor_rank(floor: str) -> float | None:
    """階の並びの位置（基礎 → B 階 → 1 階 → … → R 階 → PH 階）。知らない形は None"""
    if floor == "基礎":
        return -100.0
    if m := re.fullmatch(r"B(\d+)階", floor):
        return -float(m.group(1))
    if m := re.fullmatch(r"(\d+)階", floor):
        return float(m.group(1))
    if m := re.fullmatch(r"PH(\d+)階", floor):
        return 1000.0 + int(m.group(1))
    return {"R階": 1000.0, "PH階": 1000.5, "PHR階": 1099.0}.get(floor)


def step_floor(floor: str, step: int, top: int | None) -> list[str]:
    """図番・頁の並びで隣の伏図の階から、この伏図の階の候補（step=+1 は次の階・-1 は前の階）。
    一番上の数の階の次は、その上の数の階か R 階（どちらとも決められないので両方を候補）"""
    if step > 0:
        if floor == "基礎":
            return ["1階"]
        if m := re.fullmatch(r"B(\d+)階", floor):
            n = int(m.group(1))
            return [f"B{n - 1}階"] if n > 1 else ["1階"]
        if m := re.fullmatch(r"(\d+)階", floor):
            n = int(m.group(1))
            return [f"{n + 1}階", "R階"] if top is None or n >= top else [f"{n + 1}階"]
        return {"R階": ["PH階"], "PH階": ["PHR階"]}.get(floor, [])
    if floor == "1階":
        return ["基礎"]
    if m := re.fullmatch(r"(\d+)階", floor):
        return [f"{int(m.group(1)) - 1}階"]
    if m := re.fullmatch(r"B(\d+)階", floor):
        return [f"B{int(m.group(1)) + 1}階"]
    if floor == "R階":
        return [f"{top}階"] if top else []
    return {"PH階": ["R階"], "PHR階": ["PH階"]}.get(floor, [])


def _level_evidence(words, db, area=None, skip_area=None):
    """表題欄を除き、対象図の高さ記号を原文と位置で返す。"""
    rows = sorted((r for r in db if r["種類"] == "高さの記号"), key=lambda r: -len(r["言い回し"]))
    evidence = []
    for word in words or []:
        box = word.get("bbox_2d")
        if not isinstance(box, (list, tuple)) or len(box) != 4:
            continue
        cx, cy = (float(box[0]) + float(box[2])) / 2, (float(box[1]) + float(box[3])) / 2
        if area and not (area[0] <= cx <= area[2] and area[1] <= cy <= area[3]):
            continue
        if skip_area and skip_area[0] <= cx <= skip_area[2] and skip_area[1] <= cy <= skip_area[3]:
            continue
        text = norm(word.get("text")).upper()
        for row in rows:
            match = _floor_regex(row["言い回し"]).match(text)
            if match:
                value = row["役目"]
                if "{N}" in value:
                    value = value.replace("{N}", str(_number(match.group("n"))))
                evidence.append({"階": value, "原文": word["text"], "bbox_2d": box})
                break
    return evidence


def level_marks(words, db, area=None, skip_area=None):
    counts = Counter(row["階"] for row in _level_evidence(words, db, area, skip_area))
    return sorted(counts.items(), key=lambda kv: (-kv[1], floor_rank(kv[0]) or 0))


def _add_candidate(out: list[dict[str, Any]], floor: str, why: str) -> None:
    for c in out:
        if c["階"] == floor:
            if why not in c["根拠"]:
                c["根拠"].append(why)
            return
    out.append({"階": floor, "根拠": [why]})


def _phrase_evidence(out: list[dict[str, Any]], name: str | None, db: list[dict[str, Any]] | None) -> None:
    """図名に合う階の辞書の候補の行を、根拠つきの候補に足す（言い回しを持たせ、人の答えで確定する・監査 T-V2-S0c-A 4）"""
    for hit in floor_phrase_candidates(name, db or []):
        _add_candidate(out, hit["階"], f"辞書の候補の行「{hit['言い回し']}」→{hit['階']}（{hit['書いた'] or '不明'}が書いた・"
                                       "人の確かめ待ちで、これだけでは階を決めない）")
        cand = next(c for c in out if c["階"] == hit["階"])
        if hit["言い回し"] not in cand.setdefault("言い回し", []):
            cand["言い回し"].append(hit["言い回し"])


def floor_candidates(row: dict[str, Any], plans: list[dict[str, Any]], top: int | None,
                     marks: list[tuple[str, int]], db: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """1-4 の ②（図名に階が無い伏図）: 根拠つきの階の候補。⓪ 階の辞書の候補の行（確かめ待ち）① 同じ組の図番の一つ前・一つ後の伏図の階から
    ② 図の中の高さの記号（LEVEL_MARK_MIN 以上）③ 頁の並びの前後の伏図の階から。仮にはせず人に確かめる（D26）"""
    out: list[dict[str, Any]] = []
    _phrase_evidence(out, row.get("図名"), db)
    key = drawing_number_key(row.get("図番"))
    known = [r for r in plans if r is not row and r.get("階")]
    if key:
        for r in known:
            k = drawing_number_key(r.get("図番"))
            if not k or k[0] != key[0] or abs(k[1] - key[1]) != 1:
                continue
            step = 1 if k[1] < key[1] else -1
            floor = r["階"][-1] if step > 0 else r["階"][0]
            for f in step_floor(floor, step, top):
                _add_candidate(out, f, f"図番 {r['図番']}（{floor}）の{'次' if step > 0 else '前'}の図番")
    for floor, count in marks:
        if count >= LEVEL_MARK_MIN:
            _add_candidate(out, floor, f"図の中の高さの記号が {floor} を指す（{count} 個）")
    before = max((r for r in known if r["page"] < row["page"]), key=lambda r: r["page"], default=None)
    after = min((r for r in known if r["page"] > row["page"]), key=lambda r: r["page"], default=None)
    for r, step in ((before, 1), (after, -1)):
        if r is None:
            continue
        floor = r["階"][-1] if step > 0 else r["階"][0]
        for f in step_floor(floor, step, top):
            _add_candidate(out, f, f"頁の並びで{'前' if step > 0 else '後'}の伏図 p{r['page']}（{floor}）")
    return out


def _ratio_box(bbox_pt: Iterable[float] | None, size: tuple[float, float] | None) -> list[float] | None:
    box = list(bbox_pt or [])
    if len(box) != 4 or not size:
        return None
    return [box[0] / size[0], box[1] / size[1], box[2] / size[0], box[3] / size[1]]


COLUMN_CHECK = "未（伏図の柱の位置と N−1 階の柱の照らしは、柱の位置の値がそろう S2 の後）"


def _floor_phrase_request(title, page, number, row, plans, words, db, area, skip):
    from . import ai_roles

    key = drawing_number_key(row.get("図番"))
    neighbours = []
    for other in plans:
        other_key = drawing_number_key(other.get("図番"))
        if other is row or not key or not other_key or other_key[0] != key[0] or abs(other_key[1] - key[1]) != 1:
            continue
        neighbours.append({"図番": other.get("図番"), "図名": other.get("図名"),
                           "階": other["階"] if other["階の状態"] == "確定" else [],
                           "頁": other["page"]})
    marks = _level_evidence(words, db, area, skip)
    alternate = _level_evidence(words, db, None, skip) if area else []
    alternate = [mark for mark in alternate if mark not in marks]
    # 図名を照らす原文に、同じ頁の別の文字資料を添える。
    context = [word["text"] for word in words or () if word.get("text") and word["text"] != title]
    return {"型": "Q16", "番号": number, "役": "判断する役", "頁": page, "図名": title,
            "前後の図と高さの根拠": {"前後の図": neighbours, "高さの記号": marks},
            "読み直しの文字資料": {"図名": title, "別の範囲の文字": context, "別の高さの記号": alternate}
            if context or alternate else None,
            "問い": ai_roles.spec("Q16")["prompt"]}


def ask_floor_phrase(judge, title, page, number, evidence, db, project, *, request=None):
    """Q16 の回答は辞書の候補まで。人が確認する問いを別に開く。"""
    from . import ai_roles

    if request is None:
        request = {"型": "Q16", "番号": number, "役": "判断する役", "頁": page,
                   "図名": title, "前後の図と高さの根拠": evidence, "問い": ai_roles.spec("Q16")["prompt"]}
    attempts = []
    for trial in (1, 2):
        answer = _ask_judge(judge, {**request, "試行": trial})
        attempts.append(answer)
        problem = ai_roles.shape_problem("Q16", answer)
        if not problem:
            phrase = answer["言い回し"]
            floor = norm(answer["階"])
            if floor == "不明" and not phrase:
                break
            if phrase.strip() and phrase in title and floor_rank(floor) is not None and answer["根拠"].strip():
                add_floor_candidate(db, phrase, floor, project, "AI:Q16")
                return answer, attempts, True
        if getattr(judge, "checks_floor_shape", False):
            break
    return answer, attempts, False


def decide_floors(pages: list[dict[str, Any]], name: str, tag: str, words_by_page: dict[int, list[dict[str, Any]]],
                  sizes: dict[int, tuple[float, float]], db: list[dict[str, Any]],
                  title_areas: dict[int, list[float] | None] | None = None, judge=None) -> dict[str, Any]:
    """1-4 の図ごとの階（監査 T-V2-S1-A 6）。頁の階（図名を辞書で）は先に row["階"] に入っている事。
    伏図の図は、図の題の階 → （図の題に階が無く頁の階が 1 つなら）頁の階 → （役目が基礎伏図なら）基礎。
    頁に階が無く、伏図の図の全部に図の題の階があれば、頁の階はその並び。決まらない図・頁は根拠つきの候補で人に聞く
    （I3・仮にしない・答えまでその図は読まない）。柱の位置の照らしは S2 の後（確かめ「未」）。
    戻り値 {questions, records}"""
    title_areas = title_areas or {}
    questions: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    plans = [row for row in pages if row.get("使う", True) and (
        row["役目"] in PLAN_ROLES or any(item.get("役目") in PLAN_ROLES for item in row.get("図") or []))]
    for row in plans:
        row.setdefault("階の出どころ", None)
        row["階の状態"] = ("確定" if row["役目の状態"] == "確定" else "仮") if row["階"] else "不明"
        figs = [i for i in row.get("図") or [] if i.get("役目") in PLAN_ROLES]
        for item in figs:
            own = floors_of(item.get("図名"), db)
            if own:
                item.update({"階": own, "階の出どころ": f"図名「{item['図名']}」を辞書で（{item.get('図名の出どころ') or '図名'}）"})
            elif len(row["階"]) == 1:
                item.update({"階": list(row["階"]), "階の出どころ": "頁の階（図の題に階が無く、頁の階は 1 つ）"})
            elif item["役目"] == "基礎伏図":
                item.update({"階": ["基礎"], "階の出どころ": "役目が基礎伏図"})
            else:
                item.update({"階": [], "階の出どころ": None})
            item["階の状態"] = ("確定" if item.get("役目の状態") == "確定" and row["階の状態"] != "仮" else "仮") \
                if item["階"] else "不明"
            item["柱の位置の確かめ"] = COLUMN_CHECK
        if not row["階"] and figs and all(i["階"] for i in figs):
            row["階"] = list(dict.fromkeys(f for i in figs for f in i["階"]))
            row["階の出どころ"] = "頁の伏図の図ごとの図名"
            row["階の状態"] = "確定" if all(i["階の状態"] == "確定" for i in figs) else "仮"
    numbers = [int(m.group(1)) for row in plans for f in row["階"] if (m := re.fullmatch(r"(\d+)階", f))]
    top = max(numbers) if numbers else None
    requests = {}
    planned_titles, queued = set(), set()
    for row in plans:
        p = row["page"]
        figures = [i for i in row.get("図") or [] if i.get("役目") in PLAN_ROLES]
        missing = [i for i in figures if not i["階"]]
        if judge is None or (row["階"] and not missing):
            continue
        base = f"S1-{tag}-p{p}"
        number = f"Q-{base}-{'figfloor' if row['階'] else 'floor'}"
        sources = [(i.get("図名"), i["number"]) for i in missing if i.get("図名")]
        if not row["階"] and row.get("図名"):
            sources.append((row.get("図名の原文") or row["図名"], f"{base}-role"))
        requests[p] = []
        for index, (title, source) in enumerate(dict.fromkeys(sources), 1):
            area = next((i.get("bbox_pt") for i in missing if i["number"] == source), None)
            request = _floor_phrase_request(title, p, f"Q16-{number}-{index}", row, plans, words_by_page.get(p),
                                            db, _ratio_box(area, sizes.get(p)),
                                            _ratio_box(title_areas.get(p), sizes.get(p)))
            requests[p].append((title, source, request))
            if getattr(judge, "prefetch", None) and title not in planned_titles and not (
                floors_of(title, db) or floor_phrase_candidates(title, db)
            ):
                planned_titles.add(title)
                queued.add(request["番号"])
                judge.prefetch(request)
    for row in plans:
        p = row["page"]
        label = f"{name}#p{p}"
        base = f"S1-{tag}-p{p}"
        figs = [i for i in row.get("図") or [] if i.get("役目") in PLAN_ROLES]
        missing = [i for i in figs if not i["階"]]
        q = None
        if not row["階"] or missing:
            skip = _ratio_box(title_areas.get(p), sizes.get(p))
            if row["階"]:
                # 頁の階が 2 つ以上で、どの階か決まらない図がある（同じ頁に階の違う伏図）: 頁の階と図の中の高さの記号から
                cands: list[dict[str, Any]] = [{"階": f, "根拠": [f"頁の図名「{row['図名']}」の階"]} for f in row["階"]]
                for item in missing:
                    _phrase_evidence(cands, item.get("図名"), db)
                    for floor, count in level_marks(words_by_page.get(p), db, _ratio_box(item.get("bbox_pt"), sizes.get(p)), skip):
                        if count >= LEVEL_MARK_MIN:
                            _add_candidate(cands, floor, f"図 {item['number'].rsplit('-f', 1)[-1]} の中の高さの記号（{count} 個）")
                target = f"{label} の図 " + "・".join(i["number"].rsplit("-f", 1)[-1] for i in missing)
                ask = (f"{target}（頁の図名「{row['図名']}」に階が {len(row['階'])} つ）は、それぞれ何階の床の伏図ですか")
                why = "同じ頁に階の違う伏図があり、この図の題に階が無い（取り違えると柱の高さと梁の控除が 1 階ずつずれるので仮にしない）"
                number = f"Q-{base}-figfloor"
            else:
                marks = level_marks(words_by_page.get(p), db, None, skip)
                cands = floor_candidates(row, plans, top, marks, db)
                target = label
                ask = f"{label}（{row['図名']}）は何階の床の伏図ですか"
                why = "図名に階の言い回しが無い（取り違えると柱の高さと梁の控除が 1 階ずつずれるので仮にしない）"
                number = f"Q-{base}-floor"
            before = []
            for title, source, request in requests.get(p, ()):
                ai_number = request["番号"]
                if ai_number not in queued and (floors_of(title, db) or floor_phrase_candidates(title, db)):
                    continue
                answer, attempts, valid = ask_floor_phrase(judge, title, p, ai_number, cands, db, name, request=request)
                rec = record(f"{ai_number}-answer", "階の言い回しの候補", answer if valid else None,
                             "仮" if valid else "不明", "AI:Q16", ["D16", "D26", "D54"],
                             "図名の文字と照合。人の確認待ち" if valid else "階の言い回しを確かめられない",
                             label, check="通った" if valid else "通らない", depends=[source if source.endswith("-role") else f"{source}-split"],
                             question=ai_number, ai_answer=answer)
                rec["AI の試行"] = attempts
                records.append(rec)
                before.append(ai_number)
                if valid:
                    _phrase_evidence(cands, title, db)
            q = question(number, "階", target, ask, why,
                         candidates=[c["階"] for c in cands] + ["どれでもない（階を打ち込む）"],
                         stops="この頁の部材" if not row["階"] else "この図の部材（ほかの図は進める）", form="I3")
            q.update({"根拠": cands, "頁": p, "図": [i["number"] for i in (missing or figs)],
                      "辞書の候補": [{"階": c["階"], "言い回し": ph} for c in cands for ph in c.get("言い回し", [])],
                      "範囲_pt": union_box(i.get("bbox_pt") for i in missing) if missing else None})
            if before:
                q["前の問い"] = before[-1]
                q["階の候補の問い"] = before
                if getattr(judge, "evidence", None):
                    q["判断する役の根拠"] = [judge.evidence(number) for number in before]
            questions.append(q)
            for item in missing or figs:
                if not item.get("答え待ち"):
                    item.update({"読む": False, "答え待ち": q["番号"]})
        if row["階"]:
            row["支える柱"] = [supporting_columns(f, top) for f in row["階"]]
            records.append(record(f"{base}-floor", f"{label} の階", {"床の階": row["階"], "支える柱": row["支える柱"],
                                                                   "柱の位置の確かめ": COLUMN_CHECK},
                                  row["階の状態"], "文字", ["D26", "D24"],
                                  f"{row['階の出どころ'] or '図名'}で決めた（柱の位置との照らしは S2 の後）",
                                  label, check="未", depends=[f"{base}-role"]))
        else:
            records.append(record(f"{base}-floor", f"{label} の階", None, "不明", "文字", ["D26"],
                                  "図名に階の言い回しが無い（根拠つきの候補 " + ("・".join(c["階"] for c in (q or {}).get("根拠", [])) or "なし")
                                  + " で人に聞く）", label, check="通らない", depends=[f"{base}-role"],
                                  question=(q or {}).get("番号")))
        for item in figs:
            target = f"{label} の図 {item['number'].rsplit('-f', 1)[-1]}"
            if item["階"]:
                item["支える柱"] = [supporting_columns(f, top) for f in item["階"]]
                records.append(record(f"{item['number']}-floor", f"{target} の階",
                                      {"床の階": item["階"], "支える柱": item["支える柱"], "柱の位置の確かめ": COLUMN_CHECK},
                                      item["階の状態"], "文字", ["D26", "D24"], f"{item['階の出どころ']}（柱の位置との照らしは S2 の後）",
                                      label, check="未", depends=[f"{item['number']}-split", f"{base}-floor"],
                                      bbox_pt=item.get("bbox_pt"), mm_per_pt=real_mm_per_pt(item)))
            else:
                item["支える柱"] = []
                records.append(record(f"{item['number']}-floor", f"{target} の階", None, "不明", "文字", ["D26"],
                                      "図の題にも頁の図名にも、この図の階が決まる言い回しが無い（人に聞く）", label,
                                      check="通らない", depends=[f"{item['number']}-split"], question=q["番号"] if q else None,
                                      bbox_pt=item.get("bbox_pt"), mm_per_pt=real_mm_per_pt(item)))
    return {"questions": questions, "records": records}


def answer_floor(result: dict[str, Any], question_number: str, floors: list[str], who: str = "人",
                 db: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """1-4 の答え（I3・D26）: 階の問いを閉じ、その頁・図の階を人の答えで確定にする（記録は差し替えを残す）。
    答え待ちだった図は読む（その問いだけを待っていた図だけ）。知らない形の階は何も変えずに ValueError。
    db（育った辞書）を渡すと、問いの根拠にした階の辞書の候補の行を人の答えで確定にする（D24 と同じ育て方: 答えと同じ階の行、
    それが無く候補の行が 1 つなら人が直した階で。答えが 2 つ以上の階なら覚えない・監査 T-V2-S0c-A 4）"""
    q = next((x for x in result["questions"] if x["番号"] == question_number), None)
    if q is None or q["種類"] != "階":
        raise KeyError(f"階の問いが無い: {question_number}")
    if q["状態"] == "閉じた":
        return result
    floors = [norm(f) for f in floors]
    if not floors or any(floor_rank(f) is None for f in floors):
        raise ValueError(f"階は 基礎・B1階・1階…・R階・PH階 の形: {floors}")
    row = next(r for r in result["pages"] if r["page"] == q["頁"])
    targets = set(q.get("図") or [])
    source = f"人の答え（問い {question_number}）"
    old_top = max((int(f[:-1]) for r in result["pages"] for f in r["階"] if re.fullmatch(r"\d+階", f)), default=None)
    if not row["階"] or row.get("階の出どころ") == source:
        row.update({"階": list(floors), "階の出どころ": source, "階の状態": "確定"})
    numbers = [int(m.group(1)) for r in result["pages"] for f in (r.get("階") or []) if (m := re.fullmatch(r"(\d+)階", f))]
    top = max(numbers) if numbers else None
    support = {floor: supporting_columns(floor, top) for floor in dict.fromkeys([*row["階"], *floors])}
    row["支える柱"] = [support[f] for f in row["階"]]
    changed: set[str] = set()
    for item in row.get("図") or []:
        if item["number"] in targets:
            item.update({"階": list(floors), "階の出どころ": source, "階の状態": "確定",
                         "支える柱": [support[f] for f in floors]})
            changed.add(f"{item['number']}-floor")
            if item.get("答え待ち") == question_number:
                # 分け直しの流し直し待ちの図は、階が決まっても流し直すまで読まない（監査 T-V2-S0c-A 8）
                item.update({"読む": not item.get("流し直し待ち"), "答え待ち": None})
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for rec in result["records"]:
        if (rec.get("問いの番号") == question_number and str(rec.get("番号", "")).endswith("-floor")) or rec.get("番号") in changed:
            is_page = rec.get("番号") not in changed
            value_floors = row["階"] if is_page else list(floors)
            rec["差し替え"] = {"前の値": rec["値"], "前の状態": rec["状態"], "時刻": now}
            rec.update({"値": {"床の階": value_floors, "支える柱": [support[f] for f in value_floors],
                              "柱の位置の確かめ": COLUMN_CHECK},
                        "状態": "確定", "出どころ": "人", "理由": source, "確かめ": "未", "問いの番号": question_number})
    if old_top != top:
        # 屋上の柱は、変更した頁以外でも最上階に依存する。
        for page in result["pages"]:
            for target in (page, *(page.get("図") or ())):
                roof = [f for f in target.get("階", ()) if f in ("R階", "PH階")]
                previous = target.get("支える柱")
                if not roof or not previous:
                    continue
                updated = [supporting_columns(f, top) if f in roof else column
                           for f, column in zip(target["階"], previous)]
                if updated == previous:
                    continue
                target["支える柱"] = updated
                for rec in result["records"]:
                    value = rec.get("値")
                    number = rec["番号"]
                    if (number == f"{target['number']}-floor" if target.get("number") else
                            number.endswith(f"-p{page['page']}-floor")) and isinstance(value, dict):
                        rec["差し替え"] = {"前の値": dict(value), "前の状態": rec["状態"], "時刻": now}
                        rec["値"] = {**value, "支える柱": updated}
    learned: list[dict[str, Any]] = []
    phrases = q.get("辞書の候補") or []
    if db is not None and len(floors) == 1 and phrases:
        same = [c for c in phrases if c["階"] == floors[0]]
        for c in same or (phrases if len({c["言い回し"] for c in phrases}) == 1 else []):
            row_db = confirm_floor_phrase(db, c["言い回し"], floors[0], who)
            if row_db is not None and all(x["言い回し"] != row_db["言い回し"] for x in learned):
                learned.append({"言い回し": row_db["言い回し"], "階": row_db["役目"], "前": (row_db.get("履歴") or [{}])[-1]})
    q.update({"状態": "閉じた", "答え": list(floors), "答えた人": who, "覚えた言い回し": learned})
    return result


# ---------------------------------------------------------------------------------------------
# 1-5 版（D27）
# ---------------------------------------------------------------------------------------------
def parse_date(text: str | None) -> tuple[int, ...] | None:
    t = norm(text)
    m = re.search(r"(\d{4})[年./-](\d{1,2})(?:[月./-](\d{1,2}))?", t)
    if m:
        return tuple(int(g) for g in m.groups() if g)
    m = re.search(r"(令和|R)(\d{1,2}|元)[年.](\d{1,2})(?:[月.](\d{1,2}))?", t)
    if m:
        year = 2018 + (1 if m.group(2) == "元" else int(m.group(2)))
        return tuple([year] + [int(g) for g in m.groups()[2:] if g])
    return None


_DATE_IN_TEXT = re.compile(r"(\d{4}[年./-]\d{1,2}(?:[月./-]\d{1,2})?日?|(令和|R)(\d{1,2}|元)[年.]\d{1,2}(?:[月.]\d{1,2})?日?)")


def _rev_key(text: str | None) -> tuple[int, int | str] | None:
    """改訂の欄の版の記号（欄の日付は外して読む）。△1・REV.2・B など"""
    t = _DATE_IN_TEXT.sub("", norm(text).upper())
    t = re.sub(r"^(REV\.?|△|▲)", "", t)
    if re.fullmatch(r"\d{1,3}", t):
        return (0, int(t))
    if re.fullmatch(r"[A-Z]", t):
        return (1, t)
    return None


def _newest(keys: list[Any]) -> int | None:
    """全部に値があり、一番新しい値が 1 つだけの時、その位置。同じ値が古い側に並ぶのはよい（監査 T-V2-S1-A 7）。
    日付の細かさが違い、一番新しい値と前の桁が同じ物（2026年10月 と 2026年10月3日）がある時は比べられない"""
    if len(keys) < 2 or not all(keys):
        return None
    best = max(range(len(keys)), key=lambda i: keys[i])
    top = keys[best]
    for i, key in enumerate(keys):
        if i == best:
            continue
        if key == top:
            return None
        if isinstance(top, tuple) and len(key) != len(top) and top[:len(key)] == key[:len(top)]:
            return None
    return best


def choose_versions(pages: list[dict[str, Any]]) -> dict[str, Any]:
    """同じ図番の頁から使う頁を選ぶ（D27）。道は ① 改訂の欄の日付 ② 版の記号の並び。どちらも比べられない時は人に
    聞く（設計年月日だけでは選ばない・監査 T-V2-S0c-A 5）。① と ② が別の頁を選んだら食い違いとして人に聞く。
    戻り値 {使う: {頁}, 外した: [{page, 図番, 理由, 採った頁, 道}], 聞く: [{図番, 頁, 理由}], 保留: {頁}}。
    聞く組の頁は答えが来るまで「保留」で、使う頁にも外した頁にも入れない（後の段へ渡さない）"""
    groups: dict[str, list[dict[str, Any]]] = {}
    use: set[int] = set()
    for page in pages:
        key = norm(page.get("図番")).upper()
        if not key:
            use.add(page["page"])
            continue
        groups.setdefault(key, []).append(page)
    dropped, ask, held = [], [], set()
    for key, group in groups.items():
        if len(group) == 1:
            use.add(group[0]["page"])
            continue
        by_rev_date = _newest([parse_date(p.get("版")) for p in group])
        by_symbol = _newest([_rev_key(p.get("版")) for p in group])
        chosen, how, why = None, None, "改訂の欄の日付も版の記号も比べられない"
        if by_rev_date is not None and by_symbol is not None and by_rev_date != by_symbol:
            why = (f"改訂の欄の日付では頁 {group[by_rev_date]['page']}、版の記号では頁 {group[by_symbol]['page']} が新しく、"
                   "食い違う")
        elif by_rev_date is not None:
            chosen, how = group[by_rev_date], "改訂の欄の日付が一番新しい"
        elif by_symbol is not None:
            chosen, how = group[by_symbol], "版の記号の並びが一番後"
        elif _newest([parse_date(p.get("日付")) for p in group]) is not None:
            # 設計年月日だけでは版を選ばない（D27 は改訂の欄の日付 → 版の記号 → 人。監査 T-V2-S0c-A 5）。理由に残して聞く
            why = "改訂の欄の日付も版の記号も比べられない（設計年月日だけが違う・設計年月日では選ばない）"
        if chosen is None:
            ask.append({"図番": group[0].get("図番"), "頁": [p["page"] for p in group], "理由": why})
            held.update(p["page"] for p in group)
            continue
        use.add(chosen["page"])
        dropped += [{"page": p["page"], "図番": p.get("図番"), "理由": f"古い版（{how}の頁 {chosen['page']} を採った）",
                     "採った頁": chosen["page"], "道": how} for p in group if p is not chosen]
    return {"使う": use, "外した": dropped, "聞く": ask, "保留": held}


# ---------------------------------------------------------------------------------------------
# 1-7 審査（D6・D38）
# ---------------------------------------------------------------------------------------------
def review_facts(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """頁の役目の表から、数で白黒の付く「ありえない所」"""
    used = [p for p in pages if p.get("使う", True) or p.get("版の保留")]     # 版の答え待ちの頁も、まだ図面にある
    plans = [p for p in used if p.get("役目") in PLAN_ROLES]
    floors: dict[str, list[int]] = {}
    for p in plans:
        for f in p.get("階") or []:
            floors.setdefault(f, []).append(p["page"])
    numbers = sorted(int(m.group(1)) for f in floors if (m := re.fullmatch(r"(\d+)階", f)))
    out = []
    if numbers:
        for n in range(1, numbers[-1] + 1):
            if f"{n}階" not in floors:
                out.append({"何": "伏図の無い階", "行": f"{n}階", "数字": "伏図 0 枚",
                            "理由": f"伏図のある階は {', '.join(sorted(floors))}。{n}階 が飛ぶ", "止める範囲": f"{n}階 の部材"})
        if "基礎" not in floors:
            out.append({"何": "伏図の無い階", "行": "基礎", "数字": "基礎伏図 0 枚", "理由": "地上の階の伏図があるのに基礎伏図が無い",
                        "止める範囲": "基礎 の部材"})
    if plans and not any(p.get("役目") == "柱・梁・基礎リスト" for p in used):
        out.append({"何": "リストの頁が無い", "行": "全体", "数字": "リスト 0 枚",
                    "理由": f"伏図 {len(plans)} 枚に対して、柱・梁・基礎リストの頁が 1 枚も無い",
                    "止める範囲": "リストの断面に頼る部材"})
    for f, pages_of in sorted(floors.items()):
        if len(pages_of) > 1:
            out.append({"何": "同じ階の伏図が 2 枚", "行": f, "数字": f"伏図 {len(pages_of)} 枚（頁 {pages_of}）",
                        "理由": "同じ階の伏図が 2 枚以上（範囲を分けた図か、版の重なり）", "止める範囲": f"{f} の伏図の頁 {pages_of}"})
    return out


def _numbers(text: Any) -> list[str]:
    return re.findall(r"\d+", norm(text))


def check_review_point(point: dict[str, Any], facts: list[dict[str, Any]]) -> tuple[str, dict[str, Any] | None]:
    """審査役（Q12）の指摘 1 つを、プログラムの数（review_facts）で確かめる（1-7・監査 T-V2-S1-A 10）。
    「通った」＝同じ種類・同じ行で、指摘の数字がプログラムの数字にある／「通らない」＝プログラムが同じ種類を数えたが、
    その行・数字の事実は無い（数え直して違う）／「未」＝プログラムが数えない種類か、指摘に数字が無い（人へ）"""
    kind = point.get("合わない相手")
    same_kind = [f for f in facts if f["何"] == kind]
    said = _numbers(point.get("数字"))
    if not same_kind or not said:
        return "未", None
    for fact in same_kind:
        if norm(fact["行"]) == norm(point.get("行")) and set(said) <= set(_numbers(fact["数字"])):
            return "通った", fact
    return "通らない", None


# ---------------------------------------------------------------------------------------------
# 1-門 出口の門（D55）
# ---------------------------------------------------------------------------------------------
HAND_PICK_PROOF = ("場所", "手", "試した道", "問いと答え")   # D50 の証明の 4 欄（record_schema.json の 手拾いの証明）


def _asked_pages(questions: Iterable[dict[str, Any]]) -> set[int]:
    """開いている問いが指す頁（問いの「頁」は 1 つか並び）"""
    out: set[int] = set()
    for q in questions:
        if q.get("状態", "開いている") not in OPEN_STATES:
            continue
        page = q.get("頁")
        out.update(page if isinstance(page, list) else [page] if isinstance(page, int) else [])
    return out


def _gate_sources(tag, pages, questions, records):
    """門の数え直しに使う頁と、問いの開閉・手拾いを裏付ける現存の行を結ぶ。"""
    asked = {q["番号"] for q in questions if q.get("種類") != "門"}
    rows = {r["番号"]: r for r in records if r["番号"] != f"S1-{tag}-gate"}
    summaries = [*(f"S1-{tag}-p{page['page']}-role" for page in pages),
                 f"S1-{tag}-noscale", f"S1-{tag}-review-ai"]
    evidence = sorted(n for n, r in rows.items() if r.get("問いの番号") in asked or r.get("状態") == "手拾い")
    return list(dict.fromkeys([*(n for n in summaries if n in rows), *evidence]))


def exit_gate(pages: list[dict[str, Any]], min_ratio: float = EXIT_MIN_RATIO, max_open: int = EXIT_MAX_OPEN,
              questions: Iterable[dict[str, Any]] = (), records: Iterable[dict[str, Any]] = (),
              no_scale_left: int = 0, review: dict[str, Any] | None = None) -> dict[str, Any]:
    """出口の条件「行き先の無い頁 0」「数量に使う役目の図に縮尺不要が 0（D66）」を数で測る。結果は 3 つ（D71・gates.py）。
    分母は読む頁（古い版で外した頁は入れない・版の答え待ちの頁は入れる）。決まった＝役目があり版の答え待ちでない頁。
    人に聞く＝役目の無い頁（版の答え待ちを除く）と、開いている問いのうち頁の役目の問いでない物（図の境目・題の無い図・
    階・版・審査）。手拾い＝記録の状態が「手拾い」の件数。
    進めない（上流がずれる）: 読む頁が 0・役目も問いも無い頁（行き先の無い頁）・手拾いの証明の欠け（D50）・1-3b の後も
    数量に使う役目に残った縮尺不要の図（no_scale_left）。仮で進める（数が足りないだけ）: 割合が min_ratio 未満か、仮・
    人に聞く・手拾いが max_open を超える。review（1-7 の審査の数）は門の記録に結ぶ（監査 T-V2-S0c-A 9）"""
    questions = list(questions)
    targets = [row for row in pages if row.get("使う", True) or row.get("版の保留")]
    total = len(targets)
    decided = sum(1 for row in targets if row.get("役目") and not row.get("版の保留"))
    provisional = sum(1 for row in targets if row.get("役目") and not row.get("版の保留") and row.get("役目の状態") != "確定")
    role_less_rows = [row for row in targets if not row.get("役目") and not row.get("版の保留") and not row.get("図名の問い")]
    role_less = len(role_less_rows)
    asked_pages = _asked_pages(questions)
    nowhere = [row["page"] for row in role_less_rows if row.get("page") not in asked_pages]
    other_open: dict[str, int] = {}
    for q in questions:
        if q.get("状態", "開いている") in OPEN_STATES and q.get("種類") not in ("頁の役目", "門"):
            other_open[q.get("種類") or "不明"] = other_open.get(q.get("種類") or "不明", 0) + 1
    ask = role_less + sum(other_open.values())
    hand = [r for r in records if r.get("状態") == "手拾い"]
    hand_missing = [r.get("番号") for r in hand
                    if not all((r.get("手拾いの証明") or {}).get(k) for k in HAND_PICK_PROOF)]
    named = sum(1 for row in targets if row.get("図名"))
    ratio = decided / total if total else 0.0
    causes: dict[str, int] = {}
    if not total:
        causes["読む頁が 0（入力が無いか、全部が古い版・読まない頁）"] = 1
    for kind, count in other_open.items():
        causes[f"開いている問い（{kind}）"] = count
    if hand_missing:
        causes["手拾いの証明の欄が欠ける（D50）"] = len(hand_missing)
    if no_scale_left:
        causes["1-3b の後も数量に使う役目に残った縮尺不要の図（D66）"] = no_scale_left
    for row in role_less_rows:
        if row.get("図名") is None:
            key = "図名が見つからない（表題欄の形が辞書の見出しに無いか、図名が文字で無い）"
        elif row.get("中身の確かめ") and row["中身の確かめ"].get("通った") is False:
            key = "辞書の役目と中身の形が食い違う"
        elif row.get("Q2") == "呼んでいない":
            key = "図名が辞書に無い（Q2 を呼んでいない）"
        else:
            key = "Q2 も決められない・並びと食い違う"
        causes[key] = causes.get(key, 0) + 1
    upstream = {"読む頁が 0（入力が無いか、全部が古い版・読まない頁）": 0 if total else 1,
                "行き先の無い頁（役目も問いも無い）": len(nowhere),
                "手拾いの証明の欄が欠ける（D50）": len(hand_missing),
                "数量に使う役目に残った縮尺不要の図（1-3b・D66）": no_scale_left}
    shortfall: dict[str, int] = {}
    if total and ratio < min_ratio:
        shortfall[f"役目の決まらない頁（決まった割合 {ratio:.1%} が {min_ratio:.0%} 未満・人に聞いている）"] = total - decided
    if provisional + ask + len(hand) > max_open:
        shortfall[f"仮・人に聞く・手拾いが {max_open} を超える"] = provisional + ask + len(hand)
    if other_open.get("審査"):
        shortfall["審査の確認待ち"] = other_open["審査"]
    result = gates.outcome(upstream, shortfall)
    reason = (f"行き先の決まった頁 {decided}／{total}（{ratio:.1%}）・図名のある頁 {named}・仮 {provisional}・人に聞く {ask}"
              f"（役目 {role_less}・ほかの問い {sum(other_open.values())}）・手拾い {len(hand)}・行き先の無い頁 {len(nowhere)}"
              f"・数量に使う役目に残った縮尺不要 {no_scale_left}。門: {result['門']}"
              + ("（" + "・".join(f"{k} {v}" for k, v in result["上流がずれる原因"]) + "）" if result["上流がずれる原因"] else ""))
    return {"条件": "行き先の無い頁 0／数量に使う役目の図に縮尺不要が 0", "決まった": decided, "全部": total,
            "割合": round(ratio, 4), "図名あり": named, "仮": provisional, "人に聞く": ask,
            "人に聞く 内訳": {"頁の役目": role_less, **other_open}, "行き先の無い頁": nowhere,
            "数量に使う役目に残った縮尺不要": no_scale_left, "手拾い": len(hand), "手拾いの証明の欠け": hand_missing,
            "上限": {"割合": min_ratio, "件数": max_open}, "審査": review or {"呼んだ": False}, **result,
            "理由": reason, "原因の候補": sorted(causes.items(), key=lambda kv: -kv[1])}


# ---------------------------------------------------------------------------------------------
# 人の答え（D59・inputs.json・監査 T-V2-S1-A 12）。問いごとに打ち込む形（I2 図の上で指す・I3 候補から選ぶ＋どれでもない
# なら I4 の文字・I6 指摘を確かめる）と、見せる図（頁と範囲）と、受ける答えの形（回答の契約）を問いのデータに持たせる。
# 答えは run_pages(answers={問いの番号: 答え}) で受け、確かめ（check_answer）を通った物だけを、その問いが止めていた所に
# 入れて S1 を流し直す（下流の 1-3・1-4・1-7・1-門 も答えで計算し直す）。通らない答えは何も変えずに「受けない」に理由つき
# ---------------------------------------------------------------------------------------------
# 問いの種類 → 打ち込む形（inputs.json の steps: 1-1 I2・1-3 I2・1-4 I3・1-5 I3・1-6 I3・1-7 I6）。1-1 の図面リストの
# 食い違いと 1-3 の題の無い図・縮尺のそろわない図は「どちらの答えか」なので I3（作る所で書く）
FORMS = {"図名": "I3", "図の分け方": "I2", "階": "I3", "版": "I3", "頁の役目": "I3", "審査": "I6"}
I6_CHOICES = ("直す", "このままでよい")
OPEN_STATES = ("開いている", "直す待ち")      # 「直す」と答えた審査は、直すまで開いたまま数える（管理宛て）
POINT_TOL_PT = 2.0                          # 指した所が見せた範囲の外へはみ出してよい幅（線の太さ程度・設計書に既定が無い）
NO_SCALE_HOLD_CHOICES = ("数量に使う（この図を読む）", "読まない（頁のとおり型枠に関係しない）")   # 1-3b の矛盾の保留
ROLE_NONE = "どれでもない（図名を打ち込む）"   # 頁の役目の I3 の「どれでもない」: 図名を打ち込めば辞書で引き直す（D41）


def needs(candidate: Any) -> str | None:
    """候補を選んだ時に、ほかに要る入力（文字＝I4・指す＝I2）。「どれでもない」「打ち込む」「教える」は文字、
    「指す」「示す」は図の上で指す"""
    text = str(candidate)
    if any(k in text for k in ("どれでもない", "打ち込む", "教える")):
        return "文字"
    if any(k in text for k in ("指す", "示す")):
        return "指す"
    return None


def attach_contract(q: dict[str, Any], sizes: dict[int, tuple[float, float]]) -> dict[str, Any]:
    """問いに 打ち込む形・見せる図・受ける答えの形 を付ける（画面が後の段でもこの形で答えを返せば S1 が受ける）"""
    form = q.get("入力の型") or FORMS.get(q.get("種類"), "I3")
    q["入力の型"] = form
    page = q.get("頁")
    pages = page if isinstance(page, list) else ([page] if isinstance(page, int) else [])
    if len(pages) == 1 and pages[0] in sizes:
        width, height = sizes[pages[0]]
        area = q.get("範囲_pt") or [0.0, 0.0, float(width), float(height)]
        q["位置を指す図"] = {"頁": pages[0], "範囲_pt": [round(float(v), 1) for v in area],
                          "見せ方": "この範囲を切り出して見せ、指した所を色で返す"}
    elif pages:
        q["位置を指す図"] = {"頁": pages, "範囲_pt": None, "見せ方": "頁ごとの縮小図を並べて見せる（指す所は無い）"}
    else:
        q["位置を指す図"] = None
    candidates = [str(c) for c in q.get("候補") or []]
    if form == "I6":
        shape = {"選んだ": list(I6_CHOICES), "理由": "空は受けない（直す時は、どこを直すか）"}
    else:
        shape = {"選んだ": candidates,
                 "文字が要る候補": [c for c in candidates if needs(c) == "文字"],
                 "指すが要る候補": [c for c in candidates if needs(c) == "指す"],
                 "文字": "候補に無い時に打ち込む（I4・どれでもない）。打ち込んだ図名は辞書の確定の行にもなる（D41）"}
        if form == "I2" or shape["指すが要る候補"]:
            shape["指した"] = "見せた範囲の中の点 [x, y] か箱 [x0, y0, x1, y1] の並び（頁の上の pt）"
    q["受ける形"] = shape
    q["答えの入口"] = "run_pages(answers={問いの番号: 答え}) か run_s1.py --answers（答えで S1 を流し直す）"
    return q


def _boxes_of(points: Any, q: dict[str, Any]) -> list[list[float]]:
    """指した所を箱の並びにする（点は大きさ 0 の箱）。見せた範囲の外は受けない"""
    area = (q.get("位置を指す図") or {}).get("範囲_pt")
    if not area:
        raise ValueError("この問いには指す図が無い")
    items = points if points and isinstance(points[0], (list, tuple)) else [points]
    out = []
    for item in items:
        if not isinstance(item, (list, tuple)) or len(item) not in (2, 4) or not all(isinstance(v, (int, float)) for v in item):
            raise ValueError(f"指した所は [x, y] か [x0, y0, x1, y1]（pt）: {item}")
        x0, y0, x1, y1 = (item[0], item[1], item[0], item[1]) if len(item) == 2 else item
        x0, x1 = sorted((float(x0), float(x1)))
        y0, y1 = sorted((float(y0), float(y1)))
        if x0 < area[0] - POINT_TOL_PT or y0 < area[1] - POINT_TOL_PT or x1 > area[2] + POINT_TOL_PT or y1 > area[3] + POINT_TOL_PT:
            raise ValueError(f"指した所 {item} が見せた範囲 {area} の外")
        out.append([round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)])
    return out


def check_answer(q: dict[str, Any], answer: Any) -> dict[str, Any]:
    """答えの確かめ（inputs.json の「確かめ」）。通れば形をそろえた答え、通らなければ ValueError（何も変えない）。
    I3: 候補の 1 つ（文字・指すが要る候補はその入力も）か、どれでもない＝文字（I4）。I2: 範囲の中を指す（候補があれば
    指すの要らない候補も選べる）。I6: 直す／このままでよい と、空でない理由"""
    if not isinstance(answer, dict):
        raise ValueError("答えは {選んだ, 文字, 指した, 理由} の形")
    form = q.get("入力の型") or FORMS.get(q.get("種類"), "I3")
    if "図ごとの答え" in answer and q["番号"].endswith("-untitled"):
        regions = answer["図ごとの答え"]
        if not isinstance(regions, dict) or set(regions) != set(q["図"]):
            raise ValueError("題の無い各図に対応する答えを指定してください")
        option = {**q, "番号": q["番号"] + "-region"}
        decisions = {n: check_answer(option, regions[n]) for n in q["図"]}
        return {"入力の型": form, "図ごとの答え": decisions}
    chosen = answer.get("選んだ")
    text = norm(answer.get("文字")) if answer.get("文字") is not None else ""
    reason = str(answer.get("理由") or "").strip()
    if form == "I6":
        if chosen not in I6_CHOICES:
            raise ValueError(f"選べるのは {I6_CHOICES}: {chosen}")
        if not reason:
            raise ValueError("理由の欄が空（直す時はどこを・このままでよい時は理由）")
        return {"入力の型": form, "選んだ": chosen, "理由": reason}
    candidates = [str(c) for c in q.get("候補") or []]
    out: dict[str, Any] = {"入力の型": form, "選んだ": None}
    if chosen is not None:
        if str(chosen) not in candidates:
            raise ValueError(f"選んだ「{chosen}」は問いの候補に無い")
        out["選んだ"] = str(chosen)
        need = needs(chosen)
        if need == "文字" and not text:
            raise ValueError(f"「{chosen}」は文字の欄が要る")
        if need == "指す" and not answer.get("指した"):
            raise ValueError(f"「{chosen}」は図の上で指す所が要る")
    elif not text and not (form == "I2" and answer.get("指した")):
        raise ValueError("候補を選ぶか、文字を打ち込むか（どれでもない）、図の上で指す")
    if text:
        out["文字"] = text
    if answer.get("指した"):
        out["指した"] = _boxes_of(answer["指した"], q)
    if form == "I2" and "指した" not in out and not (out["選んだ"] and needs(out["選んだ"]) is None):
        raise ValueError("図の上で指す所が要る")
    return out


def answer_author(answer, fallback="人"):
    if isinstance(answer, dict):
        if isinstance(author := answer.get("答えた人"), str) and author.strip():
            return author
        if answer.get("理由") == "開発用の代役・翔さんは未確認":
            return answer["理由"]
    return fallback


def take_answer(q: dict[str, Any], answers: dict[str, Any], who: str, sizes: dict[int, tuple[float, float]],
                ledger: dict[str, Any], apply: Callable[[dict[str, Any]], Any] | None = None) -> dict[str, Any] | None:
    """問い q への答えがあれば確かめ、通れば apply（その問いが止めていた所に答えを入れる）してから問いを閉じる。
    確かめか apply が ValueError なら、問いは開いたまま「受けない」に理由を残す。ledger は {受けた, 受けない}"""
    number = q["番号"]
    if number not in answers:
        return None
    attach_contract(q, sizes)
    raw = answers[number]
    try:
        out = check_answer(q, raw)
        effect = apply(out) if apply else None
    except ValueError as error:
        ledger["受けない"].append({"番号": number, "答え": raw, "理由": str(error)})
        q["受けなかった答え"] = {"答え": raw, "理由": str(error)}
        return None
    q.update({"状態": "閉じた", "答えた人": answer_author(raw, who), "人の答え": out})
    if q.get("答え") is None:
        q["答え"] = out
    ledger["受けた"][number] = {"答え": out, "影響": effect}
    return out


def answer_record(q: dict[str, Any], label: str, who: str, effect: Any = None) -> dict[str, Any]:
    """人の答えそのものの記録（台帳に戻す・D16・D19）。値の記録の差し替えとは別に、何をどう答えたかを残す"""
    return record(f"{q['番号']}-answer", f"{q['対象']} への人の答え", {"答え": q["人の答え"], "影響": effect, "答えた人": q.get("答えた人", who)}, "確定", "人",
                  ["D59", "D19"], f"{q.get('答えた人', who)} が答えた（{q['入力の型']}）", label, check="通った", question=q["番号"])


def replace_record(records: list[dict[str, Any]], number: str, value: Any, question_number: str, reason: str) -> bool:
    """値の記録を人の答えで差し替える（前の値と状態は「差し替え」に残す）"""
    rec = next((r for r in records if r.get("番号") == number), None)
    if rec is None:
        return False
    rec["差し替え"] = {"前の値": rec["値"], "前の状態": rec["状態"],
                    "時刻": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    rec.update({"値": value, "状態": "確定", "出どころ": "人", "理由": reason, "確かめ": "未", "問いの番号": question_number})
    return True


def union_box(boxes: Iterable[Iterable[float] | None]) -> list[float] | None:
    """箱の並びを囲む箱（見せる範囲）"""
    got = [list(b) for b in boxes if b]
    if not got:
        return None
    return [min(b[0] for b in got), min(b[1] for b in got), max(b[2] for b in got), max(b[3] for b in got)]


def _overlaps(a: Iterable[float] | None, b: Iterable[float]) -> bool:
    if not a:
        return False
    a, b = list(a), list(b)
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


RERUN_STEPS = ("S0 0-4c 図の所属", "S0 0-4d 縮尺不要", "S0 0-5 縮尺", "S1 1-3 図の分け方の確かめ", "S1 1-3b 縮尺不要の確かめ")
KEYPLAN_WHOLE_SHARE = 0.8   # 人が指したキープランの範囲が、疑いの図のこの割合以上を覆えば図ごとキープラン（設計書に既定が無い・decided.md）


def rerun_order(number: str, box: list[float] | None, question_number: str, why: str,
                exclude: list[list[float]] | None = None) -> dict[str, Any]:
    """人が境目を指して分け直した図の流し直しの指示（D19・監査 T-V2-S0c-A 8）。所属・縮尺不要・縮尺・分け方の確かめを
    この範囲でやり直すまで、この図は数量に読まない（読む False・縮尺は不明・縮尺不要は未判定）"""
    return {"図": number, "範囲_pt": box, "除く範囲_pt": exclude or [], "手": list(RERUN_STEPS), "問いの番号": question_number,
            "訳": why, "状態": "流し直し待ち"}


def _area(box: Iterable[float] | None) -> float:
    b = list(box or [])
    return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]) if len(b) == 4 else 0.0


def _clip(a: Iterable[float], b: Iterable[float]) -> list[float] | None:
    a, b = list(a), list(b)
    box = [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
    return box if box[0] < box[2] and box[1] < box[3] else None


def _drawn_figures(parent: dict[str, Any], boxes: list[list[float]], number: str, row: dict[str, Any],
                   why: str, question_number: str = "") -> list[dict[str, Any]]:
    """人が指した箱ごとの図。所属・縮尺不要・縮尺（S0 の 0-4c・0-4d・0-5）と 1-3・1-3b をこの箱で流し直すまで、
    数量に読まない（読む False・縮尺は不明・縮尺不要は未判定・D19・D56・監査 T-V2-S0c-A 8）"""
    out = []
    for index, box in enumerate(boxes, 1):
        out.append({**{k: parent.get(k) for k in ("s0", "種類", "役目の状態", "階", "支える柱", "階の状態", "階の出どころ")},
                    "number": f"{number}-h{index}", "図名": parent.get("図名"), "図名の出どころ": parent.get("図名の出どころ"),
                    "bbox_pt": box, "分け方": why, "役目": parent.get("役目") or row.get("役目"),
                    "役目の出どころ": parent.get("役目の出どころ") or f"頁の役目（{row.get('役目')}・人が指した図）",
                    "題の無い図": None, "一部とみた図": None, "読む": False, "外した理由": None, "答え待ち": None,
                    "そろい": "人が指した", "縮尺": None, "縮尺の状態": "不明", "縮尺不要の確かめ": "未判定（流し直し待ち）",
                    "縮尺の出どころ": "人が指した図（S0 の 0-5 をこの範囲で流し直す）", "キープランの疑い": None,
                    "流し直し待ち": rerun_order(f"{number}-h{index}", box, question_number, why)})
    return out


def apply_split_answers(split: dict[str, Any], row: dict[str, Any], label: str, db: list[dict[str, Any]],
                        answers: dict[str, Any], who: str, sizes: dict[int, tuple[float, float]],
                        ledger: dict[str, Any]) -> None:
    """1-3 の図の分け方の問いへの答えを、その頁の図に入れる（読むに戻す・外す・人が指した図に置き換える）"""
    figures = split["figures"]
    for q in split["questions"]:
        number = q["番号"]
        waiting = [f for f in figures if f.get("答え待ち") == number]

        def apply(ans: dict[str, Any], q=q, number=number, waiting=waiting) -> dict[str, Any]:
            changed: list[str] = []
            added: list[dict[str, Any]] = []
            chosen = ans.get("選んだ") or ""
            if number.endswith("-untitled"):
                choices = []
                for item in waiting:
                    selection = ans.get("図ごとの答え", {}).get(item["s0"], ans)
                    hit = re.fullmatch(r"図「(.+)」の一部", selection.get("選んだ") or "")
                    title = hit.group(1) if hit else selection.get("文字")
                    if not title:
                        raise ValueError("どの図の一部か、別の図なら図名が要る")
                    choices.append((item, title, hit))
                for item, title, hit in choices:
                    item.update({"図名": title, "図名の出どころ": "人の答え", **figure_role(title, row, db),
                                 "題の無い図": "人の答え", "一部とみた図": None if not hit else title,
                                 "読む": True, "答え待ち": None})
                    changed.append(item["number"])
            elif number.endswith("-keyplan"):
                boxes = ans.get("指した") or []
                for item in [f for f in figures if f.get("キープランの疑い")]:
                    pointed = needs(chosen) == "指す" and bool(boxes)
                    parts = [c for b in boxes if (c := _clip(item.get("bbox_pt") or [0, 0, 0, 0], b))] if pointed else []
                    share = sum(_area(c) for c in parts) / (_area(item.get("bbox_pt")) or 1.0)
                    if parts and share >= KEYPLAN_WHOLE_SHARE:
                        item.update({"読む": False, "外した理由": "キープラン（人の答え・図のほぼ全部）"})
                    elif parts:
                        # 図の中の小さな範囲だけがキープラン: 親の図は外さず、指した範囲だけを除いて所属・縮尺を流し直すまで保留
                        item.update({"読む": False, "外した理由": None, "除く範囲_pt": parts, "縮尺不要の確かめ": "未判定（流し直し待ち）",
                                     "流し直し待ち": rerun_order(item["number"], item.get("bbox_pt"), number,
                                                             f"人が指したキープランの範囲（図の {share:.0%}）を除いて分け直す",
                                                             exclude=parts)})
                        split.setdefault("流し直し待ち", []).append(item["流し直し待ち"])
                    else:
                        item.update({"読む": True, "外した理由": None})
                    item.update({"答え待ち": None, "キープランの疑い": None})
                    changed.append(item["number"])
            else:
                boxes = ans.get("指した")
                one = chosen == "1 枚の図"
                if not one and not boxes:
                    raise ValueError("図の境目を図の上で指す（図ごとの箱）")
                if one:
                    for item in waiting:
                        item.update({"読む": True, "答え待ち": None, "そろい": "そろわない（人が 1 枚の図と答えた）"})
                        changed.append(item["number"])
                else:
                    base = waiting[0]["number"] if len(waiting) == 1 else f"{number.removeprefix('Q-').removesuffix('-split')}"
                    parent = waiting[0] if len(waiting) == 1 else {"s0": None}
                    if q.get("図名も確認") and not ans.get("文字"):
                        raise ValueError("指した伏図の名前を入力してください")
                    if parent.get("bbox_pt") and not all(_clip(parent["bbox_pt"], box) for box in boxes):
                        raise ValueError("候補の図と重なる範囲を指してください")
                    if title := ans.get("文字"):
                        parent = {**parent, "図名": title, "図名の出どころ": "人の答え", **figure_role(title, row, db)}
                    added = _drawn_figures(parent, boxes, base, row, "人が指した境目（D25）", number)
                    split.setdefault("流し直し待ち", []).extend(i["流し直し待ち"] for i in added)
                    for item in waiting:
                        item.update({"読む": False, "外した理由": "人が指した境目の図に置き換えた", "答え待ち": None})
                        changed.append(item["number"])
                    figures.extend(added)
            for item in figures:
                if item["number"] in changed:
                    replace_record(split["records"], f"{item['number']}-split",
                                   {"分け方": item["分け方"], "読む": item["読む"], "そろい": item["そろい"],
                                    "題の無い図": item["題の無い図"], "一部とみた図": item["一部とみた図"],
                                    "役目": item["役目"], "役目の出どころ": item["役目の出どころ"], "外した理由": item.get("外した理由"),
                                    **({"除く範囲_pt": item["除く範囲_pt"], "流し直し待ち": "・".join(RERUN_STEPS)}
                                       if item.get("除く範囲_pt") else {})},
                                   number, f"人の答え（問い {number}）")
            for item in added:
                split["records"].append(record(f"{item['number']}-split", f"{label} の図 {item['number'].rsplit('-f', 1)[-1]}",
                                               {"分け方": item["分け方"], "範囲_pt": item["bbox_pt"], "読む": False,
                                                "流し直し待ち": "・".join(RERUN_STEPS)},
                                               "確定", "人", ["D25", "D59", "D19"],
                                               f"人が指した境目（問い {number}）。所属・縮尺不要・縮尺をこの範囲で流し直すまで数量に読まない",
                                               label, check="未", question=number, bbox_pt=item["bbox_pt"]))
            orders = [i["流し直し待ち"] for i in figures if i["number"] in changed + [a["number"] for a in added]
                      and i.get("流し直し待ち")]
            return {"変えた図": changed, "足した図": [i["number"] for i in added],
                    "読むに戻した図": [i["number"] for i in figures if i["number"] in changed and i["読む"]],
                    "流し直す": orders or None}

        if take_answer(q, answers, who, sizes, ledger, apply):
            split["records"].append(answer_record(q, label, who, ledger["受けた"][number]["影響"]))


# ---------------------------------------------------------------------------------------------
# 全体（1-1〜1-8）
# ---------------------------------------------------------------------------------------------
# ---------------------------------------------------------------------------------------------
# 1-3 図の分け方の確かめ（D25・D2・設計書 v2.48）。S0 の唯一の正の図に図名と役目を付け、縮尺のそろいで分け方を確かめる
# ---------------------------------------------------------------------------------------------
# 0-4c ④ のキープランは S0 が塊「キープラン」にする（設計書 v2.51・D25。ここでは数えるだけ）
# 1-3 の題の無い図の確かめ（設計書に数の既定が無い・decided.md 2026-12-01）: 線の端がこの距離（pt）の中で
# CONNECT_MIN か所以上重なれば、2 つの図の線はつながる（図の検出が 1 枚の図を割った）。近いとみる距離は S0 の
# 文・表の塊を付ける距離（頁の短い辺の BLOCK_ATTACH_SHARE）と同じ
CONNECT_PT = 1.5
CONNECT_MIN = 2
# そろいの確かめで「別の縮尺の図が混ざった」とみる 2 つ目の寸法の組（設計書に数の既定が無い・decided.md 2026-12-01）:
# 一番強い組の半分以上の数字の種類があり（読み違えた対の残りの小さな組は数えない）、縮尺が 15% 以上離れる
# （縮尺の系列で隣り合う 1/250 と 1/300・1/400 と 1/500 も 20% 以上離れる。それより近い組は線の長さの読みの誤差）
SPLIT_SECOND_SHARE = 0.5
SPLIT_SCALE_GAP = 0.15


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= s0.SCALE_AGREEMENT * max(a, b)


def figure_role(title: str | None, row: dict[str, Any], db: list[dict[str, Any]]) -> dict[str, Any]:
    """1-3: 図の役目。図の題を辞書で引く（伏図の頁の断面図など）。題の無い図・引けない題は頁の役目を仮に当てる"""
    hit = lookup_role(title, db) if title else None
    if hit:
        state = "確定" if hit["状態"] == "確定" else "仮"
        return {"役目": hit["役目"], "役目の状態": state, "役目の出どころ": f"図の題「{title}」を辞書で（{hit['言い回し']}）"}
    if row.get("役目"):
        return {"役目": row["役目"], "役目の状態": "仮",
                "役目の出どころ": "頁の役目（図の題が辞書に無い）" if title else "頁の役目（図の題が無い）"}
    return {"役目": None, "役目の状態": "不明", "役目の出どころ": "頁の役目も決まらない"}


def _endpoints(figure: dict[str, Any]) -> list[tuple[float, float]]:
    """図の線の端（紙の上の pt）。唯一の正の線は、縮尺の決まった図は実寸 mm・決まらない図は紙の上の mm"""
    k = figure.get("mm_per_pt") if figure.get("state") == "確定" and figure.get("mm_per_pt") else s0.PT_MM
    points = []
    for line in (figure.get("data") or {}).get("lines", []):
        points += [(line[0] / k, line[1] / k), (line[2] / k, line[3] / k)]
    return points


def _touches(a: dict[str, Any], b: dict[str, Any]) -> int:
    """a の線の端と b の線の端が CONNECT_PT の中（実際の距離）で重なる接点の数。同じ接点に集まる何本もの線の端は
    1 つに数える（監査 T-V2-S1-A 3: 格子の隣のます・同じ接点の重ね数えをしない）。探すのは格子の周りのますだけ（速さ）"""
    def near(grid: dict[tuple[int, int], list[tuple[float, float]]], x: float, y: float) -> bool:
        cx, cy = int(x // CONNECT_PT), int(y // CONNECT_PT)
        return any((x - u) ** 2 + (y - v) ** 2 <= CONNECT_PT ** 2
                   for i in (-1, 0, 1) for j in (-1, 0, 1) for u, v in grid.get((cx + i, cy + j), ()))

    others: dict[tuple[int, int], list[tuple[float, float]]] = {}
    for u, v in _endpoints(b):
        others.setdefault((int(u // CONNECT_PT), int(v // CONNECT_PT)), []).append((u, v))
    contacts: dict[tuple[int, int], list[tuple[float, float]]] = {}
    count = 0
    for x, y in _endpoints(a):
        if near(others, x, y) and not near(contacts, x, y):
            contacts.setdefault((int(x // CONNECT_PT), int(y // CONNECT_PT)), []).append((x, y))
            count += 1
    return count


def _scale_known(a: dict[str, Any]) -> bool:
    return a.get("state") == "確定" and bool(a.get("mm_per_pt"))


def _scale_differs(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return (a.get("state") == "確定" and b.get("state") == "確定" and bool(a.get("mm_per_pt")) and bool(b.get("mm_per_pt"))
            and not _same(a["mm_per_pt"], b["mm_per_pt"]))


def untitled_check(figures: list[dict[str, Any]], size: Iterable[float]) -> dict[str, dict[str, Any]]:
    """1-3（D25）: 図名の付かない線の図が、隣の図の一部（割りすぎ）か、別の図（図名の読み落とし）かを、
    線のつながりと縮尺で確かめる。戻り値 {S0 の図の番号: {判定, 一部とみた図, 図名, 理由, 聞く}}
    - 線のつながる図をまとめる。まとまりに図名の付いた図が 1 つ → 題の無い図はその図の一部（縮尺が違えば聞く）
    - 図名の付いた図が 2 つ以上 → どの図の一部か聞く
    - 図名の付いた図が無いまとまり → 近く（頁の短い辺の BLOCK_ATTACH_SHARE）に図名の付いた図があり縮尺が違えば別の図、
      縮尺で分けられなければ聞く。近くに無ければ別の図（図名の読み落とし・仮）"""
    size = tuple(size)
    reach = s0.BLOCK_ATTACH_SHARE * min(size) if size else 0.0
    parent = list(range(len(figures)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    links: dict[int, list[int]] = {}
    for i, a in enumerate(figures):
        for j in range(i + 1, len(figures)):
            b = figures[j]
            if s0._box_distance(a["bbox_pt"], b["bbox_pt"]) <= CONNECT_PT and _touches(a, b) >= CONNECT_MIN:
                parent[find(i)] = find(j)
                links.setdefault(i, []).append(j)
                links.setdefault(j, []).append(i)
    groups: dict[int, list[int]] = {}
    for i in range(len(figures)):
        groups.setdefault(find(i), []).append(i)
    titled_all = [f for f in figures if f.get("title")]
    out: dict[str, dict[str, Any]] = {}
    for members in groups.values():
        titled = [figures[i] for i in members if figures[i].get("title")]
        for i in members:
            figure = figures[i]
            if figure.get("title"):
                continue
            joined = [figures[j]["number"] for j in links.get(i, [])]
            if len(titled) == 1:
                owner = titled[0]
                if _scale_differs(figure, owner):
                    out[figure["number"]] = {"判定": "聞く", "理由": f"図「{owner['title']}」と線がつながるが縮尺が違う"}
                else:
                    known = _scale_known(figure) and _scale_known(owner)
                    out[figure["number"]] = {"判定": "隣の図の一部", "一部とみた図": owner["number"], "図名": owner["title"],
                                             "縮尺で確かめた": known,
                                             "理由": f"線の端が図「{owner['title']}」の線とつながる（図の検出が 1 枚の図を割った）"
                                                     + (f"・つながる図 {len(joined)}" if joined else "")
                                                     + ("" if known else "。縮尺が決まっていないので、そろいは確かめられない（仮）")}
                continue
            if len(titled) > 1:
                out[figure["number"]] = {"判定": "聞く", "理由": "図名の付いた図 "
                                         + "・".join(f"「{f['title']}」" for f in titled) + " の両方と線がつながる"}
                continue
            near = sorted((s0._box_distance(figure["bbox_pt"], f["bbox_pt"]), k) for k, f in enumerate(titled_all))
            near = [titled_all[k] for d, k in near if d <= reach]
            together = f"（線のつながる題の無い図 {len(members) - 1} と 1 枚の図とみる）" if len(members) > 1 else ""
            if not near:
                out[figure["number"]] = {"判定": "別の図（仮）",
                                         "理由": "近くに図名の付いた図が無く、どの図とも線がつながらない（図名の読み落とし）" + together}
            elif all(_scale_differs(figure, f) for f in near):
                out[figure["number"]] = {"判定": "別の図",
                                         "理由": "近くの図 " + "・".join(f"「{f['title']}」（1/{f.get('scale_on_page')}）" for f in near)
                                                 + f" と縮尺が違う（1/{figure.get('scale_on_page')}・図名の読み落とし）" + together}
            else:
                out[figure["number"]] = {"判定": "聞く",
                                         "理由": "近くの図 " + "・".join(f"「{f['title']}」" for f in near)
                                                 + " と線がつながらず、縮尺でも分けられない" + together}
    return out


def no_scale_recheck(item: dict[str, Any], figure: dict[str, Any], row: dict[str, Any], number: str, target: str,
                     label: str) -> dict[str, Any] | None:
    """1-3b 縮尺不要の確かめ（D66・D56）。S0 の 0-4d で縮尺不要にした図の役目（図の役目・無ければ頁の役目）が
    数量に使う図なら縮尺不要を外す: S0 で決まった縮尺はそのまま使い、決まらなければ 0-6 の後回し（S0 が残した
    道ごとの理由つき・D67・D69）。数量に使わない役目なら縮尺不要のまま。役目が決まらない（1-6 で人に回った）頁の図は
    縮尺不要のまま仮（役目が決まった流し直しで確かめ直す）。item に「縮尺不要」を付け、記録を返す（印の無い図は None）"""
    mark = figure.get("no_scale") or {}
    if not mark.get("縮尺不要"):
        item["縮尺不要"] = None
        return None
    role, role_state = item.get("役目"), item.get("役目の状態")
    why = f"S0 の 0-4d で縮尺不要（{mark.get('当たった所')}「{mark.get('文字')}」に「{mark.get('言い回し')}」）"
    deferred = None
    if not role or role_state == "不明":
        verdict, keep, state = "役目待ち", True, "仮"
        reason = (f"{why}。役目がまだ決まらない（頁の役目は人の答え待ち）ので、縮尺不要のまま仮にする。"
                  "役目が決まった流し直しで確かめ直す（1-3b の ②）")
    elif role in QUANTITY_ROLES:
        verdict, keep = "外した", False
        state = "確定" if role_state == "確定" else "仮"
        if item.get("縮尺の状態") == "確定":
            reason = (f"{why}。図の役目が数量に使う図（{role}・{item.get('役目の出どころ')}）なので縮尺不要を外し、"
                      f"S0 で決まった縮尺 1/{item.get('縮尺')} をそのまま使う")
        else:
            deferred = mark.get("戻した時の後回し")
            routes = (deferred or {}).get("道ごとの理由") or {}
            if deferred and all(routes.get(r) for r in s0.ROUTES) and deferred.get("組"):
                reason = (f"{why}。図の役目が数量に使う図（{role}・{item.get('役目の出どころ')}）なので縮尺不要を外す。"
                          f"S0 の 0-5 の道で縮尺が決まらないので、すぐ聞かず後回し（{deferred['決め直す手']}・"
                          f"2-4b でも決まらなければ組 {deferred['組']} で 1 問・D67・D56）")
            else:
                missing = "道ごとの理由" if not (deferred and all(routes.get(r) for r in s0.ROUTES)) else "後回しの組"
                deferred, state = None, "不明"
                reason = (f"{why}。図の役目が数量に使う図（{role}）なので縮尺不要を外すが、縮尺が決まらず、"
                          f"S0 の{missing}も無い（行き先の無い図・S0 を版 10 以降で流し直す）")
    else:
        verdict, keep = "縮尺不要のまま", True
        state = "確定" if role_state == "確定" else "仮"
        reason = f"{why}。図の役目（{role}・{item.get('役目の出どころ')}）は数量を測らない図なので、縮尺不要のまま"
    item["縮尺不要"] = {"判定": verdict, "縮尺不要": keep, "状態": state, "言い回し": mark.get("言い回し"),
                       "後回し": deferred, "理由": reason}
    if deferred:
        item["後回し"] = deferred
    return record(f"{number}-noscale", f"{target} の縮尺不要の確かめ",
                  {"判定": verdict, "縮尺不要": keep, "役目": role, "縮尺": item.get("縮尺") if not keep else None,
                   "後回し": (deferred or {}).get("決め直す手")},
                  state, "文字", ["D66", "D56"], reason, label,
                  check="通った" if state == "確定" else ("通らない" if state == "不明" else "未"),
                  depends=[f"{figure['number']}-scale", f"{number}-split"])


def skipped_page_no_scale(page_truth: dict[str, Any], row: dict[str, Any], label: str, base: str,
                          db: list[dict[str, Any]]) -> dict[str, Any]:
    """1-3b の読まない頁の分（監査 T-V2-S0c-A 19・D66・D67）。頁ごと外す前に、縮尺不要の図の題を辞書と照らす。
    - 版の答え待ちの頁（1-5）: 縮尺不要のまま仮（版が決まった流し直しで、読む版なら頁と図の役目で確かめ直す）
    - 古い版の頁（1-5 で外した）: 読まないので縮尺不要のまま（確定）
    - 型枠に関係しない頁: 図の題が数量に使う役目なら、黙って外さず矛盾の保留（仮）にして人に聞く（I3）。
      ほかは縮尺不要のまま（頁の役目が確定なら確定）
    戻り値 {counts, questions, records, held}（held は保留した図の一覧）"""
    counts = {"1-3b 縮尺不要のまま": 0, "1-3b 縮尺不要のまま 読まない頁": 0, "1-3b 版待ち（仮）": 0,
              "1-3b 読まない頁で照らした図": 0, "1-3b 読まない頁の数量の図題": 0, "1-3b 矛盾の保留": 0,
              "1-3b 数量に使う役目に残った": 0}
    questions: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    held: list[dict[str, Any]] = []
    for figure in page_truth.get("figures") or []:
        mark = figure.get("no_scale") or {}
        if not mark.get("縮尺不要"):
            continue
        number, title = figure["number"], figure.get("title")
        target = f"{label} の図 {figure.get('index')}" + (f"「{title}」" if title else "")
        why = f"S0 の 0-4d で縮尺不要（{mark.get('当たった所')}「{mark.get('文字')}」に「{mark.get('言い回し')}」）"
        hit, q = None, None
        if row.get("版の保留"):
            verdict, state, keep = "版待ち", "仮", True
            counts["1-3b 版待ち（仮）"] += 1
            reason = (f"{why}。頁の版が人の答え待ち（1-5）なので縮尺不要のまま仮にする。読む版と決まった流し直しで、"
                      "頁と図の役目で確かめ直す（1-3b の ②）")
        elif not row.get("使う", True):
            verdict, state, keep = "縮尺不要のまま", "確定", True
            reason = f"{why}。古い版の頁（1-5 で外した）は読まないので、縮尺不要のまま"
        else:
            counts["1-3b 読まない頁で照らした図"] += 1
            hit = lookup_role(title, db) if title else None
            if hit and hit["役目"] in QUANTITY_ROLES:
                counts["1-3b 読まない頁の数量の図題"] += 1
                counts["1-3b 矛盾の保留"] += 1
                verdict, state, keep = "矛盾の保留", "仮", True
                reason = (f"{why}。頁の役目は「{row['役目']}」（読まない）だが、図の題「{title}」は辞書で数量に使う図"
                          f"（{hit['役目']}・{hit['言い回し']}）。頁ごと黙って外さず、この図を読むかを人に聞く（1-3b・D66）")
                q = question(f"Q-{base}-{figure.get('index')}-noscale", "頁の役目", target,
                             f"{label} は型枠に関係しない頁とみましたが、図 {figure.get('index')}「{title}」は{hit['役目']}"
                             "の題です。この図を数量に使いますか",
                             reason, candidates=NO_SCALE_HOLD_CHOICES, stops="この図", form="I3")
                q["頁"] = row["page"]
                if figure.get("bbox_pt"):
                    q["範囲_pt"] = list(figure["bbox_pt"])
                questions.append(q)
                held.append({"図": number, "頁": row["page"], "図の題": title, "役目": hit["役目"], "問いの番号": q["番号"]})
            else:
                verdict, keep = "縮尺不要のまま", True
                state = "確定" if row.get("役目の状態") == "確定" else "仮"
                reason = (f"{why}。頁の役目「{row['役目']}」は数量を測らない頁で、図の題も数量に使う役目に当たらない"
                          f"（{'辞書で ' + hit['役目'] if hit else '辞書に無い' if title else '題が無い'}）ので縮尺不要のまま")
        if verdict == "縮尺不要のまま":
            counts["1-3b 縮尺不要のまま"] += 1
            counts["1-3b 縮尺不要のまま 読まない頁"] += 1
            if hit and hit["役目"] in QUANTITY_ROLES:
                counts["1-3b 数量に使う役目に残った"] += 1      # 確かめ: 0 のはず（数量の図題は保留にする）
        records.append(record(f"{number}-noscale", f"{target} の縮尺不要の確かめ",
                              {"判定": verdict, "縮尺不要": keep, "頁の役目": row.get("役目"),
                               "図の題の役目": hit["役目"] if hit else None},
                              state, "文字", ["D66", "D56"], reason, label,
                              check="通った" if state == "確定" else "未", depends=[f"{number}-scale"],
                              question=q["番号"] if q else None, bbox_pt=figure.get("bbox_pt"),
                              mm_per_pt=real_mm_per_pt(figure)))
    return {"counts": counts, "questions": questions, "records": records, "held": held}


def figure_split(figure: dict[str, Any]) -> dict[str, Any]:
    """S0 の図の分け方（0-4c）を形で引く（監査 T-V2-S0c-A 13: 「図の検出」の文字列だけで分けられたかを決めない）。
    S0 版 16 からは図の「分け方」{道, 結果, 分けられた, 保留}。それより前の唯一の正は figure_range から読み替える"""
    split = figure.get("分け方")
    if isinstance(split, dict) and "分けられた" in split:
        return split
    detected = figure.get("figure_range") == "図の検出"
    return {"道": "図の検出" if detected else "頁全体", "結果": "成功" if detected else "仮", "分けられた": detected,
            "保留": None}


_SPLIT_ROUTE_TEXT = {"図の検出": "図の検出（図枠の線を除いた線のかたまり・図名・すき間）", "枠": "① 枠（枠線の中を升に分けた）",
                     "すき間": "② 図名とすき間（線の無いすき間で切り、図名を一番近い線のかたまりに付けた）"}


def split_figures(page_truth: dict[str, Any], row: dict[str, Any], name: str, tag: str,
                  db: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """1-3 の 1 頁分（AI なし）。戻り値 {figures, questions, records}。figures の 1 件は
    {number, 図名, 図名の出どころ, 役目, 役目の状態, 役目の出どころ, 分け方, 題の無い図, 一部とみた図, 読む, そろい, 縮尺, ...}。
    キープランは S0 が塊にした（0-4c ④）。S0 が外せなかったキープランの疑い（頁の図が 1 枚・大きな図）は、
    語の位置つきで頁ごとに 1 問で確かめ、答えまで読まない。S0 の割りすぎの恐れの頁では、図名の付いた図と
    結べない題の無い図を「別の図（仮）」で読まずに聞く（監査 T-V2-S1-A 4）"""
    db = db if db is not None else load_synonyms()
    page = page_truth["page"]
    label = f"{name}#p{page}"
    base = f"S1-{tag}-p{page}"
    figures = page_truth.get("figures") or []
    questions: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    out: list[dict[str, Any]] = []
    # 図が 1 つも無い頁も「検出できた」にしない（監査 T-V2-S1-A 3: 空の一覧で all() が真になり、読む頁が問い無しで抜けた）
    detected = bool(figures) and all(figure_split(f)["分けられた"] for f in figures)
    page_q = None
    if not detected and row.get("役目") and row["役目"] != NOT_READ:
        why = ("頁の中に線の図が 1 つも無い（S0 の唯一の正に図が無い）" if not figures
               else "頁の中の図を検出できない")
        page_q = question(f"Q-{base}-split", "図の分け方", label,
                          f"{label} の中の図の境目が決められません。この頁に図は何枚あり、どこで分かれていますか（図の上で境目を指す）",
                          f"{why}（D25: 境目が決まらない頁だけ人に聞く）",
                          candidates=[f"図 {f['number'].rsplit('-f', 1)[-1]}（{', '.join(str(round(v)) for v in f.get('bbox_pt') or [])}）"
                                      for f in figures], stops="この頁の図", form="I2")
        page_q["頁"] = row["page"]
        questions.append(page_q)
        if not figures:
            records.append(record(f"{base}-split", f"{label} の図の分け方", {"図": 0}, "不明", "線", ["D25"],
                                  why, label, check="通らない", question=page_q["番号"]))
    checks = untitled_check(figures, page_truth.get("size_pt") or ()) if detected and len(figures) > 1 else {}
    # 図が 1 枚だけの頁の題の無い図は、頁の図名の図（隣の図が無いので割りすぎも読み落としも起きない・監査 3）
    if detected and len(figures) == 1 and not figures[0].get("title"):
        checks[figures[0]["number"]] = {"判定": "頁の図（1 枚）", "図名": row.get("図名"),
                                        "理由": "頁の中の線の図は 1 枚だけなので、頁の図名の図"
                                                + ("" if row.get("図名") else "（頁の図名も無い）")}
    # S0 の割りすぎの恐れ（線の図が図名の 2 倍を超える）の頁は、結べない題の無い図を仮に別の図として読まない（監査 4）
    page_split = page_truth.get("split") or {}
    oversplit = page_split.get("結果") == "割りすぎ" if "結果" in page_split else bool(page_split.get("割りすぎの恐れ"))
    if oversplit:
        for number, check in checks.items():
            if check.get("判定") == "別の図（仮）":
                checks[number] = {**check, "判定": "聞く",
                                  "理由": check["理由"] + "。S0 で割りすぎの恐れの頁なので、仮に別の図として読まない"}
    for number, check in checks.items():
        if check["判定"] == "別の図（仮）":
            checks[number] = {**check, "判定": "聞く"}
    # 題の無い図で決まらない物は、頁ごとに 1 問（図名の数だけの候補と「別の図」・設計書 1-3 の ②）
    asked = [f for f in figures if checks.get(f["number"], {}).get("判定") == "聞く"]
    untitled_q = None
    if asked and row.get("役目") and row["役目"] != NOT_READ:
        indices = "・".join(f["number"].rsplit("-f", 1)[-1] for f in asked)
        titles = list(dict.fromkeys(f["title"] for f in figures if f.get("title")))
        where = "・".join(f"図 {f['number'].rsplit('-f', 1)[-1]}（{', '.join(str(round(v)) for v in f.get('bbox_pt') or [])}）"
                          for f in asked[:10]) if oversplit else ""
        untitled_q = question(f"Q-{base}-untitled", "図の分け方", f"{label} の題の無い図 {len(asked)} 枚（図 {indices}）",
                              f"{label} の 図名の付いていない図（図 {indices}）は、どの図の一部ですか。それとも別の図ですか"
                              + (f"（頁の上の位置 pt: {where}）" if where else ""),
                              "；".join(sorted({checks[f["number"]]["理由"] for f in asked}))[:300],
                              candidates=[f"図「{x}」の一部" for x in titles] + ["別の図（図名を教える）"],
                              stops="この図と、この図に頼る値（ほかの図は進める）", form="I3")
        untitled_q.update({"頁": row["page"], "範囲_pt": union_box(f.get("bbox_pt") for f in asked),
                           "図": [f["number"] for f in asked],
                           "図ごとの入力": [{"図": f["number"], "範囲_紙pt": f.get("bbox_pt"),
                                              "候補": untitled_q["候補"]} for f in asked]})
        questions.append(untitled_q)
    # キープランの疑い（S0 の 0-4c ④ が外せなかった図）: 頁ごとに 1 問・語の位置つき（I2: 図の上で指す）
    suspects = [f for f in figures if f.get("keyplan_suspect")]
    keyplan_q = None
    if suspects and row.get("役目") and row["役目"] != NOT_READ:
        shown = "・".join(f"図 {f['number'].rsplit('-f', 1)[-1]} の「{f['keyplan_suspect']['語']}」"
                          f"（{', '.join(str(round(v)) for v in f['keyplan_suspect']['位置_pt'])}）" for f in suspects)
        keyplan_q = question(f"Q-{base}-keyplan", "図の分け方", f"{label} のキープランの疑い {len(suspects)} 図",
                             f"{label} の {shown} の所にキープランがありますか。あれば、その範囲を図の上で指してください"
                             "（キープランは読みません。無ければ「無い」）",
                             "；".join(sorted({f["keyplan_suspect"]["理由"] for f in suspects}))[:300],
                             candidates=["キープランがある（範囲を指す）", "無い（図を読む）"],
                             stops="この図と、この図に頼る値（ほかの図は進める）", form="I2")
        keyplan_q.update({"頁": row["page"], "範囲_pt": union_box(f.get("bbox_pt") for f in suspects)})
        questions.append(keyplan_q)
    titled = [f for f in figures if f.get("title")]
    plan_missing = (row.get("役目") in PLAN_ROLES and titled and not any(
        figure_role(f["title"], {}, db)["役目"] in PLAN_ROLES for f in titled))
    largest = max(figures, key=lambda f: _area(f.get("bbox_pt")), default=None)
    for figure in figures:
        index = figure["number"].rsplit("-f", 1)[-1]
        number = f"{base}-f{index}"
        target = f"{label} の図 {index}" + (f"「{figure['title']}」" if figure.get("title") else "")
        check = checks.get(figure["number"])
        title = figure.get("title") or (check or {}).get("図名")
        if figure.get("title"):
            title_source = "図の題"
        elif check and check.get("一部とみた図") and title:
            title_source = f"隣の図 {check['一部とみた図']} の一部"
        elif check and check["判定"] == "頁の図（1 枚）" and title:
            title_source = "頁の図名（頁の図は 1 枚）"
        else:
            title_source = None
        item = {"number": number, "s0": figure["number"], "図名": title, "図名の出どころ": title_source,
                "種類": figure.get("kind"), "bbox_pt": figure.get("bbox_pt"),
                "分け方": (_SPLIT_ROUTE_TEXT.get(figure_split(figure)["道"], figure_split(figure)["道"])
                           if figure_split(figure)["分けられた"] else f"頁全体を 1 枚（{figure.get('figure_range')}）"),
                "分け方の結果": figure_split(figure)["結果"], "分け方の保留": figure_split(figure)["保留"],
                **figure_role(title, row, db),
                "題の無い図": (check or {}).get("判定"), "一部とみた図": (check or {}).get("一部とみた図"),
                "読む": True, "外した理由": None, "答え待ち": None, "そろい": None,
                "縮尺": figure.get("scale_on_page"), "縮尺の状態": figure.get("state"), "縮尺の出どころ": figure.get("basis")}
        if title_source == "頁の図名（頁の図は 1 枚）" and str(item["役目の出どころ"]).startswith("図の題"):
            item["役目の出どころ"] = item["役目の出どころ"].replace("図の題", "頁の図名", 1) + "（頁の図は 1 枚）"
        recheck = no_scale_recheck(item, figure, row, number, target, label)   # 1-3b（D66）
        if recheck:
            records.append(recheck)
        # そろい（D25: 1 枚の図の中で縮尺がそろわなければ分け方が違う）
        strong = [c for c in (figure.get("clusters") or []) if c["values"] >= s0.MIN_PAIRS]
        apart = [c for c in strong[1:] if c["values"] >= SPLIT_SECOND_SHARE * strong[0]["values"]
                 and abs(c["mm_per_pt"] - strong[0]["mm_per_pt"]) > SPLIT_SCALE_GAP * max(c["mm_per_pt"], strong[0]["mm_per_pt"])] \
            if strong else []
        if apart:
            scales = [f"1/{round(c['mm_per_pt'] / s0.PT_MM)}（寸法の数字 {c['values']} 種）" for c in [strong[0], *apart]]
            item["そろい"] = "そろわない"
            q = question(f"Q-{number}-split", "図の分け方", target,
                         f"{target} の中に、縮尺の違う寸法の組が {len(scales)} つあります（{'・'.join(scales)}）。"
                         "ここで 1 枚の図ですか、それとも何枚かの図に分かれていますか", "1 枚の図の中で縮尺がそろわない（D25）",
                         candidates=["1 枚の図", "分かれている（境目を示す）"], stops="この図と、この図に頼る値", form="I3")
            q.update({"頁": row["page"], "範囲_pt": figure.get("bbox_pt")})
            questions.append(q)
            item.update({"読む": False, "答え待ち": q["番号"]})        # 答えが来るまでこの図と頼る値は読まない（監査 3）
            records.append(record(f"{number}-split", f"{target} の分け方", {"そろい": "そろわない", "寸法の組": scales}, "不明",
                                  "線", ["D25", "D2"], "1 枚の図の中に縮尺の違う寸法の組がある（分け方が違うとみる）", label,
                                  check="通らない", depends=[f"{figure['number']}-scale"], question=q["番号"],
                                  bbox_pt=figure.get("bbox_pt"), mm_per_pt=real_mm_per_pt(figure)))
            out.append(item)
            continue
        item["そろい"] = "そろう" if strong else "寸法の組が少ない"
        item["キープランの疑い"] = figure.get("keyplan_suspect")
        asked_here = None
        failed_plan_check = (len(figures) > 1 and item["役目"] in PLAN_ROLES
                             and (figure.get("check") or {}).get("result") in ("保留", "戻す"))
        if figure.get("keyplan_suspect"):
            suspect = figure["keyplan_suspect"]
            state, check_mark = "不明", "通らない"
            reason = f"キープランの疑い: {suspect['理由']}（語の位置 pt {suspect['位置_pt']}）"
            if keyplan_q:
                asked_here = keyplan_q["番号"]
            else:
                check_mark, reason = "未", reason + "（頁の役目が決まらないので、頁の役目の問いが先）"
        elif page_q:
            state, check_mark, reason = "不明", "通らない", f"頁の中の図を検出できない（{figure.get('figure_range')}）"
            asked_here = page_q["番号"]
        elif ((item["分け方の保留"] or figure.get("所属の保留") or failed_plan_check) and figure.get("title")) or (
                plan_missing and figure is largest):
            missing_here = plan_missing and figure is largest
            reason = item["分け方の保留"] or (
                "寸法線の所属が決まらない（D25）" if figure.get("所属の保留")
                else "実寸にした寸法が合わず、別の図の寸法が混ざっていないか確かめる（0-7・D25）" if failed_plan_check
                else "頁の役目と対応する伏図の題が見つからない（D25）")
            q = question(f"Q-{number}-split", "図の分け方", target,
                         "伏図または別図の境目を図の上で示してください"
                         + ("。伏図の名前も入力してください" if missing_here else ""),
                         reason, ["分かれている（境目を示す）"], stops="この図と、この図に頼る値", form="I2")
            q.update({"頁": row["page"], "候補の範囲_pt": figure.get("bbox_pt"), "図": [figure["number"]]})
            if missing_here:
                q["図名も確認"] = True
            questions.append(q)
            state, check_mark, asked_here = "不明", "通らない", q["番号"]
        elif check and check["判定"] == "聞く":
            state, check_mark, reason = "不明", "通らない", f"題の無い図: {check['理由']}"
            if untitled_q:
                asked_here = untitled_q["番号"]
            else:
                check_mark, reason = "未", reason + "（頁の役目が決まらないので、頁の役目の問いが先）"
        elif check and check["判定"] == "別の図（仮）":
            state, check_mark, reason = "仮", "未", f"題の無い図: {check['理由']}"
        elif not strong or (check and check.get("縮尺で確かめた") is False):
            # 確かめられない物は「通った」にしない（監査 3: 寸法の組が無い・縮尺の決まらない図を結んだ）
            state, check_mark = "仮", "未"
            reason = ("図の中に比のそろう寸法の組が無い（そろいは確かめられない）" if not strong
                      else "図の中の寸法の組の縮尺がそろう")
            if check:
                reason += f"。題の無い図: {check['理由']}"
        else:
            state, check_mark = "確定", "通った"
            reason = "図の中の寸法の組の縮尺がそろう"
            if check:
                reason += f"。題の無い図: {check['理由']}"
        if asked_here:
            item.update({"読む": False, "答え待ち": asked_here})
        records.append(record(f"{number}-split", f"{target} の分け方", {"分け方": item["分け方"], "読む": item["読む"],
                                                                     "そろい": item["そろい"], "題の無い図": item["題の無い図"],
                                                                     "一部とみた図": item["一部とみた図"], "役目": item["役目"],
                                                                     "役目の出どころ": item["役目の出どころ"]},
                              state, "線", ["D25", "D2"],
                              reason, label, check=check_mark,
                              depends=[f"{figure['number']}-scale"]
                              + ([f"{check['一部とみた図']}-scale"] if check and check.get("一部とみた図") else []),
                              question=asked_here, bbox_pt=figure.get("bbox_pt"), mm_per_pt=real_mm_per_pt(figure)))
        out.append(item)
    return {"figures": out, "questions": questions, "records": records}


def _ask_judge(judge: Callable[[dict[str, Any]], dict[str, Any]], request: dict[str, Any]) -> dict[str, Any]:
    """judge を呼ぶ。例外（頁の画像が描けない・口の不具合）で流しを止めず「不明」の答えにする（監査 T-V2-S1-A 9）"""
    try:
        answer = judge(request)
    except Exception as exc:  # noqa: BLE001
        return {"役目": "不明", "図名の文字": "", "根拠": f"判断する役を呼べない（{type(exc).__name__}: {exc}）"}
    return answer if isinstance(answer, dict) else {"役目": "不明", "図名の文字": "", "根拠": "答えが辞書でない"}


def _ask_reviewer(reviewer: Callable[[dict[str, Any]], dict[str, Any]], request: dict[str, Any]) -> dict[str, Any]:
    """reviewer を呼ぶ。例外・辞書でない答え・並びでない指摘は流しを止めず「失敗」の答えにし、不明の記録へつなぐ
    （判断する役の _ask_judge と同じ扱い・after.json ①・D16・監査 T-V2-S0c-A 6）。S0 の 0-門 と同じ gates.ask_reviewer"""
    return gates.ask_reviewer(reviewer, request)


def _q2_verdict(row: dict[str, Any], answer: dict[str, Any], known: list[dict[str, Any]],
                decided_by_stem: dict[str, list[str]]) -> dict[str, Any]:
    """Q2（と読み直し Q11）の答え 1 つの検査（after.json ①③）。行は変えない。
    段: None＝通った・"形"＝図名の文字が文字データと合わない（② 問い直し）・"確かめ"＝図番の並びか同じ図名の並びと食い違う
    （⑦ 読み直し）・"不明"＝判断する役も決められない（人へ）"""
    role = (answer or {}).get("役目")
    said = str((answer or {}).get("図名の文字") or "").strip()
    target = literal_target(row)
    if role == "不明" and not said:
        match = "答えなし"      # 判断する役が決められず図名も書かない（口が ① ② を済ませて得られなかった時も）。照らす字が無い
    elif target:
        match = "合う" if literal_match(said, target) else "合わない"
    else:
        match = "文字データ無し"
    name = row["図名"] or (norm(said) if said else None)
    out = {"役目": role, "図名の文字": said, "照合": match, "図番の並び": None, "照らす文字": target}
    if match == "合わない":
        return {**out, "段": "形", "結果": "図名の文字が合わない",
                "理由": f"Q2 の図名の文字「{said}」が{target['相手']}「{target['文字']}」と"
                        + ("一字一句" if target["一字一句"] else "整形しても") +
                        "合わない（after.json ① の形の検査が通らない・役目を受け取らない）"}
    if role not in Q2_CHOICES or role == "不明":
        return {**out, "段": "不明", "結果": "決められない", "理由": f"Q2 の答えが「{role}」（判断する役も決められない）"}
    seq = number_neighbors(row, known, str(role))
    out["図番の並び"] = seq
    if seq["矛盾"]:
        return {**out, "段": "確かめ", "結果": "図番の並びと食い違う",
                "理由": f"Q2 の答え {role} は、図番の並び（{seq['前']['図番']} と {seq['後']['図番']} が {seq['前']['役目']}）と食い違う"}
    same = decided_by_stem.get(stem(name)) if name else None
    if same and role not in same:
        return {**out, "段": "確かめ", "結果": "同じ図名の並びと食い違う",
                "理由": f"Q2 の答え {role} は、同じ図名の並び（{stem(name)}）の役目 {same[0]} と食い違う"}
    return {**out, "段": None, "結果": "通った", "理由": "通った"}


def ai_question_ledger(records: list[dict[str, Any]], questions: list[dict[str, Any]],
                       asked: Iterable[str] = ()) -> list[dict[str, Any]]:
    """AI に聞いた問いの番号ごとの開閉と依存（after.json ⑤⑥・D16・D19・監査 T-V2-S0c-A 7）。記録の出どころ「AI:Q番号」と問いの
    番号から組む: 記録（その答えで書いた記録の番号）・頼った値（その記録が頼った値＝答えが変われば流し直す元）・閉じ方
    （答えを使った／確かめが通らず読み直しか人へ回した／答えが得られない）・引き継いだ問い。答えを受けて記録した問いは閉じる。
    記録の無い AI の問いは開いたまま数える（答えを記録せずに捨てていない事の確かめ）"""
    by: dict[str, dict[str, Any]] = {}
    for rec in records:
        source = str(rec.get("出どころ") or "")
        number = rec.get("問いの番号")
        if not source.startswith("AI:") or not number or not str(number).startswith("Q"):
            continue
        entry = by.setdefault(str(number), {"番号": str(number), "型": str(number).split("-", 1)[0], "記録": [], "頼った値": [],
                                            "確かめ": [], "状態": "開いている", "閉じ方": None, "引き継いだ問い": []})
        entry["記録"].append(rec["番号"])
        entry["確かめ"].append(rec.get("確かめ"))
        for dep in rec.get("頼った値") or []:
            if dep not in entry["頼った値"]:
                entry["頼った値"].append(dep)
    for number in asked:
        by.setdefault(str(number), {"番号": str(number), "型": str(number).split("-", 1)[0], "記録": [], "頼った値": [],
                                    "確かめ": [], "状態": "開いている", "閉じ方": None, "引き継いだ問い": []})
    for number, entry in by.items():
        if number.startswith("Q11-") and f"Q2-{number[4:]}" in by:
            by[f"Q2-{number[4:]}"]["引き継いだ問い"].append(number)
            entry["元の問い"] = f"Q2-{number[4:]}"
        entry["引き継いだ問い"] += [q["番号"] for q in questions if q.get("前の問い") == number]
    for entry in by.values():
        checks = entry.pop("確かめ")
        if not entry["記録"]:
            entry["閉じ方"] = "答えの記録が無い（開いたまま）"
            continue
        entry["状態"] = "閉じた"
        if entry["引き継いだ問い"] and "通った" not in checks:
            entry["閉じ方"] = "確かめが通らない（読み直しか人に聞く問いへ引き継いだ）"
        elif "通った" in checks or "未" in checks:
            entry["閉じ方"] = "答えを記録して使った（確かめ " + "・".join(sorted({str(c) for c in checks})) + "）"
        else:
            entry["閉じ方"] = "答えを記録した（確かめが通らない・値は不明か仮のまま）"
    return list(by.values())


def _scale_sources_after_split(raw, old_page, new_page, replaced, rebuilt):
    """同じ原図の、同じ縮尺の表記・寸法線が一つの図に残った場合だけ旧回答を結ぶ。"""
    old_groups = {n: group for group in old_page.get("deferred_groups", ()) for n in group["図"] if n in replaced}
    if not old_groups:
        return
    pairs = s0.dimension_pairs(raw)
    notation = {i for i, word in enumerate(raw.words) if s0.scale_marks([word])}

    def evidence(page, eligible):
        owners = s0.page_owners(raw, page, s0.dimension_points(pairs))
        dimensions, held = s0.owned_dimensions(pairs, owners)
        groups = {}
        for number in eligible:
            if held[number]:
                continue
            words = frozenset(i for i in notation if owners["words"][i] == number)
            if any(owners["tied"]["words"][i] for i in words):
                continue
            rulers = frozenset((p["value"], tuple(p["text_bbox"]), tuple(p["line"])) for p in dimensions[number])
            if words or rulers:
                groups[number] = (words, rulers)
        return groups

    old = evidence(old_page, old_groups)
    new = evidence(new_page, (row["number"] for row in rebuilt if row.get("deferred")
                              and not row.get("所属の保留") and not (row.get("分け方") or {}).get("保留")))
    for row in rebuilt:
        key = new.get(row["number"])
        matches = [number for number, original in old.items() if key == original]
        if len(matches) == 1 and list(new.values()).count(key) == 1:
            number = matches[0]
            row["切り直す前の縮尺"] = {"図": number, "問い": old_groups[number]["組"],
                                   "表記の文字番号": sorted(key[0]), "寸法線の数": len(key[1])}


def recheck_drawn_regions(split, row, page, raw, db):
    """人が指した範囲から 0-4c〜0-7 を流し、図の受け渡しを組み直す。"""
    waiting = [item for item in split["figures"] if item.get("流し直し待ち")]
    if not waiting:
        return None
    excluded = [box for item in waiting for box in item.get("除く範囲_pt", [])]
    if excluded:
        def keep(x, y):
            return not any(a <= x <= c and b <= y <= d for a, b, c, d in excluded)

        indices = [i for i, line in enumerate(raw.segments)
                   if keep((line[0] + line[2]) / 2, (line[1] + line[3]) / 2)]
        def center(box):
            return keep((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)

        raw = replace(raw, segments=[raw.segments[i] for i in indices],
                      line_dashes={j: raw.line_dashes[i] for j, i in enumerate(indices) if i in raw.line_dashes},
                      fragment_patterns=None,
                      words=[w for w in raw.words if center(w["bbox"])],
                      fills=[f for f in raw.fills if center(f[0])],
                      masks=[f for f in raw.masks if center(f[0])],
                      curves=[c for c in raw.curves if keep((c[0][0] + c[3][0]) / 2, (c[0][1] + c[3][1]) / 2)])
    specs = [{"bbox": tuple(item["bbox_pt"]), "kind": "plan", "title": item.get("図名") or row.get("図名"),
              "how": "人が範囲を指した"} for item in waiting]
    base = f'{waiting[0]["number"]}-redo'
    checked = s0.page_figures(raw, specs, s0.paper_name(*(v * s0.PT_MM for v in raw.size)), base, no_scale_db=db)
    groups = s0.defer_groups(checked["figures"], base, f'p{row["page"]}')
    names = {item["s0"] for item in waiting if item.get("s0")}
    names.update(item["s0"] for item in split["figures"]
                 if item.get("s0") and item.get("外した理由") == "人が指した境目の図に置き換えた")
    rebuilt = []
    questions = {q["番号"]: q for q in split["questions"]}
    for got in checked["figures"]:
        item = waiting[got["index"] - 1]
        decision = got["decision"]
        check = got.get("check") or {}
        scale = decision["mm_per_pt"] if decision["state"] == "確定" else None
        deferred = got.get("deferred")
        value = {"number": got["number"], "bbox_pt": got["bbox_pt"], "title": got["title"], "kind": got["kind"],
                 "state": decision["state"], "mm_per_pt": scale, "check": check,
                 "scale_on_page": round(scale / s0.PT_MM) if scale else None,
                 "role": item.get("役目"), "no_scale": got["no_scale"], "deferred": deferred, "pairs": got["pairs"],
                 "own_notes": got["own_notes"], "notes_from": got["notes_from"], "所属の保留": got["所属の保留"],
                 "分け方": {"道": "人", "結果": "成功", "分けられた": True, "保留": got["分け方の保留"]},
                 "数量に使う": not (got["no_scale"] or {}).get("縮尺不要"),
                 "data": s0.to_actual(raw, tuple(got["bbox_pt"]), scale or s0.PT_MM,
                                      owners=checked["owners"], owner=got["number"])}
        if not scale:
            value["data_unit"] = "紙の上の mm"
        item.update({"s0": value["number"], "役目の状態": item.get("役目の状態") or row["役目の状態"], "縮尺": value["scale_on_page"],
                     "縮尺の状態": decision["state"], "縮尺の出どころ": decision["reason"],
                     "縮尺不要の確かめ": "再検算した"})
        for suffix, state, reason in (("scale", decision["state"], decision["reason"]),
                                      ("actual", "確定" if scale and not check.get("held") else "仮", "所属と寸法線を再検算")):
            split["records"].append(record(f'{value["number"]}-{suffix}', "指した図の再検算", check if suffix == "actual" else decision,
                                           state, "線+文字", ["D16", "D19", "D25"], reason, f'p{row["page"]}',
                                           depends=[f'{item["number"]}-split'], bbox_pt=value["bbox_pt"], mm_per_pt=scale))
        rec = no_scale_recheck(item, value, row, item["number"], item["図名"] or "指した図", f'p{row["page"]}')
        if rec:
            split["records"].append(rec)
        restored = foundation_scale_input(value, item)
        if (scale or restored.get("deferred")) and not got["分け方の保留"] and not got["所属の保留"]:
            item.update({"読む": True, "流し直し待ち": None})
        elif got["分け方の保留"] or got["所属の保留"]:
            question = questions[item["流し直し待ち"]["問いの番号"]]
            reason = got["分け方の保留"] or "寸法の数字と線の両端が、指した同じ図に収まるか確かめてください"
            problem = question.get("受けなかった答え") or {}
            question.update({"状態": "直す待ち", "受けなかった答え": {
                "理由": reason, "所属の保留": (problem.get("所属の保留") or 0) + got["所属の保留"],
            }})
            question.setdefault("図", []).append(value["number"])
            item["答え待ち"] = question["番号"]
        rebuilt.append(restored)
    if not rebuilt:
        return None
    split["流し直し待ち"] = [item["流し直し待ち"] for item in waiting if item.get("流し直し待ち")]
    updated = {**page, "figures": [f for f in page.get("figures", []) if f["number"] not in names] + rebuilt,
               "deferred_groups": [*page.get("deferred_groups", []), *groups]}
    if not excluded:
        _scale_sources_after_split(raw, page, updated, names, rebuilt)
    return updated


def _submitted_floors(answer):
    chosen = answer["選んだ"] if answer.get("選んだ") and not needs(answer["選んだ"]) else answer.get("文字")
    return [norm(floor) for floor in re.split(r"[・,、]", chosen or "") if floor]


def _apply_floor_answers(floor_questions, pages, questions, records, db, name, answers, who, sizes, ledger):
    floor_view = {"questions": questions, "records": records, "pages": pages}
    for q in floor_questions:
        def take_floor(ans: dict[str, Any], q=q) -> dict[str, Any]:
            floors = _submitted_floors(ans)
            author = answer_author(answers[q["番号"]], who)
            answer_floor(floor_view, q["番号"], floors, who=author, db=db)
            return {"階": floors, "読むに戻した図": [i["number"] for row in pages for i in row.get("図") or []
                                                if i.get("number") in (q.get("図") or []) and i.get("読む")]}

        if take_answer(q, answers, who, sizes, ledger, take_floor):
            records.append(answer_record(q, f"{name}#p{q['頁']}", who, ledger["受けた"][q["番号"]]["影響"]))

def recalculate_floors(result, numbers, answers, sizes, name, tag, reviewer):
    """確かめられた階から、階の記録・審査・門の依存だけを計算する。"""
    from .question_flow import _direct_dependents

    pages, records, questions = (result[key] for key in ("pages", "records", "questions"))
    ledger, summary = result["answers"], result["summary"]
    selected = []
    for q in questions:
        number = q["番号"]
        if number not in numbers:
            continue
        try:
            floors = _submitted_floors(check_answer(q, answers[number]))
            if not floors or any(floor_rank(floor) is None for floor in floors):
                raise ValueError("階を基礎・B1階・1階・R階・PH階の形で入力してください")
        except ValueError as error:
            q["受けなかった答え"] = {"答え": answers[number], "理由": str(error)}
            old_answer = result.get("人の答え", {}).get(number)
            if old_answer is not None:
                answers[number] = old_answer
            continue
        q.pop("受けなかった答え", None)
        selected.append(q)
    numbers = {q["番号"] for q in selected}
    if not numbers:
        return result
    book = {r["番号"]: r for r in records}
    roots = [r["番号"] for r in records if r.get("問いの番号") in numbers]
    affected = set(roots)
    for root in roots:
        affected.update(_direct_dependents(root, book))
    # 1-7 と 1-門の集計は階を読むため、部分を受け直す。
    review_prefix = f"S1-{tag}-review-"
    gate_number = f"S1-{tag}-gate"
    affected.update(r["番号"] for r in records if r["番号"].startswith(review_prefix))
    affected.add(gate_number)
    remove_questions = {r.get("問いの番号") for r in records if r["番号"] in affected and
                        (r["番号"].startswith(review_prefix) or r["番号"] == gate_number)}
    remove_questions.update(p.get("問いの番号") for p in result.get("review_ai", ()))
    old_gate = book.get(gate_number)
    records[:] = [r for r in records if not r["番号"].startswith(review_prefix) and
                  not any(r["番号"] == f"{q['番号']}-answer" for q in selected)]
    questions[:] = [q for q in questions if q["番号"] not in remove_questions]
    ledger["受けない"] = [row for row in ledger["受けない"] if row["番号"] not in numbers | remove_questions]
    for q in selected:
        if q["状態"] == "閉じた":
            q.update({"状態": "開いている", "答え": None})
    _apply_floor_answers(selected, pages, questions, records, result["synonyms"], name,
                         answers, "人", sizes, ledger)
    facts, review_ai, error, calls = _page_review(
        pages, records, questions, name, tag, reviewer, sizes, answers, "人", ledger,
        summary["figures"], EXIT_MIN_RATIO, EXIT_MAX_OPEN,
    )
    for q in questions:
        attach_contract(q, sizes)
    review = {"呼んだ": True, "プログラムの事実": len(facts), "AI の指摘": len(review_ai),
              "数で通った": sum(p["確かめ"] == "通った" for p in review_ai),
              "数え直して違う": sum(p["確かめ"] == "通らない" for p in review_ai),
              "人へ": sum(p["確かめ"] == "未" for p in review_ai), "答えられない": error}
    left = (summary["figures"] or {}).get("1-3b 数量に使う役目に残った", 0)
    gate = exit_gate(pages, questions=questions, records=records, no_scale_left=left, review=review)
    stop = gates.management_question(f"Q-S1-{tag}-gate", STAGE, f"{name} の S1", gate)
    if stop:
        stop["位置を指す図"] = None
        questions.append(stop)
    if old_gate:
        old_gate.update({"値": {k: v for k, v in gate.items() if k != "理由"}, "理由": gate["理由"],
                         "状態": {gates.GO: "確定", gates.PROVISIONAL: "仮"}.get(gate["門"], "不明"),
                         "確かめ": "通らない" if stop else "通った", "問いの番号": stop["番号"] if stop else None})
        old_gate["頼った値"] = _gate_sources(tag, pages, questions, records)
    plan_rows = [row for row in pages if row["役目"] in PLAN_ROLES]
    ai_questions = ai_question_ledger(records, questions,
                                     [r["Q2 の番号"] for r in pages if r.get("Q2 の番号")] + [f"Q12-S1-{tag}"])
    summary.update({"plans_with_floor": sum(bool(row["階"]) for row in plan_rows),
                    "plan_figures_with_floor": sum(bool(item["階"]) for row in plan_rows for item in row.get("図", ())
                                                   if item.get("役目") in PLAN_ROLES),
                    "ai_calls": summary["ai_calls"] + calls,
                    "ai_questions": {"全部": len(ai_questions), "開いている": sum(q["状態"] != "閉じた" for q in ai_questions)},
                    "questions": len(questions), "review_findings": len(facts), "review_ai_points": len(review_ai),
                    "review_ai_error": error, "answers": {"受けた": len(ledger["受けた"]), "受けない": ledger["受けない"]},
                    "gate": {key: gate[key] for key in summary["gate"]}})
    result.update({"gate": gate, "review": facts, "review_ai": review_ai, "ai_questions": ai_questions})
    return result


def _page_review(pages, records, questions, name, tag, reviewer, sizes, answers, who, ledger,
                 figure_counts, exit_min_ratio, exit_max_open):
    # 1-7: 審査（1-門 の数も見せる）。審査役には表の数字とプログラムの検算（facts）だけを見せ、図名・図番は見せない
    calls = 0
    facts = review_facts(pages)
    for index, fact in enumerate(facts, 1):
        q = question(f"Q-S1-{tag}-review-f{index}", "審査", f"{name} の{fact['行']}",
                     f"{fact['何']}: {fact['行']}（{fact['数字']}）。{fact['理由']}。図面が抜けていないか確かめてください",
                     "プログラムが頁の役目の表を数えた（D6）", stops=f"{fact['止める範囲']}（ほかは進める）")
        fact["問いの番号"] = q["番号"]
        questions.append(q)
        records.append(record(f"S1-{tag}-review-f{index}", f"{name} の{fact['何']}（{fact['行']}）", fact["数字"], "確定",
                              "文字", ["D6", "D38"], fact["理由"], f"{name}（全体）", check="通らない", question=q["番号"]))
    shown_gate = exit_gate(pages, min_ratio=exit_min_ratio, max_open=exit_max_open, questions=questions, records=records,
                           no_scale_left=figure_counts["1-3b 数量に使う役目に残った"] if figure_counts is not None else 0)
    review_ai: list[dict[str, Any]] = []
    review_error = None
    if reviewer is not None:
        table = [{k: row[k] for k in ("page", "役目", "役目の状態", "階", "使う", "版の保留")} for row in pages]
        review_number = f"Q12-S1-{tag}"
        answer, attempts = gates.review_attempts(reviewer, {
            "型": "Q12", "番号": review_number, "役": "審査役", "問い": Q12_PROMPT, "表": table,
            "検算": [{k: f[k] for k in ("何", "行", "数字", "理由")} for f in facts],
            "門の数": {k: shown_gate[k] for k in ("条件", "決まった", "全部", "割合", "仮", "人に聞く", "手拾い")}})
        calls += len(attempts)
        review_error = (answer or {}).get("失敗")
        findings = getattr(answer, "findings", None)
        if findings is None:
            from .question_receipt import review_findings

            findings = review_findings("S1", answer, facts)
        for finding in findings:
            point, verdict = finding["指摘"], finding["確かめ"]
            fact = check_review_point(point, facts)[1] if verdict == "通った" else None
            item = {**point, "確かめ": verdict, "当たった検算": fact["問いの番号"] if fact else None}
            review_ai.append(item)
            if verdict == "未":
                q = question(f"Q-S1-{tag}-review-{len(review_ai)}", "審査", f"{name} の頁の役目",
                             f"審査役の指摘（数で確かめられない）: {point.get('行')}・{point.get('数字')}・"
                             f"{point.get('合わない相手')}・{point.get('理由')}。図面を確かめてください",
                             "プログラムの数の確かめに当たらない指摘は捨てずに人へ（1-7 の ②）", stops="なし")
                item["問いの番号"] = q["番号"]
                questions.append(q)
        if review_error:
            # 審査役が答えなかった（AI の失敗・止めた）。審査が無かった事を捨てずに記録に残す（D16）
            q = gates.review_failure_question(review_number, STAGE, "1-7", f"{name} の頁の役目", review_error)
            questions.append(q)
            records.append(record(f"S1-{tag}-review-ai", f"{name} の審査役（Q12）", None, "不明", "AI:Q12", ["D38", "D16"],
                                  f"審査役の答えが得られない（{review_error}）", f"{name}（全体）", check="通らない",
                                  question=q["番号"], ai_answer=answer))
        else:
            # 審査役の答えと、指摘ごとのプログラムの確かめを結ぶ（監査 T-V2-S1-A 11）
            unchecked = sum(1 for p in review_ai if p["確かめ"] == "未")
            records.append(record(f"S1-{tag}-review-ai", f"{name} の審査役（Q12）の指摘",
                                  [{k: p.get(k) for k in ("行", "数字", "合わない相手", "確かめ", "当たった検算", "問いの番号")}
                                   for p in review_ai], "仮", "AI:Q12", ["D38", "D6", "D16"],
                                  f"指摘 {len(review_ai)}（数で通った {sum(1 for p in review_ai if p['確かめ'] == '通った')}・"
                                  f"数え直して違う {sum(1 for p in review_ai if p['確かめ'] == '通らない')}・人へ {unchecked}）",
                                  f"{name}（全体）", check="未" if unchecked else "通った", question=review_number,
                                  ai_answer=answer,
                                  depends=[f"S1-{tag}-review-f{i}" for i in range(1, len(facts) + 1)]))
        records[-1]["AI の試行"] = attempts
    # 1-7 の人の答え（I6）: このままでよい＝理由つきで検算の記録を通ったにする／直す＝どこを直すかを残し、直すまで開いたまま
    # （「直す待ち」・門は開いた問いに数える・管理宛て）
    for q in [x for x in questions if x["種類"] == "審査" and x["状態"] == "開いている"]:
        def take_review(ans: dict[str, Any], q=q) -> dict[str, Any]:
            changed = []
            for rec in records:
                if rec.get("問いの番号") == q["番号"] and not str(rec.get("番号", "")).endswith("-answer"):
                    rec["確かめ"] = "通った" if ans["選んだ"] == "このままでよい" else "通らない"
                    rec["人の確かめ"] = {"答え": ans["選んだ"], "理由": ans["理由"], "答えた人": who}
                    changed.append(rec["番号"])
            for point in review_ai:
                if point.get("問いの番号") == q["番号"]:
                    point["人の確かめ"] = {"答え": ans["選んだ"], "理由": ans["理由"]}
            return {"記録": changed, "直す所": ans["理由"] if ans["選んだ"] == "直す" else None}

        if take_answer(q, answers, who, sizes, ledger, take_review):
            if q["人の答え"]["選んだ"] == "直す":
                q["状態"] = "直す待ち"
            records.append(answer_record(q, f"{name}（全体）", who, ledger["受けた"][q["番号"]]["影響"]))
    return facts, review_ai, review_error, calls


def run_pages(name: str, sha: str, words_by_page: dict[int, list[dict[str, Any]]], sizes: dict[int, tuple[float, float]],
              judge: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
              reviewer: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
              synonyms: list[dict[str, Any]] | None = None, skip_pages: Iterable[int] = (),
              s0_numbers: dict[int, str] | None = None, exit_min_ratio: float = EXIT_MIN_RATIO,
              exit_max_open: int = EXIT_MAX_OPEN, s0_truth: dict[str, Any] | None = None,
              answers: dict[str, Any] | None = None, who: str = "人",
              raw_pages: dict[int, s0.PageRaw] | None = None) -> dict[str, Any]:
    """1 ファイルの S1。answers は人の答え {問いの番号: {選んだ, 文字, 指した, 理由}}（D59）。答えは問いが止めていた
    所に入り、下流を計算し直す（確かめの通らない答えは何も変えず summary の answers に理由つき）。words_by_page は取込と同じ形の語（頁に対する割合）・sizes は頁の大きさ（pt）。
    skip_pages は S0 で読まない頁（画像だけなど）。s0_truth（S0 の唯一の正）を渡すと 1-3 図の分け方も行う。
    戻り値 {pages, questions, records, review, review_ai, synonyms, summary}"""
    db = synonyms if synonyms is not None else load_synonyms()
    s0_numbers = s0_numbers or {}
    answers = dict(answers or {})
    ledger: dict[str, Any] = {"受けた": {}, "受けない": []}
    tag = sha[:12]
    questions: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    skip = set(skip_pages)
    page_numbers = sorted(p for p in words_by_page if p not in skip)
    # 1-1: 図面リストの頁を先に見つけて、図番 → 図名の表にする
    titles = {p: read_title_block(words_by_page[p], sizes[p], synonyms=db) for p in page_numbers}
    list_rows = {p: drawing_list_rows(words_by_page[p], sizes[p]) for p in page_numbers
                 if re.search(r"図面(リスト|目録|一覧)", norm(titles[p]["図名"]))}
    drawing_list, list_conflicts = merge_drawing_lists(list_rows)
    if drawing_list:
        for p in page_numbers:
            if titles[p]["図名の出どころ"] != "表題欄":
                again = read_title_block(words_by_page[p], sizes[p], drawing_list=drawing_list, synonyms=db)
                if again["図名の出どころ"] == "図面リスト":
                    titles[p] = again
    # 図面リストの図名が食い違う図番の頁（表題欄に図名が無い頁だけ）は、どちらも採らずに人に聞く（I3・根拠は頁ごとの図名）
    name_question: dict[int, str] = {}
    for p in page_numbers:
        number = norm(titles[p]["図番"]).upper() if titles[p]["図番"] else None
        if titles[p]["図名の出どころ"] == "表題欄" or not number or number not in list_conflicts:
            continue
        names = list_conflicts[number]
        q = question(f"Q-S1-{tag}-p{p}-name", "図名", f"{name}#p{p}（図番 {titles[p]['図番']}）",
                     f"{name}#p{p}（図番 {titles[p]['図番']}）の図名が、図面リストで食い違います。どれが正しいですか",
                     "図面リストの同じ図番に別の図名がある（"
                     + "・".join(f"「{n}」は頁 {pp}" for n, pp in names.items()) + "）。どちらも採らない（監査 T-V2-S1-A 1）",
                     candidates=list(names) + ["どれでもない（図名を打ち込む）"], stops="この頁の役目", form="I3")
        q.update({"根拠": {"図番": number, "図名ごとの頁": names}, "頁": p})
        questions.append(q)

        def take_name(ans: dict[str, Any], p=p) -> dict[str, Any]:
            chosen = ans["選んだ"] if ans.get("選んだ") and not needs(ans["選んだ"]) else ans.get("文字")
            titles[p] = {**titles[p], "図名": chosen, "図名の出どころ": "人の答え", "図名の原文": chosen}
            return {"図名": chosen}

        if take_answer(q, answers, who, sizes, ledger, take_name):
            records.append(answer_record(q, f"{name}#p{p}", who, ledger["受けた"][q["番号"]]["影響"]))
            continue
        name_question[p] = q["番号"]
        records.append(record(f"S1-{tag}-p{p}-name", f"{name}#p{p} の図名（図面リスト）", {"図番": number, "候補": list(names)},
                              "不明", "リスト", ["D24"], q["理由"], f"{name}#p{p}", check="通らない", question=q["番号"]))
    pages: list[dict[str, Any]] = []
    for p in page_numbers:
        title = titles[p]
        label = f"{name}#p{p}"
        base = f"S1-{tag}-p{p}"
        depends = [s0_numbers[p]] if p in s0_numbers else []
        row = {"page": p, **{k: title[k] for k in ("図名", "図名の出どころ", "図番", "日付", "版", "縮尺の表記")},
               "図名の原文": title.get("図名の原文"),
               "役目": None, "役目の状態": "不明", "役目の出どころ": None, "役目の理由": None, "中身の確かめ": None,
               "階": [], "支える柱": [], "Q2": None, "使う": True}
        source = {"表題欄": "文字", "図面リスト": "リスト", "人の答え": "人"}.get(title["図名の出どころ"], "文字")
        records.append(record(f"{base}-title", f"{label} の表題", {k: title[k] for k in ("図名", "図番", "日付", "版", "縮尺の表記")},
                              "確定" if title["図名の出どころ"] in ("表題欄", "図面リスト", "人の答え")
                              else ("仮" if title["図名"] else "不明"),
                              source, ["D24"],
                              f"図名は{title['図名の出どころ']}から" if title["図名"] else "表題欄にも頁の中にも図名が見つからない",
                              label, check="通った" if title["図名"] else "通らない", depends=depends,
                              bbox_pt=title.get("表題欄の範囲")))
        hit = lookup_role(title["図名"], db)
        area = title.get("表題欄の範囲")
        skip_area = ([area[0] / sizes[p][0], area[1] / sizes[p][1], area[2] / sizes[p][0], area[3] / sizes[p][1]]
                     if area else None)
        shadow = shadowed_role(title["図名"], db) if hit else None
        shadow_check = content_check(shadow["役目"], words_by_page[p], skip_area) if shadow else None
        if p in name_question:
            row["役目の理由"] = "図面リストの図名が食い違う（答え待ち）"
            row["図名の問い"] = name_question[p]
        elif hit and shadow_check and shadow_check["通った"] is not False:
            # 短い外す語と長い読む語が両方合い、中身で長い方を打ち消せない（その形・未確認）時は、外さずに食い違いとして
            # 1-6 へ（監査 T-V2-S0c-A 1・D24。確かめられない衝突を外す側に倒さない）
            row["中身の確かめ"] = {**shadow_check, "通った": False}
            seen = "中身もその形" if shadow_check["通った"] is True else "中身で打ち消せない（未確認）"
            row["役目の理由"] = (f"辞書では「{hit['言い回し']}」（含む）で{NOT_READ}だが、より長い言い回し「{shadow['言い回し']}」で"
                              f"{shadow['役目']}にも合い、{seen}（{shadow_check['理由']}）。食い違うので 1-6 へ")
        elif hit:
            check = content_check(hit["役目"], words_by_page[p], skip_area)
            row["中身の確かめ"] = check
            if check["通った"] is False:
                row["役目の理由"] = f"辞書では {hit['役目']} だが中身の形と食い違う（{check['理由']}）"
            else:
                # 確定は、辞書の確定の行・表題欄などの図名・中身の形で確かめられた（通った）の 3 つがそろう時だけ。中身が
                # 未確認なら仮（監査 T-V2-S0c-A 1・D24「引けた役目は図の中身でも確かめる」）
                state = ("確定" if hit["状態"] == "確定" and title["図名の出どころ"] in ("表題欄", "図面リスト", "人の答え")
                         and check["通った"] is True else "仮")
                row.update({"役目": hit["役目"], "役目の状態": state, "役目の出どころ": "辞書",
                            "役目の理由": f"「{hit['言い回し']}」（{hit['照らし方']}・{hit['状態']}の行）で引けた"
                                         + ("" if check["通った"] is True else f"。中身では確かめられない（{check['理由']}）ので仮")
                                         + (f"（「{shadow['言い回し']}」で{shadow['役目']}にも合うが、中身はその形でない:"
                                            f" {shadow_check['理由']}）" if shadow else "")})
        pages.append(row)
    # 1-5: 版（D27）。Q2 より先に選ぶ（古い版・答え待ちの版の頁に判断する役を呼ばない・監査 T-V2-S1-A 7）
    versions = choose_versions(pages)
    version_questions: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for item in versions["聞く"]:
        q = question(f"Q-S1-{tag}-ver-{norm(item['図番'])}", "版", f"図番 {item['図番']}",
                     f"図番 {item['図番']} の図面が {len(item['頁'])} 枚あります（頁 {item['頁']}）。どれが最新ですか",
                     f"{item['理由']}（D27）", candidates=item["頁"], stops="この図番の頁（答えが来るまで読まない）")
        q["頁"] = list(item["頁"])

        def take_version(ans: dict[str, Any], item=item) -> dict[str, Any]:
            if not ans.get("選んだ"):
                raise ValueError("最新の頁を候補から選ぶ（文字では受けない）")
            chosen = int(ans["選んだ"])
            versions["使う"].add(chosen)
            versions["保留"].difference_update(item["頁"])
            versions["外した"].extend({"page": p, "図番": item["図番"], "理由": f"古い版（人の答え: 頁 {chosen} が最新）",
                                      "採った頁": chosen, "道": "人の答え"} for p in item["頁"] if p != chosen)
            item["答え"] = chosen
            return {"使う頁": chosen, "外した頁": [p for p in item["頁"] if p != chosen]}

        take_answer(q, answers, who, sizes, ledger, take_version)
        version_questions.append((item, q))
    for row in pages:
        row["使う"] = row["page"] in versions["使う"]
        row["版の保留"] = row["page"] in versions["保留"]
    for dropped in versions["外した"]:
        records.append(record(f"S1-{tag}-p{dropped['page']}-version", f"{name}#p{dropped['page']} の版", "古い版（読まない）",
                              "確定", "文字", ["D27"], dropped["理由"], f"{name}#p{dropped['page']}", check="通った",
                              depends=[f"S1-{tag}-p{dropped['page']}-title", f"S1-{tag}-p{dropped['採った頁']}-title"]))
    version_question: dict[int, str] = {}
    for item, q in version_questions:
        questions.append(q)
        if item.get("答え") is not None:
            records.append(answer_record(q, f"{name}（図番 {item['図番']}）", who, ledger["受けた"][q["番号"]]["影響"]))
            records.append(record(f"S1-{tag}-p{item['答え']}-version", f"{name}#p{item['答え']} の版", "最新の版（読む）",
                                  "確定", "人", ["D27", "D59"], f"人の答え（問い {q['番号']}）", f"{name}#p{item['答え']}",
                                  check="未", question=q["番号"], depends=[f"S1-{tag}-p{p}-title" for p in item["頁"]]))
            continue
        for page in item["頁"]:
            version_question[page] = q["番号"]
            records.append(record(f"S1-{tag}-p{page}-version", f"{name}#p{page} の版", None, "不明", "文字", ["D27"],
                                  f"同じ図番の頁があり、どれが最新か決まらない（{item['理由']}）。答えが来るまで読まない",
                                  f"{name}#p{page}", check="通らない", question=q["番号"],
                                  depends=[f"S1-{tag}-p{p}-title" for p in item["頁"]]))
    # 1-6 の人の答え（I3）: 役目を選んだ頁は人の答えで確定（図名があれば辞書の確定の行にする・D41）。どれでもない＝図名を
    # 打ち込んだ頁は、その図名を辞書で引き直す（引けなければ役目の問いをもう一度・番号は -role2）
    for row in pages:
        number = f"Q-S1-{tag}-p{row['page']}-role"
        pending_list = row["役目"] == "柱・梁・基礎リスト" and row["役目の状態"] == "仮"
        if ((row["役目"] is not None and not pending_list) or not row["使う"]
                or row.get("図名の問い") or number not in answers):
            continue
        label = f"{name}#p{row['page']}"
        q = question(number, "頁の役目", label, f"{label}" + (f"（図名「{row['図名']}」）" if row["図名"] else "") + " はどの図ですか",
                     "人の答え（前の流しの問い）", candidates=[*Q2_CHOICES[:-1], ROLE_NONE], stops="この頁", form="I3")
        q["頁"] = row["page"]

        def take_role(ans: dict[str, Any], row=row) -> dict[str, Any]:
            author = answer_author(answers[number], who)
            if ans.get("選んだ") and not needs(ans["選んだ"]):
                role = ans["選んだ"]
                row.update({"役目": role, "役目の状態": "確定", "役目の出どころ": "人の答え",
                            "役目の理由": f"人が選んだ（問い {number}）", "役目の確認者": author})
                if row["図名"]:
                    if any(r["種類"] == "図名" and norm(r["言い回し"]) == stem(row["図名"]) for r in db):
                        confirm_synonym(db, row["図名"], role, author)
                    else:
                        db.append({"言い回し": stem(row["図名"]), "照らし方": "一致", "役目": role, "種類": "図名", "状態": "確定",
                                   "出どころの案件": name, "確かめた人": author, "日付": date.today().isoformat()})
                return {"役目": role, "辞書の確定の行": stem(row["図名"]) if row["図名"] else None}
            typed = ans["文字"]
            row.update({"図名": typed, "図名の出どころ": "人の答え", "図名の原文": typed})
            hit = lookup_role(typed, db)
            if hit:
                row.update({"役目": hit["役目"], "役目の状態": "確定" if hit["状態"] == "確定" else "仮",
                            "役目の出どころ": "辞書", "役目の理由": f"人が打ち込んだ図名「{typed}」を「{hit['言い回し']}」で引けた"})
            else:
                row["役目の理由"] = f"人が打ち込んだ図名「{typed}」は辞書に無い（役目をもう一度聞く）"
                row["役目の答え"] = number
            return {"図名": typed, "役目": row["役目"]}

        if take_answer(q, answers, who, sizes, ledger, take_role):
            row["役目の答え"] = q["番号"]
            questions.append(q)
            records.append(answer_record(q, label, who, ledger["受けた"][number]["影響"]))
    # 1-6: 辞書に無い・食い違う頁は Q2（判断する役）。答えは図番の並びと照らす。読む頁だけ（古い版・版の答え待ちは呼ばない）
    ai_calls = 0
    q2_pages = [row for row in pages if row["役目"] is None and row["使う"] and not row.get("図名の問い")]
    decided_by_stem: dict[str, list[str]] = {}
    for row in pages:
        if row["役目"]:
            decided_by_stem.setdefault(stem(row["図名"]), []).append(row["役目"])
    known = [row for row in pages if row["役目"]]     # 図番の並びは辞書で決まった頁だけと照らす（Q2 の順番で結果が変わらない）
    for row in q2_pages:
        if judge is None:
            row["Q2"] = "呼んでいない"
            continue
        q2_number = f"Q2-S1-{tag}-p{row['page']}"
        request = {"型": "Q2", "番号": q2_number, "役": "判断する役", "問い": Q2_PROMPT, "選択肢": list(Q2_CHOICES),
                   "頁": row["page"], "図名": row["図名"], "照らす文字": literal_target(row),
                   "表題欄の範囲": titles[row["page"]]["表題欄の範囲"], "見せる物": "表題欄の切り出しと頁全体の縮小図"}
        # 答えの後（after.json・D54・監査 T-V2-S1-A 9）: ① の図名の文字が合わない答えは ② 同じ問いを 1 回だけ投げ直す。
        # ③ の確かめ（図番の並び・同じ図名の並び）が通らない答えは ⑦ 読み直し（Q11・切り出しを広げる・前の答えは見せない）を
        # 1 回。それでも通らなければ Q2 の「通らない時」＝人に聞く。試行は頁の「Q2 の試行」と台帳に問いの番号つきで残す
        tries: list[dict[str, Any]] = []
        answer = _ask_judge(judge, request)
        ai_calls += 1
        verdict = _q2_verdict(row, answer, known, decided_by_stem)
        tries.append({"型": "Q2", "番号": q2_number, "試行": 1, "答え": answer, "結果": verdict["結果"]})
        # 形の問い直しは同じ問いに通算 1 回（監査 T-V2-S0c-A 6）。口が台帳の中で ① ② を済ませる時（checks_shape）は呼ばない
        if verdict["段"] == "形" and not getattr(judge, "checks_shape", False):
            answer = _ask_judge(judge, {**request, "試行": 2})
            ai_calls += 1
            verdict = _q2_verdict(row, answer, known, decided_by_stem)
            tries.append({"型": "Q2", "番号": q2_number, "試行": 2, "答え": answer, "結果": verdict["結果"]})
        verify = getattr(judge, "verify", None)
        if verify and verdict["段"] != "形":
            verify(request, answer, "通った" if verdict["段"] is None else "通らない", verdict["理由"])
        q11_number = None
        if verdict["段"] == "確かめ":
            q11_number = f"Q11-S1-{tag}-p{row['page']}"
            retry_request = {**request, "型": "Q11", "元の型": "Q2", "番号": q11_number, "読み直し": True,
                             "見せる物": "表題欄の切り出しを広げた物と頁全体の縮小図（前の答えは見せない）"}
            reread = _ask_judge(judge, retry_request)
            ai_calls += 1
            again = _q2_verdict(row, reread, known, decided_by_stem)
            tries.append({"型": "Q11", "番号": q11_number, "試行": 1, "答え": reread, "結果": again["結果"]})
            passed = again["段"] is None
            if verify and again["段"] != "形":
                checked = verify(retry_request, reread, "通った" if passed else "通らない", again["理由"])
                if passed and checked != "通った":
                    passed = False
                    again["理由"] = "候補が元の答えと食い違うため人が照合する"
            if passed:
                answer, verdict = reread, {**again, "理由": f"読み直し（Q11）で通った（1 回目: {verdict['理由']}）"}
            else:
                verdict = {**verdict, "理由": f"{verdict['理由']}・読み直し（Q11）でも通らない（{again['理由']}）"}
        row["Q2"] = answer
        row["Q2 の番号"] = q2_number
        row["Q2 の試行"] = tries
        role, said, match = verdict["役目"], verdict["図名の文字"], verdict["照合"]
        label_p, base_p = f"{name}#p{row['page']}", f"S1-{tag}-p{row['page']}"
        target = verdict.get("照らす文字")
        if match == "文字データ無し" and said:
            row.update({"図名": norm(said), "図名の出どころ": "AI:Q2", "図名の原文": said})
        # 原文と整形値を分けて残す（監査 T-V2-S0c-A 6）
        row["図名の照合"] = {"結果": match, "AI": said or None, "文字データ": target["文字"] if target else None}
        records.append(record(
            f"{base_p}-q2name", f"{label_p} の図名の文字（Q2）",
            {"AI": said or None, "文字データ": target["文字"] if target else None, "AI の整形": norm(said) or None,
             "文字データの整形": norm(target["文字"]) if target else None,
             "照らし方": ("一字一句（空白だけ除く）" if target["一字一句"] else "整形して（原文の文字データが無い）") if target else None},
            {"合う": "確定" if target and target["一字一句"] else "仮", "合わない": "不明"}.get(match, "仮" if said else "不明"),
            "AI:Q2", ["D54", "D14"],
            {"合う": ("判断する役の図名の文字が切り出しの文字データと一字一句合う" if target and target["一字一句"]
                      else f"判断する役の図名の文字が{(target or {}).get('相手')}と整形して合う（切り出しの原文が無いので仮）"),
             "合わない": "判断する役の図名の文字が切り出しの文字データと合わない（after.json ① の形の検査が通らない・"
                         f"② 問い直しの後・試行 {sum(1 for t in tries if t['型'] == 'Q2')}）"}.get(
                match, "照らす文字データが無い（判断する役が見えたとおりに書いた図名を仮に使う）" if said else "図名の文字が無い"),
            label_p, check={"合う": "通った", "合わない": "通らない"}.get(match, "未"), depends=[f"{base_p}-title"],
            question=q2_number, ai_answer=answer, bbox_pt=titles[row["page"]].get("表題欄の範囲")))
        if q11_number:
            passed = verdict["段"] is None
            records.append(record(
                f"{base_p}-q11", f"{label_p} の役目の読み直し（Q11）", (tries[-1]["答え"] or {}).get("役目"),
                "仮" if passed else "不明", "AI:Q11", ["D54", "D14"],
                ("読み直しの答えが確かめを通った（役目は仮・人が確かめたら確定）" if passed
                 else "読み直しの答えも確かめを通らない（Q2 の通らない時の道＝人に聞く）") + f"。{verdict['理由']}",
                label_p, check="通った" if passed else "通らない", depends=[f"{base_p}-q2name", f"{base_p}-title"],
                question=q11_number, ai_answer=tries[-1]["答え"], bbox_pt=titles[row["page"]].get("表題欄の範囲")))
        if verdict["段"] is not None:
            row["役目の理由"] = verdict["理由"]
            if verdict.get("図番の並び") is not None:
                row["図番の並び"] = verdict["図番の並び"]
            continue
        row["図番の並び"] = verdict["図番の並び"]
        row.update({"役目": role, "役目の状態": "仮", "役目の出どころ": "AI:Q11" if q11_number else "AI:Q2",
                    "役目の理由": f"Q2 の答え（{(answer or {}).get('根拠') or '根拠なし'}）"
                                  + (f"・{verdict['理由']}" if q11_number else "")})
        if row["図名"]:
            decided_by_stem.setdefault(stem(row["図名"]), []).append(str(role))
            add_candidate(db, row["図名"], str(role), name)
    # 1-4: 階（伏図だけ）。頁の図名で引いた階をここで置き、図ごとの階・人への問い・記録は 1-3 の後の decide_floors
    # （同じ頁に階の違う伏図・図名に階が無い伏図の根拠つきの候補・監査 T-V2-S1-A 6）
    for row in pages:
        if row["役目"] in PLAN_ROLES:
            row["階"] = floors_of(row["図名"], db)
            row["階の出どころ"] = f"図名「{row['図名']}」を辞書で" if row["階"] else None
            if row["役目"] == "基礎伏図" and not row["階"]:
                row.update({"階": ["基礎"], "階の出どころ": "役目が基礎伏図"})
    plan_rows = [row for row in pages if row["役目"] in PLAN_ROLES]
    # 役目の記録と人への問い（1-6 の ③）。出どころは実際に値を出した物（Q2 を呼んだ頁は AI:Q2・監査 T-V2-S1-A 11）
    for row in pages:
        label = f"{name}#p{row['page']}"
        base = f"S1-{tag}-p{row['page']}"
        called = bool(row.get("Q2 の番号"))
        ai_answer = row["Q2"] if isinstance(row["Q2"], dict) else None
        bbox = titles[row["page"]].get("表題欄の範囲")
        if row["役目"]:
            check = row["中身の確かめ"]
            records.append(record(f"{base}-role", f"{label} の役目", row["役目"], row["役目の状態"],
                                  row["役目の出どころ"] if row["役目の出どころ"] in ("AI:Q2", "AI:Q11")
                                  else ("人" if "人の答え" in (row["役目の出どころ"], row["図名の出どころ"])
                                        else ("リスト" if row["図名の出どころ"] == "図面リスト" else "文字")),
                                  ["D24"] + (["D14", "D18"] if row["役目の出どころ"] in ("AI:Q2", "AI:Q11") else []),
                                  row["役目の理由"], label,
                                  check="通った" if (check or {}).get("通った") else ("未" if not check or check["通った"] is None else "通らない"),
                                  depends=[f"{base}-title"] + ([version_question[row["page"]]] if row["版の保留"] else []),
                                  question=(row.get("Q2 の番号") if row["役目の出どころ"] == "AI:Q2"
                                            else next((t["番号"] for t in row.get("Q2 の試行") or [] if t["型"] == "Q11"), None)
                                            if row["役目の出どころ"] == "AI:Q11"
                                            else row.get("役目の答え") or version_question.get(row["page"])),
                                  ai_answer=ai_answer, bbox_pt=bbox))
            if author := row.get("役目の確認者"):
                records[-1]["答えた人"] = author
                records[-1]["頼った値"].append(f"{row['役目の答え']}-answer")
            continue
        if not row["使う"] and not row["版の保留"]:
            records.append(record(f"{base}-role", f"{label} の役目", None, "不明", "文字", ["D27"],
                                  "古い版で外した頁なので、役目を決めない（読まない）", label, check="未",
                                  depends=[f"{base}-title", f"{base}-version"], bbox_pt=bbox))
            continue
        if row.get("図名の問い"):
            records.append(record(f"{base}-role", f"{label} の役目", None, "不明", "リスト", ["D24"],
                                  "図面リストの図名が食い違う（図名の答えが来るまで、この頁の役目は聞かない）", label, check="未",
                                  depends=[f"{base}-title", f"{base}-name"], question=row["図名の問い"], bbox_pt=bbox))
            continue
        if row["版の保留"]:
            records.append(record(f"{base}-role", f"{label} の役目", None, "不明", "文字", ["D24", "D27"],
                                  "版の答え待ち（どれが最新か決まるまで、この頁の役目は聞かない）", label, check="未",
                                  depends=[f"{base}-title", f"{base}-version"], question=version_question[row["page"]],
                                  bbox_pt=bbox))
            continue
        reason = row["役目の理由"] or ("図名が辞書に無い（Q2 はこの回は呼んでいない）" if row["Q2"] == "呼んでいない"
                                     else "図名が見つからない")
        if row["図名"] is None and row["Q2"] == "呼んでいない":
            reason = "表題欄にも頁の中にも図名が無い（Q2 はこの回は呼んでいない）"
        q = question(f"Q-{base}-role" + ("2" if row.get("役目の答え") else ""), "頁の役目", label,
                     f"{label}" + (f"（図名「{row['図名']}」）" if row["図名"] else "") + " はどの図ですか", reason,
                     candidates=[*Q2_CHOICES[:-1], ROLE_NONE], stops="この頁", form="I3")
        q["頁"] = row["page"]
        if bbox:
            q["範囲_pt"] = bbox
        if row["図名"] is None:
            # 1-1 の最後の道（設計書: 止めて人に聞く・I2）: 表題欄の位置を指せば、指した所の文字を図名として読み直す
            q["ほかの入力"] = {"入力の型": "I2", "問い": f"{label} の表題欄（図名の欄）を図の上で指してください",
                            "候補": [f"表題欄の見出しが見つからない（見出し {', '.join(titles[row['page']]['表題欄の見出し']) or 'なし'}）"]}
        if row.get("Q2 の番号"):
            q["前の問い"] = row["Q2 の番号"]
        questions.append(q)
        records.append(record(f"{base}-role", f"{label} の役目", None, "不明", "AI:Q2" if called else "文字", ["D24"], reason,
                              label, check="通らない", depends=[f"{base}-title"], question=q["番号"], ai_answer=ai_answer,
                              bbox_pt=bbox))
    # 1-3: 図の分け方（S0 の唯一の正がある時。型枠に関係しない頁と古い版の頁の図は読まないので確かめない）
    figure_counts: dict[str, int] | None = None
    no_scale_removed: list[dict[str, Any]] = []      # 1-3b の出口: 縮尺不要を外した図の一覧（理由つき）
    no_scale_held: list[dict[str, Any]] = []         # 1-3b: 読まない頁の数量の図題（矛盾の保留・人に聞く）
    rebuilt_pages = {}
    if s0_truth is not None:
        truth_pages = {pt["page"]: pt for pt in s0_truth.get("pages") or []}
        figure_counts = {"全部": 0, "読む頁の図": 0, "外したキープラン": 0, "そろう": 0, "そろわない": 0,
                         "寸法の組が少ない": 0, "縮尺 確定": 0, "縮尺の要らない図": 0, "縮尺 不明": 0,
                         "役目 図の題から": 0, "役目 隣の図から": 0, "役目 頁の図名から": 0, "役目 頁から（仮）": 0, "役目 不明": 0,
                         "頁と違う役目の図": 0, "境目を聞く頁": 0, "題の無い図": 0, "題の無い図 隣の図の一部": 0,
                         "題の無い図 別の図": 0, "題の無い図 別の図（仮）": 0, "題の無い図 聞く": 0, "題の無い図 頁の図（1 枚）": 0,
                         "題の無い図を聞く頁": 0, "答え待ちの図": 0, "図の無い読む頁": 0, "キープランの疑い": 0,
                         "キープランを聞く頁": 0,
                         "1-3b 縮尺不要の図": 0, "1-3b 外した": 0, "1-3b 外した 縮尺が決まった": 0, "1-3b 外した 後回し": 0,
                         "1-3b 外した 行き先の無い図": 0, "1-3b 縮尺不要のまま": 0, "1-3b 縮尺不要のまま 読まない頁": 0,
                         "1-3b 役目待ち（仮）": 0, "1-3b 数量に使う役目に残った": 0, "1-3b 版待ち（仮）": 0,
                         "1-3b 読まない頁で照らした図": 0, "1-3b 読まない頁の数量の図題": 0, "1-3b 矛盾の保留": 0,
                         "1-3b 外した 後回しの組": 0}
        for row in pages:
            page_truth = truth_pages.get(row["page"])
            if not page_truth or page_truth.get("unread") or page_truth.get("error"):
                row["図"] = []
                continue
            figure_counts["全部"] += len(page_truth.get("figures") or [])
            marked = sum(1 for f in page_truth.get("figures") or [] if (f.get("no_scale") or {}).get("縮尺不要"))
            figure_counts["1-3b 縮尺不要の図"] += marked
            if row["役目"] == NOT_READ or not row["使う"]:
                # 頁ごと外す前に、縮尺不要の図の題を照らす（版待ちは仮・数量の図題は矛盾の保留で聞く・監査 T-V2-S0c-A 19）
                skipped = skipped_page_no_scale(page_truth, row, f"{name}#p{row['page']}", f"S1-{tag}-p{row['page']}", db)
                for key, value in skipped["counts"].items():
                    figure_counts[key] = figure_counts.get(key, 0) + value
                row["図"] = []
                for q in skipped["questions"]:
                    def take_hold(ans: dict[str, Any], q=q, row=row) -> dict[str, Any]:
                        use = ans.get("選んだ") == NO_SCALE_HOLD_CHOICES[0]
                        held = next(entry for entry in skipped["held"] if entry["問いの番号"] == q["番号"])
                        if not use:
                            return {"数量に使う": False, "流し直す": None}
                        source = next(f for f in page_truth["figures"] if f["number"] == held["図"])
                        single = split_figures({**page_truth, "figures": [source]}, row, name, tag, db)
                        if not single["figures"]:
                            raise ValueError("指定した図の範囲を確かめてください")
                        item = single["figures"][0]
                        check = item.get("縮尺不要") or {}
                        if check.get("状態") != "確定" or not (
                                item.get("縮尺の状態") == "確定" or check.get("後回し")):
                            raise ValueError("図の縮尺または縮尺を決め直す行き先を確かめてください")
                        row.setdefault("頁の役目と食い違う図", []).append(q["対象"])
                        item["数量用に復帰"] = True
                        row["図"].append(item)
                        records.extend(single["records"])
                        questions.extend(single["questions"])
                        return {"数量に使う": True, "流し直す": "1-2 の確認後、1-3・1-3b を再検査した",
                                "記録": [r["番号"] for r in single["records"]]}

                    if take_answer(q, answers, who, sizes, ledger, take_hold):
                        records.append(answer_record(q, f"{name}#p{row['page']}", who, ledger["受けた"][q["番号"]]["影響"]))
                open_numbers = {q["番号"] for q in skipped["questions"] if q["状態"] == "開いている"}
                questions.extend(skipped["questions"])
                applied = {f["s0"] for f in row["図"]}
                role_ref = f"S1-{tag}-p{row['page']}-role"
                for record_row in skipped["records"]:
                    if record_row["番号"].removesuffix("-noscale") not in applied:
                        record_row["頼った値"] = list(dict.fromkeys([*record_row["頼った値"], role_ref]))
                        records.append(record_row)
                no_scale_held.extend(held for held in skipped["held"] if held["問いの番号"] in open_numbers)
                continue
            figure_counts["外したキープラン"] += sum(1 for b in page_truth.get("blocks") or [] if b.get("block_kind") == "キープラン")
            split = split_figures(page_truth, row, name, tag, db)
            apply_split_answers(split, row, f"{name}#p{row['page']}", db, answers, who, sizes, ledger)
            raw = (raw_pages or {}).get(row["page"])
            if raw is not None and (rebuilt := recheck_drawn_regions(split, row, page_truth, raw, db)):
                rebuilt_pages[row["page"]] = rebuilt
            row["流し直し待ち"] = list(split.get("流し直し待ち") or [])
            row["図"] = split["figures"]
            questions.extend(split["questions"])
            role_ref = f"S1-{tag}-p{row['page']}-role"
            for record_row in split["records"]:
                record_row["頼った値"] = list(dict.fromkeys([*record_row["頼った値"], role_ref]))
            records.extend(split["records"])
            figure_counts["境目を聞く頁"] += sum(1 for q in split["questions"] if q["番号"].endswith(f"p{row['page']}-split"))
            figure_counts["題の無い図を聞く頁"] += sum(1 for q in split["questions"] if q["番号"].endswith(f"p{row['page']}-untitled"))
            figure_counts["キープランを聞く頁"] += sum(1 for q in split["questions"] if q["番号"].endswith(f"p{row['page']}-keyplan"))
            figure_counts["キープランの疑い"] += sum(1 for item in split["figures"] if item.get("キープランの疑い"))
            if not split["figures"]:
                figure_counts["図の無い読む頁"] += 1
            for item in split["figures"]:
                figure_counts["読む頁の図"] += 1
                check = item.get("縮尺不要")
                if check:
                    key = {"外した": "1-3b 外した", "縮尺不要のまま": "1-3b 縮尺不要のまま",
                           "役目待ち": "1-3b 役目待ち（仮）"}[check["判定"]]
                    figure_counts[key] += 1
                    if check["判定"] == "外した":
                        figure_counts["1-3b 外した 縮尺が決まった" if item.get("縮尺の状態") == "確定" else
                                      ("1-3b 外した 後回し" if check.get("後回し") else "1-3b 外した 行き先の無い図")] += 1
                        group = (check.get("後回し") or {}).get("組")
                        if group:
                            # 戻した図の組を、その頁の使う後回しの組に載せる（S2 の 2-4b でも決まらなければこの組で 1 問）
                            plan = next((d for d in page_truth.get("deferred_groups") or [] if d.get("組") == group), None)
                            used = row.setdefault("戻した図の後回しの組", [])
                            if group not in [u["組"] for u in used]:
                                used.append({"組": group, "図": [item["number"]], "問いの案": (plan or {}).get("問いの案"),
                                             "聞く時": "S2 の 2-4b でも決まらなかった時だけ"})
                                figure_counts["1-3b 外した 後回しの組"] += 1
                            else:
                                next(u for u in used if u["組"] == group)["図"].append(item["number"])
                        no_scale_removed.append({"図": item["number"], "頁": row["page"], "役目": item.get("役目"),
                                                 "役目の状態": item.get("役目の状態"), "縮尺": item.get("縮尺"),
                                                 "後回し": (check.get("後回し") or {}).get("決め直す手"),
                                                 "後回しの組": (check.get("後回し") or {}).get("組"),
                                                 "状態": check["状態"], "理由": check["理由"]})
                    if check["縮尺不要"] and item.get("役目") in QUANTITY_ROLES:
                        figure_counts["1-3b 数量に使う役目に残った"] += 1   # 確かめ（設計書 1-3b の check）: 0 のはず
                if item["答え待ち"]:
                    figure_counts["答え待ちの図"] += 1
                if item["題の無い図"]:
                    figure_counts[f"題の無い図 {item['題の無い図']}"] += 1
                    if item["題の無い図"] != "頁の図（1 枚）":
                        figure_counts["題の無い図"] += 1
                figure_counts[item["そろい"]] = figure_counts.get(item["そろい"], 0) + 1   # 人の答えの「人が指した」なども数える
                state = item["縮尺の状態"]
                key = (("縮尺の要らない図" if "縮尺の要らない" in str(item["縮尺の出どころ"]) else "縮尺 確定")
                       if state == "確定" else "縮尺 不明")
                figure_counts[key] += 1
                source = str(item["役目の出どころ"])
                figure_counts["役目 不明" if not source.startswith(("図の題", "頁の役目（", "頁の図名")) else
                              ("役目 頁から（仮）" if source.startswith("頁の役目（") else
                               ("役目 頁の図名から" if source.startswith("頁の図名") else
                                ("役目 隣の図から" if item["一部とみた図"] else "役目 図の題から")))] += 1
                if item["役目"] and row["役目"] and item["役目"] != row["役目"]:
                    figure_counts["頁と違う役目の図"] += 1
    # 1-4 の続き: 図ごとの階と、決まらない頁・図の根拠つきの問い（1-3 の図がある時は図ごと）
    floor_out = decide_floors(pages, name, tag, words_by_page, sizes, db,
                              title_areas={p: titles[p].get("表題欄の範囲") for p in page_numbers}, judge=judge)
    questions.extend(floor_out["questions"])
    records.extend(floor_out["records"])
    ai_calls += sum(len(r.get("AI の試行", ())) for r in floor_out["records"])
    _apply_floor_answers(floor_out["questions"], pages, questions, records, db, name, answers, who, sizes, ledger)
    facts, review_ai, review_error, review_calls = _page_review(
        pages, records, questions, name, tag, reviewer, sizes, answers, who, ledger,
        figure_counts, exit_min_ratio, exit_max_open,
    )
    ai_calls += review_calls
    # 人の答えの台帳: どの問いにも当たらない答えは受けない（番号が違うか、前の答えで出なくなった問い）
    asked = {q["番号"] for q in questions}
    for number, raw in answers.items():
        if number not in asked and number not in ledger["受けた"]:
            ledger["受けない"].append({"番号": number, "答え": raw, "理由": "この流しに、その番号の問いが無い"})
    for q in questions:
        attach_contract(q, sizes)
    if figure_counts is not None and figure_counts["1-3b 縮尺不要の図"]:
        left = figure_counts["1-3b 数量に使う役目に残った"]
        records.append(record(f"S1-{tag}-noscale", f"{name} の 1-3b 縮尺不要の確かめ",
                              {k.removeprefix("1-3b "): v for k, v in figure_counts.items() if k.startswith("1-3b ")},
                              "確定" if not left else "不明", "文字", ["D66", "D56"],
                              f"縮尺不要の図 {figure_counts['1-3b 縮尺不要の図']} のうち、数量に使う役目で外した図 "
                              f"{figure_counts['1-3b 外した']}・縮尺不要のまま {figure_counts['1-3b 縮尺不要のまま']}・"
                              f"役目待ちで仮 {figure_counts['1-3b 役目待ち（仮）']}・版待ちで仮 {figure_counts['1-3b 版待ち（仮）']}・"
                              f"読まない頁で図の題を照らした {figure_counts['1-3b 読まない頁で照らした図']}（数量の図題で矛盾の保留 "
                              f"{figure_counts['1-3b 矛盾の保留']}）。数量に使う役目に残った縮尺不要 {left}",
                              f"{name}（全体）", check="通った" if not left else "通らない"))
    # 1-門: 審査の問いまで入れて数える
    left = figure_counts["1-3b 数量に使う役目に残った"] if figure_counts is not None else 0
    review_numbers = {"呼んだ": reviewer is not None, "プログラムの事実": len(facts), "AI の指摘": len(review_ai),
                      "数で通った": sum(1 for p in review_ai if p.get("確かめ") == "通った"),
                      "数え直して違う": sum(1 for p in review_ai if p.get("確かめ") == "通らない"),
                      "人へ": sum(1 for p in review_ai if p.get("確かめ") == "未"), "答えられない": review_error}
    gate = exit_gate(pages, min_ratio=exit_min_ratio, max_open=exit_max_open, questions=questions, records=records,
                     no_scale_left=left, review=review_numbers)
    # 門で止まった段は管理（翔さん）宛ての I6（inputs.json）。答えるまで開いたまま
    stop_q = gates.management_question(f"Q-S1-{tag}-gate", STAGE, f"{name} の S1", gate)
    if stop_q:
        stop_q["位置を指す図"] = None
        questions.append(stop_q)
    records.append(record(f"S1-{tag}-gate", f"{name} の S1 の出口の門", {k: v for k, v in gate.items() if k != "理由"},
                          {gates.GO: "確定", gates.PROVISIONAL: "仮"}.get(gate["門"], "不明"), "文字",
                          ["D55", "D16", "D71"], gate["理由"], f"{name}（全体）",
                          check="通らない" if gate["門"] == gates.STOP else "通った",
                          question=stop_q["番号"] if stop_q else None,
                          depends=_gate_sources(tag, pages, questions, records)))
    ai_questions = ai_question_ledger(records, questions,
                                      [row["Q2 の番号"] for row in pages if row.get("Q2 の番号")]
                                      + ([f"Q12-S1-{tag}"] if reviewer is not None else []))
    decided = [row for row in pages if row["役目"]]
    summary = {"file": name, "pages": len(page_numbers), "roles_decided": len(decided),
               "roles_confirmed": sum(1 for row in decided if row["役目の状態"] == "確定"),
               "roles_provisional": sum(1 for row in decided if row["役目の状態"] == "仮"),
               "to_human": sum(1 for row in pages if not row["役目"]), "q2_pages": len(q2_pages), "ai_calls": ai_calls,
               "rerun_pending": sum(len(row.get("流し直し待ち") or []) for row in pages),
               "ai_questions": {"全部": len(ai_questions), "開いている": sum(1 for e in ai_questions if e["状態"] != "閉じた")},
               "names_from": {k: sum(1 for row in pages if row["図名の出どころ"] == k)
                              for k in ("表題欄", "図面リスト", "頁の端の一番大きい図名", "頁の中の一番大きい図名", "AI:Q2", None)},
               "q2_name_mismatch": sum(1 for row in pages if (row.get("図名の照合") or {}).get("結果") == "合わない"),
               "q2_number_conflict": sum(1 for row in pages if (row.get("図番の並び") or {}).get("矛盾")),
               "q2_asked_again": sum(1 for row in pages for t in row.get("Q2 の試行") or [] if t["型"] == "Q2" and t["試行"] == 2),
               "q11_rereads": sum(1 for row in pages for t in row.get("Q2 の試行") or [] if t["型"] == "Q11"),
               "q11_passed": sum(1 for row in pages if row.get("役目の出どころ") == "AI:Q11"),
               "synonyms_to_review": sum(1 for r in db if r.get("見直しの候補")),
               "plans": len(plan_rows), "plans_with_floor": sum(1 for row in plan_rows if row["階"]),
               "plan_figures": sum(1 for row in plan_rows for i in row.get("図") or [] if i.get("役目") in PLAN_ROLES),
               "plan_figures_with_floor": sum(1 for row in plan_rows for i in row.get("図") or []
                                              if i.get("役目") in PLAN_ROLES and i.get("階")),
               "floor_questions": sum(1 for q in questions if q["種類"] == "階"),
               "versions_dropped": len(versions["外した"]), "versions_asked": len(versions["聞く"]),
               "review_findings": len(facts), "review_ai_points": len(review_ai), "review_ai_error": review_error,
               "questions": len(questions),
               "answers": {"受けた": len(ledger["受けた"]), "受けない": ledger["受けない"]},
               "gate": {k: gate[k] for k in ("決まった", "全部", "割合", "図名あり", "仮", "人に聞く", "人に聞く 内訳", "手拾い",
                                             "行き先の無い頁", "数量に使う役目に残った縮尺不要", "門", "進める",
                                             "上流がずれる原因", "後で詰める", "審査", "原因の候補")},
               "roles": {role: sum(1 for row in decided if row["役目"] == role) for role in Q2_CHOICES[:-1]},
               "figures": figure_counts, "no_scale_removed": len(no_scale_removed), "no_scale_held": len(no_scale_held)}
    summary["names_from"] = {str(k): v for k, v in summary["names_from"].items()}
    return {"version": VERSION, "pages": pages, "questions": questions, "records": records, "review": facts, "gate": gate,
            "review_ai": review_ai, "synonyms": db, "drawing_list": drawing_list, "answers": ledger, "ai_questions": ai_questions,
            "図の再検算": rebuilt_pages,
            "rerun_pending": [o for row in pages for o in row.get("流し直し待ち") or []],
            "no_scale_removed": no_scale_removed, "no_scale_held": no_scale_held, "summary": summary}



def foundation_inputs(pages: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """S2 に図の役目と床・柱の階を渡す。頁の推測を図の確定値にしない。"""
    figures = {}
    questions = []
    for row in pages:
        for item in row.get("図") or []:
            number = item.get("s0")
            if not number:
                continue
            role = item.get("役目")
            role_state = item.get("役目の状態", "不明")
            wait = item.get("答え待ち") or row.get("答え待ち")
            excluded = (not row.get("使う", True) and not item.get("数量用に復帰")) or role == NOT_READ
            excluded = excluded or bool(row.get("版の保留"))
            read = bool(item.get("読む") and not excluded and not wait)
            if read and (not role or role_state != "確定"):
                q = question(f"Q-{item['number']}-foundation-role", "頁の役目", f"図 {item['number']}",
                             "この図は何の図ですか",
                             "頁と図の役目を取り違えると通り芯と高さの基準がずれる",
                             candidates=Q2_CHOICES[:-1], stops="この図に頼る値", form="I3")
                q.update({"頁": row["page"], "図": [number]})
                questions.append(q)
                wait = q["番号"]
                read = False
            floors = item.get("階") or []
            columns = item.get("支える柱") or []
            floor_links = [{"床の階": floor, "支える柱": (columns[i].split("の柱", 1)[0]
                            if i < len(columns) and columns[i] != "不明" else None)}
                           for i, floor in enumerate(floors)] if item.get("階の状態") == "確定" else []
            figures[number] = {"役目": role, "役目の状態": role_state, "読む": read, "階の対応": floor_links,
                               "答え待ち": wait, "階の問い": item.get("階の問い"), "記録番号": item["number"], "対象外": excluded,
                               "縮尺不要": item.get("縮尺不要"), "棟": item.get("棟") or row.get("棟")}
    return {"figures": figures, "questions": questions}


def foundation_scale_input(figure: dict[str, Any], role: dict[str, Any]) -> dict[str, Any]:
    """1-3b の確定した訂正だけを S2 の縮尺台帳へ反映する。"""
    corrected = role.get("縮尺不要") or {}
    if corrected.get("判定") != "外した" or corrected.get("状態") != "確定":
        return figure
    updated = {**figure, "数量に使う": True, "no_scale": {**(figure.get("no_scale") or {}), "縮尺不要": False},
               "deferred": corrected.get("後回し") or figure.get("deferred")}
    updated["測る契約"] = s0.measure_contract(updated)
    return updated
