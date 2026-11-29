"""帳票共通の状態表示。数量・価格は再計算せず、渡された状態だけを説明する。"""


def row_is_excluded(row: dict) -> bool:
    return row.get("calculation_status") == "excluded" or bool(row.get("has_error"))


def row_is_provisional(row: dict) -> bool:
    """仮の値で小計に入れた行（見送りの理由が残る部材を今の値で計算した・確定ではない。2026-11-29 板 T-X0）"""
    return row.get("calculation_status") == "provisional" and not row_is_excluded(row)


def row_review_note(row: dict) -> str:
    from src.services.quantity_validation import PROVISIONAL_NOTE

    parts = []
    if row_is_excluded(row):
        parts.append("未計算（小計対象外）")
    elif row_is_provisional(row):
        parts.append(PROVISIONAL_NOTE)
        parts.extend(str(v) for v in row.get("provisional_reasons", []) if v)
    fields = row.get("missing_fields") or []
    if fields:
        labels = {"width": "幅", "depth": "奥行", "height": "高さ・厚さ",
                  "step_count": "段数", "riser": "蹴上", "tread": "踏面"}
        parts.append("不足: " + "、".join(labels.get(str(v), str(v)) for v in fields))
    parts.extend(str(v) for v in row.get("calculation_errors", []) if v)
    status = row.get("input_status") or {}
    if status.get("confirmation_required") and not status.get("is_confirmed"):
        parts.append("入力未確認")
    parts.extend(str(note) for note in row.get("quantity_notes", []) if note)
    return "／".join(parts)


UNREADABLE_CELL = "読めない"


def _range_numbers(row: dict) -> dict | None:
    """行の候補の幅（数の揃った物だけ）。読めない・記録が無ければ None"""
    entry = row.get("candidate_range")
    if not isinstance(entry, dict) or "unavailable" in entry:
        return None
    if not all(isinstance(entry.get(key), (int, float)) for key in ("area_min", "area_max")):
        return None
    return entry


def _current_area(row: dict) -> float:
    return float(row.get("adopted_area", row.get("formwork_area")) or 0)


def row_candidate_cells(row: dict) -> tuple:
    """仮の数量の頁の「今の面積」「候補の小さい方」「候補の大きい方」（2026-11-29 第 171 回）。読めない時は空欄でなく
    「読めない」"""
    entry = _range_numbers(row)
    if entry is None:
        return _current_area(row), UNREADABLE_CELL, UNREADABLE_CELL
    return _current_area(row), entry["area_min"], entry["area_max"]


def row_range_note(row: dict) -> str:
    """仮の行の幅の文（読めない理由・幅の出し方の注記）"""
    from src.services.quantity_validation import RANGE_NOT_RECORDED, candidate_range_text

    entry = row.get("candidate_range")
    return candidate_range_text(entry if isinstance(entry, dict) else {"unavailable": RANGE_NOT_RECORDED})


def _range_totals(rows: list[dict]) -> dict:
    from src.utils.jis_round import jis_round

    readable = [entry for entry in (_range_numbers(row) for row in rows) if entry is not None]
    unreadable = [row for row in rows if _range_numbers(row) is None]
    return {"count": len(rows), "current": jis_round(sum(_current_area(row) for row in rows), 2),
            "low": jis_round(sum(float(e["area_min"]) for e in readable), 2) if readable else None,
            "high": jis_round(sum(float(e["area_max"]) for e in readable), 2) if readable else None,
            "unreadable": len(unreadable), "unreadable_current": jis_round(sum(_current_area(r) for r in unreadable), 2)}


def _range_words(totals: dict) -> str:
    if totals["low"] is None:
        return "候補の幅 読めない"
    return f"候補の幅 {totals['low']:.2f}〜{totals['high']:.2f}㎡"


