"""1 階の床の区画を、製品のコードを使わずに数える（答えの棚の照合・2026-11-13・1 階の床の段）。

製品は梁の芯の線で平面を区切って区画を作る（slab_bays.find_bays）。この道具は別の書き方にする:
梁（基礎梁・その階の大梁・小梁）・壁・柱の平面の外形を、細かい升目（既定 0.1m）に塗り、升目の外周から
「梁の無い升目」をたどって外を塗る。外へつながらない升目のかたまりを、閉じた区画（床があるはずの所）とする。
区画の面積は、梁・柱・壁の外形の内側（梁の面から面）の広さで、床の下の型枠の広さに近い。
今ある床板の外形の升目は、区画から引いて別に数える（二重に作らない確かめ）。

使い方（単独）: python3 floor_bays_check.py <部材の JSON> [階の名前] [升目 m]
  部材の JSON = {"floors": [{"id", "name", "elevation"}], "members": [{"id", "floor_id", "type", "width", "depth",
  "height", "pos_x", "pos_y", "pos_z"}]}（値は数か文字。"\\N" は無い値）
棚（shelf.py）からは floor_bays(rows, floors, floor_name) を呼ぶ。
"""
from __future__ import annotations

from collections import deque
import json
import math
import sys

STEP_M = 0.05             # 升目の大きさ（m）。外形の中に中心が入る升目を塗る（0.1 と 0.05 で 0.3% 以内）
FOUNDATION_DEPTH_M = 1.0  # その階の床からこの深さまでに天端がある基礎梁を、床を受ける線に入れる（描き方の知識 13）
OBSTACLE_TYPES = ("GIR", "BEM", "WAL", "COL")


