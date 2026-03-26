/**
 * 🏗️ Spatial Object Renderer Service
 * 
 * FabricCanvasから抽出した空間オブジェクト（柱・梁・壁・床）の描画ロジック
 * 
 * @module services/spatialObjectRenderer
 */

import { Canvas, Polygon, FabricText as Text, Circle, Triangle, Group, FabricObject, Point } from 'fabric';
import { Column, Beam, Wall, Slab } from '../fabric';
import { coordinateSystem } from './CoordinateSystem';
import { Vector3 } from 'three';
import { calculatePolygonArea } from './measurementService';
import type { Object3D, Column3D, Beam3D, Wall3D, Slab3D, Stair3D } from '../types/3d';

// スケール係数（メートル→ピクセル）- 1m = 100px
const SCALE_FACTOR = 100;

// 描画順序の優先順位（低い順に描画＝高いほど前面）
const DRAW_ORDER: Record<string, number> = {
    'slab': 1,
    'stair': 2,
    'wall': 3,
    'beam': 4,
    'column': 5
};

export interface RenderOptions {
    /** AI表示の不透明度 */
    aiOpacity: number;
    /** ラベルモード: 'none' | 'hover' | 'always' */
    labelMode: 'none' | 'hover' | 'always';
    /** ラベル内容: 'name' | 'dimensions' | 'area' */
    labelContent: 'name' | 'dimensions' | 'area';
    /** 現在のツール */
    tool: string;
}

export interface RenderResult {
    /** 描画されたオブジェクト数 */
    objectCount: number;
    /** 生成されたラベルのマップ */
    labelMap: Map<string, Text>;
}

/**
 * 空間オブジェクトをソートして描画順序を決定
 */
export function sortSpatialObjects(objects: Object3D[]): Object3D[] {
    return [...objects].sort((a, b) => {
        const orderA = DRAW_ORDER[a.type] || 0;
        const orderB = DRAW_ORDER[b.type] || 0;
        return orderA - orderB;
    });
}

/**
 * 柱の描画
 */
export function renderColumn(
    canvas: Canvas,
    obj: Column3D,
    options: RenderOptions
): FabricObject | null {
    const cs = coordinateSystem;
    const pos = cs.worldToScreen(new Vector3(obj.position[0], obj.position[1], obj.position[2]));
    const width = cs.metersToPixels(obj.width);
    const depth = cs.metersToPixels(obj.depth);
    const opacity = options.aiOpacity;

    console.log(`🔍 [DEBUG] Render Column ${obj.id}: World(${obj.position[0]}, ${obj.position[2]}) -> Screen(${pos.x.toFixed(1)}, ${pos.y.toFixed(1)}) Size(${width.toFixed(1)}x${depth.toFixed(1)})`);

    const fabricObj = new Column({
        left: pos.x - width / 2,
        top: pos.y - depth / 2,
        width: width,
        height: depth,
        fill: (obj.layer === 'L2_CONFIRMED') ? `rgba(34, 197, 94, ${opacity})` : `rgba(6, 182, 212, ${opacity})`,
        stroke: (obj.layer === 'L2_CONFIRMED') ? '#16a34a' : '#0891b2',
        strokeWidth: 2,
        strokeDashArray: (obj.layer === 'L2_CONFIRMED') ? undefined : [5, 5],
        selectable: options.tool === 'select',
        evented: options.tool === 'select',
        columnId: obj.id,
        material: 'RC',
        confidence: obj.confidence
    } as any);

    return fabricObj;
}

/**
 * 梁の描画
 */
