"""有るはずの物の見張り（計画の追記 9 の段 2・2026-11-12）。

建物の形（床の高さの数・外周・屋上）と図面の文字の手がかり（drawing_words）から、ふつう有る物が部材にあるかを照らす。
台帳 2・3（岐阜: 地上の壁・階段・パラペット・立上り・設備基礎が無いまま合計を出した）を閉じるための見張り。
- 階段: 床の高さが 3 つ以上（2 階建て以上）なのに階段の部材が 0
- パラペット・立上り: 3 つ以上の床の高さを持つ建物（または図面に「パラペット」「立上り」）の屋上の外周に 0
- 地上の壁: 柱と梁の建物で、壁の型枠の面が外周の見込みの面に比べて極端に少ない（長さでなく面で比べる。腰壁は長さが満額でも面は少ない）
- EV のピット・設備基礎: 図面に「EV」「設備基礎」があるのに部材が 0（文字を読んでいない図面では比べない）
- 計算の仕組みでは区分しない物（デッキ・断熱兼用型枠・打放・化粧打放・箱抜・構造スリット）: 図面に記載があれば、
  帳票の数え方を見積条件の文にする（知らせるだけ。型枠の区分で指定すれば消える）
見込みの物差しは、建物の自分の数字（外周・階高・柱の幅・梁の成）と、区切りの値（人が案件ごとに直せる）で決まる。
"""
from __future__ import annotations

from typing import Any

from .core import Option, Suspicion, amount_range, fingerprint_of
from .drawing_words import CUE_LABELS, pages_text, spec_text

LABEL = "有るはずの物"
WALL_TYPES = ("WAL", "RWL")
EDGE_TYPES = ("PAR", "HRW")
MAX_EQUIPMENT_SPECS = 8   # 根拠の内訳に並べる注記の寸法の数（残りは数だけ）
PERIMETER_BAND_M = 1.0    # 外周の柱とみなす、外周の線からの距離
DEFAULT_BEAM_DEPTH_M = 0.7


def _exterior_length(geometry) -> float:
    if geometry is None or geometry.is_empty:
        return 0.0
    parts = getattr(geometry, "geoms", [geometry])
    return sum(part.exterior.length for part in parts if hasattr(part, "exterior"))


def _area(level: dict) -> float:
    """屋根の広がり（立つ柱とその高さで終わる柱の範囲）の面積"""
    shape = level.get("outline") or level.get("footprint")
    return shape.area if shape is not None else 0.0


def _length(box) -> float:
    return max(box.x1 - box.x0, box.y1 - box.y0)


def _wall_face(box) -> float:
    """壁の型枠の面。保存された型枠の値（開口を引いた後）があればそれ、無ければ箱の両面（開口は引けない）"""
    return box.adopted if box.adopted is not None else _length(box) * (box.z1 - box.z0) * 2


def _where(cues: dict[str, list], key: str) -> str:
    return f"図面に「{CUE_LABELS[key]}」の記載（{pages_text(cues[key])}）" if cues.get(key) else ""


def _used_classes(members: list[dict], settings: dict | None) -> tuple[set[str], dict[str, str]]:
    from src.services.face_classes import BUILTIN_CLASSES, PRESET_CLASSES, SETTING_CLASSES, SETTING_RULES

    used = {str(v) for m in members for v in (m.get("side_class"), m.get("bottom_class"), m.get("formwork_type")) if v}
    rules = (settings or {}).get(SETTING_RULES)
    if isinstance(rules, list):
        used |= {str(r.get("class")) for r in rules if isinstance(r, dict) and r.get("class")}
    names = {c["code"]: c["name"] for c in (*BUILTIN_CLASSES, *PRESET_CLASSES)}
    catalog = (settings or {}).get(SETTING_CLASSES)
    if isinstance(catalog, list):
        names.update({str(c.get("code")): str(c.get("name") or "") for c in catalog if isinstance(c, dict)})
    return used, names


def _specified(used: set[str], names: dict[str, str], codes: tuple[str, ...], word: str) -> bool:
    return any(code in codes or word in names.get(code, "") for code in used)


