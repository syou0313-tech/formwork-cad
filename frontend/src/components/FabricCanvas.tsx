/**
 * Fabric.js 2Dキャンバス
 * dynamic import + ssr: false パターン
 */
'use client';

import { notifyApiError } from '@/constants/errorMessages';
import { useEffect, useRef, useCallback, useState } from 'react';
import {
    Canvas,
    Rect,
    Line,
    FabricObject,
    Polygon,
    Circle,
    FabricImage,
    Text
} from 'fabric';
import { coordinateService } from '@/services/CoordinateService';
import { Member, useProjectStore } from '@/store/useProjectStore';
import { persistMemberPosition } from '@/utils/persistMemberPosition';
import { toast } from 'sonner';
import { membersApi } from '@/services/api';
import { useFabricCanvas } from '@/hooks/useFabricCanvas';
import { MEMBER_COLORS, SELECTION_STROKE_COLOR, SELECTION_STROKE_WIDTH } from '@/components/canvas/constants';

interface FabricCanvasProps {
    width: number;
    height: number;
}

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
    const [zoom, setZoom] = useState(1);

    const {
        currentProject,
        currentFloorId,
        selectedMemberIds,
        setSelection,
        clearSelection,
        hiddenTypes,
        isAiPreviewMode,
        aiBackgroundImage,
        aiAnalysisResult,
        showAllFloors,
        isMeasurementMode,
        drawMode
    } = useProjectStore();

    const { canvasRef, fabricRef, drawGrid, autoFit, suspendSelectionRef, measureModeRef, drawModeRef } = useFabricCanvas({
        width,
        height,
        onSetSelection: setSelection,
        onClearSelection: clearSelection,
        onZoomChange: setZoom,
    });

    // 再構築時のスタイル適用に使う現在選択（deps に入れると毎クリック全再構築になるため ref 経由）
    const selectedIdsRef = useRef<string[]>([]);
    selectedIdsRef.current = selectedMemberIds;

    // データ描画
    const hasAutoFittedRef = useRef(false);

    useEffect(() => {
        const canvas = fabricRef.current;
        if (!canvas) return;

        // 再構築中の clear は selection:cleared を発火させ選択が勝手に解除されるため抑止する
        suspendSelectionRef.current = true;
        canvas.clear();
        canvas.backgroundColor = '#0a0a0f';

        if (isAiPreviewMode && aiBackgroundImage) {
            FabricImage.fromURL(aiBackgroundImage).then(img => {
                const originalWidth = img.width || 1;
                const scaleFactor = width / originalWidth;

                img.scaleToWidth(width);
                canvas.backgroundImage = img;

                const itemsToDraw: AIAnalysisItem[] = [];
                if (Array.isArray(aiAnalysisResult)) {
                    itemsToDraw.push(...(aiAnalysisResult as AIAnalysisItem[]));
                } else if (aiAnalysisResult && typeof aiAnalysisResult === 'object') {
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
                    if (Array.isArray(resultObj.members)) {
                        itemsToDraw.push(...(resultObj.members as AIAnalysisItem[]));
                    }
                }

                itemsToDraw.forEach((item) => {
                    let rectLeft = 0, rectTop = 0, rectWidth = 0, rectHeight = 0;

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
                    } else if (item.box && Array.isArray(item.box) && item.box.length >= 4) {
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

            // Background Image (Normal Mode)
            const floorImages = currentProject.settings?.floor_images as Record<string, string> | undefined;
            if (floorImages && currentFloorId && floorImages[currentFloorId]) {
                const imageUrl = floorImages[currentFloorId];
                FabricImage.fromURL(imageUrl).then(img => {
                    img.scaleToWidth(width);
                    canvas.backgroundImage = img;
                    canvas.requestRenderAll();
                });
            }

            const gridsToDraw = currentFloor ? currentFloor.grids : [];

            // Simple WKT Parser
            const parsePolygonWKT = (wkt: string) => {
                try {
                    const match = wkt.match(/POLYGON\s*\(\((.*?)\)\)/);
                    if (!match) return null;
                    const content = match[1];
                    const pairs = content.split(',');
                    return pairs.map(p => {
                        const [x, y] = p.trim().split(' ').map(Number);
                        const pos = coordinateService.worldToScreen({ x, y, z: 0 });
                        return { x: pos.x, y: pos.y };
                    });
                } catch (e) {
                    console.error('Failed to parse WKT', wkt, e);
                    return null;
                }
            };

            const members = showAllFloors
                ? currentProject.floors.flatMap(f => f.members)
                : currentFloor?.members || [];

            members.forEach(member => {
                if (hiddenTypes.includes(member.type)) return;

                const color = MEMBER_COLORS[member.type] || '#ccc';
                const isSelected = selectedIdsRef.current.includes(member.id);

                let shape: CustomFabricObject | null = null;

                // 移動のみ許可（リサイズ・回転ハンドルは未永続の偽UIだったため無効化。
                // 寸法変更は部材一覧表/プロパティパネルから行う）
                const moveOnlyProps = {
                    hasControls: false,
                    lockScalingX: true,
                    lockScalingY: true,
                    lockRotation: true,
                    lockMovementX: !!member.is_locked || !!member.is_deleted,
                    lockMovementY: !!member.is_locked || !!member.is_deleted,
                };

                if (member.geometry && member.geometry.startsWith('POLYGON')) {
                    const points = parsePolygonWKT(member.geometry);
                    if (points && points.length > 0) {
                        shape = new Polygon(points, {
                            fill: isSelected ? `${color}80` : `${color}40`,
                            stroke: isSelected ? '#fff' : color,
                            strokeWidth: 2,
                            strokeUniform: true,
                            selectable: true,
                            ...moveOnlyProps,
                        }) as CustomFabricObject;
                        shape.memberId = member.id;
                        shape.memberType = member.type;
                    }
                }

                if (!shape) {
                    const cx = member.pos_x;
                    const cy = member.pos_y;
                    const sPos = coordinateService.worldToScreen({ x: cx, y: cy, z: 0 });
                    const wPx = coordinateService.metersToPixels(member.width || 0.6);
                    const hPx = coordinateService.metersToPixels(member.depth || 0.6);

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
                        ...moveOnlyProps,
                    }) as CustomFabricObject;
                    shape.memberId = member.id;
                    shape.memberType = member.type;
                }

                if (shape) {
                    if (member.is_anchor) {
                        shape.set({ stroke: '#f59e0b', strokeWidth: 4 });
                    }
                    if (member.integrity_status === 'WARNING') {
                        shape.set({ stroke: '#ef4444', strokeWidth: 3, strokeDashArray: [5, 5] });
                    } else if (member.integrity_status === 'IGNORED') {
                        shape.set({ opacity: 0.3, stroke: '#555' });
                    }
                    canvas.add(shape);
                }

                // S1-5: 開口部描画（壁部材の開口を赤破線で表示）
                // S9: MemberResponse に openings が同梱されるようになり配線が生きた。
                // 円形（マンホール等）は shape='circle' を円で描く
                const memberOpenings = (member as unknown as { openings?: Array<{
                    width: number; height: number;
                    offset_x: number; offset_z: number;
                    shape?: string | null; diameter?: number | null;
                    geometry_2d?: string;
                }> }).openings;
                if (memberOpenings && memberOpenings.length > 0) {
                    memberOpenings.forEach(opening => {
                        if (opening.geometry_2d && opening.geometry_2d.startsWith('POLYGON')) {
                            const pts = parsePolygonWKT(opening.geometry_2d);
                            if (pts && pts.length > 0) {
                                const openingShape = new Polygon(pts, {
                                    fill: 'rgba(239, 68, 68, 0.15)',
                                    stroke: '#ef4444',
                                    strokeWidth: 2,
                                    strokeDashArray: [6, 4],
                                    strokeUniform: true,
                                    selectable: false,
                                    evented: false,
                                });
                                canvas.add(openingShape);
                            }
                        } else if (opening.shape === 'circle') {
                            // 円形（マンホール等）: 平面図では直径の円で描く
                            const cx = member.pos_x + (opening.offset_x || 0);
                            const cy = member.pos_y;
                            const oPos = coordinateService.worldToScreen({ x: cx, y: cy, z: 0 });
                            const radiusPx = coordinateService.metersToPixels(
                                (opening.diameter || opening.width || 0) / 2);
                            canvas.add(new Circle({
                                left: oPos.x - radiusPx,
                                top: oPos.y - radiusPx,
                                radius: radiusPx,
                                fill: 'rgba(239, 68, 68, 0.15)',
                                stroke: '#ef4444',
                                strokeWidth: 2,
                                strokeDashArray: [6, 4],
                                strokeUniform: true,
                                selectable: false,
                                evented: false,
                            }));
                        } else {
                            // 簡易描画: offset + size
                            const cx = member.pos_x + (opening.offset_x || 0);
                            const cy = member.pos_y;
                            const oPos = coordinateService.worldToScreen({ x: cx, y: cy, z: 0 });
                            const oW = coordinateService.metersToPixels(opening.width || 0);
                            const oH = coordinateService.metersToPixels(opening.height || 0);

                            const openingRect = new Rect({
                                left: oPos.x - oW / 2,
                                top: oPos.y - oH / 2,
                                width: oW,
                                height: oH,
                                fill: 'rgba(239, 68, 68, 0.15)',
                                stroke: '#ef4444',
                                strokeWidth: 2,
                                strokeDashArray: [6, 4],
                                strokeUniform: true,
                                selectable: false,
                                evented: false,
                            });
                            canvas.add(openingRect);
                        }
                    });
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
                    }) as Line & CustomFabricObject;
                    // ±50000px の参照線。isGridLine を立てないと autoFit のバウンディングが
                    // 10万px に汚染され、ズームが下限10%に張り付いて図面が見えなくなる
                    line.isGridLine = true;
                    canvas.add(line);

                    const text = new Text(grid.label, {
                        left: isVertical ? pos.x + 5 : -40,
                        top: isVertical ? -40 : pos.y - 20,
                        fontSize: 14,
                        fill: '#94a3b8',
                        selectable: false,
                        evented: false
                    }) as Text & CustomFabricObject;
                    text.isGridLine = true;
                    canvas.add(text);
                });
            }

            // 部材のドラッグ移動を永続化する（旧実装は見かけだけ動いて保存されない偽UIだった）
            // 再構築ごとにハンドラが蓄積し1回のドラッグでN回PUTされる問題の防止
            canvas.off('object:modified');
            canvas.off('mouse:dblclick');
            canvas.on('object:modified', async (opt) => {
                const obj = opt.target as CustomFabricObject;
                if (!obj?.memberId || obj.isEditing) return;

                try {
                    let updates: Partial<Member>;
                    if (obj.type === 'polygon') {
                        // ポリゴン形状: 変換行列で全頂点をスクリーン→ワールドへ変換し WKT を再構築
                        const poly = obj as Polygon & CustomFabricObject;
                        const matrix = poly.calcTransformMatrix() as unknown as number[];
                        const wPts = poly.points!.map((p) => {
                            const px = (p.x - poly.pathOffset.x) * matrix[0] + (p.y - poly.pathOffset.y) * matrix[2] + matrix[4];
                            const py = (p.x - poly.pathOffset.x) * matrix[1] + (p.y - poly.pathOffset.y) * matrix[3] + matrix[5];
                            return coordinateService.screenToWorld({ x: px, y: py });
                        });
                        if (wPts.length > 0 && (wPts[0].x !== wPts[wPts.length - 1].x || wPts[0].y !== wPts[wPts.length - 1].y)) {
                            wPts.push(wPts[0]);
                        }
                        const wkt = `POLYGON((${wPts.map(p => `${p.x} ${p.y}`).join(', ')}))`;
                        const c = obj.getCenterPoint();
                        const cw = coordinateService.screenToWorld({ x: c.x, y: c.y });
                        updates = { pos_x: cw.x, pos_y: cw.y, geometry: wkt };
                    } else {
                        // 矩形: 中心座標のみ更新（geometry はバックエンドが pos±寸法/2 で再構築）
                        const c = obj.getCenterPoint();
                        const cw = coordinateService.screenToWorld({ x: c.x, y: c.y });
                        updates = { pos_x: cw.x, pos_y: cw.y, geometry: undefined };
                    }
                    await persistMemberPosition(obj.memberId, updates);
                } catch (e) {
                    console.error('Move persist failed', e);
                    notifyApiError(e, { fallback: '位置の保存に失敗しました' });
                }
            });

            // Vertex Editing: Double Click
            canvas.on('mouse:dblclick', (opt) => {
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

                    circle.on('moving', (e) => {
                        const target = e.transform.target;
                        const p = { x: target.left, y: target.top };
                        const snapDist = 10;

                        canvas.getObjects().forEach((obj) => {
                            if (obj === target || obj === poly || obj.type === 'line' || obj.type === 'text') return;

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
                        });
                    });

                    circle.on('modified', async () => {
                        const pxPoints = handles.map((h: FabricObject) => ({ x: h.left, y: h.top }));
                        // screenToWorld で原点オフセットを考慮して逆変換する。
                        // 旧実装の x/scale, -y/scale は原点(500,500)を無視しており、
                        // 保存のたびに約(+10m,-10m)ずれるデータ破壊バグだった（2026-06-11 是正）
                        const wPoints = pxPoints.map((p: { x: number; y: number }) =>
                            coordinateService.screenToWorld({ x: p.x, y: p.y })
                        );

                        if (wPoints.length > 0 && (wPoints[0].x !== wPoints[wPoints.length - 1].x || wPoints[0].y !== wPoints[wPoints.length - 1].y)) {
                            wPoints.push(wPoints[0]);
                        }

                        const coordStr = wPoints.map((p: { x: number; y: number }) => `${p.x} ${p.y}`).join(', ');
                        const wkt = `POLYGON((${coordStr}))`;

                        // 部分PUT（geometryのみ送信）は他フィールドを既定値で潰すため、
                        // store の updateMember（全フィールドマージ + ロック保護）経由で保存する
                        try {
                            const saved = await useProjectStore.getState().updateMember(poly.memberId!, {
                                geometry: wkt
                            });
                            if (saved) toast.success('形状を保存しました。入力確認と積算の更新が必要です。');
                        } catch (e) {
                            console.error('Update failed', e);
                            notifyApiError(e, { fallback: '保存に失敗しました' });
                        }
                    });

                    canvas.add(circle);
                    return circle;
                });

                canvas.renderAll();
            };
        }

        drawGrid(canvas);

        if (!hasAutoFittedRef.current) {
            autoFit();
            hasAutoFittedRef.current = true;
        }

        suspendSelectionRef.current = false;
    }, [currentProject, currentFloorId, width, height, isAiPreviewMode, hiddenTypes, drawGrid, autoFit, showAllFloors, aiAnalysisResult, aiBackgroundImage, fabricRef, suspendSelectionRef]);

    // Reset AutoFit flag when floor changes
    useEffect(() => {
        hasAutoFittedRef.current = false;
    }, [currentFloorId]);


    // 計測モード（2026-07-28 フェーズ2-3: 旧実装はボタンとオーバーレイのみの偽UIだった）
    // 1クリック目=始点・2クリック目=終点で距離(m)を表示。次のクリックで新しい計測を開始。
    const measureStartRef = useRef<{ x: number; y: number } | null>(null);
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!canvas) return;
        measureModeRef.current = isMeasurementMode;

        const removeArtifacts = () => {
            canvas.getObjects()
                .filter((o) => (o as CustomFabricObject & { isMeasurement?: boolean }).isMeasurement)
                .forEach((o) => canvas.remove(o));
        };

        if (!isMeasurementMode) {
            removeArtifacts();
            measureStartRef.current = null;
            canvas.skipTargetFind = false;
            canvas.selection = true;
            canvas.defaultCursor = 'default';
            canvas.requestRenderAll();
            return;
        }

        canvas.skipTargetFind = true;   // 部材を掴まずクリック座標だけ拾う
        canvas.selection = false;
        canvas.defaultCursor = 'crosshair';

        const markerProps = { selectable: false, evented: false, isMeasurement: true } as Record<string, unknown>;
        const onDown = (opt: { e: Event }) => {
            const evt = opt.e;
            if (evt instanceof MouseEvent && (evt.altKey || evt.button !== 0)) return;  // パン操作は素通し
            const p = canvas.getScenePoint(evt as MouseEvent);
            if (!measureStartRef.current) {
                removeArtifacts();
                measureStartRef.current = { x: p.x, y: p.y };
                canvas.add(new Circle({
                    left: p.x - 4 / zoom, top: p.y - 4 / zoom, radius: 4 / zoom,
                    fill: '#fbbf24', ...markerProps,
                }));
            } else {
                const s0 = measureStartRef.current;
                measureStartRef.current = null;
                const distM = coordinateService.pixelsToMeters(Math.hypot(p.x - s0.x, p.y - s0.y));
                canvas.add(new Line([s0.x, s0.y, p.x, p.y], {
                    stroke: '#fbbf24', strokeWidth: 2 / zoom, strokeDashArray: [6 / zoom, 4 / zoom],
                    ...markerProps,
                }));
                canvas.add(new Circle({
                    left: p.x - 4 / zoom, top: p.y - 4 / zoom, radius: 4 / zoom,
                    fill: '#fbbf24', ...markerProps,
                }));
                canvas.add(new Text(`${distM.toFixed(2)} m`, {
                    left: (s0.x + p.x) / 2 + 8 / zoom,
                    top: (s0.y + p.y) / 2 - 10 / zoom,
                    fontSize: 16 / zoom,
                    fill: '#fbbf24',
                    backgroundColor: 'rgba(10,10,15,0.85)',
                    ...markerProps,
                }));
            }
            canvas.requestRenderAll();
        };
        canvas.on('mouse:down', onDown);
        return () => {
            canvas.off('mouse:down', onDown);
        };
    }, [isMeasurementMode, zoom, fabricRef, measureModeRef]);


    // 作図モード（2026-07-29 フェーズ2-5: キャンバス上のドラッグで部材を新規作成）
    // 旧実装は「部材追加＝原点(0,0)に生成→数値手入力」のみで、図面を見ながら配置できなかった
    const drawStartRef = useRef<{ x: number; y: number } | null>(null);
    const drawPreviewRef = useRef<Rect | null>(null);
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!canvas) return;
        drawModeRef.current = !!drawMode;

        if (!drawMode) {
            if (drawPreviewRef.current) {
                canvas.remove(drawPreviewRef.current);
                drawPreviewRef.current = null;
            }
            drawStartRef.current = null;
            if (!isMeasurementMode) {
                canvas.skipTargetFind = false;
                canvas.selection = true;
                canvas.defaultCursor = 'default';
            }
            return;
        }

        canvas.skipTargetFind = true;
        canvas.selection = false;
        canvas.defaultCursor = 'crosshair';

        const DEFAULT_HEIGHTS: Record<string, number> = {
            COL: 3.0, WAL: 3.0, GIR: 0.6, BEM: 0.5, SLB: 0.15, FND: 0.8, FGB: 0.8,
        };

        const onDown = (opt: { e: Event }) => {
            const evt = opt.e;
            if (evt instanceof MouseEvent && (evt.altKey || evt.button !== 0)) return;
            const pnt = canvas.getScenePoint(evt as MouseEvent);
            drawStartRef.current = { x: pnt.x, y: pnt.y };
            const preview = new Rect({
                left: pnt.x, top: pnt.y, width: 1, height: 1,
                fill: 'rgba(96,165,250,0.2)', stroke: '#60a5fa',
                strokeWidth: 1.5 / zoom, strokeDashArray: [6 / zoom, 4 / zoom],
                selectable: false, evented: false,
            });
            drawPreviewRef.current = preview;
            canvas.add(preview);
        };
        const onMove = (opt: { e: Event }) => {
            const start = drawStartRef.current;
            const preview = drawPreviewRef.current;
            if (!start || !preview) return;
            const pnt = canvas.getScenePoint(opt.e as MouseEvent);
            preview.set({
                left: Math.min(start.x, pnt.x), top: Math.min(start.y, pnt.y),
                width: Math.abs(pnt.x - start.x), height: Math.abs(pnt.y - start.y),
            });
            canvas.requestRenderAll();
        };
        const onUp = async (opt: { e: Event }) => {
            const start = drawStartRef.current;
            drawStartRef.current = null;
            const preview = drawPreviewRef.current;
            if (preview) { canvas.remove(preview); drawPreviewRef.current = null; }
            if (!start || !currentProject || !currentFloorId) return;
            const pnt = canvas.getScenePoint(opt.e as MouseEvent);

            const widthM = coordinateService.pixelsToMeters(Math.abs(pnt.x - start.x));
            const depthM = coordinateService.pixelsToMeters(Math.abs(pnt.y - start.y));
            if (widthM < 0.05 || depthM < 0.05) {
                toast.info('小さすぎます。ドラッグで範囲を指定してください');
                canvas.requestRenderAll();
                return;
            }
            const centerWorld = coordinateService.screenToWorld({
                x: (start.x + pnt.x) / 2, y: (start.y + pnt.y) / 2,
            });
            const floor = currentProject.floors.find(f => f.id === currentFloorId);
            const h = DEFAULT_HEIGHTS[drawMode] ?? 3.0;
            const count = (floor?.members ?? []).filter(m => m.type === drawMode && !m.is_deleted).length;
            try {
                const { membersApi } = await import('@/services/api');
                await membersApi.create(currentFloorId, {
                    type: drawMode,
                    name: `${drawMode}-${count + 1}`,
                    width: Math.round(widthM * 100) / 100,
                    depth: Math.round(depthM * 100) / 100,
                    height: h,
                    pos_x: Math.round(centerWorld.x * 100) / 100,
                    pos_y: Math.round(centerWorld.y * 100) / 100,
                    pos_z: (floor?.elevation ?? 0) + h / 2,
                });
                await useProjectStore.getState().fetchProject(currentProject.id);
                toast.success(`${drawMode}-${count + 1} を作成しました（${widthM.toFixed(2)}×${depthM.toFixed(2)}m・高さ${h}m）`);
            } catch (e: any) {
                notifyApiError(e, { fallback: '部材の作成に失敗しました' });
            }
        };
        canvas.on('mouse:down', onDown);
        canvas.on('mouse:move', onMove);
        canvas.on('mouse:up', onUp);
        return () => {
            canvas.off('mouse:down', onDown);
            canvas.off('mouse:move', onMove);
            canvas.off('mouse:up', onUp);
        };
    }, [drawMode, isMeasurementMode, zoom, fabricRef, drawModeRef, currentProject, currentFloorId]);

    // Selection style & Auto-Zoom
    const autoFitCallback = useCallback(() => autoFit(), [autoFit]);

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

            obj.set({
                stroke: isSelected ? SELECTION_STROKE_COLOR : (MEMBER_COLORS[memberType] || MEMBER_COLORS.OTH),
                strokeWidth: isSelected ? SELECTION_STROKE_WIDTH / zoom : 1 / zoom,
                strokeDashArray: (isSelected) ? undefined : obj.strokeDashArray
            });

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

        // 強制オートズーム（部材を選ぶたびに視点ジャンプ）は 2026-07-28 廃止。
        // 図面の文脈を保ったまま選択できる。全体表示はツールバーの autoFit ボタンで明示実行

    }, [selectedMemberIds, zoom, width, height, fabricRef]);

    return (
        <div className="relative w-full h-full group">
            <canvas ref={canvasRef} />
            {/* Controls */}
            <div className="absolute bottom-4 right-4 flex gap-2 z-10">
                <div className="bg-black/70 text-white px-2 py-1 rounded text-xs font-mono">
                    Zoom: {(zoom * 100).toFixed(0)}%
                </div>
                <button
                    onClick={autoFitCallback}
                    aria-label="画面にフィット"
                    className="p-2 bg-gray-800 hover:bg-gray-700 text-white rounded"
                    title="Auto Fit"
                >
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
                    <button
                        onClick={() => useProjectStore.getState().setAiPreviewMode(false)}
                        aria-label="AIプレビューをキャンセル"
                        className="px-4 py-2 bg-gray-600 text-white rounded"
                    >
                        Cancel
                    </button>
                </div>
            )}
        </div>
    );
}
