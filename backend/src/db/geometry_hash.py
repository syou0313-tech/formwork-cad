"""Geometry cache hashのPython/SQL共通定義。

versionは導出geometryのalgorithm契約を表す。入力値が同じでも導出規則を変えた時は
ここだけを更新すれば、保存済みhashが全てcache missになり通常再計算へ流れる。
"""

import hashlib
from decimal import ROUND_HALF_UP, Decimal

# v13（2026-11-11）: 立体の座標を 0.5mm 格子の 10 進値へ揃える・壁と床板（手摺壁・土間）も
# 同じ種類どうしの重なりを先の部材に寄せる・高さの違う階の部材とも重なり・接続を判定する。
# v14（2026-11-11）: 区分の順序を案件の設定で決める。基礎梁と柱は既定で柱を通す（基礎梁は柱の面から
# 面まで・同じ幅の基礎梁と柱の接続は柱で面積によらず引く）。壁式構造を選ぶと 基礎→壁→小梁→床板 の順で、
# 壁と床板の接続部を面積によらず引く。既定が変わったので保存済みの hash をすべて外す。
# v15（2026-11-12・計画の追記 7）: 接続を見る押し出しを 1mm から 0.25mm（座標の格子 0.5mm の半分）にし、0.5mm の
# 重なりも接続として拾う。梁と床板の接続を床の外形の帯で測る時は、床板を切る先の部材が梁の面のすぐ外を占める所を
# 帯から除く。導出の規則が変わったので保存済みの hash をすべて外す（公開中の案件の数量の変化の見込みは 0）。
# v16（2026-11-13・計画の追記 10）: 面の外側 2mm 以下のすき間で向き合う相手も接している（AI が読んだ位置の誤差。
# calculation_constants.CONTACT_GAP_M）。岐阜薬科大学で梁の端 28 部材の型枠が 7.12㎡ 多かった。接続の決まりは変えない。
# 導出の規則が変わったので保存済みの hash をすべて外す。
# v17（2026-11-14・反省の台帳 14）: 床板の底面に、下の大梁・小梁・基礎梁・基礎の天端が重ならずに接する所（2mm 以下の
# すき間）も「梁と床板」の接続として面積によらず引く（通則(2)2)・仕様 2.3）。今までは 1 か所 1.0㎡ 以下を引かず、
# 岐阜薬科大学の 1 階の床（増打ち・小梁天端 = スラブ下端）で 95 部材が 111.62㎡ 多かった。保存済みの hash をすべて外す。
# v18（2026-11-14・反省の台帳 17・翔さんの承認 11-14 10:4x）: 差し込み（T の取り合い）を基準の内法で数える。先の部材が
# 後の部材の元の外形の中で終わる所は、先の部材の相手の中の面を数えず、後の部材の切り欠きは取り合いが 1.0㎡ 以下なら
# 面に戻す。あわせて、梁と床板の接続を床板の面で測る通常の道でも、床板を切る先の部材が梁の面のすぐ外を占める範囲を
# 除く（外形の帯の道と同じ）。保存済みの hash をすべて外す。
# v19（2026-11-14・反省の台帳 19・翔さんの承認 11-14 16:5x）: 最下階の柱を基礎梁上面から、その下を基礎柱（独立基礎の
# 上面、無ければ柱に接する基礎梁の一番低い下端）まで立てる（基準 第4編第1章第2節(2)）。柱の下端は計算のたびに部材の
# 置かれ方から決め（services/lowest_column.py）、根拠の行 lowest_column に残して立体を作る式が読む。柱の立体がまわりの
# 部材で変わるので、保存済みの hash をすべて外す（入力が変わった案件は要再計算の印で全部を計算し直す）。
# v20（2026-11-21・優先表 C1 (3)・反省の台帳 32）: 梁の側面に先の部材が開けた穴（内側の輪）があっても、穴がすべて先の
# 部材の外接の箱で説明できれば、その面に載る床板の接続（通則(2)2)「梁と床板」）を判定不能にせず面積によらず引く。今までは
# 穴のある面を一律に信用せず、岐阜薬科大学の 1 階の小梁 b70 で 6 か所 2.52㎡ が引かれずに残っていた。保存済みの hash をすべて外す。
# v21（2026-11-21・岐阜の読み直しの手計算との不一致 3 部材）: 接続の範囲から「ほかの部材の物の所」を除いてから判定・控除する。
# (1) 差し込む側の面の相手の外形の中の所（v18 で数えない所）を、同じ面のほかの相手との 1.0㎡ の判定の面積から除く（取り付く
# 側は相手の面までの内法。小梁の底と耐圧盤の接続 1.019㎡ → 0.966㎡ で引かない）。(2) 同一幅の柱と梁の接続（面積によらず引く）
# から、梁を先に切った部材（同じ種類の位置の順を含む）が柱の面に接する所を除く（手計算の読み 2）。保存済みの hash をすべて外す。
# v22（2026-11-23・岐阜 4 階 壁 XA9 YA3-YA2 の手計算との不一致 +0.52㎡）: 差し込みの切り欠き（v18。1.0㎡ 以下なら面に
# 戻す）を、差し込む壁・差し込まれる壁の開口の空き（下限を超える開口）を除いた範囲で測る。開口の高さでは差し込む壁は
# 面を切っていないので、戻す面積・1.0㎡ の判定に入れない。保存済みの hash をすべて外す。
# v23: 先の壁が後の部材を切る範囲から矩形開口の空きを除く。旧数量・旧形状の再利用を避ける。
GEOMETRY_ALGORITHM_VERSION = "geometry-v23-wall-opening-priority-cuts"
GEOMETRY_HASH_DEFAULT_MEMBER_TYPE = "OTH"
# 標準SHA-256はhex文字だけ。非hex 1文字を予約すれば、String(64)のschemaを変えずに
# 「parameter由来ではなく明示geometryをhashした」provenanceを衝突なく保持できる。
EXPLICIT_GEOMETRY_HASH_PREFIX = "x"
_MILLIMETRE = Decimal("0.001")
_HALF_MILLIMETRE = Decimal("0.0005")
_ZERO = Decimal("0")
_DEFAULT_HEIGHT = Decimal("3.0")
GEOMETRY_HASH_FIELD_QUANTA = (
    ("width", _MILLIMETRE),
    ("height", _MILLIMETRE),
    ("depth", _MILLIMETRE),
    ("pos_x", _HALF_MILLIMETRE),
    ("pos_y", _HALF_MILLIMETRE),
    ("pos_z", _HALF_MILLIMETRE),
    ("floor_elevation", _MILLIMETRE),
)
GEOMETRY_HASH_FIELD_DEFAULTS = {
    "width": _ZERO,
    "height": _DEFAULT_HEIGHT,
    "depth": _ZERO,
    "pos_x": _ZERO,
    "pos_y": _ZERO,
    "pos_z": _ZERO,
    "floor_elevation": _ZERO,
}
GEOMETRY_HASH_NUMERIC_FIELDS = tuple(
    field for field, _quantum in GEOMETRY_HASH_FIELD_QUANTA
)


