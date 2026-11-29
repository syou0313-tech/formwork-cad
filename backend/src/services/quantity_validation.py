"""Carry explicit limits of a quantity model through approval and exports."""
import math

PARTITION_FORMWORK_NOTE = (
    "人工分割・体積のみ検算の部材です。型枠は人工切断面を含む可能性があり、"
    "実際に施工する面・接触控除を別途検算する必要があります"
)


STAIR_SIDE_NOT_COUNTED_NOTE = "階段の側板のせいが未入力のため、側板（ささら）は未計上です"
STAIR_LANDING_NOT_COUNTED_NOTE = "階段の踊り場の幅・奥行が未入力のため、踊り場は未計上です"


def _stair_notes(properties: dict) -> list[str]:
    """計算はするが面が欠けている階段を、未計上と分かるように帳票まで運ぶ（基準 (6)2)）。"""
    notes = []
    if not properties.get("side_depth"):
        notes.append(STAIR_SIDE_NOT_COUNTED_NOTE)
    if not (properties.get("landing_width") and properties.get("landing_depth")):
        notes.append(STAIR_LANDING_NOT_COUNTED_NOTE)
    return notes


def quantity_review_notes(properties, member_type=None) -> list[str]:
    if str(getattr(member_type, "value", member_type) or "") == "STR":
        return _stair_notes(properties if isinstance(properties, dict) else {})
    if not isinstance(properties, dict):
        return []
    if (properties.get("audit_artificial_partition") is True
            or properties.get("audit_volume_validation_only") is True
            or properties.get("quantity_validation") == "volume_only"):
        return [PARTITION_FORMWORK_NOTE]
    return []


def valid_quantity_value(value) -> bool:
    """数量として利用可能な有限・非負値。未保存とboolは数量ではない。"""
    try:
        return (value is not None and not isinstance(value, bool)
                and math.isfinite(float(value)) and float(value) >= 0)
    except (TypeError, ValueError, OverflowError):
        return False


def stored_quantity_errors(area, concrete_volume) -> list[str]:
    """保存欠損と実数量0を区別する。読取と凍結値の再計算応答で共用する。"""
    errors = []
    for value, missing, invalid in (
        (area, "保存された数量がありません", "保存された面積が不正です"),
        (concrete_volume, "保存された体積がありません", "保存された体積が不正です"),
    ):
        if value is None:
            errors.append(missing)
            continue
        if not valid_quantity_value(value):
            errors.append(invalid)
    return errors


# 同じ階に図面との対応が未解決の部材があるため、計算を見送った部材の文（estimation_service が保存する）
FLOOR_EVIDENCE_PENDING = ("同じ階の部材に原図との対応が未解決の入力があります。"
                          "接触・重複控除への影響を確定できないため、根拠確認後に再計算してください")
MEMBER_EVIDENCE_PENDING = "原図との対応根拠が未解決です: "
# 天端を読めないまま 0 で置いた部材（値の契約の「不明」・2026-11-28・読取のハーネスの段 1 の (3)）。その部材だけを計算から外す
# （同じ階のほかの部材は止めない。接する部材は evidence_quantity_errors の provisional で待たせる）。判定は value_sources.placed_zero_tops
# 未解決の部材（原図との対応が未解決・天端が不明）に接する部材と、柱の下端の決めに効く部材が未解決の時の柱
# （2026-11-28・読取のハーネスの段 1 の (4)・下の evidence_quantity_errors）。文は保存され、積算準備が読む
DEPENDENT_EVIDENCE_PENDING = ("接する部材の入力が未確定です（原図との対応・天端の高さ）。"
                              "接触・重複控除への影響を確定できないため、その部材を直してから再計算してください: ")
COLUMN_EVIDENCE_PENDING = ("柱の下端を決める部材（基礎・基礎梁・梁・床板・柱）の入力が未確定です。"
                           "柱の高さを確定できないため、その部材を直してから再計算してください: ")
UNKNOWN_TOP_PENDING = ("天端の高さが図面から読めていません（読めないまま 0 で置いた値は数量に使いません）。"
                       "読取確認で天端の高さを入れてください")


