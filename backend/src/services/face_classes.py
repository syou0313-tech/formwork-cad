"""型枠の区分（面ごと）。区分の一覧の検査と、部材の面ごとの区分の決定を 1 か所に置く（2026-11-11）。

計画 docs/plans/2026-11-11-real-reading-plan.md 追記 2 の確認 3（翔さん承認）。

実務の内訳は、同じ部材でも面で区分が分かれる（床板の底面はデッキ・断熱兼用型枠、端の側面は在来の型枠）。
それまでは部材ごとに「普通／打放」の 1 つだけで、部材の面積は丸ごと 1 行に入っていた。

## 持ち方
- 区分の一覧: 案件の設定 `formwork_classes`。最初から「普通型枠（NORMAL）・打放型枠（EXPOSED）」があり、足せる。
  足す区分は、名前と、合計の扱い（`conventional`＝在来型枠の合計に入れる／`separate`＝別の行にする）を持つ。
- まとめて指定する決まり: 案件の設定 `face_class_rules`。「階・通り芯の範囲・部材の種類・符号・面 → 区分」。
- 部材ごとの指定: `members.side_class`（側面）・`members.bottom_class`（底面）。空は「指定なし」。

## 効く順（強い順）
    側面: 部材の指定（side_class。これまでの「打放」も部材ごとに人が選んだ指定として扱う）＞ 決まり ＞ 既定（普通型枠）
    底面: 部材の指定（bottom_class）＞ 決まり ＞ 既定（側面と同じ）
決まりは上から順に見て、最初に当てはまったものを使う。

## 面積は変えない
区分は、採用済みの面積（部材ごとに 0.01㎡ へ丸め済み）を内訳のどの行へ入れるかだけを決める。
底面の区分が側面と違う部材だけ、底面の分（保存済みの底受けの内訳を 0.01㎡ に丸めた値）を底面の区分へ、
残りを側面の区分へ入れる。2 つの和は必ず採用済みの面積になる。底面の面積が分からない部材（人が数量を
固定した部材・根拠が無い部材）は分けずに側面の区分へ入れ、件数を出す（推測で分けない）。

この部品は DB を書き換えない。純関数と、集計のための読み出し（load_context）だけを持つ。
"""
from __future__ import annotations

import math
import re
import unicodedata
from typing import Any, Iterable, Mapping, Sequence

from src.services.grid_positions import grids_from_placements, load_grids  # noqa: F401  試験と API が使う
from src.utils.jis_round import jis_round

SETTING_CLASSES = "formwork_classes"
SETTING_RULES = "face_class_rules"

CONVENTIONAL, SEPARATE = "conventional", "separate"
TOTAL_KINDS = (CONVENTIONAL, SEPARATE)
TOTAL_KIND_LABELS = {CONVENTIONAL: "在来型枠の合計に入れる", SEPARATE: "別の行にする"}
FACES = ("side", "bottom")
FACE_LABELS = {"side": "側面", "bottom": "底面"}

# 最初からある区分（消せない・変えられない）。コードは members.formwork_type の値と同じ
BUILTIN_CLASSES: tuple[dict, ...] = (
    {"code": "NORMAL", "name": "普通型枠", "total": CONVENTIONAL},
    {"code": "EXPOSED", "name": "打放型枠", "total": CONVENTIONAL},
)
BUILTIN_CODES = frozenset(item["code"] for item in BUILTIN_CLASSES)
DEFAULT_CLASS = "NORMAL"

# 画面が「よく使う区分」として差し出す候補（足すかどうかは人が決める。足すまで一覧には入らない）
PRESET_CLASSES: tuple[dict, ...] = (
    {"code": "DECORATIVE", "name": "化粧打放型枠", "total": CONVENTIONAL},
    {"code": "FLAT_DECK", "name": "フラットデッキ", "total": SEPARATE},
    {"code": "FERRO_DECK", "name": "フェローデッキ", "total": SEPARATE},
    {"code": "INSULATION_FORM", "name": "断熱兼用型枠", "total": SEPARATE},
)

