import { describe, expect, it } from 'vitest';
import { Circle, Point, Polygon, Rect, util } from 'fabric';
import './useFabricCanvas';
import { coordinateService } from '@/services/CoordinateService';

describe('Fabric 7での既存CAD座標の互換性', () => {
    it('矩形部材と開口の左上座標から中心を復元できる', () => {
        const center = coordinateService.worldToScreen({ x: 2, y: 3, z: 0 });
        const rect = new Rect({ left: center.x - 15, top: center.y - 25,
            width: 30, height: 50, strokeWidth: 0 });
        expect(rect.getCenterPoint()).toEqual(new Point(center.x, center.y));
        expect(coordinateService.screenToWorld(rect.getCenterPoint())).toMatchObject({ x: 2, y: 3 });
        const opening = new Circle({ left: center.x - 10, top: center.y - 10,
            radius: 10, strokeWidth: 0 });
        expect(opening.getCenterPoint()).toEqual(new Point(center.x, center.y));
    });

    it('ポリゴンを動かしたとき全頂点を同じワールド距離だけ移動できる', () => {
        const points = [{ x: 0, y: 0 }, { x: 1, y: 0 }, { x: 1, y: 2 }, { x: 0, y: 2 }];
        const polygon = new Polygon(points.map(p => coordinateService.worldToScreen({ ...p, z: 0 })),
            { strokeWidth: 0 });
        polygon.set({ left: polygon.left + 100, top: polygon.top - 50 });
        const matrix = polygon.calcTransformMatrix();
        const restored = polygon.points.map(p => coordinateService.screenToWorld(
            util.transformPoint(new Point(p.x - polygon.pathOffset.x, p.y - polygon.pathOffset.y), matrix)));
        restored.forEach((p, i) => {
            expect(p.x).toBeCloseTo(points[i].x + 2);
            expect(p.y).toBeCloseTo(points[i].y + 1);
        });
    });

    it('編集用の明示的な中心原点は維持する', () => {
        const handle = new Circle({ left: 100, top: 200, radius: 4,
            originX: 'center', originY: 'center' });
        expect(handle.getCenterPoint()).toEqual(new Point(100, 200));
    });
});
