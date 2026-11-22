"""壁の答えから作れなかった区間の記録と、その疑い（段A の A-5・2026-11-19・計画 `docs/plans/2026-11-19-rules-first-plan.md`）。

計算の前に壁の答えから壁を作る処理（`wall_answer_apply.sync_answered_walls`）が、作れずに聞く区間（理由の符号ごと）と、
今の区間の一覧に無い答えを、案件の設定の保護するキー ``wall_answer_asks`` に「階 × 理由」ごとにまとめて残す
（取込の記録 ``import_discards`` と同じ考え・黙って捨てない）。見張りはこの記録から階 × 理由ごとに 1 件の疑いを出す。
数量の列は書き換えない。

㎡の見込み（不足の側・上限だけ。下限は 0＝壁が本当に無い答えもある）:
- 区間が分かる時: 両端の通りの間の長さ（内法の長さの上限）× その階の床から上の階の床までの高さ（内法の高さの上限）×
  2 面（壁の型枠は両面）。
- 既にある壁と重なり答えの形と合わない区間（``existing_wall``）: 答えの形のうち既にある壁が覆わない所の片面の面積 × 2 面
  （既にある壁で数えている所は不足でない）。
- 区間が分からない（製品の通りが無い・今の区間に無い）・最上階で上の階が無い: 量は不明（数だけ）。
- 図面の読み直し待ちで据え置いた答えの壁（``record_stale``・2026-11-21 C1 (2)）: 不足ではないので量は出さず、読み直して
  計算し直すことを聞く。

見込みは疑いの量の欄の文（``amount_note``）と根拠の文に出し、疑いの ``low_m2``・``high_m2`` には入れない（見張りの合計・
答えの棚の「自分で指摘できた分」に足さない）。同じ壁の不足は見張り「地上の壁が外周に比べて少ない疑い」
（`expected_items` の壁）が地上の階をまとめた型枠の面で数えるので、足すと二重に数える。2 つの見張りの量の合わせ方は未決（HANDOFF）。
"""
from __future__ import annotations

from typing import Any, Mapping

from .core import Option, Suspicion, amount_number, fingerprint_of

SETTING_ASKS = "wall_answer_asks"
MAX_KEYS = 10           # 記録に残す区間の鍵の見本の数（指紋は全部の鍵から作る）
FACES = 2
UNMATCHED = "unmatched"
NO_BAND = "no_band"     # 伏図に帯が無いが区間は分かる（厚さを答えれば作る・2026-11-22 C5。wall_answer_sync.NO_BAND と同じ）
SHORT_BAND = "short_band"   # 帯が区間の一部だけ（wall_answer_sync.SHORT_BAND と同じ）
UNMATCHED_REASON = "答えた区間が、今の図面の壁の帯の区間に無い（取り込み直し・読み直しで区間が変わった）"
# 作った図面の記録が古い・無い（読み直し待ち）ので、前に答えから作った壁を前の読みのまま据え置いた区間（2026-11-21 C1 (2)）。
# 不足ではない（壁は前の値で数えている）ので見込みの量は出さず、読み直してから計算し直すことを聞く
STALE = "record_stale"
STALE_REASON = "図面の記録が古い・無い（読み直し待ち）ので、前に答えから作った壁を前の読みのまま据え置いた"


