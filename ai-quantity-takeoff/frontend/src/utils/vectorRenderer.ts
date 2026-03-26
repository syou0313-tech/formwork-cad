/**
 * PDFベクター抽出とFabric.js描画ユーティリティ
 * Phase 1のベクター抽出APIを使用して、PDFから線を抽出しキャンバスに描画
 */

import { Canvas, Line } from 'fabric';

export interface VectorData {
    id: string;
    layer_name: string;
    vector_type: string;
    stroke_width: number;
    color: number[] | string;  // 配列または JSON文字列
    geometry: {
        type: string;
        coordinates: number[][];
    } | string;  // オブジェクトまたは JSON文字列
}

/**
 * GeoJSON geometryをパース
 */
function parseGeometry(geometry: VectorData['geometry']): { type: string; coordinates: number[][] } | null {
    if (!geometry) return null;

    // 文字列の場合はパース
    if (typeof geometry === 'string') {
        try {
            return JSON.parse(geometry);
        } catch (e) {
            console.error('❌ Failed to parse geometry JSON:', e);
            return null;
        }
    }

    // オブジェクトの場合はそのまま返す
    return geometry;
}

/**
 * colorをパース（配列または文字列）
 */
function parseColor(color: VectorData['color']): number[] {
    if (!color) return [0, 0, 0];

    // 配列の場合はそのまま返す
    if (Array.isArray(color)) {
        return color;
    }

    // 文字列の場合はパース
    if (typeof color === 'string') {
        try {
            return JSON.parse(color);
        } catch (e) {
            console.error('❌ Failed to parse color JSON:', e);
            return [0, 0, 0];
        }
    }

    return [0, 0, 0];
}

/**
 * 図面からベクターを抽出
 */
export async function extractVectorsFromDrawing(
    drawingId: string,
    pageNum: number = 0,
    filterLayers: boolean = true
): Promise<{ vectors_count: number; message: string }> {
    const apiBase = ''; // プロキシを使用（next.config.mjsで設定済み）

    const response = await fetch(`${apiBase}/api/vectors/extract`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
            drawing_id: drawingId,
            page_num: pageNum,
            filter_layers: filterLayers
        })
    });

    if (!response.ok) {
        throw new Error(`ベクター抽出に失敗しました: ${response.statusText}`);
    }

    return await response.json();
}

/**
 * 図面のベクターデータを取得
 */
export async function getVectorsByDrawing(
    drawingId: string,
    layerName?: string
): Promise<{ vectors: VectorData[]; count: number }> {
    const apiBase = ''; // プロキシを使用（next.config.mjsで設定済み）

    let url = `${apiBase}/api/vectors/drawing/${drawingId}`;
    if (layerName) {
        url += `?layer_name=${encodeURIComponent(layerName)}`;
    }

    const response = await fetch(url);

    if (!response.ok) {
        throw new Error(`ベクター取得に失敗しました: ${response.statusText}`);
    }

    return await response.json();
}

/**
 * RGBカラー配列を16進数文字列に変換
 */
function rgbToHex(rgb: number[]): string {
    if (!rgb || rgb.length < 3) return '#000000';

    const r = Math.round(rgb[0] * 255);
    const g = Math.round(rgb[1] * 255);
    const b = Math.round(rgb[2] * 255);

    return `#${r.toString(16).padStart(2, '0')}${g.toString(16).padStart(2, '0')}${b.toString(16).padStart(2, '0')}`;
}

/**
 * ベクターデータをFabric.jsキャンバスに描画
 */
export function renderVectorsOnCanvas(
    canvas: Canvas,
    vectors: VectorData[],
    options?: {
        selectable?: boolean;
        evented?: boolean;
        layerId?: string;
    }
): void {
    const {
        selectable = false,
        evented = false,
        layerId = 'pdf_vectors'
    } = options || {};

    console.log(`📐 Rendering ${vectors.length} vectors on canvas...`);

    let renderedCount = 0;
    let errorCount = 0;

    vectors.forEach((vector) => {
        try {
            // geometryをパース（文字列の場合）
            const geometry = parseGeometry(vector.geometry);

            if (!geometry) {
                console.warn('⚠️ Invalid geometry:', vector);
                errorCount++;
                return;
            }

            // GeoJSON座標を取得
            const coords = geometry.coordinates;

            if (!coords || coords.length < 2) {
                console.warn('⚠️ Invalid coordinates:', vector);
                errorCount++;
                return;
            }

            // colorをパース（文字列の場合）
            const colorArray = parseColor(vector.color);
            const strokeColor = rgbToHex(colorArray);

            // LineStringの場合、複数の線分に分割
            for (let i = 0; i < coords.length - 1; i++) {
                const [x1, y1] = coords[i];
                const [x2, y2] = coords[i + 1];

                const line = new Line([x1, y1, x2, y2], {
                    stroke: strokeColor,
                    strokeWidth: vector.stroke_width || 1,
                    selectable,
                    evented,
                    // カスタムプロパティ
                    ...{
                        vectorId: vector.id,
                        layerId,
                        layerName: vector.layer_name,
                        vectorType: vector.vector_type
                    }
                });

                canvas.add(line);
            }

            renderedCount++;
        } catch (error) {
            console.error('❌ Error rendering vector:', vector, error);
            errorCount++;
        }
    });

    canvas.renderAll();
    console.log(`✅ Vectors rendered: ${renderedCount} success, ${errorCount} errors`);
}

/**
 * レイヤー名でベクターをフィルタリングして描画
 */
export async function loadAndRenderVectors(
    canvas: Canvas,
    drawingId: string,
    layerName?: string,
    options?: {
        selectable?: boolean;
        evented?: boolean;
    }
): Promise<number> {
    try {
        const { vectors, count } = await getVectorsByDrawing(drawingId, layerName);

        renderVectorsOnCanvas(canvas, vectors, {
            ...options,
            layerId: layerName || 'all_layers'
        });

        return count;
    } catch (error) {
        console.error('❌ Error loading and rendering vectors:', error);
        throw error;
    }
}
