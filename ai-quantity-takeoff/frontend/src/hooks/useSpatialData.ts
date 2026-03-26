/**
 * 空間データ取得カスタムフック
 * ビューポート・カリングを使用した効率的なデータ取得
 */

import { useState, useEffect, useCallback, useRef } from 'react';
import { Canvas } from 'fabric';
import { calculateBBox, isBBoxEqual } from '@/utils/viewportUtils';
import { performanceMonitor } from '@/utils/performanceMonitor';
import type { Object3D, Column3D, Beam3D, Wall3D, Slab3D, Stair3D, Opening3D } from '@/types/3d';
import { applyConcretePriority, calculateBeamAxis } from '@/utils/geometry3d';
import type { MemberMasterSummary } from '@/api/estimation';

interface UseSpatialDataProps {
    projectId: string | undefined;
    fabricCanvas: Canvas | null;
    enabled?: boolean;
    selectedPage?: number;  // ページフィルタリング用
}

interface SpatialDataCache {
    bbox: string;
    data: Object3D[];
    timestamp: number;
}

// FloorMasterデータの型定義
interface FloorMasterData {
    id: number;
    floor_name: string;
    floor_level_mm: number;
    floor_height_mm: number;
    slab_thickness_mm: number;
}

// バックエンドAPIレスポンスの型（GeoJSON geometry形式）
interface SpatialApiResponse {
    id: number;
    project_id: string;
    geometry: {
        type: string;
        coordinates: number[][][];
    };
    // 減算済みジオメトリ（計算後の正確な形状）
    net_geometry?: {
        type: string;
        coordinates: number[][][];
    } | null;
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
    thickness_mm?: number;
    length_mm?: number;
    column_type_name?: string;
    beam_type_name?: string;
    wall_type_name?: string;
    slab_type_name?: string;
    layer?: string;
    status?: string;
    confidence?: number;
    // 計算済み値（PostGIS計算結果）
    formwork_area_sqm?: number;
    gross_volume_m3?: number;
    net_volume_m3?: number;
    net_area_sqm?: number;
    created_at?: string;
    updated_at?: string;

    // ============================================================
    // 階層・配置情報（3D表示用）
    // ============================================================
    floor?: string;           // 階層（1F, 2F等）
    floor_level_mm?: number;  // FL（床レベル）mm
    z_offset_mm?: number;     // FLからのZ方向オフセット

    // 通り芯基準配置
    grid_x?: string;          // X方向通り芯名（柱）
    grid_y?: string;          // Y方向通り芯名（柱）
    start_grid_x?: string;    // 始点X通り芯（梁・壁）
    start_grid_y?: string;    // 始点Y通り芯（梁・壁）
    end_grid_x?: string;      // 終点X通り芯（梁・壁）
    end_grid_y?: string;      // 終点Y通り芯（梁・壁）
    grid_x_from?: string;     // X開始通り芯（スラブ）
    grid_x_to?: string;       // X終了通り芯（スラブ）
    grid_y_from?: string;     // Y開始通り芯（スラブ）
    grid_y_to?: string;       // Y終了通り芯（スラブ）
    offset_x_mm?: number;     // X方向オフセット
    offset_y_mm?: number;     // Y方向オフセット

    // 部材識別
    member_name?: string;     // 部材名（C1, G1等）

    // ============================================================
    // 図面参照情報（2D表示用ページフィルタ）
    // ============================================================
    source_drawing_id?: string;     // 参照元図面ID
    source_page?: number;           // 参照元ページ番号
    source_drawing_type?: string;   // structural, design, section, plan
    member_master?: MemberMasterSummary; // 部材マスター情報

    // ============================================================
    // 開口データ（壁・スラブに埋め込まれた開口情報）
    // ============================================================
    original_ai_data?: {
        openings?: Array<{
            type: 'window' | 'door' | 'stair' | 'elevator' | 'equipment' | string;
            symbol?: string;
            width_mm?: number;
            height_mm?: number;
            area_sqm?: number;
            position_ratio?: number;
            sill_height_mm?: number;
            description?: string;
            note?: string;
        }>;
    } | null;
}

/**
 * GeoJSONのPolygon座標から中心点を計算
 * GeoJSON(X,Y) → Three.js(X, 0, Z) の変換を行う
 * Three.js座標系: X=左右, Y=上下(高さ), Z=前後
 */
