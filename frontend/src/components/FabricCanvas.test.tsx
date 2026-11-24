import { act, cleanup, render } from '@testing-library/react';
import { FabricObject, Line, Rect } from 'fabric';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useProjectStore } from '@/store/useProjectStore';
import type { PlanCanvas } from '@/components/canvas/PlanCanvas';

const captured = vi.hoisted(() => ({ canvases: [] as unknown[] }));
vi.mock('@/components/canvas/PlanCanvas', async importOriginal => {
    const actual = await importOriginal<typeof import('@/components/canvas/PlanCanvas')>();
    class Captured extends actual.PlanCanvas {
        constructor(...args: ConstructorParameters<typeof actual.PlanCanvas>) { super(...args); captured.canvases.push(this); }
    }
    return { ...actual, PlanCanvas: Captured };
});
const saved = vi.hoisted(() => ({ persist: vi.fn() }));
vi.mock('@/utils/persistMemberPosition', () => ({ persistMemberPosition: saved.persist }));

import FabricCanvas from './FabricCanvas';

type Drawn = FabricObject & { memberId?: string; px?: { strokeWidth?: number }; isOpening?: boolean };
const member = (id: string, type: string, extra = {}) => ({
    id, name: id, type, width: 1, height: 1, depth: 1, pos_x: 0, pos_y: 0, pos_z: 0, ...extra,
});
const canvas = () => captured.canvases.at(-1) as PlanCanvas;
const drawn = () => canvas().getObjects() as Drawn[];
const shape = (id: string) => drawn().find(o => o.memberId === id)!;
const wheel = (deltaY: number) => act(() => {
    canvas().fire('mouse:wheel', { e: { deltaY, offsetX: 400, offsetY: 300, preventDefault() {}, stopPropagation() {} } } as never);
});

