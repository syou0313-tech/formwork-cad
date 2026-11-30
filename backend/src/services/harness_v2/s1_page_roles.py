"""読取のハーネス v2 の S1「頁の役目」（決定 30・2026-12-01・板 T-V2-S1）。AI は判断する役の Q2 と審査役の Q12 だけで、
どちらも差し替えられる口（judge・reviewer）。渡さなければ呼ばない（費用 0）。

設計書 `harness_v2/steps.json` の S1 の手と、当てる決まり:
| 手 | すること | 決まり | 通常でない時（②）／それも無い時（③） |
|---|---|---|---|
| 1-1 表題欄 | 欄の見出し（図名・図面番号・設計年月日・縮尺・改訂）の右と下の文字を値にする | — | 図名の欄が空なら図面リストを図番で引く（下の注）→ 頁の端の帯の一番大きい図名らしい文字 → 頁全体の一番大きい図名らしい文字／図名なしで 1-6 へ |
| 1-2 図名の辞書 | 同義語のデータベース（`s1_synonyms.json`）で役目を引き、図の中身の形（伏図・リスト・軸組図は符号らしい語の数）で確かめる | D24 | 引けない・中身と食い違う頁は 1-6 |
| 1-3 図の分け方 | ①② は S0 の図の検出（`reading/figures.py`: 図枠の線を除いた線のかたまり・図名で切る・すき間）。ここで ③ 図ごとの表記が 1 つも無い頁は、表題欄の縮尺を寸法の対の無い図に仮で当てる ④ 伏図の頁で図名か中の文字に「キープラン」等がある小さな図を外す。分けた図の中に、比のそろう寸法の組（MIN_PAIRS 種以上）が 2 つあって縮尺が 3% より離れれば分け方が違うとみる | D25・D2 | 違う時と図を検出できない頁は人に「ここで分かれていますか」 |
| 1-4 階 | 図名の階の言い回しをデータベースで引く。伏図の階は床の階で、支える柱は 1 つ下の階 | D26・D24 | 伏図に階が無い時は図番の並びから候補を出して人に聞く（仮にしない） |
| 1-5 版 | 同じ図番が 2 枚以上なら日付の新しい物、無ければ版の記号の並び。外した版は記録 | D27 | 比べられない時だけ人に聞く |
| 1-6 辞書に無い図名 | Q2（judge）に選ばせ、答えを「候補」の行としてデータベースに足す。候補で決まった役目は仮 | D14・D18・D24 | 「不明」・図番の並びと食い違う答えは人に聞く |
| 1-7 審査 | 伏図の無い階・リストの無い組・同じ階の伏図が 2 枚をプログラムが数で挙げる。Q12（reviewer）の指摘はプログラムが数で確かめる | D6・D38 | 確かめられない指摘は捨てずに人への問い |
| 1-8 記録 | 1 件ごとに record_schema.json の形（段 S1） | D16 | 埋まらない欄は「不明」 |
| 1-門 出口の門 | 行き先の無い頁 0 を x／y で測り、割合が EXIT_MIN_RATIO 未満か、仮と人に聞く頁が EXIT_MAX_OPEN を超えたら「進めない」。決まらない理由ごとの数を原因の候補に。Q12 には門の数も見せる | D55・D38・D6・D16・D20 | 進めない時は上流から原因を調べる |

決めた事（設計書に無い・decided.md 2026-12-01）:
- 1-1 の ② の前に「図面リストを図番で引く」を足した。表題欄に図番があって図名の欄が空の頁（岐阜の 4 頁）は、同じ組の
  図面リストの頁の行が図名の正。積算士も図面リストで引く。プログラムだけで決まる（AI も推測も使わない）。
- 出口の門の EXIT_MAX_OPEN は設計書に既定が無いので 20（人に何十問も聞く前に止める）。EXIT_MIN_RATIO は設計書の既定 95%。
- 初めの辞書の行は、製品の既存の図の種類の決まり（`reading/figures.py`）と設計書の例から作り、状態は確定（出どころに書いた）。
"""
from __future__ import annotations

import json
import re
import unicodedata
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any, Callable, Iterable

from src.services.harness_v2 import s0_intake as s0

VERSION = "harness-v2-s1-2"   # 2: 1-3 図の分け方
STAGE = "S1"
SYNONYMS_PATH = Path(__file__).with_name("s1_synonyms.json")

# 設計書 prompts/Q2.json・Q12.json の写し（版 v2.43）。型に無い問いは作らない（D14）
Q2_CHOICES = ["基礎伏図", "床伏図・梁伏図", "柱・梁・基礎リスト", "断面図", "軸組図", "詳細図", "工区図", "特記仕様",
              "型枠に関係しない", "不明"]
Q2_PROMPT = "この頁は次のどれですか。表題欄の図名と、頁全体の描かれ方から 1 つ選んでください。"
Q12_PROMPT = ("あなたは型枠の積算士です。次の表は、頁の役目 の段の結果です。\n積算として「ありえない」所を挙げてください。"
              "挙げる時は、どの行のどの数字が、どの決まりか検算とどう合わないかを書きます。\n理由を数字で示せない物は挙げないでください。"
              "ありえない所が無ければ空の一覧を返します。")