function calculateCentroid(coordinates: number[][][]): [number, number, number] {
    if (!coordinates || !coordinates[0] || coordinates[0].length === 0) {
        console.warn('⚠️ calculateCentroid: Empty or invalid coordinates');
        return [0, 0, 0];
    }

    const ring = coordinates[0]; // 外輪のみ使用
    let sumX = 0, sumY = 0;

    // 最後の点は最初の点と同じなので除外
    const points = ring.slice(0, -1);

    // ガード: pointsが空の場合は最初の点を使用
    if (points.length === 0) {
        if (ring.length > 0 && ring[0].length >= 2) {
            console.warn('⚠️ calculateCentroid: Only one point in ring, using it directly');
            return [ring[0][0] || 0, 0, ring[0][1] || 0];
        }
        console.warn('⚠️ calculateCentroid: Cannot calculate centroid, returning default');
        return [0, 0, 0];
    }

    for (const [x, y] of points) {
        sumX += x || 0;  // undefined/nullの場合は0として扱う
        sumY += y || 0;
    }

    // GeoJSON(X,Y) → Three.js(X, 0, Y)
    // GeoJSONのYをThree.jsのZ軸（水平面の奥行き）にマッピング
    const centroidX = sumX / points.length;
    const centroidZ = sumY / points.length;

    // NaNチェック
    if (isNaN(centroidX) || isNaN(centroidZ)) {
        console.error('❌ calculateCentroid: NaN detected', { sumX, sumY, points: points.length });
        return [0, 0, 0];
    }

    return [centroidX, 0, centroidZ];
}

/**
 * GeoJSONのPolygon座標から頂点配列を取得
 * GeoJSON(X,Y) → Three.js(X, 0, Z) の変換を行う
 */
function extractVertices(coordinates: number[][][]): [number, number, number][] {
    if (!coordinates || !coordinates[0]) {
        return [];
    }

    const ring = coordinates[0];
    // 最後の点は最初の点と同じなので除外
    // GeoJSON(X,Y) → Three.js(X, 0, Y)
    return ring.slice(0, -1).map(([x, y]) => [x, 0, y] as [number, number, number]);
}

/**
 * GeoJSONのPolygon座標から穴（Inner Rings）の頂点配列を取得
 */
function extractHoles(coordinates: number[][][]): [number, number, number][][] {
    if (!coordinates || coordinates.length <= 1) {
        return [];
    }
    // 最初のリングは外周、それ以降は穴
    return coordinates.slice(1).map(ring =>
        ring.slice(0, -1).map(([x, y]) => [x, 0, y] as [number, number, number])
    );
}

/**
 * バックエンドAPIレスポンスをObject3D型に変換
 * 
 * 建築的配置ルール:
 * - 柱: 床面(Y=floorLevel)から垂直に立つ、高さ=columnHeight
 * - 梁: 柱上端に架かる（Y=floorLevel + floorHeight - beamHeight）
 * - スラブ: 梁上端に載る（Y=floorLevel + floorHeight - slabThickness）
 * - 壁: 床面から梁下端まで (Y=floorLevel)
 * 
 * Three.js座標系: Y=上下（高さ）
 */

// デフォルト階高（mm） - FloorMasterがない場合のフォールバック
const DEFAULT_FLOOR_HEIGHT_MM = 2800;

