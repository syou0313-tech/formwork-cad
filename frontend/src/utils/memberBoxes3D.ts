/**
 * 3D 画面の、箱で描く部材の組み立て（表示だけ。数量の計算には使わない）。
 *
 * - 箱の部材は全部、種類の層ごとの InstancedMesh（不透明・深度を書く）にまとめる。
 *   鉄筋の太さ（rebar_size）では分けない: DB の既定値 D10 が全部材に入っているだけで、人の指定ではない。
 * - 同じ高さ・同じ面に重なる床・梁・柱は、層ごとに polygonOffset をずらしてちらつきを防ぐ。
 * - 辺の線は全部材を 1 本の LineSegments にまとめる。
 * - 半透明は、選んだ部材と開口の印だけ。
 */
import * as THREE from 'three';
import { coordinateService } from '@/services/CoordinateService';
import type { Member, Opening } from '@/store/useProjectStore';

// 部材タイプ別の色
export const MEMBER_COLORS: Record<string, number> = {
    COL: 0xf59e0b, // 柱 - オレンジ
    GIR: 0x3b82f6, // 大梁 - 青
    BEM: 0x6366f1, // 小梁 - インディゴ
    WAL: 0x10b981, // 壁 - 緑
    SLB: 0x8b5cf6, // スラブ - 紫
    STR: 0xec4899, // 階段 - ピンク
    FND: 0x78716c, // 基礎 - グレー
    FGB: 0x0ea5e9, // 地中梁 - 水色
    RWL: 0x84cc16, // 擁壁 - ライム
    PAR: 0xf43f5e, // パラペット - ローズ
    PIT: 0xa855f7, // ピット - フューシャ
    OTH: 0x737373, // その他 - グレー
};

const EDGE_COLOR = 0x1b1e26;
const SELECTED_EDGE_COLOR = 0xffffff;
const MIN_SIZE = { width: 0.5, height: 3, depth: 0.5 };

export interface MemberBox {
    id: string;
    type: string;
    color: number;
    center: THREE.Vector3;
    size: THREE.Vector3;
    openings: Opening[];
}

export function memberColor(member: Member): number {
    // Phase 5: Structural Integrity Highlight
    if (member.integrity_status === 'INVALID') return 0xff0000;
    if (member.integrity_status === 'HEALED') return 0x22c55e;
    return MEMBER_COLORS[member.type] || MEMBER_COLORS.OTH;
}

/**
 * pos_z は「その階の床からの高さ」（AI取込も伏図の FL+1000 等を階内相対で入れる）。
 * 全階層ビューでは階の登録高さ（Floor.elevation）を足さないと、全ての階が同じ高さに重なる（2026-07-31 実測）。
 */
export function toMemberBox(member: Member, elevation: number): MemberBox {
    const pos = coordinateService.worldToThree({ x: member.pos_x, y: member.pos_y, z: member.pos_z });
    return {
        id: member.id,
        type: member.type,
        color: memberColor(member),
        center: new THREE.Vector3(pos.x, pos.y + elevation, pos.z),
        size: new THREE.Vector3(
            member.width || MIN_SIZE.width, member.height || MIN_SIZE.height, member.depth || MIN_SIZE.depth),
        openings: (member as unknown as { openings?: Opening[] }).openings ?? [],
    };
}

/** 同じ面に重なった時に手前に見せる順（小さいほど手前）。構造の主になる部材から、柱 → 基礎・大梁 → 小梁 → 壁 → 床 */
const LAYERS: Record<string, number> = {
    COL: 0,
    FND: 1, FGB: 1, GIR: 1, PIT: 1,
    BEM: 2,
    WAL: 3, HRW: 3, RWL: 3, PAR: 3, STR: 3,
    SLB: 5, DOM: 5, EVE: 5,
};

export function drawLayer(type: string): number {
    return LAYERS[type] ?? 4;
}

function boxMatrix(box: MemberBox, target = new THREE.Matrix4()): THREE.Matrix4 {
    return target.makeScale(box.size.x, box.size.y, box.size.z).setPosition(box.center);
}

export function buildBoxMeshes(boxes: MemberBox[]): THREE.InstancedMesh[] {
    const layers = new Map<number, MemberBox[]>();
    boxes.forEach(box => {
        const layer = drawLayer(box.type);
        const items = layers.get(layer);
        if (items) items.push(box);
        else layers.set(layer, [box]);
    });
    const matrix = new THREE.Matrix4();
    const color = new THREE.Color();
    return [...layers.entries()].sort(([a], [b]) => a - b).map(([layer, items]) => {
        const material = new THREE.MeshStandardMaterial({
            color: 0xffffff, // 部材ごとの色は instanceColor
            roughness: 0.9,
            metalness: 0,
            transparent: false,
            opacity: 1,
            depthWrite: true,
            side: THREE.FrontSide,
            polygonOffset: true,
            // 傾きに比例する分（factor）は全部の層で同じにする。大きくすると、遠くの斜めの面が何 m も奥へ押され、下の階が透ける
            polygonOffsetFactor: 1,
            polygonOffsetUnits: 1 + layer * 3,
        });
        const mesh = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), material, items.length);
        items.forEach((box, i) => {
            mesh.setMatrixAt(i, boxMatrix(box, matrix));
            mesh.setColorAt(i, color.setHex(box.color));
        });
        mesh.userData = { isInstanced: true, memberIds: items.map(box => box.id) };
        return mesh;
    });
}

