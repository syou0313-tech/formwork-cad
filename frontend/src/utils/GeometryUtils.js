
/**
 * Geometry Utilities for Estimation Logic
 * Pure logic, no Fabric.js dependency.
 */

export const GeometryUtils = {
    /**
     * Get bounding box of an object {left, top, width, height, scaleX, scaleY}
     */
    getRect(o) {
        return {
            left: o.left,
            top: o.top,
            right: o.left + (o.width * (o.scaleX || 1)),
            bottom: o.top + (o.height * (o.scaleY || 1)),
            width: o.width * (o.scaleX || 1),
            height: o.height * (o.scaleY || 1)
        };
    },

    /**
     * Calculate intersection area of two rects (r1, r2)
     */
    getOverlapArea(r1, r2) {
        const x_overlap = Math.max(0, Math.min(r1.right, r2.right) - Math.max(r1.left, r2.left));
        const y_overlap = Math.max(0, Math.min(r1.bottom, r2.bottom) - Math.max(r1.top, r2.top));
        return x_overlap * y_overlap;
    },

    /**
     * Calculate length of line segment inside a rectangle.
     * Use Liang-Barsky for robust clipping.
     * @param {Object} line {x1, y1, x2, y2}
     * @param {Object} rect {left, top, right, bottom}
     */
    getLineRectOverlapLength(line, rect) {
        let t0 = 0;
        let t1 = 1;
        const dx = line.x2 - line.x1;
        const dy = line.y2 - line.y1;

        const p = [-dx, dx, -dy, dy];
        const q = [
            line.x1 - rect.left,
            rect.right - line.x1,
            line.y1 - rect.top,
            rect.bottom - line.y1
        ];

        for (let i = 0; i < 4; i++) {
            if (p[i] === 0) {
                if (q[i] < 0) return 0; // Parallel and outside
            } else {
                const t = q[i] / p[i];
                if (p[i] < 0) {
                    if (t > t1) return 0;
                    if (t > t0) t0 = t;
                } else {
                    if (t < t0) return 0;
                    if (t < t1) t1 = t;
                }
            }
        }

        if (t0 <= t1) {
            const clippedLen = Math.sqrt(Math.pow(dx * (t1 - t0), 2) + Math.pow(dy * (t1 - t0), 2));
            return clippedLen;
        }

        return 0;
    }
};
