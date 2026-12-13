"""保存済みの判定と検算を区別する。回答本文や図面は表示用の結果に入れない。"""
from collections import Counter


NO_RECORDED_ANSWER = "同じ資料に対する録った答えが無い"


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


def member_issues(row, pending):
    """一部材の複数の不足を併記する。記録がないだけでAIや原図の誤りとは判定しない。"""
    if row.get("状態") == "確定":
        return []
    value = row.get("値") or {}
    fields = {"符号": "符号", "種類": "種類", "柱の断面_mm": "断面", "柱の位置_mm": "位置",
              "柱の高さ_mm": "高さ", "柱下端_階相対_mm": "高さ", "接続部材の記録": "接続"}
    issues = {}
    for field in row.get("不足した欄") or ():
        if isinstance(field, str) and (label := fields.get(field.rsplit(" ", 1)[-1])):
            issues[label] = None
    if row.get("状態") == "不明" and (label := pending.get(row.get("問いの番号"))):
        issues[label] = None
    if value.get("積算入力の食い違い"):
        issues["高さの根拠の矛盾"] = None
    if value.get("根拠が無い記録"):
        issues["根拠の欠落"] = None
    return list(issues)
