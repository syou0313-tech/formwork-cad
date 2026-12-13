"""見張り（見落としの疑い）の共通の形（計画の追記 9・2026-11-12）。

見張りは、ソフトが正解を見ずに「読めていない・足りない所」を見つけ、不足の量の幅と質問を付けて示す。
- 判定は DB の中身だけを材料にする純関数（AI を使わない・費用 0）。結果は開くたびに作り直し、保存しない。
- 保存するのは人の答えだけ（案件の設定の保護するキー `watch_answers`・専用の入口からだけ書く）。
- 見込みは下限〜上限の㎡。出せない時は None（画面と帳票では「不明」。0 にしない）。
- 質問は不足の見込みの大きい順。小さいものは推奨の答えで進め、「推奨で進めたもの」としてまとめて見せる。
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import math
from typing import Any

WATCH_VERSION = "7"
SETTING_ANSWERS = "watch_answers"
THRESHOLD_PREFIX = "threshold:"

# 区切りの値の既定。案件ごとに人が理由を付けて直せる（`watch_answers` の "threshold:<名前>"）。
# 計算の指紋に入っている calculation_constants.py には置かない（見張りは数量を変えない）
DEFAULT_THRESHOLDS: dict[str, float] = {
    "flag_fraction": 0.05,               # 範囲に対して、覆われていない割合がこれ以上なら気づく
    "flag_min_m2": 20.0,                 # 覆われていない面積がこれ以上なら気づく
    "small_share": 0.01,                 # 見込みの上限が、全部の見込みの上限の合計のこれ未満なら推奨で進める
    "small_m2": 10.0,                    # または、見込みの上限がこれ未満なら推奨で進める
    "coverage_low_default": 0.85,        # 比べるほかの階が無い時の、覆われ方の下限
    "formwork_ratio_low_default": 0.75,  # 計算前・比べる階が無い時の、床板の面積に対する底面の型枠の割合（下限）
    "formwork_ratio_high_default": 0.85, # 同じ（上限）
    "reference_coverage_min": 0.5,       # 比べる相手にする階の覆われ方の下限（読めていない階を物差しにしない）
    "slab_level_tolerance_m": 0.5,       # 床板の天端が階の高さからこれ以内なら、その階の床
    "column_end_tolerance_m": 0.05,      # 柱・壁の上か下の端が階の高さからこれ以内なら、その階に届く
    "grid_tolerance_m": 0.3,             # 柱の位置を同じ通りにまとめる幅
    "add_recommend_min_m2": 50.0,        # 覆われていない面積がこれ以上なら「床板を足す」を推奨（未満は穴・吹抜）
    # 有るはずの物（段 2）。見込みの物差しの既定（建物の数字に掛ける）
    "stair_m2_low": 12.0,                # 階段 1 か所 1 階あたりの型枠（下限。幅 1.2m・階高 3m 程度の折返し階段の裏・段・側）
    "stair_m2_high": 35.0,               # 同じ（上限。幅の広い階段・高い階高）
    "parapet_height_low_m": 0.3,         # 屋上の立上りの高さ（下限）
    "parapet_height_high_m": 1.2,        # パラペットの高さ（上限）
    "wall_share_flag": 0.3,              # 壁の型枠の面が外周の見込みの面のこの割合未満なら「地上の壁が少ない」（2026-11-19 まで長さ）
    "wall_opening_high": 0.6,            # 外周の壁の開口（窓など）の割合の上限（見込みの下限に使う）
    "elevator_m2_low": 15.0,             # EV のピット 1 か所の型枠（下限）
    "elevator_m2_high": 40.0,            # 同じ（上限）
    # 位置のずれ（段 3）。計算が接しているとみなす届く距離（2.25mm・2mm 以下のすき間は読取の誤差）より広く、これ以下の
    # すき間で向き合う部材の組に気づく（2026-11-13 計画の追記 10 で 2mm から 10mm に。意図したすき間は 20mm 以上）
    "drift_max_m": 0.010,
    # つながり（段 3）。端を確かめる梁の長さの下限（短い小片は外周の端の細部が多い。公開環境の基礎の案件で確かめた）
    "connectivity_min_span_m": 1.0,
}
# 人が直せる範囲（範囲の外は入口で断る）
THRESHOLD_BOUNDS: dict[str, tuple[float, float]] = {
    "flag_fraction": (0.0, 1.0), "flag_min_m2": (0.0, 100000.0), "small_share": (0.0, 1.0),
    "small_m2": (0.0, 100000.0), "coverage_low_default": (0.0, 1.0),
    "formwork_ratio_low_default": (0.0, 2.0), "formwork_ratio_high_default": (0.0, 2.0),
    "reference_coverage_min": (0.0, 1.0), "slab_level_tolerance_m": (0.0, 5.0),
    "column_end_tolerance_m": (0.0, 1.0), "grid_tolerance_m": (0.0, 2.0), "add_recommend_min_m2": (0.0, 100000.0),
    "stair_m2_low": (0.0, 1000.0), "stair_m2_high": (0.0, 1000.0), "parapet_height_low_m": (0.0, 5.0),
    "parapet_height_high_m": (0.0, 5.0), "wall_share_flag": (0.0, 1.0), "wall_opening_high": (0.0, 1.0),
    "elevator_m2_low": (0.0, 1000.0), "elevator_m2_high": (0.0, 1000.0), "drift_max_m": (0.0, 0.05),
    "connectivity_min_span_m": (0.0, 20.0),
}


@dataclass(frozen=True)
class Option:
    """質問の選択肢。resolves は、この答えで不足が片付くか（別途・除外・受け入れ）。
    片付かない答え（床板を足す）は、部材が足されて見張りが気づかなくなるまで未確定のまま。
    condition は帳票の見積条件の文（別途・除外の時）"""
    value: str
    label: str
    resolves: bool
    condition: str | None = None


@dataclass(frozen=True)
class Suspicion:
    """見落としの疑い 1 件"""
    key: str                      # 見張りの種類と場所から作る、同じ所なら同じ値の鍵（答えとつなぐ）
    kind: str                     # 見張りの種類（floor_coverage など）
    title: str                    # 短い見出し
    location: dict[str, Any]      # 階・高さ・頁・通り芯の範囲
    evidence: str                 # 根拠の文
    low_m2: float | None          # 不足の見込みの下限（None は不明）
    high_m2: float | None         # 不足の見込みの上限（None は不明）
    handling: str                 # "ask"（人に聞く）・"notify"（知らせるだけ）
    question: str | None
    options: tuple[Option, ...] = field(default_factory=tuple)
    recommended: str | None = None
    convention: int | None = None  # 描き方の知識の番号（drawing_conventions）
    fingerprint: str = ""          # 元の指紋。部材・図面が変わったら答えを「古い」にする
    details: tuple[str, ...] = ()  # 根拠の内訳（括弧の種類ごとの「どの符号を何本、どの高さからどの高さへ」など）
    # 見張りの「直す」で部材をどう直すか（watches/fixes.py が読む）。直せる疑いだけが持つ。{"count": 本数, "members": [...]}
    fix: dict[str, Any] | None = None
    # 数えすぎの恐れの側（2026-11-14・壁打ちの決め 2）。答えるまでの数え方で、型枠に多く数えている恐れのある量。
    # 不足の側（low_m2・high_m2）とは別に持ち、1 つの数に足し引きしない。None は「この疑いは数えすぎの側を持たない」
    over_low_m2: float | None = None
    over_high_m2: float | None = None
    over_note: str | None = None          # 何を多く数えている恐れか（例: 床板の底）
    concrete_under_m3: float | None = None  # 同じ答えで、コンクリートが足りない恐れの量（型枠と別に示す）
    # 見込みの欄に「約 a〜b㎡」の代わりに出す文（2026-11-14 壁打ち: 見込みが 0 の問いに「約 0〜0㎡」と出さない。
    # 例: 天端が 2 通りで、どの天端でも合計が変わらない問い）。None は見込みの数（または「量は不明」）を出す
    amount_note: str | None = None
    # 答えると数量が変わる問い（答えると要再計算の印が立つ・最下階の柱の 4 種類）。画面が答えた後の知らせを変える
    changes_quantities: bool = False
    # 作成位置は同じでも、後から断面の読みが加わったら以前の「壁なし」を再確認する。
    answer_fingerprint: str | None = None


def amount_number(value: float) -> str:
    """量の数の書き方（画面・帳票・積算準備で同じ・2026-11-14 壁打ち）。0 は「0」、10 未満は小数 1 桁（0.3㎡ を 0 に
    丸めて「約 0〜0㎡」と出さない。1.6㎡ を 2 に丸めない）、10 以上は整数（3 桁区切り・今までの書き方のまま）"""
    number = float(value)
    if abs(number) < 0.05:
        return "0"
    if abs(number) < 10:
        return f"{number:.1f}"
    # 整数は画面（JavaScript の Math.round）と同じ四捨五入（Python の書式は .5 を偶数に丸め、12.5 を画面 13・帳票 12 に
    # 分けてしまう・2026-11-14 レビュー）
    return f"{math.floor(number + 0.5):,d}"


def amount_range(low: float | None, high: float | None) -> str | None:
    """「a〜b」（単位は呼ぶ側）。下限と上限が同じ書き方なら 1 つの数。上限が分からない（None）か 0 なら None。
    呼ぶ側が「量は不明」「量の分かる不足はありません」などの文にする（「約 0〜0㎡」を出さない）"""
    if high is None or abs(float(high)) < 0.05:
        return None
    low_text, high_text = amount_number(low or 0), amount_number(high)
    return high_text if low_text == high_text else f"{low_text}〜{high_text}"


def suspicion_amount(row: dict) -> str:
    """疑いの見込みの欄の文（画面の見出しの横・帳票の別紙と別頁で同じ）"""
    if row.get("amount_note"):
        return str(row["amount_note"])
    if row.get("high_m2") is None:
        return "量は不明"
    numbers = amount_range(row.get("low_m2"), row["high_m2"])
    return f"見込み 約{numbers}㎡" if numbers else "量の分かる不足は無し"


def fingerprint_of(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:24]


def thresholds_from(settings: dict | None) -> dict[str, float]:
    """既定の区切りの値に、案件の設定で人が直した値を重ねる（範囲の外・数でない値は使わない）"""
    values = dict(DEFAULT_THRESHOLDS)
    answers = (settings or {}).get(SETTING_ANSWERS) or {}
    if not isinstance(answers, dict):
        return values
    for key, entry in answers.items():
        if not (isinstance(key, str) and key.startswith(THRESHOLD_PREFIX) and isinstance(entry, dict)):
            continue
        name = key[len(THRESHOLD_PREFIX):]
        value = entry.get("answer")
        bounds = THRESHOLD_BOUNDS.get(name)
        if bounds is None or isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        if math.isfinite(float(value)) and bounds[0] <= float(value) <= bounds[1]:
            values[name] = float(value)
    return values


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 1)


def summarize(suspicions: list[Suspicion], checks: list[dict], settings: dict | None,
              thresholds: dict[str, float]) -> dict[str, Any]:
    """疑いに人の答えを重ね、並べ、合計と見積条件の文を作る。

    状態: answered（答えた）・stale（答えた後に部材や図面が変わった＝答え直し）・auto（小さいので推奨で進めた）・
    notified（知らせるだけの疑いで、推奨の答えの扱い）・unanswered（未回答）。resolved は不足が片付いたか（答えの選択肢の resolves）。
    合計: flagged_* はソフトが自分で指摘した不足（答えによらない）。unresolved_* は帳票の「未確定」に出す分。
    """
    answers = (settings or {}).get(SETTING_ANSWERS) or {}
    if not isinstance(answers, dict):
        answers = {}
    total_high = sum(s.high_m2 for s in suspicions if s.high_m2 is not None)
    small_limit = max(thresholds["small_m2"], total_high * thresholds["small_share"])
    rows = []
    for item in suspicions:
        options = {option.value: option for option in item.options}
        saved = answers.get(item.key) if isinstance(answers.get(item.key), dict) else None
        answer = None
        if saved and saved.get("answer") in options:
            state = "answered" if saved.get("fingerprint") == (item.answer_fingerprint or item.fingerprint) else "stale"
            answer = saved
        elif item.handling == "notify" and item.recommended in options:
            state = "notified"   # 知らせるだけの疑い（鉄骨として外した符号など）。答えが無ければ推奨の答えの扱い
        elif item.high_m2 is not None and item.high_m2 < small_limit and item.recommended in options \
                and options[item.recommended].resolves:
            # 小さいものは推奨の答えで進める。推奨が「部材を足す」（片付かない答え）なら、小さくても聞く
            state = "auto"
        else:
            state = "unanswered"
        chosen = (answer or {}).get("answer") if state == "answered" else (
            item.recommended if state in ("auto", "notified") else None)
        option = options.get(chosen) if chosen else None
        rows.append({
            "key": item.key, "kind": item.kind, "title": item.title, "location": item.location,
            "evidence": item.evidence, "low_m2": _round(item.low_m2), "high_m2": _round(item.high_m2),
            "handling": item.handling, "question": item.question,
            "options": [{"value": o.value, "label": o.label, "resolves": o.resolves} for o in item.options],
            "recommended": item.recommended, "convention": item.convention, "fingerprint": item.fingerprint,
            **({"answer_fingerprint": item.answer_fingerprint} if item.answer_fingerprint else {}),
            "details": list(item.details), "fix": item.fix,
            "over_low_m2": _round(item.over_low_m2), "over_high_m2": _round(item.over_high_m2),
            "over_note": item.over_note, "concrete_under_m3": _round(item.concrete_under_m3),
            "amount_note": item.amount_note, "changes_quantities": item.changes_quantities,
            "state": state, "answer": answer, "chosen": chosen,
            "resolved": bool(option and option.resolves),
            "condition": option.condition if option and option.resolves else None,
        })
    order = {"unanswered": 0, "stale": 0, "auto": 1, "notified": 1, "answered": 2}
    rows.sort(key=lambda r: (order[r["state"]], -(math.inf if r["high_m2"] is None else r["high_m2"]), r["key"]))
    unresolved = [r for r in rows if not r["resolved"]]
    numbered = [r for r in rows if r["high_m2"] is not None]
    return {
        "version": WATCH_VERSION,
        "suspicions": rows,
        "checks": checks,
        "thresholds": thresholds,
        "totals": {
            "count": len(rows),
            "unresolved": len(unresolved),
            "unknown": sum(1 for r in rows if r["high_m2"] is None),
            "flagged_low_m2": _round(sum(r["low_m2"] or 0 for r in numbered)),
            "flagged_high_m2": _round(sum(r["high_m2"] for r in numbered)),
            "unresolved_low_m2": _round(sum(r["low_m2"] or 0 for r in unresolved if r["high_m2"] is not None)),
            "unresolved_high_m2": _round(sum(r["high_m2"] for r in unresolved if r["high_m2"] is not None)),
            "unresolved_unknown": sum(1 for r in unresolved if r["high_m2"] is None),
        },
        "conditions": [r["condition"] for r in rows if r["condition"]],
    }


def watch_down_text(watch: dict | None, limit: int = 4) -> str | None:
    """一部の見張りが落ちた時の句（2026-11-21・C0 (4)）。「確かめられなかった見張り 2 件（床の網羅・床の候補）」。
    落ちた見張りの後で流さなかった見張りも数える。落ちた物が無ければ None（積算準備・帳票の未確定の文が使う）"""
    failed = [f for f in (watch or {}).get("failed_watches") or [] if isinstance(f, dict)]
    if not failed or (watch or {}).get("error"):
        return None
    labels = [str(f.get("label") or f.get("watch") or "") for f in failed]
    shown = "・".join(labels[:limit]) + (f" ほか {len(labels) - limit} 件" if len(labels) > limit else "")
    return f"確かめられなかった見張り {len(failed)} 件（{shown}）"