def _canonical_numeric(
    value: float | Decimal | None,
    quantum: Decimal,
    default: Decimal,
) -> str:
    """指定gridへ丸め、PostgreSQL側と同じ固定小数文字列にする。"""
    raw = default if value is None else Decimal(str(value))
    units = (raw / quantum).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    number = units * quantum
    # Decimalは負のゼロを保持するため、SQLと同じ符号なしゼロへ正規化する。
    if number == 0:
        number = Decimal(0)
    decimal_places = max(0, -quantum.as_tuple().exponent)
    return format(number, f".{decimal_places}f")


def geometry_hash_canonical(
    *,
    width: float | Decimal | None,
    height: float | Decimal | None,
    depth: float | Decimal | None,
    pos_x: float | Decimal | None,
    pos_y: float | Decimal | None,
    pos_z: float | Decimal | None,
    floor_elevation: float | Decimal | None,
    member_type: str | None,
) -> str:
    """SQLと同じ順序・精度でcache hashの入力文字列を作る。"""
    values = {
        "width": width,
        "height": height,
        "depth": depth,
        "pos_x": pos_x,
        "pos_y": pos_y,
        "pos_z": pos_z,
        "floor_elevation": floor_elevation,
    }
    parts = [GEOMETRY_ALGORITHM_VERSION]
    parts.extend(
        _canonical_numeric(
            values[field], quantum, GEOMETRY_HASH_FIELD_DEFAULTS[field],
        )
        for field, quantum in GEOMETRY_HASH_FIELD_QUANTA
    )
    parts.append(member_type or GEOMETRY_HASH_DEFAULT_MEMBER_TYPE)
    return ":".join(parts)