# 計算の仕組みでは区分しない物: (手がかり, 区分の名前の言葉, 区分のコード, 見出し, 見積条件の文)
KINDS: tuple[tuple[str, str | None, tuple[str, ...], str, str], ...] = (
    ("deck", "デッキ", ("FLAT_DECK", "FERRO_DECK"), "デッキの範囲を型枠の区分で分けていません",
     "床の底面は、デッキの範囲を分けずに普通の型枠として数えた"),
    ("insulation_form", "断熱", ("INSULATION_FORM",), "断熱兼用型枠の範囲を型枠の区分で分けていません",
     "断熱兼用型枠の範囲を分けずに普通の型枠として数えた"),
    ("exposed", None, ("EXPOSED",), "打放の範囲を型枠の区分で分けていません",
     "打放の範囲を分けずに普通の型枠として数えた"),
    ("decorative", "化粧", ("DECORATIVE",), "化粧打放の範囲を型枠の区分で分けていません",
     "化粧打放の範囲を分けずに普通の型枠として数えた"),
    ("box_out", None, (), "箱抜は面積に含めていません", "箱抜は、この帳票の面積に含めていない（別途・か所で拾う）"),
    ("slit", None, (), "構造スリットは面積に含めていません", "構造スリットは、この帳票の面積に含めていない（別途・長さで拾う）"),
)


