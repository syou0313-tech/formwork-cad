"""見張り「梁のせいの和の書き方」（2026-11-23・決定 16・反省の台帳 43・描き方の知識 50）。AI を使わない（費用 0）。
数量の列は書き換えない。

基礎梁の符号の脇に、せいを 2 つの数の和で書く図面がある（「FG12 -50(-200) 150+600」。天端 −50・括弧の高さ −200 から
上の 150 と下の 600）。取込の AI は後ろの数（600）だけをせいにして、和（750）の分の側面が数量から黙って落ちた
（初めての図面の照合用の案件。断面 C-C の寸法 600＋150＝750 で確かめた）。

決め方（建物の名前・符号・座標に合わせない）:
- 取込が残した読みの文字（符号の文字・寸法の候補の文字・せいの読みの文字）に「a+b」（2〜4 桁の数の和。前後が文字や
  数でない）があり、部材のせい（height）が b の時に気づく。せいが a+b の部材（AI が和にした・人が直した）は聞かない。
  せいが a でも b でもない部材も聞かない（ほかの数の和）。
- 大梁・小梁・基礎梁（GIR・BEM・FGB）だけを見る。基礎の幅の「1,600(800+800)」のような幅の内訳は見ない。
- 量の見込み: 部材の長さ（平面の長い方の寸法・通り芯の間）× a。下限は片面（もう片面は床板・土間に接することがある）、
  上限は両面。幅か奥行が 0 の部材は長さが分からないので、量に入れずに本数を本文に出す。
- 推奨は「和がせい」。断面の図で、天端と括弧の高さの差が a と違う符号（天端 −80・括弧 −200 で上の数 150）は、
  せいが a+b と違うことがある（下端が括弧の高さ − b なら 720）ので、本文で断面の図の確かめを頼む。

「直す」（2026-11-24・決定 16 の ②）: 答え「和がせい」は、見張りの直す口（api/watch.py・部材の更新の決まった道・
取り消せる）でせいを直す。直した後のせいは、下端を「括弧の高さ − b」にそろえた値（天端と括弧の高さの差 + b。差が a
なら a+b）。天端と括弧の高さが無い符号は a+b。差が 0 以下の符号は直さない（本数を本文に出す）。天端は動かさない
（下へ延ばす）。下端を括弧の高さ − b とする読みは、照合用の案件の断面 B-B（天端 −80 の FG1 が 120+600＝720）で確かめた。
量の見込みも直した後のせいとの差で出す。
"""
from __future__ import annotations

import re
from collections import Counter
from .core import Option, Suspicion, amount_number, fingerprint_of

KIND = "beam_depth_sums"
LABEL = "梁のせいの和の書き方"
BEAM_TYPES = ("GIR", "BEM", "FGB")
MAX_LISTED = 8
SAME_MM = 1.0          # せいの読み（m）と文字の数（mm）を同じとみなす差（mm・部材の値の丸め 0.1mm より大きく、1 桁の違いより小さい）
_SUM = re.compile(r"(?<![0-9A-Za-z.,])(\d{2,4})\s*\+\s*(\d{2,4})(?![0-9.,])")
# 天端と括弧の高さ（「-50(-200)」「-80（-200）」）
_LEVELS = re.compile(r"([+-]?\d{1,4})\s*[(（]\s*([+-]?\d{1,4})\s*[)）]")


def _texts(reading: dict) -> list[str]:
    """取込が残した読みの文字（符号の文字・寸法の候補・せいの読み）"""
    out: list[str] = []
    for key in ("source_text", "plan_source_text"):
        value = reading.get(key)
        if isinstance(value, str):
            out.append(value)
    for key in ("candidates", "plan_candidates"):
        for item in reading.get(key) or []:
            if isinstance(item, dict) and isinstance(item.get("source_text"), str):
                out.append(item["source_text"])
    for key in ("field_readings", "plan_field_readings"):
        for item in reading.get(key) or []:
            if isinstance(item, dict) and item.get("field") in ("depth", "height") \
                    and isinstance(item.get("source_text"), str):
                out.append(item["source_text"])
    return out