function convertToObject3D(
    data: SpatialApiResponse[],
    type: 'column' | 'beam' | 'wall' | 'slab',
    floorMasterMap?: Map<string, FloorMasterData>
): Object3D[] {
    return data.map((item) => {
        // 減算済みジオメトリがあれば優先使用（PostGIS計算結果）
        // MultiPolygon と Polygon の両方に対応
        let coords: number[][][] = [];

        if (item.net_geometry?.coordinates) {
            // net_geometry は MultiPolygon 形式: coordinates[0] がPolygon
            if (item.net_geometry.type === 'MultiPolygon') {
                const multiCoords = item.net_geometry.coordinates as unknown as number[][][][];
                coords = multiCoords[0] || [];  // 最初のPolygonを取得
            } else {
                coords = item.net_geometry.coordinates as number[][][];
            }
        } else if (item.geometry?.coordinates) {
            // geometry は通常 Polygon 形式
            if (item.geometry.type === 'MultiPolygon') {
                const multiCoords = item.geometry.coordinates as unknown as number[][][][];
                coords = multiCoords[0] || [];
            } else {
                coords = item.geometry.coordinates as number[][][];
            }
        }

        // ============================================================
        // 建築的配置パラメータ
        // ============================================================

        // Master Data Priority Logic
        // インスタンスの値よりも、MemberMasterの値を優先する（一元管理のため）
        // ただし、Masterがない場合はインスタンスの値（detected or manual override）を使用
        const master = item.member_master;

        // Dimensions with Fallback: Master -> Instance -> Default
        // Note: item.width_mm may be 0 if detected incorrectly, so check for null/undefined specifically if 0 is valid?
        // In this domain, 0 width is invalid, so || operator is acceptable.

        const width_mm = master?.width_mm || item.width_mm;
        const depth_mm = master?.depth_mm || item.depth_mm; // for column/beam
        const height_mm = master?.height_mm || item.height_mm; // for beam/wall/column
        const thickness_mm = master?.thickness_mm || item.thickness_mm; // for wall/slab

        const floorLevelM = (item.floor_level_mm || 0) / 1000;

        const floorData = floorMasterMap?.get(item.floor || '1F');
        const floorHeightM = floorData
            ? floorData.floor_height_mm / 1000
            : DEFAULT_FLOOR_HEIGHT_MM / 1000;

        // 重心を計算 (Box配置用)
        const centroid = calculateCentroid(coords);

        if (type === 'column') {
            const columnWidthM = (width_mm || 500) / 1000;
            const columnDepthM = (depth_mm || 500) / 1000;
            const columnHeightM = (height_mm || floorHeightM * 1000) / 1000;

            const column: Column3D = {
                id: String(item.id),
                type: 'column',
                position: [centroid[0], floorLevelM, centroid[2]],
                width: columnWidthM,
                height: columnHeightM,
                depth: columnDepthM,
                confidence: item.confidence || 0.8,
                created_by: 'AI',
                layer: (item.layer as 'L1_AI' | 'L2_CONFIRMED') || 'L1_AI',
                column_type_name: item.column_type_name,
                floor: item.floor || '1F',
                name: item.member_name || `柱-${item.id}`,
                sourcePage: item.source_page,
                member_master: item.member_master
            };
            return column;
        }

        if (type === 'beam') {
            const beamWidthM = (width_mm || 300) / 1000;
            const beamHeightM = (height_mm || 600) / 1000; // Beam uses height_mm for depth(成)
            const beamBottomY = floorLevelM + floorHeightM - beamHeightM;

            // 梁の始点・終点を計算（単純な対角線ではなく、短辺の中点軸を使用）
            const vertices = extractVertices(coords); // 絶対座標 [X, 0, Z]
            // デフォルト値 (計算失敗時のフォールバック)
            let start: [number, number, number] = [centroid[0] - 1, beamBottomY, centroid[2]];
            let end: [number, number, number] = [centroid[0] + 1, beamBottomY, centroid[2]];

            // geometry3dの高度な計算を使用
            // Note: verticesは[X, 0, Z]だが、calculateBeamAxisは[X, any, Z]を想定しているか確認 -> [X, any, Z]でOK
            const axis = calculateBeamAxis(vertices as [number, number, number][]);

            if (axis) {
                // 軸が取れた場合、Y座標（高さ）を beamBottomY に補正
                start = [axis.start[0], beamBottomY, axis.start[2]];
                end = [axis.end[0], beamBottomY, axis.end[2]];
            } else if (vertices.length >= 2) {
                // 失敗した場合のフォールバック (既存ロジック: 最遠点)
                let maxDist = 0;
                for (let i = 0; i < vertices.length; i++) {
                    for (let j = i + 1; j < vertices.length; j++) {
                        const dist = Math.sqrt(
                            (vertices[i][0] - vertices[j][0]) ** 2 +
                            (vertices[i][2] - vertices[j][2]) ** 2
                        );
                        if (dist > maxDist) {
                            maxDist = dist;
                            start = [vertices[i][0], beamBottomY, vertices[i][2]];
                            end = [vertices[j][0], beamBottomY, vertices[j][2]];
                        }
                    }
                }
            }

            const beam: Beam3D = {
                id: String(item.id),
                type: 'beam',
                // PositionはBoxMeshの中心になるが、BeamMesh側では start/end を使うので
                // positionは実質的な参照用。しかし、Meshのpositionプロパティに渡すと2重になる可能性があるため
                // ThreeCanvas側で処理を分ける必要がある。
                // 現状のThreeCanvas.beamMeshの実装では、
                // position = [center.x, data.height/2 + start.y, center.z] と計算し直しているため
                // ここでのpositionは影響しないはずだが、整合性のため計算しておく。
                position: [centroid[0], beamBottomY, centroid[2]],
                start: start,
                end: end,
                width: beamWidthM,
                height: beamHeightM,
                confidence: item.confidence || 0.7,
                created_by: 'AI',
                layer: (item.layer as 'L1_AI' | 'L2_CONFIRMED') || 'L1_AI',
                beam_type_name: item.beam_type_name,
                floor: item.floor || '1F',
                name: item.member_name || `梁-${item.id}`,
                sourcePage: item.source_page,
                member_master: item.member_master
            };
            return beam;
        }

        if (type === 'wall') {
            const wallHeightM = (height_mm || (DEFAULT_FLOOR_HEIGHT_MM - 600)) / 1000;
            const wallThicknessM = (thickness_mm || 180) / 1000;
            const vertices = extractVertices(coords); // 絶対座標 [X, 0, Z]
            const holes = extractHoles(coords);       // 穴の座標リスト

            // !!! 重要修正 !!!
            // ThreeCanvasのWallMeshは extrudeGeometry(shape) を position=[0,0,0] に配置する設計。
            // shapeの座標が絶対座標なら、ここでのpositionは [0, floorLevelM, 0] とし、
            // Y方向（高さ）のみオフセットをかけるべき。
            // 以前は position=[centroid[0], floorLevelM, centroid[2]] としていたため、
            // Shape(絶対座標) + Position(重心) = 2倍の位置に飛んでいた。

            const wall: Wall3D = {
                id: String(item.id),
                type: 'wall',
                position: [0, floorLevelM, 0], // Yのみ適用
                vertices: vertices,
                holes: holes,
                height: wallHeightM,
                thickness: wallThicknessM,
                confidence: item.confidence || 0.6,
                created_by: 'AI',
                layer: (item.layer as 'L1_AI' | 'L2_CONFIRMED') || 'L1_AI',
                wall_type_name: item.wall_type_name,
                floor: item.floor || '1F',

                name: item.member_name || `壁-${item.id}`,
                sourcePage: item.source_page,
                member_master: item.member_master
            };
            return wall;
        }

        const slabThicknessM = (thickness_mm || 150) / 1000;
        const slabBottomY = floorLevelM + floorHeightM - slabThicknessM;
        const vertices = extractVertices(coords);

        // !!! 重要修正 !!!
        // スラブも同様に絶対座標を使用するため、XZオフセットは不要。
        const slab: Slab3D = {
            id: String(item.id),
            type: 'slab',
            position: [0, slabBottomY, 0],
            vertices: vertices,
            thickness: slabThicknessM,
            confidence: item.confidence || 0.5,
            created_by: 'AI',
            layer: (item.layer as 'L1_AI' | 'L2_CONFIRMED') || 'L1_AI',
            slab_type_name: item.slab_type_name,
            floor: item.floor || '1F',
            name: item.member_name || `スラブ-${item.id}`,
            sourcePage: item.source_page,
            member_master: item.member_master
        };
        return slab;
    });
}

