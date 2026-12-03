"""凡例・特記・注記・標準図（2-11、2-11b、2-11c）。"""
from __future__ import annotations

import json
import math
import re
import unicodedata
from bisect import bisect_right
from collections import defaultdict
from typing import Any, Callable, Iterable

from shapely.geometry import LineString, Point, box
from shapely.ops import polygonize, unary_union
from shapely.strtree import STRtree

from src.services.harness_v2 import ai_roles, plan_strokes, s5_geometry
from src.services.harness_v2 import s0_intake as s0
from src.services.harness_v2 import s2_grid as grid

HIDDEN = "下に隠れた部材（下がり梁・地中梁など）"
DEFAULT_LEGEND = {
    "太い実線": "切断された部材の輪郭", "細い実線": "見えがかりの部材",
    "破線": HIDDEN, "一点鎖線": "通り芯・基準線", "塗りつぶし": "切断された RC",
}
LEGEND_WORDS = {
    "切断面": DEFAULT_LEGEND["太い実線"], "見えがかり": DEFAULT_LEGEND["細い実線"],
    "下がり梁": HIDDEN, "地中梁": HIDDEN, "通り芯": DEFAULT_LEGEND["一点鎖線"],
    "RC壁": "鉄筋コンクリート壁",
}
SUPPORT_LEGEND_TYPES = ("柱", "独立基礎", "基礎の上の台", "杭", "設備の基礎")
IRRELEVANT = re.compile(r"^(?:配筋|定着|かぶり)(?:長さ|厚さ|要領|詳細|は|$)")
BEAM_CODE = re.compile(r"^[Ff]?[BbGg]\d+[A-Za-z]?$")
STANDARD_DRAWINGS = re.compile(r"標準(?:詳細)?図|参考図|模式図")
STANDARD_RULES = re.compile(r"段差の納まり|ハンチの標準|打ち継ぎ|打継ぎ|開口補強の型枠")
MAX_PAIR_GAP_PAPER_PT = 15.0
MIN_PAIR_OVERLAP = 0.8
REVIEW_TYPES = {"2-11": "I3", "2-11b": "I3", "2-11c": "I3"}
ACCEPT_MEANING = "この読みでよい"
NOTE_ROW_GAP_EM = 1.5
NOTE_WORD_GAP_EM = 2.0
NOTE_INDENT_EM = 1.0
_NOTE_BREAK = re.compile(r"^(?:[（(][0-9０-９]+[）)]|[0-9０-９]+[.．、]|[■●◆])")
_NOTE_WORDING = re.compile(r"特記なき|特記のない|とする|と示す|による|原則|共通|通常|無印|記載なし|[。！？]")
_NUMBERS = re.compile(r"[+-]?\d[\d,]*(?:\.\d+)?")
Reader = Callable[[dict[str, Any]], Any]


def _literal(text: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).replace("−", "-")).strip("。")


def _legend_label(text: str) -> str:
    text = _literal(text)
    text = re.sub(r"^(?:は|印は|記号は)[、,:]?", "", text)
    return re.sub(r"(?:を示す|を表す|とする)$", "", text)


def _meaning(rows: Iterable[dict[str, Any]], kind: str, raw: str) -> Any:
    hits = [r["意味"] for r in rows if r.get("種類") == kind and r.get("状態") == "確定"
            and _literal(r.get("言い回し") or "") == _literal(raw)]
    return hits[0] if hits and all(hit == hits[0] for hit in hits) else None


def _ask(qid: str, source: dict[str, Any], judge: Reader | None,
         check: Callable[[dict[str, Any]], str | None]) -> dict[str, Any]:
    """D54。まず形を検査し、次に図の文字と計算を照合する。試行と原文を保持する。"""
    spec = ai_roles.spec(qid)
    request = {"型": qid, "番号": f"{qid}-{source['番号']}", "役": spec["role"],
               "問い": spec["prompt"], "選択肢": spec["choices"], "資料": {k: v for k, v in source.items() if k != "読み直し資料"}}
    attempts = []
    answer = None
    reason = "判断役の回答なし"
    if judge is not None:
        from .question_payload import is_unknown

        verify = getattr(judge, "verify", None)
        for kind in (qid, "Q11"):
            draft = request if kind == qid else {
                **request, "型": kind, "元の型": qid, "番号": f"Q11-{source['番号']}",
                "読み直し": True, "見せる物": "範囲を広げた図と元の文字",
                "資料": {**request["資料"], **source.get("読み直し資料", {})},
            }
            for trial in ((1,) if getattr(judge, "checks_shape", False) else (1, 2)):
                try:
                    answer = judge({**draft, "試行": trial})
                except Exception as exc:  # 回答の失敗も記録して人に聞く。
                    reason = f"判断役の回答なし（{type(exc).__name__}）"
                    attempts.append({"型": kind, "番号": draft["番号"], "試行": trial, "答え": None, "理由": reason})
                    return {"答え": None, "試行": attempts, "理由": reason, "型": kind}
                broken = ai_roles.shape_problem(qid, answer)
                reason = broken or check(answer)
                if verify and not broken:
                    verdict = "未" if is_unknown(qid, answer) else "通らない" if reason else "通った"
                    if verify(draft, answer, verdict, reason) == "通らない" and not reason:
                        reason = "元の答えと読み直しの答えが食い違う"
                attempts.append({"型": kind, "番号": draft["番号"], "試行": trial, "答え": answer, "理由": reason})
                if not broken:
                    break
            if not reason or broken or is_unknown(qid, answer):
                break
    return {"答え": answer, "試行": attempts, "理由": reason,
            "型": attempts[-1]["型"] if attempts else qid}


def _question(source: dict[str, Any], step: str, reason: str, choices: Iterable[str]) -> dict[str, Any]:
    q = s0.question(f"Q-{source['番号']}-{step}", "図の読み方", source["番号"],
                    "図面ではどの意味ですか", reason, [*choices, "どれでもない（入力する）"],
                    "この決まりに頼る値")
    q.update({"手": step, "段": "S2", "入力の型": REVIEW_TYPES[step], "頁": source["頁"],
              "範囲_紙pt": source.get("範囲_紙pt"), "図": [source["図"]] if source.get("図") else [],
              "前提の問い": source.get("前提の問い", [])})
    return q