/** 選んだ部材は半透明で別に描くので、まとめ描きの側の 1 本を隠す（大きさ 0）／戻す */
export function setInstanceHidden(mesh: THREE.InstancedMesh, index: number, box: MemberBox, hidden: boolean): void {
    const matrix = hidden ? new THREE.Matrix4().makeScale(0, 0, 0).setPosition(box.center) : boxMatrix(box);
    mesh.setMatrixAt(index, matrix);
    mesh.instanceMatrix.needsUpdate = true;
}

function edgePositions(boxes: MemberBox[]): Float32Array {
    const unit = new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1));
    const corners = unit.getAttribute('position');
    const out = new Float32Array(boxes.length * corners.count * 3);
    let at = 0;
    boxes.forEach(({ center, size }) => {
        for (let i = 0; i < corners.count; i += 1) {
            out[at++] = center.x + corners.getX(i) * size.x;
            out[at++] = center.y + corners.getY(i) * size.y;
            out[at++] = center.z + corners.getZ(i) * size.z;
        }
    });
    unit.dispose();
    return out;
}

function edgeSegments(boxes: MemberBox[], material: THREE.LineBasicMaterial): THREE.LineSegments {
    const geometry = new THREE.BufferGeometry();
    geometry.setAttribute('position', new THREE.BufferAttribute(edgePositions(boxes), 3));
    return new THREE.LineSegments(geometry, material);
}

/** 線の太さは遠くても 1 画素なので、部材が小さく見える遠くでは薄くする（線が詰まって面が黒くならないように） */
function fadeWithDistance(material: THREE.LineBasicMaterial): THREE.LineBasicMaterial {
    material.transparent = true;
    material.depthWrite = false;
    material.onBeforeCompile = shader => {
        shader.vertexShader = shader.vertexShader
            .replace('void main() {', 'varying float vEdgeDepth;\nvoid main() {')
            .replace('#include <project_vertex>', '#include <project_vertex>\n\tvEdgeDepth = - mvPosition.z;');
        shader.fragmentShader = shader.fragmentShader
            .replace('void main() {', 'varying float vEdgeDepth;\nvoid main() {')
            .replace('#include <color_fragment>',
                '#include <color_fragment>\n\tdiffuseColor.a *= clamp( 12.0 / max( vEdgeDepth, 0.001 ), 0.1, 1.0 );');
    };
    return material;
}

export function buildEdgeLines(boxes: MemberBox[]): THREE.LineSegments | null {
    if (boxes.length === 0) return null;
    const lines = edgeSegments(boxes, fadeWithDistance(new THREE.LineBasicMaterial({ color: EDGE_COLOR, toneMapped: false })));
    lines.userData = { isMemberEdges: true };
    return lines;
}

/** 選んだ部材: 半透明の箱＋白い輪郭。輪郭は深度を見ない（ほかの部材に隠れた所でも場所が分かる） */
export function buildSelection(boxes: MemberBox[]): THREE.Group {
    const group = new THREE.Group();
    boxes.forEach(box => {
        const mesh = new THREE.Mesh(new THREE.BoxGeometry(box.size.x, box.size.y, box.size.z), new THREE.MeshStandardMaterial({
            color: box.color, emissive: 0xffffff, emissiveIntensity: 0.25, roughness: 0.9, metalness: 0,
            transparent: true, opacity: 0.6, depthWrite: false, side: THREE.FrontSide,
        }));
        mesh.position.copy(box.center);
        mesh.renderOrder = 2;
        mesh.userData = { memberId: box.id, type: box.type };
        group.add(mesh);
    });
    if (boxes.length > 0) {
        const outline = edgeSegments(boxes, new THREE.LineBasicMaterial({
            color: SELECTED_EDGE_COLOR, transparent: true, depthTest: false, depthWrite: false, toneMapped: false,
        }));
        outline.renderOrder = 3;
        group.add(outline);
    }
    return group;
}

/** 開口の印（半透明の赤）。円形（マンホール等）は円筒で、壁を貫通して見えるように少し厚く描く */
export function buildOpenings(boxes: MemberBox[]): THREE.Group {
    const group = new THREE.Group();
    boxes.forEach(box => {
        const thickness = box.size.z + 0.02;
        box.openings.forEach(opening => {
            let geometry: THREE.BufferGeometry;
            if (opening.shape === 'circle') {
                const radius = (opening.diameter || opening.width || 0.5) / 2;
                geometry = new THREE.CylinderGeometry(radius, radius, thickness, 24);
                geometry.rotateX(Math.PI / 2);
            } else {
                geometry = new THREE.BoxGeometry(opening.width || 0.5, opening.height || 0.5, thickness);
            }
            const mesh = new THREE.Mesh(geometry, new THREE.MeshPhongMaterial({
                color: 0xef4444, transparent: true, opacity: 0.35, side: THREE.DoubleSide, depthWrite: false,
            }));
            mesh.position.set(
                box.center.x + (opening.offset_x || 0), box.center.y + (opening.offset_z || 0), box.center.z);
            mesh.renderOrder = 1;
            group.add(mesh);
        });
    });
    return group;
}

/** 方眼の高さ: 地面（0）。地面より低い部材があれば、その下（部材の手前に重ねない） */
export function gridLevel(boxes: MemberBox[]): number {
    const lowest = boxes.reduce((low, box) => Math.min(low, box.center.y - box.size.y / 2), 0);
    return lowest < 0 ? lowest - 0.05 : 0;
}

export function disposeObject(object: THREE.Object3D): void {
    object.traverse(child => {
        if (!(child instanceof THREE.Mesh || child instanceof THREE.LineSegments)) return;
        child.geometry.dispose();
        (Array.isArray(child.material) ? child.material : [child.material]).forEach(m => m.dispose());
        if (child instanceof THREE.InstancedMesh) child.dispose();
    });
}
