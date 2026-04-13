/**
 * Fabric.js 2Dキャンバス
 * dynamic import + ssr: false パターン
 */
'use client';

import { useEffect, useRef, useCallback, useState } from 'react';
import {
    Canvas,
    Rect,
    Line,
    Point,
    TPointerEventInfo,
    FabricObject,
    Polygon,
    Circle,
    FabricImage,
    TMat2D,
    Text
} from 'fabric';
import { coordinateService } from '@/services/CoordinateService';
import { useProjectStore } from '@/store/useProjectStore';
import { toast } from 'sonner';
import { membersApi } from '@/services/api';

interface FabricCanvasProps {
    width: number;
    height: number;
}

// 部材タイプ別の色
const MEMBER_COLORS: Record<string, string> = {
    COL: '#f59e0b',  // 柱 - オレンジ
    GIR: '#3b82f6',  // 大梁 - 青
    BEM: '#6366f1',  // 小梁 - インディゴ
    WAL: '#10b981',  // 壁 - 緑
    SLB: '#8b5cf6',  // スラブ - 紫
    STR: '#ec4899',  // 階段 - ピンク
    FND: '#78716c',  // 基礎 - グレー
    FGB: '#0ea5e9',  // 地中梁 - 水色
    RWL: '#84cc16',  // 擁壁 - ライム
    PAR: '#f43f5e',  // パラペット - ローズ
    DOM: '#7dd3fc',  // 土間 - スカイブルー
    PIT: '#a855f7',  // ピット - フューシャ
    OTH: '#737373',  // その他 - グレー
};

// Type for Fabric objects with custom properties
interface CustomFabricObject extends FabricObject {
    memberId?: string;
    memberType?: string;
    isGridLine?: boolean;
    isEditing?: boolean;
}

interface AIAnalysisItem {
    type: string;
    geometry?: [number, number][];
    box?: [number, number, number, number];
}

