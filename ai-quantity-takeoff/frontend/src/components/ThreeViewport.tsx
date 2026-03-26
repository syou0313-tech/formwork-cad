/**
 * Three.js 3Dビューポートコンポーネント
 * 建築図面の3D表示とFabric.jsとの同期
 */

'use client';

import React, { useRef, useEffect } from 'react';
import { Canvas } from '@react-three/fiber';
import { OrbitControls, Grid, Html } from '@react-three/drei';
import { OrthographicCamera } from 'three';
import type { Canvas as FabricCanvas } from 'fabric';
import { useCameraSync } from '@/hooks/useCameraSync';
import type { Object3D } from '@/types/3d';

// 3Dコンポーネントのインポート
import Column3D from '@/components/3d/Column3D';
import Beam3D from '@/components/3d/Beam3D';
import Wall3D from '@/components/3d/Wall3D';
import Slab3D from '@/components/3d/Slab3D';

// 問題マーカー
import {
    useProblemMarkers,
    generateMarkerMeshData,
    type Problem3DMarkerProps
} from '@/components/3d/Problem3DMarker';

export interface ThreeViewportProps {
    fabricCanvas: FabricCanvas | null;
    objects?: Object3D[];
    selectedId?: string;
    onObjectClick?: (id: string) => void;
    width?: number;
    height?: number;
    showGrid?: boolean;
    /** プロジェクトID（問題マーカー取得用） */
    projectId?: string;
    /** 問題マーカーを表示するか */
    showProblems?: boolean;
}

/**
 * 3Dシーンコンテンツ
 */
function SceneContent({
    fabricCanvas,
    objects = [],
    selectedId,
    onObjectClick,
    problemMarkers = []
}: {
    fabricCanvas: FabricCanvas | null;
    objects: Object3D[];
    selectedId?: string;
    onObjectClick?: (id: string) => void;
    problemMarkers?: Problem3DMarkerProps[];
}) {
    const cameraRef = useRef<OrthographicCamera>(null);

    // Fabric.jsとカメラを同期
    useCameraSync({
        fabricCanvas,
        threeCamera: cameraRef.current,
        enabled: true
    });

    return (
        <>
            {/* 正投影カメラ（パースなし） */}
            <orthographicCamera
                ref={cameraRef}
                position={[0, 10, 0]}  // 上から見下ろす
                zoom={1}
                near={0.1}
                far={1000}
                up={[0, 1, 0]}
            />

            {/* グリッド（床面） */}
            <Grid
                args={[100, 100]}  // 100m × 100m
                cellSize={1}       // 1mグリッド
                cellThickness={0.5}
                cellColor="#6e6e6e"
                sectionSize={10}   // 10mごとに太線
                sectionThickness={1}
                sectionColor="#9d4b4b"
                fadeDistance={100}
                fadeStrength={1}
                followCamera={false}
                infiniteGrid={false}
            />

            {/* 環境光 */}
            <ambientLight intensity={0.5} />

            {/* 指向性光（影を作る） */}
            <directionalLight
                position={[10, 10, 5]}
                intensity={1}
                castShadow
            />

            {/* 3Dオブジェクトを描画 */}
            {objects.map((obj) => {
                const isSelected = obj.id === selectedId;
                const handleClick = () => onObjectClick?.(obj.id);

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
                                selected={isSelected}
                                onClick={handleClick}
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
                                selected={isSelected}
                                onClick={handleClick}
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
                                selected={isSelected}
                                onClick={handleClick}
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
                                selected={isSelected}
                                onClick={handleClick}
                            />
                        );
                    default:
                        return null;
                }
            })}

            {/* 問題マーカー */}
            {problemMarkers.map((marker, index) => {
                const meshData = generateMarkerMeshData([marker], 0.5)[0];
                return (
                    <mesh
                        key={meshData.id}
                        position={marker.position}
                    >
                        <sphereGeometry args={[meshData.size, 16, 16]} />
                        <meshStandardMaterial
                            color={meshData.color}
                            transparent
                            opacity={0.8}
                            emissive={meshData.color}
                            emissiveIntensity={0.3}
                        />
                        {/* ラベル */}
                        <Html
                            distanceFactor={10}
                            position={[0, meshData.size + 0.5, 0]}
                            style={{
                                background: marker.severity === 'error' ? '#dc2626' : marker.severity === 'warning' ? '#ea580c' : '#3b82f6',
                                color: 'white',
                                padding: '4px 8px',
                                borderRadius: '4px',
                                fontSize: '12px',
                                whiteSpace: 'nowrap',
                                pointerEvents: 'none'
                            }}
                        >
                            {meshData.label}
                        </Html>
                    </mesh>
                );
            })}
        </>
    );
}

/**
 * Three.jsビューポートコンポーネント
 */
export default function ThreeViewport({
    fabricCanvas,
    objects = [],
    selectedId,
    onObjectClick,
    width = 800,
    height = 600,
    showGrid = true,
    projectId,
    showProblems = true
}: ThreeViewportProps) {
    // 問題マーカーを取得
    const { markers: problemMarkers, summary: problemSummary, hasProblems } = useProblemMarkers(
        projectId,
        showProblems
    );
    // オブジェクトの中心を計算
    const center = React.useMemo(() => {
        if (objects.length === 0) return [4, 0, 3.5] as [number, number, number];  // デフォルト中心

        let sumX = 0, sumY = 0, sumZ = 0;
        for (const obj of objects) {
            sumX += obj.position[0];
            sumY += obj.position[1];
            sumZ += obj.position[2];
        }
        return [
            sumX / objects.length,
            sumY / objects.length,
            sumZ / objects.length
        ] as [number, number, number];
    }, [objects]);

    return (
        <div
            className="three-viewport w-full h-full bg-gray-900"
            style={{ width, height }}
        >
            <Canvas
                shadows
                gl={{ antialias: true, alpha: true }}
                dpr={[1, 2]}  // デバイスピクセル比
                camera={{
                    position: [center[0] + 15, 15, center[2] + 15],  // オブジェクト中心から斜め上
                    fov: 50,
                    near: 0.1,
                    far: 1000
                }}
            >
                <SceneContent
                    fabricCanvas={fabricCanvas}
                    objects={objects}
                    selectedId={selectedId}
                    onObjectClick={onObjectClick}
                    problemMarkers={showProblems ? problemMarkers : []}
                />

                {/* OrbitControls（3D操作を有効化） */}
                <OrbitControls
                    enableRotate={true}
                    enableZoom={true}
                    enablePan={true}
                    target={center}  // オブジェクト中心を注視点に
                    minDistance={5}
                    maxDistance={100}
                />
            </Canvas>
        </div>
    );
}
