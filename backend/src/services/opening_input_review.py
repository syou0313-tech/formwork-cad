"""壁の開口配置を確認する。数量や入力は変更せず、未解決の配置を返す。"""
import math
from uuid import UUID

from geoalchemy2.shape import to_shape
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.db.models import Floor, Member

_TOL = 1e-9


def _overlaps(a, b) -> bool:
    """境界で接するだけなら重複しない。円は外接矩形ではなく円で判定。"""
    ac, bc = a.shape == "circle", b.shape == "circle"
    if not ac and not bc:
        return (min(a.offset_x + a.width, b.offset_x + b.width)
                - max(a.offset_x, b.offset_x) > _TOL
                and min(a.offset_z + a.height, b.offset_z + b.height)
                - max(a.offset_z, b.offset_z) > _TOL)
    if ac and bc:
        ar, br = a.diameter / 2, b.diameter / 2
        return math.hypot(a.offset_x + ar - b.offset_x - br,
                          a.offset_z + ar - b.offset_z - br) < ar + br - _TOL
    circle, rect = (a, b) if ac else (b, a)
    radius = circle.diameter / 2
    cx, cz = circle.offset_x + radius, circle.offset_z + radius
    nearest_x = min(max(cx, rect.offset_x), rect.offset_x + rect.width)
    nearest_z = min(max(cz, rect.offset_z), rect.offset_z + rect.height)
    return math.hypot(cx - nearest_x, cz - nearest_z) < radius - _TOL


def review_wall_openings(member, openings) -> dict[str, str]:
    """矩形壁の局所X（長辺）・Z（下端）入力契約を検査する。

    SLBは現行の面積×箇所数入力を維持する。WALの同位置の複数登録は
    積算Aの箇所数と幾何Bの和集合が異なるため、人が位置を確定する必要がある。
    """
    if member.type != "WAL":
        return {}
    warnings: dict[str, list[str]] = {}
    valid = []
    length, height = max(member.width or 0, member.depth or 0), member.height or 0
    geometry = getattr(member, "geometry", None)
    if geometry is not None:
        # DXFのwidth/depthは軸平行bboxの場合がある。開口生成と同じ局所長辺を使い、
        # 斜めの矩形壁で正当な開口を範囲外扱いにしない。
        rectangle = to_shape(geometry).minimum_rotated_rectangle
        if rectangle.geom_type == "Polygon" and not rectangle.is_empty:
            coordinates = list(rectangle.exterior.coords)
            length = max(math.hypot(b[0]-a[0], b[1]-a[1])
                         for a, b in zip(coordinates, coordinates[1:]))
    for opening in openings:
        key = str(opening.id)
        values = [opening.width, opening.height, opening.offset_x, opening.offset_z]
        if (any(v is None or not math.isfinite(v) for v in values)
                or opening.width <= 0 or opening.height <= 0
                or (opening.shape == "circle" and
                    (opening.diameter is None or not math.isfinite(opening.diameter)
                     or opening.diameter <= 0))):
            warnings[key] = ["開口の寸法・位置が不正です。有限の値と正の寸法を入力してください"]
            continue
        valid.append(opening)
        if (opening.offset_x < -_TOL or opening.offset_z < -_TOL
                or opening.offset_x + opening.width > length + _TOL
                or opening.offset_z + opening.height > height + _TOL):
            warnings.setdefault(key, []).append(
                "開口が壁の範囲を超えています。図面と照合し、寸法・位置を修正してください")
    for index, first in enumerate(valid):
        for second in valid[index + 1:]:
            if _overlaps(first, second):
                message = "他の開口と位置が重複しています。別の開口は個別に位置を修正し、重複登録なら削除してください"
                warnings.setdefault(str(first.id), []).append(message)
                warnings.setdefault(str(second.id), []).append(message)
    return {key: "。".join(dict.fromkeys(messages)) for key, messages in warnings.items()}


async def project_opening_placement_issues(db: AsyncSession, project_id: UUID) -> dict[str, str]:
    """呼出元で案件の組織アクセスを検証済み。案件・未削除部材だけを読む。"""
    members = (await db.execute(
        select(Member).join(Floor, Member.floor_id == Floor.id)
        .where(Floor.project_id == project_id, Member.type == "WAL",
               Member.is_deleted.is_not(True))
        .options(selectinload(Member.openings))
    )).scalars().all()
    issues = {}
    for member in members:
        issues.update(review_wall_openings(member, member.openings))
    return issues
