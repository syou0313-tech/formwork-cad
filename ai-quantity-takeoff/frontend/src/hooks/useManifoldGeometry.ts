/**
 * useManifoldGeometry - Manifold-3d WASM CSGエンジン用Reactフック
 * 
 * 型枠積算のためのブーリアン演算（和・差・積）を提供
 * OriginalID保持による面の出自追跡が可能
 */

import { useEffect, useRef, useState, useCallback } from 'react';

// Manifold-3dの型定義
interface ManifoldModule {
    Manifold: {
        cube: (size: [number, number, number], center?: boolean) => ManifoldMesh;
        cylinder: (height: number, radiusLow: number, radiusHigh?: number, circularSegments?: number, center?: boolean) => ManifoldMesh;
        sphere: (radius: number, circularSegments?: number) => ManifoldMesh;
    };
    Mesh: new (options: MeshOptions) => ManifoldMeshData;
    setup: () => Promise<void>;
}

interface ManifoldMesh {
    add: (other: ManifoldMesh) => ManifoldMesh;
    subtract: (other: ManifoldMesh) => ManifoldMesh;
    intersect: (other: ManifoldMesh) => ManifoldMesh;
    getMesh: () => ManifoldMeshData;
    numVert: () => number;
    numTri: () => number;
    volume: () => number;
    surfaceArea: () => number;
    delete: () => void;
    translate: (x: number, y: number, z: number) => ManifoldMesh;
    scale: (x: number, y: number, z: number) => ManifoldMesh;
    rotate: (x: number, y: number, z: number) => ManifoldMesh;
}

interface ManifoldMeshData {
    vertProperties: Float32Array;
    triVerts: Uint32Array;
    runOriginalID?: Int32Array;
    delete: () => void;
}

interface MeshOptions {
    numProp: number;
    vertProperties: Float32Array;
    triVerts: Uint32Array;
}

// Three.js互換のジオメトリ出力
interface GeometryOutput {
    positions: Float32Array;
    indices: Uint32Array;
    originalIDs?: Int32Array;
    volume: number;
    surfaceArea: number;
}

// ブーリアン演算結果
interface CSGResult {
    geometry: GeometryOutput;
    faces: FaceInfo[];
    success: boolean;
    error?: string;
}

interface FaceInfo {
    triangleIndex: number;
    originalID: number;
    sourceType: 'target' | 'tool' | 'intersection';
}

// シングルトンインスタンス
let manifoldModule: ManifoldModule | null = null;
let initPromise: Promise<ManifoldModule> | null = null;

/**
 * Manifold WASMモジュールの初期化（シングルトン）
 */
async function initManifold(): Promise<ManifoldModule> {
    if (manifoldModule) {
        return manifoldModule;
    }

    if (initPromise) {
        return initPromise;
    }

    initPromise = (async () => {
        try {
            // Dynamic import for Next.js SSR compatibility
            // webpackIgnore: true を使用してビルド時のバンドル除外
            // @ts-ignore - manifold-3dは型定義がない
            const Module = await import(/* webpackIgnore: true */ 'manifold-3d');
            const wasm = await Module.default();
            await wasm.setup();
            manifoldModule = wasm as unknown as ManifoldModule;
            console.log('✅ Manifold-3d WASM initialized');
            return manifoldModule;
        } catch (error) {
            console.error('❌ Failed to initialize Manifold-3d:', error);
            throw error;
        }
    })();

    return initPromise;
}

/**
 * useManifoldGeometry Hook
 * 
 * 使用例:
 * ```tsx
 * const { isReady, createBox, subtract, getStats } = useManifoldGeometry();
 * 
 * if (isReady) {
 *   const wall = createBox(5000, 200, 3000); // 5m x 20cm x 3m の壁
 *   const beam = createBox(300, 600, 5000); // 梁
 *   const result = subtract(wall, beam);
 *   console.log('型枠面積:', result.geometry.surfaceArea);
 * }
 * ```
 */