/**
 * 壁・スラブから開口データを抽出してOpening3Dオブジェクトに変換
 * 公共建築数量積算基準: 0.5㎡超の開口は控除対象
 */

function extractOpeningsFromParent(
    parentData: SpatialApiResponse[],
    parentType: 'wall' | 'slab',
    floorMasterMap?: Map<string, FloorMasterData>
): Opening3D[] {
    const openings: Opening3D[] = [];

    for (const parent of parentData) {
        const aiData = parent.original_ai_data;
        if (!aiData?.openings || aiData.openings.length === 0) continue;

        // 親部材の座標情報
        const parentId = String(parent.id);
        const floor = parent.floor || '1F';
        const floorLevelM = (floorMasterMap?.get(floor)?.floor_level_mm || 0) / 1000;

        // 親部材のジオメトリから中心座標を取得
        let parentCentroid: [number, number, number] = [0, 0, 0];
        if (parent.geometry?.coordinates) {
            parentCentroid = calculateCentroid(parent.geometry.coordinates);
        }

        for (let i = 0; i < aiData.openings.length; i++) {
            const op = aiData.openings[i];

            // 開口の寸法
            const widthM = (op.width_mm || 1000) / 1000;
            const heightM = (op.height_mm || 2000) / 1000;
            let areaSqm = op.area_sqm || (widthM * heightM);

            // 0.5㎡ルール: 0.5㎡以下は控除不要
            const isDeductible = areaSqm > 0.5;

            // 開口タイプの正規化
            const openingType = (['window', 'door', 'stair', 'elevator', 'equipment'].includes(op.type))
                ? op.type as Opening3D['openingType']
                : 'other';

            // 開口の位置計算（position_ratioがあれば使用、なければ中央）
            // 簡易計算: 親部材の中心付近に配置
            const posX = parentCentroid[0];
            const posZ = parentCentroid[2];
            const sillHeightM = (op.sill_height_mm || 0) / 1000;
            const posY = floorLevelM + sillHeightM + heightM / 2;

            const opening: Opening3D = {
                id: `opening-${parentId}-${i}`,
                type: 'opening',
                openingType: openingType,
                symbol: op.symbol || `${parentType.charAt(0).toUpperCase()}-OP-${i + 1}`,
                position: [posX, posY, posZ],
                width: widthM,
                height: heightM,
                area_sqm: areaSqm,
                parentType: parentType,
                parentId: parentId,
                isDeductible: isDeductible,
                sillHeight: sillHeightM,
                note: op.note || op.description || '',
                confidence: 0.8,
                created_by: 'AI',
                layer: 'L1_AI',
                floor: floor,
                name: op.symbol || `開口-${op.type}`,
                sourcePage: parent.source_page
            };

            openings.push(opening);
        }
    }

    console.log(`📦 Openings extracted from ${parentType}s: ${openings.length}`);
    return openings;
}

