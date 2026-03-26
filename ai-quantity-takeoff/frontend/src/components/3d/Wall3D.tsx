/**
 * Wall3D - 壁の3Dコンポーネント
 * React Three Fiberを使用して壁を3D表示
 * ExtrudeGeometryを使用してポリゴンを押し出し
 */

import { useRef, useMemo } from 'react';
import { Mesh, Shape, ExtrudeGeometry, EdgesGeometry } from 'three';
import { getConfidenceColor, getConfidenceOpacity } from '@/utils/3dUtils';

interface Wall3DProps {
    id: string;
    position: [number, number, number];
    vertices: [number, number, number][];
    height: number;
    thickness: number;
    confidence: number;
    selected?: boolean;
    onClick?: (id: string) => void;
}

export default function Wall3D({
    id,
    position,
    vertices,
    height,
    thickness,
    confidence,
    selected = false,
    onClick
}: Wall3DProps) {
    const meshRef = useRef<Mesh>(null);
    const color = getConfidenceColor(confidence);
    const opacity = getConfidenceOpacity(confidence);

    // ポリゴンからShapeを作成し、ExtrudeGeometryで押し出し
    const geometry = useMemo(() => {
        const shape = new Shape();

        if (vertices.length > 0) {
            // 最初の頂点に移動
            shape.moveTo(vertices[0][0], vertices[0][2]);

            // 残りの頂点を線で結ぶ
            for (let i = 1; i < vertices.length; i++) {
                shape.lineTo(vertices[i][0], vertices[i][2]);
            }

            // 閉じる
            shape.closePath();
        }

        // 押し出し設定
        const extrudeSettings = {
            depth: height,
            bevelEnabled: false
        };

        return new ExtrudeGeometry(shape, extrudeSettings);
    }, [vertices, height]);

    return (
        <group position={position}>
            {/* メインメッシュ */}
            <mesh
                ref={meshRef}
                geometry={geometry}
                onClick={() => onClick?.(id)}
                castShadow
                receiveShadow
                rotation={[-Math.PI / 2, 0, 0]} // XZ平面からXY平面に回転
            >
                <meshStandardMaterial
                    color={color}
                    transparent
                    opacity={selected ? 1.0 : opacity}
                    emissive={selected ? color : '#000000'}
                    emissiveIntensity={selected ? 0.3 : 0}
                    roughness={0.5}
                    metalness={0.1}
                />
            </mesh>

            {/* エッジ（輪郭線） */}
            <lineSegments rotation={[-Math.PI / 2, 0, 0]}>
                <edgesGeometry args={[geometry]} />
                <lineBasicMaterial
                    color={selected ? '#ffffff' : '#000000'}
                    linewidth={selected ? 2 : 1}
                />
            </lineSegments>
        </group>
    );
}