# 位置を読めないまま仮に置いた部材（2026-11-28・優先表 順 0 の ②・決定 15）。判定は value_sources.unplaced_positions。
# 本当の位置が分からず、どの部材に接するかも分からないので、原図との対応が未解決の部材と同じく同じ階の全部と仮の箱に
# 接する部材・柱の下端の決めに効く時の柱を見送る（evidence_quantity_errors の unplaced）
UNPLACED_PENDING = ("位置が図面から読めていません（読めないまま仮に置いた位置は数量に使いません）。"
                    "部材を図面の位置へ動かしてください")


# 取込の値の契約で「不明」の値（2026-11-28・優先表 順 0 の ③・決定 15）。判定は member_input_review.contract_unknowns
# （build_input_status の value_unknowns・value_blocking）。寸法が不明なら箱が確かでないので、原図との対応が未解決の
# 部材と同じく同じ階の全部と接する部材を見送る。天端だけが不明なら平面は確かなので、天端を読めないまま 0 の部材と同じ
VALUE_UNKNOWN_PENDING = ("取込の値の契約で値が不明です（不明の値は数量に使いません）。"
                         "読取確認で値を入れるか、原図と照合して確定してください: ")


def value_unknown_message(state) -> str:
    """値の契約の不明の文（どの値が・なぜ）"""
    items = state.get("value_unknowns") or []
    return VALUE_UNKNOWN_PENDING + " / ".join(f"{item['label']}（{'・'.join(item['reasons'])}）" for item in items)


def skipped_for_unplaced(row) -> bool:
    """位置が読めないために計算から外した部材か（部材を図面の位置へ動かして積算すれば入る）"""
    if row.get("is_locked") or row.get("is_locked_by_approval"):
        return False
    return (row.get("a_reason_type") == "error" and row.get("b_error_reason") is None
            and UNPLACED_PENDING in (row.get("a_reason") or ""))


def skipped_for_unknown_top(row) -> bool:
    """天端が不明のために計算から外した部材か（読取確認で天端を入れて積算すれば入る）"""
    if row.get("is_locked") or row.get("is_locked_by_approval"):
        return False      # 凍結した部材は計算し直さない
    return (row.get("a_reason_type") == "error" and row.get("b_error_reason") is None   # 形の計算の失敗は部材の欄で直す
            and UNKNOWN_TOP_PENDING in (row.get("a_reason") or ""))


def skipped_for_evidence(row) -> bool:
    """図面との対応が未解決のために計算を見送った部材か（その部材自身の計算の失敗ではない。片付けて積算すれば入る）"""
    if row.get("is_locked") or row.get("is_locked_by_approval"):
        return False        # 凍結した部材は計算し直さない（片付けても入らない）
    reason = row.get("a_reason") or ""
    return (row.get("a_reason_type") == "error" and row.get("b_error_reason") is None
            and any(text in reason for text in (FLOOR_EVIDENCE_PENDING, MEMBER_EVIDENCE_PENDING,
                                                DEPENDENT_EVIDENCE_PENDING, COLUMN_EVIDENCE_PENDING)))


def calculation_row_errors(row) -> list[str]:
    """部材 1 つの計算の誤りと、保存値の欠け・不正（集計と積算準備が同じ判定を使う）。

    row は formwork_area（採用した面積）・concrete_volume・a_reason_type・a_reason・b_error_reason・
    is_locked・is_locked_by_approval を持つ辞書。ロック・承認済みの部材は、凍結した値を使うので計算の誤りを見ない。
    """
    errors = []
    if not (row.get("is_locked") or row.get("is_locked_by_approval")):
        if row.get("a_reason_type") == "error":
            errors.append(row.get("a_reason") or "部材の計算が失敗しています")
        if row.get("b_error_reason") is not None:
            errors.append(row["b_error_reason"] or "立体計算が失敗しています。入力形状を確認して再計算してください")
    errors.extend(stored_quantity_errors(row.get("formwork_area"), row.get("concrete_volume")))
    return errors