PLAN_ROLES = ("基礎伏図", "床伏図・梁伏図")
NOT_READ = "型枠に関係しない"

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
EXIT_MIN_RATIO = 0.95          # 1-門（D55）: 決まった割合の下限（設計書の既定）
EXIT_MAX_OPEN = 20             # 1-門: 仮と人に聞く頁の数の上限（設計書に既定が無い・decided.md）
VALUE_RIGHT_REACH = 25.0      # 見出しの右で値とみる距離（見出しの文字の高さの倍数）
VALUE_ROW_SHARE = 1.2         # 見出しと同じ行とみる、中心の高さの差（文字の高さの倍数）
VALUE_BELOW_REACH = 3.0       # 見出しの下で値とみる距離（文字の高さの倍数）
VALUE_BELOW_SPREAD = 10.0     # 見出しの下の値が右へはみ出してよい幅（文字の高さの倍数）
LABEL_CLUSTER_SHARE = 0.15    # 表題欄の見出しが固まるとみる距離（頁の長い辺に対する割合）
TITLE_MAX_CHARS = 40          # これより長い文字は注記の文（図名にしない）
TITLE_TAILS = ("図", "リスト", "表", "書")
EDGE_SHARE = 0.15             # 頁の端の帯（1-1 の ②）の幅（頁に対する割合）
MEMBER_SYMBOLS_PLAN = 5       # 伏図とみる、符号らしい語の数（1-2 の中身の確かめ）
MEMBER_SYMBOLS_LIST = 3       # リスト・軸組図とみる数
_MEMBER = re.compile(r"^[A-Z]{1,4}\d{1,3}[A-Z]?$")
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
        b = {"text": text, "x0": x0 * width, "y0": y0 * height, "x1": x1 * width, "y1": y1 * height, "frac": (x0, y0, x1, y1)}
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
           ai_answer: Any = None) -> dict[str, Any]:
    out = s0.make_record(number, target, value, state, source, rules, reason, page=page, check=check, depends=depends,
                         question=question)
    out["段"] = STAGE
    out["AI の答え"] = ai_answer
    return s0.complete_record(out)[0]


def question(number: str, kind: str, target: str, ask: str, reason: str, candidates: Iterable[Any] = (),
             stops: str = "") -> dict[str, Any]:
    out = s0.question(number, kind, target, ask, reason, candidates, stops)
    out["段"] = STAGE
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


def _title_block_labels(labels: list[dict[str, Any]], size: tuple[float, float]) -> list[dict[str, Any]]:
    """表題欄の見出しだけを残す。同じ種類の見出しが何か所にもある時（図面リストの表の「図面名称」の列など）は、ほかの種類の
    見出しが近くに一番多くそろう物（表題欄は見出しが固まる）"""
    reach = LABEL_CLUSTER_SHARE * max(size)

    def near(label: dict[str, Any]) -> int:
        return len({o["kind"] for o in labels if o["kind"] != label["kind"]
                    and abs(o["x0"] - label["x0"]) <= reach and abs(o["y0"] - label["y0"]) <= reach})

    scores = [near(label) for label in labels]
    out = []
    for kind in {label["kind"] for label in labels}:
        mine = [(scores[i], label) for i, label in enumerate(labels) if label["kind"] == kind]
        best = max(score for score, _ in mine)
        out += [label for score, label in mine if score == best]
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


def _join(parts: list[dict[str, Any]]) -> str:
    return "".join(p["text"] for p in sorted(parts, key=lambda p: (round(p["y0"] / max(p["h"], 1.0)), p["x0"])))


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
    for i, label in enumerate(labels):
        if label["kind"] == "その他" or i not in values:
            continue
        fields.setdefault(label["kind"], _join(values[i]))
    area = None
    if labels:
        area = [min(b["x0"] for b in labels), min(b["y0"] for b in labels),
                max(max(b["x1"] for b in labels), *(v["x1"] for vs in values.values() for v in vs)),
                max(max(b["y1"] for b in labels), *(v["y1"] for vs in values.values() for v in vs))]
    return {"fields": fields, "labels": sorted({label["kind"] for label in labels}), "area_pt": area}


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
            out.update({"図名": best["text"], "図名の出どころ": source})
            return out
    return out


def parse_drawing_list(words: list[dict[str, Any]], size: tuple[float, float]) -> dict[str, str]:
    """図面リストの頁の行 → {図番: 図名}。図番は「ST-」「001」と 2 語に分かれる事がある。通し番号（数だけ）は名前を切る"""
    boxes = sorted(_boxes(words, size), key=lambda b: (b["y0"] + b["y1"]) / 2)
    rows: list[list[dict[str, Any]]] = []
    for b in boxes:
        cy = (b["y0"] + b["y1"]) / 2
        if rows and abs(cy - rows[-1][0]["cy"]) < 0.5 * rows[-1][0]["h"]:
            rows[-1].append({**b, "cy": cy})
        else:
            rows.append([{**b, "cy": cy}])
    out: dict[str, str] = {}
    for row in rows:
        tokens = [b["text"] for b in sorted(row, key=lambda b: b["x0"])]
        i, number, name = 0, None, []

        def close():
            if number and name:
                out.setdefault(number, "".join(name))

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
def load_synonyms(path: Path | None = None) -> list[dict[str, Any]]:
    data = json.loads((path or SYNONYMS_PATH).read_text(encoding="utf-8"))
    return deepcopy(data["rows"])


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