def _sums(text: str) -> list[tuple[int, int]]:
    """文字の中の「a+b」。数のすぐ後ろの括弧の中（「1,600(800+800)」の幅の内訳）は数えない"""
    text = text.replace("，", ",")
    out = []
    for found in _SUM.finditer(text):
        start = found.start()
        if start >= 2 and text[start - 1] in "(（" and text[start - 2].isdigit():
            continue
        out.append((int(found.group(1)), int(found.group(2))))
    return out


def _length(member: dict) -> float:
    """梁の長さ（平面の長い方の寸法）。幅か奥行が 0 の梁は長さが分からない（0）"""
    sizes = [float(member.get("width") or 0.0), float(member.get("depth") or 0.0)]
    return max(sizes) if min(sizes) > 0 else 0.0


def depth_sum(member: dict) -> dict | None:
    """せいが和（a+b）で書かれ、部材のせいが後ろの数 b の時、``{"a", "b", "levels"}``。そうでなければ None"""
    reading = member.get("beam_reading")
    if not isinstance(reading, dict):
        return None
    try:
        height_mm = float(member.get("height") or 0.0) * 1000.0
    except (TypeError, ValueError):
        return None
    if height_mm <= 0:
        return None
    texts = _texts(reading)
    pairs = {pair for text in texts for pair in _sums(text)}
    if not pairs or any(abs(height_mm - (a + b)) <= SAME_MM for a, b in pairs):
        return None
    hits = sorted((a, b) for a, b in pairs if abs(height_mm - b) <= SAME_MM)
    if not hits:
        return None
    a, b = hits[0]
    levels = None
    for text in texts:
        found = _LEVELS.search(text)
        if found:
            levels = (int(found.group(1)), int(found.group(2)))
            break
    return {"a": a, "b": b, "levels": levels, "to_mm": _summed_depth(a, b, levels)}


def _summed_depth(a: int, b: int, levels: tuple[int, int] | None) -> int | None:
    """直した後のせい（mm）。下端を括弧の高さ − b にそろえる（天端と括弧の高さの差 + b）。差が無ければ a+b。
    差が 0 以下（天端が括弧の高さより下）は分からない（None・直さない）"""
    if levels is None:
        return a + b
    gap = levels[0] - levels[1]
    return gap + b if gap > 0 else None