def provisional_floor_lines(rows: list[dict]) -> list[str]:
    """仮の数量の頁の、階ごとの 1 行（保留の部材の数・今の面積・候補の幅・幅の読めない部材）。候補の幅は幅の読める
    部材だけの和（幅の読めない部材の今の面積は幅に入れない。0 や今の値で埋めない）"""
    floors: dict[str, list[dict]] = {}
    for row in rows:
        if row_is_provisional(row):
            floors.setdefault(str(row.get("floor_name") or "階なし"), []).append(row)
    lines = []
    for floor, items in floors.items():
        totals = _range_totals(items)
        unreadable = f"幅の読めない部材 {totals['unreadable']}"
        if totals["unreadable"]:
            unreadable += f"（今 {totals['unreadable_current']:.2f}㎡・幅に入れていない）"
        lines.append(f"{floor} 保留 {totals['count']} 部材・保留の面積 今 {totals['current']:.2f}㎡"
                     f"（{_range_words(totals)}・{unreadable}）")
    return lines


def provisional_range_notice(rows: list[dict]) -> str:
    """注記の「仮の数量を含む部材 N件」に続ける全体の候補の幅（仮の行が無ければ空）"""
    items = [row for row in rows if row_is_provisional(row)]
    if not items:
        return ""
    totals = _range_totals(items)
    text = f"・{_range_words(totals)}（保留の面積 今 {totals['current']:.2f}㎡"
    if totals["unreadable"]:
        text += f"・幅の読めない部材 {totals['unreadable']}件は幅に入れていない"
    return text + "）"


WATCH_RESULT_LABELS = {"ok": "問題なし", "suspect": "疑い", "skipped": "対象外"}
WATCH_STATE_LABELS = {"unanswered": "未回答", "stale": "答え直し", "auto": "推奨で進めた", "notified": "知らせ",
                      "answered": "答えた"}


def watch_amount(row: dict) -> str:
    """疑いの見込みの書き方（画面・帳票の別紙と別頁で同じ）。見込みが 0 の問いは「約 0〜0㎡」でなく文にする
    （疑いの amount_note か「量の分かる不足は無し」・2026-11-14 壁打ち）"""
    from src.services.watches.core import suspicion_amount

    return suspicion_amount(row)


def watch_chosen_label(row: dict) -> str | None:
    return next((o["label"] for o in row.get("options") or [] if o.get("value") == row.get("chosen")), None)


def watch_notice(data: dict) -> str | None:
    """見張りの片付いていない疑い（2026-11-12・計画の追記 9）。帳票は未確定にするが、合計の名前は変えない。
    承認（確定）済みの帳票には出さない（承認の後は答えを書けず、未確定から戻れなくなるため。承認の時の見張りの
    結果は承認の記録に残っている）"""
    from src.services.watches.core import amount_range, watch_down_text
    from src.services.watches.overcount import overcount_sentence

    if data.get("report_status") == "approved":
        return None
    watch = data.get("watch") or {}
    if watch.get("error"):
        return "未確定：見落としの疑いを確かめられませんでした（別紙「見張り」）"
    totals = watch.get("totals") or {}
    # 数えすぎの恐れの側（2026-11-14・決め 2）は、不足の見込みと別の句にする（1 つの数に足し引きしない）
    over = overcount_sentence(watch.get("overcount"))
    # 一部の見張りが落ちた時は、ほかの疑いが無くても未確定にする（2026-11-21・C0 (4)。確かめていない物を確定に見せない）
    down = watch_down_text(watch)
    if not totals.get("unresolved") and not over and not down:
        return None
    parts = [down] if down else []
    if totals.get("unresolved"):
        parts.append(f"見落としの疑い {totals['unresolved']}件")
        numbers = amount_range(totals.get("unresolved_low_m2"), totals.get("unresolved_high_m2"))
        if numbers:
            parts.append(f"不足の見込み 約{numbers}㎡")
        if totals.get("unresolved_unknown"):
            parts.append(f"量の分からない疑い {totals['unresolved_unknown']}件")
    if over:
        parts.append(over)
    return "未確定：" + "・".join(parts) + "（別紙「見張り」）"


def watch_condition_notes(watch: dict | None) -> list[str]:
    """人が「別途」「除外」と答えた疑いの見積条件の文（積算の扱いに足して帳票に刷る）"""
    return [f"見積条件：{condition}" for condition in (watch or {}).get("conditions") or []]


def append_before_stale(notes: list[str] | None, extra: list[str]) -> list[str]:
    """積算の扱いの注記に文を足す。要再計算の注記は上の扱い全部にかかるので最後に置く"""
    from src.services.calculation_staleness import STALE_RULE_NOTE

    notes = list(notes or [])
    stale = [note for note in notes if note == STALE_RULE_NOTE]
    return [note for note in notes if note != STALE_RULE_NOTE] + list(extra) + stale


