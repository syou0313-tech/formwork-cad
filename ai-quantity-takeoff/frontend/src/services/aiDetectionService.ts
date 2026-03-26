/**
 * AI部材検出サービス
 * 
 * PDFベクターからシンプルなルールベースで部材を検出
 * - 矩形パターン → 柱または壁
 * - 長い直線 → 梁
 * - 閉じた多角形 → スラブ
 */

import { VectorData } from '@/utils/vectorRenderer';

// 検出された部材
export interface DetectedElement {
    id: string;
    type: 'column' | 'beam' | 'wall' | 'slab' | 'unknown';
    confidence: number;  // 0-1
    boundingBox: {
        x: number;
        y: number;
        width: number;
        height: number;
    };
    sourceVectorIds: string[];
    layerId: 'L12_AI_DETECTED' | 'L13_CONFIRMED';  // 検出状態または確定状態
    status: 'detected' | 'confirmed' | 'rejected';
}

// 検出パラメータ
interface DetectionParams {
    /** 柱と判定する最大サイズ（mm） */
    columnMaxSize: number;
    /** 壁と判定するアスペクト比の閾値 */
    wallAspectRatio: number;
    /** 梁と判定する最小長さ（mm） */
    beamMinLength: number;
}

const DEFAULT_PARAMS: DetectionParams = {
    columnMaxSize: 1000,      // 1m以下は柱
    wallAspectRatio: 3,       // 長辺/短辺 > 3 なら壁
    beamMinLength: 1500,      // 1.5m以上の直線は梁候補
};

/**
 * ベクターの座標から境界ボックスを計算
 */
function calculateBoundingBox(coordinates: number[][]): { x: number; y: number; width: number; height: number } {
    if (!coordinates || coordinates.length === 0) {
        return { x: 0, y: 0, width: 0, height: 0 };
    }

    let minX = Infinity, minY = Infinity;
    let maxX = -Infinity, maxY = -Infinity;

    for (const [x, y] of coordinates) {
        minX = Math.min(minX, x);
        minY = Math.min(minY, y);
        maxX = Math.max(maxX, x);
        maxY = Math.max(maxY, y);
    }

    return {
        x: minX,
        y: minY,
        width: maxX - minX,
        height: maxY - minY,
    };
}

/**
 * 2点間の距離を計算
 */
function distance(p1: number[], p2: number[]): number {
    const dx = p1[0] - p2[0];
    const dy = p1[1] - p2[1];
    return Math.sqrt(dx * dx + dy * dy);
}

/**
 * 閉じた多角形かどうかを判定
 */
function isClosedPolygon(coordinates: number[][]): boolean {
    if (coordinates.length < 3) return false;
    const first = coordinates[0];
    const last = coordinates[coordinates.length - 1];
    return distance(first, last) < 10; // 10px 以内で閉じている
}

/**
 * 矩形かどうかを判定
 */
function isRectangle(coordinates: number[][]): boolean {
    if (!isClosedPolygon(coordinates)) return false;
    // 4つの角（5点、最後は始点に戻る）
    if (coordinates.length !== 5 && coordinates.length !== 4) return false;

    // 各辺が水平または垂直かチェック
    const points = coordinates.slice(0, 4);
    for (let i = 0; i < points.length; i++) {
        const p1 = points[i];
        const p2 = points[(i + 1) % points.length];
        const dx = Math.abs(p1[0] - p2[0]);
        const dy = Math.abs(p1[1] - p2[1]);
        // 水平でも垂直でもない場合は矩形ではない
        if (dx > 10 && dy > 10) return false;
    }
    return true;
}

/**
 * ベクターデータから部材を検出
 */
export function detectElements(
    vectors: VectorData[],
    params: Partial<DetectionParams> = {}
): DetectedElement[] {
    const config = { ...DEFAULT_PARAMS, ...params };
    const detected: DetectedElement[] = [];
    let idCounter = 0;

    // geometryをパース
    const parseGeometry = (geometry: VectorData['geometry']): { type: string; coordinates: number[][] } | null => {
        if (!geometry) return null;
        if (typeof geometry === 'string') {
            try {
                return JSON.parse(geometry);
            } catch {
                return null;
            }
        }
        return geometry;
    };

    for (const vector of vectors) {
        const geometry = parseGeometry(vector.geometry);
        if (!geometry?.coordinates) continue;

        const coords = geometry.coordinates;
        const bbox = calculateBoundingBox(coords);
        const aspectRatio = Math.max(bbox.width, bbox.height) / Math.max(Math.min(bbox.width, bbox.height), 1);

        // 矩形パターンの検出
        if (isRectangle(coords)) {
            const maxDim = Math.max(bbox.width, bbox.height);
            const minDim = Math.min(bbox.width, bbox.height);

            if (maxDim <= config.columnMaxSize && aspectRatio < 2) {
                // 柱（正方形に近い小さな矩形）
                detected.push({
                    id: `ai_${++idCounter}`,
                    type: 'column',
                    confidence: 0.8,
                    boundingBox: bbox,
                    sourceVectorIds: [vector.id],
                    layerId: 'L12_AI_DETECTED',
                    status: 'detected',
                });
            } else if (aspectRatio >= config.wallAspectRatio) {
                // 壁（細長い矩形）
                detected.push({
                    id: `ai_${++idCounter}`,
                    type: 'wall',
                    confidence: 0.7,
                    boundingBox: bbox,
                    sourceVectorIds: [vector.id],
                    layerId: 'L12_AI_DETECTED',
                    status: 'detected',
                });
            }
        }

        // 直線の検出（梁候補）
        if (coords.length === 2) {
            const lineLength = distance(coords[0], coords[1]);
            if (lineLength >= config.beamMinLength) {
                detected.push({
                    id: `ai_${++idCounter}`,
                    type: 'beam',
                    confidence: 0.6,
                    boundingBox: bbox,
                    sourceVectorIds: [vector.id],
                    layerId: 'L12_AI_DETECTED',
                    status: 'detected',
                });
            }
        }

        // 閉じた多角形（スラブ候補）
        if (isClosedPolygon(coords) && !isRectangle(coords) && coords.length > 4) {
            const area = bbox.width * bbox.height;
            if (area > 1000000) { // 1m² 以上
                detected.push({
                    id: `ai_${++idCounter}`,
                    type: 'slab',
                    confidence: 0.5,
                    boundingBox: bbox,
                    sourceVectorIds: [vector.id],
                    layerId: 'L12_AI_DETECTED',
                    status: 'detected',
                });
            }
        }
    }

    console.log(`🤖 AI Detection: ${detected.length} elements found from ${vectors.length} vectors`);
    return detected;
}

/**
 * 検出結果を部材タイプごとに集計
 */
export function summarizeDetection(elements: DetectedElement[]): Record<string, number> {
    const summary: Record<string, number> = {
        column: 0,
        beam: 0,
        wall: 0,
        slab: 0,
        unknown: 0,
    };

    for (const el of elements) {
        summary[el.type] = (summary[el.type] || 0) + 1;
    }

    return summary;
}