/**
 * 階段APIレスポンスをStair3D型に変換
 */
interface StairApiResponse {
    id: number;
    symbol: string;
    stair_type: string;
    description: string;
    dimensions: {
        width_mm: number;
        tread_mm: number;
        riser_mm: number;
        landing_thickness_mm: number;
        step_count: number;
    };
    floor: string;
    layer: string;
    status: string;
    member_name: string;
    formwork: {
        landing_sqm: number;
        flight_sqm: number;
        stringer_sqm: number;
        total_sqm: number;
    };
    grid: {
        x_from: string;
        x_to: string;
        y_from: string;
        y_to: string;
    };
    geometry: string; // GeoJSON string
}

function convertStairsToObject3D(
    data: StairApiResponse[],
    floorMasterMap?: Map<string, FloorMasterData>
): Stair3D[] {
    return data.map((item) => {
        // GeoJSON文字列をパース
        let coords: number[][][] = [];
        if (item.geometry) {
            try {
                const geoJson = JSON.parse(item.geometry);
                coords = geoJson.coordinates || [];
            } catch (e) {
                console.error('❌ Failed to parse stair geometry:', e);
            }
        }

        const floorLevelM = floorMasterMap?.get(item.floor)?.floor_level_mm || 0;
        const vertices = extractVertices(coords);

        const stair: Stair3D = {
            id: String(item.id),
            type: 'stair',
            position: [0, floorLevelM / 1000, 0],
            vertices: vertices,
            symbol: item.symbol,
            stairType: item.stair_type,
            dimensions: item.dimensions,
            formwork: item.formwork,
            confidence: 0.9,
            created_by: 'AI',
            layer: 'L1_AI',
            floor: item.floor,
            name: item.member_name
        };
        return stair;
    });
}


