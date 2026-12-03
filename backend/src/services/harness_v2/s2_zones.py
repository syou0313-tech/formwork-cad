"""読取のハーネス v2 の S2 土台のうち、工区（2-6〜2-9）。設計書 v2.63 の steps.json。

| 手 | やること | 決まり | 通常でない時 | それも無い時 |
|---|---|---|---|---|
| 2-6 工区の候補 | 判断する役に Q4 で工区の境の通り芯を選ばせる（工区図・注記・通り芯の名前の一覧）。確かめは名前が台帳にある | D7 | 工区図も工区の注記も無い時は「工区は 1 つ（全体）」を候補にして 2-7 で確かめる | 止めて人に聞く |
| 2-7 工区を確かめる | 「工区は {境の通り芯} で分かれていそう。合っている？」をボタンで確かめてもらう。同じ画面で「境の上の部材は {工区} に入れる」も決めてもらう | D7・D29 | （この手が人の確かめ） | 起きない（答えが来ない時は D20） |
| 2-8 工区の境に載る部材 | 境の通り芯の上に載る梁・壁・柱は、2-7 で決めた片方の工区だけで拾う。半分ずつには分けない。どちらで拾ったかを記録に残す | D29 | 2-7 で決めた既定の工区に入れる。既定も決まっていなければ止めて人に聞く（工区は土台・D9） | 止めて人に聞く |
| 2-9 範囲外を外す | 工区の外にしか無い図・部材を外す。外した物を記録に残す | D4 | 工区の外か内か分からない部材（境をまたぐ大きな部材）は、両方の候補にして 8-4 で確かめる | 止めて人に聞く |

Q4 の答えの後は after.json（D54）: ① 形の検査 → 形が壊れたら ② 同じ問いを 1 回だけ投げ直す（それも壊れたら不明）→
③ 確かめ（境の通り芯の名前が台帳にあるか・両側の工区の名前が 2 つか）→ 通らなければ ⑦ 読み直し Q11 を 1 回 →
それでも通らなければ「工区は 1 つ（全体）」を候補にして人に確かめる。④ AI の答えは候補（人が確かめたら確定）で、
AI の答えだけでは工区を決めない（D7）。

作りの決め（設計書に書いていない所・decided.md に残す）:
- Q4 に掛ける物: S1 で役目が「工区図」の頁（頁の全部の文字）と、図の中の文字に「工区」がある図（その行と前後 2 行の段落）。
  1 つの頁・図につき 1 問。
- 両側の向き: Q4 の答えの「両側」は [境より番号の小さい側, 番号の大きい側] として候補にし、2-7 で人が確かめる
  （違えば「どれでもない」で打ち込み直す）。
- 拾う工区: 決定 24（人が自分の工区を選ぶ・契約の事実）に合わせ、2-7 の同じ画面で「拾う工区」も選んでもらう。
  2-9 の「範囲外」は拾う工区の外。
- 境の上とみる離れ: 2-5 と同じ 20 mm（同じ通り芯の位置が図ごとに合うとみる幅）。
- 図の範囲は、図の通り芯（2-5 で重ねた時に使った名前）の建物の位置の広がりで見る（丸・寸法の文字は境の外へはみ出すので
  線の外形で見ない）。位置の決まっていない図（縮尺待ち・止めて聞く・符号で結ぶ・重ねない）は外さず、範囲を「分からない」
  として数える。
- 部材の形（S4 から渡す口）: {番号, 種類, 点: [[x, y], …]}（建物の座標 mm）。柱は点 1 つ、梁・壁は両端。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any, Callable, Iterable

from src.services.harness_v2 import ai_roles
from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s2_grid as grid
from src.services.harness_v2 import s2_overlay as ov

VERSION = "harness-v2-s2-zones-1"   # 1: 2-6 工区の候補（Q4）・2-7 工区を確かめる（人）・2-8 境に載る部材・2-9 範囲外を外す
STAGE = grid.STAGE
KIND = "工区"
INPUT_OF = {"2-6": "I3", "2-7": "I3", "2-8": "I3", "2-9": "I3"}   # inputs.json の steps
_Q4 = json.loads((Path(__file__).with_name("prompts") / "Q4.json").read_text(encoding="utf-8"))
Q4_PROMPT = _Q4["prompt"]
ZONE_ROLE = "工区図"           # S1 の役目（Q2 の選択肢）
ZONE_WORD = "工区"
WHOLE = "全体"                # 工区が 1 つの時の工区の名前
NOT_ON_GRID = "通り芯に無い"   # Q4 の答え: 境が通り芯の上に無い
NOT_WRITTEN = "書かれていない"  # Q4 の答え: 工区の事が書かれていない
NONE_OF_THESE = "どれでもない"  # I3 の「どれでもない」（押すと I4 の欄が開く）
ON_LINE_TOL_MM = ov.OVERLAY_TOL_MM   # 境の通り芯の上とみる離れ（実寸 mm・2-5 と同じ）
PARAGRAPH_LINES = 2           # 注記の段落: 「工区」の行の前後に足す行の数
CONFIRM_NUMBER = "Q-S2-zone"  # 2-7 の問いの番号（案件に 1 つ）
AXIS_INDEX = {"X": 0, "Y": 1}


def question(number: str, step: str, target: str, ask: str, reason: str, candidates: Iterable[Any] = (),
             stops: str = "") -> dict[str, Any]:
    out = s0.question(number, KIND, target, ask, reason, candidates, stops)
    out.update({"段": STAGE, "手": step, "入力の型": INPUT_OF[step]})
    return out


# ---------------------------------------------------------------------------------------------
# 通り芯の台帳（2-5 の建物の座標）
# ---------------------------------------------------------------------------------------------

def ledger(overlaid: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """通り芯の名前 → {軸, 系, 位置（建物の座標 mm・つながらなければ None）, 状態}"""
    out: dict[str, dict[str, Any]] = {}
    for (axis, series), b in (overlaid.get("building") or {}).items():
        for name, v in b["位置"].items():
            out[name] = {"軸": axis, "系": series, "位置": v.get("位置"), "状態": v.get("状態")}
    return out


def _names(book: dict[str, dict[str, Any]]) -> list[str]:
    return sorted(book, key=lambda n: (book[n]["軸"], book[n]["系"], ov._rank(n)))


# ---------------------------------------------------------------------------------------------
# 2-6 工区の候補（Q4）
# ---------------------------------------------------------------------------------------------

def _reading_order(texts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def key(t: dict[str, Any]) -> tuple[float, float]:
        b = t.get("bbox_mm") or [0, 0, 0, 0]
        return (round((b[1] + b[3]) / 2, 0), b[0])
    return sorted(texts, key=key)


def _same_column(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """同じ段の行か（横の範囲が重なる）。段組みの注記で隣の段の行を段落に混ぜない"""
    ba, bb = a.get("bbox_mm") or [0, 0, 0, 0], b.get("bbox_mm") or [0, 0, 0, 0]
    return ba[0] < bb[2] and bb[0] < ba[2]


def zone_sources(pages: Iterable[dict[str, Any]], s1_rows: Iterable[dict[str, Any]] = ()) -> list[dict[str, Any]]:
    """Q4 に掛ける物（Q4.json の when）: S1 の役目が工区図の頁と、文字に「工区」がある図（注記の段落）。
    pages は S0 の唯一の正の頁（{page, figures}）"""
    zone_pages = {r.get("page") for r in s1_rows if r.get("役目") == ZONE_ROLE}
    out: list[dict[str, Any]] = []
    for page in pages:
        label = f"p{page.get('page')}"
        figures = page.get("figures") or []
        if page.get("page") in zone_pages:
            lines = [t["text"] for f in figures for t in _reading_order((f.get("data") or {}).get("texts") or [])]
            out.append({"番号": f"{label}-zone-plan", "種類": ZONE_ROLE, "頁": label, "図": [f.get("number") for f in figures],
                        "見せる": "工区図の頁（頁全体）", "文字": lines})
            continue
        for f in figures:
            texts = _reading_order((f.get("data") or {}).get("texts") or [])
            hits = [i for i, t in enumerate(texts) if ZONE_WORD in str(t.get("text") or "")]
            if not hits:
                continue
            keep: list[int] = []
            for i in hits:
                column = [j for j in range(len(texts)) if _same_column(texts[j], texts[i])]
                at = column.index(i)
                for j in column[max(0, at - PARAGRAPH_LINES):at + PARAGRAPH_LINES + 1]:
                    if j not in keep:
                        keep.append(j)
            keep.sort()
            k, _, _ = grid.data_scale(f)
            paragraph = s0._union([[v / k for v in texts[j]["bbox_mm"]] for j in keep])
            x0, y0, x1, y1 = paragraph
            margin = ai_roles.REREAD_CROP_MARGIN
            wide = (x0 - (x1 - x0) * margin, y0 - (y1 - y0) * margin,
                    x1 + (x1 - x0) * margin, y1 + (y1 - y0) * margin)
            widened = s0._words_in(grid.figure_raw(f).words, wide)
            out.append({"番号": f"{f.get('number')}-zone-note", "種類": "注記", "頁": label, "図": [f.get("number")],
                        "見せる": "注記の段落（「工区」の行と同じ段の前後の行）", "文字": [texts[j]["text"] for j in keep],
                        "bbox_mm": [texts[i]["bbox_mm"] for i in hits],
                        "広げた文字": [t["text"] for t in widened], "範囲_紙pt": paragraph, "広げた範囲_紙pt": wide})
    return out


def _ask(judge: Callable[[dict[str, Any]], Any], request: dict[str, Any]) -> Any:
    try:
        answer = judge(request)
    except Exception as exc:  # noqa: BLE001
        return {"境": [], "根拠": f"判断する役を呼べない（{type(exc).__name__}: {exc}）", "呼べない": True}
    if isinstance(answer, dict) and isinstance(answer.get("境"), str) and answer["境"].strip() == NOT_WRITTEN:
        answer = {**answer, "境": []}   # 問いの文どおりの「書かれていない」は、境の空の並びと同じ
    return answer


def check_q4(answer: dict[str, Any], names: Iterable[str]) -> str | None:
    """Q4 の確かめ（③）: 境の通り芯の名前が台帳にある（か「通り芯に無い」）・両側の工区の名前が 2 つで別の物"""
    book = set(names)
    for b in answer["境"]:
        g = b["通り芯"].strip()
        if g != NOT_ON_GRID and g not in book:
            return f"境の通り芯「{g}」が通り芯の台帳に無い"
        sides = [s.strip() for s in b["両側"]]
        if not all(sides) or sides[0] == sides[1]:
            return f"境 {g} の両側の工区の名前が 2 つの別の名前でない（{sides}）"
    return None


def ask_q4(judge: Callable[[dict[str, Any]], Any] | None, request: dict[str, Any], names: list[str]) -> dict[str, Any]:
    """Q4 と答えの後（after.json・D54）。戻り値 {結果（通った／書かれていない／不明／通らない／呼んでいない）, 境, 答え, 試行,
    呼んだ回数, 出どころ}"""
    if judge is None:
        return {"結果": "呼んでいない", "境": [], "答え": None, "試行": [], "呼んだ回数": 0, "出どころ": None}
    tries: list[dict[str, Any]] = []
    calls = 0

    def one(req: dict[str, Any], qid: str) -> tuple[Any, str | None]:
        nonlocal calls
        answer = _ask(judge, req)
        calls += 1
        problem = None if (isinstance(answer, dict) and answer.get("呼べない")) else ai_roles.shape_problem("Q4", answer)
        tries.append({"型": qid, "番号": req["番号"], "試行": req.get("試行", 1), "答え": answer, "形": problem or "通った"})
        if problem and not getattr(judge, "checks_shape", False):
            answer = _ask(judge, {**req, "試行": 2})
            calls += 1
            problem = ai_roles.shape_problem("Q4", answer)
            tries.append({"型": qid, "番号": req["番号"], "試行": 2, "答え": answer, "形": problem or "通った"})
        return answer, problem

    def verdict(answer: Any, problem: str | None) -> tuple[str, str | None]:
        if problem or (isinstance(answer, dict) and answer.get("呼べない")):
            return "不明", problem or answer.get("根拠")
        if not answer["境"]:
            return "書かれていない", None
        bad = check_q4(answer, names)
        return ("通らない", bad) if bad else ("通った", None)

    answer, problem = one({k: v for k, v in request.items() if k != "広げた文字"}, "Q4")
    result, why = verdict(answer, problem)
    source = "AI:Q4"
    verify = getattr(judge, "verify", None)
    if verify and not problem:
        verify(request, answer, "通った" if result == "書かれていない" else result, why)
    if result == "通らない":
        again_req = {**request, "型": "Q11", "元の型": "Q4", "番号": request["番号"].replace("Q4-", "Q11-", 1),
                     "読み直し": True, "試行": 1,
                     "文字": request.get("広げた文字", request["文字"]),
                     "切り出し_pt": request.get("広げた範囲_紙pt"),
                     "見せる物": "工区図か注記の段落を広げた物と通り芯の名前の一覧（前の答えは見せない）"}
        again, problem2 = one(again_req, "Q11")
        result2, why2 = verdict(again, problem2)
        matched = result2 in ("通った", "書かれていない")
        if verify and not problem2:
            matched = verify(again_req, again, "通った" if matched else result2, why2) == "通った"
        if matched:
            result, why, answer, source = result2, why2, again, "AI:Q11"
    bounds = []
    if result == "通った":
        for b in answer["境"]:
            bounds.append({"通り芯": b["通り芯"].strip(), "両側": [s.strip() for s in b["両側"]]})
    return {"結果": result, "理由": why, "境": bounds, "答え": answer, "試行": tries, "呼んだ回数": calls,
            "出どころ": source if result in ("通った", "書かれていない") else None}


def _candidate(bounds: list[dict[str, Any]], book: dict[str, dict[str, Any]], source: str, reason: str,
               from_: list[str]) -> dict[str, Any]:
    out_bounds = []
    for b in bounds:
        g = book.get(b["通り芯"]) or {}
        out_bounds.append({"通り芯": b["通り芯"], "軸": g.get("軸", b.get("軸")), "位置_mm": g.get("位置", b.get("位置_mm")),
                           "両側": list(b["両側"]),
                           "向き": "両側は [番号の小さい側, 番号の大きい側]（仮・2-7 で人が確かめる）"})
    zones: list[str] = []
    for b in out_bounds:
        for s in b["両側"]:
            if s not in zones:
                zones.append(s)
    return {"境": out_bounds, "工区": zones or [WHOLE], "出どころ": source, "理由": reason, "根拠": from_}


def _label(c: dict[str, Any]) -> str:
    if not c["境"]:
        return f"工区は 1 つ（{WHOLE}）"
    return "・".join(f"{b['通り芯']} で分かれる（番号の小さい側 {b['両側'][0]}・大きい側 {b['両側'][1]}）" for b in c["境"])


def zone_candidates(sources: list[dict[str, Any]], overlaid: dict[str, Any],
                    judge: Callable[[dict[str, Any]], Any] | None = None) -> dict[str, Any]:
    """2-6。sources は zone_sources、overlaid は 2-5 の overlay の結果。戻り値 {候補, ai, records, 台帳, summary}"""
    book = ledger(overlaid)
    names = _names(book)
    ai: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    candidates: list[dict[str, Any]] = []
    seen: set[tuple] = set()
    off_grid: list[dict[str, Any]] = []
    not_asked = 0
    for src in sources:
        number = f"Q4-{src['番号']}"
        request = {"型": "Q4", "番号": number, "役": "判断する役", "問い": Q4_PROMPT, "見せる物": src["見せる"],
                   "文字": src["文字"], "頁": src["頁"], "選択肢": names, "試行": 1,
                   "広げた文字": src.get("広げた文字", src["文字"]),
                   "図": "・".join(str(n) for n in src.get("図", ()) if n is not None),
                   "切り出し_pt": src.get("範囲_紙pt"), "広げた範囲_紙pt": src.get("広げた範囲_紙pt")}
        got = ask_q4(judge, request, names)
        if got["呼んだ回数"]:
            ai.append({"番号": number, "型": "Q4", "依頼": {k: v for k, v in request.items() if k != "問い"},
                       "試行": got["試行"], "結果": got["結果"]})
        if got["結果"] == "呼んでいない":
            not_asked += 1
        on_grid = [b for b in got["境"] if b["通り芯"] != NOT_ON_GRID]
        off = [b for b in got["境"] if b["通り芯"] == NOT_ON_GRID]
        off_grid += [{**b, "根拠": src["番号"]} for b in off]
        state = {"通った": "仮", "書かれていない": "確定"}.get(got["結果"], "不明")
        records.append(grid.record(
            f"S2-{src['番号']}", f"{src['頁']} の{src['種類']}に書かれた工区の境",
            {"結果": got["結果"], "境": got["境"], "見せた文字": src["文字"]}, state,
            got["出どころ"] or ("文字" if got["結果"] == "呼んでいない" else "AI:Q4"), ["D7", "D54", "D16"],
            {"通った": "Q4 の答えの境の通り芯が台帳にある。候補で、人が確かめたら確定（D7）",
             "書かれていない": "判断する役が工区の事は書かれていないと答えた",
             "呼んでいない": "判断する役に聞いていない（AI を使わない流し）。工区は未読で、図に書かれていないとは言わない",
             }.get(got["結果"], f"Q4 の答えが確かめを通らない（{got.get('理由')}）。全体を候補にして人に確かめる"),
            src["頁"], check={"通った": "通った", "通らない": "通らない"}.get(got["結果"], "未"),
            depends=[f"S2-building-{book[b['通り芯']]['軸']}-{book[b['通り芯']]['系'] or 'name'}" for b in on_grid],
            question=number if got["呼んだ回数"] else None, ai_answer=got["答え"]))
        if on_grid:
            key = tuple((b["通り芯"], tuple(b["両側"])) for b in on_grid)
            if key not in seen:
                seen.add(key)
                candidates.append(_candidate(on_grid, book, got["出どころ"],
                                             f"{src['頁']} の{src['種類']}から判断する役が選んだ（Q4・候補）", [f"S2-{src['番号']}"]))
            else:
                next(c for c in candidates if tuple((b["通り芯"], tuple(b["両側"])) for b in c["境"]) == key)["根拠"]\
                    .append(f"S2-{src['番号']}")
    if not sources:
        why = "工区図も工区の注記も無い（2-6 の通常でない時）"
    elif not_asked == len(sources):
        why = "工区の文字はあるが判断する役に聞いていない（未読）"
    elif candidates:
        why = "判断する役の候補が人に否まれた時の受け皿"
    else:
        why = "工区の注記はあるが、通り芯の上の境が読めない（書かれていない・確かめが通らない・通り芯に無い）"
    candidates.append(_candidate([], book, "決まり", f"工区は 1 つ（{WHOLE}）: {why}", [f"S2-{src['番号']}" for src in sources]))
    summary = {"工区の資料": len(sources), "工区図の頁": sum(1 for s in sources if s["種類"] == ZONE_ROLE),
               "AI に聞いた回数": sum(len(a["試行"]) for a in ai), "AI に聞かなかった資料": not_asked,
               "境の候補": sum(1 for c in candidates if c["境"]), "通り芯に無い境": len(off_grid),
               "通り芯の台帳": len(names)}
    meanings = [{"種類": "工区", "言い回し": row["値"]["見せた文字"], "境": row["値"]["境"],
                 "状態": "候補", "根拠の記録": row["番号"]} for row in records if row["値"]["境"]]
    return {"候補": candidates, "辞書の候補": meanings, "通り芯に無い境": off_grid, "ai": ai, "records": records, "台帳": book,
            "summary": summary}


# ---------------------------------------------------------------------------------------------
# 2-7 工区を確かめる（人）
# ---------------------------------------------------------------------------------------------

def confirm_question(found: dict[str, Any]) -> dict[str, Any]:
    """2-7 の問い（I3: 候補のボタン＋「どれでもない」）。同じ画面で「拾う工区」と「境の上の部材を入れる工区」も選ぶ"""
    candidates = found["候補"]
    first = candidates[0]
    if first["境"]:
        ask = (f"工区は {'・'.join(b['通り芯'] for b in first['境'])} で分かれていそう。合っている？"
               f"（{_label(first)}）")
    else:
        ask = f"工区は 1 つ（{WHOLE}）でよさそう。合っている？"
    off = found.get("通り芯に無い境") or []
    if off:
        ask += f"（通り芯の上に無い境が {len(off)} 件書かれていました。通り芯で打ち込めない時は手で範囲を決めます）"
    q = question(CONFIRM_NUMBER, "2-7", "案件の工区", ask,
                 "工区は契約の範囲で、図面だけでは決まらない事がある。AI の候補は人が確かめて決める（D7・決定 24）",
                 candidates=[_label(c) for c in candidates] + [NONE_OF_THESE],
                 stops="工区に頼る全部（範囲・境の部材・数量）")
    q.update({"候補の中身": candidates,
              "同じ画面の問い": [
                  {"欄": "拾う工区", "問い": "この案件で拾う工区を選んでください（契約の範囲）", "候補": "選んだ候補の工区",
                   "既定": "工区が 1 つなら その工区"},
                  {"欄": "境の部材", "問い": "境の上の部材は {工区} に入れる", "候補": "選んだ候補の工区",
                   "既定": "なし（境のある時は選ぶ・D29）"}],
              "どれでもない時": "境の通り芯と両側の工区名を入力。通り芯の外なら軸と建物の座標 mm を入力（I4・I1）",
              "辞書の候補": found.get("辞書の候補", [])})
    return q


def answer_zone(question_: dict[str, Any], answer: dict[str, Any], book: dict[str, dict[str, Any]],
                who: str = "人") -> dict[str, Any]:
    """2-7 の答えで工区を決める（D59: 出どころは人）。answer は {選んだ: 候補の番号（0 から）か「どれでもない」,
    境: [{通り芯, 両側}]（どれでもない時）, 拾う工区: [名前], 境の部材: 名前}。答えが形に合わない時は決めずに
    {"結果": "打ち直し", "理由"} を返す（黙って止めない・問いは開いたまま）"""
    candidates = question_["候補の中身"]
    chosen = answer.get("選んだ")
    if chosen == NONE_OF_THESE:
        bounds = answer.get("境") or []
        if not isinstance(bounds, list) or any(not isinstance(b, dict) or not isinstance(b.get("通り芯"), str)
                                               or not isinstance(b.get("両側"), list) or len(b["両側"]) != 2
                                               or not all(isinstance(name, str) and name.strip() for name in b["両側"])
                                               for b in bounds):
            return {"結果": "打ち直し", "理由": "境と両側の工区名を入力してください"}
        bad = check_q4({"境": bounds}, book)
        if bad:
            return {"結果": "打ち直し", "理由": bad}
        if any(b["通り芯"] == NOT_ON_GRID and
               (b.get("軸") not in ("X", "Y") or type(b.get("位置_mm")) not in (int, float)
                or not math.isfinite(b["位置_mm"])) for b in bounds):
            return {"結果": "打ち直し", "理由": "通り芯に無い境は建物の軸と位置 mm を入力してください"}
        cand = _candidate([{**b, "通り芯": b["通り芯"].strip(), "両側": [name.strip() for name in b["両側"]]}
                           for b in bounds], book, "人", "人が打ち込んだ", [])
    elif isinstance(chosen, int) and 0 <= chosen < len(candidates):
        cand = candidates[chosen]
    else:
        return {"結果": "打ち直し", "理由": f"選んだ候補「{chosen}」が候補に無い"}
    zones = cand["工区"]
    picked = answer.get("拾う工区") or (zones if len(zones) == 1 else [])
    if not picked or any(z not in zones for z in picked):
        return {"結果": "打ち直し", "理由": f"拾う工区は {zones} から選ぶ"}
    edge = answer.get("境の部材")
    if cand["境"] and edge not in zones:
        return {"結果": "打ち直し", "理由": f"境の上の部材を入れる工区を {zones} から選ぶ（D29）"}
    zone = {"状態": "確定", "出どころ": who, "境": cand["境"], "工区": zones, "拾う工区": list(picked),
            "境の部材": edge if cand["境"] else zones[0], "選んだ候補": chosen}
    rec = grid.record("S2-zone", "案件の工区", zone, "確定", "人", ["D7", "D29", "D59", "D16"],
                      f"2-7 で人が確かめた（{_label(cand)}・拾う工区 {'・'.join(picked)}）", None, check="通った",
                      depends=[r for r in cand.get("根拠") or []], question=question_["番号"])
    confirmed = [{**row, "状態": "確定", "確認した人": who} for row in question_.get("辞書の候補", [])
                 if row["根拠の記録"] in cand["根拠"]]
    return {"結果": "決まった", "工区": zone, "record": rec, "辞書": confirmed}


# ---------------------------------------------------------------------------------------------
# 工区の判定（建物の座標の点 → 工区）
# ---------------------------------------------------------------------------------------------

def _side(zone: dict[str, Any], b: dict[str, Any], value: float) -> int:
    """境 b に対する値の側: -1（番号の小さい側）・0（境の上）・+1（大きい側）"""
    d = value - b["位置_mm"]
    if abs(d) <= ON_LINE_TOL_MM:
        return 0
    return 1 if d > 0 else -1


def zones_of_point(zone: dict[str, Any], point: tuple[float | None, float | None]) -> list[str] | None:
    """点が入る工区（境の上は境の両側）。座標の足りない点は None"""
    if not zone["境"]:
        return list(zone["工区"])
    coords = {"X": point[0], "Y": point[1]}
    ok = []
    for name in zone["工区"]:
        inside = True
        for b in zone["境"]:
            if name not in b["両側"]:
                continue
            v = coords.get(b["軸"])
            if v is None or b["位置_mm"] is None:
                return None
            side = _side(zone, b, v)
            want = -1 if b["両側"][0] == name else 1
            if side not in (0, want):
                inside = False
                break
        if inside:
            ok.append(name)
    return ok


# ---------------------------------------------------------------------------------------------
# 2-8 工区の境に載る部材・2-9 範囲外の部材
# ---------------------------------------------------------------------------------------------

def assign_members(members: Iterable[dict[str, Any]], zone: dict[str, Any] | None) -> dict[str, Any]:
    """2-8・2-9（部材）。部材は {番号, 種類, 点: [[x, y], …]}（建物の座標 mm）。戻り値 {members: {番号: 結果}, records,
    questions, summary}。結果は 拾う（工区）／外す（範囲外）／両方の候補（またぐ）／工区待ち／止めて聞く"""
    out: dict[str, dict[str, Any]] = {}
    records: list[dict[str, Any]] = []
    questions: list[dict[str, Any]] = []
    summary = {"部材": 0, "拾う": 0, "境の上": 0, "外す": 0, "両方の候補": 0, "工区待ち": 0, "止めて聞く": 0}
    for m in members:
        summary["部材"] += 1
        number = m["番号"]
        target = f"{m.get('種類') or '部材'} {number}"
        if not zone or zone.get("状態") != "確定":
            res = {"結果": "工区待ち", "工区": None, "理由": "2-7 の工区の確かめを待つ（工区は土台・仮で進めない・D9・D20）",
                   "問い": CONFIRM_NUMBER}
        else:
            pts = [tuple(p) for p in m.get("点") or []]
            per = [zones_of_point(zone, p) for p in pts]
            on_any = [b for b in zone["境"] if b["位置_mm"] is not None and pts and all(
                p[AXIS_INDEX[b["軸"]]] is not None and _side(zone, b, p[AXIS_INDEX[b["軸"]]]) == 0 for p in pts)]
            on_bound = bool(on_any)
            if not pts or any(not z for z in per):
                q = question(f"Q-{number}-zone", "2-8", target,
                             f"{target}の位置が建物の座標で決まらないので、どの工区で拾うか決められません。工区を選んでください",
                             "2-8 の それも無い時: 部材の位置が無い（工区は土台・推さない・D9）",
                             candidates=zone["工区"], stops=f"{target}の数量")
                questions.append(q)
                res = {"結果": "止めて聞く", "工区": None, "理由": "部材の位置が建物の座標で決まらない", "問い": q["番号"]}
            elif on_bound:
                edge = zone.get("境の部材")
                if edge in zone["工区"]:
                    res = {"結果": "拾う" if edge in zone["拾う工区"] else "外す", "工区": edge, "境の上": True,
                           "理由": f"境 {'・'.join(b['通り芯'] for b in on_any)} の上の部材は 2-7 で決めた {edge} だけで拾う"
                                   "（半分ずつにしない・D29）"}
                else:
                    q = question(f"Q-{number}-zone", "2-8", target,
                                 f"{target}は工区の境の上にあります。どちらの工区で拾うか選んでください",
                                 "2-8 の通常でない時: 境の部材を入れる既定の工区が決まっていない（D29・D9）",
                                 candidates=zone["工区"], stops=f"{target}の数量")
                    questions.append(q)
                    res = {"結果": "止めて聞く", "工区": None, "境の上": True, "理由": "境の部材の既定の工区が無い",
                           "問い": q["番号"]}
                boundaries = sorted({boundary["通り芯"] for boundary in on_any})
                res.update({"部材の番号": number, "境の通り芯": boundaries[0] if len(boundaries) == 1 else None,
                            "境の通り芯の候補": boundaries})
            else:
                # 境の上の端（梁の端が境の通り芯に届く）は、もう一方の端の側で決める
                known = [z or [] for z in per]
                strict = [set(z) for z in known if len(z) == 1]
                found = set.union(*strict) if strict else set(known[0])
                if len(found) == 1:
                    name = next(iter(found))
                    res = {"結果": "拾う" if name in zone["拾う工区"] else "外す", "工区": name,
                           "理由": f"{name} の中" + ("" if name in zone["拾う工区"] else "（拾う工区の外・2-9 で外す）")}
                else:
                    inside = sorted(found & set(zone["拾う工区"]))
                    res = {"結果": "両方の候補" if inside else "外す", "工区": sorted(found),
                           "理由": (f"境をまたぐ（{'・'.join(sorted(found))}）。両方の候補にして 8-4 で確かめる（2-9 の通常でない時）"
                                    if inside else "拾う工区の外")}
        out[number] = res
        key = "境の上" if res.get("境の上") and res["結果"] == "拾う" else res["結果"]
        summary[key] = summary.get(key, 0) + 1
        if key == "境の上":
            summary["拾う"] += 1
        state = {"拾う": "確定", "外す": "確定", "両方の候補": "仮"}.get(res["結果"], "不明")
        records.append(grid.record(f"S2-{number}-zone", f"{target}の工区", res, state, "線+文字",
                                   ["D29", "D4", "D9", "D16"] if res.get("境の上") else ["D4", "D9", "D16"],
                                   res["理由"], None, check="通った" if state == "確定" else "未",
                                   depends=["S2-zone"], question=res.get("問い")))
    return {"members": out, "records": records, "questions": questions, "summary": summary}


# ---------------------------------------------------------------------------------------------
# 2-9 範囲外を外す（図）
# ---------------------------------------------------------------------------------------------

def drawn_spans(figure, place):
    """図に実際に描かれた線・曲線・塗りを建物座標で囲む。"""
    if place.get("結果") != "重ねた":
        return {}
    data = figure.get("data") or {}
    points = [p for v in data.get("lines", []) for p in (v[:2], v[2:4])]
    points += [p for key in ("curves", "fills") for shape in data.get(key, []) for p in shape["points"]]
    world = [ov.to_building(place, *point) for point in points]
    spans = {}
    for i, axis in enumerate(("X", "Y")):
        values = [v[i] for v in world if v[i] is not None]
        if values:
            spans[axis] = [min(values), max(values)]
    return spans


def selected_scope_requires_placement(zone: dict[str, Any]) -> bool:
    return bool(zone["境"]) and not set(zone["拾う工区"]).issuperset(zone["工区"])


def figure_ranges(overlaid: dict[str, Any], zone: dict[str, Any] | None, labels: dict[str, str] | None = None) -> dict[str, Any]:
    """2-9（図）。図ごとに 範囲内／範囲外（印・読まない）／分からない（位置の決まっていない図・外さない）／工区待ち。
    戻り値 {figures: {番号: 結果}, records, summary}"""
    labels = labels or {}
    out: dict[str, dict[str, Any]] = {}
    records: list[dict[str, Any]] = []
    summary = {"図": 0, "範囲内": 0, "範囲外": 0, "範囲外の印": 0, "分からない": 0, "工区待ち": 0}
    confirmed = zone is not None and zone.get("状態") == "確定"
    uses_placement = confirmed and selected_scope_requires_placement(zone)
    placements = {r["番号"]: r["値"] for r in overlaid.get("records", ())
                  if r["番号"].endswith("-place") and r["状態"] == "確定" and r["値"].get("結果") == "重ねた"
                  } if uses_placement else {}
    for number, place in (overlaid.get("figures") or {}).items():
        summary["図"] += 1
        label = labels.get(number) or f"図 {number}"
        depends = ["S2-zone"] if confirmed else []
        placement_number = f"{number}-place"
        if not confirmed:
            res = {"結果": "工区待ち", "理由": "2-7 の工区の確かめを待つ（D9・D20）", "問い": CONFIRM_NUMBER}
        elif not uses_placement:
            res = {"結果": "範囲内", "理由": "拾う工区が建物の全部" if zone["境"] else f"工区は 1 つ（{WHOLE}）"}
        elif place.get("結果") != "重ねた":
            res = {"結果": "分からない", "理由": f"図の位置が決まっていない（2-5 の結果 {place.get('結果')}）。外さずに読む"}
        elif placement_number not in placements:
            res = {"結果": "分からない", "理由": "判定に使う建物座標の記録が無い。図の範囲を確かめる"}
        else:
            depends.append(placement_number)
            spans = placements[placement_number].get("描画の範囲_mm", {})
            touched: set[str] = set()
            unknown = False
            for name in zone["工区"]:
                inside = True
                for b in zone["境"]:
                    if name not in b["両側"]:
                        continue
                    span = spans.get(b["軸"])
                    if span is None or b["位置_mm"] is None:
                        unknown = True
                        break
                    want = -1 if b["両側"][0] == name else 1
                    lo, hi = span[0] - b["位置_mm"], span[1] - b["位置_mm"]
                    reach = hi >= -ON_LINE_TOL_MM if want == 1 else lo <= ON_LINE_TOL_MM
                    if not reach:
                        inside = False
                        break
                if unknown:
                    break
                if inside:
                    touched.add(name)
            if unknown:
                res = {"結果": "分からない", "理由": "境の向きの軸でこの図が重なっていない（1 軸だけの図）。外さずに読む"}
            elif touched and not (touched & set(zone["拾う工区"])):
                res = {"結果": "範囲外", "工区": sorted(touched), "印": "範囲外（読まない・計算しない）",
                       "理由": f"図の描画範囲が {'・'.join(sorted(touched))} の中にだけある（拾う工区 "
                               f"{'・'.join(zone['拾う工区'])} の外・D4）"}
            elif touched:
                res = {"結果": "範囲内", "工区": sorted(touched),
                       "理由": f"図の描画範囲が {'・'.join(sorted(touched))} にある" + (
                           "（境をまたぐ。範囲外の部材は 2-8・2-9 で部材ごとに外す）" if len(touched) > 1 else "")}
            else:
                res = {"結果": "分からない", "理由": "図の描画範囲がどの工区にも入らない"}
        out[number] = res
        summary[res["結果"]] += 1
        if res["結果"] == "範囲外":
            summary["範囲外の印"] += 1
        state = {"範囲内": "確定", "範囲外": "確定"}.get(res["結果"], "不明")
        records.append(grid.record(f"{number}-zone", f"{label}の工区の範囲", res, state, "線+文字", ["D4", "D9", "D16"],
                                   res["理由"], None, check="通った" if state == "確定" else "未",
                                   depends=depends, question=res.get("問い")))
    return {"figures": out, "records": records, "summary": summary}
