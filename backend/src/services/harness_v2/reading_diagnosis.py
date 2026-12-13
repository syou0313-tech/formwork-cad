"""保存済みの判定と検算を区別する。回答本文や図面は表示用の結果に入れない。"""
from collections import Counter, defaultdict


NO_RECORDED_ANSWER = "同じ資料に対する録った答えが無い"
MAX_LOCATION_EXAMPLES = 8


def same_value(first, second):
    return {k: v for k, v in first.items() if k != "根拠"} == {
        k: v for k, v in second.items() if k != "根拠"
    }


def is_unknown(qid, answer):
    if qid == "Q5":
        return answer["幅"] is None and answer["せい"] is None
    if qid == "Q10":
        return all(answer[key] is None for key in ("天端", "下端", "せい"))
    if qid == "Q13":
        return all(row["種類"] == "不明" for row in answer["決まり"])
    keys = {
        "Q2": "役目",
        "Q3": "名前",
        "Q4": "境",
        "Q7": "答え",
        "Q8": "種類",
        "Q9": "端",
        "Q14": "種類",
        "Q15": "意味",
        "Q16": "階",
    }
    return answer.get(keys.get(qid)) == "不明"


# 表示には固定の案内だけを使う。過去の回答がない場合、実際の判読能力は評価できない。
GUIDANCE = {
    "再生記録なし": "同じ問い・試行の保存回答がありません。元の実行記録を確認してください。",
    "再生画像の不一致": "保存時と画像が異なります。原図の切り出し範囲と描画条件を確認してください。",
    "再生指示文の不一致": "保存時と質問が異なります。質問の内容と版を確認してください。",
    "再生回答なし": "同じ条件の保存回答がありません。質問と画像を確認してください。",
    "未送信": "送信条件と停止理由を確認してください。",
    "応答取得失敗": "読取サービスから回答を取得できませんでした。",
    "回答形式の不一致": "回答の項目、単位、選択肢を確認してください。",
    "AIが判読不能と回答": "原図の文字と切り出し範囲を確認してください。",
    "再読取の不一致": "初回と再読取の答えを原図と照合してください。",
    "検算不一致": "回答と図面の寸法・位置を照合してください。",
    "検算待ち": "回答を採用するための根拠が未確認です。",
    "対応先なし": "回答がどの部材に対応するか確認してください。",
}


def classify(receipt):
    """問い単位の最終結果。試行の途中で失敗しても、成功した回答を優先する。"""
    question = receipt.get("AI の問い") or {}
    qid = (receipt.get("指示文") or {}).get("型")
    first = question.get("答え")
    reread = receipt.get("読み直しの問い")
    if reread:
        question = reread
    answer = question.get("答え")
    links = receipt.get("採用した段の記録") or []
    check = receipt.get("段の検算") or {}
    if answer is None:
        if (receipt.get("記録") or {}).get("出どころ") == "人" and question.get("状態") == "呼ばなかった":
            return "人の確認済み"
        attempts = receipt.get("試行") or []
        if reread:
            attempts = [r for r in attempts if r.get("型") == "Q11"] or reread.get("試行") or []
        last = attempts[-1] if attempts else {}
        code = last.get("理由") or question.get("理由")
        if code == NO_RECORDED_ANSWER:
            return {"画像": "再生画像の不一致", "指示文": "再生指示文の不一致",
                    "記録なし": "再生記録なし"}.get(last.get("再生不一致"), "再生回答なし")
        if last.get("呼ばなかった") or question.get("状態") == "呼ばなかった":
            return "未送信"
        if "壊れた答え" in last or code in ("E_AI_PARSE", "E_AI_TRUNCATED"):
            return "回答形式の不一致"
        return "応答取得失敗" if last.get("成功") is False else "判定記録不足"
    if isinstance(answer, dict):
        try:
            if is_unknown(receipt.get("元の型") or qid, answer):
                return "AIが判読不能と回答"
        except (KeyError, TypeError):
            return "判定記録不足"
    if reread and isinstance(first, dict) and isinstance(answer, dict) and not same_value(first, answer):
        return "再読取の不一致"
    if check.get("採否") == "通らない":
        if check.get("結果") == "通った":
            if check.get("読み直す前の答え") is None:
                return "判定記録不足"
            return "再読取の不一致"
        return "検算不一致"
    if check.get("採否") == "未":
        return "検算待ち"
    if (receipt.get("記録") or {}).get("確かめ") == "通らない":
        return "検算不一致"
    if not links:
        return "対応先なし"
    if all(r.get("支えの候補外") for r in links):
        return "支えの候補外"
    if any(r.get("確かめ") == "通った" and r.get("状態") in ("確定", "仮")
           and r.get("出どころ") == ("AI:Q11" if reread else f"AI:{qid}") and not r.get("支えの候補外") for r in links):
        return "照合して採用"
    return "検算待ち" if any(r.get("確かめ") == "未" for r in links) else "記録のみ"


