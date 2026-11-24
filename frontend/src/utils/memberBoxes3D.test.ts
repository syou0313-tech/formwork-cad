import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import type { Member } from '@/store/useProjectStore';
import {
    MEMBER_COLORS, buildBoxMeshes, buildEdgeLines, buildOpenings, buildSelection, drawLayer, gridLevel, setInstanceHidden, toMemberBox,
} from './memberBoxes3D';

const member = (id: string, type: string, extra: Partial<Member> = {}): Member => ({
    id, name: id, type, width: 2, height: 3, depth: 4, pos_x: 10, pos_y: 20, pos_z: 5, ...extra,
} as unknown as Member);

const boxes = [
    toMemberBox(member('c1', 'COL'), 0),
    toMemberBox(member('s1', 'SLB'), 1),
    toMemberBox(member('c2', 'COL', { integrity_status: 'INVALID' }), 0),
    toMemberBox(member('g1', 'GIR'), 0),
];

describe('toMemberBox', () => {
    it('建築の座標を three の座標へ移し、階の高さを足す', () => {
        const box = toMemberBox(member('m', 'COL'), 100);
        expect(box.center.toArray()).toEqual([10, 105, -20]);
        expect(box.size.toArray()).toEqual([2, 3, 4]);
    });

    it('寸法の無い部材は今までと同じ仮の大きさで描く', () => {
        const box = toMemberBox(member('m', 'COL', { width: 0, height: 0, depth: 0 }), 0);
        expect(box.size.toArray()).toEqual([0.5, 3, 0.5]);
    });

    it('色は部材の種類、整合の警告は赤、直した物は緑', () => {
        expect(toMemberBox(member('m', 'GIR'), 0).color).toBe(MEMBER_COLORS.GIR);
        expect(toMemberBox(member('m', 'DOM'), 0).color).toBe(MEMBER_COLORS.OTH);
        expect(toMemberBox(member('m', 'GIR', { integrity_status: 'INVALID' }), 0).color).toBe(0xff0000);
        expect(toMemberBox(member('m', 'GIR', { integrity_status: 'HEALED' }), 0).color).toBe(0x22c55e);
    });
});

describe('buildBoxMeshes', () => {
    const meshes = buildBoxMeshes(boxes);

    it('箱の部材は、鉄筋の指定の有無で分けずに全部を数本のまとめ描きに入れる', () => {
        expect(meshes.length).toBe(3); // 柱・大梁・床
        expect(meshes.reduce((n, m) => n + m.count, 0)).toBe(4);
        expect(meshes.flatMap(m => m.userData.memberIds).sort()).toEqual(['c1', 'c2', 'g1', 's1']);
    });

    it('材質は不透明で深度を書き、表の面だけを描く', () => {
        meshes.forEach(mesh => {
            const material = mesh.material as THREE.MeshStandardMaterial;
            expect(material).toBeInstanceOf(THREE.MeshStandardMaterial);
            expect(material.transparent).toBe(false);
            expect(material.opacity).toBe(1);
            expect(material.depthWrite).toBe(true);
            expect(material.side).toBe(THREE.FrontSide);
            expect(material.polygonOffset).toBe(true);
            expect(material.polygonOffsetFactor).toBeGreaterThanOrEqual(1); // 辺の線を面の手前に出す
        });
    });

    it('同じ高さの面は、床より梁、梁より柱を手前にする（ちらつきを作らない）', () => {
        expect(drawLayer('COL')).toBeLessThan(drawLayer('GIR'));
        expect(drawLayer('GIR')).toBeLessThan(drawLayer('BEM'));
        expect(drawLayer('FGB')).toBeLessThan(drawLayer('SLB'));
        expect(drawLayer('BEM')).toBeLessThan(drawLayer('WAL'));
        expect(drawLayer('WAL')).toBeLessThan(drawLayer('SLB'));
        expect(drawLayer('DOM')).toBe(drawLayer('SLB'));
        const offsets = meshes.map(m => (m.material as THREE.Material).polygonOffsetUnits);
        expect(new Set(offsets).size).toBe(offsets.length);
        expect(new Set(meshes.map(m => (m.material as THREE.Material).polygonOffsetFactor)).size).toBe(1); // 遠くの斜めの面を奥へ押しすぎない
    });

    it('選んだ時にその 1 本だけを隠し、戻せる', () => {
        const mesh = buildBoxMeshes([boxes[0]])[0];
        const matrix = new THREE.Matrix4();
        setInstanceHidden(mesh, 0, boxes[0], true);
        mesh.getMatrixAt(0, matrix);
        expect(matrix.determinant()).toBe(0);
        setInstanceHidden(mesh, 0, boxes[0], false);
        mesh.getMatrixAt(0, matrix);
        expect(new THREE.Vector3().setFromMatrixScale(matrix).toArray()).toEqual([2, 3, 4]);
        expect(new THREE.Vector3().setFromMatrixPosition(matrix).toArray()).toEqual([10, 5, -20]);
    });

    it('部材が無ければ何も作らない', () => {
        expect(buildBoxMeshes([])).toEqual([]);
    });
});