export function useManifoldGeometry() {
    const [isReady, setIsReady] = useState(false);
    const [error, setError] = useState<Error | null>(null);
    const meshesRef = useRef<ManifoldMesh[]>([]);

    // 初期化
    useEffect(() => {
        let mounted = true;

        initManifold()
            .then(() => {
                if (mounted) {
                    setIsReady(true);
                }
            })
            .catch((err) => {
                if (mounted) {
                    setError(err);
                }
            });

        // クリーンアップ: 全メッシュを解放
        return () => {
            mounted = false;
            meshesRef.current.forEach((mesh) => {
                try {
                    mesh.delete();
                } catch {
                    // Already deleted
                }
            });
            meshesRef.current = [];
        };
    }, []);

    /**
     * 直方体を作成（型枠部材の基本形状）
     */
    const createBox = useCallback((
        width: number,
        height: number,
        depth: number,
        center = true
    ): ManifoldMesh | null => {
        if (!manifoldModule) return null;

        try {
            const mesh = manifoldModule.Manifold.cube([width, height, depth], center);
            meshesRef.current.push(mesh);
            return mesh;
        } catch (err) {
            console.error('Failed to create box:', err);
            return null;
        }
    }, []);

    /**
     * 円柱を作成（柱など）
     */
    const createCylinder = useCallback((
        height: number,
        radius: number,
        segments = 32,
        center = true
    ): ManifoldMesh | null => {
        if (!manifoldModule) return null;

        try {
            const mesh = manifoldModule.Manifold.cylinder(height, radius, radius, segments, center);
            meshesRef.current.push(mesh);
            return mesh;
        } catch (err) {
            console.error('Failed to create cylinder:', err);
            return null;
        }
    }, []);

    /**
     * ブーリアン差分（控除計算の核心）
     * target から tool を削り取る
     */
    const subtract = useCallback((
        target: ManifoldMesh,
        tool: ManifoldMesh
    ): CSGResult => {
        if (!manifoldModule || !target || !tool) {
            return {
                geometry: { positions: new Float32Array(), indices: new Uint32Array(), volume: 0, surfaceArea: 0 },
                faces: [],
                success: false,
                error: 'Manifold not initialized or invalid meshes'
            };
        }

        try {
            const startTime = performance.now();

            // ブーリアン演算実行
            const result = target.subtract(tool);
            meshesRef.current.push(result);

            // メッシュデータを取得
            const meshData = result.getMesh();
            const volume = result.volume();
            const surfaceArea = result.surfaceArea();

            const endTime = performance.now();
            console.log(`🔧 CSG subtract: ${(endTime - startTime).toFixed(2)}ms, Vol=${volume.toFixed(2)}, Area=${surfaceArea.toFixed(2)}`);

            // 面情報を解析
            const faces: FaceInfo[] = [];
            const originalIDs = meshData.runOriginalID;
            if (originalIDs) {
                for (let i = 0; i < originalIDs.length; i++) {
                    faces.push({
                        triangleIndex: i,
                        originalID: originalIDs[i],
                        sourceType: originalIDs[i] >= 0 ? 'target' : 'tool'
                    });
                }
            }

            return {
                geometry: {
                    positions: meshData.vertProperties,
                    indices: meshData.triVerts,
                    originalIDs: originalIDs,
                    volume,
                    surfaceArea
                },
                faces,
                success: true
            };
        } catch (err) {
            console.error('CSG subtract failed:', err);
            return {
                geometry: { positions: new Float32Array(), indices: new Uint32Array(), volume: 0, surfaceArea: 0 },
                faces: [],
                success: false,
                error: String(err)
            };
        }
    }, []);

    /**
     * ブーリアン和（結合）
     */
    const union = useCallback((
        mesh1: ManifoldMesh,
        mesh2: ManifoldMesh
    ): ManifoldMesh | null => {
        if (!manifoldModule || !mesh1 || !mesh2) return null;

        try {
            const result = mesh1.add(mesh2);
            meshesRef.current.push(result);
            return result;
        } catch (err) {
            console.error('CSG union failed:', err);
            return null;
        }
    }, []);

    /**
     * ブーリアン積（交差部分を抽出）
     */
    const intersect = useCallback((
        mesh1: ManifoldMesh,
        mesh2: ManifoldMesh
    ): ManifoldMesh | null => {
        if (!manifoldModule || !mesh1 || !mesh2) return null;

        try {
            const result = mesh1.intersect(mesh2);
            meshesRef.current.push(result);
            return result;
        } catch (err) {
            console.error('CSG intersect failed:', err);
            return null;
        }
    }, []);

    /**
     * メッシュの統計情報を取得
     */
    const getStats = useCallback((mesh: ManifoldMesh) => {
        if (!mesh) return null;

        return {
            vertices: mesh.numVert(),
            triangles: mesh.numTri(),
            volume: mesh.volume(),
            surfaceArea: mesh.surfaceArea()
        };
    }, []);

    /**
     * メッシュを明示的に解放
     */
    const dispose = useCallback((mesh: ManifoldMesh) => {
        try {
            mesh.delete();
            meshesRef.current = meshesRef.current.filter(m => m !== mesh);
        } catch {
            // Already deleted
        }
    }, []);

    /**
     * 全メッシュを解放
     */
    const disposeAll = useCallback(() => {
        meshesRef.current.forEach((mesh) => {
            try {
                mesh.delete();
            } catch {
                // Already deleted
            }
        });
        meshesRef.current = [];
    }, []);

    return {
        isReady,
        error,
        createBox,
        createCylinder,
        subtract,
        union,
        intersect,
        getStats,
        dispose,
        disposeAll
    };
}

export type { ManifoldMesh, CSGResult, GeometryOutput, FaceInfo };