export function renderBeam(
    canvas: Canvas,
    obj: Beam3D,
    options: RenderOptions
): FabricObject | null {
    const cs = coordinateSystem;
    const sPos = cs.worldToScreen(new Vector3(obj.start[0], obj.start[1], obj.start[2]));
    const ePos = cs.worldToScreen(new Vector3(obj.end[0], obj.end[1], obj.end[2]));

    const dx = ePos.x - sPos.x;
    const dy = ePos.y - sPos.y;
    const length = Math.sqrt(dx * dx + dy * dy);
    const angle = Math.atan2(dy, dx) * (180 / Math.PI);
    const width = cs.metersToPixels(obj.width);
    const opacity = options.aiOpacity;

    const fabricObj = new Beam({
        left: sPos.x,
        top: sPos.y - width / 2,
        width: length,
        height: width,
        fill: (obj.layer === 'L2_CONFIRMED') ? `rgba(234, 179, 8, ${opacity})` : `rgba(6, 182, 212, ${opacity})`,
        stroke: (obj.layer === 'L2_CONFIRMED') ? '#ca8a04' : '#0891b2',
        strokeDashArray: (obj.layer === 'L2_CONFIRMED') ? undefined : [5, 5],
        strokeWidth: 2,
        angle: angle,
        originX: 'left',
        originY: 'center',
        selectable: options.tool === 'select',
        evented: options.tool === 'select',
        beamId: obj.id,
        material: 'RC',
        confidence: obj.confidence
    } as any);

    return fabricObj;
}

/**
 * 壁の描画
 */
export function renderWall(
    canvas: Canvas,
    obj: Wall3D,
    options: RenderOptions
): FabricObject | null {
    if (!obj.vertices || obj.vertices.length < 3) return null;

    const cs = coordinateSystem;
    const points = obj.vertices.map((v: [number, number, number]) => {
        const p = cs.worldToScreen(new Vector3(v[0], v[1], v[2]));
        return new Point(p.x, p.y);
    });
    const opacity = options.aiOpacity;

    const fabricObj = new Wall(points, {
        fill: (obj.layer === 'L2_CONFIRMED') ? `rgba(59, 130, 246, ${opacity})` : `rgba(6, 182, 212, ${opacity})`,
        stroke: (obj.layer === 'L2_CONFIRMED') ? '#2563eb' : '#0891b2',
        strokeDashArray: (obj.layer === 'L2_CONFIRMED') ? undefined : [5, 5],
        strokeWidth: 2,
        selectable: options.tool === 'select',
        evented: options.tool === 'select',
        wallId: obj.id,
        material: 'RC',
        thickness_mm: 180,
        confidence: obj.confidence
    } as any);

    return fabricObj;
}

/**
 * スラブの描画
 */
export function renderSlab(
    canvas: Canvas,
    obj: Slab3D,
    options: RenderOptions
): FabricObject | null {
    if (!obj.vertices || obj.vertices.length < 3) return null;

    const cs = coordinateSystem;
    const points = obj.vertices.map((v: [number, number, number]) => {
        const p = cs.worldToScreen(new Vector3(v[0], v[1], v[2]));
        return new Point(p.x, p.y);
    });
    const opacity = options.aiOpacity;

    const fabricObj = new Slab(points, {
        fill: `rgba(107, 114, 128, ${opacity})`,
        stroke: '#4b5563',
        strokeWidth: 2,
        selectable: options.tool === 'select',
        evented: options.tool === 'select',
        slabId: obj.id,
        material: 'RC',
        thickness_mm: 150,
        confidence: obj.confidence
    } as any);

    return fabricObj;
}

/**
 * 階段の描画
 */
export function renderStair(
    canvas: Canvas,
    obj: Stair3D,
    options: RenderOptions
): FabricObject | null {
    if (!obj.vertices || obj.vertices.length < 3) return null;

    const cs = coordinateSystem;
    const points = obj.vertices.map((v: [number, number, number]) => {
        const p = cs.worldToScreen(new Vector3(v[0], v[1], v[2]));
        return new Point(p.x, p.y);
    });
    const opacity = options.aiOpacity;

    const fabricObj = new Polygon(points, {
        fill: `rgba(168, 85, 247, ${opacity})`,
        stroke: '#9333ea',
        strokeWidth: 2,
        strokeDashArray: [5, 5],
        selectable: options.tool === 'select',
        evented: options.tool === 'select',
    } as any);

    (fabricObj as any).stairId = obj.id;
    (fabricObj as any).material = 'RC';
    (fabricObj as any).confidence = obj.confidence;

    return fabricObj;
}

/**
 * スマートラベルを生成
 */
