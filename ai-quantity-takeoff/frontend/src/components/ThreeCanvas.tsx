import React, { useMemo } from 'react';
import { Canvas, ThreeEvent, useThree } from '@react-three/fiber';
import { OrbitControls, PerspectiveCamera, Html } from '@react-three/drei';
import * as THREE from 'three';
import { RenderableItem, RenderableType } from '@/types/Renderable';

interface ThreeCanvasProps {
    items: RenderableItem[];
    onSelect?: (id: string | null) => void;
    width?: number;
    height?: number;
}

// ------------------------------------------------------------------
// Member Info Popup (Simplified to use metadata)
// ------------------------------------------------------------------
const MemberInfoPopup = ({ metadata }: { metadata: RenderableItem['metadata'] }) => {
    const { code, typeLabel, dimensions, rebar } = metadata;
    const { width, depth, height, thickness } = dimensions || {};

    // Popup Y position calculation is hard without actual object height context in metadata?
    // We can pass a prop or just Assume center? 
    // The previous code put it at `height/2 + 0.5`. 
    // Let's rely on the parent mesh to position this <Html> element at its center?
    // <Html position={[0, height / 2 + 0.5, 0]} ...>
    // We'll approximate for now or pass height from parent.
    const popupY = (height || 1) / 2 + 0.5;

    return (
        <Html position={[0, popupY, 0]} center zIndexRange={[100, 0]}>
            <div className="pointer-events-none bg-gray-900/90 text-white text-xs rounded-md shadow-2xl border border-blue-500/50 min-w-[180px] backdrop-blur-md overflow-hidden">
                {/* Header */}
                <div className="bg-blue-600/20 px-3 py-2 border-b border-blue-500/30 flex justify-between items-center">
                    <span className="font-bold text-yellow-400 text-sm">{code}</span>
                    <span className="text-[10px] text-gray-300 uppercase tracking-wider bg-gray-800 px-1.5 py-0.5 rounded">{typeLabel}</span>
                </div>

                {/* Dimensions */}
                <div className="px-3 py-2 grid grid-cols-2 gap-2 border-b border-gray-700/50">
                    {width != null && (width > 0) && (
                        <div className="flex flex-col">
                            <span className="text-[10px] text-gray-400">幅 (W)</span>
                            <span className="font-mono text-white">{Number(width).toFixed(0)}</span>
                        </div>
                    )}
                    {depth != null && (depth > 0) && (
                        <div className="flex flex-col">
                            <span className="text-[10px] text-gray-400">奥行 (D)</span>
                            <span className="font-mono text-white">{Number(depth).toFixed(0)}</span>
                        </div>
                    )}
                    {thickness != null && (thickness > 0) && (
                        <div className="flex flex-col">
                            <span className="text-[10px] text-gray-400">厚さ (T)</span>
                            <span className="font-mono text-white">{Number(thickness).toFixed(0)}</span>
                        </div>
                    )}
                </div>

                {/* Rebar Spec */}
                {rebar && (
                    <div className="px-3 py-2 bg-gray-800/30">
                        <div className="text-[10px] text-gray-400 mb-1">配筋仕様</div>
                        {typeof rebar === 'object' ? (
                            <div className="space-y-1">
                                {rebar.main && (
                                    <div className="flex justify-between items-start">
                                        <span className="text-gray-500 text-[10px]">主筋</span>
                                        <span className="text-right max-w-[120px] font-mono whitespace-pre-wrap">
                                            {typeof rebar.main === 'object' ? JSON.stringify(rebar.main) : rebar.main}
                                        </span>
                                    </div>
                                )}
                                {rebar.hoop && (
                                    <div className="flex justify-between items-start">
                                        <span className="text-gray-500 text-[10px]">帯筋</span>
                                        <span className="text-right max-w-[120px] font-mono whitespace-pre-wrap">
                                            {typeof rebar.hoop === 'object' ? JSON.stringify(rebar.hoop) : rebar.hoop}
                                        </span>
                                    </div>
                                )}
                            </div>
                        ) : (
                            <div className="break-words font-mono">{String(rebar)}</div>
                        )}
                    </div>
                )}
            </div>
        </Html>
    );
};