beforeEach(() => {
    captured.canvases.length = 0;
    saved.persist.mockReset();
    useProjectStore.setState({
        currentProject: {
            id: 'p', name: 'p',
            floors: [{
                id: 'f1', name: '1F', elevation: 0,
                grids: [{ id: 'g', axis_type: 'X', label: 'X1', coordinate: 0 }],
                members: [
                    member('beam', 'GIR', { width: 8, depth: 0.4, pos_x: 4 }),
                    member('col', 'COL', { width: 0.6, depth: 0.6, integrity_status: 'WARNING' }),
                    member('slab', 'SLB', { geometry: 'POLYGON((0 0, 8 0, 8 6, 0 6, 0 0))', pos_x: 4, pos_y: 3,
                        openings: [{ width: 1, height: 1, offset_x: 0, offset_z: 0 }] }),
                ],
            }],
        },
        currentFloorId: 'f1', selectedMemberIds: [], hiddenTypes: [], showAllFloors: false,
        isAiPreviewMode: false, isMeasurementMode: false, drawMode: null,
    } as never);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('FabricCanvas の描き方', () => {
    it('方眼と通り芯を部品として置かない（動かすたびに線を作り直さない）', () => {
        render(<FabricCanvas width={800} height={600} />);
        expect(drawn().filter(o => o instanceof Line)).toHaveLength(0);
        const before = drawn();
        wheel(-100);
        expect(drawn()).toEqual(before);
        expect(canvas().axes).toEqual([expect.objectContaining({ label: 'X1' })]);
    });

    it('方眼・部材・名前が実際に画面へ描かれる', () => {
        render(<FabricCanvas width={800} height={600} />);
        const ctx = canvas().getContext();
        const texts: string[] = [];
        const original = ctx.fillText.bind(ctx);
        ctx.fillText = ((text: string, x: number, y: number) => { texts.push(text); original(text, x, y); }) as typeof ctx.fillText;
        canvas().renderAll();
        expect(texts).toEqual(expect.arrayContaining(['X1', 'beam', 'slab']));
        // 方眼の色が背景の所に出ている
        const data = ctx.getImageData(0, 5, 800, 1).data;
        const colors = new Set(Array.from({ length: 800 }, (_, i) => Array.from(data.slice(i * 4, i * 4 + 3)).join()));
        expect(colors.has('10,10,15')).toBe(true);
        expect(colors.size).toBeGreaterThan(1);
    });

    it('床を一番下に、小さい部材を上に、開口の印を一番上に置く', () => {
        render(<FabricCanvas width={800} height={600} />);
        expect(drawn().map(o => o.memberId ?? (o.isOpening ? 'opening' : '?'))).toEqual(['slab', 'beam', 'col', 'opening']);
    });

    it('線の太さは、初めも、拡大しても、選び直しても、案件を読み直しても画面で同じ', () => {
        render(<FabricCanvas width={800} height={600} />);
        const onScreen = (id: string) => shape(id).strokeWidth * canvas().getZoom();
        expect(onScreen('beam')).toBeCloseTo(1.5);
        for (let i = 0; i < 5; i += 1) wheel(-100);
        expect(onScreen('beam')).toBeCloseTo(1.5);
        act(() => useProjectStore.setState({ selectedMemberIds: ['beam'] } as never));
        expect(onScreen('beam')).toBeCloseTo(3);
        act(() => useProjectStore.setState({ selectedMemberIds: [] } as never));
        expect(onScreen('beam')).toBeCloseTo(1.5);
        act(() => useProjectStore.setState(s => ({ currentProject: { ...s.currentProject! } })));
        expect(onScreen('beam')).toBeCloseTo(1.5);
    });

    it('警告の印（赤い破線）が、拡大や選び直しで消えない', () => {
        render(<FabricCanvas width={800} height={600} />);
        const dash = () => shape('col').strokeDashArray?.map(v => v * canvas().getZoom());
        wheel(-100);
        expect(shape('col').stroke).toBe('#ef4444');
        expect(dash()).toEqual([expect.closeTo(5), expect.closeTo(5)]);
        act(() => useProjectStore.setState({ selectedMemberIds: ['col'] } as never));
        act(() => useProjectStore.setState({ selectedMemberIds: [] } as never));
        expect(dash()).toEqual([expect.closeTo(5), expect.closeTo(5)]);
    });

    it('線の太さが変わっても部材の位置はずれず、動かさずに保存した座標も元のまま（前は拡大率によって数 cm ずれた）', async () => {
        render(<FabricCanvas width={800} height={600} />);
        for (let i = 0; i < 30; i += 1) wheel(100);
        expect(canvas().getZoom()).toBeLessThan(0.1);
        for (const id of ['beam', 'slab']) await act(async () => { canvas().fire('object:modified', { target: shape(id) } as never); });
        expect(saved.persist.mock.calls[0]).toEqual(['beam', { pos_x: expect.closeTo(4, 9), pos_y: expect.closeTo(0, 9), geometry: undefined }]);
        const [, slab] = saved.persist.mock.calls[1];
        expect([slab.pos_x, slab.pos_y]).toEqual([expect.closeTo(4, 9), expect.closeTo(3, 9)]);
        const numbers = (slab.geometry.match(/-?[\d.]+(e-?\d+)?/g) as string[]).map(Number);
        [0, 0, 8, 0, 8, 6, 0, 6].forEach((v, i) => expect(numbers[i]).toBeCloseTo(v, 9));
    });

    it('全階の表示では下の階が見えるように透かす', () => {
        render(<FabricCanvas width={800} height={600} />);
        expect(shape('beam').fill).toMatch(/^#[0-9a-f]{6}$/);
        act(() => useProjectStore.setState({ showAllFloors: true } as never));
        expect(shape('beam').fill).toMatch(/^#[0-9a-f]{8}$/);
        expect(shape('beam')).toBeInstanceOf(Rect);
    });

    it('計測の字と線が、測った後に拡大しても画面で同じ大きさ', () => {
        render(<FabricCanvas width={800} height={600} />);
        act(() => useProjectStore.setState({ isMeasurementMode: true } as never));
        for (const x of [500, 900]) act(() => {
            vi.spyOn(canvas(), 'getScenePoint').mockReturnValue({ x, y: 500 } as never);
            canvas().fire('mouse:down', { e: new MouseEvent('mousedown', { button: 0 }) } as never);
        });
        const text = () => drawn().find(o => o.type === 'text') as Drawn & { fontSize: number; text: string };
        expect(text().text).toBe('8.00 m');
        const size = text().fontSize * canvas().getZoom();
        for (let i = 0; i < 5; i += 1) wheel(-100);
        expect(text().fontSize * canvas().getZoom()).toBeCloseTo(size);
        expect(size).toBeCloseTo(14);
    });
});