export function createSmartLabel(
    obj: Object3D,
    fabricObj: FabricObject,
    options: RenderOptions
): Text | null {
    if (options.labelMode === 'none') return null;

    let textContent = '';
    switch (options.labelContent) {
        case 'name':
            textContent = obj.id.split('-')[0].toUpperCase();
            break;
        case 'dimensions':
            if (obj.type === 'column') {
                const col = obj as Column3D;
                textContent = `${Math.round(col.width * 1000)}x${Math.round(col.depth * 1000)}`;
            } else if (obj.type === 'beam') {
                const beam = obj as Beam3D;
                textContent = `W${Math.round(beam.width * 1000)}`;
            } else if ((obj.type === 'wall' || obj.type === 'slab') && 'thickness' in obj) {
                textContent = `t${Math.round((obj as any).thickness * 1000)}`;
            } else if (obj.type === 'stair') {
                textContent = (obj as Stair3D).symbol || 'ST';
            }
            break;
        case 'area':
            let area = 0;
            if ('width' in obj && 'depth' in obj) {
                area = (obj as any).width * (obj as any).depth;
            } else if ('vertices' in obj && (obj as any).vertices) {
                const vertices = (obj as any).vertices as [number, number, number][];
                const points = vertices.map(([x, , z]: [number, number, number]) => ({ x: x * SCALE_FACTOR, y: z * SCALE_FACTOR }));
                area = calculatePolygonArea(points, 1 / SCALE_FACTOR);
            }
            if (area > 0) textContent = `${area.toFixed(2)} m²`;
            break;
    }

    if (!textContent) return null;

    const label = new Text(textContent, {
        left: (fabricObj.left || 0) + 5,
        top: (fabricObj.top || 0) - 15,
        fontSize: 14,
        fontFamily: 'Arial',
        fill: 'white',
        backgroundColor: 'rgba(0,0,0,0.7)',
        originX: 'left',
        originY: 'bottom',
        selectable: false,
        evented: false,
        visible: options.labelMode === 'always'
    });

    return label;
}

/**
 * 北マーカー（コンパス）を描画
 */
export function renderNorthMarker(canvas: Canvas): void {
    // 既存の北マーカーを削除
    const existingMarkers = canvas.getObjects().filter((obj: any) => obj.isNorthMarker === true);
    existingMarkers.forEach((obj) => canvas.remove(obj));

    const markerGroup = new Group([], {
        left: 60,
        top: 60,
        selectable: false,
        evented: false,
        originX: 'center',
        originY: 'center'
    });

    const compassBg = new Circle({
        radius: 25,
        fill: 'rgba(255, 255, 255, 0.9)',
        stroke: '#333',
        strokeWidth: 2,
        originX: 'center',
        originY: 'center'
    });

    const northArrow = new Triangle({
        width: 12,
        height: 20,
        fill: '#dc2626',
        left: 0,
        top: -8,
        angle: 0,
        originX: 'center',
        originY: 'center'
    });

    const northLabel = new Text('N', {
        fontSize: 12,
        fill: '#333',
        fontWeight: 'bold',
        left: 0,
        top: -20,
        originX: 'center',
        originY: 'center'
    });

    const eastLabel = new Text('E', {
        fontSize: 10,
        fill: '#666',
        left: 18,
        top: 0,
        originX: 'center',
        originY: 'center'
    });

    const westLabel = new Text('W', {
        fontSize: 10,
        fill: '#666',
        left: -18,
        top: 0,
        originX: 'center',
        originY: 'center'
    });

    const southLabel = new Text('S', {
        fontSize: 10,
        fill: '#666',
        left: 0,
        top: 18,
        originX: 'center',
        originY: 'center'
    });

    markerGroup.add(compassBg as any);
    markerGroup.add(northArrow as any);
    markerGroup.add(northLabel as any);
    markerGroup.add(eastLabel as any);
    markerGroup.add(westLabel as any);
    markerGroup.add(southLabel as any);
    (markerGroup as any).isNorthMarker = true;

    canvas.add(markerGroup);
}

/**
 * 空間オブジェクトをビューポート中央にフィット
 */
