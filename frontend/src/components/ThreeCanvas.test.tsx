import { act, cleanup, render } from '@testing-library/react';
import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CanvasRegistry } from '@/services/CanvasRegistry';
import { useProjectStore } from '@/store/useProjectStore';

const environment = vi.hoisted(() => ({ disposed: vi.fn() }));
vi.mock('three', async importOriginal => {
    const actual = await importOriginal<typeof import('three')>();
    class FakeRenderer {
        domElement = document.createElement('canvas');
        pixelRatio = 0;
        setSize() {}
        setPixelRatio(value: number) { this.pixelRatio = value; }
        render() {}
        dispose() {}
        forceContextLoss() {}
    }
    class FakePMREM {
        fromScene() { return { texture: new actual.Texture(), dispose: environment.disposed }; }
        dispose() {}
    }
    return { ...actual, WebGLRenderer: FakeRenderer, PMREMGenerator: FakePMREM };
});

import ThreeCanvas from './ThreeCanvas';

const member = (id: string, type: string, extra = {}) => ({
    id, name: id, type, width: 1, height: 1, depth: 1, pos_x: 0, pos_y: 0, pos_z: 0, rebar_size: 'D10', ...extra,
});

const scene = () => CanvasRegistry.getThreeInstances()!.scene as THREE.Scene;
const all = <T extends THREE.Object3D>(type: new (...args: never[]) => T) => {
    const found: T[] = [];
    scene().traverse(o => { if (o instanceof type) found.push(o as T); });
    return found;
};
const instanced = () => all(THREE.InstancedMesh as unknown as new () => THREE.InstancedMesh);
const single = () => all(THREE.Mesh as unknown as new () => THREE.Mesh).filter(m => !(m instanceof THREE.InstancedMesh));
const edges = () => all(THREE.LineSegments as unknown as new () => THREE.LineSegments).filter(l => l.userData.isMemberEdges);

beforeEach(() => {
    vi.spyOn(console, 'log').mockImplementation(() => {});
    useProjectStore.setState({
        currentProject: {
            id: 'p', name: 'p',
            floors: [
                { id: 'f1', name: '1F', elevation: 0, grids: [], members: [member('a', 'COL'), member('b', 'SLB', { pos_z: -3 })] },
                { id: 'f2', name: '2F', elevation: 4, grids: [], members: [member('c', 'COL', { rebar_size: undefined })] },
            ],
        },
        currentFloorId: 'f1', selectedMemberIds: [], hiddenTypes: [],
    } as never);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('ThreeCanvas の部材の描き方', () => {
    it('DB の既定の鉄筋の太さ（D10）が入った階も、入っていない階も、同じまとめ描きになる', () => {
        render(<ThreeCanvas width={800} height={600} />);
        expect(instanced().reduce((n, m) => n + m.count, 0)).toBe(3);
        expect(single()).toEqual([]); // 個別の部材も、鉄筋の赤い棒も無い
        expect(edges().length).toBe(1);
        expect(edges()[0].geometry.getAttribute('position').count).toBe(3 * 24);
    });

    it('部材を選んでも作り直さず、選んだ 1 本だけを半透明にして、選び直すと元に戻る', () => {
        render(<ThreeCanvas width={800} height={600} />);
        const before = instanced();
        act(() => useProjectStore.setState({ selectedMemberIds: ['a'] }));
        expect(instanced()).toEqual(before);
        const picked = single();
        expect(picked.map(m => m.userData.memberId)).toEqual(['a']);
        expect((picked[0].material as THREE.Material).transparent).toBe(true);
        act(() => useProjectStore.setState({ selectedMemberIds: [] }));
        expect(single()).toEqual([]);
        const matrix = new THREE.Matrix4();
        instanced().forEach(mesh => {
            for (let i = 0; i < mesh.count; i += 1) { mesh.getMatrixAt(i, matrix); expect(matrix.determinant()).toBeCloseTo(1); }
        });
    });

    it('種類を隠した後も選びの印が残り、隠した種類は描かない', () => {
        render(<ThreeCanvas width={800} height={600} />);
        act(() => useProjectStore.setState({ selectedMemberIds: ['a'] }));
        act(() => useProjectStore.setState({ hiddenTypes: ['SLB'] } as never));
        expect(instanced().reduce((n, m) => n + m.count, 0)).toBe(2);
        expect(single().map(m => m.userData.memberId)).toEqual(['a']);
        act(() => useProjectStore.setState({ hiddenTypes: ['COL'] } as never));
        expect(single()).toEqual([]);
        expect(edges().length).toBe(1);
    });

    it('画面の大きさが変わった後も、部材と選びの印が残る', () => {
        const { rerender } = render(<ThreeCanvas width={800} height={600} />);
        act(() => useProjectStore.setState({ selectedMemberIds: ['a'] }));
        const camera = CanvasRegistry.getThreeInstances()!.camera as THREE.PerspectiveCamera;
        camera.position.set(1, 2, 3);
        rerender(<ThreeCanvas width={500} height={400} />);
        expect(CanvasRegistry.getThreeInstances()!.camera).toBe(camera);
        expect(camera.position.distanceTo(new THREE.Vector3(1, 2, 3))).toBeLessThan(0.01); // 視点が戻らない
        expect(camera.aspect).toBeCloseTo(1.25);
        expect(instanced().reduce((n, m) => n + m.count, 0)).toBe(3);
        expect(single().map(m => m.userData.memberId)).toEqual(['a']);
        expect(edges().length).toBe(1);
    });

    it('方眼は一番低い部材より下にある', () => {
        render(<ThreeCanvas width={800} height={600} />);
        const grid = all(THREE.GridHelper as unknown as new () => THREE.GridHelper)[0];
        expect(grid.position.y).toBeLessThan(-3.5);
    });

    it('光と色の設定が入り、画面を閉じると環境を捨てる', () => {
        vi.stubGlobal('devicePixelRatio', 3);
        environment.disposed.mockClear();
        const { unmount } = render(<ThreeCanvas width={800} height={600} />);
        const renderer = CanvasRegistry.getThreeInstances()!.renderer as THREE.WebGLRenderer & { pixelRatio: number };
        expect(renderer.toneMapping).toBe(THREE.NeutralToneMapping);
        expect(renderer.pixelRatio).toBe(2);
        expect(scene().environment).toBeInstanceOf(THREE.Texture);
        expect(all(THREE.HemisphereLight as unknown as new () => THREE.HemisphereLight).length).toBe(1);
        unmount();
        expect(environment.disposed).toHaveBeenCalledTimes(1);
        vi.unstubAllGlobals();
    });

    it('画面の印（方眼・軸・通りの線と名前）は、明るさの調整で色が変わらない', () => {
        vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
            measureText: () => ({ width: 10 }), fillText: () => {},
        } as never);
        const project = useProjectStore.getState().currentProject!;
        useProjectStore.setState({ currentProject: { ...project, floors: project.floors.map(f => ({
            ...f, grids: [{ id: 'g', label: 'X1', axis_type: 'X', coordinate: 0 }] })) } } as never);
        render(<ThreeCanvas width={800} height={600} />);
        const marks: THREE.Material[] = [];
        scene().traverse(o => {
            if (o instanceof THREE.Line || o instanceof THREE.Sprite) marks.push(...[o.material].flat());
        });
        expect(marks.length).toBeGreaterThanOrEqual(6); // 方眼・軸・辺の線・通りの線と名前
        marks.forEach(material => expect(material.toneMapped).toBe(false));
    });
});