def _record(source, step, value, state, reason, trace=None, question=None):
    rules = {"2-11": ["D24", "D33", "D41"], "2-11b": ["D13", "D30", "D40", "D41"],
             "2-11c": ["D66", "D67", "D69", "D41"]}
    rec = grid.record(f"{source['番号']}-{step}", source["番号"], value, state,
                      f"AI:{trace['型']}" if trace and trace["試行"] else source.get("出どころ", "図の文字"),
                      rules[step], reason, source["頁"], check="未" if question else "通った",
                      depends=list(dict.fromkeys(([source["棚"]] if source.get("棚") else [])
                                                 + source.get("頼った値", []))), question=question,
                      ai_answer=(trace or {}).get("答え"), bbox_pt=source.get("範囲_紙pt"))
    if trace:
        rec["AI の試行"] = trace["試行"]
    rec["手"] = step
    return rec


def read_legend(samples, observations, symbols: set[str] | None, judge: Reader | None = None, meanings=()):
    """線の見本と観測線を別々に記録し、破線の 2 本線を 8-2 に引き継ぐ。"""
    ledger, records = {}, []
    if not samples:
        for kind, meaning in DEFAULT_LEGEND.items():
            ledger[kind] = {"意味": meaning, "出どころ": "既定から"}
            source = {"番号": f"S2-legend-{kind}", "頁": "建物", "出どころ": "既定から"}
            records.append(_record(source, "2-11", ledger[kind], "確定", "図面に凡例が無い場合の構造図の既定"))
    by_kind = defaultdict(list)
    for sample in samples:
        label = " ".join(sample.get("文字", ()))
        meaning = _meaning(meanings, "凡例", label) or LEGEND_WORDS.get(_legend_label(label))
        if sample["種類"] == "線の四角" and _legend_label(label) in SUPPORT_LEGEND_TYPES:
            meaning = _legend_label(label)
        by_kind[sample["種類"]].append((sample, meaning))
    for kind, rows in by_kind.items():
        values = {meaning for _, meaning in rows}
        if len(values) == 1 and None not in values:
            ledger[kind] = {"意味": rows[0][1], "出どころ": "凡例から"}
            for source, meaning in rows:
                records.append(_record(source, "2-11", {"種類": kind, "意味": meaning}, "確定", "凡例と正規の意味を照合した"))
        else:
            observations = [*observations, *({**sample, "理由": "凡例の言葉を正規の意味にできない"} for sample, _ in rows)]
    rows = _read_legend_lines(observations, ledger,
                              {name.upper() for name in symbols} if symbols is not None else None, judge)
    supports = []
    by_number = {r["番号"]: r for r in rows["records"]}
    for sample in samples:
        label = " ".join(sample.get("文字", ()))
        kind = _meaning(meanings, "凡例", label) or _legend_label(label)
        outline = sample["種類"] == "線の四角" and sample.get("線")
        if not ((outline or sample.get("色")) and (sample.get("棟") is not None or sample.get("適用図"))):
            continue
        mark = {"描き方": "線の四角" if outline else "塗りつぶし", "色": sample.get("色"),
                "棟": sample.get("棟"), "図": sample.get("適用図"), "原線": list(outline or ()),
                "線の端点_紙pt": sample.get("線の端点_紙pt", [])}
        if kind in SUPPORT_LEGEND_TYPES:
            supports.append(_record({**sample, "番号": f"{sample['番号']}-support"}, "2-11",
                                    {**mark, "種類": kind}, "確定", "凡例の見本と支えの名称を照合した"))
        elif outline and (unverified := by_number.get(f"{sample['番号']}-2-11")):
            unverified["値"]["支えの見本"] = mark
    return {**rows, "台帳": ledger, "records": [*records, *rows["records"], *supports],
            "支えの凡例": supports}