def counts(receipts):
    return dict(Counter(classify(r) for r in receipts))


MEMBER_GUIDANCE = {
    "符号": "伏図の符号と部材リストの対応を確認してください。",
    "種類": "部材の種類を凡例・断面と照合してください。",
    "断面": "断面リストの幅とせいを確認してください。",
    "位置": "伏図の通り芯と部材の位置を確認してください。",
    "高さ": "階高・部材の上下端を断面図と照合してください。",
    "接続": "柱に接する部材を確認してください。",
    "厚さの回答待ち": "基礎の厚さを断面図で確認してください。",
    "積算の種類の回答待ち": "符号に対応する積算区分を確認してください。",
    "高さの根拠の矛盾": "部材と高さの記録で採用した値を照合してください。",
    "根拠の欠落": "数量の根拠となる元の記録を確認してください。",
}


def issue_stages(row, pending):
    """一部材の複数の不足を併記する。記録がないだけでAIや原図の誤りとは判定しない。"""
    if row.get("状態") == "確定":
        return {}
    value = row.get("値") or {}
    fields = {"符号": "符号", "種類": "種類", "柱の断面_mm": "断面", "柱の位置_mm": "位置",
              "柱の高さ_mm": "高さ", "柱下端_階相対_mm": "高さ", "接続部材の記録": "接続"}
    issues = {}
    for field in row.get("不足した欄") or ():
        if isinstance(field, str) and (label := fields.get(field.rsplit(" ", 1)[-1])):
            stage = field.partition(" ")[0].split("/")[-1]
            issues[label] = stage if stage in {f"S{i}" for i in range(12)} else "S11"
    if row.get("状態") == "不明" and (label := pending.get(row.get("問いの番号"))):
        issues[label] = "S7" if label == "厚さの回答待ち" else "S6"
    if value.get("積算入力の食い違い"):
        issues["高さの根拠の矛盾"] = "S7"
    if value.get("根拠が無い記録"):
        issues["根拠の欠落"] = "S11"
    return issues


def member_issues(row, pending):
    return list(issue_stages(row, pending))


