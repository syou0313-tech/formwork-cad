"""台を表す符号の幾何と、積算時に使う部材の種類を別々に確かめる。"""
import hashlib
import json
from collections import defaultdict

from . import s1_page_roles, s5_stage

PEDESTAL = "基礎の上の台"
KINDS = ("基礎柱", "独立基礎", "布基礎", "柱")
STANDARD = "公共建築数量積算基準（令和5年改定）第4編第1章第2節(2)"


def _evidence(value, job, by_number):
    """第3段が実際に結んだ断面か、符号と部材名が対記された同じ図の注記。"""
    kinds, refs, notes = set(), [], []
    for number in value.get("断面の記録", ()):
        r = by_number.get(number)
        if not r or r["状態"] != "確定" or r["値"].get("符号") != value["符号"]:
            continue
        kind = r["値"].get("部材の種類")
        if kind == PEDESTAL:
            kind = "基礎柱"
        if kind in KINDS:
            kinds.add(kind)
            refs.append(number)
    for word in job.get("原文", ()):
        mark, sep, kind = s1_page_roles.norm(word["text"]).upper().partition(":")
        if not sep or mark != value["符号"] or kind not in (*KINDS, PEDESTAL):
            continue
        kinds.add("基礎柱" if kind == PEDESTAL else kind)
        notes.append({"原文": word["text"], "bbox_紙pt": word["bbox"]})
    return kinds, {"断面の記録": refs, "注記": notes}


def _set_kind(value, kind, evidence):
    value["積算の種類"] = kind
    value["積算の種類の根拠"] = dict(evidence)
    if kind == "基礎柱":
        value["積算の種類の根拠"].update({"判断表": ["ER-DRW-08", "ER-DRW-39"], "基準": STANDARD})


def classify_pedestals(rows, jobs, answers, *, sections=()):
    """同一棟の同じ符号への問いを共有し、幾何の記録や先行する断面・位置の問いを保つ。"""
    by_number = {r["番号"]: r for r in sections}
    pending = defaultdict(list)
    for row in rows:
        value = row["値"]
        if value.get("種類") != PEDESTAL or not value.get("符号") or not value.get("探索結果"):
            continue
        job = jobs[s5_stage._scope_key(value)]
        kinds, evidence = _evidence(value, job, by_number)
        if len(kinds) == 1:
            _set_kind(value, kinds.pop(), evidence)
        else:
            pending[value.get("棟"), value["符号"]].append((row, evidence))

    questions = []
    for (building, symbol), entries in pending.items():
        key = json.dumps([building, symbol], ensure_ascii=False).encode()
        number = "S5-tag-kind-" + hashlib.sha256(key).hexdigest()[:16]
        sample = entries[0][0]
        paper = sample["根拠の位置"].get("紙の上の位置") or {}
        q = s5_stage.question(number, "5-2", jobs[s5_stage._scope_key(sample["値"])],
                              "この符号は何の部材ですか", f"{symbol} の積算の種類を図面から一つに決められない",
                              choices=KINDS, box=paper.get("bbox_pt") or sample["根拠の位置"].get("bbox_紙pt"))
        q.update({"対象": symbol, "棟": building, "差し替える記録": [row["番号"] for row, _ in entries]})
        kind = s5_stage._human(q, answers, KINDS)
        for row, evidence in entries:
            value = row["値"]
            evidence.update({"問いの番号": q["番号"], "出どころ": "人" if kind else "人の確認待ち"})
            _set_kind(value, kind, evidence)
            value["積算の種類の問い"] = q["番号"]
            row["問いの番号"] = row.get("問いの番号") or q["番号"]
        questions.append(q)
    return questions