def add_candidate(db: list[dict[str, Any]], name: str, role: str, project: str, day: str | None = None) -> list[dict[str, Any]]:
    """1-6: AI の答えを「候補」の行として足す（同じ言い回しの行があれば足さない）"""
    phrase = stem(name)
    if any(norm(r["言い回し"]) == phrase and r["種類"] == "図名" for r in db):
        return db
    db.append({"言い回し": phrase, "照らし方": "一致", "役目": role, "種類": "図名", "状態": "候補",
               "出どころの案件": project, "確かめた人": "AI:Q2", "日付": day or date.today().isoformat()})
    return db


def confirm_synonym(db: list[dict[str, Any]], phrase: str, role: str, who: str, day: str | None = None) -> list[dict[str, Any]]:
    """人が確かめた候補の行を確定にする（人が直したら直した役目で確定）"""
    for row in db:
        if row["種類"] == "図名" and norm(row["言い回し"]) == stem(phrase):
            row.update({"役目": role, "状態": "確定", "確かめた人": who, "日付": day or date.today().isoformat()})
    return db


def content_check(role: str, words: list[dict[str, Any]]) -> dict[str, Any]:
    """引けた役目を図の中身の形で確かめる（1-2）。通った: True／False（食い違い → 1-6）／None（確かめの無い役目）"""
    texts = [norm(w.get("text")) for w in words or []]
    symbols = sum(1 for t in texts if _MEMBER.match(t.upper()))
    if role in PLAN_ROLES:
        ok = symbols >= MEMBER_SYMBOLS_PLAN
        return {"通った": ok, "理由": f"符号らしい語 {symbols}（伏図は {MEMBER_SYMBOLS_PLAN} 以上）"}
    if role in ("柱・梁・基礎リスト", "軸組図"):
        ok = symbols >= MEMBER_SYMBOLS_LIST
        return {"通った": ok, "理由": f"符号らしい語 {symbols}（{role}は {MEMBER_SYMBOLS_LIST} 以上）"}
    return {"通った": None, "理由": "中身の形の確かめの無い役目"}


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


def floors_of(name: str | None, db: list[dict[str, Any]]) -> list[str]:
    """図名の中の階（出てくる順）。長い言い回しを先に取り、重ならない物だけ"""
    text = norm(name).upper()
    hits: list[tuple[int, int, str]] = []
    rows = sorted((r for r in db if r["種類"] == "階"), key=lambda r: -len(r["言い回し"]))
    taken: list[tuple[int, int]] = []
    for row in rows:
        for match in _floor_regex(row["言い回し"]).finditer(text):
            if any(match.start() < e and s < match.end() for s, e in taken):
                continue
            value = row["役目"]
            if "{N}" in value:
                value = value.replace("{N}", str(_number(match.group("n"))))
            taken.append((match.start(), match.end()))
            hits.append((match.start(), match.end(), value))
    return [v for _s, _e, v in sorted(hits)]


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


def _rev_key(text: str | None) -> tuple[int, int | str] | None:
    t = re.sub(r"^(REV\.?|△|▲)", "", norm(text).upper())
    if re.fullmatch(r"\d{1,3}", t):
        return (0, int(t))
    if re.fullmatch(r"[A-Z]", t):
        return (1, t)
    return None


def choose_versions(pages: list[dict[str, Any]]) -> dict[str, Any]:
    """同じ図番の頁から使う頁を選ぶ。{使う: {頁}, 外した: [{page, 図番, 理由, 採った頁}], 聞く: [{図番, 頁}]}"""
    groups: dict[str, list[dict[str, Any]]] = {}
    use: set[int] = set()
    for page in pages:
        key = norm(page.get("図番")).upper()
        if not key:
            use.add(page["page"])
            continue
        groups.setdefault(key, []).append(page)
    dropped, ask = [], []
    for key, group in groups.items():
        if len(group) == 1:
            use.add(group[0]["page"])
            continue
        dates = [parse_date(p.get("日付")) for p in group]
        revs = [_rev_key(p.get("版")) for p in group]
        chosen, how = None, None
        if all(dates) and len(set(dates)) == len(dates):
            chosen, how = group[max(range(len(group)), key=lambda i: dates[i])], "日付が一番新しい"
        elif all(revs) and len({r[0] for r in revs}) == 1 and len(set(revs)) == len(revs):
            chosen, how = group[max(range(len(group)), key=lambda i: revs[i])], "版の記号の並びが一番後"
        if chosen is None:
            ask.append({"図番": group[0].get("図番"), "頁": [p["page"] for p in group]})
            use.update(p["page"] for p in group)       # 答えが来るまでどれも外さない（その頁の役目は確定にしない）
            continue
        use.add(chosen["page"])
        dropped += [{"page": p["page"], "図番": p.get("図番"), "理由": f"古い版（{how}の頁 {chosen['page']} を採った）",
                     "採った頁": chosen["page"]} for p in group if p is not chosen]
    return {"使う": use, "外した": dropped, "聞く": ask}