# 段の照合で分かった範囲だけを案内する。理由には回答本文や記録番号を転記しない。
REASONS = {
    "図の縮尺の行き先": "数量に使う図の縮尺について、確定・再確認の予定・質問のいずれも確認できません。",
    "頁の取り出し": "取り出せなかった頁に確認の問いがありません。",
    "画像の扱い": "画像の差し替え待ち・手拾い・差し替え済みの記録を確認できません。",
    "頁の行き先": "読み取る頁に役目も確認の問いもありません。",
    "頁の役目": "読み取る頁の役目が決まっていません。",
    "通り芯の確認": "線を通り芯に使うかが未確認で、この線に頼る位置を決められません。",
    "符号": "数量の入力に部材の符号がありません。",
    "種類": "数量の入力に部材の種類がありません。",
    "断面": "断面寸法が未確認です。",
    "位置": "柱の位置が未確認です。",
    "高さ": "高さまたは下端の基準が未確認です。",
    "接続": "接続する部材の記録が不足しています。",
    "厚さの回答待ち": "基礎の厚さを決める回答が必要です。",
    "積算の種類の回答待ち": "基礎の上の台の積算区分が未確認です。",
    "高さの根拠の矛盾": "部材と高さの記録で積算入力が一致していません。",
    "根拠の欠落": "参照先の記録まで根拠をたどれません。",
    "部材と結べない符号": "伏図の符号から対応する部材の記録をたどれません。",
    "数量記録なし": "部材に対応する数量の記録がありません。",
    "支えの符号の競合": "同じ輪郭を指す同じ種類の符号が複数あります。",
    "支えの位置": "支えの符号と交点または輪郭の対応が未確認です。",
    "梁の支え": "梁の両端を支える別々の部材を特定できていません。",
    "梁の接続": "両端の支えの候補はありますが、梁との接続は未確認です。",
    "梁の配置": "両端の接続は支持面と照合できています。梁の区分・配置は未確認です。",
    "梁の区分・配置": "両端の支えの面から内法を仮に算出しました。梁の区分・配置と接続は未確認です。",
    "梁の長さ": "梁の端の面から面までの長さが未確認です。",
    "梁の幅": "梁の幅の記録が不足しています。",
    "行き先不明": "読み取った値の使用先が決まっていません。",
    "未処理": "前の段からの引き渡しに漏れが記録されています。",
}
ACTIONS = {
    **MEMBER_GUIDANCE,
    "図の縮尺の行き先": "該当頁の縮尺表記と図の範囲を確認し、受付で縮尺を確認してください。",
    "頁の取り出し": "該当頁を原図で開けるか確かめ、受付の記録を確認してください。",
    "画像の扱い": "該当頁の画像部分を確認し、原図の差し替えか手拾いの記録を確認してください。",
    "頁の行き先": "該当頁の表題欄と図面リストを照らし、読取対象と頁の役目を確認してください。",
    "頁の役目": "原図の表題欄と図面リストを照らし、頁の役目を選んでください。",
    "通り芯の確認": "原図で線の両端と寸法線を確認し、通り芯に使う場合は名前を入力してください。",
    "部材と結べない符号": "伏図で符号が指す線や輪郭を確認し、部材リストと照合してください。",
    "数量記録なし": "部材の確認待ちや数量への引き渡し状況を確認してください。",
    "支えの符号の競合": "原図で引出線と支えの外周を確認し、対応する符号を選んでください。",
    "支えの位置": "伏図で符号に対応する通り芯の交点と支えの外周を確認してください。",
    "梁の支え": "梁の両端に接する柱・基礎と、その面の位置を確認してください。",
    "梁の接続": "伏図で梁の始端と終端がそれぞれどの支えの面に接するか確認してください。",
    "梁の配置": "伏図で梁の区分と配置を確認し、仮の内法寸法を照合してください。",
    "梁の区分・配置": "伏図で梁の区分と配置を確認し、両端の接続と内法寸法を照合してください。",
    "梁の長さ": "梁の両端の面と伏図の内法寸法を照合してください。",
    "梁の幅": "伏図の二本線の間隔と断面リストの幅を照合してください。",
    "行き先不明": "原図で読み取った値の適用先と、対象外にする根拠を確認してください。",
    "未処理": "該当する段の照合元と引き渡し先の記録を確認してください。",
}


def finding(label, stage):
    return {"項目": label, "段": stage, "理由": REASONS[label], "次の操作": ACTIONS[label]}


def excluded(raw):
    value = raw.get("値")
    value = value if isinstance(value, dict) else {}
    route = (raw.get("仮置き") or {}).get("行き先") or value.get("行き先") or ""
    return bool(raw.get("差し替え先") or value.get("対象外") or value.get("支えの候補外")
                or raw.get("対象") in ("支えの候補から外した四角", "部材の線ではない対", "部材に使わない線の対")
                or value.get("種類") in ("支えではない", "型枠に関係しない")
                or str(route).partition("（")[0] in ("参考として残した", "関係しない", "部材でない"))


def shape_issues(raw, value):
    """記録していない欄と、測ったが未決の欄を分ける。"""
    if raw.get("状態") not in ("不明", "仮"):
        return ()
    if raw.get("対象") in ("支え符号の交点待ち", "符号から起こした支え", "交点の支え"):
        if value.get("探索結果") == "符号が競合":
            return ("支えの符号の競合",)
        if value.get("探索結果") in ("交点待ち", "見つからない", "複数"):
            return ("支えの位置",)
        if value.get("探索結果") == "断面の問いが先":
            return ("断面",)
    if raw.get("対象") not in ("梁端と支えの照合", "梁の形"):
        return ()
    issues = []
    if "幅_mm" in value and value["幅_mm"] is None:
        issues.append("梁の幅")
    ends = value.get("両端の支え")
    connected = value.get("両端の接続")
    # 第5段で仮に選んだ支えと、第6段で照合した接続は別の証拠。
    supported = isinstance(ends, dict) and ends.get("始端") and ends.get("終端") and ends["始端"] != ends["終端"]
    if isinstance(connected, list) and (len(connected) != 2 or not all(connected) or connected[0] == connected[1]):
        if not supported:
            issues.append("梁の支え")
        elif value.get("柱面で切った仮の長さ_mm") and value.get("区分の配置待ち"):
            issues.append("梁の区分・配置")
        else:
            issues.append("梁の接続")
    elif isinstance(connected, list) and supported and value.get("区分の配置待ち") and value.get("接続の根拠"):
        issues.append("梁の配置")
    elif not isinstance(connected, list) and isinstance(ends, dict) and not supported:
        issues.append("梁の支え")
    elif any(k in value for k in ("内法の長さ_mm", "長さ_mm")) and not (
            value.get("内法の長さ_mm") or value.get("長さ_mm")):
        issues.append("梁の長さ")
    return issues