describe('buildEdgeLines', () => {
    it('1 本の LineSegments に全部材の辺をまとめ、頂点の数は 部材数×24', () => {
        const lines = buildEdgeLines(boxes);
        expect(lines).toBeInstanceOf(THREE.LineSegments);
        expect(lines!.geometry.getAttribute('position').count).toBe(boxes.length * 24);
    });

    it('辺は部材の角に乗る', () => {
        const lines = buildEdgeLines([boxes[0]])!;
        lines.geometry.computeBoundingBox();
        expect(lines.geometry.boundingBox!.min.toArray()).toEqual([9, 3.5, -22]);
        expect(lines.geometry.boundingBox!.max.toArray()).toEqual([11, 6.5, -18]);
    });

    it('線の色は背景（0x0a0a0f）とどの部材の色とも違う', () => {
        const color = (buildEdgeLines(boxes)!.material as THREE.LineBasicMaterial).color.getHex();
        expect(color).not.toBe(0x0a0a0f);
        expect(Object.values(MEMBER_COLORS)).not.toContain(color);
    });

    it('遠くの線は薄くする（書き換える three のシェーダーの目印が残っている）', () => {
        const material = buildEdgeLines(boxes)!.material as THREE.LineBasicMaterial;
        expect(material.transparent).toBe(true);
        expect(material.depthWrite).toBe(false);
        const { vertexShader, fragmentShader } = THREE.ShaderLib.basic;
        const shader = { vertexShader, fragmentShader };
        material.onBeforeCompile(shader as never, null as never);
        expect(shader.vertexShader).toContain('vEdgeDepth = - mvPosition.z');
        expect(shader.fragmentShader).toContain('diffuseColor.a *= clamp( 12.0 / max( vEdgeDepth');
        expect(shader.vertexShader.match(/varying float vEdgeDepth/g)?.length).toBe(1);
        expect(shader.fragmentShader.match(/varying float vEdgeDepth/g)?.length).toBe(1);
    });

    it('部材が無ければ作らない', () => {
        expect(buildEdgeLines([])).toBeNull();
    });
});

describe('buildSelection', () => {
    it('選んだ部材だけを半透明にし、不透明の後に描く', () => {
        const group = buildSelection([boxes[0]]);
        const meshes = group.children.filter(o => o instanceof THREE.Mesh) as THREE.Mesh[];
        expect(meshes.length).toBe(1);
        const material = meshes[0].material as THREE.MeshStandardMaterial;
        expect(material.transparent).toBe(true);
        expect(material.opacity).toBeLessThan(1);
        expect(material.depthWrite).toBe(false);
        expect(meshes[0].renderOrder).toBeGreaterThan(0);
        expect(meshes[0].userData.memberId).toBe('c1');
        expect(meshes[0].position.toArray()).toEqual([10, 5, -20]);
    });

    it('ほかの部材に隠れた所でも、どこにあるか分かる（輪郭は深度を見ない）', () => {
        const outline = buildSelection([boxes[0]]).children.find(o => o instanceof THREE.LineSegments) as THREE.LineSegments;
        expect((outline.material as THREE.LineBasicMaterial).depthTest).toBe(false);
        expect(outline.geometry.getAttribute('position').count).toBe(24);
    });
});

describe('buildOpenings', () => {
    it('開口の印は半透明のまま、まとめ描きにした部材にも付く（円形は円筒）', () => {
        const wall = toMemberBox({
            ...member('w1', 'WAL'),
            openings: [
                { width: 1, height: 2, offset_x: 0.5, offset_z: 0.25 },
                { width: 0.6, height: 0.6, offset_x: 0, offset_z: 0, shape: 'circle', diameter: 0.6 },
            ],
        } as unknown as Member, 0);
        const group = buildOpenings([wall, boxes[0]]);
        expect(group.children.length).toBe(2);
        expect(group.children[0].position.toArray()).toEqual([10.5, 5.25, -20]);
        expect((group.children[1] as THREE.Mesh).geometry).toBeInstanceOf(THREE.CylinderGeometry);
        group.children.forEach(child => {
            const material = (child as THREE.Mesh).material as THREE.Material;
            expect(material.transparent).toBe(true);
            expect(material.depthWrite).toBe(false);
        });
    });
});

describe('gridLevel', () => {
    it('方眼は一番低い部材より下に敷く（部材の手前に重ねない）', () => {
        expect(gridLevel([toMemberBox(member('f', 'FND', { pos_z: -2, height: 1 }), 0)])).toBeLessThan(-2.5);
    });

    it('地面より上の部材だけなら地面（0）のまま', () => {
        expect(gridLevel([toMemberBox(member('c', 'COL', { pos_z: 5 }), 0)])).toBe(0);
        expect(gridLevel([])).toBe(0);
    });
});