def with_watch_conditions(notes: list[str] | None, watch: dict | None, *, approved: bool = False) -> list[str]:
    """積算の扱いの注記に、見張りの答えの見積条件の文と、未回答の前提（数えすぎの恐れの側・2026-11-14 決め 2）を足す
    （要再計算の注記は最後のまま）。承認済みの帳票には未回答の前提を足さない（未確定の文と同じ・承認の時の記録が残る）"""
    from src.services.watches.overcount import overcount_premises

    premises = [] if approved else overcount_premises((watch or {}).get("overcount"))
    return append_before_stale(notes, watch_condition_notes(watch) + premises)


def _one_line(text) -> str:
    """根拠の文の行の区切り（画面は行を分けて出す・2026-11-14 壁打ち）を、紙の 1 行の文では続けて書く。行は「。」か
    括弧で終わるので区切りの文字は足さない（PDF の描画は改行の文字を描けない所がある）"""
    return "".join(str(text or "").split("\n"))


def watch_report_lines(data: dict) -> list[str]:
    """確かめた項目と見落としの疑いの行（PDF の別頁・Excel の別紙と同じ中身）。見張りの結果が無ければ空"""
    watch = data.get("watch")
    if not watch:
        return []
    lines = ["見張り（ソフトが正解を見ずに確かめた項目と、見落としの疑い）"]
    for check in watch.get("checks") or []:
        lines.append(f"［{WATCH_RESULT_LABELS.get(check.get('result'), check.get('result'))}］{check.get('label')}"
                     f" — {check.get('target')}：{check.get('detail')}")
    for row in watch.get("suspicions") or []:
        chosen = watch_chosen_label(row)
        lines.append(f"疑い：{row.get('title')}（{watch_amount(row)}）"
                     f"{WATCH_STATE_LABELS.get(row.get('state'), row.get('state'))}"
                     + (f"：{chosen}" if chosen else "") + f"。{_one_line(row.get('evidence'))}")
    # 数えすぎの恐れの側（2026-11-14・決め 2）。不足の見込みと別の行にする
    for item in overcount_rows(watch):
        lines.append(f"数えすぎの恐れ：{item['title']}（{item['amount']}）未回答。{item['detail']}")
    return lines


def overcount_rows(watch: dict | None) -> list[dict]:
    """数えすぎの恐れの側の行（別紙・別頁の材料）。量は「約 low〜high」か「不明」、要再計算なら最後の計算の値と添える"""
    from src.services.watches.core import amount_range

    overcount = (watch or {}).get("overcount") or {}
    rows = []
    for item in overcount.get("items") or []:
        numbers = amount_range(item.get("over_low_m2"), item.get("over_high_m2"))
        if item.get("over_high_m2") is None:
            amount = "量は不明"
        else:
            amount = f"約{numbers}㎡" if numbers else "量の分かる数えすぎは無し"
        if overcount.get("stale"):
            amount += "・最後の計算の値"
        rows.append({"title": item.get("title"), "amount": amount, "detail": item.get("detail"),
                     "low": item.get("over_low_m2"), "high": item.get("over_high_m2")})
    return rows