# ---------------------------------------------------------------------------------------------
# 1-7 審査（D6・D38）
# ---------------------------------------------------------------------------------------------
def review_facts(pages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """頁の役目の表から、数で白黒の付く「ありえない所」"""
    used = [p for p in pages if p.get("使う", True)]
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
                            "理由": f"伏図のある階は {', '.join(sorted(floors))}。{n}階 が飛ぶ"})
        if "基礎" not in floors:
            out.append({"何": "伏図の無い階", "行": "基礎", "数字": "基礎伏図 0 枚", "理由": "地上の階の伏図があるのに基礎伏図が無い"})
    if plans and not any(p.get("役目") == "柱・梁・基礎リスト" for p in used):
        out.append({"何": "リストの頁が無い", "行": "全体", "数字": "リスト 0 枚",
                    "理由": f"伏図 {len(plans)} 枚に対して、柱・梁・基礎リストの頁が 1 枚も無い"})
    for f, pages_of in sorted(floors.items()):
        if len(pages_of) > 1:
            out.append({"何": "同じ階の伏図が 2 枚", "行": f, "数字": f"伏図 {len(pages_of)} 枚（頁 {pages_of}）",
                        "理由": "同じ階の伏図が 2 枚以上（範囲を分けた図か、版の重なり）"})
    return out


# ---------------------------------------------------------------------------------------------
# 1-門 出口の門（D55）
# ---------------------------------------------------------------------------------------------
def exit_gate(pages: list[dict[str, Any]], min_ratio: float = EXIT_MIN_RATIO, max_open: int = EXIT_MAX_OPEN) -> dict[str, Any]:
    """出口の条件「行き先の無い頁 0」を数で測る。進める／進めないと、決まらない理由ごとの数（原因の候補）"""
    total = len(pages)
    decided = sum(1 for row in pages if row.get("役目"))
    provisional = sum(1 for row in pages if row.get("役目") and row.get("役目の状態") != "確定")
    ask = total - decided
    ratio = decided / total if total else 1.0
    causes: dict[str, int] = {}
    for row in pages:
        if row.get("役目"):
            continue
        if row.get("図名") is None:
            key = "図名が見つからない（表題欄の形が辞書の見出しに無いか、図名が文字で無い）"
        elif row.get("中身の確かめ") and row["中身の確かめ"].get("通った") is False:
            key = "辞書の役目と中身の形が食い違う"
        elif row.get("Q2") == "呼んでいない":
            key = "図名が辞書に無い（Q2 を呼んでいない）"
        else:
            key = "Q2 も決められない・並びと食い違う"
        causes[key] = causes.get(key, 0) + 1
    go = ratio >= min_ratio and provisional + ask <= max_open
    reason = (f"行き先の決まった頁 {decided}／{total}（{ratio:.1%}）・仮 {provisional}・人に聞く {ask}"
              + ("" if go else f"。割合が {min_ratio:.0%} 未満か、仮と人に聞く頁が {max_open} を超える"))
    return {"条件": "行き先の無い頁 0", "決まった": decided, "全部": total, "割合": round(ratio, 4), "仮": provisional,
            "人に聞く": ask, "手拾い": 0, "進める": go, "理由": reason,
            "原因の候補": sorted(causes.items(), key=lambda kv: -kv[1])}


# ---------------------------------------------------------------------------------------------
# 全体（1-1〜1-8）
# ---------------------------------------------------------------------------------------------
# ---------------------------------------------------------------------------------------------
# 1-3 図の分け方（D25・D2）。S0 の唯一の正の図を、頁の役目と表題欄の縮尺で確かめる
# ---------------------------------------------------------------------------------------------
KEYPLAN_WORDS = re.compile(r"キープラン|KEYPLAN|案内図|位置図", re.I)
KEYPLAN_AREA_SHARE = 0.25     # 伏図の頁で、一番大きい図に対するこの割合より小さい図だけをキープランとみる
# そろいの確かめで「別の縮尺の図が混ざった」とみる 2 つ目の寸法の組（設計書に数の既定が無い・decided.md 2026-12-01）:
# 一番強い組の半分以上の数字の種類があり（読み違えた対の残りの小さな組は数えない）、縮尺が 15% 以上離れる
# （縮尺の系列で隣り合う 1/250 と 1/300・1/400 と 1/500 も 20% 以上離れる。それより近い組は線の長さの読みの誤差）
SPLIT_SECOND_SHARE = 0.5
SPLIT_SCALE_GAP = 0.15


def _area(box: Iterable[float]) -> float:
    x0, y0, x1, y1 = box
    return max(x1 - x0, 0.0) * max(y1 - y0, 0.0)


def _same(a: float, b: float) -> bool:
    return abs(a - b) <= s0.SCALE_AGREEMENT * max(a, b)


def title_block_scale(text: str | None, page_truth: dict[str, Any]) -> dict[str, Any] | None:
    """表題欄の縮尺の表記 → この頁の mm/pt（S0 と同じ読み・紙の名前つきは縮めた倍で直す）。値が 1 つに決まらなければ None"""
    if not text:
        return None
    size = page_truth.get("size_pt") or [0, 0]
    notes = s0.notation_values([{"text": text}], page_truth.get("paper"), max(size) * s0.PT_MM,
                               page_truth.get("original_paper"))
    values: list[float] = []
    for n in notes:
        if not any(_same(n["mm_per_pt"], v) for v in values):
            values.append(n["mm_per_pt"])
    if len(values) != 1:
        return None
    return {"mm_per_pt": values[0], "text": text, "scale_on_page": round(values[0] / s0.PT_MM)}


