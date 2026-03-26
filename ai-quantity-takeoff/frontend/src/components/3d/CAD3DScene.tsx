/**
 * CAD3DScene - 3D CADシーンコンポーネント
 * React Three Fiberを使用して3Dシーンを構築
 * 柱、梁、壁、スラブを表示
 */

'use client';

import { Canvas } from '@react-three/fiber';
import { OrbitControls, Environment } from '@react-three/drei';
import Column3D from './Column3D';
import Beam3D from './Beam3D';
import Wall3D from './Wall3D';
import Slab3D from './Slab3D';
import type { Object3D } from '@/types/3d';

interface CAD3DSceneProps {
    objects: Object3D[];
    selectedId?: string;
    onObjectClick: (id: string) => void;
    className?: string;
}

export default function CAD3DScene({
    objects,
    selectedId,
    onObjectClick,
    className = ''
}: CAD3DSceneProps) {
    // オブジェクトの中心を計算
    const calculateCenter = () => {
        if (objects.length === 0) return [0, 0, 0] as [number, number, number];

        let minX = Infinity, maxX = -Infinity;
        let minY = Infinity, maxY = -Infinity;
        let minZ = Infinity, maxZ = -Infinity;

        objects.forEach(obj => {
            if (obj.type === 'column') {
                const x = obj.position[0];
                const y = obj.position[1];
                const z = obj.position[2];
                const height = obj.height || 3;

                minX = Math.min(minX, x);
                maxX = Math.max(maxX, x);
                minY = Math.min(minY, y);
                maxY = Math.max(maxY, y + height);
                minZ = Math.min(minZ, z);
                maxZ = Math.max(maxZ, z);
            } else if (obj.type === 'beam') {
                const x1 = obj.start[0];
                const y1 = obj.start[1];
                const z1 = obj.start[2];
                const x2 = obj.end[0];
                const y2 = obj.end[1];
                const z2 = obj.end[2];

                minX = Math.min(minX, x1, x2);
                maxX = Math.max(maxX, x1, x2);
                minY = Math.min(minY, y1, y2);
                maxY = Math.max(maxY, y1, y2);
                minZ = Math.min(minZ, z1, z2);
                maxZ = Math.max(maxZ, z1, z2);
            } else if (obj.type === 'wall') {
                const x = obj.position[0];
                const y = obj.position[1];
                const z = obj.position[2];
                const height = obj.height || 3;

                minX = Math.min(minX, x);
                maxX = Math.max(maxX, x);
                minY = Math.min(minY, y);
                maxY = Math.max(maxY, y + height);
                minZ = Math.min(minZ, z);
                maxZ = Math.max(maxZ, z);
            }
        });

        return [
            (minX + maxX) / 2,
            (minY + maxY) / 2,
            (minZ + maxZ) / 2
        ] as [number, number, number];
    };

    const center = calculateCenter();

    return (
        <div className={`w-full h-full ${className}`}>
            <Canvas
                camera={{ position: [10, 5, 10], fov: 60 }}
                shadows
                gl={{ antialias: true }}
            >
                {/* ライト */}
                <ambientLight intensity={0.5} />
                <directionalLight
                    position={[10, 10, 5]}
                    intensity={1}
                    castShadow
                    shadow-mapSize-width={2048}
                    shadow-mapSize-height={2048}
                    shadow-camera-far={50}
                    shadow-camera-left={-10}
                    shadow-camera-right={10}
                    shadow-camera-top={10}
                    shadow-camera-bottom={-10}
                />
                <pointLight position={[-10, 10, -10]} intensity={0.5} />

                {/* オブジェクト */}
                {objects.map((obj) => {
                    switch (obj.type) {
                        case 'column':
                            return (
                                <Column3D
                                    key={obj.id}
                                    id={obj.id}
                                    position={obj.position}
                                    width={obj.width}
                                    height={obj.height}
                                    depth={obj.depth}
                                    confidence={obj.confidence}
                                    selected={obj.id === selectedId}
                                    onClick={onObjectClick}
                                />
                            );
                        case 'beam':
                            return (
                                <Beam3D
                                    key={obj.id}
                                    id={obj.id}
                                    start={obj.start}
                                    end={obj.end}
                                    width={obj.width}
                                    height={obj.height}
                                    confidence={obj.confidence}
                                    selected={obj.id === selectedId}
                                    onClick={onObjectClick}
                                />
                            );
                        case 'wall':
                            return (
                                <Wall3D
                                    key={obj.id}
                                    id={obj.id}
                                    position={obj.position}
                                    vertices={obj.vertices}
                                    height={obj.height}
                                    thickness={obj.thickness}
                                    confidence={obj.confidence}
                                    selected={obj.id === selectedId}
                                    onClick={onObjectClick}
                                />
                            );
                        case 'slab':
                            return (
                                <Slab3D
                                    key={obj.id}
                                    id={obj.id}
                                    position={obj.position}
                                    vertices={obj.vertices}
                                    thickness={obj.thickness}
                                    confidence={obj.confidence}
                                    selected={obj.id === selectedId}
                                    onClick={onObjectClick}
                                />
                            );
                        default:
                            return null;
                    }
                })}

                {/* カメラコントロール */}
                <OrbitControls
                    target={center}
                    enableDamping
                    dampingFactor={0.05}
                    minDistance={5}
                    maxDistance={50}
                    maxPolarAngle={Math.PI / 2}
                    enablePan={true}
                    enableZoom={true}
                    enableRotate={true}
                />

                {/* 環境マップ */}
                <Environment preset="city" />
            </Canvas>
        </div>
    );
}