# --- 未解決の部材に依存する部材（2026-11-28・読取のハーネスの段 1 の (4)） ---
# 未解決の部材（仮の形）の真の形は分からない。調べた結果（作業指示書 W4 の (4)・decided.md）:
#   接触・重複の控除と区分の順序の切り取りは、相手がある時だけ減らす。ただし相手が増えると多くなる経路が 2 つある。
#   (1) 柱の下端の決め（lowest_column.decide_columns）: 下の基礎・基礎梁・梁・床板・柱で柱が延び、基礎柱が足される。
#   (2) 梁と床板の接続の帯（spatial_queries の mlit_verified_contacts）: 床板を切る先の部材が梁の面のすぐ外にあると、
#       接続の帯から除かれ、梁・床板の控除が減る。
#   どちらも相手の真の位置で決まるので、仮の形からの距離では独立を言えない。
# そのため、部材ごとに確かな事が違う 2 つで扱いを分ける:
#   原図との対応が未解決（quantity_blocking。位置も寸法も確かでない）… 今までどおり同じ階の全部を待たせる
#     （FLOOR_EVIDENCE_PENDING）。加えて、今まで漏れていた別の階で仮の形に接する部材と、柱の下端の決めに効く種類なら
#     同じ階と上の階の柱を待たせる。
#   天端だけが不明（provisional・value_sources.placed_zero_tops。平面の形は確か）… 平面で重なる・接する部材を、
#     階と高さによらず待たせる（真の高さがどこでも、接触・帯の切り取り・柱の下端は平面で重なる部材にしか効かない）。
#     人が固定・承認で凍結した部材は待たせない（凍結した値を使う。読む側の集計と同じ）。
#   値だけが割れている（同じ位置・符号の重なり・寸法の候補の食い違い。未解決の項目がこれだけ・2026-11-29 板 T-X0・
#     判断表 ER-GEN-17）… 置き場所は確か。候補の大きさの広がりまで箱を広げ、それに接する部材（高さだけが割れている時は
#     平面で）だけを待たせる。同じ階のほかの部材と、接しない柱は計算する（イエローハットは土間の厚さの割れ 1 枚で 1 階の
#     43 部材、岐阜は RF の S15 の重なり 5 枚で 398 部材を見送っていた）。上の 2 つの経路は、相手が候補の箱に接する時
#     だけ働く（柱の下端は柱が、接続の帯は帯を切る部材が、候補の箱に接する）。
# 待たせた柱が延びている所（形の計算の立体の下端が、柱の中心と高さの下端より下）に接する部材も待たせる（延び方が
# 未解決の部材で決まるため。柱の下端の決めに効く種類が未解決の時）。
# 部材の箱（立体・平面の形・中心と高さの和）が読めない部材が絡む時は同じ階の全部を待たせる。
# 箱の読み方は、呼び出し元の SQL に EXTENT_COLUMNS を足して渡す（DB を読まない純粋な関数のまま）。
EXTENT_COLUMNS = """
    ST_XMin(Box3D(m.solid_geometry)) AS ext_sx0, ST_XMax(Box3D(m.solid_geometry)) AS ext_sx1,
    ST_YMin(Box3D(m.solid_geometry)) AS ext_sy0, ST_YMax(Box3D(m.solid_geometry)) AS ext_sy1,
    ST_ZMin(Box3D(m.solid_geometry)) AS ext_sz0, ST_ZMax(Box3D(m.solid_geometry)) AS ext_sz1,
    ST_XMin(Box2D(m.geometry)) AS ext_gx0, ST_XMax(Box2D(m.geometry)) AS ext_gx1,
    ST_YMin(Box2D(m.geometry)) AS ext_gy0, ST_YMax(Box2D(m.geometry)) AS ext_gy1,
    f.elevation AS ext_elevation, m.pos_z AS ext_pos_z, m.height AS ext_height"""
# 接するとみる隙間。形の計算の接触の届く距離（面の外 2.25mm）・すき間の扱い（2mm）・別の階の柱の平面の許し（2mm）より
# 十分大きくとった余裕
DEPENDENCY_GAP_M = 0.02
# 柱の下端の決めが読む種類（lowest_column_records._PLACEMENT_TYPES と同じ。試験で一致を守る）
COLUMN_BOTTOM_TYPES = frozenset(("COL", "FGB", "FND", "SLB", "SLA", "DOM", "GIR", "BEM"))
_CELL_M = 4.0
_MAX_CELLS = 2500       # これより広い部材（座標の単位の取り違えなど）は格子に入れず、全部と比べる