# 単価キー（CORE:{区分}:{部位区分}:…・最長 128 文字）の一部になるので、英大文字・数字・下線だけにする
CODE_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{1,31}$")
NAME_MAX = 40
MAX_CLASSES = 30
MAX_RULES = 200
MAX_RULE_NAMES = 200
MEMBER_TYPE_PATTERN = re.compile(r"^[A-Z]{2,4}$")
GRID_TOLERANCE_M = 0.001


class FaceClassError(ValueError):
    """区分の一覧・決まり・部材の指定が受け付けられない（文は利用者へそのまま見せる）"""


def _get(row: Any, key: str, default=None):
    if isinstance(row, Mapping):
        return row.get(key, default)
    return getattr(row, key, default)


def _text(value, label: str, limit: int, cell_start: bool = False) -> str:
    if not isinstance(value, str) or not value.strip():
        raise FaceClassError(f"{label}を入力してください")
    text = value.strip()
    if len(text) > limit:
        raise FaceClassError(f"{label}は {limit} 文字までにしてください")
    if any(ord(ch) < 32 for ch in text) or ":" in text:
        raise FaceClassError(f"{label}に使えない文字（改行・コロン）があります")
    # 帳票の欄の先頭に来る文字（区分の名前）。= で始まる文字は内訳書（Excel）で式として書かれ、
    # + - @ で始まる文字は CSV を表計算ソフトで開いた時に式として読まれる
    if cell_start and unicodedata.normalize("NFKC", text)[0] in "=+-@":
        raise FaceClassError(f"{label}の先頭に「=」「+」「-」「@」は使えません（表計算ソフトで式として扱われます）")
    return text


_SYMBOL_NOISE = re.compile(r"[\s\-‐－_・]")


def symbol_key(value) -> str:
    """決まりの符号と部材の符号を比べる時の形。全角と半角・空白・ハイフンの違いを無くす（大文字と小文字は区別する）。

    断面リストの引き当て（member_schedule_service.normalize_symbol）は大文字と小文字も区別しないが、
    図面には大文字と小文字で別の部材がある（大梁 B1 と小梁 b1 など）。決まりは人が部材を名指しするものなので、
    大文字と小文字は図面どおりに区別する。
    """
    return _SYMBOL_NOISE.sub("", unicodedata.normalize("NFKC", str(value or "")))