def beam_depth_sums(members: list[dict], floors: list[dict]) -> tuple[list[Suspicion], list[dict]]:
    """階ごとに、せいを和で書いた符号を後ろの数で読んだ梁を 1 つの質問にする。疑いと、確かめた項目の一覧を返す"""
    names = {str(f.get("id")): str(f.get("name") or "階") for f in floors}
    found: dict[str, list[tuple[dict, dict]]] = {}
    looked = 0
    for member in members:
        if member.get("type") not in BEAM_TYPES or not isinstance(member.get("beam_reading"), dict):
            continue
        looked += 1
        hit = depth_sum(member)
        if hit is not None:
            found.setdefault(str(member.get("floor_id")), []).append((member, hit))
    if not found:
        return [], [dict(watch=KIND, label=LABEL, target="案件", result="ok",
                         detail=f"読みの文字のある梁 {looked} 本に、せいを和で書いて後ろの数で読んだ梁はありません")]
    suspicions: list[Suspicion] = []
    checks: list[dict] = []
    for floor_id in sorted(found, key=lambda f: (names.get(f, ""), f)):
        rows = sorted(found[floor_id], key=lambda r: (str(r[0].get("name") or ""), str(r[0].get("id"))))
        floor_name = names.get(floor_id, "階")
        low = high = 0.0
        zero = 0
        by_text: Counter = Counter()
        uneven = Counter()
        lowered: Counter = Counter()       # 下端を括弧の高さ − b にそろえて和と違うせいに直す符号
        unfixable = 0
        plan = []
        for member, hit in rows:
            length = _length(member)
            if length <= 0:
                zero += 1
            name = member.get('name') or member.get('type')
            to_mm = hit["to_mm"]
            extra = (to_mm - hit["b"]) if to_mm is not None else hit["a"]
            part = length * extra / 1000.0
            low += part
            high += 2 * part
            by_text[f"{name} {hit['a']}+{hit['b']}"] += 1
            levels = hit["levels"]
            if levels is not None and abs((levels[0] - levels[1]) - hit["a"]) > SAME_MM:
                uneven[f"{name} {levels[0]}({levels[1]})"] += 1
                if to_mm is not None:
                    lowered[f"{name} {levels[0]}({levels[1]}) {hit['a']}+{hit['b']}: 直すとせい {to_mm}"
                            f"（下端を {levels[1]} から {hit['b']} 下にそろえる）"] += 1
            if to_mm is None:
                unfixable += 1
                continue
            plan.append({"id": str(member.get("id")), "name": str(member.get("name") or ""),
                         "floor_id": str(member.get("floor_id")), "change": "height",
                         "from_m": round(float(member.get("height") or 0.0), 4), "to_m": round(to_mm / 1000.0, 4),
                         "because": f"符号のせいの和「{hit['a']}+{hit['b']}」"
                                    + (f"（天端と括弧の高さ {levels[0]}({levels[1]})）" if levels else "")})
        plan.sort(key=lambda item: item["id"])
        low, high = round(low, 2), round(high, 2)
        details = tuple(f"{text} を {text.split('+')[-1]} で読んだ {count} 本"
                        for text, count in sorted(by_text.items(), key=lambda kv: (-kv[1], kv[0]))[:MAX_LISTED])
        if len(by_text) > MAX_LISTED:
            details += (f"ほか {len(by_text) - MAX_LISTED} 種類",)
        details += tuple(f"{text} {count} 本" for text, count in sorted(lowered.items())[:MAX_LISTED])
        if unfixable:
            details += (f"天端が括弧の高さより下の符号 {unfixable} 本は直しません（部材表でせいを直してください）",)
        uneven_text = ""
        if uneven:
            listed = "・".join(f"{text} {count} 本" for text, count in sorted(uneven.items())[:MAX_LISTED])
            uneven_text = (f"\n天端と括弧の高さの差が上の数と違う符号があります（{listed}）。下端が括弧の高さから"
                           "後ろの数だけ下なら、せいは和より小さくなります。断面の図で確かめてください")
        zero_text = f"・ほかに長さの無い梁 {zero} 本は量に入れていません" if zero else ""
        suspicions.append(Suspicion(
            key=f"{KIND}:{floor_id}", kind=KIND,
            title=f"梁のせいが和で書かれていますが、後ろの数で読んでいます（{floor_name}・{len(rows)} 本）",
            location={"floors": [floor_name], "floor_id": floor_id},
            evidence=(f"{floor_name}の梁 {len(rows)} 本の符号に、せいを 2 つの数の和で書いた文字（「150+600」など）が"
                      "あり、ソフトは後ろの数をせいにしています。和がせいなら、梁の側面が上の数の分だけ足りません"
                      f"（片面〜両面で約 {amount_number(low)}〜{amount_number(high)}㎡{zero_text}）。"
                      "せいの和の書き方は、天端から床板・土間の下までの数と、その下の数を分けて書く描き方です"
                      "（描き方 50）" + uneven_text),
            low_m2=low, high_m2=high, handling="ask",
            question=("この梁のせいは和（上の数＋後ろの数）ですか。和なら「直す」で、天端はそのままに、せいを和に直します"
                      "（天端と括弧の高さの差が上の数と違う梁は、下端を括弧の高さから後ろの数だけ下にそろえます。"
                      "直すと要再計算になり、読取確認で確かめ直す印が付きます。直した記録から取り消せます）"),
            options=((Option("fix", "直す（せいを和にする）", resolves=False) if plan
                      else Option("sum", "和がせい（部材表でせいを直す）", resolves=False)),
                     Option("as_read", "後ろの数がせい（読んだまま）", resolves=True,
                            condition="梁のせいの和の書き方は、後ろの数をせいとした")),
            recommended="fix" if plan else "sum", convention=50, details=details,
            fix={"count": len(plan), "members": plan} if plan else None,
            fingerprint=fingerprint_of([KIND, floor_id, [(str(m.get("id")), round(float(m.get("height") or 0), 4),
                                                          h["a"], h["b"], h["levels"]) for m, h in rows]])))
        checks.append(dict(watch=KIND, label=LABEL, target=floor_name, result="suspect",
                           detail=f"せいを和で書いて後ろの数で読んだ梁 {len(rows)} 本・見込み {low:,.2f}〜{high:,.2f}㎡"))
    return suspicions, checks