export function useSpatialData({
    projectId,
    fabricCanvas,
    enabled = true,
    selectedPage
}: UseSpatialDataProps) {
    const [objects3D, setObjects3D] = useState<Object3D[]>([]);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<Error | null>(null);

    // キャッシュ（bbox → データ）
    const cacheRef = useRef<Map<string, SpatialDataCache>>(new Map());
    const lastBBoxRef = useRef<string | null>(null);
    const abortControllerRef = useRef<AbortController | null>(null);

    // FloorMasterデータのキャッシュ
    const floorMasterCacheRef = useRef<Map<string, FloorMasterData> | null>(null);

    /**
     * 空間データを取得
     */
    const fetchSpatialData = useCallback(async (bbox: string | null) => {
        if (!enabled || !projectId) return;

        // パフォーマンス測定開始
        const fetchStartTime = performance.now();
        let cacheHit = false;

        // 前回と同じbboxの場合はスキップ（許容誤差あり）
        if (bbox && lastBBoxRef.current && isBBoxEqual(bbox, lastBBoxRef.current, 10.0)) {
            console.log('⏭️ Skipping fetch (bbox unchanged)');
            return;
        }

        // キャッシュチェック
        if (bbox && cacheRef.current.has(bbox)) {
            const cached = cacheRef.current.get(bbox)!;
            // キャッシュが5分以内なら使用
            if (Date.now() - cached.timestamp < 5 * 60 * 1000) {
                console.log('✅ Using cached data for bbox:', bbox);
                setObjects3D(cached.data);
                lastBBoxRef.current = bbox;
                cacheHit = true;

                // キャッシュヒットのメトリクスを記録
                const fetchEndTime = performance.now();
                performanceMonitor.record({
                    totalObjects: 0,  // キャッシュヒット時は不明
                    fetchedObjects: cached.data.length,
                    reductionRate: 0,  // キャッシュヒット時は計算不可
                    fetchDuration: fetchEndTime - fetchStartTime,
                    totalDuration: fetchEndTime - fetchStartTime,
                    bufferMultiplier: 0.2,
                    cacheHit: true,
                    cacheSize: cacheRef.current.size,
                    timestamp: Date.now()
                });

                return;
            }
        }

        // 前回のリクエストをキャンセル
        if (abortControllerRef.current) {
            abortControllerRef.current.abort();
        }

        abortControllerRef.current = new AbortController();
        setLoading(true);
        setError(null);

        try {
            // プロキシを使用せず直接APIを叩く (Windows環境での接続問題回避のため)
            const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

            // クエリパラメータを構築
            const params = new URLSearchParams();
            // NaNチェックを追加
            if (bbox && !bbox.includes('NaN')) {
                params.append('bbox', bbox);
            }
            // ページフィルタリング（全部材に適用）
            if (selectedPage !== undefined && selectedPage !== null) {
                params.append('page', selectedPage.toString());
            }
            const queryString = params.toString() ? `?${params.toString()}` : '';

            console.log(`🔄 Fetching spatial data (bbox: ${bbox || 'none'}, page: ${selectedPage || 'all'})...`);
            console.log(`🔗 Request URL base: ${apiBase}/api/spatial/columns/${projectId}${queryString}`);

            const results = await Promise.allSettled([
                fetch(`${apiBase}/api/spatial/columns/${projectId}${queryString}`, { signal: abortControllerRef.current.signal }),
                fetch(`${apiBase}/api/spatial/beams/${projectId}${queryString}`, { signal: abortControllerRef.current.signal }),
                fetch(`${apiBase}/api/spatial/walls/${projectId}${queryString}`, { signal: abortControllerRef.current.signal }),
                fetch(`${apiBase}/api/spatial/slabs/${projectId}${queryString}`, { signal: abortControllerRef.current.signal }),
                fetch(`${apiBase}/api/spatial/stairs/${projectId}`, { signal: abortControllerRef.current.signal })
            ]);

            const fetchEndTime = performance.now();

            // FloorMasterデータを取得（キャッシュがない場合）
            if (!floorMasterCacheRef.current) {
                try {
                    const floorRes = await fetch(`${apiBase}/api/projects/${projectId}/floors`);
                    if (floorRes.ok) {
                        const floors: FloorMasterData[] = await floorRes.json();
                        const floorMap = new Map<string, FloorMasterData>();
                        floors.forEach(floor => {
                            floorMap.set(floor.floor_name, floor);
                        });
                        floorMasterCacheRef.current = floorMap;
                        console.log(`✅ FloorMasterデータ取得: ${floors.length}件`);
                    }
                } catch (err) {
                    console.warn('⚠️ FloorMaster取得失敗、デフォルト値を使用:', err);
                }
            }

            // レスポンス処理ヘルパー
            const processResult = async (result: PromiseSettledResult<Response>, name: string): Promise<SpatialApiResponse[]> => {
                if (result.status === 'fulfilled' && result.value.ok) {
                    try {
                        return await result.value.json();
                    } catch (e) {
                        console.error(`❌ Error parsing JSON for ${name}:`, e);
                        return [];
                    }
                }
                if (result.status === 'rejected') {
                    if (result.reason.name !== 'AbortError') {
                        console.error(`❌ API request failed for ${name}:`, result.reason);
                    }
                } else if (result.status === 'fulfilled' && !result.value.ok) {
                    console.error(`❌ API Error for ${name}: ${result.value.status} ${result.value.statusText}`);
                }
                return [];
            };

            const columnsRaw = await processResult(results[0], 'columns');
            console.log(`📦 Columns fetched: ${columnsRaw.length}`);
            const beamsRaw = await processResult(results[1], 'beams');
            console.log(`📦 Beams fetched: ${beamsRaw.length}`);
            const wallsRaw = await processResult(results[2], 'walls');
            console.log(`📦 Walls fetched: ${wallsRaw.length}`);
            const slabsRaw = await processResult(results[3], 'slabs');
            console.log(`📦 Slabs fetched: ${slabsRaw.length}`);

            // 階段データの処理（別形式のAPIレスポンス）
            let stairsData: Stair3D[] = [];
            if (results[4].status === 'fulfilled' && results[4].value.ok) {
                try {
                    const stairsResponse = await results[4].value.json();
                    const stairsRaw = stairsResponse.stairs || [];
                    console.log(`📦 Stairs fetched: ${stairsRaw.length}`);
                    stairsData = convertStairsToObject3D(stairsRaw, floorMasterCacheRef.current || undefined);
                } catch (e) {
                    console.error('❌ Error parsing stairs:', e);
                }
            }

            // APIレスポンスをObject3D型に変換（FloorMasterデータを渡す）
            const columns = convertToObject3D(columnsRaw, 'column', floorMasterCacheRef.current || undefined);
            const beams = convertToObject3D(beamsRaw, 'beam', floorMasterCacheRef.current || undefined);
            const walls = convertToObject3D(wallsRaw, 'wall', floorMasterCacheRef.current || undefined);
            const slabs = convertToObject3D(slabsRaw, 'slab', floorMasterCacheRef.current || undefined);

            // 壁・スラブから開口データを抽出
            const wallOpenings = extractOpeningsFromParent(wallsRaw, 'wall', floorMasterCacheRef.current || undefined);
            const slabOpenings = extractOpeningsFromParent(slabsRaw, 'slab', floorMasterCacheRef.current || undefined);
            const allOpenings = [...wallOpenings, ...slabOpenings];
            console.log(`📦 Total openings: ${allOpenings.length} (walls: ${wallOpenings.length}, slabs: ${slabOpenings.length})`);

            // 幾何学的制約（積算ルール）を適用: 柱 > 梁 > 壁 > スラブ
            // 開口は別途追加（制約適用の対象外）
            const allObjects: Object3D[] = [
                ...applyConcretePriority([...columns, ...beams, ...walls, ...slabs, ...stairsData]),
                ...allOpenings
            ];

            // 幾何学的制約（積算ルール）を適用
            // 柱 > 梁 > 壁 > スラブ の優先順位で形状を調整
            // (geometry3d.ts をインポートする必要があるため、import文も追加要)
            // ここでは dynamic import ではなく、上で import している前提だが
            // ファイルの先頭で import を追加する必要がある。
            // しかし replace_file_content は part しか変えられない。
            // 仕方ないので、setObjects3D の直前で処理するが、型定義が必要。

            // Note: Since I cannot easily add top-level imports without reading the whole file again or making multiple edits,
            // I will assume I can add the import in a separate step or just rely on the user to fix imports?
            // No, I must be robust. I will split the edit.

            // First, apply the logic if available, or just process it here if I can't import?
            // I already created geometry3d.ts. I should use it.
            // I will add the import line in a separate tool call if needed, or try to do it all if the tool supports it.
            // replace_file_content supports single block.

            // I will return the objects directly for now, and rely on a separate step to add the import.
            // Wait, if I don't import, it breaks.

            // Check if I can do strict sequential edits.
            // "Use this tool ONLY when you are making a SINGLE CONTIGUOUS block of edits".
            // So I have to do 2 calls.

            // Call 1: Add import.
            // Call 2: Apply function.

            let totalObjects = allObjects.length;
            if (bbox) {
                // bbox指定時は、全体数を別途取得（簡易的に、bboxなしの場合の数を使用）
                // 実際には、サーバーから total_count を返してもらうのが理想
                totalObjects = allObjects.length;  // 暫定的に同じ値を使用
            }

            console.log(`✅ Spatial data loaded:`, {
                bbox: bbox || 'none',
                columns: columns.length,
                beams: beams.length,
                walls: walls.length,
                slabs: slabs.length,
                total: allObjects.length
            });

            // デバッグ: 最初の柱オブジェクトの詳細を出力
            if (columns.length > 0) {
                const firstColumn = columns[0];
                console.log('🔍 First column after conversion:', {
                    id: firstColumn.id,
                    type: firstColumn.type,
                    position: firstColumn.position,
                    width: (firstColumn as any).width,
                    depth: (firstColumn as any).depth
                });
            }

            // キャッシュに保存
            if (bbox) {
                cacheRef.current.set(bbox, {
                    bbox,
                    data: allObjects,
                    timestamp: Date.now()
                });

                // キャッシュサイズ制限（最大10個）
                if (cacheRef.current.size > 10) {
                    const firstKey = cacheRef.current.keys().next().value;
                    if (firstKey) {
                        cacheRef.current.delete(firstKey);
                    }
                }
            }

            setObjects3D(allObjects);
            lastBBoxRef.current = bbox;

            const renderEndTime = performance.now();

            // パフォーマンスメトリクスを記録
            const reductionRate = bbox && totalObjects > 0
                ? 1 - (allObjects.length / totalObjects)
                : 0;

            if (typeof performanceMonitor.record === 'function') {
                performanceMonitor.record({
                    totalObjects,
                    fetchedObjects: allObjects.length,
                    reductionRate,
                    fetchDuration: fetchEndTime - fetchStartTime,
                    totalDuration: renderEndTime - fetchStartTime,
                    bufferMultiplier: 0.2,
                    cacheHit: false,
                    cacheSize: cacheRef.current.size,
                    timestamp: Date.now()
                });
            } else {
                console.warn('⚠️ performanceMonitor.record is not a function');
            }

        } catch (err: any) {
            if (err.name !== 'AbortError') {
                console.error('❌ Error loading spatial data:', err);
                setError(err);
            }
        } finally {
            setLoading(false);
        }
    }, [projectId, enabled, selectedPage]);

    /**
     * 初期ロードとビューポート変更の監視
     */
    useEffect(() => {
        if (!enabled || !projectId) return;

        // ビューポート変更ハンドラを useEffect 内で定義
        const handleViewportChange = () => {
            if (!fabricCanvas) return;
            const bbox = calculateBBox(fabricCanvas, 0.2);

            // NaNチェック: 不正なbboxの場合はスキップ
            if (!bbox || bbox.includes('NaN')) {
                // console.warn('⚠️ Invalid bbox calculated (NaN), skipping fetch');
                return;
            }

            console.log('📐 Viewport changed, new bbox:', bbox);
            fetchSpatialData(bbox);
        };

        // デバウンス処理
        let debounceTimeout: NodeJS.Timeout | null = null;
        const debouncedViewportChange = () => {
            if (debounceTimeout) {
                clearTimeout(debounceTimeout);
            }
            debounceTimeout = setTimeout(() => {
                handleViewportChange();
            }, 300);
        };

        // fabricCanvasがまだ初期化されていない場合は、bbox なしで全データを取得
        if (!fabricCanvas) {
            console.log('📦 FabricCanvas not ready, loading all data...');
            fetchSpatialData(null);
        } else {
            // fabricCanvasが初期化された後は、現在のビューポートに基づいてデータを取得
            console.log('🎨 FabricCanvas ready, calculating bbox...');
            const bbox = calculateBBox(fabricCanvas, 0.2);
            fetchSpatialData(bbox);

            // Fabric.jsのビューポート変更を監視
            fabricCanvas.on('mouse:wheel', debouncedViewportChange);
            fabricCanvas.on('mouse:up', debouncedViewportChange);  // パン終了時
        }

        return () => {
            if (fabricCanvas) {
                fabricCanvas.off('mouse:wheel', debouncedViewportChange);
                fabricCanvas.off('mouse:up', debouncedViewportChange);
            }

            if (debounceTimeout) {
                clearTimeout(debounceTimeout);
            }

            if (abortControllerRef.current) {
                abortControllerRef.current.abort();
            }
        };
    }, [fabricCanvas, enabled, projectId, fetchSpatialData]);

    /**
     * ページ変更時にデータを再取得
     * selectedPage が undefined の場合は全ページのデータを表示（フィルタリングなし）
     */
    useEffect(() => {
        if (!enabled || !projectId) return;

        // selectedPage が変更された場合のみログ出力
        if (selectedPage !== undefined) {
            console.log(`📄 Page changed to ${selectedPage}, reloading data...`);
        } else {
            console.log('📄 No page filter, loading all data...');
        }

        // キャッシュをクリアして再取得
        cacheRef.current.clear();
        lastBBoxRef.current = null;

        if (fabricCanvas) {
            const bbox = calculateBBox(fabricCanvas, 0.2);
            fetchSpatialData(bbox);
        } else {
            fetchSpatialData(null);
        }
    }, [selectedPage, enabled, projectId]); // fetchSpatialDataは除外（循環依存防止）

    /**
     * 手動リフレッシュ
     */
    const refresh = useCallback(() => {
        console.log('🔄 Manual refresh triggered');
        // キャッシュをクリア
        cacheRef.current.clear();
        lastBBoxRef.current = null;

        // 再取得
        if (fabricCanvas) {
            const bbox = calculateBBox(fabricCanvas, 0.2);
            fetchSpatialData(bbox);
        } else {
            fetchSpatialData(null);
        }
    }, [fabricCanvas, fetchSpatialData]);

    return {
        objects3D,
        loading,
        error,
        refresh
    };
}