def split_figures(page_truth: dict[str, Any], row: dict[str, Any], name: str, tag: str) -> dict[str, Any]:
    """1-3 の 1 頁分（AI なし）。戻り値 {figures, questions, records}。figures の 1 件は
    {number, 図名, 分け方, 読む, 外した理由, そろい, 縮尺, 縮尺の状態, 縮尺の出どころ}"""
    page = page_truth["page"]
    label = f"{name}#p{page}"
    base = f"S1-{tag}-p{page}"
    figures = page_truth.get("figures") or []
    questions: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    out: list[dict[str, Any]] = []
    plan = row.get("役目") in PLAN_ROLES
    largest = max((_area(f["bbox_pt"]) for f in figures), default=0.0)
    per_figure_notes = any(f.get("own_notes") for f in figures)
    title_scale = None if per_figure_notes else title_block_scale(row.get("縮尺の表記"), page_truth)
    detected = all(f.get("figure_range") == "図の検出" for f in figures)
    page_q = None
    if not detected and row.get("役目") and row["役目"] != NOT_READ:
        page_q = question(f"Q-{base}-split", "図の分け方", label,
                          f"{label} の中の図の境目が決められません。この頁に図は何枚あり、どこで分かれていますか",
                          "頁の中の図を検出できない（D25: 境目が決まらない頁だけ人に聞く）", stops="この頁の図")
        questions.append(page_q)
    for figure in figures:
        index = figure["number"].rsplit("-f", 1)[-1]
        number = f"{base}-f{index}"
        target = f"{label} の図 {index}" + (f"「{figure['title']}」" if figure.get("title") else "")
        texts = [norm(t.get("text")) for t in (figure.get("data") or {}).get("texts", [])]
        item = {"number": number, "s0": figure["number"], "図名": figure.get("title"), "種類": figure.get("kind"),
                "分け方": "図の検出（図枠の線を除いた線のかたまり・図名・すき間）" if figure.get("figure_range") == "図の検出"
                else f"頁全体を 1 枚（{figure.get('figure_range')}）",
                "読む": True, "外した理由": None, "そろい": None,
                "縮尺": figure.get("scale_on_page"), "縮尺の状態": figure.get("state"), "縮尺の出どころ": figure.get("basis")}
        # ④ キープラン（伏図の頁の小さな図で、図名か中の文字にキープランの語がある）
        keyword = next((m.group(0) for t in [norm(figure.get("title")), *texts] if (m := KEYPLAN_WORDS.search(t))), None)
        small = len(figures) > 1 and largest and _area(figure["bbox_pt"]) < KEYPLAN_AREA_SHARE * largest
        if plan and keyword and small:
            item.update({"読む": False, "外した理由": "伏図の中のキープラン（読むと部材が二重になる・D25 の ④）"})
            records.append(record(f"{number}-split", f"{target} の分け方", {"読む": False, "理由": "キープラン"}, "確定", "文字",
                                  ["D25"], f"伏図の頁の小さな図（一番大きい図の {KEYPLAN_AREA_SHARE:.0%} 未満）に「"
                                  f"{keyword}」の文字がある",
                                  label, check="通った", depends=[f"{figure['number']}-scale"]))
            out.append(item)
            continue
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
                         candidates=["1 枚の図", "分かれている（境目を示す）"], stops="この図と、この図に頼る値")
            questions.append(q)
            records.append(record(f"{number}-split", f"{target} の分け方", {"そろい": "そろわない", "寸法の組": scales}, "不明",
                                  "線", ["D25", "D2"], "1 枚の図の中に縮尺の違う寸法の組がある（分け方が違うとみる）", label,
                                  check="通らない", depends=[f"{figure['number']}-scale"], question=q["番号"]))
            out.append(item)
            continue
        item["そろい"] = "そろう" if strong else "寸法の組が少ない"
        if page_q:
            state, check, reason = "不明", "通らない", f"頁の中の図を検出できない（{figure.get('figure_range')}）"
        else:
            state, check, reason = "確定", "通った", ("図の中の寸法の組の縮尺がそろう" if strong else
                                                     "図の中に比のそろう寸法の組が無い（そろいは確かめられない）")
        # ③ 図ごとの表記の無い頁は、表題欄の縮尺を（寸法の対の無い・縮尺の決まらない）図に当てる（仮・D2 で表記だけは確定にしない）
        if (title_scale and figure.get("state") == "不明" and not figure.get("clusters")
                and figure.get("kind") not in s0.NO_SCALE_KINDS):
            item.update({"縮尺": title_scale["scale_on_page"], "縮尺の状態": "仮", "縮尺の出どころ": "表題欄の縮尺（D25 の ③）"})
            records.append(record(f"{number}-scale", f"{target} の縮尺",
                                  {"mm_per_pt": title_scale["mm_per_pt"], "頁の上の縮尺": f"1/{title_scale['scale_on_page']}"},
                                  "仮", "文字", ["D25", "D2"],
                                  f"図ごとの縮尺の表記が無い頁なので表題欄の「{title_scale['text']}」を当てた"
                                  "（寸法の対が無く 2 つ目の道で確かめられない＝仮）", label, check="未",
                                  depends=[f"{figure['number']}-scale", f"{base}-title"]))
        records.append(record(f"{number}-split", f"{target} の分け方", {"分け方": item["分け方"], "読む": True,
                                                                     "そろい": item["そろい"]}, state, "線", ["D25", "D2"],
                              reason, label, check=check, depends=[f"{figure['number']}-scale"],
                              question=page_q["番号"] if page_q else None))
        out.append(item)
    return {"figures": out, "questions": questions, "records": records}