def _float(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and out not in (float("inf"), float("-inf")) else None


def ask_upper_m2(ask: Mapping[str, Any]) -> float | None:
    """聞く区間 1 つの不足の見込みの上限（m²・両面）。分からなければ None（決めは模組の説明）"""
    cover = ask.get("cover")
    if ask.get("code") == "existing_wall" and isinstance(cover, Mapping):
        missing = _float(cover.get("missing_m2"))
        if missing is not None:
            return round(max(missing, 0.0) * FACES, 2)
    span, story = _float(ask.get("span_m")), _float(ask.get("story_m"))
    if span is None or story is None or span <= 0 or story <= 0:
        return None
    return round(span * story * FACES, 2)


def _floor_of(key: str) -> str:
    return str(key).split("|", 1)[0]


def record_from(plan: Mapping[str, Any]) -> dict[str, Any] | None:
    """段取り（`wall_answer_sync.plan_answered_walls`）の聞く区間と今の区間に無い答えを、階 × 理由ごとにまとめる。
    何も無ければ None（記録を消す）。時刻は持たない（中身が同じなら設定を書き直さない）"""
    groups: dict[tuple[str, str], dict[str, Any]] = {}

    def add(floor_id: str, code: str, reason: str, key: str, upper: float | None) -> None:
        group = groups.setdefault((floor_id, code), {"floor_id": floor_id, "code": code, "reason": reason,
                                                     "count": 0, "sized": 0, "high_m2": 0.0, "keys": []})
        group["count"] += 1
        group["keys"].append(key)
        if upper is not None:
            group["sized"] += 1
            group["high_m2"] += upper

    for ask in plan.get("asks") or []:
        key = str(ask.get("key"))
        add(str(ask.get("floor_id") or _floor_of(key)), str(ask.get("code") or "?"), str(ask.get("reason") or ""),
            key, ask_upper_m2(ask))
    for key in plan.get("unmatched") or []:
        add(_floor_of(str(key)), UNMATCHED, UNMATCHED_REASON, str(key), None)
    for item in plan.get("stale") or []:
        key = str(item.get("key"))
        add(_floor_of(key), STALE, STALE_REASON, key, None)
    if not groups:
        return None
    out = []
    for floor_id, code in sorted(groups):
        group = groups[(floor_id, code)]
        keys = sorted(group["keys"])
        out.append({**group, "high_m2": round(group["high_m2"], 2), "keys": keys[:MAX_KEYS],
                    "fingerprint": fingerprint_of(["wall_answer_asks", floor_id, code, keys])})
    return {"groups": out}


def saved_record(settings: Mapping[str, Any] | None) -> dict[str, Any] | None:
    raw = (settings or {}).get(SETTING_ASKS)
    return dict(raw) if isinstance(raw, Mapping) and isinstance(raw.get("groups"), list) else None


def _section_name(key: str) -> str:
    parts = str(key).split("|")
    return f"{parts[1]} {parts[2]}-{parts[3]}" if len(parts) == 4 else str(key)


def _stale_finding(group: Mapping[str, Any], floor_id: str, name: str, count: int, listed: str,
                   more: str) -> Suspicion:
    """読み直し待ちで据え置いた答えの壁の疑い（量は足さない・前の読みの値で数えている）"""
    evidence = (f"壁の答えから作った壁 {count} 件を、作った図面の記録が古い・無い（読み直し待ち）ので、前の読みのまま"
                f"据え置きました。区間: {listed}{more}。数量は前の読みの値で数えています（区間や柱・梁が変わっていれば違い得ます）。"
                "記録は最後の計算の時点の物です")
    return Suspicion(
        key=f"wall_answer_asks:{floor_id}:{STALE}", kind="wall_answer_asks",
        title=f"{name}の答えから作った壁を、図面の読み直し待ちで据え置き",
        location={"floors": [name], "floor_id": floor_id}, evidence=evidence,
        low_m2=None, high_m2=None, handling="ask", amount_note=None,
        question="図面の文字を読み直してから、計算し直してください。どう扱いますか",
        options=(Option("reread", "図面を読み直して計算し直す（次の計算で確かめる）", resolves=False),
                 Option("accept", "前の読みの壁のまま数える", resolves=True),
                 Option("later", "あとで確かめる", resolves=False)),
        recommended="reread", fingerprint=str(group.get("fingerprint") or fingerprint_of([floor_id, STALE, count])))


def wall_answer_ask_findings(settings: Mapping[str, Any] | None, floors: list[dict]
                             ) -> tuple[list[Suspicion], list[dict]]:
    """記録から、階 × 理由ごとの疑いと、確かめた項目を作る（記録が無ければ両方とも空）"""
    record = saved_record(settings)
    if record is None:
        return [], []
    names = {str(f.get("id")): str(f.get("name") or "") for f in floors}
    suspicions: list[Suspicion] = []
    for group in record["groups"]:
        if not isinstance(group, Mapping):
            continue
        floor_id, code = str(group.get("floor_id")), str(group.get("code"))
        name = names.get(floor_id) or "（今は無い階）"
        count, sized = int(group.get("count") or 0), int(group.get("sized") or 0)
        high = _float(group.get("high_m2")) if sized else None
        listed = "・".join(_section_name(k) for k in group.get("keys") or [])
        more = " ほか" if count > len(group.get("keys") or []) else ""
        if code == STALE:
            suspicions.append(_stale_finding(group, floor_id, name, count, listed, more))
            continue
        said = [f"壁の答えのある区間 {count} 件を、計算の前に壁にできませんでした（{group.get('reason') or code}）。"
                f"区間: {listed}{more}"]
        if high is not None:
            said.append(f"見込みの上限は、両端の通りの間の長さ × 階の高さ × 2 面（{sized} 件・{amount_number(high)}㎡）"
                        + (f"。残り {count - sized} 件は量が分からない" if sized < count else ""))
        else:
            said.append("区間の長さか階の高さが分からないので、量は分かりません")
        said.append("記録は最後の計算の時点の物です（答えを直した後は、計算し直すと更新されます）")
        unmatched = code == UNMATCHED
        suspicions.append(Suspicion(
            key=f"wall_answer_asks:{floor_id}:{code}", kind="wall_answer_asks",
            title=f"{name}の壁の答えから作れなかった区間" + ("（今の区間に無い）" if unmatched else ""),
            location={"floors": [name], "floor_id": floor_id},
            evidence="。".join(said),
            # 量は合計に足さない（low・high は None）。同じ壁の不足は見張り「地上の壁が外周に比べて少ない疑い」が
            # 地上の階をまとめた面で既に数えるので、足すと二重に数える。見込みは量の欄の文（amount_note）と根拠の文に出す
            low_m2=None, high_m2=None, handling="ask",
            amount_note=(f"見込みの上限 約{amount_number(high)}㎡（合計に足さない）" if high is not None else None),
            question=("答えた区間が今の図面に見つかりません。答えを直すか、壁を手で置いてください。どう扱いますか" if unmatched
                      else "伏図に壁の帯がありません。壁の質問の画面で、この区間の壁の厚さを答えてください（通り芯の上に"
                           "作ります）。どう扱いますか" if code == NO_BAND
                      else "伏図の壁の帯が区間の一部しかありません。区間全体の壁なら、壁の質問の画面で厚さを答えてください"
                           "（通り芯の上に作ります）。一部だけの壁なら手で置いてください。どう扱いますか" if code == SHORT_BAND
                      else "壁を手で置くか、答えを直してください。どう扱いますか"),
            options=(Option("place", "壁を手で置く・答えを直す（次の計算で確かめる）", resolves=False),
                     Option("none", "壁は無い（型枠は要らない）", resolves=True),
                     Option("separate", "別途（この見積に含めない）", resolves=True,
                            condition=f"{name}の壁 {listed}{more} は別途"),
                     Option("later", "あとで確かめる", resolves=False)),
            recommended=None, fingerprint=str(group.get("fingerprint") or fingerprint_of([floor_id, code, count]))))
    groups = [g for g in record["groups"] if isinstance(g, Mapping)]
    total = sum(int(g.get("count") or 0) for g in groups if g.get("code") != STALE)
    kept = sum(int(g.get("count") or 0) for g in groups if g.get("code") == STALE)
    target = f"区間 {total} 件" + (f"・据え置き {kept} 件" if kept else "")
    checks = [dict(watch="wall_answer_asks", label="壁の答えから作れなかった区間", target=target,
                   result="suspect" if suspicions else "ok",
                   detail="、".join(s.title for s in suspicions) or "作れなかった区間は無い")]
    return suspicions, checks