def diagnose(history, quantity, heights, *, mark_only=False, represented=False, waiting=False):
    if quantity and quantity["state"] in ("確定", "手拾い") or any(r["excluded"] for r in history):
        return []
    if mark_only:
        if represented:
            return []
        return [finding("支えの位置", "S5") if waiting else finding("部材と結べない符号", "S4")]

    findings = {}
    for r in history:
        for label in r["shape_issues"]:
            findings.setdefault(label, finding(label, r["stage"]))
    if quantity:
        for label, stage in quantity["issue_stages"].items():
            findings[label] = finding(label, stage)
    if "梁の配置" in findings:
        findings.pop("梁の区分・配置", None)
    if "梁の区分・配置" in findings or "梁の配置" in findings:
        findings.pop("梁の接続", None)
        findings.pop("梁の長さ", None)
    if {"梁の配置", "梁の区分・配置", "梁の接続"}.intersection(findings):
        findings.pop("梁の支え", None)
        findings.pop("接続", None)
    if not {"高さの根拠の矛盾", "厚さの回答待ち"}.intersection(findings):
        if heights and all(r["state"] == "不明" for r in heights):
            findings["高さ"] = finding("高さ", "S7")
        elif quantity and any(t.startswith(("高さの基準", "下端の高さ")) for t in quantity["unconfirmed"]):
            findings["高さ"] = finding("高さ", "S7")
    if not quantity and not findings:
        findings["数量記録なし"] = finding("数量記録なし", "S11")
    return list(findings.values())


