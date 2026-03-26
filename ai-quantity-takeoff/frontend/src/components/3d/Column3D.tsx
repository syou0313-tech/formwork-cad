/**
 * Column3D - 柱の3Dコンポーネント
 * React Three Fiberを使用して柱を3D表示
 */

import { useRef } from 'react';
import { Mesh, BoxGeometry, EdgesGeometry } from 'three';
import { getConfidenceColor, getConfidenceOpacity } from '@/utils/3dUtils';

interface Column3DProps {
    id: string;
    position: [number, number, number];
    width: number;
    height: number;
    depth: number;
    confidence: number;
    selected?: boolean;
    onClick?: (id: string) => void;
}

export default function Column3D({
    id,
    position,
    width,
    height,
    depth,
    confidence,
    selected = false,
    onClick
}: Column3DProps) {
    const meshRef = useRef<Mesh>(null);
    const color = getConfidenceColor(confidence);
    const opacity = getConfidenceOpacity(confidence);

    return (
        <group position={[position[0], position[1] + height / 2, position[2]]}>
            {/* メインメッシュ */}
            <mesh
                ref={meshRef}
                onClick={() => onClick?.(id)}
                castShadow
                receiveShadow
            >
                <boxGeometry args={[width, height, depth]} />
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
                <edgesGeometry args={[new BoxGeometry(width, height, depth)]} />
                <lineBasicMaterial
                    color={selected ? '#ffffff' : '#000000'}
                    linewidth={selected ? 2 : 1}
                />
            </lineSegments>
        </group>
    );
}