export default function FabricCanvas({ width, height }: FabricCanvasProps) {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const fabricRef = useRef<Canvas | null>(null);
    const [zoom, setZoom] = useState(1); // UI表示用

    const {
        currentProject,
        currentFloorId,
        selectedMemberIds,
        selectMember,
        clearSelection,
        hiddenTypes,
        isAiPreviewMode,
        aiBackgroundImage,
        aiAnalysisResult,
        showAllFloors
    } = useProjectStore();

    // Grid描画関数 (Viewport依存)
    const drawGrid = useCallback((canvas: Canvas) => {
        // 既存のグリッド削除
        const objects = canvas.getObjects();
        const gridLines = objects.filter(o => (o as CustomFabricObject).isGridLine);
        canvas.remove(...gridLines);

        const vpt = canvas.viewportTransform;
        if (!vpt) return;

        const zoom = vpt[0];
        const offsetX = vpt[4];
        const offsetY = vpt[5];

        const width = canvas.width;
        const height = canvas.height;

        // グリッド間隔 (px) - ズームに合わせて間引き
        let step = 50 * zoom;
        while (step < 50) step *= 2; // 最小間隔維持

        // World Grid Step (Meters converted to Pixels at scale 1)
        const baseScale = coordinateService.getScale(); // 50

        let worldStepMeters = 1;
        if (zoom < 0.5) worldStepMeters = 5;
        if (zoom < 0.1) worldStepMeters = 10;

        const worldStepPx = worldStepMeters * baseScale;

        // Visible World Area
        const tl = { x: (0 - offsetX) / zoom, y: (0 - offsetY) / zoom };
        const br = { x: (width - offsetX) / zoom, y: (height - offsetY) / zoom };

        const firstX = Math.floor(tl.x / worldStepPx) * worldStepPx;
        const firstY = Math.floor(tl.y / worldStepPx) * worldStepPx;

        const lineColor = '#1a1a1f';
        const axisColorX = '#ef4444'; // Red
        const axisColorY = '#3b82f6'; // Blue

        const lines = [];

        // Vertical Lines
        for (let x = firstX; x < br.x; x += worldStepPx) {
            const isOriginX = Math.abs(x - coordinateService.getOrigin().x) < 1;

            const line = new Line([x, tl.y, x, br.y], {
                stroke: isOriginX ? axisColorY : lineColor,
                strokeWidth: 1 / zoom, // ズームしても太さを一定に
                selectable: false,
                evented: false,
                excludeFromExport: true,
            }) as CustomFabricObject;
            line.isGridLine = true;
            lines.push(line);
        }

        // Horizontal Lines
        for (let y = firstY; y < br.y; y += worldStepPx) {
            const isOriginY = Math.abs(y - coordinateService.getOrigin().y) < 1;

            const line = new Line([tl.x, y, br.x, y], {
                stroke: isOriginY ? axisColorX : lineColor,
                strokeWidth: 1 / zoom,
                selectable: false,
                evented: false,
                excludeFromExport: true,
            }) as CustomFabricObject;
            line.isGridLine = true;
            lines.push(line);
        }

        // Background layer equivalent? sendToBack later
        canvas.add(...lines);
        lines.forEach(l => {
            canvas.moveObjectTo(l, 0);
        });
    }, []);

    // Auto-Fit Logic
    const autoFit = useCallback(() => {
        const canvas = fabricRef.current;
        if (!canvas) return;

        const objects = canvas.getObjects().filter(o => !(o as CustomFabricObject).isGridLine);
        if (objects.length === 0) {
            // Reset to center
            canvas.setViewportTransform([1, 0, 0, 1, 0, 0] as TMat2D);
            setZoom(1);
            drawGrid(canvas);
            return;
        }

        let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        objects.forEach(obj => {
            if (obj.left === undefined || obj.top === undefined || obj.width === undefined || obj.height === undefined) return;
            minX = Math.min(minX, obj.left);
            minY = Math.min(minY, obj.top);
            maxX = Math.max(maxX, obj.left + obj.width);
            maxY = Math.max(maxY, obj.top + obj.height);
        });

        const dataWidth = maxX - minX;
        const dataHeight = maxY - minY;

        const padding = 50;
        const availWidth = canvas.width - padding * 2;
        const availHeight = canvas.height - padding * 2;

        const scaleX = availWidth / dataWidth;
        const scaleY = availHeight / dataHeight;
        let scale = Math.min(scaleX, scaleY);

        // Limit max zoom on fit
        if (scale > 2) scale = 2;
        if (scale < 0.1) scale = 0.1;

        // Center
        const centerX = (minX + maxX) / 2;
        const centerY = (minY + maxY) / 2;

        // Viewport Center
        const vpCenterX = canvas.width / 2;
        const vpCenterY = canvas.height / 2;

        // Offset: vpCenter - center * scale
        const offsetX = vpCenterX - centerX * scale;
        const offsetY = vpCenterY - centerY * scale;

        canvas.setViewportTransform([scale, 0, 0, scale, offsetX, offsetY] as TMat2D);
        setZoom(scale);
        drawGrid(canvas);
        canvas.requestRenderAll();

    }, [drawGrid]);


    // 初期化
    useEffect(() => {
        if (!canvasRef.current) return;

        const canvas = new Canvas(canvasRef.current, {
            width,
            height,
            backgroundColor: '#0a0a0f',
            selection: true,
            preserveObjectStacking: true,
        });

        fabricRef.current = canvas;

        // Zoom Handling（マウス/トラックパッド両対応）
        canvas.on('mouse:wheel', (opt: TPointerEventInfo<WheelEvent>) => {
            const delta = opt.e.deltaY;
            let zoom = canvas.getZoom();

            // deltaの大きさに応じて感度を調整
            // マウス: delta≈100, トラックパッド: delta≈1-30
            const absDelta = Math.abs(delta);
            let factor: number;
            if (absDelta > 50) {
                // マウスホイール: 1ノッチで約10%ズーム
                factor = delta > 0 ? 0.9 : 1.1;
            } else {
                // トラックパッド: 滑らかにスケール
                factor = 1 - delta * 0.003;
            }
            zoom *= factor;

            if (zoom > 20) zoom = 20;
            if (zoom < 0.01) zoom = 0.01;

            canvas.zoomToPoint(new Point(opt.e.offsetX, opt.e.offsetY), zoom);

            opt.e.preventDefault();
            opt.e.stopPropagation();

            setZoom(zoom);
            drawGrid(canvas);
        });

        // Pan Handling: 空白ドラッグ / Alt+ドラッグ / ミドルクリック
        let isDragging = false;
        let lastPosX = 0;
        let lastPosY = 0;

        canvas.on('mouse:down', (opt: TPointerEventInfo) => {
            const evt = opt.e;
            if (!(evt instanceof MouseEvent)) return;

            // Alt or Middle → 無条件パン
            // 左クリック＆部材なし → 空白パン
            const isAltOrMiddle = evt.altKey || evt.button === 1;
            const clickedOnEmpty = !opt.target;

            if (isAltOrMiddle || (evt.button === 0 && clickedOnEmpty)) {
                isDragging = true;
                canvas.selection = false;
                lastPosX = evt.clientX;
                lastPosY = evt.clientY;
            }
        });

        canvas.on('mouse:move', (opt: TPointerEventInfo) => {
            if (isDragging) {
                const e = opt.e;
                if (!(e instanceof MouseEvent)) return;
                const vpt = canvas.viewportTransform;
                if (!vpt) return;

                vpt[4] += e.clientX - lastPosX;
                vpt[5] += e.clientY - lastPosY;
                canvas.requestRenderAll();

                lastPosX = e.clientX;
                lastPosY = e.clientY;

                drawGrid(canvas);
            }
        });
        canvas.on('mouse:up', () => {
            if (isDragging) {
                canvas.setViewportTransform(canvas.viewportTransform);
                isDragging = false;
                canvas.selection = true;
            }
        });

        // Selection Events
        canvas.on('selection:created', (e) => {
            const selected = e.selected || [];
            if (selected.length > 0) {
                const ids = selected
                    .map((obj) => (obj as CustomFabricObject).memberId)
                    .filter((id): id is string => !!id);
                ids.forEach(id => selectMember(id));
            }
        });
        canvas.on('selection:cleared', () => {
            clearSelection();
        });

        return () => {
            canvas.dispose();
            fabricRef.current = null;
        };
    }, [width, height, drawGrid, selectMember, clearSelection]);

    // サイズ変更への追従
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!canvas) return;
        canvas.setDimensions({ width, height });
        drawGrid(canvas);
        canvas.requestRenderAll();
    }, [width, height, drawGrid]);

    // データ描画
    const hasAutoFittedRef = useRef(false);

    useEffect(() => {
        const canvas = fabricRef.current;
        if (!canvas) return;

        // Reset Objects
        canvas.clear();
        canvas.backgroundColor = '#0a0a0f';

        // NOTE: state is already destructured at top level

        if (isAiPreviewMode && aiBackgroundImage) {
            FabricImage.fromURL(aiBackgroundImage).then(img => {
                const originalWidth = img.width || 1;
                const scaleFactor = width / originalWidth;

                img.scaleToWidth(width);
                canvas.backgroundImage = img;

                // Flatten AI Result (Object -> List)
                const itemsToDraw: AIAnalysisItem[] = [];
                if (Array.isArray(aiAnalysisResult)) {
                    itemsToDraw.push(...(aiAnalysisResult as AIAnalysisItem[]));
                } else if (aiAnalysisResult && typeof aiAnalysisResult === 'object') {
                    // Extract known lists
                    const keys = [
                        "columns", "girders", "beams", "walls", "slabs",
                        "foundations", "foundation_beams", "stairs", "pits",
                        "domas", "parapets", "handrail_walls", "eaves",
                        "wall_openings", "slab_openings", "others"
                    ];
                    const resultObj = aiAnalysisResult as Record<string, unknown>;
                    keys.forEach(k => {
                        const val = resultObj[k];
                        if (Array.isArray(val)) {
                            itemsToDraw.push(...(val as AIAnalysisItem[]));
                        }
                    });
                    // Also add "members" if exists (legacy mixed)
                    if (Array.isArray(resultObj.members)) {
                        itemsToDraw.push(...(resultObj.members as AIAnalysisItem[]));
                    }
                }

                itemsToDraw.forEach((item) => {
                    let rectLeft = 0, rectTop = 0, rectWidth = 0, rectHeight = 0;

                    // 1. New Structure: geometry [[x1,y1],[x2,y2]] (Pixels)
                    if (item.geometry && Array.isArray(item.geometry) && item.geometry.length >= 2) {
                        const p1 = item.geometry[0];
                        const p2 = item.geometry[1];
                        const minX = Math.min(p1[0], p2[0]);
                        const minY = Math.min(p1[1], p2[1]);
                        const maxX = Math.max(p1[0], p2[0]);
                        const maxY = Math.max(p1[1], p2[1]);

                        rectLeft = minX * scaleFactor;
                        rectTop = minY * scaleFactor;
                        rectWidth = (maxX - minX) * scaleFactor;
                        rectHeight = (maxY - minY) * scaleFactor;
                    }
                    // 2. Legacy Structure: box [x, y, w, h] (Normalized)
                    else if (item.box && Array.isArray(item.box) && item.box.length >= 4) {
                        const [bx, by, bw, bh] = item.box;
                        rectLeft = bx * width;
                        rectTop = by * height;
                        rectWidth = bw * width;
                        rectHeight = bh * height;
                    } else {
                        return;
                    }

                    const rect = new Rect({
                        left: rectLeft,
                        top: rectTop,
                        width: rectWidth,
                        height: rectHeight,
                        fill: (MEMBER_COLORS[item.type.toUpperCase().substring(0, 3)] || '#999') + '40',
                        stroke: MEMBER_COLORS[item.type.toUpperCase().substring(0, 3)] || '#ffff00',
                        strokeWidth: 2,
                        selectable: false
                    });
                    canvas.add(rect);
                });

                canvas.requestRenderAll();
            });

        } else if (currentProject) {
            const currentFloor = currentProject.floors.find(f => f.id === currentFloorId);

            // 0. Background Image (Normal Mode)
            const floorImages = currentProject.settings?.floor_images as Record<string, string> | undefined;
            if (floorImages && currentFloorId && floorImages[currentFloorId]) {
                const imageUrl = floorImages[currentFloorId];
                FabricImage.fromURL(imageUrl).then(img => {
                    img.scaleToWidth(width);
                    canvas.backgroundImage = img;
                    canvas.requestRenderAll();
                });
            }
            // Determine Start Set
            const gridsToDraw = currentFloor ? currentFloor.grids : [];

            // Simple WKT Parser (POLYGON((x y, x y, ...)))
            const parsePolygonWKT = (wkt: string) => {
                try {
                    // Shapely WKT: "POLYGON ((x y, ...))" / PostGIS: "POLYGON((x y,...))"
                    // 両形式に対応: 括弧間のスペース有無を正規表現で処理
                    const match = wkt.match(/POLYGON\s*\(\((.*?)\)\)/);
                    if (!match) return null;
                    const content = match[1];
                    const pairs = content.split(',');
                    return pairs.map(p => {
                        const [x, y] = p.trim().split(' ').map(Number);
                        // World(Y-up) -> Canvas(Y-down) requires Y inversion relative to Origin?
                        // Logic:
                        //   World(0,0) -> 0m, 0m
                        //   World(1,2) -> 1m, 2m
                        //   Canvas: X = x * scale, Y = -y * scale (Assuming origin is roughly centered/panned)
                        //   Check backend 'to_world' logic:
                        //     wy = -(py - origin_y) * meter_per_pixel
                        //     So backend WY is NEGATIVE of pixel Y (if origin is top-left).
                        //     Wait, if Py increases (down), Wy decreases (down logic?)
                        //     Let's use coordinateService.worldToScreen!
                        //     It handles this robustly.
                        const pos = coordinateService.worldToScreen({ x, y, z: 0 });
                        return { x: pos.x, y: pos.y };
                    });
                } catch (e) {
                    console.error('Failed to parse WKT', wkt, e);
                    return null;
                }
            };

            // Render members and grids

            const members = showAllFloors
                ? currentProject.floors.flatMap(f => f.members)
                : currentFloor?.members || [];

            members.forEach(member => {
                // Filter hidden types
                if (hiddenTypes.includes(member.type)) return;

                const color = MEMBER_COLORS[member.type] || '#ccc';
                const isSelected = selectedMemberIds.includes(member.id);

                let shape: CustomFabricObject | null = null;

                // Option A: Polygon (Priority)
                if (member.geometry && member.geometry.startsWith('POLYGON')) {
                    const points = parsePolygonWKT(member.geometry);
                    if (points && points.length > 0) {
                        shape = new Polygon(points, {
                            fill: isSelected ? `${color}80` : `${color}40`,
                            stroke: isSelected ? '#fff' : color,
                            strokeWidth: 2,
                            strokeUniform: true,
                            selectable: true,
                        }) as CustomFabricObject;
                        shape.memberId = member.id;
                        shape.memberType = member.type;
                    }
                }

                // Option B: Box Fallback (Legacy / No Geometry)
                if (!shape) {
                    const cx = member.pos_x;
                    const cy = member.pos_y;

                    // World -> Screen
                    const sPos = coordinateService.worldToScreen({ x: cx, y: cy, z: 0 });

                    const wPx = coordinateService.metersToPixels(member.width || 0.6);
                    const hPx = coordinateService.metersToPixels(member.depth || 0.6);

                    // If member is rotated? (Not supported in Box Model yet, usually 0)
                    // But if we want simple Rect:
                    shape = new Rect({
                        left: sPos.x - wPx / 2,
                        top: sPos.y - hPx / 2,
                        width: wPx,
                        height: hPx,
                        fill: isSelected ? `${color}80` : `${color}40`,
                        stroke: isSelected ? '#fff' : color,
                        strokeWidth: 2,
                        strokeUniform: true,
                        selectable: true,
                    }) as CustomFabricObject;
                    shape.memberId = member.id;
                    shape.memberType = member.type;
                }

                if (shape) {
                    // Anchor highlight: アンカー柱は金色の太枠
                    if (member.is_anchor) {
                        shape.set({ stroke: '#f59e0b', strokeWidth: 4 });
                    }

                    // Integrity/Status Visuals
                    if (member.integrity_status === 'WARNING') {
                        shape.set({ stroke: '#ef4444', strokeWidth: 3, strokeDashArray: [5, 5] });
                    } else if (member.integrity_status === 'IGNORED') {
                        shape.set({ opacity: 0.3, stroke: '#555' });
                    }

                    canvas.add(shape);
                }
            });

            canvas.requestRenderAll();


            if (gridsToDraw) {
                gridsToDraw.forEach(grid => {
                    const isVertical = grid.axis_type === 'X';
                    const pos = coordinateService.worldToScreen({
                        x: (isVertical ? grid.coordinate : 0),
                        y: (isVertical ? 0 : grid.coordinate),
                        z: 0
                    });

                    let points: [number, number, number, number];
                    if (isVertical) {
                        points = [pos.x, -50000, pos.x, 50000];
                    } else {
                        points = [-50000, pos.y, 50000, pos.y];
                    }

                    const line = new Line(points, {
                        stroke: '#475569',
                        strokeWidth: 1,
                        strokeDashArray: [10, 5],
                        selectable: false,
                        evented: false
                    });
                    canvas.add(line);

                    const text = new Text(grid.label, {
                        left: isVertical ? pos.x + 5 : -40,
                        top: isVertical ? -40 : pos.y - 20,
                        fontSize: 14,
                        fill: '#94a3b8',
                        selectable: false,
                        evented: false
                    });
                    canvas.add(text);
                });
            }

            // --- Vertex Editing Logic ---

            // --- Vertex Editing Logic ---
            // Double Click to Start Editing
            canvas.on('mouse:dblclick', (opt: TPointerEventInfo) => {
                const target = opt.target;
                if (target && target.type === 'polygon') {
                    enableVertexEditing(target as Polygon);
                }
            });

            const enableVertexEditing = (poly: Polygon & CustomFabricObject) => {
                if (poly.isEditing) return;
                poly.isEditing = true;
                poly.selectable = false;

                const matrix = poly.calcTransformMatrix();

                const transformPoint = (x: number, y: number, matrix: number[]) => {
                    const px = x * matrix[0] + y * matrix[2] + matrix[4];
                    const py = x * matrix[1] + y * matrix[3] + matrix[5];
                    return { x: px, y: py };
                };

                const handles = poly.points!.map((p) => {
                    const absP = transformPoint(p.x - poly.pathOffset.x, p.y - poly.pathOffset.y, matrix as unknown as number[]);

                    const circle = new Circle({
                        left: absP.x,
                        top: absP.y,
                        radius: 5,
                        fill: '#ffffff',
                        stroke: '#3b82f6',
                        strokeWidth: 2,
                        originX: 'center',
                        originY: 'center',
                        hasControls: false,
                        hasBorders: false,
                        selectable: true,
                        hoverCursor: 'crosshair'
                    }) as CustomFabricObject;

                    // Snapping Logic
                    circle.on('moving', (e) => {
                        const target = e.transform.target;
                        const p = { x: target.left, y: target.top };

                        const snapDist = 10; // Pixels

                        // Loop through ALL other objects to find snap points
                        // Optimization: Only check visible members
                        // Note: We need absolute coords of other members
                        // Canvas objects are absolute.

                        canvas.getObjects().forEach((obj) => {
                            if (obj === target || obj === poly || obj.type === 'line' || obj.type === 'text') return;

                            // If obj is Polygon
                            if (obj.type === 'polygon' && (obj as Polygon).points) {
                                const polyObj = obj as Polygon;
                                const oMatrix = polyObj.calcTransformMatrix() as unknown as number[];
                                polyObj.points!.forEach((op) => {
                                    const opAbs = transformPoint(op.x - polyObj.pathOffset.x, op.y - polyObj.pathOffset.y, oMatrix);
                                    if (Math.abs(opAbs.x - p.x) < snapDist) {
                                        target.set({ left: opAbs.x });
                                    }
                                    if (Math.abs(opAbs.y - p.y) < snapDist) {
                                        target.set({ top: opAbs.y });
                                    }
                                });
                            }
                            // If obj is Rect (Fallback)
                            if (obj.type === 'rect') {
                                // calc 4 corners...
                            }
                        });

                        // Also snap to Grid Lines?
                        // ...

                        // Visual Feedback for Snap? (Optional)
                    });

                    circle.on('modified', async () => {
                        // Re-construct Polygon WKT
                        const pxPoints = handles.map((h: FabricObject) => ({ x: h.left, y: h.top }));

                        const scale = coordinateService.getScale();
                        const wPoints = pxPoints.map((p: { x: number; y: number }) => ({
                            x: p.x / scale,
                            y: -p.y / scale
                        }));

                        // Close loop
                        if (wPoints.length > 0 && (wPoints[0].x !== wPoints[wPoints.length - 1].x || wPoints[0].y !== wPoints[wPoints.length - 1].y)) {
                            wPoints.push(wPoints[0]);
                        }

                        const coordStr = wPoints.map((p: { x: number; y: number }) => `${p.x} ${p.y}`).join(', ');
                        const wkt = `POLYGON((${coordStr}))`;

                        // Optimistic Update
                        toast.success('形状を更新しました'); // Immediate feedback

                        try {
                            await membersApi.update(poly.memberId!, {
                                is_confirmed: true,
                                geometry: wkt
                            });
                        } catch (e) {
                            console.error('Update failed', e);
                            toast.error('保存に失敗しました');
                        }

                        // Refresh Logic handled by parent or SSE
                    });

                    canvas.add(circle);
                    return circle;
                });

                canvas.renderAll();
            };
        }


        // The original membersToDraw.forEach loop is replaced by the new 'members' loop above.
        // The original loop's content is commented out below for reference, but it's effectively gone.
        /*
        membersToDraw.forEach(member => {
            if (hiddenTypes?.includes(member.type)) return;
        
            const isIgnored = member.integrity_status === 'IGNORED';
            const baseColor = MEMBER_COLORS[member.type] || MEMBER_COLORS.OTH;
            const color = isIgnored ? '#cccccc' : baseColor;
            const opacity = isIgnored ? '20' : '40'; // Hex alpha: 20=12%, 40=25%
            const strokeDashArray = isIgnored ? [4, 4] : undefined;
            // Apply transparency for non-current floor members if feasible?
            // For now simplicity: just draw them.
            // (Actually flatMap loses floor info unless we check member.floor_id)
            // If we want transparency:
            // const isCurrentFloor = member.floor_id === currentFloorId;
            // const opacity = isCurrentFloor ? '40' : '10';
        
            // 1. Try Geometry (WKT) first
            let geometryDrawn = false;
            if (member.geometry && member.geometry.startsWith('POLYGON')) {
                // Simple WKT Parser: POLYGON((x1 y1, x2 y2, ...))
                const pointsStr = member.geometry.match(/\(\((.*?)\)\)/)?.[1];
                if (pointsStr) {
                    const points = pointsStr.split(',').map(pair => {
                        const [x, y] = pair.trim().split(' ').map(parseFloat);
                        // DB (mm) -> Meter -> Screen
                        const pos = coordinateService.worldToScreen({
                            x: x,
                            y: y,
                            z: 0
                        });
                        return { x: pos.x, y: pos.y };
                    });
        
                    if (points.length > 2) {
                        geometryDrawn = true;
                        import('fabric').then(({ Polygon }) => {
                            const poly = new Polygon(points, {
                                fill: color + opacity,
                                stroke: color,
                                strokeWidth: 1,
                                strokeDashArray: strokeDashArray,
                                selectable: true,
                                evented: true,
                            });
                            (poly as any).memberId = member.id;
                            (poly as any).memberType = member.type;
                            canvas.add(poly);
                        });
                    }
                }
            }
        
            if (!geometryDrawn) {
                // 2. Fallback to Rect
                const pos = coordinateService.worldToScreen({
                    x: member.pos_x,
                    y: member.pos_y,
                    z: 0,
                });
        
                const mWidth = member.width || 0.5;
                const mDepth = member.depth || 0.5;
        
                const w = coordinateService.metersToPixels(mWidth);
                const d = coordinateService.metersToPixels(mDepth);
        
                // Phase 9: クロスハイライト - 選択中の部材を赤枠で強調
                const isSelected = selectedMemberIds.includes(member.id);
                const strokeColor = isSelected ? '#ef4444' : color; // 赤 or 部材色
                const strokeWidthValue = isSelected ? 3 : 1;
        
                const rect = new Rect({
                    left: pos.x - w / 2,
                    top: pos.y - d / 2,
                    width: w,
                    height: d,
                    fill: color + opacity,
                    stroke: strokeColor,
                    strokeWidth: strokeWidthValue,
                    strokeDashArray: strokeDashArray,
                    selectable: true,
                    evented: true,
                });
        
                (rect as any).memberId = member.id;
                (rect as any).memberType = member.type;
                canvas.add(rect);
            }
        });
        */

        drawGrid(canvas);

        if (!hasAutoFittedRef.current) {
            autoFit();
            hasAutoFittedRef.current = true;
        }

    }, [currentProject, currentFloorId, width, height, isAiPreviewMode, hiddenTypes, drawGrid, autoFit, showAllFloors, aiAnalysisResult, aiBackgroundImage, selectedMemberIds]);

    // Reset AutoFit flag when floor changes
    useEffect(() => {
        hasAutoFittedRef.current = false;
    }, [currentFloorId]);

    // Update Selection style & Auto-Zoom (Focus)
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!canvas) return;

        let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
        let hasSelection = false;

        canvas.getObjects().forEach((obj: FabricObject) => {
            const customObj = obj as CustomFabricObject;
            if (!(obj instanceof Rect) && !(customObj.type === 'polygon')) return;

            const memberId = customObj.memberId;
            if (!memberId) return;

            const isSelected = selectedMemberIds.includes(memberId);
            const memberType = customObj.memberType || 'OTH';

            // Style Update
            obj.set({
                stroke: isSelected ? '#ef4444' : (MEMBER_COLORS[memberType] || MEMBER_COLORS.OTH),
                strokeWidth: isSelected ? 3 / zoom : 1 / zoom,
                strokeDashArray: (isSelected) ? undefined : obj.strokeDashArray
            });

            // Calc Bounding Box for Selection
            if (obj.left === undefined || obj.top === undefined || obj.width === undefined || obj.height === undefined) return;
            if (isSelected) {
                hasSelection = true;
                if (obj.left < minX) minX = obj.left;
                if (obj.top < minY) minY = obj.top;
                if (obj.left + obj.width * (obj.scaleX || 1) > maxX) maxX = obj.left + obj.width * (obj.scaleX || 1);
                if (obj.top + obj.height * (obj.scaleY || 1) > maxY) maxY = obj.top + obj.height * (obj.scaleY || 1);
            }
        });

        canvas.requestRenderAll();

        // Auto-Focus Logic
        // Only zoom if single selection (likely from sidebar navigation)
        if (hasSelection && selectedMemberIds.length === 1 && minX !== Infinity) {
            const padding = 100; // px
            const targetWidth = maxX - minX + (padding * 2);
            const targetHeight = maxY - minY + (padding * 2);

            const scaleX = width / targetWidth;
            const scaleY = height / targetHeight;
            let targetZoom = Math.min(scaleX, scaleY);

            // Limit Zoom
            targetZoom = Math.min(Math.max(targetZoom, 0.1), 5.0); // Max zoom 5x

            // Pan to center
            const centerX = (minX + maxX) / 2;
            const centerY = (minY + maxY) / 2;

            canvas.setZoom(targetZoom);
            setZoom(targetZoom); // Sync state

            const vpt = canvas.viewportTransform!;
            vpt[4] = (width / 2) - centerX * targetZoom;
            vpt[5] = (height / 2) - centerY * targetZoom;

            canvas.requestRenderAll();
        }

    }, [selectedMemberIds, zoom, width, height]);


    return (
        <div className="relative w-full h-full group">
            <canvas ref={canvasRef} />
            {/* Controls */}
            <div className="absolute bottom-4 right-4 flex gap-2 z-10">
                <div className="bg-black/70 text-white px-2 py-1 rounded text-xs font-mono">
                    Zoom: {(zoom * 100).toFixed(0)}%
                </div>
                <button onClick={autoFit} className="p-2 bg-gray-800 hover:bg-gray-700 text-white rounded" title="Auto Fit">
                    <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><path d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3" /></svg>
                </button>
            </div>
            {/* Hint */}
            <div className="absolute top-4 left-4 text-xs text-gray-500 opacity-0 group-hover:opacity-100 bg-black/50 p-1 rounded">
                Wheel: Zoom / Alt+Drag: Pan
            </div>
            {/* AI Overlay */}
            {isAiPreviewMode && (
                <div className="absolute bottom-16 right-4 bg-black/80 p-4 rounded-lg z-20">
                    <button onClick={() => useProjectStore.getState().setAiPreviewMode(false)} className="px-4 py-2 bg-gray-600 text-white rounded">Cancel</button>
                </div>
            )}
        </div>
    );
}