def _key(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def _read_legend_lines(observations, ledger, symbols, judge):
    records, questions, candidates, shelf, waiting = [], [], [], [], []
    shared = {}
    for source in observations:
        pair = source.get("2本線", False)
        nearby = sorted({v for v in source.get("文字", ()) if BEAM_CODE.fullmatch(v)})
        evidence = source.get("符号の証拠")
        if evidence is None:
            evidence = {sym: {"有無": sym.upper() in symbols, "記録": []}
                        for sym in nearby} if symbols is not None else {}
        symbol_presence = {sym: evidence.get(sym, {}).get("有無") for sym in nearby}
        reason = source.get("理由") or (
            "凡例に無い線" if source["種類"] not in ledger else
            "リストで裏づけられない梁の符号" if pair and False in symbol_presence.values() else None
        )
        if pair and source["種類"] == "破線" and not source.get("頼った値"):
            shelf.append(s0.shelf_record(f"{source['番号']}-shelf", "破線の 2 本線", source, "S2 2-11", "8-2",
                                         "破線の行き先の検査", "下がり梁や地中梁を落とさず検査する", source["頁"],
                                         source.get("範囲_紙pt"), [f"{source['番号']}-2-11"]))
        if not reason:
            held = pair and None in symbol_presence.values()
            if held:
                waiting.append({"資料": source, "凡例": ledger, "番号": source["番号"]})
            records.append(_record(source, "2-11", {"種類": source["種類"], "意味": ledger[source["種類"]]["意味"],
                                                    "リストの照合": symbol_presence, "2本線": pair,
                                                    "符号表待ち": held},
                                   "仮" if held else "確定",
                                   "符号表の該当範囲を待つ" if held else "図の線種を凡例の台帳と照合した"))
            continue

        def check(answer):
            if answer["意味"] == "不明" or answer["2本線"] != pair:
                return "線の意味か本数を確かめられない"
            symbol = answer["近くの符号"]
            if symbol is not None and symbol not in source.get("文字", ()):
                return "符号が図面の文字に無い"
            return None

        key = _key([source["頁"], source.get("図") or source["番号"], source["種類"], pair,
                    source.get("模様_紙pt"), source.get("線幅_紙pt"), source.get("線の色"),
                    reason, evidence, nearby, sorted(set(source.get("文字", ()))), ledger])
        if key not in shared:
            trace = _ask("Q15", {**source, "凡例": ledger, "符号の証拠": evidence, "理由": reason}, judge, check)
            answer = trace["答え"] if not trace["理由"] else None
            q = _question(source, "2-11",
                          "凡例の読みを確認してください" if answer else f"{reason}。{trace['理由']}",
                          [ACCEPT_MEANING] if answer else ai_roles.spec("Q15")["choices"][:-1])
            q["該当線の記録"] = []
            shared[key] = trace, answer, q
            questions.append(q)
        trace, answer, q = shared[key]
        q["該当線の記録"].append(f"{source['番号']}-2-11")
        row = {"種類": "凡例", "言い回し": source["種類"], "照らし方": "完全一致", "意味": answer["意味"] if answer else None,
               "状態": "仮" if answer else "不明", "根拠の記録": f"{source['番号']}-2-11",
               "リストにある": symbol_presence.get(answer["近くの符号"]) if answer else None,
               "リストの照合": symbol_presence, "符号の証拠": evidence,
               "流し直す範囲": source.get("線", []), "続き": "2-12"}
        if answer:
            candidates.append(row)
            if pair and answer["意味"] == HIDDEN and source["種類"] != "破線":
                shelf.append(s0.shelf_record(
                    f"{source['番号']}-shelf", "下に隠れた部材の 2 本線",
                    {**source, "凡例の候補": row}, "S2 2-11", "8-2", "線の行き先の検査",
                    "線と候補を照合して行き先を確かめる", source["頁"],
                    source.get("範囲_紙pt"), [f"{source['番号']}-2-11"],
                ))
        records.append(_record(source, "2-11", row, row["状態"], reason, trace, q["番号"]))
    return {"候補": candidates, "records": records, "questions": questions, "棚": shelf, "符号待ち": waiting}


def recheck_legend(waiting, by_drawing, judge=None):
    """断面リストの証拠が届いた図の線だけを照合し直す。元の棚は元の番号を保つ。"""
    groups = defaultdict(list)
    pending = []
    for row in waiting:
        source = row["資料"]
        scoped = by_drawing.get(source.get("図"), {})
        evidence = {text: scoped[text.upper()] for text in source.get("文字", ()) if text.upper() in scoped}
        if not evidence:
            pending.append(row)
            continue
        references = list(dict.fromkeys([
            f"{source['番号']}-2-11", *(number for hit in evidence.values() for number in hit["記録"]),
        ]))
        groups[_key(row["凡例"])].append({**source, "番号": f"{source['番号']}-list",
                                        "符号の証拠": evidence, "頼った値": references})
    result = {"台帳": {}, "候補": [], "records": [], "questions": [], "棚": [], "符号待ち": pending}
    for ledger, sources in groups.items():
        for key, rows in _read_legend_lines(sources, json.loads(ledger), None, judge).items():
            result[key].extend(rows)
    return result


def _note_check(source: dict[str, Any], answer: dict[str, Any]) -> str | None:
    rows = answer["決まり"]
    if not rows or not all(row["原文"] and row["原文"] in source["原文"] for row in rows):
        return "原文が図面の文字と一字一句合わない"
    if any(row["種類"] == "不明" for row in rows):
        return "読み方が一つに決まらない"
    dimensions = source.get("照合寸法_mm")
    faces = source.get("適用の候補", ())
    face = faces[0] if len(faces) == 1 else None
    for row in rows:
        if row["種類"] == "関係しない":
            continue
        written = {float(t.replace(",", "")) for t in _NUMBERS.findall(_literal(row["原文"]))}
        content = row["中身"]
        if face:
            codes = {code for part in (content["対象"], row["範囲"])
                     for code in re.findall(r"[A-Z]+\d+[A-Z\d-]*", _literal(part))}
            scope = _literal(row["範囲"])
            points_to_face = scope in ("この面", "引出線の指す面")
            names_beam_end = (scope == "梁端の面" and scope in _literal(row["原文"])
                              and _literal(content["対象"]) == "梁"
                              and BEAM_CODE.fullmatch(face["部材の符号"]))
            if (codes and codes != {face["部材の符号"]}) or (not codes and not (points_to_face or names_beam_end)):
                return "注記の対象が引出線の指す面と合わない"
        unit, value = content["単位"], content["値"]
        token = _NUMBERS.fullmatch(value)
        if unit is None and not token:
            continue
        if source.get("近くにある寸法線") and not dimensions:
            return "近くの寸法線が同じ部材の面を指す根拠がない"
        if (unit not in (None, "mm") or not token or float(token[0].replace(",", "")) not in written
                or (dimensions and unit == "mm" and float(token[0].replace(",", "")) not in dimensions)):
            return "値または単位が寸法と合わない"
    return None


def _shared_note_answer(source, cached):
    if cached["original"] == source["原文"]:
        return cached["trace"]["答え"], True
    trace = cached["trace"]
    if trace["理由"]:
        return None, False
    original = source["原文"]
    rows = []
    for row in trace["答え"]["決まり"]:
        literal = row["原文"]
        if literal not in original and _literal(literal) == _literal(original):
            literal = original
        rows.append({**row, "原文": literal})
    answer = {"決まり": rows}
    return answer, _note_check(source, answer) is None


def read_notes(annotations, standards, judge: Reader | None = None, meanings=()):
    """意味の台帳を引き、未登録の原文は Q13 に渡す。模式図から測った長さは受け取らない。"""
    ledger, candidates, classified, dimensions, records, questions = [], [], [], [], [], []
    shared = {}
    for standard, sources in ((True, standards), (False, annotations)):
        step = "2-11c" if standard else "2-11b"
        for source in sources:
            original = source["原文"]
            trace = None
            q = None
            value = _meaning(meanings, "注記", original)
            state = "確定"
            outcome = "決まり"
            key = _key([step, source["頁"], source.get("所属する図") or source.get("図") or source["番号"],
                        _literal(original), source.get("棟"), source.get("注記の範囲"),
                        source.get("照合寸法_mm"), source.get("近くにある寸法線"), source.get("適用の候補")])
            written = source.get("寸法の文字_mm")
            clauses = [part.strip() for part in re.split(r"[。！？!?；;]", original) if part.strip()]
            if value is None and (source.get("対象外の根拠") or
                                  (clauses and all(IRRELEVANT.search(_literal(part)) for part in clauses))):
                value = {"種類": "関係しない", "原文": original,
                         "根拠": source.get("対象外の根拠") or "定着・配筋・かぶりの辞書"}
                outcome = "関係しない"
            elif isinstance(value, dict) and value.get("種類") == "関係しない":
                outcome = "関係しない"
            elif source.get("前提の問い") and not standard and value is None:
                value = {"原文": original, "前提の問い": source["前提の問い"]}
                state, outcome = "仮", "図の所属か役目を待つ"
            elif not standard and len(source.get("適用の候補", ())) > 1:
                outcomes = source["適用の候補"]
                q = _question(source, step, "注記の引出線が指す面が複数ある",
                              [f"{i} {face['部材の符号']}" for i, face in enumerate(outcomes, 1)])
                q["適用の候補"] = outcomes
                questions.append(q)
                state, outcome = "不明", "人に聞く"
            elif standard and written is not None and (source.get("適用の根拠") or source.get("部材の符号")):
                value = {"設計寸法_mm": written, "原文": original, "棚": source.get("棚"),
                         "部材の符号": source.get("部材の符号"), "適用の根拠": source.get("適用の根拠"),
                         "適用の候補": source.get("適用の候補", []),
                         "棚との照合": {"最初の読み": source.get("最初の読み"), "出どころが別か": False}}
                state = "仮"
                dimensions.append({**value, "記録番号": f"{source['番号']}-{step}"})
                outcome = "S3"
            elif standard and value is None and not (source.get("段落") or _NOTE_WORDING.search(original) or STANDARD_RULES.search(original)):
                value = {"原文": original, "行き先": "8-2b", "後で決める": "標準図の文字・数を参考として残した",
                         "候補の寸法_mm": written, "対象の図": source.get("図")}
                state, outcome = "仮", "8-2b"
            elif value is None:
                cached = shared.get(key)
                if cached:
                    answer, can_share = _shared_note_answer(source, cached)
                    if not can_share:
                        key = (key, original)
                        cached = shared.get(key)
                        answer = cached["trace"]["答え"] if cached else None
                if cached:
                    trace, shared_question = cached["trace"], cached["question"]
                else:
                    trace = _ask("Q13", source, judge, lambda answer: _note_check(source, answer))
                    answer, shared_question = trace["答え"], None
                if not trace["理由"]:
                    value = answer["決まり"]
                    state = "仮"
                    if all(row["種類"] == "関係しない" for row in value):
                        outcome = "関係しない"
                    else:
                        outcome = "決まりの候補"
                        if not standard or len(source.get("適用の候補", ())) == 1:
                            q = shared_question or _question(
                                source, step, "注記の読みと適用範囲を確認してください", [ACCEPT_MEANING])
                elif standard:
                    value = {"原文": original, "行き先": "8-2b", "後で決める": "参考として残した",
                             "理由": trace["理由"], "型枠に効く候補": bool(STANDARD_RULES.search(original)),
                             "候補の寸法_mm": written, "対象の図": source.get("図")}
                    state, outcome = "仮", "8-2b"
                else:
                    rows = answer.get("決まり") if isinstance(answer, dict) else None
                    options = [candidate for row in rows or [] if isinstance(row, dict)
                               for candidate in row.get("読み方の候補", []) if isinstance(candidate, str)][:2] if isinstance(rows, list) else []
                    written = source.get("照合寸法_mm") or []
                    evidence = "・".join(f"{n:g} mm" for n in written)
                    if len(options) < 2 and evidence:
                        options = list(dict.fromkeys([*options, f"近くの寸法 {evidence} を注記の対象に適用する",
                                                      f"近くの寸法 {evidence} は別の箇所として、注記の意味を入力する"]))[:2]
                    elif len(options) < 2:
                        options = list(dict.fromkeys([*options, f"「{original}」が指す部材と範囲を入力する",
                                                      f"「{original}」が指す仕上げ・配筋の範囲を確認する"]))[:2]
                    q = shared_question or _question(source, step, trace["理由"], options)
                    if source.get("近くにある寸法線"):
                        q["近くにある寸法線"] = source["近くにある寸法線"]
                    state, outcome = "不明", "人に聞く"
                if q is not None and len(source.get("適用の候補", ())) == 1:
                    face = source["適用の候補"][0]
                    q["適用の候補"] = [face]
                    q["図"] = [face.get("図") or source.get("所属する図") or source.get("図")]
                if q is not None and shared_question is None:
                    questions.append(q)
                if not cached:
                    shared[key] = {"trace": trace, "question": q, "original": original}
            number = f"{source['番号']}-{step}"
            if outcome in ("決まり", "決まりの候補"):
                for row in value if isinstance(value, list) else [value]:
                    entry = {"種類": "注記", "言い回し": row.get("原文", original) if isinstance(row, dict) else original, "照らし方": "完全一致", "意味": row, "状態": state,
                             "根拠の記録": number, "流し直す範囲": "この決まりに頼る部材", "続き": "2-12"}
                    (candidates if state == "仮" else ledger).append(entry)
            if standard:
                classified.append({"番号": number, "棚": source.get("棚"), "行き先": outcome, "状態": state})
            records.append(_record(source, step, {"原文": original, "読み": value, "行き先": outcome,
                                                  "近くにある寸法線": source.get("近くにある寸法線", []),
                                                  "適用の候補": source.get("適用の候補", [])},
                                   state, (trace or {}).get("理由") or {
                                       "関係しない": "型枠に関係しない区分として原文と読みを記録した",
                                       "図の所属か役目を待つ": "図の所属か役目の回答後に適用範囲を確かめる",
                                       "8-2b": "単独の文字か寸法を標準図の参考として残した",
                                   }.get(outcome, "文字と根拠を照合した"),
                                   trace, q["番号"] if q else next(iter(source.get("前提の問い", [])), None)))
    return {"台帳": ledger, "候補": candidates, "標準図": classified, "S3": dimensions,
            "records": records, "questions": questions}


def confirm_meaning(entry: dict[str, Any], selected: Any, who: str, dependents: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    """人の確認で候補を確定し、流し直す値の番号を記録の依存で求める。"""
    if selected is None or selected == "" or not who.strip():
        return {"結果": "打ち直し", "理由": "図に書かれた意味を入力してください"}
    changed = {entry["根拠の記録"]}
    rows = list(dependents)
    while new := {r["番号"] for r in rows if changed.intersection(r.get("頼った値", []))} - changed:
        changed.update(new)
    return {"結果": "確定", "行": {**entry, "意味": selected, "状態": "確定", "確認した人": who},
            "差し替え": {"前の値": entry, "前に頼った値": sorted(changed - {entry["根拠の記録"]})}}


def _point_box(points):
    if not points:
        return None
    x, y = zip(*points)
    return [min(x), min(y), max(x), max(y)]


def _line_kind(raw, index, line):
    if line[5]:
        return s0.stroke_kind(raw.line_dashes.get(index, ()))
    return "太い実線" if line[4] * s0.PT_MM >= S0_THICK_STROKE_PAPER_MM else "細い実線"


S0_THICK_STROKE_PAPER_MM = 0.35


def _dash_strokes(raw, data):
    """受付で破線に印を付けた線片を元の状態に戻し、伏図と共通の連結を使う。"""
    fragments = {style["線の番号"]: tuple(style["模様_紙pt"])
                 for style in data.get("line_styles", ()) if style.get("出どころ") == "等間隔の線片"}
    native = {i: pattern for i, pattern in raw.line_dashes.items() if i not in fragments}
    original = s0.PageRaw(page=raw.page, size=raw.size, line_dashes=native)
    original.segments = [(*line[:5], False, line[6]) if i in fragments else line
                         for i, line in enumerate(raw.segments)]
    recognized = plan_strokes.fragment_patterns(original)
    groups = plan_strokes.fragment_groups(original, patterns=recognized)
    strokes, evidence = plan_strokes.join_plan_strokes(original, set(range(len(original.segments))),
                                                        groups, lambda point: point)
    for i, line in strokes:
        if not line[5] or (i in fragments and i not in evidence):
            continue
        indices = tuple(evidence.get(i, {}).get("原線", [i]))
        patterns = tuple(sorted({pattern for j in indices
                                 if (pattern := fragments.get(j) or recognized.get(j, (None,))[0])}))
        yield indices, line, patterns or (native.get(i, ()),)


def collect_lines(items):
    """凡例の行に並ぶ見本と、隠れた可能性のある平行な破線を紙面座標で集める。"""
    samples, observations = [], []
    for item in items:
        figure, page = item["figure"], item["page"]
        number = figure["number"]
        raw = grid.figure_raw(figure)
        if not raw.segments and not raw.fills:
            continue
        if (figure.get("kind") == "凡例" or figure.get("block_kind") == "凡例"
                or "凡例" in (figure.get("title") or "")):
            shapes = [(str(i), _line_kind(raw, i, line), _point_box((line[:2], line[2:4])))
                      for i, line in enumerate(raw.segments)]
            shapes += [(f"fill-{i}", "塗りつぶし", box) for i, (box, _, _) in enumerate(raw.fills)]
            colors = {f"fill-{i}": color for i, (_, color, _) in enumerate(raw.fills)}
            rectangles = s5_geometry.rectangles(enumerate(raw.segments), (), min_side_mm=0, local=[])
            outlines = {}
            for shape in rectangles:
                bounds = shape["bbox_mm"]  # 入力は紙面 pt なので出力も同じ単位。
                if any(s0._centre_in(bounds, (word["bbox"][0] + word["bbox"][2]) / 2,
                                     (word["bbox"][1] + word["bbox"][3]) / 2) for word in raw.words):
                    continue
                if any(s0._centre_in(bounds, (box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
                       for box, _, _ in raw.fills):
                    continue
                sid = "outline-" + "-".join(map(str, shape["原線"]))
                shapes.append((sid, "線の四角", bounds))
                outlines[sid] = shape["原線"]
            for sid, kind, box in shapes:
                y = (box[1] + box[3]) / 2
                words = sorted((w for w in raw.words if w["bbox"][0] >= box[2] and w["bbox"][1] <= y <= w["bbox"][3]),
                               key=lambda w: w["bbox"][0])
                if words:
                    evidence_box = s0._union([box, *(w["bbox"] for w in words)])
                    samples.append({"番号": f"{number}-legend-{sid}", "頁": page, "種類": kind,
                                    "文字": [w["text"] for w in words], "範囲_紙pt": evidence_box,
                                    "色": colors.get(sid), "棟": item.get("棟"), "図": number,
                                    "適用図": figure.get("attached_to") or item.get("適用図"), "線": outlines.get(sid, []),
                                    "線の端点_紙pt": [[raw.segments[i][:2], raw.segments[i][2:4]]
                                                  for i in ([int(sid)] if sid.isdecimal() else outlines.get(sid, []))]})
            continue
        by_axis = defaultdict(list)
        for indices, line, pattern in _dash_strokes(raw, figure.get("data") or {}):
            i = indices[0]
            kind = _line_kind(raw, i, line)
            if kind == "二点鎖線":
                observations.append({"番号": f"{number}-line-{i}", "頁": page, "種類": kind,
                                     "図": number, "線": [i], "線の端点_紙pt": [[line[:2], line[2:4]]], "範囲_紙pt": _point_box((line[:2], line[2:4])),
                                     "文字": [], "2本線": False, "模様_紙pt": pattern,
                                     "線幅_紙pt": [line[4]], "線の色": [line[6]]})
            if kind != "破線":
                continue
            angle = grid._angle(line)
            if angle is None:
                continue
            angle = next((a for a in by_axis if abs(a - angle) <= grid.ANGLE_TOL_DEG), angle)
            theta = math.radians(angle)
            c, s = math.cos(theta), math.sin(theta)
            x, y, xx, yy = line[:4]
            lo, hi = sorted((x * c + y * s, xx * c + yy * s))
            pos = (-(x + xx) * s + (y + yy) * c) / 2
            by_axis[angle].append((pos, lo, hi, i, indices, line, pattern))
        for group in by_axis.values():
            group.sort()
            for pos, lo, hi, i, left_indices, first, pattern in group:
                # A spatial window avoids comparing unrelated lines across the whole sheet.
                start = bisect_right(group, (pos, float("inf")))
                for j in range(start, len(group)):
                    pos2, lo2, hi2, idx, right_indices, second, other_pattern = group[j]
                    if pos2 - pos > MAX_PAIR_GAP_PAPER_PT:
                        break
                    overlap = min(hi, hi2) - max(lo, lo2)
                    if overlap <= 0 or overlap < MIN_PAIR_OVERLAP * max(hi - lo, hi2 - lo2):
                        continue
                    box = _point_box((first[:2], first[2:4], second[:2], second[2:4]))
                    words = [w["text"] for w in raw.words if BEAM_CODE.fullmatch(w["text"])
                             and box[0] - MAX_PAIR_GAP_PAPER_PT <= (w["bbox"][0] + w["bbox"][2]) / 2 <= box[2] + MAX_PAIR_GAP_PAPER_PT
                             and box[1] - MAX_PAIR_GAP_PAPER_PT <= (w["bbox"][1] + w["bbox"][3]) / 2 <= box[3] + MAX_PAIR_GAP_PAPER_PT]
                    dx, dy = [(hi - lo) * ai_roles.REREAD_CROP_MARGIN for lo, hi in zip(box[:2], box[2:])]
                    wide = [box[0] - dx, box[1] - dy, box[2] + dx, box[3] + dy]
                    observations.append({"番号": f"{number}-pair-{i}-{idx}", "頁": page, "種類": "破線",
                                         "図": number, "線": [*left_indices, *right_indices],
                                         "模様_紙pt": [pattern, other_pattern], "線幅_紙pt": [first[4], second[4]],
                                         "線の色": [first[6], second[6]], "棟": item.get("棟"),
                                         "階": [link["床の階"] for link in item.get("階の対応", ())], "役目": item.get("role"),
                                         "線の端点_紙pt": [[first[:2], first[2:4]], [second[:2], second[2:4]]],
                                         "範囲_紙pt": box, "文字": words, "2本線": True,
                                         "読み直し資料": {"範囲_紙pt": wide,
                                                          "周辺の文字": [w["text"] for w in s0._words_in(raw.words, wide)]}})
    return samples, observations



def note_paragraphs(words):
    """紙面の行と段を復元する。離れた列と新しい箇条書きは別の原文として残す。"""
    rows = []
    horizontal = [w for w in words if w.get("dir") != "v"]
    for word in sorted(horizontal, key=lambda w: ((w["bbox"][1] + w["bbox"][3]) / 2, w["bbox"][0])):
        box = word["bbox"]
        center = (box[1] + box[3]) / 2
        if rows and rows[-1][0][1] <= center <= rows[-1][0][3]:
            rows[-1][1].append(word)
        else:
            rows.append((box, [word]))
    pieces = []
    for _, tokens in rows:
        segment = []
        for word in sorted(tokens, key=lambda w: w["bbox"][0]):
            box = word["bbox"]
            if segment and box[0] - segment[-1]["bbox"][2] > NOTE_WORD_GAP_EM * (box[3] - box[1]):
                pieces.append(segment)
                segment = []
            segment.append(word)
        pieces.append(segment)
    paragraphs = []
    for tokens in pieces:
        boxes = [w["bbox"] for w in tokens]
        box = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
        text = " ".join(w["text"] for w in tokens)
        height = box[3] - box[1]
        previous = None if _NOTE_BREAK.match(text) else next((
            p for p in reversed(paragraphs) if not p["text"].endswith(("。", "！", "？"))
            and abs(p["bbox"][0] - box[0]) <= NOTE_INDENT_EM * height
            and 0 <= box[1] - p["bbox"][3] <= NOTE_ROW_GAP_EM * height
        ), None)
        if previous:
            previous["text"] += f" {text}"
            old = previous["bbox"]
            previous["bbox"] = [min(old[0], box[0]), old[1], max(old[2], box[2]), box[3]]
        else:
            paragraphs.append({"text": text, "bbox": box})
    paragraphs.extend(w for w in words if w.get("dir") == "v")
    return paragraphs

def related_note_dimensions(word, pairs):
    """同じ注記の行に接し、寸法線も近くを通る数字を比較先にする。"""
    x0, y0, x1, y1 = word["bbox"]
    margin = (y1 - y0) * NOTE_WORD_GAP_EM
    out = []
    for pair in pairs:
        a, b, c, d = pair["text_bbox"]
        if b > y1 + margin or d < y0 - margin or a > x1 + margin or c < x0 - margin:
            continue
        line = pair.get("line") or [n for pt in pair.get("ends", ()) for n in pt]
        if len(line) != 4:
            continue
        u, v, w, z = line
        if (max(u, w) >= x0 and min(u, w) <= x1
                and max(v, z) >= y0 - margin and min(v, z) <= y1 + margin
                and min(d, y1) > max(b, y0)
                and (x0 <= u <= x1 or x0 <= w <= x1 or min(c, x1) > max(a, x0))):
            out.append(pair)
    return out


def _note_faces(raw):
    strokes = [LineString((s[:2], s[2:4])) for s in raw.segments if not s[5] and s[:2] != s[2:4]]
    labels = [w for w in raw.words if BEAM_CODE.fullmatch(_literal(w["text"]))]
    if not labels or not strokes:
        return (), None, ()
    tree = STRtree(strokes)
    regions = list(polygonize(unary_union(strokes)))
    regions_by_point = STRtree(regions)
    faces = []
    for label in labels:
        location = box(*label["bbox"]).centroid
        enclosing = regions_by_point.query(location, predicate="within")
        if len(enclosing) != 1:
            continue
        boundary = regions[enclosing[0]]
        for i in tree.query(boundary):
            segment = strokes[i]
            if boundary.boundary.covers(segment):
                faces.append((int(i), segment, label))
    return strokes, tree, faces


def _linked_note_faces(word, evidence, figure=None):
    strokes, tree, faces = evidence
    if not faces:
        return []
    source = box(*word["bbox"])
    def at_endpoint(line, point):
        return any(point.equals(Point(p)) for p in (line.coords[0], line.coords[-1]))

    queue = [(int(i), Point(end), [int(i)]) for i in tree.query(source)
             for start, end in (strokes[i].coords, tuple(reversed(strokes[i].coords)))
             if source.covers(Point(start)) and not source.covers(Point(end))]
    found, seen = {}, set()
    while queue:
        index, tip, trail = queue.pop()
        if (index, tip.coords[0]) in seen or len(trail) > 3:
            continue
        seen.add((index, tip.coords[0]))
        hits = [(i, segment, label) for i, segment, label in faces
                if i != index and segment.contains(tip)]
        if hits:
            for i, segment, label in hits:
                found[i, tuple(label["bbox"])] = {
                    "面の番号": f"{figure}-face-{i}" if figure else None, "図": figure,
                    "部材の符号": _literal(label["text"]), "符号の範囲_紙pt": label["bbox"],
                    "面の線_紙pt": [list(p) for p in segment.coords], "引出線_紙pt": [
                        [list(p) for p in strokes[k].coords] for k in trail],
                }
            continue
        for i in tree.query(tip, predicate="intersects"):
            if i not in trail and at_endpoint(strokes[i], tip):
                a, b = strokes[i].coords
                other = b if tip.equals(Point(a)) else a
                queue.append((int(i), Point(other), [*trail, int(i)]))
    return sorted(found.values(), key=lambda row: (row["部材の符号"], row["符号の範囲_紙pt"]))


def collect_notes(pages, roles, shelves, *, outside=(), page_roles=None):
    """S0 の棚を先に引き、同じ文字の再読と別根拠を区別する。"""
    shelf_by_id = {r["番号"]: r["仮置き"] for r in shelves if r.get("仮置き")}
    annotations, standards, height_texts = [], [], []
    standard_material = defaultdict(list)
    page_roles = page_roles or {}
    for page in pages:
        label = f"p{page['page']}"
        by_number = {f["number"]: f for f in page.get("figures", [])}
        for region in [*page.get("blocks", []), *by_number.values()]:
            number = region["number"]
            role = roles.get(number, {}).get("役目")
            if roles.get(number, {}).get("対象外") or number in outside or region.get("kind") in ("旧版", "キープラン") or region.get("keyplan_suspect"):
                continue
            owner = by_number.get(region.get("attached_to"), region)
            owner_number = owner["number"]
            owner_role = roles.get(owner_number, {})
            marked_standard = not region.get("数量に使う", True) or not owner.get("数量に使う", True)
            local_title = _literal(" ".join([owner.get("title") or "", *(owner.get("title_words") or [])]))
            page_title = _literal(" ".join((page.get("title_block") or {}).get("図名の語") or []))
            local_standard = bool(STANDARD_DRAWINGS.search(local_title))
            page_standard = (owner_number in by_number and not owner_role.get("読む")
                             and not owner.get("own_notes") and bool(STANDARD_DRAWINGS.search(page_title)))
            is_standard = marked_standard or local_standard or page_standard
            is_note = (role == "特記仕様" or region.get("kind") in ("注記", "特記仕様")
                       or (region.get("block_kind") == "文字だけ" and page_roles.get(page["page"]) == "特記仕様"))
            first = shelf_by_id.get(region.get("棚"), {}).get("最初の読み") or {}
            raw = grid.figure_raw(region)
            paired = s0.dimension_pairs(raw) if is_standard or is_note or role in ("床伏図・梁伏図", "基礎伏図") else []
            written_dims = {tuple(p["text_bbox"]): p["value"] for p in paired}
            link_evidence = None
            if is_standard:
                # 寸法は升目の原文のまま保持し、文章だけ隣接する行を一つにする。
                dimensions = [w for w in raw.words if tuple(w["bbox"]) in written_dims]
                words = note_paragraphs([w for w in raw.words if tuple(w["bbox"]) not in written_dims])
                words = [*words, *dimensions]
            else:
                words = note_paragraphs(raw.words)
            if not is_standard and (is_note or role in ("軸組図", "断面図", "基礎伏図", "床伏図・梁伏図")
                                    or page_roles.get(page["page"]) in ("軸組図", "断面図", "基礎伏図", "床伏図・梁伏図")):
                height_texts.extend((word["text"], label, number) for word in words)
            for i, word in enumerate(words):
                text = word["text"]
                source = {"番号": f"{number}-text-{i}", "頁": label, "原文": text,
                          "範囲_紙pt": word["bbox"], "棚": region.get("棚"), "図": number,
                          "所属する図": owner_number, "棟": owner_role.get("棟")}
                if not is_standard and owner_role.get("答え待ち"):
                    source["前提の問い"] = [owner_role["答え待ち"]]
                if is_standard:
                    source["所属の根拠"] = ("数量に使わない図の印" if marked_standard else
                                         "図名に標準図の言い回し" if local_standard else "頁の表題に標準図の言い回し")
                    if owner_number != number:
                        source["頼った値"] = [owner_role.get("記録番号") or grid.split_record(owner)]
                if (is_standard and _NOTE_WORDING.search(text)) or (not is_standard and (is_note or _NOTE_WORDING.search(text))):
                    x0, y0, x1, y1 = word["bbox"]
                    dx, dy = (x1 - x0) * ai_roles.REREAD_CROP_MARGIN, (y1 - y0) * ai_roles.REREAD_CROP_MARGIN
                    wide = [x0 - dx, y0 - dy, x1 + dx, y1 + dy]
                    source["読み直し資料"] = {"範囲_紙pt": wide,
                                               "周辺の文字": [w["text"] for w in s0._words_in(raw.words, wide)]}
                if is_standard or (is_note or _NOTE_WORDING.search(text)):
                    if link_evidence is None:
                        link_evidence = _note_faces(raw)
                    if _NOTE_WORDING.search(text) or STANDARD_RULES.search(text):
                        source["適用の候補"] = _linked_note_faces(word, link_evidence, number)
                if is_standard:
                    dim = written_dims.get(tuple(word["bbox"]))
                    same = text if isinstance(first, dict) and text in first.get("数", []) else None
                    related_text = [w["text"] for w in words if w is not word and dim and
                                    related_note_dimensions(w, [p for p in paired if tuple(p["text_bbox"]) == tuple(word["bbox"])])]
                    if dim is not None:
                        mark = tuple(word["bbox"])
                        candidates = [face for other in words if other is not word and any(
                            p["value"] == dim and abs(p["text_bbox"][1] - other["bbox"][1]) <=
                            max(other["bbox"][3] - other["bbox"][1], 1) * NOTE_WORD_GAP_EM
                            for p in paired if tuple(p["text_bbox"]) == mark
                        ) for face in _linked_note_faces(other, link_evidence, number) if STANDARD_RULES.search(other["text"])]
                        if len(candidates) == 1:
                            source.update({"適用の候補": candidates, "部材の符号": candidates[0]["部材の符号"]})
                    description = " ".join(related_text)
                    if local_title and not dim and text.strip():
                        standard_material[local_title].append({
                            "図": owner_number, "頁": label, "原文": text,
                            "範囲_紙pt": word["bbox"], "棟": owner_role.get("棟"),
                        })
                    standards.append({**source, "寸法の文字_mm": dim, "最初の読み": same,
                                      "適用の根拠": description if STANDARD_RULES.search(description) else None,
                                      "対象外の根拠": description if IRRELEVANT.search(description) else None,
                                      "出どころが別か": False, "標準図": True,
                                      "段落": dim is None and bool(_NOTE_WORDING.search(text))})
                elif (is_note or _NOTE_WORDING.search(text)) and text.strip():
                    source["注記の範囲"] = is_note
                    source["既定の候補"] = bool(re.search(r"無印|記載なし", text))
                    reference = (region.get("注記に対応する寸法_mm") or {}).get(text)
                    if not reference:
                        related = related_note_dimensions(word, paired)
                        if related:
                            source["近くにある寸法線"] = [
                                {"原文の範囲_紙pt": p["text_bbox"], "線_紙pt": p.get("line"), "寸法_mm": p["value"]}
                                for p in related
                            ]
                    if not reference and len(source.get("適用の候補", ())) == 1:
                        face = LineString(source["適用の候補"][0]["面の線_紙pt"])
                        lines, tree, _ = link_evidence
                        matched = []
                        for pair in paired:
                            a, b = pair["line"][:2], pair["line"][2:4]
                            ends = []
                            for point in (a, b):
                                end = Point(point)
                                ends.append(any(face.distance(lines[i]) <= 1 and
                                                not face.covers(lines[i])
                                                for i in tree.query(end, predicate="dwithin", distance=1)))
                            if all(ends):
                                matched.append(pair["value"])
                        if len(set(matched)) == 1:
                            reference = matched
                    if reference:
                        source["照合寸法_mm"] = reference
                    source["記録番号"] = f"{source['番号']}-2-11b"
                    annotations.append(source)
    for source in [*standards, *annotations]:
        if "読み直し資料" not in source:
            continue
        text = _literal(source["原文"])
        references = [row for title, rows in standard_material.items() if title in text
                      for row in rows if row["図"] != source["所属する図"] and row["棟"] == source["棟"]]
        if references and len({row["図"] for row in references}) == 1:
            reference = {**references[0], "原文": "\n".join(row["原文"] for row in references),
                         "範囲_紙pt": s0._union([row["範囲_紙pt"] for row in references])}
            source["読み直し資料"]["別の標準図"] = reference
    return {"annotations": annotations, "standards": standards, "height_texts": height_texts}


def reapply_shelf(original, source):
    """確認された注記の原文と適用先をもう一度照合する。"""
    placement = original.get("仮置き") or {}
    first = placement.get("最初の読み")
    value = source.get("値")
    if (source.get("手") not in ("2-11b", "2-11c") or source.get("状態") != "確定"
            or not isinstance(first, dict) or not isinstance(value, dict)):
        return None
    face = value.get("採用した面") or {}
    text = value.get("原文")
    meaning = value.get("意味") or value.get("読み")
    if (not isinstance(text, str) or not text.strip() or first.get("原文") != text
            or not face.get("面の番号") or not first.get("図") or face.get("図") != first["図"] or not meaning):
        return None
    certified = {**source, "頼った値": list(dict.fromkeys([*source["頼った値"], original["番号"]]))}
    return {**original, "仮置き": {**placement, "使う段の手": source["手"],
            "行き先": "決まりに使った（注記の原文と適用面を再照合）",
            "使用先の記録": [source["番号"]]}, "再照合した部材": certified}


def publish_reapplied_notes(stage, changes):
    notes = {}
    for number, record in changes.items():
        value = record["値"]
        if (record["段"] == "S2" and record.get("手") in ("2-11b", "2-11c")
                and record["状態"] == "確定" and isinstance(value, dict) and value.get("採用した面")
                and value.get("原文") and (meaning := value.get("意味") or value.get("読み"))):
            notes[number] = {"種類": "注記", "言い回し": value["原文"], "意味": meaning, "状態": "確定",
                             "根拠の記録": number, "採用した面": value["採用した面"]}
    if not notes:
        return stage
    handoff = stage.get("注記", {})
    existing = [entry for entry in handoff.get("台帳", ()) if entry.get("根拠の記録") not in notes]
    return {**stage, "注記": {**handoff, "台帳": [*existing, *notes.values()]}}
