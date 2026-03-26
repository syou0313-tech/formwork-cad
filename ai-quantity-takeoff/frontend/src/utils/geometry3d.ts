import { Object3D, Column3D, Beam3D } from '@/types/3d';

/**
 * 3D幾何学計算ユーティリティ
 * 積算ルールの適用（コンクリートの勝ち負け調整）を行う
 */

/**
 * Liang-Barsky algorithm for line clipping against a rectangle.
 * Returns the intersection parameters t [0..1] for entry and exit points.
 * If the line segment (x1,z1)-(x2,z2) is entirely outside or parallel and outside, returns null.
 * If the line segment is entirely inside, returns [0, 1].
 */
function clipLineRect(
    x1: number, z1: number, x2: number, z2: number,
    xMin: number, zMin: number, xMax: number, zMax: number
): [number, number] | null {
    let t0 = 0.0;
    let t1 = 1.0;
    const dx = x2 - x1;
    const dz = z2 - z1;

    const p = [-dx, dx, -dz, dz];
    const q = [x1 - xMin, xMax - x1, z1 - zMin, zMax - z1];

    for (let i = 0; i < 4; i++) {
        if (Math.abs(p[i]) < 1e-9) { // Line is parallel to this boundary
            if (q[i] < 0) return null; // And outside
        } else {
            const t = q[i] / p[i];
            if (p[i] < 0) { // Outside to inside
                if (t > t1) return null;
                if (t > t0) t0 = t;
            } else { // Inside to outside
                if (t < t0) return null;
                if (t < t1) t1 = t;
            }
        }
    }

    if (t0 > t1) return null; // Clipped segment is invalid
    return [t0, t1];
}

/**
 * 2D点(x, z)が矩形内にあるか判定
 */
function isPointInRect(x: number, z: number, rect: { x: number, z: number, w: number, d: number }): boolean {
    const xMin = rect.x - rect.w / 2;
    const xMax = rect.x + rect.w / 2;
    const zMin = rect.z - rect.d / 2;
    const zMax = rect.z + rect.d / 2;
    return x >= xMin && x <= xMax && z >= zMin && z <= zMax;
}