def run_pages(name: str, sha: str, words_by_page: dict[int, list[dict[str, Any]]], sizes: dict[int, tuple[float, float]],
              judge: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
              reviewer: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
              synonyms: list[dict[str, Any]] | None = None, skip_pages: Iterable[int] = (),
              s0_numbers: dict[int, str] | None = None, exit_min_ratio: float = EXIT_MIN_RATIO,
              exit_max_open: int = EXIT_MAX_OPEN, s0_truth: dict[str, Any] | None = None) -> dict[str, Any]:
    """1 ファイルの S1。words_by_page は取込と同じ形の語（頁に対する割合）・sizes は頁の大きさ（pt）。
    skip_pages は S0 で読まない頁（画像だけなど）。s0_truth（S0 の唯一の正）を渡すと 1-3 図の分け方も行う。
    戻り値 {pages, questions, records, review, review_ai, synonyms, summary}"""
    db = synonyms if synonyms is not None else load_synonyms()
    s0_numbers = s0_numbers or {}
    tag = sha[:12]
    questions: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    skip = set(skip_pages)
    page_numbers = sorted(p for p in words_by_page if p not in skip)
    # 1-1: 図面リストの頁を先に見つけて、図番 → 図名の表にする
    titles = {p: read_title_block(words_by_page[p], sizes[p], synonyms=db) for p in page_numbers}
    drawing_list: dict[str, str] = {}
    for p in page_numbers:
        if re.search(r"図面(リスト|目録|一覧)", norm(titles[p]["図名"])):
            drawing_list.update(parse_drawing_list(words_by_page[p], sizes[p]))
    if drawing_list:
        for p in page_numbers:
            if titles[p]["図名の出どころ"] != "表題欄":
                again = read_title_block(words_by_page[p], sizes[p], drawing_list=drawing_list, synonyms=db)
                if again["図名の出どころ"] == "図面リスト":
                    titles[p] = again
    pages: list[dict[str, Any]] = []
    for p in page_numbers:
        title = titles[p]
        label = f"{name}#p{p}"
        base = f"S1-{tag}-p{p}"
        depends = [s0_numbers[p]] if p in s0_numbers else []
        row = {"page": p, **{k: title[k] for k in ("図名", "図名の出どころ", "図番", "日付", "版", "縮尺の表記")},
               "役目": None, "役目の状態": "不明", "役目の出どころ": None, "役目の理由": None, "中身の確かめ": None,
               "階": [], "支える柱": [], "Q2": None, "使う": True}
        source = {"表題欄": "文字", "図面リスト": "リスト"}.get(title["図名の出どころ"], "文字")
        records.append(record(f"{base}-title", f"{label} の表題", {k: title[k] for k in ("図名", "図番", "日付", "版", "縮尺の表記")},
                              "確定" if title["図名の出どころ"] in ("表題欄", "図面リスト") else ("仮" if title["図名"] else "不明"),
                              source, ["D24"],
                              f"図名は{title['図名の出どころ']}から" if title["図名"] else "表題欄にも頁の中にも図名が見つからない",
                              label, check="通った" if title["図名"] else "通らない", depends=depends))
        hit = lookup_role(title["図名"], db)
        if hit:
            check = content_check(hit["役目"], words_by_page[p])
            row["中身の確かめ"] = check
            if check["通った"] is False:
                row["役目の理由"] = f"辞書では {hit['役目']} だが中身の形と食い違う（{check['理由']}）"
            else:
                state = "確定" if hit["状態"] == "確定" and title["図名の出どころ"] in ("表題欄", "図面リスト") else "仮"
                row.update({"役目": hit["役目"], "役目の状態": state, "役目の出どころ": "辞書",
                            "役目の理由": f"「{hit['言い回し']}」（{hit['照らし方']}・{hit['状態']}の行）で引けた"})
        pages.append(row)
    # 1-6: 辞書に無い・食い違う頁は Q2（判断する役）。答えは図番の並びと照らす
    ai_calls = 0
    q2_pages = [row for row in pages if row["役目"] is None]
    decided_by_stem: dict[str, list[str]] = {}
    for row in pages:
        if row["役目"]:
            decided_by_stem.setdefault(stem(row["図名"]), []).append(row["役目"])
    for row in q2_pages:
        if judge is None:
            row["Q2"] = "呼んでいない"
            continue
        request = {"型": "Q2", "役": "判断する役", "問い": Q2_PROMPT, "選択肢": list(Q2_CHOICES), "頁": row["page"],
                   "図名": row["図名"], "表題欄の範囲": titles[row["page"]]["表題欄の範囲"], "見せる物": "表題欄の切り出しと頁全体の縮小図"}
        answer = judge(request)
        ai_calls += 1
        row["Q2"] = answer
        role = (answer or {}).get("役目")
        if role not in Q2_CHOICES or role == "不明":
            row["役目の理由"] = f"Q2 の答えが「{role}」（判断する役も決められない）"
            continue
        same = decided_by_stem.get(stem(row["図名"])) if row["図名"] else None
        if same and role not in same:
            row["役目の理由"] = f"Q2 の答え {role} は、同じ図名の並び（{stem(row['図名'])}）の役目 {same[0]} と食い違う"
            continue
        row.update({"役目": role, "役目の状態": "仮", "役目の出どころ": "AI:Q2",
                    "役目の理由": f"Q2 の答え（{(answer or {}).get('根拠') or '根拠なし'}）"})
        if row["図名"]:
            decided_by_stem.setdefault(stem(row["図名"]), []).append(role)
            add_candidate(db, row["図名"], role, name)
    # 1-5: 版
    versions = choose_versions(pages)
    for row in pages:
        row["使う"] = row["page"] in versions["使う"]
    for dropped in versions["外した"]:
        records.append(record(f"S1-{tag}-p{dropped['page']}-version", f"{name}#p{dropped['page']} の版", "古い版（読まない）",
                              "確定", "文字", ["D27"], dropped["理由"], f"{name}#p{dropped['page']}", check="通った"))
    for item in versions["聞く"]:
        q = question(f"Q-S1-{tag}-ver-{norm(item['図番'])}", "版", f"図番 {item['図番']}",
                     f"図番 {item['図番']} の図面が {len(item['頁'])} 枚あります（頁 {item['頁']}）。どれが最新ですか",
                     "改訂の日付も版の記号も比べられない（D27）", candidates=item["頁"], stops="この図番の頁")
        questions.append(q)
        for page in item["頁"]:
            records.append(record(f"S1-{tag}-p{page}-version", f"{name}#p{page} の版", None, "不明", "文字", ["D27"],
                                  "同じ図番の頁があり、どれが最新か比べられない", f"{name}#p{page}", check="通らない",
                                  question=q["番号"]))
    # 1-4: 階（伏図だけ）
    top = None
    for row in pages:
        if row["役目"] in PLAN_ROLES:
            row["階"] = floors_of(row["図名"], db)
            if row["役目"] == "基礎伏図" and not row["階"]:
                row["階"] = ["基礎"]
    numbers = [int(m.group(1)) for row in pages for f in row["階"] if (m := re.fullmatch(r"(\d+)階", f))]
    top = max(numbers) if numbers else None
    plan_rows = [row for row in pages if row["役目"] in PLAN_ROLES]
    for index, row in enumerate(plan_rows):
        label = f"{name}#p{row['page']}"
        base = f"S1-{tag}-p{row['page']}"
        if row["階"]:
            row["支える柱"] = [supporting_columns(f, top) for f in row["階"]]
            records.append(record(f"{base}-floor", f"{label} の階", {"床の階": row["階"], "支える柱": row["支える柱"]},
                                  "確定" if row["役目の状態"] == "確定" else "仮", "文字", ["D26", "D24"],
                                  f"図名「{row['図名']}」の階の言い回しを辞書で引いた（柱の位置との照らしは S2 の後）",
                                  label, check="未", depends=[f"{base}-role"]))
            continue
        neighbors = [r["階"][-1] for r in plan_rows[max(index - 1, 0):index + 2] if r is not row and r["階"]]
        q = question(f"Q-{base}-floor", "階", label, f"{label}（{row['図名']}）は何階の床の伏図ですか",
                     "図名に階の言い回しが無い（階を取り違えると柱の高さと梁の控除が 1 階ずつずれるので仮にしない）",
                     candidates=neighbors, stops="この頁の部材")
        questions.append(q)
        records.append(record(f"{base}-floor", f"{label} の階", None, "不明", "文字", ["D26"],
                              "図名に階の言い回しが無い（図番の並びの前後の階を候補にして人に聞く）", label, check="通らない",
                              depends=[f"{base}-role"], question=q["番号"]))
    # 役目の記録と人への問い（1-6 の ③）
    for row in pages:
        label = f"{name}#p{row['page']}"
        base = f"S1-{tag}-p{row['page']}"
        if row["役目"]:
            check = row["中身の確かめ"]
            records.append(record(f"{base}-role", f"{label} の役目", row["役目"], row["役目の状態"],
                                  "AI:Q2" if row["役目の出どころ"] == "AI:Q2" else ("リスト" if row["図名の出どころ"] == "図面リスト" else "文字"),
                                  ["D24"] + (["D14", "D18"] if row["役目の出どころ"] == "AI:Q2" else []), row["役目の理由"], label,
                                  check="通った" if (check or {}).get("通った") else ("未" if not check or check["通った"] is None else "通らない"),
                                  depends=[f"{base}-title"], ai_answer=row["Q2"] if isinstance(row["Q2"], dict) else None))
            continue
        reason = row["役目の理由"] or ("図名が辞書に無い（Q2 はこの回は呼んでいない）" if row["Q2"] == "呼んでいない"
                                     else "図名が見つからない")
        if row["図名"] is None and row["Q2"] == "呼んでいない":
            reason = "表題欄にも頁の中にも図名が無い（Q2 はこの回は呼んでいない）"
        q = question(f"Q-{base}-role", "頁の役目", label,
                     f"{label}" + (f"（図名「{row['図名']}」）" if row["図名"] else "") + " はどの図ですか", reason,
                     candidates=Q2_CHOICES[:-1], stops="この頁")
        questions.append(q)
        records.append(record(f"{base}-role", f"{label} の役目", None, "不明", "人", ["D24"], reason, label,
                              check="通らない", depends=[f"{base}-title"], question=q["番号"],
                              ai_answer=row["Q2"] if isinstance(row["Q2"], dict) else None))
    # 1-3: 図の分け方（S0 の唯一の正がある時。型枠に関係しない頁と古い版の頁の図は読まないので確かめない）
    figure_counts: dict[str, int] | None = None
    if s0_truth is not None:
        truth_pages = {pt["page"]: pt for pt in s0_truth.get("pages") or []}
        figure_counts = {"全部": 0, "読む頁の図": 0, "外したキープラン": 0, "そろう": 0, "そろわない": 0,
                         "寸法の組が少ない": 0, "縮尺 確定": 0, "縮尺の要らない図": 0, "縮尺 仮（表題欄）": 0, "縮尺 不明": 0,
                         "境目を聞く頁": 0}
        for row in pages:
            page_truth = truth_pages.get(row["page"])
            if not page_truth or page_truth.get("unread") or page_truth.get("error"):
                row["図"] = []
                continue
            figure_counts["全部"] += len(page_truth.get("figures") or [])
            if row["役目"] == NOT_READ or not row["使う"]:
                row["図"] = []
                continue
            split = split_figures(page_truth, row, name, tag)
            row["図"] = split["figures"]
            questions.extend(split["questions"])
            records.extend(split["records"])
            figure_counts["境目を聞く頁"] += sum(1 for q in split["questions"] if q["番号"].endswith(f"p{row['page']}-split"))
            for item in split["figures"]:
                figure_counts["読む頁の図"] += 1
                if not item["読む"]:
                    figure_counts["外したキープラン"] += 1
                    continue
                figure_counts[item["そろい"]] += 1
                state = item["縮尺の状態"]
                key = "縮尺 仮（表題欄）" if state == "仮" else (
                    ("縮尺の要らない図" if "縮尺の要らない" in str(item["縮尺の出どころ"]) else "縮尺 確定")
                    if state == "確定" else "縮尺 不明")
                figure_counts[key] += 1
    # 1-7: 審査（1-門 の数も見せる）
    facts = review_facts(pages)
    gate = exit_gate(pages, min_ratio=exit_min_ratio, max_open=exit_max_open)
    review_ai: list[dict[str, Any]] = []
    if reviewer is not None:
        table = [{k: row[k] for k in ("page", "図名", "図番", "役目", "役目の状態", "階", "使う")} for row in pages]
        answer = reviewer({"型": "Q12", "役": "審査役", "問い": Q12_PROMPT, "表": table,
                           "門の数": {k: gate[k] for k in ("条件", "決まった", "全部", "割合", "仮", "人に聞く", "手拾い")}})
        ai_calls += 1
        kinds = {f["何"] for f in facts}
        for point in (answer or {}).get("ありえない", []):
            ok = point.get("合わない相手") in kinds
            review_ai.append({**point, "確かめ": "通った" if ok else "未"})
            if not ok:
                questions.append(question(f"Q-S1-{tag}-review-{len(review_ai)}", "審査", f"{name} の頁の役目",
                                          f"審査役の指摘（数で確かめられない）: {point.get('行')}・{point.get('数字')}・"
                                          f"{point.get('合わない相手')}・{point.get('理由')}。図面を確かめてください",
                                          "プログラムの数の確かめに当たらない指摘は捨てずに人へ（1-7 の ②）", stops="なし"))
    for index, fact in enumerate(facts, 1):
        q = question(f"Q-S1-{tag}-review-f{index}", "審査", f"{name} の{fact['行']}",
                     f"{fact['何']}: {fact['行']}（{fact['数字']}）。{fact['理由']}。図面が抜けていないか確かめてください",
                     "プログラムが頁の役目の表を数えた（D6）", stops="なし（ほかの頁は進める）")
        questions.append(q)
        records.append(record(f"S1-{tag}-review-f{index}", f"{name} の{fact['何']}（{fact['行']}）", fact["数字"], "確定",
                              "文字", ["D6", "D38"], fact["理由"], f"{name}（全体）", check="通らない", question=q["番号"]))
    records.append(record(f"S1-{tag}-gate", f"{name} の S1 の出口の門", {k: v for k, v in gate.items() if k != "理由"},
                          "確定", "文字", ["D55", "D16"], gate["理由"], f"{name}（全体）",
                          check="通った" if gate["進める"] else "通らない",
                          depends=[f"S1-{tag}-p{row['page']}-role" for row in pages]))
    decided = [row for row in pages if row["役目"]]
    summary = {"file": name, "pages": len(page_numbers), "roles_decided": len(decided),
               "roles_confirmed": sum(1 for row in decided if row["役目の状態"] == "確定"),
               "roles_provisional": sum(1 for row in decided if row["役目の状態"] == "仮"),
               "to_human": sum(1 for row in pages if not row["役目"]), "q2_pages": len(q2_pages), "ai_calls": ai_calls,
               "names_from": {k: sum(1 for row in pages if row["図名の出どころ"] == k)
                              for k in ("表題欄", "図面リスト", "頁の端の一番大きい図名", "頁の中の一番大きい図名", None)},
               "plans": len(plan_rows), "plans_with_floor": sum(1 for row in plan_rows if row["階"]),
               "versions_dropped": len(versions["外した"]), "versions_asked": len(versions["聞く"]),
               "review_findings": len(facts), "questions": len(questions),
               "gate": {k: gate[k] for k in ("決まった", "全部", "割合", "仮", "人に聞く", "進める", "原因の候補")},
               "roles": {role: sum(1 for row in decided if row["役目"] == role) for role in Q2_CHOICES[:-1]},
               "figures": figure_counts}
    summary["names_from"] = {str(k): v for k, v in summary["names_from"].items()}
    return {"version": VERSION, "pages": pages, "questions": questions, "records": records, "review": facts, "gate": gate,
            "review_ai": review_ai, "synonyms": db, "drawing_list": drawing_list, "summary": summary}