def append_watch_sheet(workbook, data: dict) -> None:
    """確かめた項目と見落としの疑いの別紙（2026-11-12・計画の追記 9）。見張りの結果が無ければ足さない"""
    watch = data.get("watch")
    if not watch:
        return
    from openpyxl.styles import Alignment, Font

    from src.services.watches.core import amount_range
    sheet = workbook.create_sheet("見張り")
    sheet.append(["区分", "見張り・見出し", "対象", "結果・状態", "見込み（㎡）", "内容"])
    for check in watch.get("checks") or []:
        sheet.append(["確かめた項目", check.get("label"), check.get("target"),
                      WATCH_RESULT_LABELS.get(check.get("result"), check.get("result")), "", check.get("detail")])
    for row in watch.get("suspicions") or []:
        # 見込みが 0 の疑いは「0〜0」でなく 0（内容の欄の文が理由を言う・2026-11-14 壁打ち）
        amount = (amount_range(row.get("low_m2"), row["high_m2"]) or "0") if row.get("high_m2") is not None else "不明"
        chosen = watch_chosen_label(row) or ""
        state = WATCH_STATE_LABELS.get(row.get("state"), row.get("state"))
        sheet.append(["見落としの疑い", row.get("title"), "・".join(row.get("location", {}).get("floors") or []),
                      f"{state}{'：' + chosen if chosen else ''}", amount, row.get("evidence")])
    for item in overcount_rows(watch):
        amount = (amount_range(item["low"], item["high"]) or "0") if item["high"] is not None else "不明"
        sheet.append(["数えすぎの恐れの側", item["title"], "", "未回答", amount, item["detail"]])
    for letter, width in {"A": 14, "B": 26, "C": 22, "D": 26, "E": 16, "F": 80}.items():
        sheet.column_dimensions[letter].width = width
    for cells in sheet.iter_rows():
        for cell in cells:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    sheet.print_title_rows = "1:1"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0


def report_notice(data: dict) -> dict:
    completion = data.get("completion") or {}
    excluded = int(completion.get("excluded_count") or 0)
    unconfirmed = int(completion.get("unconfirmed_count") or 0)
    provisional = int(completion.get("provisional_count") or 0)
    partial = completion.get("status") == "partial" or excluded > 0 or provisional > 0
    stale = data.get("stale_warning") is not None
    watch_text = watch_notice(data)
    draft = data.get("report_status") != "approved" or partial or unconfirmed > 0 or stale or bool(watch_text)
    label = "未確定" if draft else "承認済み"
    if partial:
        label += "／計算済み小計"
    notice = f"未計算 {excluded}件／未確認 {unconfirmed}件"
    if provisional:
        # 仮の値で小計に入れた部材（確かめ待ち）。確定の数量と取り違えないよう件数を刷る
        notice += f"／仮の数量を含む部材 {provisional}件（確かめ待ち・確定ではありません）"
        # 全体の候補の幅（2026-11-29 第 171 回）。合計には入れない（合計は今の値のまま）
        notice += provisional_range_notice(data.get("results", data.get("details", [])))
    review_count = sum(bool(row.get("quantity_notes"))
                       for row in data.get("results", data.get("details", [])))
    if review_count:
        notice += f"／型枠の検証範囲注記 {review_count}件（部材別の注記を確認）"
    coverage = completion.get("drawing_coverage") or {}
    if coverage:
        notice += (f"／図面照合: 未確認 {coverage.get('pending_page_count', 0)}頁"
                   f"・処理失敗 {coverage.get('failed_page_count', 0)}頁"
                   f"・対象外確認 {coverage.get('excluded_page_count', 0)}頁")
        notice += "".join("／" + str(reason) for reason in coverage.get("issues", []))
    if stale:
        notice += "／再計算待ち（保存値には更新途中の数量を含む場合があります）"
    if watch_text:
        notice += "／" + watch_text
    return {
        "label": label,
        "notice": notice,
        "quantity_label": "計算済み小計" if partial else "合計",
        "is_partial": partial,
        "is_draft": draft,
    }


def append_quantity_review_sheet(workbook, data: dict) -> None:
    """Keep model limits visible even for members with calculated quantities."""
    rows = [row for row in data.get("results", []) if row.get("quantity_notes")]
    if not rows:
        return
    from openpyxl.styles import Alignment, Font
    sheet = workbook.create_sheet("数量の検証範囲")
    sheet.append(["符号", "種別", "階", "対象数量", "検証範囲・採用時の確認事項"])
    for row in rows:
        sheet.append([row.get("member_name", row.get("name", "")),
                      row.get("member_type", row.get("type", "")), row.get("floor_name", ""),
                      "型枠面積", "／".join(row["quantity_notes"])])
    for letter, width in {"A": 25, "B": 14, "C": 14, "D": 17, "E": 75}.items():
        sheet.column_dimensions[letter].width = width
    for cells in sheet.iter_rows():
        for cell in cells:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in range(2, len(rows) + 2):
        sheet.row_dimensions[row].height = 64
    sheet.freeze_panes = "A2"
    sheet.print_title_rows = "1:1"
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
