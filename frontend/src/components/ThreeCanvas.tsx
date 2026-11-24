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
import { useProjectStore, Member } from '@/store/useProjectStore';
import {
    MEMBER_COLORS, MemberBox, buildBoxMeshes, buildEdgeLines, buildOpenings, buildSelection,
    disposeObject, gridLevel, memberColor, setInstanceHidden, toMemberBox,
} from '@/utils/memberBoxes3D';
import { addLights, applyEnvironment, configureRenderer } from '@/utils/sceneLighting3D';

interface ThreeCanvasProps {
    width: number;
    height: number;
}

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
    // 実質形状（SFCGAL）の部材だけ 1 つずつ描く
    const memberMeshesRef = useRef<Map<string, THREE.Mesh>>(new Map());
    // 箱の部材（まとめ描き・辺の線・開口の印）と、選んだ部材の重ね描き
    const boxMeshesRef = useRef<THREE.InstancedMesh[]>([]);
    const boxExtrasRef = useRef<THREE.Object3D[]>([]);
    const boxesRef = useRef<Map<string, { box: MemberBox; mesh: THREE.InstancedMesh; index: number }>>(new Map());
    const selectionRef = useRef<THREE.Group | null>(null);
    const hiddenBoxIdsRef = useRef<string[]>([]);
    const gridHelperRef = useRef<THREE.GridHelper | null>(null);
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

    // シーン初期化（1 回だけ。大きさの変化は下の「サイズ変更」が受け持つ＝部材とカメラの位置を残す）
    useEffect(() => {
        const container = containerRef.current; // Capture ref for cleanup
        if (!container || rendererRef.current) return;

        // シーン
        const scene = new THREE.Scene();
        scene.background = new THREE.Color(0x0a0a0f);
        sceneRef.current = scene;

        // カメラ (建物を斜め上から見下ろす)
        const camera = new THREE.PerspectiveCamera(60, 1, 0.1, 1000);
        camera.position.set(15, 12, 10); // 右手前上方から
        camera.lookAt(3.5, 1.5, -2);
        cameraRef.current = camera;

        // レンダラー
        const renderer = new THREE.WebGLRenderer({ antialias: true });
        configureRenderer(renderer, window.devicePixelRatio);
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

        // 光と環境
        addLights(scene);
        const removeEnvironment = applyEnvironment(new THREE.PMREMGenerator(renderer), scene);

        // グリッド
        const gridHelper = new THREE.GridHelper(50, 50, 0x3b82f6, 0x1a1a1f);
        (gridHelper.material as THREE.Material).depthWrite = false;
        (gridHelper.material as THREE.Material).toneMapped = false;
        scene.add(gridHelper);
        gridHelperRef.current = gridHelper;

        // 軸
        const axesHelper = new THREE.AxesHelper(5);
        (axesHelper.material as THREE.Material).toneMapped = false;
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
            mouseRef.current.x = ((event.clientX - rect.left) / rect.width) * 2 - 1;
            mouseRef.current.y = -((event.clientY - rect.top) / rect.height) * 2 + 1;

            raycasterRef.current.setFromCamera(mouseRef.current, camera);

            const targets: THREE.Object3D[] = [...memberMeshesRef.current.values(), ...boxMeshesRef.current];
            selectionRef.current?.children.forEach(child => {
                if (child.userData.memberId) targets.push(child);
            });

            const intersect = raycasterRef.current.intersectObjects(targets, false)[0];
            const memberId: string | undefined = intersect && (
                intersect.object.userData.isInstanced && intersect.instanceId !== undefined
                    ? intersect.object.userData.memberIds[intersect.instanceId]
                    : intersect.object.userData.memberId);

            clearSelection();
            if (memberId) selectMember(memberId);
        };

        renderer.domElement.addEventListener('click', handleClick);

        // シーン初期化完了をマーク
        setSceneReady(true);

        return () => {
            renderer.domElement.removeEventListener('click', handleClick);
            if (animationIdRef.current) {
                cancelAnimationFrame(animationIdRef.current);
            }

            removeEnvironment();

            // 重要: WebGLコンテキストの明示的な破棄
            // コンテキスト制限（通常16個）に達しないように必ず解放する
            renderer.dispose();
            renderer.forceContextLoss();

            // DOMからキャンバスを削除
            if (container && renderer.domElement && container.contains(renderer.domElement)) {
                container.removeChild(renderer.domElement);
            }

            // シーン内の全オブジェクトを破棄
            disposeObject(scene);
            scene.clear();

            CanvasRegistry.disposeThree();
            rendererRef.current = null;
            setSceneReady(false);
        };
    }, [selectMember, clearSelection]);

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
    }, [width, height, sceneReady]);

    // 実質形状（SFCGAL）の部材を 1 つのメッシュにする（座標は実質形状が持っている）
    const createEffectiveMesh = useCallback((member: Member, shape: THREE.BufferGeometry): THREE.Mesh => {
        const geometry = shape.clone();
        geometry.rotateX(-Math.PI / 2);
        const material = new THREE.MeshStandardMaterial({
            color: memberColor(member),
            roughness: 0.9,
            metalness: 0,
            side: THREE.DoubleSide,
            depthWrite: true,
        });
        const mesh = new THREE.Mesh(geometry, material);
        mesh.userData = { memberId: member.id, type: member.type };
        return mesh;
    }, []);

    // カメラフィット関数
    const fitCamera = useCallback(() => {
        if (!sceneRef.current || !controlsRef.current || !cameraRef.current) return;

        // ワールド行列更新
        sceneRef.current.updateMatrixWorld(true);

        const box = new THREE.Box3();

        // Individual Meshes
        memberMeshesRef.current.forEach(mesh => box.expandByObject(mesh));

        // 箱の部材
        boxesRef.current.forEach(({ box: member }) => {
            box.expandByPoint(member.center.clone().addScaledVector(member.size, 0.5));
            box.expandByPoint(member.center.clone().addScaledVector(member.size, -0.5));
        });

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
            console.log(`[3D] Manual Fit: Center(${center.toArray()}) Size(${size.toArray()}) Members: ${memberMeshesRef.current.size + boxesRef.current.size}`);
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
        const material = new THREE.SpriteMaterial({ map: texture, depthTest: false, depthWrite: false, toneMapped: false });
        const sprite = new THREE.Sprite(material);

        // スケール調整 (文字サイズ)
        const scale = 2.0;
        sprite.scale.set(scale * (canvas.width / canvas.height), scale, 1);

        return sprite;
    };

    // 選んだ部材を半透明で重ねる（箱の部材は、まとめ描きの側の 1 本を隠す）。部材は作り直さない
    const applySelection = useCallback(() => {
        const scene = sceneRef.current;
        if (!scene) return;
        const selected = useProjectStore.getState().selectedMemberIds;

        memberMeshesRef.current.forEach((mesh, memberId) => {
            const material = mesh.material as THREE.MeshStandardMaterial;
            const isSelected = selected.includes(memberId);
            if (material.transparent !== isSelected) {
                material.transparent = isSelected;
                material.needsUpdate = true;
            }
            material.opacity = isSelected ? 0.75 : 1;
            material.emissive.setHex(isSelected ? 0xffffff : 0x000000);
            material.emissiveIntensity = isSelected ? 0.25 : 0;
        });

        hiddenBoxIdsRef.current.forEach(id => {
            const entry = boxesRef.current.get(id);
            if (entry) setInstanceHidden(entry.mesh, entry.index, entry.box, false);
        });
        if (selectionRef.current) {
            scene.remove(selectionRef.current);
            disposeObject(selectionRef.current);
            selectionRef.current = null;
        }
        const picked = selected.flatMap(id => boxesRef.current.get(id) ?? []);
        picked.forEach(({ mesh, index, box }) => setInstanceHidden(mesh, index, box, true));
        hiddenBoxIdsRef.current = picked.map(({ box }) => box.id);
        if (picked.length > 0) {
            selectionRef.current = buildSelection(picked.map(({ box }) => box));
            scene.add(selectionRef.current);
        }
    }, []);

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

        // 箱の部材の後片付け
        [...boxMeshesRef.current, ...boxExtrasRef.current].forEach(object => {
            scene.remove(object);
            disposeObject(object);
        });
        boxMeshesRef.current = [];
        boxExtrasRef.current = [];
        boxesRef.current.clear();
        hiddenBoxIdsRef.current = [];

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

        const boxes: MemberBox[] = [];

        // 部材振り分け & Bounding Box計算
        targetFloors.forEach(floor => {
            floor.members.forEach(m => {
                if (hiddenTypes?.includes(m.type)) return;

                // Bounding Box Update
                if (m.pos_x < minX) minX = m.pos_x;
                if (m.pos_x + (m.width || 0) > maxX) maxX = m.pos_x + (m.width || 0);
                if (m.pos_y < minY) minY = m.pos_y;
                if (m.pos_y + (m.depth || 0) > maxY) maxY = m.pos_y + (m.depth || 0);

                // 実質形状がある部材だけ 1 つずつ、ほかは箱のまとめ描き
                const shape = showEffectiveGeometry ? netGeometries.get(m.id) : undefined;
                if (shape) {
                    const mesh = createEffectiveMesh(m, shape);
                    scene.add(mesh);
                    memberMeshesRef.current.set(m.id, mesh);
                } else {
                    boxes.push(toMemberBox(m, floor.elevation || 0));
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


        // 2. 箱の部材: 層ごとのまとめ描き＋全部材の辺の線 1 本＋開口の印
        const byId = new Map(boxes.map(box => [box.id, box]));
        boxMeshesRef.current = buildBoxMeshes(boxes);
        boxMeshesRef.current.forEach(mesh => {
            (mesh.userData.memberIds as string[]).forEach((id, index) => {
                boxesRef.current.set(id, { box: byId.get(id)!, mesh, index });
            });
        });
        const edges = buildEdgeLines(boxes);
        if (edges) boxExtrasRef.current.push(edges);
        if (!showEffectiveGeometry) boxExtrasRef.current.push(buildOpenings(boxes));
        [...boxMeshesRef.current, ...boxExtrasRef.current].forEach(object => scene.add(object));
        if (gridHelperRef.current) gridHelperRef.current.position.y = gridLevel(boxes);
        applySelection();

        // 3. Render Grids（基準面 Y=0.05 に描画）
        targetFloors.forEach(floor => {
            if (floor.grids && floor.grids.length > 0) {
                floor.grids.forEach(g => {
                    const material = new THREE.LineBasicMaterial({
                        color: 0x00ffff,
                        transparent: true,
                        opacity: 0.3,
                        toneMapped: false,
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
        if (shouldFitCameraRef.current && (memberMeshesRef.current.size > 0 || boxesRef.current.size > 0)) {
            setTimeout(fitCamera, 100);
            shouldFitCameraRef.current = false;
        }
    }, [sceneReady, currentProject, currentFloorId, createEffectiveMesh, applySelection, fitCamera, showAllFloors, visibleFloorIds, hiddenTypes, showEffectiveGeometry, netGeometries]);

    // 選択状態が変わったら、選んだ部材の見え方だけを変える
    useEffect(() => {
        applySelection();
    }, [selectedMemberIds, applySelection]);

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