def compute_geometry_hash(
    *,
    width: float | Decimal | None,
    height: float | Decimal | None,
    depth: float | Decimal | None,
    pos_x: float | Decimal | None,
    pos_y: float | Decimal | None,
    pos_z: float | Decimal | None,
    floor_elevation: float | Decimal | None,
    member_type: str | None,
) -> str:
    """Python側の監査・診断用hashを計算する。"""
    canonical = geometry_hash_canonical(
        width=width,
        height=height,
        depth=depth,
        pos_x=pos_x,
        pos_y=pos_y,
        pos_z=pos_z,
        floor_elevation=floor_elevation,
        member_type=member_type,
    )
    return hashlib.sha256(canonical.encode()).hexdigest()


def geometry_hash_sql_expression(
    member_alias: str = "m",
    floor_alias: str = "f",
) -> str:
    """``geometry_hash_canonical`` と同じ材料を作るPostgreSQL式を返す。"""
    def column_for(field: str) -> str:
        if field == "floor_elevation":
            return f"{floor_alias}.elevation"
        return f"{member_alias}.{field}"

    def numeric_expression(field: str, quantum: Decimal) -> str:
        column = column_for(field)
        default_sql = format(GEOMETRY_HASH_FIELD_DEFAULTS[field], "f")
        if quantum == _MILLIMETRE:
            return (
                f"ROUND(COALESCE({column}, {default_sql})::numeric, 3)::text"
            )
        quantum_sql = format(quantum, "f")
        return (
            f"(ROUND(COALESCE({column}, {default_sql})::numeric "
            f"/ {quantum_sql}, 0) "
            f"* {quantum_sql})::text"
        )

    numeric_expressions = tuple(
        numeric_expression(field, quantum)
        for field, quantum in GEOMETRY_HASH_FIELD_QUANTA
    )
    version = GEOMETRY_ALGORITHM_VERSION.replace("'", "''")
    default_member_type = GEOMETRY_HASH_DEFAULT_MEMBER_TYPE.replace("'", "''")
    canonical_parts = (f"'{version}'", *numeric_expressions,
                       f"COALESCE(NULLIF({member_alias}.type, ''), "
                       f"'{default_member_type}')")
    canonical_sql = " || ':' || ".join(canonical_parts)
    return f"encode(sha256(({canonical_sql})::bytea), 'hex')"


def explicit_geometry_hash_sql_expression(
    member_alias: str = "m",
    floor_alias: str = "f",
) -> str:
    """明示geometry用の64文字hash式を返す。

    parameter hashとEWKBの両方を材料にし、先頭を非hex markerへ置換する。呼び出し側は
    標準hashが誤付与された不整合矩形を自動昇格させず、形状から安全に判別できる
    非矩形だけをこのnamespaceへ進める。
    """
    parameter_hash = geometry_hash_sql_expression(member_alias, floor_alias)
    prefix = EXPLICIT_GEOMETRY_HASH_PREFIX.replace("'", "''")
    digest = (
        "encode(sha256(("
        f"{parameter_hash} || ':' || "
        f"encode(ST_AsEWKB({member_alias}.geometry), 'hex')"
        ")::bytea), 'hex')"
    )
    return f"'{prefix}' || SUBSTRING({digest} FROM 2 FOR 63)"