export function applyConcretePriority(objects: Object3D[]): Object3D[] {
    const columns = objects.filter(o => o.type === 'column') as Column3D[];
    const beams = objects.filter(o => o.type === 'beam') as Beam3D[];
    const others = objects.filter(o => o.type !== 'column' && o.type !== 'beam');

    const adjustedBeams = beams.map(beam => {
        const newBeam = { ...beam };
        let currentStartX = beam.start[0];
        let currentStartZ = beam.start[2];
        let currentEndX = beam.end[0];
        let currentEndZ = beam.end[2];

        // 各柱に対して判定
        columns.forEach(col => {
            // 高さの重複チェック
            const colY1 = col.position[1];
            const colY2 = col.position[1] + col.height;
            const beamY1 = beam.position[1];
            const beamY2 = beam.position[1] + beam.height;

            if (colY1 < beamY2 && colY2 > beamY1) {
                // XZ平面での柱の境界
                const colRect = {
                    x: col.position[0],
                    z: col.position[2],
                    w: col.width,
                    d: col.depth
                };
                const xMin = colRect.x - colRect.w / 2;
                const xMax = colRect.x + colRect.w / 2;
                const zMin = colRect.z - colRect.d / 2;
                const zMax = colRect.z + colRect.d / 2;

                // Liang-Barsky Line Clipping
                const result = clipLineRect(
                    currentStartX, currentStartZ, currentEndX, currentEndZ,
                    xMin, zMin, xMax, zMax
                );

                if (result) {
                    const [t0, t1] = result;

                    const originalDx = currentEndX - currentStartX;
                    const originalDz = currentEndZ - currentStartZ;

                    // Check if start point is inside the current column
                    const isStartInCurrentCol = isPointInRect(currentStartX, currentStartZ, colRect);
                    // Check if end point is inside the current column
                    const isEndInCurrentCol = isPointInRect(currentEndX, currentEndZ, colRect);

                    // If the start point is inside the column, move it to the exit point (t1)
                    if (isStartInCurrentCol) {
                        currentStartX = currentStartX + t1 * originalDx;
                        currentStartZ = currentStartZ + t1 * originalDz;
                    }
                    // If the end point is inside the column, move it to the entry point (t0)
                    if (isEndInCurrentCol) {
                        currentEndX = currentStartX + t0 * originalDx; // Use the potentially updated start for calculation
                        currentEndZ = currentStartZ + t0 * originalDz;
                    }
                    // If both are outside but the beam passes through, it means t0 > 0 and t1 < 1.
                    // In this case, the beam is shortened from both ends to stop at the column faces.
                    // This is handled by the above logic if we consider the beam segment as (P0, P1).
                    // If P0 is outside and P1 is outside, but t0 > 0 and t1 < 1, it means the beam passes through.
                    // The rule "concrete wins" implies the beam should stop at the column face.
                    // So, the new start should be P0 + t1*D and new end should be P0 + t0*D.
                    // This is effectively what happens if we apply the logic:
                    // If t0 > 0 (beam enters column), the end point should be moved to the entry point.
                    // If t1 < 1 (beam exits column), the start point should be moved to the exit point.
                    // This is a bit tricky with iterative updates.
                    // Let's refine:
                    // If the beam segment (currentStartX, currentStartZ) to (currentEndX, currentEndZ)
                    // intersects the column, we want to remove the part inside the column.
                    // This means the new segment should be from (currentStartX, currentStartZ) to (P0 + t0*D)
                    // AND from (P0 + t1*D) to (currentEndX, currentEndZ).
                    // Since we only want one beam segment, we effectively shorten it.

                    // The "concrete wins" rule means the beam should not penetrate the column.
                    // So, if the beam *enters* the column, its end should be at the entry point.
                    // If the beam *exits* the column, its start should be at the exit point.

                    // Let's re-evaluate the shortening logic:
                    // If the beam segment (currentStartX, currentStartZ) to (currentEndX, currentEndZ)
                    // has an intersection with the column, we want to shorten it.
                    // The new start point should be the original start point if it's outside the column,
                    // or the exit point if it's inside.
                    // The new end point should be the original end point if it's outside the column,
                    // or the entry point if it's inside.

                    // This is the most robust way to apply "concrete wins":
                    // If the beam segment (currentStartX, currentStartZ) to (currentEndX, currentEndZ)
                    // intersects the column, we want to ensure that the final segment does not
                    // extend into the column.
                    // The new start point should be the original start point if it's outside the column,
                    // or the exit point (P0 + t1*D) if it's inside.
                    // The new end point should be the original end point if it's outside the column,
                    // or the entry point (P0 + t0*D) if it's inside.

                    // To avoid issues with `currentStartX` being updated and then used for `currentEndX`'s `t0` calculation,
                    // we should calculate the new positions based on the *original* segment for this column iteration.
                    const tempStartX = beam.start[0];
                    const tempStartZ = beam.start[2];
                    const tempEndX = beam.end[0];
                    const tempEndZ = beam.end[2];
                    const tempDx = tempEndX - tempStartX;
                    const tempDz = tempEndZ - tempStartZ;

                    const newStartCandidateX = tempStartX + t1 * tempDx;
                    const newStartCandidateZ = tempStartZ + t1 * tempDz;
                    const newEndCandidateX = tempStartX + t0 * tempDx;
                    const newEndCandidateZ = tempStartZ + t0 * tempDz;

                    // Only update if the point was originally inside the column
                    if (isPointInRect(beam.start[0], beam.start[2], colRect)) {
                        currentStartX = newStartCandidateX;
                        currentStartZ = newStartCandidateZ;
                    }
                    if (isPointInRect(beam.end[0], beam.end[2], colRect)) {
                        currentEndX = newEndCandidateX;
                        currentEndZ = newEndCandidateZ;
                    }
                    // If the beam passes through the column (both ends outside),
                    // we need to shorten it from both sides.
                    // This means the new start is P0 + t1*D and new end is P0 + t0*D.
                    // This is a more aggressive shortening.
                    // For "concrete wins", if the beam passes through, it should be cut.
                    // The segment (P0 + t0*D) to (P0 + t1*D) is inside the column.
                    // We want to remove this.
                    // So, the beam becomes two segments, or one shortened segment.
                    // If we want one shortened segment, we need to decide which end to cut.
                    // A common rule is to cut the part that is "more inside" or simply shorten from both ends.

                    // Let's stick to the simpler rule: if an endpoint is inside, move it to the boundary.
                    // If both are outside but it passes through, the beam is effectively cut.
                    // The current logic for `isStartInCurrentCol` and `isEndInCurrentCol` handles this.
                    // If t0 > 0 and t1 < 1, and neither end is inside, then the beam passes through.
                    // In this case, the beam should be shortened to (P0, P0 + t0*D) and (P0 + t1*D, P1).
                    // If we only want one beam, we need to decide which part to keep.
                    // A common interpretation is that the beam stops at the first column face it hits.
                    // This means the beam is shortened to (P0, P0 + t0*D) if t0 > 0.
                    // Or, if P1 is inside, it's shortened to (P0, P0 + t0*D).
                    // If P0 is inside, it's shortened to (P0 + t1*D, P1).

                    // Let's simplify: if the beam segment (currentStartX, currentStartZ) to (currentEndX, currentEndZ)
                    // intersects the column, the new segment should be from (currentStartX, currentStartZ) to (P0 + t0*D)
                    // OR from (P0 + t1*D) to (currentEndX, currentEndZ).
                    // This implies we are cutting the beam.
                    // For "concrete wins", the beam should not enter the column.
                    // So, if t0 > 0, the beam should end at P0 + t0*D.
                    // If t1 < 1, the beam should start at P0 + t1*D.

                    // This means we should update `currentEndX` if `t0 > 0` and `currentStartX` if `t1 < 1`.
                    // This is the most direct application of Liang-Barsky for shortening.
                    if (t0 > 0) { // Beam enters the column
                        currentEndX = tempStartX + t0 * tempDx;
                        currentEndZ = tempStartZ + t0 * tempDz;
                    }
                    if (t1 < 1) { // Beam exits the column
                        currentStartX = tempStartX + t1 * tempDx;
                        currentStartZ = tempStartZ + t1 * tempDz;
                    }
                }
            }
        });

        newBeam.start = [currentStartX, beam.start[1], currentStartZ];
        newBeam.end = [currentEndX, beam.end[1], currentEndZ];

        // 中心位置も更新（ThreeCanvasのBeamMeshが使用するかもしれないため）
        newBeam.position = [
            (newBeam.start[0] + newBeam.end[0]) / 2,
            beam.position[1], // Y position remains the same as beam.position is usually its bottom Y
            (newBeam.start[2] + newBeam.end[2]) / 2
        ];

        return newBeam;
    });

    return [...columns, ...adjustedBeams, ...others];
}

