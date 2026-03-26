/**
 * Beam3D - 梁の3Dコンポーネント
 * React Three Fiberを使用して梁を3D表示
 */

import { useRef, useMemo } from 'react';
import { Mesh, BoxGeometry, EdgesGeometry, Vector3 } from 'three';
import { getConfidenceColor, getConfidenceOpacity } from '@/utils/3dUtils';

interface Beam3DProps {
    id: string;
    start: [number, number, number];
    end: [number, number, number];
    width: number;
    height: number;
    confidence: number;
    selected?: boolean;
    onClick?: (id: string) => void;
}

export default function Beam3D({
    id,
    start,
    end,
    width,
    height,
    confidence,
    selected = false,
    onClick
}: Beam3DProps) {
    const meshRef = useRef<Mesh>(null);
    const color = getConfidenceColor(confidence);
    const opacity = getConfidenceOpacity(confidence);

    // 梁の位置、長さ、回転を計算
    const { position, length, rotation } = useMemo(() => {
        const startVec = new Vector3(...start);
        const endVec = new Vector3(...end);
        const direction = endVec.clone().sub(startVec);
        const length = direction.length();
        const position = startVec.clone().add(endVec).multiplyScalar(0.5);

        // 回転を計算（Y軸方向がデフォルト）
        const up = new Vector3(0, 1, 0);
        const axis = up.clone().cross(direction.normalize());
        const angle = Math.acos(up.dot(direction.normalize()));

        return {
            position: [position.x, position.y, position.z] as [number, number, number],
            length,
            rotation: [axis.x * angle, axis.y * angle, axis.z * angle] as [number, number, number]
        };
    }, [start, end]);

    return (
        <group position={position} rotation={rotation}>
            {/* メインメッシュ */}
            <mesh
                ref={meshRef}
                onClick={() => onClick?.(id)}
                castShadow
                receiveShadow
            >
                <boxGeometry args={[width, length, height]} />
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
            <lineSegments>
                <edgesGeometry args={[new BoxGeometry(width, length, height)]} />
                <lineBasicMaterial
                    color={selected ? '#ffffff' : '#000000'}
                    linewidth={selected ? 2 : 1}
                />
            </lineSegments>
        </group>
    );
}