def expected_items(boxes: list, measured: list[dict], members: list[dict], thresholds: dict[str, float],
                   cues: dict[str, list] | None, discards: list[dict], settings: dict | None,
                   equipment: dict[str, Any] | None = None) -> tuple[list[Suspicion], list[dict]]:
    """有るはずの物の疑いと、確かめた項目の一覧。

    boxes・measured: 床の網羅の measure_levels の結果（部材の箱と、床の高さごとの範囲）。
    cues: 図面の文字の手がかり（種類 → [(図面の名前, 頁)]）。図面の文字を読んでいない時は None（文字で比べる物は比べない）。
    discards: 取込の記録（文字で飛ばした区画の文字から、階段の区画の数を見る）。
    equipment: 設備基礎の注記の寸法（drawing_words.equipment_suggestions）。設備基礎の質問の推奨の答えに添える。
    """
    t = thresholds
    words = cues or {}
    suspicions: list[Suspicion] = []
    checks: list[dict] = []
    frame = sorted((m for m in measured if m["area"] > 0 and m["upper_members"] and m.get("footprint") is not None),
                   key=lambda m: m["level"])
    n = len(frame)
    tol = t["column_end_tolerance_m"]

    # 1. 階段
    stairs = [b for b in boxes if b.type == "STR"]
    stair_bays = max([sum(1 for text in e.get("void_texts") or [] if "階段" in str(text)) for e in discards] or [0])
    if stairs:
        checks.append(dict(watch="expected_stairs", label=LABEL, target="階段", result="ok", detail=f"階段の部材 {len(stairs)} 個"))
    elif n < 3:
        checks.append(dict(watch="expected_stairs", label=LABEL, target="階段", result="skipped",
                           detail=f"床の高さが {n} つ（平屋まで）なので比べない"))
    else:
        flights_low, flights_high = n - 2, n - 1
        count_high = max(2, stair_bays)
        low = flights_low * t["stair_m2_low"]
        high = count_high * flights_high * t["stair_m2_high"]
        clue = "。".join(x for x in (_where(words, "stairs"),
                                       f"取込で「階段」の文字で床板にしなかった区画 {stair_bays} 件" if stair_bays else "") if x)
        suspicions.append(Suspicion(
            key="expected_stairs", kind="expected_stairs", title="階段の部材がありません",
            location={"floors": [", ".join(m["names"]) for m in frame]},
            evidence=f"床の高さが {n} つ（{'・'.join('・'.join(m['names']) for m in frame)}）の建物で、階段の部材が 0 個。"
                     f"見込みは 1 か所 1 階あたり {t['stair_m2_low']:.0f}〜{t['stair_m2_high']:.0f}㎡ × 階段 1〜{count_high} か所 × "
                     f"{flights_low}〜{flights_high} 階分" + (f"。{clue}" if clue else ""),
            low_m2=low, high_m2=high, handling="ask",
            question="階段は意匠図（階段詳細図）に描かれることが多いです（描き方 14）。階段は鉄筋コンクリートですか",
            options=(Option("add", "階段を足す（意匠図・階段詳細図から）", resolves=False),
                     Option("steel", "鉄骨・既製品の階段（型枠は要らない）", resolves=True,
                            condition="階段は鉄骨・既製品として型枠に含めない"),
                     Option("separate", "別途（この見積に含めない）", resolves=True,
                            condition=f"階段の型枠（約 {low:,.0f}〜{high:,.0f}㎡）は別途")),
            recommended="add", convention=14, fingerprint=fingerprint_of(["expected_stairs", n, stair_bays])))
        checks.append(dict(watch="expected_stairs", label=LABEL, target="階段", result="suspect", detail="階段の部材が 0 個"))

    # 2. 屋上のパラペット・立上り。屋上は、いちばん上の床の高さ。ただし、その範囲が下の高さの半分に満たなければ
    # 塔屋とみて、下の高さ（本屋根）にする。「立上り」の文字は基礎の立上りにも使うので、比べるかの判断には使わない
    # （根拠の文にだけ足す）。2 つ以上の床の高さを持ち、図面に「パラペット」とある建物も比べる
    roof = frame[-1] if frame else None
    if n >= 2 and roof is not None and _area(roof) < 0.5 * _area(frame[-2]):
        roof = frame[-2]
    worded = bool(words.get("parapet")) and n >= 2
    if roof is None or not (n >= 3 or worded):
        checks.append(dict(watch="expected_parapet", label=LABEL, target="屋上のパラペット・立上り", result="skipped",
                           detail="床の高さが 3 つ未満で、図面に「パラペット」の記載も無いので比べない"))
    else:
        edges = [b for b in boxes if b.type in EDGE_TYPES and b.z1 >= roof["level"] - tol and b.z0 >= roof["level"] - 1.0]
        perimeter = _exterior_length(roof.get("outline") or roof["footprint"])
        if edges:
            checks.append(dict(watch="expected_parapet", label=LABEL, target="屋上のパラペット・立上り", result="ok",
                               detail=f"屋上（{'・'.join(roof['names'])}）にパラペット・手すり壁 {len(edges)} 個"))
        elif perimeter <= 0:
            checks.append(dict(watch="expected_parapet", label=LABEL, target="屋上のパラペット・立上り", result="skipped",
                               detail="屋上の外周が分からないので比べない"))
        else:
            h_low, h_high = t["parapet_height_low_m"], t["parapet_height_high_m"]
            low, high = perimeter * h_low * 2, perimeter * h_high * 2
            clue = "。".join(x for x in (_where(words, "parapet"), _where(words, "upstand")) if x)
            name = "・".join(roof["names"])
            suspicions.append(Suspicion(
                key="expected_parapet", kind="expected_parapet", title="屋上のパラペット・立上りがありません",
                location={"floors": roof["names"], "level_m": roof["level"]},
                evidence=f"屋上（{name}・高さ {roof['level']:.2f}m）の外周 約 {perimeter:,.0f}m に、パラペット・立上りの部材が 0 個。"
                         f"見込みは 外周 × 高さ {h_low:.1f}〜{h_high:.1f}m × 内外 2 面" + (f"。{clue}" if clue else ""),
                low_m2=low, high_m2=high, handling="ask",
                question="パラペット・立上りは意匠図（矩計図・立面図）に描かれることが多いです（描き方 14）。屋上の外周にありますか",
                options=(Option("add", "パラペット・立上りを足す", resolves=False),
                         Option("none", "無い（手すりは鉄骨・勾配の屋根など）", resolves=True,
                                condition="屋上のパラペット・立上りは無いものとした"),
                         Option("separate", "別途（この見積に含めない）", resolves=True,
                                condition=f"屋上のパラペット・立上り（約 {low:,.0f}〜{high:,.0f}㎡）は別途")),
                recommended="add", convention=14,
                fingerprint=fingerprint_of(["expected_parapet", roof["level"], round(perimeter, 0)])))
            checks.append(dict(watch="expected_parapet", label=LABEL, target="屋上のパラペット・立上り", result="suspect",
                               detail=f"外周 約 {perimeter:,.0f}m に 0 個"))

    # 3. 地上の壁（柱と梁の建物で、壁の型枠の面が外周の見込みの面に比べて極端に少ない）。2026-11-19 までは壁の長さを
    # 外周と比べていたが、全長に開口のある腰壁でも長さが満額で入り、壁の大半が無いのに黙った（岐阜・段A の (c)）。
    # 指紋は前と同じ材料（長さ）のままにし、答えた疑いを作り直さない
    stories = list(zip(frame, frame[1:]))
    columns = [b for b in boxes if b.type == "COL"]
    if not stories or not columns:
        checks.append(dict(watch="expected_walls", label=LABEL, target="地上の壁", result="skipped",
                           detail="柱と床の高さ 2 つ以上の建物でないので比べない"))
    else:
        total_perimeter = wall_length = existing = net = 0.0
        unsaved = 0
        for lower, upper in stories:
            perimeter = _exterior_length(lower["footprint"])
            boundary = lower["footprint"].boundary
            standing = [c for c in columns if abs(c.z0 - lower["level"]) <= tol]
            edge_columns = [c for c in standing
                            if boundary.distance(_point(c.cx, c.cy)) <= PERIMETER_BAND_M]
            column_length = sum(min(c.x1 - c.x0, c.y1 - c.y0) for c in edge_columns)
            beams = [b.z1 - b.z0 for b in boxes if b.type == "GIR" and abs(b.z1 - upper["level"]) <= t["slab_level_tolerance_m"]]
            beam = sum(beams) / len(beams) if beams else DEFAULT_BEAM_DEPTH_M
            height = upper["level"] - lower["level"]
            walls = [b for b in boxes if b.type in WALL_TYPES and lower["level"] - tol <= (b.z0 + b.z1) / 2 <= upper["level"] + tol]
            total_perimeter += perimeter
            wall_length += sum(_length(w) for w in walls)
            existing += sum(_wall_face(w) for w in walls)
            unsaved += sum(1 for w in walls if w.adopted is None)
            net += max(0.0, perimeter - column_length) * max(0.0, height - beam) * 2
        share = existing / net if net > 0 else 1.0
        detail = (f"外周 計 約 {total_perimeter:,.0f}m・見込みの面 約 {net:,.0f}㎡ に対し、壁の型枠の面 約 {existing:,.0f}㎡"
                  f"（{share:.0%}・壁の長さ 計 約 {wall_length:,.0f}m）"
                  + (f"。型枠の値が無い壁 {unsaved} 枚は箱の両面で数えた（開口を引いていない）" if unsaved else ""))
        if share >= t["wall_share_flag"]:
            checks.append(dict(watch="expected_walls", label=LABEL, target="地上の壁", result="ok", detail=detail))
        else:
            opening = t["wall_opening_high"]
            high = max(0.0, net - existing)
            low = max(0.0, net * (1 - opening) - existing)
            suspicions.append(Suspicion(
                key="expected_walls", kind="expected_walls", title="地上の壁が外周に比べて少ない疑い",
                location={"floors": [", ".join(m["names"]) for m in frame]},
                evidence=f"{len(stories)} 階分で、{detail}。見込みは、外周 − 柱の幅の分 ×（階高 − 梁の成）× 内外 2 面 = 約 {net:,.0f}㎡ の"
                         f"{1 - opening:.0%}〜100%（窓などの開口の分）から、今の壁の型枠 約 {existing:,.0f}㎡ を引いた量",
                low_m2=low, high_m2=high, handling="ask",
                question="外周の壁は意匠図に描かれることが多いです（描き方 14）。外周の壁は鉄筋コンクリートですか",
                options=(Option("add", "壁を足す（意匠図から）", resolves=False),
                         Option("not_rc", "鉄筋コンクリートでない（ALC・カーテンウォールなど）", resolves=True,
                                condition="外周の壁は鉄筋コンクリートでないものとして型枠に含めない"),
                         Option("separate", "別途（この見積に含めない）", resolves=True,
                                # 見込みが 0 の時に「約 0〜0㎡」と刷らない（2026-11-14 壁打ち・同じ量の書き方）
                                condition=(f"地上の壁（約 {amount_range(low, high)}㎡）は別途" if amount_range(low, high)
                                           else "地上の壁は別途"))),
                recommended="add", convention=14,
                fingerprint=fingerprint_of(["expected_walls", len(stories), round(total_perimeter, 0), round(wall_length, 0)])))
            checks.append(dict(watch="expected_walls", label=LABEL, target="地上の壁", result="suspect", detail=detail))

    # 4. EV のピット・設備基礎（図面の文字で比べる）
    if cues is None:
        checks.append(dict(watch="expected_words", label=LABEL, target="EV・設備基礎・型枠の区分", result="skipped",
                           detail="図面の文字を読んでいないので比べない（「図面の文字を読む」で読めます）"))
        return suspicions, checks
    if words.get("elevator"):
        if any(b.type == "PIT" for b in boxes):
            checks.append(dict(watch="expected_elevator", label=LABEL, target="EV のピット", result="ok", detail="ピットの部材あり"))
        else:
            low, high = t["elevator_m2_low"], t["elevator_m2_high"]
            suspicions.append(Suspicion(
                key="expected_elevator", kind="expected_elevator", title="EV のピットがありません",
                location={}, evidence=f"{_where(words, 'elevator')}があるのに、ピットの部材が 0 個。見込みは 1 か所 約 {low:.0f}〜{high:.0f}㎡",
                low_m2=low, high_m2=high, handling="ask", question="エレベーターのピットはありますか（基礎伏図・EV 詳細図）",
                options=(Option("add", "ピットを足す", resolves=False),
                         Option("none", "ピットは無い（別の構造・既製品）", resolves=True, condition="EV のピットは無いものとした"),
                         Option("separate", "別途（この見積に含めない）", resolves=True,
                                condition=f"EV のピット（約 {low:.0f}〜{high:.0f}㎡）は別途")),
                recommended="add", fingerprint=fingerprint_of(["expected_elevator", len(words["elevator"])])))
            checks.append(dict(watch="expected_elevator", label=LABEL, target="EV のピット", result="suspect", detail="ピットが 0 個"))
    if words.get("equipment_base"):
        bases = [m for m in members if m.get("location_type") == "EQUIPMENT_FOUNDATION"]
        pending = sorted(str(m["id"]) for m in bases if not m.get("is_confirmed")
                         and isinstance(m.get("watch_fill"), dict) and m["watch_fill"].get("part") == "equipment")
        if pending:
            # 仮配置の個数も注記の数も、図面で必要な台数の証明にはならない。再追加の操作は出さない。
            detail = f"設備基礎{len(bases)}個のうち{len(pending)}個は仮配置のまま未確認です"
            suspicions.append(Suspicion(
                key="equipment_review", kind="equipment_review", title=f"設備基礎の仮配置を確認（{len(pending)}個）",
                location={"member_ids": pending}, evidence=f"{detail}。{_where(words, 'equipment_base')}と照合してください。",
                low_m2=None, high_m2=None, handling="notify",
                question="原図で各階の台数を照合し、読取確認で寸法と位置を確認してください。",
                options=(Option("review", "原図と照合するまで保留", resolves=False),),
                recommended="review", fingerprint=fingerprint_of(["equipment_review", pending])))
            checks.append(dict(watch="expected_equipment", label=LABEL, target="設備基礎", result="suspect", detail=detail))
        elif bases:
            checks.append(dict(watch="expected_equipment", label=LABEL, target="設備基礎", result="ok", detail="設備基礎の部材あり"))
        else:
            details = _equipment_details(equipment)
            suspicions.append(Suspicion(
                key="expected_equipment", kind="expected_equipment", title="設備基礎がありません",
                location={}, evidence=f"{_where(words, 'equipment_base')}があるのに、設備基礎の部材が 0 個（量は図面で決まる）"
                + ("。図面の注記の寸法を根拠の内訳に添えます（幅×奥行×高さ mm・基礎の数は注記の数と限らないので図面で数える）"
                   if (equipment or {}).get("specs") else ""),
                low_m2=None, high_m2=None, handling="ask", question="設備基礎（機械・設備の台）はこの見積に入りますか",
                options=(Option("add", "設備基礎を足す", resolves=False),
                         Option("none", "無い", resolves=True, condition="設備基礎は無いものとした"),
                         Option("separate", "別途（この見積に含めない）", resolves=True, condition="設備基礎の型枠は別途")),
                # 注記の寸法が読めたら「足す」を推奨（決定 10: 設備基礎は外さず寸法を聞いて入れる）。読めない時は今までどおり
                recommended="add" if (equipment or {}).get("specs") else "separate", details=details,
                # 寸法と個数を答えて設備基礎の部材を作る口（api/watch.py・watches/equipment_fix.py）。specs は答えの欄の
                # 推奨の寸法（注記の多い順・mm。高さだけの注記は幅と奥行が None）
                fix={"equipment": True, "specs": [
                    {k: spec.get(k) for k in ("width_mm", "depth_mm", "height_mm", "notes")}
                    for spec in list((equipment or {}).get("specs") or [])[:MAX_EQUIPMENT_SPECS]]},
                fingerprint=fingerprint_of(["expected_equipment", len(words["equipment_base"])])))
            checks.append(dict(watch="expected_equipment", label=LABEL, target="設備基礎", result="suspect", detail="部材が 0 個"))

    # 5. 計算の仕組みでは区分しない物（知らせるだけ・答えなければ数え方を見積条件の文にする）
    used, names = _used_classes(members, settings)
    for key, word, codes, title, condition in KINDS:
        if not words.get(key):
            continue
        if codes and _specified(used, names, codes, word or "￿"):
            checks.append(dict(watch="expected_kind", label=LABEL, target=CUE_LABELS[key], result="ok",
                               detail="型枠の区分で指定あり"))
            continue
        suspicions.append(Suspicion(
            key=f"expected_kind:{key}", kind="expected_kind", title=title, location={},
            evidence=f"{_where(words, key)}。" + ("型枠の区分（面ごと）で指定すると、内訳の別の行に分かれます" if codes
                                                   else "この製品は面積だけを数えます"),
            low_m2=None, high_m2=None, handling="notify", question=None,
            options=(Option("as_is", "このまま（見積条件に書く）", resolves=True, condition=condition),
                     Option("none", "図面の記載は当てはまらない", resolves=True)),
            recommended="as_is", fingerprint=fingerprint_of(["expected_kind", key])))
        checks.append(dict(watch="expected_kind", label=LABEL, target=CUE_LABELS[key], result="suspect",
                           detail="図面に記載あり・区分の指定なし" if codes else "図面に記載あり"))
    return suspicions, checks


def _equipment_details(equipment: dict[str, Any] | None) -> tuple[str, ...]:
    """設備基礎の質問の根拠の内訳: 注記の寸法ごとの 1 行（注記の多い順）と、寸法を読む前の図面の知らせ"""
    specs = list((equipment or {}).get("specs") or [])
    lines = [f"注記「設備基礎 {spec_text(spec)}」{spec['notes']} か所（{pages_text(spec['places'])}）"
             for spec in specs[:MAX_EQUIPMENT_SPECS]]
    if len(specs) > MAX_EQUIPMENT_SPECS:
        rest = specs[MAX_EQUIPMENT_SPECS:]
        lines.append(f"ほかの寸法 {len(rest)} 種類（注記 {sum(spec['notes'] for spec in rest)} か所）")
    unread = (equipment or {}).get("unread") or []
    if unread:
        lines.append(f"設備基礎の注記の寸法を読む前の図面の記録が {len(unread)} 件あります（「図面の文字を読む」で読み直すと寸法を添えます）")
    return tuple(lines)


def _point(x: float, y: float):
    from shapely.geometry import Point

    return Point(x, y)