def _finite(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _get(row, key):
    return row.get(key) if hasattr(row, "get") else getattr(row, key, None)


def member_extent(row) -> tuple | None:
    """部材の絶対座標の箱 (x0, x1, y0, y1, z0, z1)。形の計算の立体の箱と、平面の形 × 中心と高さの箱の和（どちらかで
    控除に使われ得る範囲を全部覆う）。平面か高さが読めなければ None"""
    solid = [_finite(_get(row, f"ext_s{axis}{end}")) for axis in "xyz" for end in "01"]
    plan = [_finite(_get(row, f"ext_g{axis}{end}")) for axis in "xy" for end in "01"]
    boxes_xy, ranges_z = [], []
    if None not in solid:
        boxes_xy.append(solid[:4])
        ranges_z.append(solid[4:])
    if None not in plan:
        boxes_xy.append(plan)
    own = _own_range(row)
    if own is not None:
        ranges_z.append(own)
    if not boxes_xy or not ranges_z:
        return None
    return (min(b[0] for b in boxes_xy), max(b[1] for b in boxes_xy), min(b[2] for b in boxes_xy),
            max(b[3] for b in boxes_xy), min(r[0] for r in ranges_z), max(r[1] for r in ranges_z))


def _own_range(row):
    """中心と高さの高さの範囲（絶対）。読めなければ None"""
    elevation, center, height = (_finite(_get(row, key)) for key in ("ext_elevation", "ext_pos_z", "ext_height"))
    if None in (elevation, center, height) or height < 0:
        return None
    return [elevation + center - height / 2, elevation + center + height / 2]


def _extension(row, extent):
    """柱の立体が、中心と高さの下端より下へ延びている所の箱（延びていなければ None）"""
    own, bottom = _own_range(row), _finite(_get(row, "ext_sz0"))
    if extent is None or own is None or bottom is None or bottom >= own[0] - 1e-6:
        return None
    return (extent[0], extent[1], extent[2], extent[3], bottom, own[0])


def _touch(a, b, gap: float, *, plan_only: bool = False) -> bool:
    axes = 2 if plan_only else 3
    return all(a[2 * i] - gap <= b[2 * i + 1] and b[2 * i] - gap <= a[2 * i + 1] for i in range(axes))


def _cells(extent, gap: float):
    i0, i1 = math.floor((extent[0] - gap) / _CELL_M), math.floor((extent[1] + gap) / _CELL_M)
    j0, j1 = math.floor((extent[2] - gap) / _CELL_M), math.floor((extent[3] + gap) / _CELL_M)
    if (i1 - i0 + 1) * (j1 - j0 + 1) > _MAX_CELLS:
        return None
    return [(i, j) for i in range(i0, i1 + 1) for j in range(j0, j1 + 1)]


class _Index:
    """平面の格子で、箱の近い部材の候補を引く"""

    def __init__(self, extents: dict, skip: set):
        self.grid: dict[tuple, list[str]] = {}
        self.wide: list[str] = []
        for mid, extent in extents.items():
            if extent is None or mid in skip:
                continue
            cells = _cells(extent, DEPENDENCY_GAP_M)
            if cells is None:
                self.wide.append(mid)
                continue
            for cell in cells:
                self.grid.setdefault(cell, []).append(mid)

    def near(self, extent):
        cells = _cells(extent, DEPENDENCY_GAP_M)
        if cells is None:
            return list({mid for ids in self.grid.values() for mid in ids} | set(self.wide))
        found = set(self.wide)
        for cell in cells:
            found.update(self.grid.get(cell, ()))
        return found


def _grow(extent, by: float):
    """箱を各方向に by（m）だけ広げる（候補の大きさがどちらへ延びるか分からないので、全部の向きへ）"""
    x0, x1, y0, y1, z0, z1 = extent
    return (x0 - by, x1 + by, y0 - by, y1 + by, z0 - by, z1 + by)


def value_conflict(row, pending_issues) -> tuple[float, bool] | None:
    """未解決の項目が「値だけが割れている」物だけなら (候補の広がり m, 高さだけが割れているか)。ほかは None
    （置き場所も確かでないかもしれないので、今までどおり同じ階の全部を待たせる・2026-11-29 板 T-X0・判断表 ER-GEN-17）。
    同じ位置・符号の重なりだけなら、重なった読みのそれぞれが仮の形なので、候補が無くても広がり 0 とする"""
    from src.services.member_evidence_review import LEVEL_CONFLICT_CODES, VALUE_CONFLICT_CODES, conflict_spread_m

    codes = {issue.get("code") for issue in pending_issues}
    if not codes or not codes <= VALUE_CONFLICT_CODES | LEVEL_CONFLICT_CODES:
        return None
    spread = conflict_spread_m(row)
    if spread is None:
        if codes != {"member.duplicate_conflict"}:
            return None
        spread = 0.0
    return spread, bool(codes & LEVEL_CONFLICT_CODES)


def _size_unknown(state: dict) -> bool:
    """値の契約で寸法（天端以外）が不明か（箱が確かでない）"""
    return bool(state.get("value_blocking")) and any(
        item["field"] != "level" for item in state.get("value_unknowns") or [])


def holds_whole_floor(row, state: dict) -> bool:
    """同じ階の部材も小計から外す未解決か（原図との対応が未解決・値の契約で寸法が不明。天端だけの不明と、値だけが割れて
    いて箱の読める部材は階を止めない）。画面の案内（calculation_scope_review）と evidence_quantity_errors で同じ判定"""
    if state.get("quantity_blocking"):
        pending = [issue for issue in state.get("evidence_review", {}).get("issues", []) if not issue.get("resolved")]
        return value_conflict(row, pending) is None or member_extent(row) is None or _size_unknown(state)
    return _size_unknown(state)


# --- 分からない値は仮で進める（2026-11-29 板 T-X0 の (2)・決定 22・判断表 ER-GEN-17） ---
# 見送りの理由（evidence_quantity_errors）がある部材も、その部材自身が値を持たない種類でなければ、今の値で仮に計算し、
# 仮の印を付けて合計に入れる（仮が残る間は帳票を確定にしない）。値を持たない種類は今までどおり外す:
#   天端を読めないまま 0（UNKNOWN_TOP_PENDING）・位置を読めないまま仮に置いた（UNPLACED_PENDING）・値の契約で寸法
#   （天端以外）が不明（_size_unknown）。
# 積算（estimation_service）と保存値を読む側（集計・底受け・帳票・積算準備）は、下の quantity_status 1 つで分ける
PROVISIONAL_PENDING = "仮の計算（確かめ待ち）: "
PROVISIONAL_NOTE = "仮の数量（確かめ待ち・確定ではありません）"


def no_value_members(statuses: dict, unknown_tops=(), unplaced=()) -> set[str]:
    """部材自身が値を持たない種類の部材（天端を読めないまま 0・位置を読めないまま仮に置いた・値の契約で寸法が不明）"""
    ids = {str(mid) for mid in unknown_tops} | {str(mid) for mid in unplaced}
    return ids | {str(mid) for mid, state in statuses.items() if _size_unknown(state)}


def quantity_status(evidence, missing, row_errors, *, no_value: bool = False) -> str:
    """部材 1 つの数量の扱い: "calculated"（合計に入る）・"provisional"（仮の値で合計に入る・確定にしない）・
    "excluded"（合計から外す）。

    evidence は見送りの理由（evidence_quantity_errors の値）、missing は必要寸法の不足、row_errors は保存値の欠け・不正と
    計算の失敗（読む側は calculation_row_errors、積算は保存値の不正と計算の失敗）。積算と読む側で同じ判定に使う"""
    if missing or row_errors:
        return "excluded"
    if evidence:
        return "excluded" if no_value else "provisional"
    return "calculated"


def saved_evidence_errors(rows, statuses: dict) -> tuple[dict[str, list[str]], set[str]]:
    """保存値を読む側の見送りの理由と、値を持たない部材（積算と同じ判定）。

    天端を読めないまま 0 の部材と位置を読めないまま仮に置いた部材は、最後の積算が残した理由（a_reason）から拾う
    （積算は DB の操作の記録まで読んで決める。読む側は積算の決めをそのまま使う・要再計算の間は帳票が確定にならない）"""
    tops = [str(row["id"]) for row in rows if skipped_for_unknown_top(row)]
    unplaced = [str(row["id"]) for row in rows if skipped_for_unplaced(row)]
    errors = evidence_quantity_errors(rows, statuses, provisional=tops, unplaced=unplaced)
    return errors, no_value_members(statuses, tops, unplaced)


def saved_quantity_status(row, evidence: dict, no_value: set, missing) -> str:
    """保存値を読む側の 1 部材の扱い（row は採用した面積を formwork_area に持つ辞書。quantity_status に保存値の検査
    calculation_row_errors を渡す）"""
    mid = str(row["id"])
    return quantity_status(evidence.get(mid), missing, calculation_row_errors(row), no_value=mid in no_value)


def _names(rows_by_id, ids) -> str:
    names = sorted({str(rows_by_id[i].get("name") or "符号なし") for i in ids})
    return "・".join(names[:3]) + (f" ほか {len(names) - 3} 件" if len(names) > 3 else "")


# --- 候補の幅（2026-11-29 第 171 回・判断表 ER-GEN-17） ---
# 仮の部材のうち、値だけが割れている部材（箱の読める物）とその候補の箱に接して待つ部材だけは、候補の場合ごとに計算し直して
# 幅を出せる。ほかの理由で待つ部材（位置・天端が読めない部材に依存する・柱の下端の決めが変わり得る等）は幅を出さない。
# evidence_quantity_errors の causes に、部材ごとの待つ理由を (RANGE_VALUE, 割れている部材の id) か
# (RANGE_UNREADABLE, 読めない理由) の組で集める（見送りの文と数量は変えない）
RANGE_VALUE = "value"
RANGE_UNREADABLE = "unreadable"
RANGE_POSITION = "位置・天端が図面から読めていないため"
RANGE_LEVEL = "中心の高さの候補が割れていて、高さの位置の候補は測っていないため"
RANGE_COLUMN = "柱の下端の決めが候補の値で変わり得るため"
RANGE_FIXED = "数量を人が固定した部材のため"
RANGE_FAILED = "候補の値では計算できなかったため"
RANGE_NO_CANDIDATE = "今の値と違う候補の値が読めないため"
CANDIDATE_RANGE_PREFIX = "候補の幅: "
RANGE_UNREADABLE_PREFIX = "幅は読めません"


RANGE_NOT_RECORDED = "候補の幅が記録されていないため（積算をやり直すと出ます）"
_RANGE_KEYS = ("area_min", "area_max", "volume_min", "volume_max")


def candidate_range_of(input_values) -> dict:
    """保存の根拠（calculation_reasons.input_values）から候補の幅を読む。無い・壊れている時は読めないと返す"""
    entry = input_values.get("candidate_range") if isinstance(input_values, dict) else None
    if isinstance(entry, dict) and (isinstance(entry.get("unavailable"), str) or all(
            isinstance(entry.get(key), (int, float)) and not isinstance(entry.get(key), bool) for key in _RANGE_KEYS)):
        return entry
    return {"unavailable": RANGE_NOT_RECORDED}


def candidate_range_text(entry: dict) -> str:
    """根拠の文の 1 行（calculation_reasons の candidate_range から）。読めない時は理由を書く（0 や今の値で埋めない）"""
    if "unavailable" in entry:
        return f"{RANGE_UNREADABLE_PREFIX}（{entry['unavailable']}）"
    text = (f"{CANDIDATE_RANGE_PREFIX}面積 {entry['area_min']:.2f}〜{entry['area_max']:.2f}㎡・体積 "
            f"{entry['volume_min']:.3f}〜{entry['volume_max']:.3f} m³（候補 {entry['scenarios']} 通り・"
            f"{'・'.join(entry['sources'])} の候補）")
    return text + (f"。{entry['note']}" if entry.get("note") else "")


def _cause(causes, mid, kind, value):
    if causes is not None:
        causes.setdefault(mid, set()).add((kind, value))


def evidence_quantity_errors(rows, statuses: dict, provisional=(), unplaced=(),
                             causes: dict | None = None) -> dict[str, list[str]]:
    """未解決の部材と、それに依存する部材の計算を見送る理由（部材の id → 文の一覧）。考え方は上の注記。

    原図との対応が未解決（statuses の quantity_blocking）の部材自身に MEMBER_EVIDENCE_PENDING、同じ階の部材に
    FLOOR_EVIDENCE_PENDING、別の階で仮の形に接する部材に DEPENDENT_EVIDENCE_PENDING。provisional（天端だけが不明。
    理由は呼び出し元が付ける）は、平面で重なる・接する部材に DEPENDENT_EVIDENCE_PENDING。柱の下端の決めに効く種類が
    未解決の時の柱に COLUMN_EVIDENCE_PENDING、その柱の延びた所に接する部材に DEPENDENT_EVIDENCE_PENDING。
    unplaced（位置を読めないまま仮に置いた部材・value_sources.unplaced_positions）は、自身に UNPLACED_PENDING、
    ほかは原図との対応が未解決の部材と同じ（2026-11-28・優先表 順 0 の ②）。
    未解決の項目が値の割れだけの部材（value_conflict）は、同じ階の全部でなく、候補の広がりまで広げた箱に接する部材と、
    その先の延びた柱に接する部材だけ（2026-11-29 板 T-X0）。
    causes に辞書を渡すと、部材ごとの待つ理由（候補の幅を出せるか）を足す（上の「候補の幅」の注記・返す文は同じ）。
    """
    rows_by_id = {str(row["id"]): row for row in rows}
    errors: dict[str, list[str]] = {}
    unresolved = []
    conflicts: dict[str, tuple[float, bool]] = {}     # 値だけが割れている部材 → (候補の広がり m, 平面で見るか)
    for mid, row in rows_by_id.items():
        state = statuses[mid]
        if not state.get("quantity_blocking"):
            continue
        unresolved.append(mid)
        pending_issues = [issue for issue in state.get("evidence_review", {}).get("issues", [])
                          if not issue.get("resolved")]
        errors[mid] = [MEMBER_EVIDENCE_PENDING + " / ".join(issue["message"] for issue in pending_issues)]
        conflict = value_conflict(row, pending_issues)
        if conflict is not None and not _size_unknown(state):
            conflicts[mid] = conflict
    # 位置を読めないまま仮に置いた部材（unplaced）も、未解決の部材として扱う（その部材に UNPLACED_PENDING）
    for mid in (str(item) for item in unplaced):
        if mid in rows_by_id and mid not in errors:
            unresolved.append(mid)
            errors[mid] = [UNPLACED_PENDING]
    # 値の契約で不明の値がある部材（優先表 順 0 の ③）。寸法が不明なら未解決の部材と同じ、天端だけなら天端が不明の部材と同じ
    value_tops: dict[str, str] = {}
    for mid, row in rows_by_id.items():
        state = statuses[mid]
        if not state.get("value_blocking") or mid in errors:
            continue
        if any(item["field"] != "level" for item in state.get("value_unknowns") or []):
            unresolved.append(mid)
            errors[mid] = [value_unknown_message(state)]
        else:
            value_tops[mid] = value_unknown_message(state)
    tops = [str(mid) for mid in provisional if str(mid) in rows_by_id and str(mid) not in errors]
    tops += [mid for mid in value_tops if mid not in tops]
    sources = set(unresolved) | set(tops)
    for mid in sources:
        if mid not in conflicts:
            _cause(causes, mid, RANGE_UNREADABLE, RANGE_POSITION)
    if not sources:
        return errors
    extents = {mid: member_extent(row) for mid, row in rows_by_id.items()}
    floor_of = {mid: str(row.get("floor_id")) for mid, row in rows_by_id.items()}
    index = _Index(extents, sources)

    def kind(mid):
        return str(rows_by_id[mid].get("type") or "")

    def level(mid):
        value = _finite(rows_by_id[mid].get("ext_elevation"))
        return -math.inf if value is None else value

    def frozen(mid):
        row = rows_by_id[mid]
        return bool(row.get("is_locked") or row.get("is_locked_by_approval"))

    held: dict[str, list[str]] = {}

    def hold(mid, text, *, top_only=False):
        # 天端だけ不明の部材のための見送りは、凍結した部材にしない（読む側は provisional を渡さず凍結値を数えるので、
        # 積算と集計の合計が食い違う・2026-11-28 レビュー）
        if mid not in errors and mid not in sources and mid not in held and not (top_only and frozen(mid)):
            held[mid] = [text]

    # 値だけが割れている部材（箱の読める物）は、候補の大きさまで広げた箱を仮の形にする（2026-11-29 板 T-X0・ER-GEN-17）
    boxed = {s: _grow(extents[s], conflicts[s][0]) for s in conflicts if extents[s] is not None}
    for source in conflicts:
        if source not in boxed:
            _cause(causes, source, RANGE_UNREADABLE, RANGE_POSITION)
        elif conflicts[source][1]:
            _cause(causes, source, RANGE_UNREADABLE, RANGE_LEVEL)
        else:
            _cause(causes, source, RANGE_VALUE, source)
    if causes is not None:
        # 割れている部材どうし（見送りの元どうしは下の 2. で拾わない）も、候補の箱に接すれば幅に効く
        for source, extent in boxed.items():
            for other in sources:
                if other != source and extents[other] is not None and \
                        _touch(extent, extents[other], DEPENDENCY_GAP_M, plan_only=conflicts[source][1]):
                    _cause(causes, other, *((RANGE_UNREADABLE, RANGE_LEVEL) if conflicts[source][1]
                                            else (RANGE_VALUE, source)))
    # 1. 原図との対応が未解決の部材の階は全部（位置も確かでない）。箱の読めない天端だけ不明の部材の階も全部。
    #    値だけが割れている部材は、階の全部でなく 2. の接する部材だけ（置き場所は確かで、候補の箱に接しない部材の型枠は
    #    その値で変わらない。条文で他の部材の値が効くのは接続部の控除・内法・最下階の柱の下端だけ）
    evidence_floors = {floor_of[s] for s in unresolved if s not in boxed}
    blind_top_floors = {floor_of[s] for s in tops if extents[s] is None}
    for mid in rows_by_id:
        if floor_of[mid] in evidence_floors | blind_top_floors:
            hold(mid, FLOOR_EVIDENCE_PENDING, top_only=floor_of[mid] not in evidence_floors)
            _cause(causes, mid, RANGE_UNREADABLE, RANGE_POSITION)
    # 2. 仮の形に接する部材（未解決は 3 次元で・天端だけ不明は平面で）。箱の読めない部材は未解決の部材の階で 1. が拾う
    touching: dict[str, set[str]] = {}
    for source in sources:
        extent = boxed.get(source, extents[source])
        if extent is None:
            continue
        plan_only = source not in errors or (source in boxed and conflicts[source][1])
        for other in index.near(extent):
            if _touch(extent, extents[other], DEPENDENCY_GAP_M, plan_only=plan_only):
                touching.setdefault(other, set()).add(source)
    for mid in sorted(touching):
        hold(mid, DEPENDENT_EVIDENCE_PENDING + _names(rows_by_id, touching[mid]),
             top_only=not (touching[mid] & set(unresolved)))
        for source in touching[mid]:
            if source in boxed and not conflicts[source][1]:
                _cause(causes, mid, RANGE_VALUE, source)
            else:
                _cause(causes, mid, RANGE_UNREADABLE, RANGE_LEVEL if source in boxed else RANGE_POSITION)
    # 3. 柱の下端の決めに効く種類が未解決なら、その階の高さ以上の階の柱（天端だけ不明は 2. の平面で重なる柱で足りる）
    # 値だけが割れている部材は、柱の下端に効くのは接する柱だけ（2. で待たせた。延びた所は 4.）
    column_sources = [mid for mid in unresolved if kind(mid) in COLUMN_BOTTOM_TYPES and mid not in boxed]
    boxed_columns = any(kind(mid) in COLUMN_BOTTOM_TYPES for mid in boxed)
    lowest = min((level(mid) for mid in column_sources), default=None)
    if lowest is not None:
        for mid in rows_by_id:
            if kind(mid) == "COL" and level(mid) >= lowest:
                hold(mid, COLUMN_EVIDENCE_PENDING + _names(rows_by_id, column_sources))
                _cause(causes, mid, RANGE_UNREADABLE, RANGE_POSITION)
    # 4. 待たせた柱の延びた所に接する部材（延び方が未解決の部材で決まる）。柱の下端に効く種類が未解決の時だけ
    if column_sources or boxed_columns or any(kind(mid) in COLUMN_BOTTOM_TYPES for mid in tops):
        extended: dict[str, set[str]] = {}
        for column in [mid for mid in held if kind(mid) == "COL"]:
            region = _extension(rows_by_id[column], extents[column])
            if region is None:
                continue
            for other in index.near(region):
                if other != column and _touch(region, extents[other], DEPENDENCY_GAP_M):
                    extended.setdefault(other, set()).add(column)
        for mid in sorted(extended):
            hold(mid, DEPENDENT_EVIDENCE_PENDING + _names(rows_by_id, extended[mid]),
                 top_only=not (column_sources or boxed_columns))
            _cause(causes, mid, RANGE_UNREADABLE, RANGE_COLUMN if boxed_columns and not column_sources
                   else RANGE_POSITION)
    errors.update(held)
    # 天端だけが不明な値の契約の部材は、自身の文をここで付ける（天端を読めないまま 0 の部材の文は呼び出し元が付ける）
    for mid, message in value_tops.items():
        errors.setdefault(mid, []).append(message)
    return errors