/**
 * ポリゴン（梁の形状）から中心軸（始点・終点）を算出する
 * 単純な「最遠点（対角線）」ではなく、「短辺の中点同士」を結ぶことで芯を捉える
 */
export function calculateBeamAxis(vertices: [number, number, number][]): { start: [number, number, number], end: [number, number, number] } | null {
    if (vertices.length < 4) return null; // 矩形でない場合は既存ロジックへフォールバック

    // 辺のリストを作成 { length, midPoint }
    const edges = [];
    for (let i = 0; i < vertices.length; i++) {
        const p1 = vertices[i];
        const p2 = vertices[(i + 1) % vertices.length];
        const dx = p1[0] - p2[0];
        const dz = p1[2] - p2[2];
        const length = Math.sqrt(dx * dx + dz * dz);
        const mid: [number, number, number] = [
            (p1[0] + p2[0]) / 2,
            p1[1], // Yは同じはず
            (p1[2] + p2[2]) / 2
        ];
        edges.push({ length, mid });
    }

    // 長さで昇順ソート（短い辺＝梁の「小口」＝端部）
    edges.sort((a, b) => a.length - b.length);

    // 最も短い2辺を取得（これが梁の両端である可能性が高い）
    const end1 = edges[0];
    const end2 = edges[1];

    // エラーチェック: もし短辺が極端に長い、あるいは形状がいびつな場合はnull
    // ここでは簡易的に、短い2辺の中点を採用する

    return {
        start: end1.mid,
        end: end2.mid
    };
}