def validate_class_list(raw) -> list[dict]:
    """案件の設定 `formwork_classes`（足した区分の一覧）を検査して、保存する形にそろえる。

    最初からある 2 つ（普通・打放）は一覧に入れない（常にある）。同じコード・同じ名前は受けない。
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise FaceClassError("型枠の区分は一覧で指定してください")
    if len(raw) > MAX_CLASSES:
        raise FaceClassError(f"型枠の区分は {MAX_CLASSES} 件までにしてください")
    out, codes = [], set(BUILTIN_CODES)
    names = {item["name"] for item in BUILTIN_CLASSES}
    for entry in raw:
        if not isinstance(entry, dict) or set(entry) - {"code", "name", "total"}:
            raise FaceClassError("型枠の区分は、コード・名前・合計の扱いで指定してください")
        code = entry.get("code")
        if not isinstance(code, str) or not CODE_PATTERN.fullmatch(code):
            raise FaceClassError("区分のコードは、英大文字で始まる英大文字・数字・下線の 2〜32 文字にしてください")
        if code in codes:
            raise FaceClassError(f"区分のコード {code} が重なっています（普通型枠・打放型枠は最初からあります）")
        name = _text(entry.get("name"), "区分の名前", NAME_MAX, cell_start=True)
        if name in names:
            raise FaceClassError(f"区分の名前「{name}」が重なっています")
        total = entry.get("total")
        if total not in TOTAL_KINDS:
            raise FaceClassError("合計の扱いは「在来型枠の合計に入れる」か「別の行にする」を選んでください")
        codes.add(code)
        names.add(name)
        out.append({"code": code, "name": name, "total": total})
    return out


def class_catalog(settings: Mapping | None) -> dict[str, dict]:
    """区分の一覧（最初からある 2 つ＋案件で足した区分）。コード → {code, name, total, builtin}

    保存済みの設定が壊れていても読み出しは止めない（壊れた行は飛ばす。書く時は validate_class_list が止める）。
    """
    catalog = {item["code"]: {**item, "builtin": True} for item in BUILTIN_CLASSES}
    raw = (settings or {}).get(SETTING_CLASSES)
    for entry in raw if isinstance(raw, list) else []:
        if (isinstance(entry, dict) and isinstance(entry.get("code"), str) and entry["code"] not in catalog
                and isinstance(entry.get("name"), str) and entry.get("total") in TOTAL_KINDS):
            catalog[entry["code"]] = {"code": entry["code"], "name": entry["name"], "total": entry["total"],
                                      "builtin": False}
    return catalog


def class_name(catalog: Mapping[str, dict], code: str) -> str:
    """区分の名前。一覧に無いコード（消された区分）は、コードをそのまま見せる"""
    return catalog[code]["name"] if code in catalog else code


def validate_member_class(value, catalog: Mapping[str, dict], label: str) -> str | None:
    """部材の指定（side_class / bottom_class）。空は「指定なし」。一覧に無い区分は受けない"""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or value not in catalog:
        raise FaceClassError(f"{label}が、この案件の型枠の区分の一覧にありません")
    return value


def _grid_pair(raw, label: str):
    if raw is None:
        return None
    if (not isinstance(raw, list) or len(raw) != 2
            or not all(isinstance(item, str) and item.strip() and len(item.strip()) <= 50 for item in raw)):
        raise FaceClassError(f"決まりの{label}の範囲は、通り芯の名前 2 つ（ここから・ここまで）で指定してください")
    return [raw[0].strip(), raw[1].strip()]


def validate_rules(raw, catalog: Mapping[str, dict], floor_ids: Sequence[str] | None = None) -> list[dict]:
    """案件の設定 `face_class_rules`（まとめて指定する決まり）を検査して、保存する形にそろえる。

    1 件の形: {id, face, class, floors?, types?, names?, grid?: {x?: [から, まで], y?: [から, まで]}, note?}
    指定しなかった条件は「どれでも」。指定した条件はすべて満たす部材に当てはまる。
    """
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise FaceClassError("決まりは一覧で指定してください")
    if len(raw) > MAX_RULES:
        raise FaceClassError(f"決まりは {MAX_RULES} 件までにしてください")
    known_floors = None if floor_ids is None else {str(item) for item in floor_ids}
    out, ids = [], set()
    for number, entry in enumerate(raw, 1):
        if not isinstance(entry, dict) or set(entry) - {"id", "face", "class", "floors", "types", "names", "grid", "note"}:
            raise FaceClassError("決まりの形が正しくありません")
        rule_id = entry.get("id")
        if not isinstance(rule_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", rule_id) or rule_id in ids:
            raise FaceClassError("決まりの番号が無いか、重なっています")
        ids.add(rule_id)
        if entry.get("face") not in FACES:
            raise FaceClassError("決まりの面は「側面」か「底面」を選んでください")
        if entry.get("class") not in catalog:
            raise FaceClassError("決まりの区分が、この案件の型枠の区分の一覧にありません")
        rule = {"id": rule_id, "face": entry["face"], "class": entry["class"]}
        floors = entry.get("floors")
        if floors is not None:
            if (not isinstance(floors, list) or not floors or len(floors) > 200
                    or not all(isinstance(item, str) and item for item in floors)):
                raise FaceClassError("決まりの階は、1 つ以上の階で指定してください")
            if known_floors is not None and not set(floors) <= known_floors:
                raise FaceClassError(f"決まり {number} の階に、この案件に無い階があります（階が削除されています。階を選び直してください）")
            rule["floors"] = list(dict.fromkeys(floors))
        types = entry.get("types")
        if types is not None:
            if (not isinstance(types, list) or not types or len(types) > 40
                    or not all(isinstance(item, str) and MEMBER_TYPE_PATTERN.fullmatch(item) for item in types)):
                raise FaceClassError("決まりの部材の種類は、1 つ以上の種類で指定してください")
            rule["types"] = list(dict.fromkeys(types))
        names = entry.get("names")
        if names is not None:
            if (not isinstance(names, list) or not names or len(names) > MAX_RULE_NAMES
                    or not all(isinstance(item, str) and item.strip() and len(item.strip()) <= 50 for item in names)):
                raise FaceClassError(f"決まりの符号は、1〜{MAX_RULE_NAMES} 個の符号で指定してください")
            rule["names"] = list(dict.fromkeys(item.strip() for item in names))
        grid = entry.get("grid")
        if grid is not None:
            if not isinstance(grid, dict) or set(grid) - {"x", "y"}:
                raise FaceClassError("決まりの通り芯の範囲の形が正しくありません")
            pairs = {axis: _grid_pair(grid.get(axis), f"{axis.upper()} 方向") for axis in ("x", "y")}
            pairs = {axis: pair for axis, pair in pairs.items() if pair is not None}
            if not pairs:
                raise FaceClassError("決まりの通り芯の範囲は、X 方向か Y 方向の少なくとも一方を指定してください")
            rule["grid"] = pairs
        note = entry.get("note")
        if note is not None:
            if not isinstance(note, str) or len(note) > 200:
                raise FaceClassError("決まりのメモは 200 文字までにしてください")
            if note.strip():
                rule["note"] = note.strip()
        out.append(rule)
    return out


def saved_rules(settings: Mapping | None, catalog: Mapping[str, dict]) -> list[dict]:
    """保存済みの決まり。読み出しは止めない（形の崩れた行・一覧に無い区分の行は飛ばす）"""
    raw = (settings or {}).get(SETTING_RULES)
    out = []
    for entry in raw if isinstance(raw, list) else []:
        if isinstance(entry, dict) and entry.get("face") in FACES and entry.get("class") in catalog:
            out.append(entry)
    return out


def classes_in_use(settings: Mapping | None, member_classes: Sequence[str | None]) -> set[str]:
    """決まりと部材の指定が使っている区分のコード（一覧から消してよいかの判定に使う）"""
    used = {code for code in member_classes if code}
    raw = (settings or {}).get(SETTING_RULES)
    for entry in raw if isinstance(raw, list) else []:
        if isinstance(entry, dict) and isinstance(entry.get("class"), str):
            used.add(entry["class"])
    return used


def _finite(value) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def rule_matches(rule: Mapping, member: Any, grids_by_floor: Mapping[str, Mapping[str, Mapping[str, float]]]):
    """この決まりが部材に当てはまるか。True / False。通り芯の範囲を判定できない時は None。

    通り芯の範囲は、部材の中心（pos_x・pos_y）が、指定の 2 本の通り芯の間（両端を含む）にあるかで決める。
    通り芯は階ごとに持っているので、その部材の階の通り芯で見る。その階に指定の名前の通り芯が無い・
    部材の位置が無い時は、当てはまるとも当てはまらないとも決めない（None。呼び出し側は当てはめず、件数を出す）。
    """
    floors = rule.get("floors")
    if floors and str(_get(member, "floor_id")) not in floors:
        return False
    types = rule.get("types")
    if types and _get(member, "type") not in types:
        return False
    names = rule.get("names")
    if names and symbol_key(_get(member, "name")) not in {symbol_key(name) for name in names}:
        return False
    grid = rule.get("grid")
    if grid:
        floor_grids = grids_by_floor.get(str(_get(member, "floor_id"))) or {}
        for axis, key in (("x", "pos_x"), ("y", "pos_y")):
            pair = grid.get(axis)
            if not pair:
                continue
            lines = floor_grids.get(axis.upper()) or {}
            position = _finite(_get(member, key))
            if position is None or pair[0] not in lines or pair[1] not in lines:
                return None
            low, high = sorted((lines[pair[0]], lines[pair[1]]))
            if not (low - GRID_TOLERANCE_M <= position <= high + GRID_TOLERANCE_M):
                return False
    return True


class FaceClassResolver:
    """部材の面ごとの区分を決める（効く順は冒頭の注記）。判定できなかった決まりの数を覚える"""

    def __init__(self, settings: Mapping | None, grids_by_floor: Mapping | None = None):
        self.catalog = class_catalog(settings)
        self.rules = saved_rules(settings, self.catalog)
        self.grids_by_floor = grids_by_floor or {}
        self.undecided_members: set[str] = set()   # 通り芯の範囲を判定できなかった決まりがあった部材

    def _rule_class(self, member, face: str) -> str | None:
        for rule in self.rules:
            if rule.get("face") != face:
                continue
            matched = rule_matches(rule, member, self.grids_by_floor)
            if matched is None:
                self.undecided_members.add(str(_get(member, "id")))
                continue
            if matched:
                return rule["class"]
        return None

    def rule_effects(self, members: Iterable[Any]) -> dict[str, dict[str, int]]:
        """決まりごとの効き方。{決まりの番号: {decides: この決まりで区分が決まる部材の数, undecided: 判定できなかった部材の数}}

        resolve と同じ順で見る: 部材ごとの指定（これまでの「打放」を含む）がある面には、決まりは効かない。
        上の決まりが当たった部材は、下の決まりに数えない。通り芯の範囲を判定できなかった部材は、その決まりの
        undecided に数えて次の決まりへ進む（当てはめない）。画面が「この決まりは 1 件も当たっていない」を見せるため。
        """
        effects = {rule["id"]: {"decides": 0, "undecided": 0} for rule in self.rules if isinstance(rule.get("id"), str)}
        for member in members:
            legacy = _get(member, "formwork_type")
            legacy = getattr(legacy, "value", legacy) or DEFAULT_CLASS
            chosen = {"side": bool(_get(member, "side_class")) or legacy != DEFAULT_CLASS,
                      "bottom": bool(_get(member, "bottom_class"))}
            for face in FACES:
                if chosen[face]:
                    continue
                for rule in self.rules:
                    if rule.get("face") != face or rule.get("id") not in effects:
                        continue
                    matched = rule_matches(rule, member, self.grids_by_floor)
                    if matched is None:
                        effects[rule["id"]]["undecided"] += 1
                    elif matched:
                        effects[rule["id"]]["decides"] += 1
                        break
        return effects

    def resolve(self, member, formwork_type: str | None = None) -> dict:
        """{side, bottom, side_source, bottom_source}。source は member / rule / default（底面の既定は side）"""
        legacy = formwork_type if formwork_type is not None else _get(member, "formwork_type")
        legacy = getattr(legacy, "value", legacy) or DEFAULT_CLASS
        chosen_side = _get(member, "side_class")
        if chosen_side:
            side, side_source = chosen_side, "member"
        elif legacy != DEFAULT_CLASS:
            # これまでの「打放」は、人が部材ごとに選んだ指定（自動では入らない値）
            side, side_source = legacy, "member"
        else:
            ruled = self._rule_class(member, "side")
            side, side_source = (ruled, "rule") if ruled else (DEFAULT_CLASS, "default")
        chosen_bottom = _get(member, "bottom_class")
        if chosen_bottom:
            bottom, bottom_source = chosen_bottom, "member"
        else:
            ruled = self._rule_class(member, "bottom")
            bottom, bottom_source = (ruled, "rule") if ruled else (side, "side")
        return {"side": side, "bottom": bottom, "side_source": side_source, "bottom_source": bottom_source}


def split_adopted(adopted_area: float, bottom_net_area, factor: float = 1.0):
    """採用済みの面積を、側面の分と底面の分に分ける。(側面の分, 底面の分, 分けられたか)

    底面の分は、採用済みの面積と同じ順で作る: 保存済みの底受けの内訳（未丸め）を 0.01㎡ に丸める →
    承認の時の係数を掛ける → 0.01㎡ に丸める（採用済みの面積は、0.01㎡ に丸めて保存した値に、承認で係数を
    掛け、読む時にもう一度丸めた値）。丸める前に係数を掛けると、採用値がほぼ底面だけの床板（四周を梁に
    囲まれた床板）で 0.01㎡ 食い違い、「つじつまが合わない」として分けられなかった（2026-11-11 レビュー。
    例: 底受け 7.3441㎡・係数 1.1 → 採用値 8.07、先に掛けると 8.08）。
    側面の分は「採用済みの面積 − 底面の分」。和は必ず採用済みの面積になる。
    底面の面積が分からない・採用済みの面積より大きい（つじつまが合わない）時は分けない。
    """
    bottom = _finite(bottom_net_area)
    area = _finite(adopted_area)
    if area is None:
        return adopted_area, 0.0, False
    if bottom is None or bottom < 0:
        return area, 0.0, False
    part = jis_round(jis_round(bottom, 2) * factor, 2)
    if part > area + 0.005:
        return area, 0.0, False
    part = min(part, area)
    return jis_round(area - part, 2), part, True


# ============================================================
# 集計のための読み出し（内訳の行を組む所が使う。DB は読むだけ）
# ============================================================

class FaceContext:
    """内訳の行を組む間、部材の採用済みの面積を「区分ごとの分」へ分ける。分けられなかった部材を覚える"""

    def __init__(self, settings: Mapping | None, grids_by_floor: Mapping | None = None,
                 bottoms: Mapping | None = None, factor: float = 1.0):
        self.resolver = FaceClassResolver(settings, grids_by_floor)
        self.catalog = self.resolver.catalog
        self.bottoms = bottoms or {}     # (部材 ID, 根拠の種類) → 保存済みの底受けの内訳
        self.factor = factor             # 承認の時に保存値へ掛かった係数（未承認は 1）
        self.split_members: list[str] = []
        self.unsplit_members: list[str] = []
        # 拾う工区で按分した部材の (1 つ目の工区の側の割合, 1 つ目の側を拾うか, 按分の前の面積)
        #（板 T-K0・build_summary と read_face_parts が渡す）
        self.zone_parts: dict[str, tuple[float, bool, float]] = {}

    def class_name(self, code: str) -> str:
        return class_name(self.catalog, code)

    def total_kind(self, code: str) -> str:
        # 一覧に無い区分（消された区分）は在来の合計へ混ぜない
        return self.catalog[code]["total"] if code in self.catalog else SEPARATE

    def bottom_net_area(self, member_id: str, source: str):
        """採用した計算と同じ系統の、底受けの内訳の面積（係数を掛ける前）。分からなければ None"""
        if source == "locked":
            return None   # 人が固定した数量からは底面を推し量らない
        family = "formwork_b" if source == "geometry_b" else "formwork"
        raw = self.bottoms.get((member_id, family))
        if not isinstance(raw, Mapping):
            return None
        expected = "geometry_b" if family == "formwork_b" else "formula_a"
        net = _finite(raw.get("net_area_m2"))
        if raw.get("source") != expected or raw.get("status") not in ("complete", "excluded") or net is None or net < 0:
            return None
        return net

    def parts(self, member, formwork_type: str, adopted) -> list[dict]:
        """部材 1 つの採用済みの面積を、区分ごとの分に分ける。[{class, area, volume, face}]

        体積は面で分けない（最初の分に全部を入れる）。
        """
        area, volume, source = adopted
        member_id = str(_get(member, "id"))
        classes = self.resolver.resolve(member, formwork_type)
        side, bottom = classes["side"], classes["bottom"]
        if bottom == side:
            return [{"class": side, "area": area, "volume": volume, "face": "all"}]
        if member_id in self.zone_parts:
            # 按分した部材は、按分の前の面積で側面と底面に分け、底面を面積と同じ丸めで按分する（1 つ目の側を
            # 丸め、もう一方は残り＝両工区の区分の小計の和が、分けない時と 1 桁もずれない）。側面は残り
            from src.services.work_zones import selected_part
            share_first, take_first, full_area = self.zone_parts[member_id]
            _, full_bottom, known = split_adopted(full_area, self.bottom_net_area(member_id, source), self.factor)
            bottom_part = min(selected_part(full_bottom, 0.0, share_first, take_first)[0], area) if known else 0.0
            side_part = jis_round(area - bottom_part, 2)
        else:
            side_part, bottom_part, known = split_adopted(area, self.bottom_net_area(member_id, source), self.factor)
        if not known:
            self.unsplit_members.append(member_id)
            return [{"class": side, "area": area, "volume": volume, "face": "all"}]
        if bottom_part <= 0:
            return [{"class": side, "area": area, "volume": volume, "face": "all"}]
        self.split_members.append(member_id)
        if side_part <= 0:
            return [{"class": bottom, "area": bottom_part, "volume": volume, "face": "bottom"}]
        return [{"class": side, "area": side_part, "volume": volume, "face": "side"},
                {"class": bottom, "area": bottom_part, "volume": 0.0, "face": "bottom"}]

    def notes(self, floor_names: Mapping[str, str] | None = None) -> list[str]:
        """帳票の前提に印字する文（区分の一覧と決まり）。足した区分も決まりも無ければ空"""
        extra = [item for item in self.catalog.values() if not item["builtin"]]
        rules = self.resolver.rules
        if not extra and not rules:
            return []
        lines = []
        if extra:
            lines.append("型枠の区分（足したもの）: " + " ／ ".join(
                f"{item['name']}（{TOTAL_KIND_LABELS[item['total']]}）" for item in extra))
        for index, rule in enumerate(rules, 1):
            conditions = []
            if rule.get("floors"):
                conditions.append("階 " + "・".join((floor_names or {}).get(f, "（無い階）") for f in rule["floors"]))
            if rule.get("grid"):
                conditions.append("通り芯 " + " ".join(
                    f"{axis.upper()}:{pair[0]}〜{pair[1]}" for axis, pair in sorted(rule["grid"].items())))
            if rule.get("types"):
                conditions.append("種類 " + "・".join(rule["types"]))
            if rule.get("names"):
                names = rule["names"]
                conditions.append("符号 " + "・".join(names[:8]) + (f" ほか {len(names) - 8}" if len(names) > 8 else ""))
            lines.append(f"区分の決まり {index}: {'、'.join(conditions) or 'すべての部材'} の{FACE_LABELS[rule['face']]}"
                         f" → {self.class_name(rule['class'])}")
        if self.unsplit_members:
            lines.append(f"底面の面積が分からず、底面の区分へ分けていない部材: {len(self.unsplit_members)} 件"
                         "（側面の区分に入れています）")
        if self.resolver.undecided_members:
            lines.append(f"通り芯の範囲を判定できず、決まりを当てていない部材: {len(self.resolver.undecided_members)} 件"
                         "（その階に指定の通り芯が無い・位置が無い）")
        return lines


async def load_context(db, project_id) -> FaceContext:
    """案件の設定・通り芯・保存済みの底受けの内訳を読んで、集計のための入れ物を作る（読むだけ）"""
    from sqlalchemy import text

    row = (await db.execute(text("SELECT settings FROM projects WHERE id = :pid"), {"pid": project_id})).fetchone()
    settings = (row.settings if row is not None else None) or {}
    catalog = class_catalog(settings)
    # 通り芯は、通り芯の範囲を使う決まりがある時だけ読む
    needs_grids = any(rule.get("grid") for rule in saved_rules(settings, catalog))
    grids_by_floor = await load_grids(db, project_id) if needs_grids else {}
    bottoms = {}
    # 底面の分を分ける必要があるのは、足した区分・決まり・部材の指定のどれかがある案件だけ。
    # それ以外（今までの案件）では読まない（集計のたびに根拠の表を読む負担を足さない）
    needs_bottoms = bool(saved_rules(settings, catalog)) or (await db.execute(text("""
        SELECT EXISTS (SELECT 1 FROM members m JOIN floors f ON f.id = m.floor_id
                       WHERE f.project_id = :pid AND COALESCE(m.is_deleted, false) = false
                         AND m.bottom_class IS NOT NULL)
    """), {"pid": project_id})).scalar()
    if needs_bottoms:
        for reason in (await db.execute(text("""
            SELECT DISTINCT ON (member_id, calculation_type)
                   member_id::text AS member_id, calculation_type,
                   input_values -> 'bottom_formwork' AS bottom_formwork
            FROM calculation_reasons
            WHERE project_id = :pid AND member_id IS NOT NULL
              AND calculation_type IN ('formwork', 'formwork_b')
            ORDER BY member_id, calculation_type, created_at DESC, id DESC
        """), {"pid": project_id})).fetchall():
            bottoms[(reason.member_id, reason.calculation_type)] = reason.bottom_formwork
    factor = 1.0
    if settings.get("status") == "approved":
        factor = _finite(settings.get("safety_factor")) or 1.0
    return FaceContext(settings, grids_by_floor, bottoms, factor)
