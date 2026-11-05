/**
 * Three.js 3Dキャンバス
 * dynamic import + ssr: false パターン
 */
'use client';

import { notifyApiError } from '@/constants/errorMessages';
import { useEffect, useRef, useCallback, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { CanvasRegistry } from '@/services/CanvasRegistry';
import { coordinateService } from '@/services/CoordinateService';
import { useProjectStore, Member } from '@/store/useProjectStore';

interface ThreeCanvasProps {
    width: number;
    height: number;
}

// 部材タイプ別の色
const MEMBER_COLORS: Record<string, number> = {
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

/**
 * LegendColor component to avoid inline styles
 */
const LegendColor = ({ color }: { color: string }) => {
    const ref = useRef<HTMLDivElement>(null);
    useEffect(() => {
        if (ref.current) {
            ref.current.style.backgroundColor = color;
        }
    }, [color]);
    return <div ref={ref} className="w-3 h-3 rounded-sm shadow-sm" />;
};

export default function ThreeCanvas({ width, height }: ThreeCanvasProps) {
    const containerRef = useRef<HTMLDivElement>(null);
    const sceneRef = useRef<THREE.Scene | null>(null);
    const cameraRef = useRef<THREE.PerspectiveCamera | null>(null);
    const rendererRef = useRef<THREE.WebGLRenderer | null>(null);
    const controlsRef = useRef<OrbitControls | null>(null);
    const raycasterRef = useRef<THREE.Raycaster>(new THREE.Raycaster());
    const mouseRef = useRef<THREE.Vector2>(new THREE.Vector2());
    const memberMeshesRef = useRef<Map<string, THREE.Mesh>>(new Map());
    const animationIdRef = useRef<number | null>(null);

    // シーン初期化完了フラグ
    const [sceneReady, setSceneReady] = useState(false);

    // SFCGAL Visualization States
    const [showEffectiveGeometry, setShowEffectiveGeometry] = useState(false);
    const [netGeometries, setNetGeometries] = useState<Map<string, THREE.BufferGeometry>>(new Map());
    const [isLoadingGeometries, setIsLoadingGeometries] = useState(false);

    const { currentProject, currentFloorId, selectedMemberIds, selectMember, clearSelection, hiddenTypes } =
        useProjectStore();

    console.log('[3D] Component Rendered. Project Rev:', currentProject?.name);

    // シーン初期化
    useEffect(() => {
        const container = containerRef.current; // Capture ref for cleanup
        if (!container || rendererRef.current) return;

        // シーン
        const scene = new THREE.Scene();
        scene.background = new THREE.Color(0x0a0a0f);
        sceneRef.current = scene;

        // カメラ (建物を斜め上から見下ろす)
        const camera = new THREE.PerspectiveCamera(60, width / height, 0.1, 1000);
        camera.position.set(15, 12, 10); // 右手前上方から
        camera.lookAt(3.5, 1.5, -2);
        cameraRef.current = camera;

        // レンダラー
        const renderer = new THREE.WebGLRenderer({ antialias: true });
        renderer.setSize(width, height);
        renderer.setPixelRatio(window.devicePixelRatio);
        container.appendChild(renderer.domElement);
        rendererRef.current = renderer;

        // コントロール
        const controls = new OrbitControls(camera, renderer.domElement);
        controls.enableDamping = true;
        controls.dampingFactor = 0.05;
        controls.target.set(3.5, 1.5, -2); // 建物の中心
        controls.minDistance = 0.1;   // 建物内部に入れる
        controls.maxDistance = 100;   // 果てしなく離れない
        controls.zoomSpeed = 1.2;    // ズーム感度
        controls.panSpeed = 0.8;     // パン感度
        controls.rotateSpeed = 0.8;  // 回転感度
        controlsRef.current = controls;

        // ライト
        const ambientLight = new THREE.AmbientLight(0xffffff, 0.6);
        scene.add(ambientLight);

        const directionalLight = new THREE.DirectionalLight(0xffffff, 0.8);
        directionalLight.position.set(10, 20, 10);
        scene.add(directionalLight);

        // グリッド
        const gridHelper = new THREE.GridHelper(50, 50, 0x3b82f6, 0x1a1a1f);
        scene.add(gridHelper);

        // 軸
        const axesHelper = new THREE.AxesHelper(5);
        scene.add(axesHelper);

        // CanvasRegistryに登録
        CanvasRegistry.setThreeInstances({ renderer, scene, camera });

        // アニメーションループ
        const animate = () => {
            animationIdRef.current = requestAnimationFrame(animate);
            controls.update();
            renderer.render(scene, camera);
        };
        animate();

        // クリックイベント（レイキャスティング）
        const handleClick = (event: MouseEvent) => {
            if (!container) return; // Use captured ref

            const rect = container.getBoundingClientRect();
            mouseRef.current.x = ((event.clientX - rect.left) / width) * 2 - 1;
            mouseRef.current.y = -((event.clientY - rect.top) / height) * 2 + 1;

            raycasterRef.current.setFromCamera(mouseRef.current, camera);

            const meshes = Array.from(memberMeshesRef.current.values());
            if (instancedMeshRef.current) {
                meshes.push(instancedMeshRef.current);
            }

            const intersects = raycasterRef.current.intersectObjects(meshes);

            if (intersects.length > 0) {
                // InstancedMesh判定
                const intersect = intersects[0];
                const object = intersect.object;

                if (object.userData.isInstanced && intersect.instanceId !== undefined) {
                    const memberId = instanceIdMapRef.current.get(intersect.instanceId);
                    if (memberId) {
                        clearSelection();
                        selectMember(memberId);
                    }
                } else if (object instanceof THREE.Mesh) {
                    // Individual Mesh
                    const memberId = object.userData.memberId;
                    if (memberId) {
                        clearSelection();
                        selectMember(memberId);
                    }
                }
            } else {
                clearSelection();
            }
        };

        renderer.domElement.addEventListener('click', handleClick);

        // シーン初期化完了をマーク
        setSceneReady(true);

        return () => {
            renderer.domElement.removeEventListener('click', handleClick);
            if (animationIdRef.current) {
                cancelAnimationFrame(animationIdRef.current);
            }

            // 重要: WebGLコンテキストの明示的な破棄
            // コンテキスト制限（通常16個）に達しないように必ず解放する
            renderer.dispose();
            renderer.forceContextLoss();

            // DOMからキャンバスを削除
            if (container && renderer.domElement && container.contains(renderer.domElement)) {
                container.removeChild(renderer.domElement);
            }

            // シーン内の全オブジェクトを破棄
            scene.traverse((object) => {
                if (object instanceof THREE.Mesh) {
                    object.geometry.dispose();
                    if (Array.isArray(object.material)) {
                        object.material.forEach(m => m.dispose());
                    } else {
                        object.material.dispose();
                    }
                }
            });
            scene.clear();

            CanvasRegistry.disposeThree();
            rendererRef.current = null;
            setSceneReady(false);
        };
    }, [width, height, selectMember, clearSelection]);

    // SFCGALジオメトリのロード
    useEffect(() => {
        if (!showEffectiveGeometry || !currentFloorId) return;
        if (netGeometries.size > 0) return;

        const loadGeometries = async () => {
            setIsLoadingGeometries(true);
            try {
                // Dynamic Import
                const { spatialCalcApi } = await import('@/services/api');
                const { parseGeoJSONToBufferGeometry } = await import('@/utils/geoJson3D');

                const res = await spatialCalcApi.getNetGeometries(currentFloorId);
                const map = new Map<string, THREE.BufferGeometry>();

                // Define Type for response item
                type GeometryItem = {
                    member_id: string;
                    geojson: string; // JSON string
                };

                (res.geometries as GeometryItem[]).forEach((item) => {
                    if (item.geojson) {
                        try {
                            const geojson = JSON.parse(item.geojson);
                            const geometry = parseGeoJSONToBufferGeometry(geojson);
                            if (geometry) {
                                map.set(item.member_id, geometry);
                            }
                        } catch (e) {
                            console.error("Failed to parse geojson", e);
                        }
                    }
                });

                setNetGeometries(map);
            } catch (e) {
                notifyApiError(e, { fallback: '開口を反映した 3D 形状を取得できませんでした' });
            } finally {
                setIsLoadingGeometries(false);
            }
        };

        loadGeometries();
    }, [showEffectiveGeometry, currentFloorId, netGeometries.size]);

    // Auto-Fit制御用フラグ
    const shouldFitCameraRef = useRef(true);

    // 階が変わったらジオメトリキャッシュをクリア＆カメラフィット有効化
    useEffect(() => {
        setNetGeometries(new Map());
        shouldFitCameraRef.current = true;
    }, [currentFloorId]);

    // サイズ変更
    useEffect(() => {
        if (!rendererRef.current || !cameraRef.current) return;

        rendererRef.current.setSize(width, height);
        cameraRef.current.aspect = width / height;
        cameraRef.current.updateProjectionMatrix();
    }, [width, height]);

    // 部材を3Dメッシュとして作成
    const createMemberMesh = useCallback((member: Member, elevation: number = 0): THREE.Mesh => {
        let color = MEMBER_COLORS[member.type] || MEMBER_COLORS.OTH;

        // Phase 5: Structural Integrity Highlight
        if (member.integrity_status === 'INVALID') {
            color = 0xff0000; // Red for warning
        } else if (member.integrity_status === 'HEALED') {
            color = 0x22c55e; // Green for healed (Auto-fixed)
        }

        const isSelected = selectedMemberIds.includes(member.id);

        const pos = coordinateService.worldToThree({
            x: member.pos_x,
            y: member.pos_y,
            z: member.pos_z,
        });

        let geometry: THREE.BufferGeometry;
        const w = member.width || 0.5;
        const h = member.height || 3;
        const d = member.depth || 0.5;

        // SFCGAL (Effective Geometry) モードかつデータがあればそれを使う
        if (showEffectiveGeometry && netGeometries.has(member.id)) {
            geometry = netGeometries.get(member.id)!.clone();
            geometry.rotateX(-Math.PI / 2);
        } else {
            // Phase 2: 全部材を BoxGeometry で描画
            geometry = new THREE.BoxGeometry(w, h, d);
        }

        // 深度を書き込む（2026-07-31）。
        // 旧実装は transparent + depthWrite:false だったため深度バッファが更新されず、
        // 描画順だけで前後が決まっていた。結果、スラブの下にある柱がスラブの上に
        // 描かれるなど「部材の位置が物理的におかしい」見え方になっていた。
        // 部材同士は貫入しない前提の立体なので、不透明＋深度書込みが正しい。
        // 選択部材のみ半透明にして内部の視認性を残す。
        const material = new THREE.MeshPhongMaterial({
            color: color,
            transparent: isSelected,
            opacity: isSelected ? 0.75 : 1.0,
            // 面の裏表を正しく扱う（DoubleSide は法線が裏返った面まで描き、前後判定を乱す）
            side: showEffectiveGeometry ? THREE.DoubleSide : THREE.FrontSide,
            depthWrite: true,
            emissive: isSelected ? 0xffffff : 0x000000,
            emissiveIntensity: isSelected ? 0.25 : 0,
            wireframe: showEffectiveGeometry && !netGeometries.has(member.id)
        });

        const mesh = new THREE.Mesh(geometry, material);

        if (showEffectiveGeometry && netGeometries.has(member.id)) {
            // SFCGAL has absolute coordinates
            mesh.position.set(0, 0, 0);
        } else {
            // BoxGeometry: 中心座標で配置。
            // pos_z は階内相対のため、全階層ビュー用に階の登録高さを足す（表示専用・積算に影響なし）
            mesh.position.set(pos.x, pos.y + elevation, pos.z);
        }

        // Sho Theory Task 3 - Rebar Visualization
        // 鉄筋サイズが指定されている場合、部材中央に鉄筋（シリンダー）を表示
        if (member.rebar_size && !showEffectiveGeometry) {
            // サイズ解析 (D10 -> 0.010)
            let diameter = 0.01;
            const match = member.rebar_size.match(/D(\d+)/);
            if (match) {
                diameter = parseInt(match[1], 10) / 1000;
            }

            // 鉄筋ジオメトリ (長さは部材高さ、太さは実際の径の5倍で強調表示)
            const rebarGeo = new THREE.CylinderGeometry(diameter * 5, diameter * 5, h * 0.9, 8);
            const rebarMat = new THREE.MeshBasicMaterial({
                color: 0xff0000, // 赤色
                transparent: true,
                opacity: 0.6,
                depthTest: false // 常に手前に表示（あるいは内部が見えるように）
            });
            const rebarMesh = new THREE.Mesh(rebarGeo, rebarMat);

            // 親メッシュに追加
            mesh.add(rebarMesh);
        }

        mesh.userData = { memberId: member.id, type: member.type };

        // S1-5: 開口部を半透明赤ボックスで描画（壁部材の子要素）
        // S9: MemberResponse に openings が同梱されるようになり配線が生きた。
        // 円形（マンホール等）は円筒で描く
        const memberOpenings = (member as unknown as { openings?: Array<{
            width: number; height: number;
            offset_x: number; offset_z: number;
            shape?: string | null; diameter?: number | null;
        }> }).openings;
        if (memberOpenings && memberOpenings.length > 0 && !showEffectiveGeometry) {
            const wallThickness = member.depth || member.width || 0.2;
            memberOpenings.forEach(opening => {
                let oGeo: THREE.BufferGeometry;
                if (opening.shape === 'circle') {
                    const radius = (opening.diameter || opening.width || 0.5) / 2;
                    // 円筒はY軸向きが既定。壁/スラブを貫通して見えるよう少し厚く
                    oGeo = new THREE.CylinderGeometry(
                        radius, radius, wallThickness + 0.02, 24);
                    oGeo.rotateX(Math.PI / 2);
                } else {
                    oGeo = new THREE.BoxGeometry(
                        opening.width || 0.5,
                        opening.height || 0.5,
                        wallThickness + 0.02  // 壁を貫通して見えるように少し厚く
                    );
                }
                const oMat = new THREE.MeshPhongMaterial({
                    color: 0xef4444,
                    transparent: true,
                    opacity: 0.35,
                    side: THREE.DoubleSide,
                    depthWrite: false,
                });
                const oMesh = new THREE.Mesh(oGeo, oMat);
                // 壁のローカル座標系で配置
                oMesh.position.set(
                    opening.offset_x || 0,
                    opening.offset_z || 0,
                    0
                );
                mesh.add(oMesh);
            });
        }

        return mesh;
    }, [selectedMemberIds, showEffectiveGeometry, netGeometries]);

    // カメラフィット関数
    const fitCamera = useCallback(() => {
        if (!sceneRef.current || !controlsRef.current || !cameraRef.current) return;

        // ワールド行列更新
        sceneRef.current.updateMatrixWorld(true);

        const box = new THREE.Box3();

        // Individual Meshes
        memberMeshesRef.current.forEach(mesh => box.expandByObject(mesh));

        // Instanced Mesh
        if (instancedMeshRef.current) {
            const im = instancedMeshRef.current;
            const matrix = new THREE.Matrix4();
            const dummyBox = new THREE.Box3();
            if (!im.geometry.boundingBox) im.geometry.computeBoundingBox();
            const baseBox = im.geometry.boundingBox;

            if (baseBox) {
                for (let i = 0; i < im.count; i++) {
                    im.getMatrixAt(i, matrix);
                    dummyBox.copy(baseBox).applyMatrix4(matrix);
                    box.union(dummyBox);
                }
            }
        }

        if (!box.isEmpty()) {
            const center = box.getCenter(new THREE.Vector3());
            const size = box.getSize(new THREE.Vector3());

            controlsRef.current.target.copy(center);

            const maxDim = Math.max(size.x, size.y, size.z);
            if (maxDim > 0) {
                const fov = cameraRef.current.fov * (Math.PI / 180);
                let cameraDist = Math.abs(maxDim / 2 / Math.tan(fov / 2));
                cameraDist *= 2.0;

                const direction = new THREE.Vector3(1, 1, 1).normalize();
                const newPos = center.clone().add(direction.multiplyScalar(cameraDist));

                cameraRef.current.position.copy(newPos);
                cameraRef.current.lookAt(center);
            }

            controlsRef.current.update();
            console.log(`[3D] Manual Fit: Center(${center.toArray()}) Size(${size.toArray()}) Members: ${memberMeshesRef.current.size + (instancedMeshRef.current?.count || 0)}`);
        }
    }, []);

    const [showAllFloors, setShowAllFloors] = useState(true);
    // 3Dに描く階（空集合 = 全階層）。ボタンで階を選ぶと、選んだ階だけを同時に表示する。
    // 既定は全階層（翔さん指示・2026-07-31）
    const [visibleFloorIds, setVisibleFloorIds] = useState<string[]>([]);

    // ラベル用スプライト作成ヘルパー
    const createLabelSprite = (text: string, color: string = '#ffffff') => {
        const canvas = document.createElement('canvas');
        const context = canvas.getContext('2d');
        if (!context) return null;

        const fontSize = 64;
        context.font = `bold ${fontSize}px Arial`;
        const textWidth = context.measureText(text).width;

        canvas.width = textWidth + 20;
        canvas.height = fontSize + 20;

        // 背景 (optional)
        // context.fillStyle = "rgba(0, 0, 0, 0.5)";
        // context.fillRect(0, 0, canvas.width, canvas.height);

        context.fillStyle = color;
        context.font = `bold ${fontSize}px Arial`;
        context.textAlign = 'center';
        context.textBaseline = 'middle';
        context.fillText(text, canvas.width / 2, canvas.height / 2);

        const texture = new THREE.CanvasTexture(canvas);
        const material = new THREE.SpriteMaterial({ map: texture, depthTest: false, depthWrite: false });
        const sprite = new THREE.Sprite(material);

        // スケール調整 (文字サイズ)
        const scale = 2.0;
        sprite.scale.set(scale * (canvas.width / canvas.height), scale, 1);

        return sprite;
    };

    // InstancedMeshとIndexMapのRefを追加
    const instancedMeshRef = useRef<THREE.InstancedMesh | null>(null);
    const instanceIdMapRef = useRef<Map<number, string>>(new Map()); // instanceId -> memberId
    const memberIdToInstanceIdMapRef = useRef<Map<string, number>>(new Map()); // memberId -> instanceId

    // プロジェクトデータが変更されたら再描画
    useEffect(() => {
        const scene = sceneRef.current;

        if (!sceneReady || !scene) {
            return;
        }

        if (!currentProject) {
            return;
        }

        // Cleanup existing members (Individual Meshes)
        memberMeshesRef.current.forEach((mesh) => {
            scene.remove(mesh);
            mesh.geometry.dispose();
            (mesh.material as THREE.Material).dispose();
        });
        memberMeshesRef.current.clear();

        // Cleanup InstancedMesh
        if (instancedMeshRef.current) {
            scene.remove(instancedMeshRef.current);
            instancedMeshRef.current.dispose();
            instancedMeshRef.current = null;
        }
        instanceIdMapRef.current.clear();
        memberIdToInstanceIdMapRef.current.clear();

        // Cleanup existing grids/labels
        const objectsToRemove: THREE.Object3D[] = [];
        scene.traverse((obj) => {
            if (obj.userData.isGrid || obj.userData.isLabel) {
                objectsToRemove.push(obj);
            }
        });
        objectsToRemove.forEach(obj => scene.remove(obj));


        // 描画対象の階リストを作成
        const targetFloors = showAllFloors
            ? (visibleFloorIds.length > 0
                ? currentProject.floors.filter(f => visibleFloorIds.includes(f.id))
                : currentProject.floors)
            : currentProject.floors.filter(f => f.id === currentFloorId);

        // 1. Calculate Project Bounding Box
        let minX = Infinity, maxX = -Infinity;
        let minY = Infinity, maxY = -Infinity;

        const boxMembers: { member: Member; elevation: number }[] = [];
        const complexMembers: Member[] = [];

        // 部材振り分け & Bounding Box計算
        targetFloors.forEach(floor => {
            floor.members.forEach(m => {
                if (hiddenTypes?.includes(m.type)) return;

                // Bounding Box Update
                if (m.pos_x < minX) minX = m.pos_x;
                if (m.pos_x + (m.width || 0) > maxX) maxX = m.pos_x + (m.width || 0);
                if (m.pos_y < minY) minY = m.pos_y;
                if (m.pos_y + (m.depth || 0) > maxY) maxY = m.pos_y + (m.depth || 0);

                // Classification: Box vs Complex (Hybrid Rendering Strategy)
                // Phase 2: WKT POLYGON は使わない。SFCGAL or 鉄筋表示のみ Complex
                const isComplex =
                    (showEffectiveGeometry && netGeometries.has(m.id)) ||
                    (!!m.rebar_size && !showEffectiveGeometry);

                if (isComplex) {
                    complexMembers.push(m);
                } else {
                    boxMembers.push({ member: m, elevation: floor.elevation || 0 });
                }
            });

            // Grid check
            floor.grids.forEach(g => {
                if (g.axis_type === 'X') {
                    if (g.coordinate < minX) minX = g.coordinate;
                    if (g.coordinate > maxX) maxX = g.coordinate;
                } else {
                    if (g.coordinate < minY) minY = g.coordinate;
                    if (g.coordinate > maxY) maxY = g.coordinate;
                }
            });
        });

        // Fallback if no members/grids
        if (minX === Infinity) { minX = 0; maxX = 10; minY = 0; maxY = 10; }

        const margin = 2.0;
        minX -= margin; maxX += margin;
        minY -= margin; maxY += margin;


        // 2-A. Render Complex Members (Individual Meshes)
        // pos_z は階内相対。全階層ビューで階が重ならないよう Floor.elevation を足す
        targetFloors.forEach(floor => {
            complexMembers.filter(m => floor.members.some(fm => fm.id === m.id)).forEach(member => {
                const mesh = createMemberMesh(member, floor.elevation || 0);
                scene.add(mesh);
                memberMeshesRef.current.set(member.id, mesh);
            });
        });

        // 2-B. Render Box Members (InstancedMesh)
        if (boxMembers.length > 0) {
            const baseGeometry = new THREE.BoxGeometry(1, 1, 1); // Normalized Box
            const baseMaterial = new THREE.MeshPhongMaterial({
                color: 0xffffff, // Vertex Colors will override
                transparent: true,
                opacity: 0.7,
                side: THREE.DoubleSide,   // 内側からも面が見える
                depthWrite: false,        // 半透明の重なり表示を改善
            });

            const instancedMesh = new THREE.InstancedMesh(baseGeometry, baseMaterial, boxMembers.length);
            instancedMesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage); // Staticの方が良いが、とりあえずDynamic
            instancedMesh.userData = { isInstanced: true };

            const dummy = new THREE.Object3D();
            const color = new THREE.Color();

            boxMembers.forEach((item, i) => {
                const { member, elevation } = item;
                const defaultColorHex = MEMBER_COLORS[member.type] || MEMBER_COLORS.OTH;

                // Integrity Check Override
                let finalColorHex = defaultColorHex;
                if (member.integrity_status === 'INVALID') finalColorHex = 0xff0000;
                else if (member.integrity_status === 'HEALED') finalColorHex = 0x22c55e;

                const w = member.width || 0.5;
                const h = member.height || 3.0;
                const d = member.depth || 0.5;

                // InstancedMesh Logic:
                const pos = coordinateService.worldToThree({
                    x: member.pos_x,
                    y: member.pos_y,
                    z: member.pos_z,
                });

                // pos_z は「その階の床からの高さ」（AI取込も伏図の FL+1000 等を階内相対で入れる）。
                // 全階層ビューでは階の登録高さ（Floor.elevation）を足さないと、全ての階が
                // 同じ高さに重なり「柱や梁の位置が物理的におかしい」見え方になる（2026-07-31 実測）。
                // 数量計算は階内スコープ（c.floor_id = w.floor_id）なので、この加算は表示専用で
                // 積算値には影響しない。
                const finalY = pos.y + (item.elevation || 0);

                dummy.position.set(pos.x, finalY, pos.z);
                dummy.scale.set(w, h, d);
                dummy.rotation.set(0, 0, 0); // Rotation handling if needed
                dummy.updateMatrix();

                instancedMesh.setMatrixAt(i, dummy.matrix);

                // Color Logic
                color.setHex(finalColorHex);
                instancedMesh.setColorAt(i, color);

                // Mapping
                instanceIdMapRef.current.set(i, member.id);
                memberIdToInstanceIdMapRef.current.set(member.id, i);
            });

            instancedMesh.instanceMatrix.needsUpdate = true;
            if (instancedMesh.instanceColor) instancedMesh.instanceColor.needsUpdate = true;

            scene.add(instancedMesh);
            instancedMeshRef.current = instancedMesh;
        }

        // 3. Render Grids（基準面 Y=0.05 に描画）
        targetFloors.forEach(floor => {
            if (floor.grids && floor.grids.length > 0) {
                floor.grids.forEach(g => {
                    const material = new THREE.LineBasicMaterial({
                        color: 0x00ffff,
                        transparent: true,
                        opacity: 0.3,
                    });

                    const points = [];
                    const yPos = 0.05;

                    if (g.axis_type === 'X') {
                        const x = g.coordinate;
                        points.push(new THREE.Vector3(x, yPos, -minY));
                        points.push(new THREE.Vector3(x, yPos, -maxY));

                        const sprite = createLabelSprite(g.label, '#00ffff');
                        if (sprite) {
                            sprite.position.set(x, yPos + 0.5, -maxY - 1.0);
                            sprite.userData = { isLabel: true };
                            scene.add(sprite);
                        }
                    } else if (g.axis_type === 'Y') {
                        const y = g.coordinate;
                        const z = -y;
                        points.push(new THREE.Vector3(minX, yPos, z));
                        points.push(new THREE.Vector3(maxX, yPos, z));

                        const sprite = createLabelSprite(g.label, '#00ffff');
                        if (sprite) {
                            sprite.position.set(minX - 1.0, yPos + 0.5, z);
                            sprite.userData = { isLabel: true };
                            scene.add(sprite);
                        }
                    }

                    const geometry = new THREE.BufferGeometry().setFromPoints(points);
                    const line = new THREE.Line(geometry, material);
                    line.userData = { isGrid: true };
                    scene.add(line);
                });
            }
        });

        // Auto-Center & Zoom Fit Logic
        if (shouldFitCameraRef.current && (memberMeshesRef.current.size > 0 || instancedMeshRef.current)) {
            setTimeout(fitCamera, 100);
            shouldFitCameraRef.current = false;
        }
    }, [sceneReady, currentProject, currentFloorId, createMemberMesh, fitCamera, showAllFloors, visibleFloorIds, hiddenTypes, showEffectiveGeometry, netGeometries]);

    // 選択状態が変わったらマテリアル/色を更新
    useEffect(() => {
        // 1. Update Individual Meshes
        memberMeshesRef.current.forEach((mesh, memberId) => {
            const material = mesh.material as THREE.MeshPhongMaterial;
            const isSelected = selectedMemberIds.includes(memberId);
            material.opacity = isSelected ? 1.0 : 0.8;
            material.emissive.setHex(isSelected ? 0xffffff : 0x000000);
            material.emissiveIntensity = isSelected ? 0.2 : 0;
        });

        // 2. Update Instanced Mesh
        const instancedMesh = instancedMeshRef.current;
        if (instancedMesh) {
            const tempColor = new THREE.Color();

            // Unused 'boxMembers' removed.
            // BoxMembers logic is implicit via memberIdToInstanceIdMapRef.

            // 全てリセットするか、選択されたものだけ変更するか
            // シンプルに「MemberID -> InstanceID」が分かっているので、
            // 全インスタンスの色を再計算しつつ、選択されているものはハイライト色にするアプローチが堅実。
            // そもそも描画ループではないので全件ループでも早いはず。
            // memberIdToInstanceIdMapRef.keys() は BoxMembers の ID だけ。

            // Re-apply colors
            // Note: We need access to Member Type to restore original color.
            // We can assume `boxMembers` structure is consistent or look it up.
            // Lookup via `boxMembers` array above is slow (loop inside loop).
            // Better: Store original color in userData or separate map? No, map is ID->Index.

            // Optimize: Only loop through 'instanceIdMapRef' (Index -> ID)
            // And use `useProjectStore` or pass data?
            // Actually, we can just fetch member from store using ID, but store is flat or hierarchical?
            // `currentProject.floors.members` structure.

            // To be ultra fast:
            // Just iterate `memberIdToInstanceIdMapRef`.
            // But how to get Type?
            // Maybe we just loop ALL members in current scope?

            // Let's iterate `memberIdToInstanceIdMapRef` entries.
            // We still need the Member Object to know its Type Color.
            // Map<ID, Member> cache would be great but we don't have it easily here without building it.

            // Compromise:
            // Iterate `currentProject` loops again (Cost: O(N)). 10,000 items is negligible (1-2ms).

            const targetFloors = showAllFloors
                ? (visibleFloorIds.length > 0
                    ? (currentProject?.floors || []).filter(f => visibleFloorIds.includes(f.id))
                    : currentProject?.floors || [])
                : currentProject?.floors.filter(f => f.id === currentFloorId) || [];

            targetFloors.forEach(floor => {
                floor.members.forEach(member => {
                    const instanceId = memberIdToInstanceIdMapRef.current.get(member.id);
                    if (instanceId === undefined) return; // Not an instanced member

                    const isSelected = selectedMemberIds.includes(member.id);

                    let colorHex = MEMBER_COLORS[member.type] || MEMBER_COLORS.OTH;
                    if (member.integrity_status === 'INVALID') colorHex = 0xff0000;
                    else if (member.integrity_status === 'HEALED') colorHex = 0x22c55e;

                    tempColor.setHex(colorHex);

                    if (isSelected) {
                        // Emissive effect simulation via brightening
                        // InstancedMesh doesn't support emissive per instance easily (unless custom shader).
                        // Simple approach: Verify specific color or lerp white.
                        tempColor.lerp(new THREE.Color(0xffffff), 0.5);
                    }

                    instancedMesh.setColorAt(instanceId, tempColor);
                });
            });

            if (instancedMesh.instanceColor) instancedMesh.instanceColor.needsUpdate = true;
        }
    }, [selectedMemberIds, currentProject, currentFloorId, showAllFloors, visibleFloorIds]);

    return (
        <>
            {/* eslint-disable-next-line react/forbid-component-props */}
            <div ref={containerRef} className="relative group w-full h-full overflow-hidden">
                {/* Control Panel (Top Right) */}
                <div className="absolute top-4 right-4 flex flex-col gap-2 z-10">
                    {/* View Mode Toggle (Global / Single) */}
                    <button
                        onClick={() => setShowAllFloors(!showAllFloors)}
                        className={`
                            flex items-center gap-2 px-3 py-2 rounded-lg border backdrop-blur-md transition-all
                            ${showAllFloors
                                ? 'bg-purple-600/90 border-purple-400 text-white shadow-lg shadow-purple-500/20'
                                : 'bg-black/60 border-gray-700 text-gray-300 hover:bg-black/80 hover:text-white'}
                        `}
                        title="全階層表示を切替"
                    >
                        <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M2 17h20" /><path d="M2 12h20" /><path d="M2 7h20" /><path d="M12 2v20" /></svg>
                        <span className="text-sm font-medium">
                            {showAllFloors ? '全階層ビュー' : 'フロアビュー'}
                        </span>
                    </button>

                    {/* 階の選択（全階層ビュー時）。押した階だけを同時に表示する。
                        1つも選ばなければ全階層（既定・翔さん指示 2026-07-31） */}
                    {showAllFloors && (currentProject?.floors?.length ?? 0) > 1 && (
                        <div className="bg-black/60 border border-gray-700 rounded-lg backdrop-blur-md p-2">
                            <div className="flex items-center justify-between mb-1.5 px-1">
                                <span className="text-[11px] text-gray-400">表示する階</span>
                                {visibleFloorIds.length > 0 && (
                                    <button
                                        onClick={() => setVisibleFloorIds([])}
                                        className="text-[11px] text-purple-300 hover:text-white"
                                        title="全ての階を表示に戻す"
                                    >
                                        全階層
                                    </button>
                                )}
                            </div>
                            <div className="flex flex-wrap gap-1 max-w-[200px]">
                                {[...(currentProject?.floors ?? [])]
                                    .sort((a, b) => (a.elevation ?? 0) - (b.elevation ?? 0))
                                    .map(f => {
                                        const on = visibleFloorIds.length === 0
                                            || visibleFloorIds.includes(f.id);
                                        return (
                                            <button
                                                key={f.id}
                                                onClick={() => setVisibleFloorIds(prev =>
                                                    prev.includes(f.id)
                                                        ? prev.filter(id => id !== f.id)
                                                        // 未選択状態（＝全階層）から1つ押したらその階だけにする
                                                        : (prev.length === 0 ? [f.id] : [...prev, f.id]))}
                                                aria-pressed={on}
                                                title={`${f.name}（GL+${(f.elevation ?? 0).toFixed(2)}m）を表示/非表示`}
                                                className={`px-2 py-1 rounded text-xs font-medium border transition-colors
                                                    ${on
                                                        ? 'bg-purple-600/80 border-purple-400 text-white'
                                                        : 'bg-black/40 border-gray-700 text-gray-500 hover:text-gray-300'}`}
                                            >
                                                {f.name}
                                            </button>
                                        );
                                    })}
                            </div>
                        </div>
                    )}

                    {/* Auto-Fit Button */}
                    <button
                        onClick={fitCamera}
                        className="flex items-center gap-2 px-3 py-2 rounded-lg border bg-black/60 border-gray-700 text-gray-300 hover:bg-black/80 hover:text-white backdrop-blur-md transition-all"
                        title="カメラをモデルに合わせる"
                    >
                        <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3" /></svg>
                        <span className="text-sm font-medium">ズームリセット</span>
                    </button>

                    {/* SFCGAL Toggle Button */}
                    <button
                        onClick={() => setShowEffectiveGeometry(!showEffectiveGeometry)}
                        className={`
                            flex items-center gap-2 px-3 py-2 rounded-lg border backdrop-blur-md transition-all
                            ${showEffectiveGeometry
                                ? 'bg-blue-600/90 border-blue-400 text-white shadow-lg shadow-blue-500/20'
                                : 'bg-black/60 border-gray-700 text-gray-300 hover:bg-black/80 hover:text-white'}
                        `}
                        title="SFCGAL実質形状を表示"
                    >
                        {showEffectiveGeometry ? (
                            <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><polyline points="3.27 6.96 12 12.01 20.73 6.96" /><line x1="12" y1="22.08" x2="12" y2="12" /></svg>
                        ) : (
                            <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2" /><polyline points="2 17 12 22 22 17" /><polyline points="2 12 12 17 22 12" /></svg>
                        )}
                        <span className="text-sm font-medium">
                            {showEffectiveGeometry ? '実質形状 (SFCGAL)' : 'モデル形状'}
                        </span>
                        {isLoadingGeometries && (
                            <span className="flex h-2 w-2 relative">
                                <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-blue-400 opacity-75"></span>
                                <span className="relative inline-flex rounded-full h-2 w-2 bg-blue-500"></span>
                            </span>
                        )}
                    </button>
                </div>

                {/* Legend (Bottom Right) */}
                <div className="absolute bottom-4 right-4 bg-black/70 backdrop-blur-sm p-3 rounded-lg border border-gray-800 z-10 opacity-80 hover:opacity-100 transition-opacity">
                    <div className="text-xs font-semibold text-gray-400 mb-2">部材凡例</div>
                    <div className="grid grid-cols-2 gap-x-4 gap-y-1">
                        {Object.entries(MEMBER_COLORS).map(([type, color]) => (
                            <div key={type} className="flex items-center gap-2">
                                <LegendColor color={`#${color.toString(16).padStart(6, '0')}`} />
                                <span className="text-[10px] text-gray-300 font-mono">{type}</span>
                            </div>
                        ))}
                    </div>
                </div>

                {/* Hint (Bottom Left) */}
                <div className="absolute bottom-4 left-4 text-[10px] text-gray-500 pointer-events-none opacity-50">
                    左クリック: 選択 / ドラッグ: 回転 / スクロール: ズーム
                </div>
            </div>
        </>
    );
}