class Coverage:
    """数量や行ができる前の記録を番号で突合する。元の図や回答は保持しない。"""

    def __init__(self, place_of):
        self.place_of = place_of
        self.entries = {}
        self.ignored = set()
        self.locations = {}

        self.page_gaps = {}
        self.missing_scales = set()
        self.unassigned = set()
        self.role_questions = defaultdict(list)
        self.pages = {}

    def page(self, row):
        page = row.get("page")
        if type(page) is not int or page < 1:
            return
        if not row.get("使う") or row.get("版の保留") or row.get("役目") == "型枠に関係しない":
            self.pages[page] = "対象外"
            return
        if not row.get("役目"):
            self.pages[page] = "図名待ち" if row.get("図名の問い") else "役目なし"
            return
        self.pages[page] = "役目あり"
        for fig in row.get("図") or ():
            if (fig.get("s0") in self.missing_scales and fig.get("読む") and not fig.get("答え待ち")
                    and not fig.get("流し直し待ち") and fig.get("縮尺の状態") != "確定"
                    and not fig.get("縮尺不要") and fig.get("役目") != "型枠に関係しない"):
                self.page_gaps.setdefault(page, "図の縮尺の行き先")

    def gate(self, stage, gate):
        if stage == "S0":
            self.missing_scales.update(gate.get("行き先の無い図") or ())
            for field, label in (("問いの無い取り出せない頁", "頁の取り出し"),
                                 ("印の無い画像の頁", "画像の扱い"), ("印の無い画像の部分", "画像の扱い")):
                for page in gate.get(field) or ():
                    if type(page) is int and page > 0:
                        self.page_gaps.setdefault(page, label)
            return
        if stage == "S1":
            self.unassigned.update(p for p in gate.get("行き先の無い頁") or () if type(p) is int and p > 0)
            return
        for measure in (gate, *(gate.get("手ごとの数") or {}).values()):
            for number in measure.get("漏れの記録") or ():
                self.entries.setdefault(number, ("未処理", stage, number))
        for number in gate.get("問いへ未接続") or ():
            self.entries.setdefault(number, ("行き先不明", stage, number))

    def record(self, stage, raw):
        number, target = raw["番号"], raw.get("対象")
        value = raw.get("値")
        if excluded(raw):
            self.ignored.add(number)
            return
        if not isinstance(value, dict):
            return
        symbol = value.get("符号")
        if isinstance(symbol, str) and symbol.strip() and symbol.strip() not in (number, "不明", "未確認", "未記録"):
            page = self.place_of(raw)["頁"]
            if page and page > 0:
                position = (page, symbol.strip())
                if self.locations.setdefault(number, position) != position:
                    self.locations[number] = None
        if stage == "S2" and target == "通り芯か確かめる線" and raw.get("状態") == "不明":
            self.entries[number] = ("通り芯の確認", stage, number)
        if stage == "S4" and target == "伏図の符号と位置" and value.get("符号") not in (None, "", "不明"):
            self.entries.setdefault(number, ("部材と結べない符号", stage, number))
        if stage != "S8":
            return
        if target == "確定値の根拠の欠落" and value.get("元の記録"):
            self.entries[value["元の記録"]] = ("根拠の欠落", stage, number)
        if target == "棚の行き先" and value.get("行き先") == "後回し" and (
                value.get("行き先の内訳") == "行き先が決まらない" or value.get("保留の理由") == "行き先が決まらない"):
            self.entries[value.get("棚の記録") or number] = ("行き先不明", stage, number)
        if target == "線の対の行き先" and value.get("行き先") in (None, "質問", "不明"):
            # 線だけの候補は数えない。元の札・部材の記録を特定できるものに絞る。
            options = value.get("行き先の候補")
            candidates = options.values() if isinstance(options, dict) else ()
            if any(isinstance(v, dict) and not v.get("対象外") and v.get("行き先") != "部材でない"
                   and any(v.get(k) not in (None, "", "不明", [], {}) for k in ("部材の番号", "符号", "符号の札", "候補の札"))
                   for v in (value, *candidates)):
                self.entries[number] = ("行き先不明", stage, number)

    def project(self, rows, linked, graph, shown):
        counts = Counter()
        examples = defaultdict(dict)
        # 一頁につき一件。図の個別の答え待ちや版の保留を、頁の役目の未判定とは数えない。
        for page in sorted(self.page_gaps.keys() | self.unassigned | self.role_questions.keys()):
            status = self.pages.get(page)
            if status == "対象外":
                continue
            question = None
            if page in self.page_gaps:
                label, stage = self.page_gaps[page], "S0"
            elif status == "役目なし" and any(q in shown for q in self.role_questions[page]):
                label, stage = "頁の役目", "S1"
                question = next((shown[q] for q in self.role_questions[page] if shown.get(q)), None)
            elif page in self.unassigned and status in (None, "役目なし"):
                label, stage = "頁の行き先", "S1"
            else:
                continue
            key = label, stage, question
            counts[key] += 1
            if not question and len(examples[key]) < MAX_LOCATION_EXAMPLES:
                examples[key][page, None] = None
        by_id = {r["番号"]: r for r in rows}
        for number, (label, stage, proof) in self.entries.items():
            if number in self.ignored or proof in self.ignored or number in graph.candidates:
                continue
            affected = linked.get(number) or linked.get(proof)
            if affected:
                if label != "部材と結べない符号":
                    for row_id in affected:
                        issues = by_id[row_id]["読取診断"]
                        if not any(d["項目"] == label for d in issues):
                            issues.append(finding(label, stage))
                continue
            # 画面の一覧に残った問いだけを案内する。答え済みや上限外の番号は出さない。
            qids = (*graph.pending.get(proof, ()), *graph.pending.get(number, ()))
            if label == "通り芯の確認" and not any(qid in shown for qid in qids):
                continue
            question = next((shown[qid] for qid in qids if shown.get(qid)), None)
            key = label, stage, question
            counts[key] += 1
            if not question and (location := self.locations.get(number)) and len(examples[key]) < MAX_LOCATION_EXAMPLES:
                examples[key][location] = None
        diagnostics = []
        for (label, stage, question), count in counts.items():
            item = {**finding(label, stage), "件数": count}
            if question:
                item["問いの番号"] = question
            if locations := examples.get((label, stage, question)):
                item["対応箇所の例"] = [{"頁": page, "符号": symbol} if symbol else {"頁": page}
                                      for page, symbol in locations]
            diagnostics.append(item)
        return diagnostics