export function fitSpatialObjectsToView(
    canvas: Canvas,
    setZoom: (zoom: number) => void
): boolean {
    const spatialObjs = canvas.getObjects().filter((obj: any) => obj.isSpatialObject === true);
    if (spatialObjs.length === 0) return false;

    let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;

    spatialObjs.forEach((obj: any) => {
        const bounds = obj.getBoundingRect();
        minX = Math.min(minX, bounds.left);
        minY = Math.min(minY, bounds.top);
        maxX = Math.max(maxX, bounds.left + bounds.width);
        maxY = Math.max(maxY, bounds.top + bounds.height);
    });

    if (minX === Infinity) return false;

    const contentWidth = maxX - minX;
    const contentHeight = maxY - minY;
    const padding = 100;
    const availableWidth = (canvas.width || 800) - padding * 2;
    const availableHeight = (canvas.height || 600) - padding * 2;

    const scaleX = availableWidth / contentWidth;
    const scaleY = availableHeight / contentHeight;
    let fitZoom = Math.min(scaleX, scaleY);
    fitZoom = Math.min(Math.max(fitZoom, 0.1), 3);

    const centerX = minX + contentWidth / 2;
    const centerY = minY + contentHeight / 2;
    const panX = ((canvas.width || 800) / 2) - (centerX * fitZoom);
    const panY = ((canvas.height || 600) / 2) - (centerY * fitZoom);

    canvas.setViewportTransform([fitZoom, 0, 0, fitZoom, panX, panY]);
    setZoom(fitZoom);

    console.log(`🎯 空間オブジェクトをビューポート中央に配置: `, {
        bounds: { minX, minY, maxX, maxY },
        contentSize: { width: contentWidth, height: contentHeight },
        zoom: fitZoom,
        pan: { panX, panY }
    });

    return true;
}

/**
 * メイン: 空間オブジェクトを一括描画
 */
export function renderSpatialObjects(
    canvas: Canvas,
    spatialObjects: Object3D[],
    options: RenderOptions,
    labelObjectsRef: React.MutableRefObject<Map<string, Text>>
): RenderResult {
    console.log(`🏗️ 空間オブジェクトを2Dキャンバスに描画中... (${spatialObjects.length}個)`);

    // 既存の空間オブジェクトをクリア
    const existingSpecialObjects = canvas.getObjects().filter((obj: any) => obj.isSpatialObject === true);
    existingSpecialObjects.forEach((obj) => canvas.remove(obj));

    // 既存のラベルをクリア
    labelObjectsRef.current.forEach(label => canvas.remove(label));
    labelObjectsRef.current.clear();

    // ソート
    const sortedObjects = sortSpatialObjects(spatialObjects);
    console.log(`🔄 [DEBUG] sortedObjects: ${sortedObjects.length}`);
    if (sortedObjects.length > 0) {
        console.log(`🔄 [DEBUG] First object:`, sortedObjects[0]);
    }

    // 描画
    sortedObjects.forEach((obj) => {
        let fabricObj: FabricObject | null = null;

        switch (obj.type) {
            case 'column':
                fabricObj = renderColumn(canvas, obj, options);
                break;
            case 'beam':
                fabricObj = renderBeam(canvas, obj, options);
                break;
            case 'wall':
                fabricObj = renderWall(canvas, obj, options);
                break;
            case 'slab':
                fabricObj = renderSlab(canvas, obj, options);
                break;
            case 'stair':
                fabricObj = renderStair(canvas, obj, options);
                break;
        }

        if (fabricObj) {
            // カスタムプロパティを設定
            fabricObj.set({
                'isSpatialObject': true,
                'spatialObjectId': obj.id,
                'spatialObjectType': obj.type,
                'memberType': obj.type,
                'confidence': obj.confidence,
                'layer': obj.layer || 'L1_AI',
                'elementData': obj,
                selectable: options.tool === 'select',
                evented: options.tool === 'select',
            } as any);

            // スマートラベル生成
            const label = createSmartLabel(obj, fabricObj, options);
            if (label) {
                canvas.add(label);
                labelObjectsRef.current.set(obj.id, label);
            }

            canvas.add(fabricObj);
        }
    });

    console.log(`✅ ${spatialObjects.length} 個の空間オブジェクトを描画しました`);

    return {
        objectCount: spatialObjects.length,
        labelMap: labelObjectsRef.current
    };
}
