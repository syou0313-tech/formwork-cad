/**
 * useFabricCanvas
 * Fabric.js キャンバスの初期化・イベントハンドラ登録を担うカスタムフック
 */
import { useEffect, useRef, useCallback } from 'react';
import {
    Canvas,
    Line,
    Point,
    TPointerEventInfo,
    FabricObject,
    TMat2D,
} from 'fabric';
import { coordinateService } from '@/services/CoordinateService';
import {
    CANVAS_BACKGROUND_COLOR,
    GRID_LINE_COLOR,
    GRID_AXIS_COLOR_X,
    GRID_AXIS_COLOR_Y,
    ZOOM_MIN,
    ZOOM_MAX,
} from '@/components/canvas/constants';

// 部材・通り芯・背景の座標は左上原点を前提とする。Fabric 7の既定変更でずらさない。
FabricObject.ownDefaults.originX = 'left';
FabricObject.ownDefaults.originY = 'top';

interface CustomFabricObject extends FabricObject {
    memberId?: string;
    memberType?: string;
    isGridLine?: boolean;
}

interface UseFabricCanvasOptions {
    width: number;
    height: number;
    onSetSelection: (ids: string[]) => void;
    onClearSelection: () => void;
    onZoomChange: (zoom: number) => void;
}

export function useFabricCanvas({
    width,
    height,
    onSetSelection,
    onClearSelection,
    onZoomChange,
}: UseFabricCanvasOptions) {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const fabricRef = useRef<Canvas | null>(null);

    // グリッド描画関数 (Viewport依存)
    // 再構築中の選択イベント抑止（FabricCanvas の rebuild が set/clear する）
    const suspendSelectionRef = useRef(false);
    // 計測/作図モード中はパン・選択を止め、クリックをモード操作として扱う（FabricCanvas が set する）
    const measureModeRef = useRef(false);
    const drawModeRef = useRef(false);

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

        const canvasWidth = canvas.width;
        const canvasHeight = canvas.height;

        const baseScale = coordinateService.getScale();

        let worldStepMeters = 1;
        if (zoom < 0.5) worldStepMeters = 5;
        if (zoom < 0.1) worldStepMeters = 10;

        const worldStepPx = worldStepMeters * baseScale;

        const tl = { x: (0 - offsetX) / zoom, y: (0 - offsetY) / zoom };
        const br = { x: (canvasWidth - offsetX) / zoom, y: (canvasHeight - offsetY) / zoom };

        const firstX = Math.floor(tl.x / worldStepPx) * worldStepPx;
        const firstY = Math.floor(tl.y / worldStepPx) * worldStepPx;

        const lines = [];

        // Vertical Lines
        for (let x = firstX; x < br.x; x += worldStepPx) {
            const isOriginX = Math.abs(x - coordinateService.getOrigin().x) < 1;
            const line = new Line([x, tl.y, x, br.y], {
                stroke: isOriginX ? GRID_AXIS_COLOR_Y : GRID_LINE_COLOR,
                strokeWidth: 1 / zoom,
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
                stroke: isOriginY ? GRID_AXIS_COLOR_X : GRID_LINE_COLOR,
                strokeWidth: 1 / zoom,
                selectable: false,
                evented: false,
                excludeFromExport: true,
            }) as CustomFabricObject;
            line.isGridLine = true;
            lines.push(line);
        }

        canvas.add(...lines);
        lines.forEach(l => canvas.moveObjectTo(l, 0));
    }, []);

    // Auto-Fit Logic
    const autoFit = useCallback(() => {
        const canvas = fabricRef.current;
        if (!canvas) return;

        const objects = canvas.getObjects().filter(o => !(o as CustomFabricObject).isGridLine);
        if (objects.length === 0) {
            canvas.setViewportTransform([1, 0, 0, 1, 0, 0] as TMat2D);
            onZoomChange(1);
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

        if (scale > 2) scale = 2;
        if (scale < 0.1) scale = 0.1;

        const centerX = (minX + maxX) / 2;
        const centerY = (minY + maxY) / 2;

        const vpCenterX = canvas.width / 2;
        const vpCenterY = canvas.height / 2;

        const offsetX = vpCenterX - centerX * scale;
        const offsetY = vpCenterY - centerY * scale;

        canvas.setViewportTransform([scale, 0, 0, scale, offsetX, offsetY] as TMat2D);
        onZoomChange(scale);
        drawGrid(canvas);
        canvas.requestRenderAll();
    }, [drawGrid, onZoomChange]);

    // Canvas初期化
    useEffect(() => {
        if (!canvasRef.current) return;

        const canvas = new Canvas(canvasRef.current, {
            width,
            height,
            backgroundColor: CANVAS_BACKGROUND_COLOR,
            selection: true,
            preserveObjectStacking: true,
            fireMiddleClick: true,
            fireRightClick: false,
            stopContextMenu: false,
        });

        fabricRef.current = canvas;

        // Zoom Handling
        canvas.on('mouse:wheel', (opt: TPointerEventInfo<WheelEvent>) => {
            const delta = opt.e.deltaY;
            let zoom = canvas.getZoom();

            const absDelta = Math.abs(delta);
            let factor: number;
            if (absDelta > 50) {
                factor = delta > 0 ? 0.9 : 1.1;
            } else {
                factor = 1 - delta * 0.003;
            }
            zoom *= factor;

            if (zoom > ZOOM_MAX) zoom = ZOOM_MAX;
            if (zoom < ZOOM_MIN) zoom = ZOOM_MIN;

            canvas.zoomToPoint(new Point(opt.e.offsetX, opt.e.offsetY), zoom);

            opt.e.preventDefault();
            opt.e.stopPropagation();

            onZoomChange(zoom);
            drawGrid(canvas);
        });

        // Pan Handling
        let isDragging = false;
        let lastPosX = 0;
        let lastPosY = 0;

        canvas.on('mouse:down', (opt: TPointerEventInfo) => {
            const evt = opt.e;
            if (!(evt instanceof MouseEvent)) return;

            const isAltOrMiddle = evt.altKey || evt.button === 1;
            const clickedOnEmpty = !opt.target;

            if ((measureModeRef.current || drawModeRef.current) && !isAltOrMiddle) return;  // 計測/作図クリックをパンにしない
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

        // Selection Events（2026-07-28 フェーズ2-3 改修）
        // - 置き換え選択: getActiveObjects の全量を store に反映（旧: クリック毎に追加式で増殖）
        // - selection:updated 対応: 部材から別の部材へ直接クリックした時のイベント
        // - suspendSelectionRef: 再構築中の clear が発火する selection:cleared で
        //   選択が勝手に解除される問題の抑止（FabricCanvas 側が再構築中に true にする）
        const applySelection = () => {
            if (suspendSelectionRef.current) return;
            const ids = canvas.getActiveObjects()
                .map((obj) => (obj as CustomFabricObject).memberId)
                .filter((id): id is string => !!id);
            onSetSelection(ids);
        };
        canvas.on('selection:created', applySelection);
        canvas.on('selection:updated', applySelection);

        canvas.on('selection:cleared', () => {
            if (suspendSelectionRef.current) return;
            onClearSelection();
        });

        return () => {
            canvas.dispose();
            fabricRef.current = null;
        };
    }, [width, height, drawGrid, onSetSelection, onClearSelection, onZoomChange]);

    // サイズ変更への追従
    useEffect(() => {
        const canvas = fabricRef.current;
        if (!canvas) return;
        canvas.setDimensions({ width, height });
        drawGrid(canvas);
        canvas.requestRenderAll();
    }, [width, height, drawGrid]);

    return { canvasRef, fabricRef, drawGrid, autoFit, suspendSelectionRef, measureModeRef, drawModeRef };
}
