import { describe, expect, it } from 'vitest';
import { Circle, Rect, Text } from 'fabric';
import '@/hooks/useFabricCanvas';
import { CANVAS_BACKGROUND_COLOR, GRID_LINE_COLOR, GRID_MAJOR_LINE_COLOR, MEMBER_COLORS } from '@/components/canvas/constants';
import {
    applyScreenStyle, axisMarks, drawOrder, gridLines, gridStepMeters, interiorPoint, memberStyle, mixColors, placeLabels,
    type LabelItem, type PlanView,
} from './flatDrawing2D';

const view = (extra: Partial<PlanView> = {}): PlanView => ({
    zoom: 1, offsetX: 0, offsetY: 0, width: 800, height: 600, ratio: 1, ...extra,
});
const luminance = (hex: string) => {
    const [r, g, b] = [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
        .map(v => (v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a: string, b: string) => {
    const [x, y] = [luminance(a), luminance(b)].sort((p, q) => q - p);
    return (x + 0.05) / (y + 0.05);
};

describe('2D の方眼', () => {
    it('背景と見分けられ、太い目盛りは細い目盛りより濃い（前は 1.14 倍で背景に溶けていた）', () => {
        expect(contrast('#1a1a1f', CANVAS_BACKGROUND_COLOR)).toBeLessThan(1.2);
        expect(contrast(GRID_LINE_COLOR, CANVAS_BACKGROUND_COLOR)).toBeGreaterThan(1.25);
        expect(contrast(GRID_MAJOR_LINE_COLOR, GRID_LINE_COLOR)).toBeGreaterThan(1.2);
        // 部材の線より目立たない
        expect(contrast(GRID_MAJOR_LINE_COLOR, CANVAS_BACKGROUND_COLOR)).toBeLessThan(contrast(MEMBER_COLORS.BEM, CANVAS_BACKGROUND_COLOR));
    });

    it('どの拡大率でも、線の間隔が 20 画素を下回らない', () => {
        for (let zoom = 0.01; zoom <= 20; zoom *= 1.05) {
            expect(gridStepMeters(50 * zoom) * 50 * zoom, `zoom ${zoom}`).toBeGreaterThanOrEqual(20);
        }
        expect(gridStepMeters(50)).toBe(1);
        expect(gridStepMeters(50 * 0.19)).toBe(5);
    });

    it('線は画素の真ん中に乗る（表示の倍率が 1・1.25・2 のどれでも、にじまない）', () => {
        for (const ratio of [1, 1.25, 2]) {
            const lines = gridLines(view({ zoom: 0.1873, offsetX: 13.37, offsetY: -7.91, ratio }), 50, { x: 500, y: 500 });
            expect(lines.vertical.length).toBeGreaterThan(5);
            const half = (lines.lineWidth % 2) / 2;
            for (const line of [...lines.vertical, ...lines.horizontal]) expect(line.at - half).toBe(Math.round(line.at - half));
        }
    });

    it('原点の線が必ず入り、軸の色になる（10m より粗い目盛りでも原点からずれない）', () => {
        for (const zoom of [0.02, 0.04, 0.19, 1]) {
            const v = view({ zoom, offsetX: 400 - 500 * zoom, offsetY: 300 - 500 * zoom });
            const lines = gridLines(v, 50, { x: 500, y: 500 });
            expect(lines.vertical.filter(l => l.kind === 'axis').map(l => l.at)).toEqual([400.5]);
            expect(lines.horizontal.filter(l => l.kind === 'axis').map(l => l.at)).toEqual([300.5]);
        }
    });
});

describe('2D の部材の塗りと線', () => {
    const base = { color: MEMBER_COLORS.GIR, type: 'GIR', selected: false, opaque: true };

    it('塗りは部材の色の 20〜35%、線は部材の色そのまま・画面で 1.5 画素', () => {
        for (const type of ['GIR', 'COL', 'SLB', 'FND']) {
            const color = MEMBER_COLORS[type];
            const style = memberStyle({ ...base, type, color });
            const channel = (hex: string, i: number) => parseInt(hex.slice(i, i + 2), 16);
            const share = [1, 3, 5].map(i => (channel(style.fill, i) - channel(CANVAS_BACKGROUND_COLOR, i))
                / (channel(color, i) - channel(CANVAS_BACKGROUND_COLOR, i)));
            for (const s of share) { expect(s).toBeGreaterThan(0.18); expect(s).toBeLessThan(0.36); }
            expect(style).toMatchObject({ stroke: color, opacity: 1, px: { strokeWidth: 1.5 } });
            expect(style.px.dash).toBeUndefined();
        }
    });

    it('下の部材の色が混ざらない塗り（不透明）にし、下を見せたい時（全階・背景の図面）だけ透かす', () => {
        expect(memberStyle(base).fill).toBe(mixColors(CANVAS_BACKGROUND_COLOR, MEMBER_COLORS.GIR, 0.34));
        expect(memberStyle(base).fill).toMatch(/^#[0-9a-f]{6}$/);
        expect(memberStyle({ ...base, opaque: false }).fill).toMatch(/^#[0-9a-f]{8}$/);
    });

    it('選んだ部材・基準の部材・警告・対象外の印を、選び直しても失わない', () => {
        expect(memberStyle({ ...base, selected: true })).toMatchObject({ stroke: '#ef4444', px: { strokeWidth: 3 } });
        expect(memberStyle({ ...base, isAnchor: true })).toMatchObject({ stroke: '#f59e0b', px: { strokeWidth: 4 } });
        expect(memberStyle({ ...base, integrity: 'WARNING' })).toMatchObject({ stroke: '#ef4444', px: { strokeWidth: 3, dash: [5, 5] } });
        expect(memberStyle({ ...base, integrity: 'IGNORED' })).toMatchObject({ stroke: '#555555', opacity: 0.3 });
        expect(memberStyle({ ...base, integrity: 'WARNING', selected: true }).px.dash).toBeUndefined();
    });

    it('床は一番下、そのほかは大きい物から描く（小さい部材が隠れない）。同じ大きさは元の順', () => {
        const items = [
            { id: 'col', type: 'COL', area: 0.5 }, { id: 'smallSlab', type: 'SLB', area: 1 }, { id: 'beam', type: 'GIR', area: 4 },
            { id: 'slab', type: 'DOM', area: 50 }, { id: 'col2', type: 'COL', area: 0.5 }, { id: 'footing', type: 'FND', area: 9 },
        ];
        expect(drawOrder(items, i => i.area).map(i => i.id)).toEqual(['slab', 'smallSlab', 'footing', 'beam', 'col', 'col2']);
    });
});

describe('画面上の大きさをそろえる', () => {
    it('線の太さ・破線・字・丸が、どの拡大率でも画面で同じ大きさになる', () => {
        for (const zoom of [0.05, 0.19, 1, 8]) {
            const rect = Object.assign(new Rect({ left: 100, top: 80, originX: 'center', originY: 'center', width: 50, height: 20 }),
                { px: { strokeWidth: 1.5, dash: [6, 4] as [number, number] } });
            applyScreenStyle(rect, zoom);
            expect(rect.strokeWidth * zoom).toBeCloseTo(1.5);
            expect(rect.strokeDashArray!.map(v => v * zoom)).toEqual([expect.closeTo(6), expect.closeTo(4)]);
            expect(rect.getCenterPoint()).toMatchObject({ x: 100, y: 80 });

            const dot = Object.assign(new Circle({ left: 10, top: 10, originX: 'center', originY: 'center', radius: 1 }), { px: { radius: 4 } });
            applyScreenStyle(dot, zoom);
            expect(dot.radius * zoom).toBeCloseTo(4);
            expect(dot.width * zoom).toBeCloseTo(8);

            const text = Object.assign(new Text('1.00 m', { fontSize: 1 }), { px: { fontSize: 14, anchor: { x: 30, y: 40, dx: 8, dy: -10 } } });
            applyScreenStyle(text, zoom);
            expect(text.fontSize * zoom).toBeCloseTo(14);
            expect([(text.left - 30) * zoom, (text.top - 40) * zoom]).toEqual([expect.closeTo(8), expect.closeTo(-10)]);
        }
    });
});

describe('部材の名前の置き方', () => {
    const measure = (text: string) => text.length * 7;
    const item = (id: string, x: number, y: number, w: number, h: number, extra: Partial<LabelItem> = {}): LabelItem =>
        ({ id, text: id, type: 'GIR', box: { x, y, w, h }, selected: false, ...extra });
    const area = { width: 800, height: 600 };

    it('横の梁は横書き、縦の細い梁は線に沿わせ、名前が入らない部材には出さない', () => {
        const placed = placeLabels([item('FG1', 100, 100, 90, 5), item('FG2', 300, 100, 5, 90), item('C1', 400, 400, 6, 6)], area, measure);
        expect(placed.map(p => [p.id, p.vertical])).toEqual([['FG1', false], ['FG2', true]]);
        expect(placed[0]).toMatchObject({ x: 145, y: 102.5 });
    });

    it('重なる名前は片方だけ出す。選んだ部材を必ず先に置く', () => {
        const two = [item('B1', 100, 100, 90, 10), item('B2', 100, 104, 90, 10)];
        expect(placeLabels(two, area, measure).map(p => p.id)).toEqual(['B1']);
        expect(placeLabels([two[0], { ...two[1], selected: true }], area, measure).map(p => p.id)).toEqual(['B2']);
    });

    it('画面の外の部材には出さず、はみ出した部材は見えている所の真ん中に出す', () => {
        const placed = placeLabels([item('OUT', 900, 100, 90, 10), item('LONG', -1000, 100, 1200, 10)], area, measure);
        expect(placed.map(p => p.id)).toEqual(['LONG']);
        expect(placed[0].x).toBe(100);
    });

    it('鍵形の床では、外接の四角の真ん中でなく床の中に出す', () => {
        const points = [[0, 0], [100, 0], [100, 400], [400, 400], [400, 500], [0, 500]].map(([x, y]) => ({ x, y }));
        const p = interiorPoint(points, { x: 0, y: 0, w: 400, h: 500 });
        expect(p.x).toBeLessThan(100);
        const rect = [[0, 0], [100, 0], [100, 50], [0, 50]].map(([x, y]) => ({ x, y }));
        expect(interiorPoint(rect, { x: 0, y: 0, w: 100, h: 50 })).toEqual({ x: 50, y: 25 });
    });
});

describe('通り芯', () => {
    it('線は画面を横切り、名前は拡大率によらず画面の上と左の端に出る', () => {
        for (const zoom of [0.05, 0.19, 2]) {
            const marks = axisMarks([
                { axis_type: 'X', label: 'X1', coordinate: 0 }, { axis_type: 'Y', label: 'Y1', coordinate: 0 },
            ], view({ zoom, offsetX: 200 - 500 * zoom, offsetY: 200 - 500 * zoom }), 50, { x: 500, y: 500 }, t => t.length * 8);
            expect(marks.map(m => [m.vertical, m.at, m.label?.y, m.label?.x])).toEqual([[true, 200.5, 18, 200], [false, 200.5, 200, expect.any(Number)]]);
            expect(marks[1].label!.x).toBeLessThan(40);
        }
    });

    it('画面の外の通りは描かない。近すぎる通りの名前は重ねず、線だけ残す', () => {
        const axes = [0, 0.2, 5, 500].map((coordinate, i) => ({ axis_type: 'X', label: `X${i + 1}`, coordinate }));
        const marks = axisMarks(axes, view(), 50, { x: 100, y: 100 }, t => t.length * 8);
        expect(marks.map(m => m.label?.text ?? null)).toEqual(['X1', null, 'X3']);
    });
});