def _num(value):
    if value in (None, "\\N", ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def floor_bays(members: list[dict], floors: list[dict], floor_name: str, step: float = STEP_M) -> dict:
    """閉じた区画の一覧（面積の大きい順）と合計。区画 = {"area", "bbox": [x0, y0, x1, y1], "slab_area"}"""
    by_id = {str(f["id"]): f for f in floors}
    target = next((f for f in floors if str(f.get("name")) == floor_name), None)
    if target is None:
        return {"error": f"階 {floor_name} が無い"}
    level = _num(target.get("elevation")) or 0.0
    boxes, slabs = [], []
    for m in members:
        w, d, h = _num(m.get("width")), _num(m.get("depth")), _num(m.get("height"))
        x, y, z = _num(m.get("pos_x")), _num(m.get("pos_y")), _num(m.get("pos_z"))
        floor = by_id.get(str(m.get("floor_id")))
        if not (w and d and h) or x is None or y is None or floor is None:
            continue
        top = (_num(floor.get("elevation")) or 0.0) + (z or 0.0) + h / 2
        rect = (x - w / 2, y - d / 2, x + w / 2, y + d / 2)
        same = str(floor.get("id")) == str(target.get("id"))
        if m.get("type") == "FGB" and level - FOUNDATION_DEPTH_M - 0.05 <= top <= level + 0.05:
            boxes.append(rect)
        elif same and m.get("type") in OBSTACLE_TYPES:
            boxes.append(rect)
        elif same and m.get("type") == "SLB":
            slabs.append(rect)
    if not boxes:
        return {"error": "床を受ける線（基礎梁・梁・壁・柱）が無い", "regions": [], "total": 0.0}
    x0 = min(b[0] for b in boxes) - 1.0
    y0 = min(b[1] for b in boxes) - 1.0
    x1 = max(b[2] for b in boxes) + 1.0
    y1 = max(b[3] for b in boxes) + 1.0
    cols, rows = int((x1 - x0) / step) + 1, int((y1 - y0) / step) + 1
    grid = bytearray(cols * rows)       # 0 空き・1 梁など・2 外・3 区画の中の床板・4 外の床板

    def span(lo, hi, origin):
        """外形の中に升目の中心が入る升目の番号の範囲（外形の面積を偏りなく数える）"""
        return math.ceil((lo - origin) / step - 0.5), math.floor((hi - origin) / step - 0.5)

    def paint(rect, value):
        a, b = span(rect[0], rect[2], x0)
        c, e = span(rect[1], rect[3], y0)
        for j in range(max(c, 0), min(e, rows - 1) + 1):
            base = j * cols
            for i in range(max(a, 0), min(b, cols - 1) + 1):
                if grid[base + i] == 0:
                    grid[base + i] = value

    for rect in boxes:
        paint(rect, 1)
    queue = deque()
    for i in range(cols):
        for j in (0, rows - 1):
            if grid[j * cols + i] == 0:
                grid[j * cols + i] = 2
                queue.append(j * cols + i)
    for j in range(rows):
        for i in (0, cols - 1):
            if grid[j * cols + i] == 0:
                grid[j * cols + i] = 2
                queue.append(j * cols + i)

    def neighbours(k):
        i, j = k % cols, k // cols
        if i > 0:
            yield k - 1
        if i < cols - 1:
            yield k + 1
        if j > 0:
            yield k - cols
        if j < rows - 1:
            yield k + cols

    while queue:
        k = queue.popleft()
        for n in neighbours(k):
            if grid[n] == 0:
                grid[n] = 2
                queue.append(n)
    cell = step * step
    # 今ある床板の外形: 区画の中の升目は床板の印（3）にし、外（2）の升目は「区画の外の床板」として数える
    outside_slab = 0
    for rect in slabs:
        a, b = span(rect[0], rect[2], x0)
        c, e = span(rect[1], rect[3], y0)
        for j in range(max(c, 0), min(e, rows - 1) + 1):
            base = j * cols
            for i in range(max(a, 0), min(b, cols - 1) + 1):
                if grid[base + i] == 0:
                    grid[base + i] = 3
                elif grid[base + i] == 2:
                    grid[base + i] = 4
                    outside_slab += 1
    seen = bytearray(cols * rows)
    regions = []
    for k in range(cols * rows):
        if grid[k] not in (0, 3) or seen[k]:
            continue
        queue = deque([k])
        seen[k] = 1
        free = slab = 0
        bx0, by0, bx1, by1 = cols, rows, 0, 0
        while queue:
            c = queue.popleft()
            if grid[c] == 3:
                slab += 1
            else:
                free += 1
            i, j = c % cols, c // cols
            bx0, by0, bx1, by1 = min(bx0, i), min(by0, j), max(bx1, i), max(by1, j)
            for n in neighbours(c):
                if grid[n] in (0, 3) and not seen[n]:
                    seen[n] = 1
                    queue.append(n)
        regions.append({"area": round(free * cell, 2), "slab_area": round(slab * cell, 2),
                        "bbox": [round(x0 + bx0 * step, 2), round(y0 + by0 * step, 2),
                                 round(x0 + (bx1 + 1) * step, 2), round(y0 + (by1 + 1) * step, 2)]})
    # 区画の外にある床板（建物の外の床板）は区画に入らない。広さだけ残す
    outside_slab *= cell
    regions.sort(key=lambda r: -r["area"])
    return {"floor": floor_name, "step_m": step, "lines": len(boxes), "slabs": len(slabs),
            "regions": regions, "total": round(sum(r["area"] for r in regions), 2),
            "slab_inside": round(sum(r["slab_area"] for r in regions), 2), "slab_outside": round(outside_slab, 2)}


if __name__ == "__main__":
    data = json.load(open(sys.argv[1], encoding="utf-8"))
    result = floor_bays(data["members"], data["floors"], sys.argv[2] if len(sys.argv) > 2 else "1F",
                        float(sys.argv[3]) if len(sys.argv) > 3 else STEP_M)
    print(json.dumps({k: v for k, v in result.items() if k != "regions"}, ensure_ascii=False))
    print(json.dumps(result.get("regions", [])[:10], ensure_ascii=False))