// ------------------------------------------------------------------
// Generic Renderer
// ------------------------------------------------------------------
const GenericMesh: React.FC<{ item: RenderableItem; onClick: (id: string, e: ThreeEvent<MouseEvent>) => void }> = ({ item, onClick }) => {
    const { geometry, position, rotation, color, opacity, selected, metadata } = item;
    const [hovered, setHover] = React.useState(false);

    const meshGeometry = useMemo(() => {
        if (geometry.type === 'box' && geometry.dimensions) {
            return new THREE.BoxGeometry(...geometry.dimensions);
        } else if (geometry.type === 'extrude' && geometry.shapeVertices) {
            const shape = new THREE.Shape();
            const verts = geometry.shapeVertices;
            if (verts.length > 0) {
                shape.moveTo(verts[0][0], verts[0][1]);
                for (let i = 1; i < verts.length; i++) {
                    shape.lineTo(verts[i][0], verts[i][1]);
                }
                shape.closePath();
            }
            if (geometry.holes) {
                geometry.holes.forEach(holeVerts => {
                    if (holeVerts.length > 0) {
                        const holePath = new THREE.Path();
                        holePath.moveTo(holeVerts[0][0], holeVerts[0][1]);
                        for (let i = 1; i < holeVerts.length; i++) {
                            holePath.lineTo(holeVerts[i][0], holeVerts[i][1]);
                        }
                        holePath.closePath();
                        shape.holes.push(holePath);
                    }
                });
            }
            return new THREE.ExtrudeGeometry(shape, {
                depth: geometry.extrusionDepth || 1.0,
                bevelEnabled: false
            });
        }
        return new THREE.BoxGeometry(1, 1, 1); // Fallback
    }, [geometry]);

    // Use a lighter/brighter color for hover
    // highlight color blending
    const displayColor = hovered ? '#ff9900' : color;

    return (
        <mesh
            position={position}
            rotation={rotation}
            onClick={(e: ThreeEvent<MouseEvent>) => { e.stopPropagation(); onClick(item.id, e); }}
            onPointerOver={(e: ThreeEvent<PointerEvent>) => { e.stopPropagation(); setHover(true); document.body.style.cursor = 'pointer'; }}
            onPointerOut={(e: ThreeEvent<PointerEvent>) => { e.stopPropagation(); setHover(false); document.body.style.cursor = 'auto'; }}
        >
            <primitive object={meshGeometry} attach="geometry" />
            <meshStandardMaterial
                color={displayColor}
                transparent
                opacity={opacity}
                side={THREE.DoubleSide}
                emissive={selected ? '#444444' : (hovered ? '#aa4400' : '#000000')}
            />
            {selected && (
                <lineSegments>
                    <edgesGeometry args={[meshGeometry]} />
                    <lineBasicMaterial color="white" linewidth={2} />
                </lineSegments>
            )}
            {(selected || hovered) && <MemberInfoPopup metadata={metadata} />}
        </mesh>
    );
};


// ------------------------------------------------------------------
// Auto Fit Camera
// ------------------------------------------------------------------
const AutoFitCamera: React.FC<{ items: RenderableItem[] }> = ({ items }) => {
    const { camera, controls } = useThree();

    // Create a hash of item IDs to detect structural changes (Add/Remove/Filter)
    // transforming simple selection changes (which only affect properties) shouldn't trigger autofit.
    const itemStructureHash = useMemo(() => items.map(i => i.id).sort().join(','), [items]);

    React.useEffect(() => {
        if (items.length === 0) return;

        const box = new THREE.Box3();
        let hasValidPoints = false;

        items.forEach(obj => {
            // Use simplified box expansion based on position
            box.expandByPoint(new THREE.Vector3(...obj.position));
            const size = 2;
            box.expandByPoint(new THREE.Vector3(obj.position[0] + size, obj.position[1] + size, obj.position[2] + size));
            box.expandByPoint(new THREE.Vector3(obj.position[0] - size, obj.position[1] - size, obj.position[2] - size));
            hasValidPoints = true;
        });

        if (!hasValidPoints) return;

        const center = box.getCenter(new THREE.Vector3());
        const boxSize = box.getSize(new THREE.Vector3());
        const maxDim = Math.max(boxSize.x, boxSize.y, boxSize.z);

        if (maxDim === 0) return;

        const fov = (camera as THREE.PerspectiveCamera).fov * (Math.PI / 180);
        let cameraZ = Math.abs(maxDim / 2 / Math.tan(fov / 2));
        cameraZ *= 2.0;

        camera.position.set(center.x + cameraZ, center.y + cameraZ, center.z + cameraZ);
        camera.lookAt(center);

        if (controls) {
            // @ts-ignore
            (controls as any).target.copy(center);
            // @ts-ignore
            (controls as any).update();
        }

    }, [itemStructureHash, camera, controls]); // Depend on ID hash, not `items`

    return null;
};

// ------------------------------------------------------------------
// Main Component
// ------------------------------------------------------------------
const ThreeCanvas: React.FC<ThreeCanvasProps> = ({ items, onSelect, width, height }) => {
    // デバッグ: アイテム数をログ出力
    React.useEffect(() => {
        console.log(`🎨 ThreeCanvas received items: ${items.length}`);
        if (items.length > 0) {
            console.log('🎨 Sample item:', items[0]);
            console.log('🎨 Position sample:', items[0].position);
        }
    }, [items]);

    return (
        <div className="w-full h-full bg-gray-900" style={{ width: width || '100%', height: height || '100%' }}>
            <Canvas shadows dpr={[1, 2]}>
                <PerspectiveCamera makeDefault position={[20, 20, 20]} fov={50} />
                <ambientLight intensity={0.8} />
                <directionalLight position={[10, 10, 5]} intensity={1.5} castShadow />
                <pointLight position={[-10, -10, -10]} intensity={0.8} />

                <AutoFitCamera items={items} />

                <group>
                    {items.map(item => (
                        <GenericMesh
                            key={item.id}
                            item={item}
                            onClick={(id) => onSelect?.(id)}
                        />
                    ))}
                </group>

                <gridHelper args={[100, 100]} position={[0, -0.01, 0]} />
                {/* デバッグ用: 原点に小さな球体を配置 */}
                <mesh position={[0, 0, 0]}>
                    <sphereGeometry args={[0.5, 16, 16]} />
                    <meshBasicMaterial color="red" wireframe />
                </mesh>
                {/* デバッグ用: 建物位置付近(6, 0, 16)にマーカー */}
                <mesh position={[6, 0, 16]}>
                    <sphereGeometry args={[1, 16, 16]} />
                    <meshBasicMaterial color="green" wireframe />
                </mesh>
                <OrbitControls makeDefault />
            </Canvas>
        </div>
    );
};

export default ThreeCanvas;
