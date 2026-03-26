'use client';

import { useEffect, useRef, useState, useCallback } from 'react';
import { Canvas, Rect, Polygon, FabricImage, FabricText as Text, Shadow, Line, Triangle, Group, IText, Object as FabricObject, Circle, Point } from 'fabric';
import { ZoomIn, ZoomOut, Move, Square, Maximize2, Grid, Ruler, Settings, Save, Pentagon, MousePointer, Layers, Undo, Redo, HelpCircle, History } from 'lucide-react';
import InspectorPanel from './InspectorPanel';
import ContextMenu, { EstimationDialog } from './ContextMenu';
import IntegrityMonitor from './IntegrityMonitor';
import LayerPanel from './LayerPanel';
import SettingsDialog from './SettingsDialog';
import HelpDialog from './HelpDialog';
import { createEstimationItem } from '../api/estimation';
import { useJwCadInput } from '../hooks/useJwCadInput';
import { findNearestVertex } from '../utils/SnapEngine';
import { calculateNetArea } from '../utils/GeometryEngine';
import { util } from 'fabric';
// 独自部材クラスをインポート
import { Column, Beam, Wall, Slab } from '../fabric';
// Zustandストアをインポート
import { useCanvasStore } from '../store/canvasStore';
// パフォーマンス最適化ユーティリティ
import { performanceMonitor } from '../utils/performanceMonitor';
import { findIntersectingObjects } from '../utils/geometry';
// 空間オブジェクト型
import type { Object3D } from '../types/3d';
// 空間オブジェクト描画サービス
import {
    fitSpatialObjectsToView,
    renderNorthMarker,
} from '../services/spatialObjectRenderer';
import { useSpatialRenderer } from '../features/spatial-rendering';
// Coordinate System
import { coordinateSystem } from '../services/CoordinateSystem';


interface Annotation {
    id: string;
    type: 'polygon' | 'rectangle';
    points: number[];
    confidence: number;
    label: string;
    editable: boolean;
    layerId?: string; // Link to layer
    isDeduction?: boolean; // True if this shape represents a void/deduction
}

export interface Layer {
    id: string;
    name: string;
    visible: boolean;
    locked: boolean;
    color: string;
}

interface FabricCanvasProps {
    imageUrl: string;
    annotations: Annotation[];
    onAnnotationUpdate?: (id: string, newPoints: number[]) => void;
    onAnnotationAdd?: (annotation: Annotation) => void;
    onAnnotationDelete?: (id: string) => void;
    onSelect?: (id: string | null) => void;
    selectedId?: string | null; // Controlled selection state
    onMeasure?: (id: string, measurements: { area: number; unit: string }) => void; // New measurement callback
    projectId?: string; // Project ID for estimation items
    onEstimationAdded?: () => void; // Callback when estimation item is added
    width?: number; // Optional width override
    height?: number; // Optional height override
    onScaleChange?: (scale: number) => void; // Callback for scale changes logic
    // StatusBar state propagation callbacks
    onToolChange?: (tool: string) => void;
    onLayerChange?: (layer: { name: string; color: string }) => void;
    onZoomChange?: (zoom: number) => void;
    onCursorMove?: (pos: { x: number; y: number }) => void;
    onSelectionAreaChange?: (area: number | undefined) => void;
    onSaveSuccess?: () => void; // Callback when save succeeds
    onCanvasReady?: (canvas: Canvas | null) => void; // Callback when fabricCanvas is initialized
    // Spatial Object Props (FSD Architecture)
    spatialObjects?: Object3D[]; // 3D空間オブジェクト（柱・梁・壁・床）
    aiOpacity?: number; // AI表示の不透明度
    labelMode?: 'none' | 'hover' | 'always'; // ラベル表示モード
    labelContent?: 'name' | 'dimensions' | 'area'; // ラベル内容
    onElementUpdate?: (data: any) => void; // 部材編集コールバック
    // Additional Props used in page.tsx
    onElementClick?: (id: string) => void;
    isGraphMode?: boolean;
    onHistoryPush?: (command: any) => void;
    onCanvasClick?: (pos: { x: number; y: number }) => void;
}

function FabricCanvas({
    imageUrl,
    annotations,
    onAnnotationUpdate,
    onAnnotationAdd,
    onAnnotationDelete,
    onSelect,
    selectedId: externalSelectedId,
    onMeasure,
    projectId,
    onEstimationAdded,
    width,
    height,
    onScaleChange,
    onToolChange,
    onLayerChange,
    onZoomChange,
    onCursorMove,
    onSelectionAreaChange,
    onSaveSuccess,
    onCanvasReady,
    // Spatial Object Props (FSD Architecture)
    spatialObjects = [],
    aiOpacity = 0.7,
    labelMode = 'hover',
    labelContent = 'name',
    onElementUpdate,
    // New props destructuring
    onElementClick,
    isGraphMode,
    onHistoryPush,
    onCanvasClick
}: FabricCanvasProps) {
    console.log('🚀 FabricCanvas component mounted/rendered', { width, height, projectId });
    const canvasEl = useRef<HTMLCanvasElement>(null);
    const fabricCanvasRef = useRef<Canvas | null>(null);
    // Zustandストアから状態を取得
    const tool = useCanvasStore((state) => state.activeTool);
    const setTool = useCanvasStore((state) => state.setActiveTool);
    const memberType = useCanvasStore((state) => state.memberType);
    const setMemberType = useCanvasStore((state) => state.setMemberType);
    const zoom = useCanvasStore((state) => state.zoom);
    const setZoom = useCanvasStore((state) => state.setZoom);
    const layers = useCanvasStore((state) => state.layers);
    const setLayers = useCanvasStore((state) => state.setLayers);
    const activeLayerId = useCanvasStore((state) => state.activeLayerId);
    const setActiveLayerId = useCanvasStore((state) => state.setActiveLayerId);
    const showLayerPanel = useCanvasStore((state) => state.showLayerPanel);
    const setShowLayerPanel = useCanvasStore((state) => state.setShowLayerPanel);
    const selectedObjectId = useCanvasStore((state) => state.selectedObjectId);
    const setSelectedObjectId = useCanvasStore((state) => state.setSelectedObjectId);

    // 🏗️ FSD Feature: Spatial Rendering
    const { renderObjects, updateLabelSettings } = useSpatialRenderer({
        fabricRef: fabricCanvasRef,
        aiOpacity,
        labelMode,
        labelContent,
        tool
    });



    // 外部からのselectedIdとストアのselectedObjectIdを統合
    const selectedId = externalSelectedId !== undefined ? externalSelectedId : selectedObjectId;

    const [isLoaded, setIsLoaded] = useState(false);

    // 🏗️ FSD Feature: Spatial Rendering Trigger
    useEffect(() => {
        if (!fabricCanvasRef.current || !isLoaded) return;

        console.log('🔄 [DEBUG] Triggering renderObjects', {
            objects: spatialObjects.length,
            sample: spatialObjects[0],
            canvas: !!fabricCanvasRef.current
        });




        console.log('🔄 [DEBUG] Calling renderObjects (Original Logic)');
        try {
            renderObjects(spatialObjects);
            console.log('✅ [DEBUG] renderObjects completed successfully');
        } catch (error) {
            console.error('❌ [DEBUG] renderObjects failed:', error);
        }

        // 🚨 救済措置: 正規描画で何も表示されなかった場合、簡易描画を行う
        // これにより「何も見えない」状態を回避する
        if (fabricCanvasRef.current && spatialObjects.length > 0) {
            const canvas = fabricCanvasRef.current;
            const renderedCount = canvas.getObjects().filter((o: any) => o.isSpatialObject).length;

            if (renderedCount === 0) {
                console.warn(`⚠️ 正規描画でオブジェクトが生成されませんでした (Count: 0/${spatialObjects.length})。簡易モードで描画します。`);

                spatialObjects.forEach((obj, index) => {
                    // 座標変換: 1m = 100px (仮定)
                    const x_px = obj.position[0] * 100;
                    const y_px = obj.position[2] * 100; // Z is Y in 2D

                    // 色分け: Column=Blue, Beam=Yellow, Wall=Green
                    let color = 'gray';
                    if (obj.type === 'column') color = 'rgba(6, 182, 212, 0.5)'; // Cyan
                    if (obj.type === 'beam') color = 'rgba(234, 179, 8, 0.5)'; // Yellow
                    if (obj.type === 'wall') color = 'rgba(59, 130, 246, 0.5)'; // Blue

                    const debugShape = new Circle({
                        left: x_px,
                        top: y_px,
                        radius: 20,
                        fill: color,
                        stroke: 'white',
                        strokeWidth: 2,
                        originX: 'center',
                        originY: 'center'
                    });

                    // 空間オブジェクトとしてマーク（Fit View用）
                    (debugShape as any).isSpatialObject = true;
                    (debugShape as any).spatialObjectId = obj.id;

                    canvas.add(debugShape);
                });
                console.log('✅ 簡易モードでの描画が完了しました');
            }
        }

        // Auto-fit if data exists (and potentially if no image)
        if (spatialObjects.length > 0) {
            console.log('🔄 Auto-fitting spatial objects to view...');
            fitSpatialObjectsToView(fabricCanvasRef.current, setZoom);
        }
    }, [spatialObjects, isLoaded, renderObjects, setZoom]);

    // Snapshot Diff State
    const [isCompareMode, setIsCompareMode] = useState(false);
    const initialSnapshotRef = useRef<string | null>(null); // Store JSON of initial load
    const snapshotGroupRef = useRef<Group | null>(null); // Visual group for ghost objects

    // JW_CAD Input Hook
    const { mouseState, isChord } = useJwCadInput();
    const [zoomHistory, setZoomHistory] = useState<number[]>([1]);

    // Polygon drawing state
    const [isDrawingPolygon, setIsDrawingPolygon] = useState(false);
    const [polygonPoints, setPolygonPoints] = useState<{ x: number, y: number }[]>([]);
    const tempPolygonRef = useRef<Polygon | null>(null);
    const polygonMarkersRef = useRef<Circle[]>([]);

    // Rectangle drawing state
    const [isDrawingRect, setIsDrawingRect] = useState(false);
    const rectStartRef = useRef<{ x: number, y: number } | null>(null);
    const tempRectRef = useRef<Rect | null>(null);

    // Snap settings
    const [snapEnabled, setSnapEnabled] = useState(true);
    const [gridSize, setGridSize] = useState(25); // px
    const [snapThreshold, setSnapThreshold] = useState(10); // px





    // Dialog State
    const [settingsOpen, setSettingsOpen] = useState(false);
    const [helpOpen, setHelpOpen] = useState(false);

    // Load settings from localStorage
    useEffect(() => {
        const savedGrid = localStorage.getItem('jwcad_settings_grid');
        const savedSnap = localStorage.getItem('jwcad_settings_snap');
        if (savedGrid) setGridSize(parseInt(savedGrid));
        if (savedSnap) setSnapThreshold(parseInt(savedSnap));
    }, []);

    const handleSaveSettings = (newGrid: number, newSnap: number) => {
        setGridSize(newGrid);
        setSnapThreshold(newSnap);
        localStorage.setItem('jwcad_settings_grid', newGrid.toString());
        localStorage.setItem('jwcad_settings_snap', newSnap.toString());
    };
    const [activeSnapPoint, setActiveSnapPoint] = useState<Point | null>(null);
    const activeSnapPointRef = useRef<Point | null>(null);
    const cursorTooltipRef = useRef<any>(null); // Tooltip for measurements

    // Sync Ref with State for event handlers
    useEffect(() => {
        activeSnapPointRef.current = activeSnapPoint;
    }, [activeSnapPoint]);

    // History for Undo/Redoap marker

    // Dimension & Scale settings
    const [scale, setScale] = useState<number>(1); // 1px = 1mm (default)
    const [showCalibration, setShowCalibration] = useState(false);
    const [calibrationDistance, setCalibrationDistance] = useState<string>('1000');

    // Persistence state
    const [isSaving, setIsSaving] = useState(false);

    // Tooltip for real-time dimension display
    const [hoverTooltip, setHoverTooltip] = useState<{ x: number, y: number, text: string } | null>(null);

    // Inspector state
    const [activeObject, setActiveObject] = useState<any>(null);

    // Context menu state
    const [contextMenu, setContextMenu] = useState<{ x: number; y: number; object: any } | null>(null);
    const [showEstimationDialog, setShowEstimationDialog] = useState(false);
    const [selectedShapeForEstimation, setSelectedShapeForEstimation] = useState<FabricObject | null>(null);

    // Undo/Redo State
    const [history, setHistory] = useState<string[]>([]);
    const [historyStep, setHistoryStep] = useState<number>(-1);
    const isHistoryLocked = useRef(false);

    // Initial load tracking
    const historyInitDone = useRef(false);

    // Temp objects for measuring
    const tempMeasureRef = useRef<{
        line: Line | null;
        arrow1: Triangle | null;
        arrow2: Triangle | null;
        text: IText | null;
        start: { x: number; y: number } | null;
    }>({ line: null, arrow1: null, arrow2: null, text: null, start: null });

    // Snapshot Compare Logic
    const toggleCompareMode = useCallback(() => {
        if (!fabricCanvasRef.current || !initialSnapshotRef.current) {
            if (!initialSnapshotRef.current) alert('No initial snapshot available to compare.');
            return;
        }
        const canvas = fabricCanvasRef.current;

        if (isCompareMode) {
            // Turn OFF
            if (snapshotGroupRef.current) {
                canvas.remove(snapshotGroupRef.current);
                snapshotGroupRef.current = null;
            }
            setIsCompareMode(false);
            canvas.requestRenderAll();
        } else {
            // Turn ON
            const json = JSON.parse(initialSnapshotRef.current);
            // Fabric v6: util.enlivenObjects returns Promise<FabricObject[]>
            util.enlivenObjects(json.objects).then((objects: any[]) => { // Cast to any[] to avoid strict type mismatch with Gradients/Shadows
                objects.forEach((obj: any) => {
                    obj.set({
                        stroke: 'red',
                        fill: 'rgba(255, 0, 0, 0.1)',
                        selectable: false,
                        evented: false,
                        opacity: 0.6,
                        excludeFromExport: true
                    });
                });
                const group = new Group(objects as FabricObject[], { selectable: false, evented: false, excludeFromExport: true });
                canvas.add(group);
                canvas.sendObjectToBack(group); // Correct method in v6

                // If background image exists, make sure it stays at very bottom?
                // Canvas background image is property, so objects are always on top. Correct.

                snapshotGroupRef.current = group;
                canvas.requestRenderAll();
            });
            setIsCompareMode(true);
        }
    }, [isCompareMode]);

    // Capture Initial Snapshot
    useEffect(() => {
        if (isLoaded && fabricCanvasRef.current && annotations.length > 0 && !initialSnapshotRef.current) {
            const canvas = fabricCanvasRef.current;
            // Capture after a short delay to ensure rendering matches props
            const timer = setTimeout(() => {
                if (!initialSnapshotRef.current) {
                    initialSnapshotRef.current = JSON.stringify(canvas.toObject(['annotationId', 'id', 'label', 'confidence', 'editable', 'layerId', 'isDeduction']));
                    console.log('📸 Initial Snapshot Captured for Diff');
                }
            }, 1000);
            return () => clearTimeout(timer);
        }
    }, [isLoaded, annotations]);

    // ========== Shape Measurement Functions ==========

    /**
     * Calculate rectangle area in m²
     * @param width - Width in pixels
     * @param height - Height in pixels
     * @param scale - Scale factor (1px = scale mm)
     * @returns Area in m²
     */
    const calculateRectangleArea = (width: number, height: number, scale: number): number => {
        // Convert px to mm, then to m²
        const widthMm = width * scale;
        const heightMm = height * scale;
        const areaM2 = (widthMm * heightMm) / 1000000; // mm² to m²
        return Math.round(areaM2 * 100) / 100; // Round to 2 decimal places
    };

    /**
     * Calculate polygon area in m² using Shoelace formula
     * @param points - Array of {x, y} points in pixels
     * @param scale - Scale factor (1px = scale mm)
     * @returns Area in m²
     */
    const calculatePolygonArea = (points: { x: number, y: number }[], scale: number): number => {
        if (points.length < 3) return 0;

        // Shoelace formula
        let area = 0;
        for (let i = 0; i < points.length; i++) {
            const j = (i + 1) % points.length;
            area += points[i].x * points[j].y;
            area -= points[j].x * points[i].y;
        }
        area = Math.abs(area) / 2;

        // Convert px² to mm² to m²
        const areaMm2 = area * scale * scale;
        const areaM2 = areaMm2 / 1000000;
        return Math.round(areaM2 * 100) / 100; // Round to 2 decimal places
    };

    /**
     * Get shape measurements from a Fabric object
     * @param obj - Fabric object (Rect or Polygon)
     * @param scale - Scale factor (1px = scale mm)
     * @returns Object with area and type
     */
    const getShapeMeasurements = (obj: any, scale: number): { area: number; type: 'rectangle' | 'polygon' | null } => {
        if (!obj) return { area: 0, type: null };

        if (obj.type === 'rect') {
            const width = obj.width * (obj.scaleX || 1);
            const height = obj.height * (obj.scaleY || 1);
            return {
                area: calculateRectangleArea(width, height, scale),
                type: 'rectangle'
            };
        } else if (obj.type === 'polygon') {
            const points = obj.points as { x: number, y: number }[];
            return {
                area: calculatePolygonArea(points, scale),
                type: 'polygon'
            };
        }

        return { area: 0, type: null };
    };

    // Handle adding shape to estimation
    const handleAddToEstimation = () => {
        if (!contextMenu) return;
        setSelectedShapeForEstimation(contextMenu.object);
        setShowEstimationDialog(true);
    };

    const [tick, setTick] = useState(0); // Force re-render trigger

    const handleToggleDeduction = () => {
        if (!contextMenu || !contextMenu.object || !fabricCanvasRef.current) return;
        const canvas = fabricCanvasRef.current;
        const obj = contextMenu.object;
        const isDeduction = !(obj.isDeduction);
        obj.isDeduction = isDeduction;

        // Update visual
        const color = isDeduction ? '#ff0000' : (obj.originalColor || obj.stroke || '#007bff');
        obj.set({
            stroke: color,
            fill: isDeduction ? 'rgba(255, 0, 0, 0.3)' : 'rgba(0, 123, 255, 0.3)'
        });

        canvas.renderAll();
        setContextMenu(null);
        setTick(t => t + 1); // Trigger re-calculation for InspectorPanel
    };

    const handleEstimationConfirm = async (data: { name: string; unit: string; unitPrice: number }) => {
        if (!selectedShapeForEstimation || !projectId) return;

        const measurements = getShapeMeasurements(selectedShapeForEstimation, scale);

        // Prepare shape data
        let shapeData: any = { category: 'other' };

        if ((selectedShapeForEstimation as any).type === 'polygon') {
            // Ensure points are simple objects and map to correct format
            const rawPoints = (selectedShapeForEstimation as any).points || [];
            shapeData.polygon_vertices = rawPoints.map((p: any) => ({ x: p.x, y: p.y }));
        } else {
            // Rect -> Convert to 4 points polygon_vertices
            const left = selectedShapeForEstimation.left || 0;
            const top = selectedShapeForEstimation.top || 0;
            const width = (selectedShapeForEstimation.width || 0) * (selectedShapeForEstimation.scaleX || 1);
            const height = (selectedShapeForEstimation.height || 0) * (selectedShapeForEstimation.scaleY || 1);

            shapeData.polygon_vertices = [
                { x: left, y: top },
                { x: left + width, y: top },
                { x: left + width, y: top + height },
                { x: left, y: top + height }
            ];
        }

        try {
            // Save to database
            const result = await createEstimationItem({
                project_id: projectId,
                name: data.name,
                quantity: (selectedShapeForEstimation as any).isDeduction ? -measurements.area : measurements.area,
                unit: data.unit,
                unit_price: data.unitPrice,
                shape_type: measurements.type || undefined,
                shape_data: shapeData
            });

            // Link shape to estimation item (Phase 4)
            if (result && result.id && selectedShapeForEstimation && fabricCanvasRef.current) {
                selectedShapeForEstimation.set('estimationItemId', result.id);
                fabricCanvasRef.current.renderAll();
            }

            // Close dialog
            setShowEstimationDialog(false);
            setSelectedShapeForEstimation(null);
            setContextMenu(null);

            // Trigger EstimationPanel refresh
            if (onEstimationAdded) {
                onEstimationAdded();
            }

            alert(`積算項目「${data.name}」を追加しました`);
        } catch (error) {
            console.error('Failed to add estimation item:', error);
            alert('積算項目の追加に失敗しました');
        }
    };

    // JW_CAD Zoom Operations
    const handleZoomAll = useCallback(() => {
        if (!fabricCanvasRef.current) return;
        const canvas = fabricCanvasRef.current;

        const objects = canvas.getObjects();
        if (objects.length === 0) return;

        // Calculate bounding box of all objects
        let minX = Infinity, minY = Infinity;
        let maxX = -Infinity, maxY = -Infinity;

        objects.forEach(obj => {
            const bound = obj.getBoundingRect();
            minX = Math.min(minX, bound.left);
            minY = Math.min(minY, bound.top);
            maxX = Math.max(maxX, bound.left + bound.width);
            maxY = Math.max(maxY, bound.top + bound.height);
        });

        const boundsWidth = maxX - minX;
        const boundsHeight = maxY - minY;
        const canvasWidth = canvas.getWidth();
        const canvasHeight = canvas.getHeight();

        // Calculate zoom to fit (with 10% margin)
        const zoomX = (canvasWidth * 0.9) / boundsWidth;
        const zoomY = (canvasHeight * 0.9) / boundsHeight;
        const newZoom = Math.min(zoomX, zoomY);

        // Calculate center
        const centerX = (minX + maxX) / 2;
        const centerY = (minY + maxY) / 2;

        canvas.setZoom(newZoom);
        canvas.absolutePan(new Point(
            canvasWidth / 2 - centerX * newZoom,
            canvasHeight / 2 - centerY * newZoom
        ));

        setZoom(newZoom);
        setZoomHistory(prev => [...prev, newZoom]);
        canvas.requestRenderAll();
    }, []);

    const handleZoomOut = useCallback(() => {
        if (!fabricCanvasRef.current) return;
        const canvas = fabricCanvasRef.current;

        const currentZoom = canvas.getZoom();
        const newZoom = currentZoom * 0.5; // 50% zoom out

        const center = new Point(canvas.getWidth() / 2, canvas.getHeight() / 2);
        canvas.zoomToPoint(center, newZoom);

        setZoom(newZoom);
        setZoomHistory(prev => [...prev, newZoom]);
        canvas.requestRenderAll();
    }, []);

    const handleZoomPrev = useCallback(() => {
        if (!fabricCanvasRef.current || zoomHistory.length < 2) return;
        const canvas = fabricCanvasRef.current;

        const newHistory = [...zoomHistory];
        newHistory.pop(); // Remove current zoom
        const prevZoom = newHistory[newHistory.length - 1];

        const center = new Point(canvas.getWidth() / 2, canvas.getHeight() / 2);
        canvas.zoomToPoint(center, prevZoom);

        setZoom(prevZoom);
        setZoomHistory(newHistory);
        canvas.requestRenderAll();
    }, [zoomHistory]);

    const handleZoomWin = useCallback((start: Point, end: Point) => {
        if (!fabricCanvasRef.current || !canvasEl.current) return;
        const canvas = fabricCanvasRef.current;
        const rect = canvasEl.current.getBoundingClientRect();

        // Screen coords to Canvas pixel coords (relative to canvas element)
        const startX = start.x - rect.left;
        const startY = start.y - rect.top;
        const endX = end.x - rect.left;
        const endY = end.y - rect.top;

        const width = Math.abs(endX - startX);
        const height = Math.abs(endY - startY);

        // Avoid division by zero and too small zoom
        if (width < 5 || height < 5) return;

        // Calculate zoom to fit the rectangle
        const zoomX = canvas.getWidth() / width;
        const zoomY = canvas.getHeight() / height;
        const newZoom = Math.min(zoomX, zoomY) * 0.9; // 90% to add margin

        // Logic to center the selected area
        // 1. Find center of selection in screen pixels (relative to canvas)
        const centerX = (startX + endX) / 2;
        const centerY = (startY + endY) / 2;

        // 2. Convert to logical coordinates (scene point)
        const vpt = canvas.viewportTransform || [1, 0, 0, 1, 0, 0];
        const invertedVpt = util.invertTransform(vpt);
        const logicalCenter = util.transformPoint(new Point(centerX, centerY), invertedVpt);

        // 3. Calculate new Pan to place logicalCenter at screen center (W/2, H/2)
        // Screen = Logical * Zoom + Pan
        // W/2 = Logical.x * newZoom + PanX
        // PanX = W/2 - Logical.x * newZoom
        const panX = canvas.getWidth() / 2 - logicalCenter.x * newZoom;
        const panY = canvas.getHeight() / 2 - logicalCenter.y * newZoom;

        canvas.setViewportTransform([newZoom, 0, 0, newZoom, panX, panY]);
        canvas.setZoom(newZoom);
        setZoom(newZoom);
        setZoomHistory(prev => [...prev, newZoom]);
        canvas.requestRenderAll();
    }, []);

    // JW_CAD: Disable right-click context menu
    useEffect(() => {
        const canvasElement = canvasEl.current;
        if (!canvasElement) return;

        const handleContextMenu = (e: MouseEvent) => {
            e.preventDefault();
            return false;
        };

        canvasElement.addEventListener('contextmenu', handleContextMenu);

        return () => {
            canvasElement.removeEventListener('contextmenu', handleContextMenu);
        };
    }, []);

    // JW_CAD: Gesture handler (with mode separation)
    useEffect(() => {
        const handleGesture = (e: Event) => {
            const customEvent = e as CustomEvent<{ type: string; start?: Point; end?: Point }>;
            const { type, start, end } = customEvent.detail;

            // MODE SEPARATION: Skip zoom operations during drawing
            if (isDrawingPolygon || isDrawingRect) {
                console.log('⏸️ Drawing mode active - ignoring zoom gesture');
                return;
            }

            switch (type) {
                case 'ZOOM_ALL':
                    handleZoomAll();
                    break;
                case 'ZOOM_OUT':
                    handleZoomOut();
                    break;
                case 'ZOOM_PREV':
                    handleZoomPrev();
                    break;
                case 'ZOOM_WIN':
                    if (start && end) {
                        handleZoomWin(start, end);
                    }
                    break;
            }
        };

        window.addEventListener('jwcad:gesture', handleGesture);
        return () => {
            window.removeEventListener('jwcad:gesture', handleGesture);
        };
    }, [handleZoomAll, handleZoomOut, handleZoomPrev, handleZoomWin, isDrawingPolygon, isDrawingRect]);

    // JW_CAD: Click handler (right-click snap, left-click free point)
    useEffect(() => {
        const snapMarkerRef = { current: null as Rect | null };

        const handleJwCadClick = (e: Event) => {
            const customEvent = e as CustomEvent<{ type: string; position: Point; snapPoint?: Point }>;
            const { type, position } = customEvent.detail;
            const canvas = fabricCanvasRef.current;
            if (!canvas) return;

            // Convert screen coordinates to canvas coordinates
            const pointer = canvas.getPointer({ clientX: position.x, clientY: position.y } as any);

            if (type === 'RIGHT_SNAP') {
                // Right-click: Snap point detection
                const snap = findNearestVertex(pointer, canvas.getObjects(), snapThreshold);

                if (snap) {
                    // Remove existing marker
                    if (snapMarkerRef.current) {
                        canvas.remove(snapMarkerRef.current);
                    }

                    // Show red square marker
                    const marker = new Rect({
                        left: snap.point.x - 5,
                        top: snap.point.y - 5,
                        width: 10,
                        height: 10,
                        fill: 'transparent',
                        stroke: 'red',
                        strokeWidth: 2,
                        selectable: false,
                        evented: false,
                        excludeFromExport: true
                    });

                    canvas.add(marker);
                    snapMarkerRef.current = marker;
                    canvas.renderAll();

                    // Auto-remove after 1 second
                    setTimeout(() => {
                        if (snapMarkerRef.current === marker) {
                            canvas.remove(marker);
                            snapMarkerRef.current = null;
                            canvas.renderAll();
                        }
                    }, 1000);

                    console.log('✅ Snap point found:', snap);
                } else {
                    console.log('❌ 点がありません (No snap point found)');
                }
            } else if (type === 'LEFT_FREE') {
                // Left-click: Free point
                console.log('✅ Free point:', pointer);
            }
        };

        window.addEventListener('jwcad:click', handleJwCadClick as EventListener);

        return () => {
            window.removeEventListener('jwcad:click', handleJwCadClick as EventListener);
            // Cleanup marker if exists
            if (snapMarkerRef.current && fabricCanvasRef.current) {
                fabricCanvasRef.current.remove(snapMarkerRef.current);
            }
        };
    }, [snapThreshold]);

    // JW_CAD: Snap marker rendering (after:render hook) & Update Logic
    useEffect(() => {
        if (!fabricCanvasRef.current || !isLoaded) return;
        const canvas = fabricCanvasRef.current;

        // Marker Drawing
        const handleAfterRender = (opt: any) => {
            if (!activeSnapPoint) return;

            const ctx = opt.ctx;
            ctx.save();
            ctx.strokeStyle = 'red';
            ctx.lineWidth = 2 / zoom; // Adjust for zoom

            const size = 5 / zoom;
            ctx.strokeRect(
                activeSnapPoint.x - size,
                activeSnapPoint.y - size,
                size * 2,
                size * 2
            );
            ctx.restore();
        };

        // Marker Update on Move
        const handleMouseMoveSnap = (opt: any) => {
            if (!snapEnabled) {
                if (activeSnapPoint) setActiveSnapPoint(null);
                return;
            }

            // Only snap when NOT dragging/panning
            // But we might want it always for "read point"
            const pointer = canvas.getPointer(opt.e);

            // Use findNearestVertex from SnapEngine
            const snapResult = findNearestVertex(pointer, canvas.getObjects().filter(o => o.visible && o.selectable), zoom);

            if (snapResult) {
                setActiveSnapPoint(snapResult.point);
            } else {
                setActiveSnapPoint(null);
            }
            canvas.requestRenderAll();
        };

        canvas.on('after:render', handleAfterRender);
        canvas.on('mouse:move', handleMouseMoveSnap);

        return () => {
            canvas.off('after:render', handleAfterRender);
            canvas.off('mouse:move', handleMouseMoveSnap);
        };
    }, [activeSnapPoint, zoom, isLoaded, snapEnabled]);

    // Initialize Fabric.js canvas (with double-rendering guard)
    useEffect(() => {
        console.log('🔧 FabricCanvas useEffect triggered', {
            hasCanvasEl: !!canvasEl.current,
            hasFabricCanvasRef: !!fabricCanvasRef.current,
            width,
            height,
            tool
        });

        // Double-rendering prevention guard
        if (!canvasEl.current || fabricCanvasRef.current) {
            console.log('⏸️ Skipping canvas initialization:', {
                reason: !canvasEl.current ? 'canvasEl.current is null' : 'fabricCanvasRef.current already exists'
            });
            return;
        }

        console.log('✅ Proceeding with canvas initialization...');

        const canvasWidth = width || window.innerWidth;
        const canvasHeight = height || window.innerHeight;

        // Create Fabric canvas
        const canvas = new Canvas(canvasEl.current, {
            width: canvasWidth,
            height: canvasHeight,
            backgroundColor: '#1a1a1a',
            selection: tool === 'select',
            // パフォーマンス最適化: 自動描画を停止
            renderOnAddRemove: false,
        });

        fabricCanvasRef.current = canvas;
        setIsLoaded(true);

        // Notify parent component that canvas is ready
        console.log('🎨 FabricCanvas initialized, calling onCanvasReady...');
        if (onCanvasReady) {
            onCanvasReady(canvas);
            console.log('✅ onCanvasReady called successfully');
        } else {
            console.warn('⚠️ onCanvasReady callback is not defined');
        }

        // Handle window resize ONLY if no fixed dimensions provided
        const handleResize = () => {
            if (width && height) return; // Skip if controlled
            canvas.setDimensions({
                width: window.innerWidth,
                height: window.innerHeight
            });
            canvas.renderAll();
        };

        window.addEventListener('resize', handleResize);

        // Cleanup - ゾンビキャンバス撲滅のため非同期処理を待つ
        return () => {
            window.removeEventListener('resize', handleResize);
            if (canvas) {
                // Fabric.js v6のdispose()は非同期（Promise）
                canvas.dispose().then(() => {
                    fabricCanvasRef.current = null;
                    // Notify parent that canvas is disposed
                    if (onCanvasReady) {
                        onCanvasReady(null);
                    }
                }).catch((err) => {
                    console.error('Canvas dispose error:', err);
                    fabricCanvasRef.current = null;
                });
            }
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [width, height, tool]); // onCanvasReadyを依存配列から除外（初回マウント時のみ呼び出す）

    // Handle right-click context menu
    useEffect(() => {
        if (!fabricCanvasRef.current) return;
        const canvas = fabricCanvasRef.current;

        const handleContextMenu = (opt: any) => {
            opt.e.preventDefault();

            const target = canvas.findTarget(opt.e);
            if (!target) {
                setContextMenu(null);
                return;
            }

            // Only show context menu for rect and polygon
            if (target.type === 'rect' || target.type === 'polygon') {
                const pointer = canvas.getPointer(opt.e);
                setContextMenu({
                    x: opt.e.clientX,
                    y: opt.e.clientY,
                    object: target
                });
            }
        };

        // Attach global handler for Context Menu (Need pure DOM UI or mixin? Currently ContextMenu is React component)
        // Wait, ContextMenu is a child component. I need to pass this handler to it?
        // Ah, <InspectorPanel> and <ContextMenu> are used in render return.
        // I should expose this logic via a function passed to ContextMenu?
        // But ContextMenu is imported. I have logic inside FabricCanvas body.
        // Let's assume ContextMenu component needs an onToggleDeduction prop?
        // Checking lines 7-8: import ContextMenu ...
        // I will check ContextMenu usage in return().
        // For now, I add property generic logic here.

        canvas.on('mouse:down', (opt: any) => {
            if (opt.button === 3) { // Right click
                handleContextMenu(opt);
            }
        });

        return () => {
            canvas.off('mouse:down');
        };
    }, []);

    // Update dimensions dynamically if props change
    useEffect(() => {
        if (!fabricCanvasRef.current || !width || !height) return;
        fabricCanvasRef.current.setDimensions({
            width: width,
            height: height
        });
        fabricCanvasRef.current.renderAll();
    }, [width, height]);

    // Sync external selection to canvas
    useEffect(() => {
        if (!fabricCanvasRef.current || !isLoaded) return;
        const canvas = fabricCanvasRef.current;

        // If nothing selected, clear selection
        if (!selectedId) {
            canvas.discardActiveObject();
            canvas.requestRenderAll();
            return;
        }

        // Find object by estimationItemId or annotationId (Phase 4)
        const objects = canvas.getObjects();
        const target = objects.find((obj: any) =>
            obj.estimationItemId === selectedId || obj.annotationId === selectedId
        );

        if (target) {
            // Avoid infinite loop / re-render if already selected
            const active = canvas.getActiveObject();
            if (active !== target) {
                canvas.setActiveObject(target);
                canvas.requestRenderAll();
            }
        }
    }, [selectedId, isLoaded]);

    // History Logic
    const addToHistory = useCallback(() => {
        if (isHistoryLocked.current || !fabricCanvasRef.current) return;
        const canvas = fabricCanvasRef.current;

        // Create payload with critical properties
        const payload = {
            vectorData: canvas.toObject(['id', 'annotationId', 'layerId', 'isDeduction', 'estimationItemId', 'selectable', 'evented', 'label', 'strokeUniform']),
            layers: layers // Save layers state separately
        };
        const json = JSON.stringify(payload);

        setHistory(prev => {
            const newHistory = prev.slice(0, historyStep + 1); // Discard future history
            newHistory.push(json);
            if (newHistory.length > 20) newHistory.shift(); // Limit history size
            return newHistory;
        });
        setHistoryStep(prev => Math.min(prev + 1, 19)); // Max index for 20 items

    }, [historyStep, layers]);

    const handleUndo = useCallback(() => {
        if (historyStep <= 0 || !fabricCanvasRef.current || isHistoryLocked.current) return;
        isHistoryLocked.current = true;

        const prevStep = historyStep - 1;
        const json = history[prevStep];
        const data = JSON.parse(json);
        const vectorData = data.vectorData || data;

        if (data.layers) {
            setLayers(data.layers);
        }

        fabricCanvasRef.current.loadFromJSON(vectorData, () => {
            fabricCanvasRef.current!.renderAll();
            isHistoryLocked.current = false;
            setHistoryStep(prevStep);
        });
    }, [history, historyStep]);

    const handleRedo = useCallback(() => {
        if (historyStep >= history.length - 1 || !fabricCanvasRef.current || isHistoryLocked.current) return;
        isHistoryLocked.current = true;

        const nextStep = historyStep + 1;
        const json = history[nextStep];
        const data = JSON.parse(json);
        const vectorData = data.vectorData || data;

        if (data.layers) {
            setLayers(data.layers);
        }

        fabricCanvasRef.current.loadFromJSON(vectorData, () => {
            fabricCanvasRef.current!.renderAll();
            isHistoryLocked.current = false;
            setHistoryStep(nextStep);
        });
    }, [history, historyStep]);

    // Attach History Listeners
    useEffect(() => {
        if (!fabricCanvasRef.current) return;
        const canvas = fabricCanvasRef.current;

        const onObjectModified = () => addToHistory();
        const onObjectAdded = (e: any) => {
            // Ignore if added during loadFromJSON (historyLocked)
            if (!isHistoryLocked.current) addToHistory();
        };
        const onObjectRemoved = () => {
            if (!isHistoryLocked.current) addToHistory();
        };

        canvas.on('object:modified', onObjectModified);
        canvas.on('object:added', onObjectAdded);
        canvas.on('object:removed', onObjectRemoved);

        return () => {
            canvas.off('object:modified', onObjectModified);
            canvas.off('object:added', onObjectAdded);
            canvas.off('object:removed', onObjectRemoved);
        };
    }, [addToHistory]); // addToHistory is useCallback, so this is stable

    // Keyboard Shortcuts
    useEffect(() => {
        const handleKeyDown = (e: KeyboardEvent) => {
            if ((e.ctrlKey || e.metaKey) && e.key === 'z') {
                e.preventDefault();
                handleUndo();
            }
            if ((e.ctrlKey || e.metaKey) && (e.key === 'y' || (e.shiftKey && e.key === 'z'))) {
                e.preventDefault();
                handleRedo();
            }
        };
        window.addEventListener('keydown', handleKeyDown);
        return () => window.removeEventListener('keydown', handleKeyDown);
    }, [handleUndo, handleRedo]); // Update listener when state changes

    // Load background image
    useEffect(() => {
        if (!fabricCanvasRef.current || !imageUrl || !isLoaded) return;

        const canvas = fabricCanvasRef.current;

        FabricImage.fromURL(imageUrl, {
            crossOrigin: 'anonymous'
        }).then((img) => {
            if (!img || !canvas) return;

            // Set image as background (Fabric.js v6 API)
            // Set image as background (True Scale)
            // Do NOT scale image itself, scale the view.
            canvas.backgroundImage = img;

            // Calculate Zoom to fit
            const scaleX = canvas.width! / (img.width || 1);
            const scaleY = canvas.height! / (img.height || 1);
            const fitZoom = Math.min(scaleX, scaleY) * 0.9; // 90% fit

            // Center the view
            const center = canvas.getCenter();
            const imgCenter = { x: (img.width || 0) / 2, y: (img.height || 0) / 2 };

            // Pan to center image
            const panX = center.left - imgCenter.x * fitZoom;
            const panY = center.top - imgCenter.y * fitZoom;

            canvas.setViewportTransform([fitZoom, 0, 0, fitZoom, panX, panY]);
            setZoom(fitZoom);

            canvas.renderAll();
        }).catch((err) => {
            console.error('Failed to load image:', err);
        });
    }, [imageUrl, isLoaded]);

    // Render annotations
    useEffect(() => {
        if (!fabricCanvasRef.current || !isLoaded) return;

        const canvas = fabricCanvasRef.current;

        // Clear existing annotations
        const objects = canvas.getObjects().filter((obj: any) => obj.annotationId);
        objects.forEach(obj => canvas.remove(obj));

        // Render new annotations
        annotations.forEach(annotation => {
            // Layer Logic
            const layer = layers.find(l => l.id === annotation.layerId) || layers.find(l => l.id === 'default');
            const isVisible = layer ? layer.visible : true;
            const isLocked = layer ? layer.locked : false;

            if (!isVisible) return; // Skip hidden layers

            const color = getConfidenceColor(annotation.confidence);

            if (annotation.type === 'rectangle') {
                const [x, y, width, height] = annotation.points;

                // AI認識結果を独自部材クラスに変換
                let rect: Rect;
                const label = annotation.label.toLowerCase();

                if (label.includes('柱') || label.includes('column')) {
                    // 柱として認識された場合はColumnクラスを使用
                    rect = new Column({
                        left: x,
                        top: y,
                        width: width,
                        height: height,
                        columnId: annotation.id,
                        material: 'RC',
                        confidence: annotation.confidence
                    } as any);
                } else if (label.includes('梁') || label.includes('beam')) {
                    // 梁として認識された場合はBeamクラスを使用
                    rect = new Beam({
                        left: x,
                        top: y,
                        width: width,
                        height: height,
                        beamId: annotation.id,
                        material: 'RC',
                        confidence: annotation.confidence
                    } as any);
                } else {
                    // その他の場合は標準のRectを使用
                    rect = new Rect({
                        left: x,
                        top: y,
                        width: width,
                        height: height,
                        fill: `${color}15`,
                        stroke: color,
                        strokeWidth: selectedId === annotation.id ? 3 : 2,
                        selectable: annotation.editable && !isLocked,
                        hasControls: annotation.editable && !isLocked,
                        hasBorders: annotation.editable && !isLocked,
                    });
                }

                // 独自クラスの場合、選択状態とレイヤー情報を設定
                if (rect instanceof Column || rect instanceof Beam) {
                    rect.set({
                        strokeWidth: selectedId === annotation.id ? 3 : 2,
                        selectable: annotation.editable && !isLocked,
                        hasControls: annotation.editable && !isLocked,
                        hasBorders: annotation.editable && !isLocked,
                    });
                }

                (rect as any).annotationId = annotation.id;
                (rect as any).layerId = annotation.layerId || 'default';
                canvas.add(rect);

                // Add label
                const text = new Text(
                    `${annotation.label} (${(annotation.confidence * 100).toFixed(0)}%)`,
                    {
                        left: x,
                        top: y - 25,
                        fontSize: 16,
                        fill: color,
                        fontWeight: 'bold',
                        selectable: false,
                        shadow: new Shadow({
                            color: 'white',
                            blur: 4,
                        }),
                    }
                );

                (text as any).annotationId = annotation.id;
                canvas.add(text);
            } else if (annotation.type === 'polygon') {
                const points = [];
                for (let i = 0; i < annotation.points.length; i += 2) {
                    points.push({
                        x: annotation.points[i],
                        y: annotation.points[i + 1],
                    });
                }

                // AI認識結果を独自部材クラスに変換
                const fabricPoints = points.map(p => new Point(p.x, p.y));
                let polygon: Polygon;
                const label = annotation.label.toLowerCase();

                if (label.includes('壁') || label.includes('wall')) {
                    // 壁として認識された場合はWallクラスを使用
                    polygon = new Wall(fabricPoints, {
                        wallId: annotation.id,
                        material: 'RC',
                        thickness_mm: 180,
                        confidence: annotation.confidence
                    } as any);
                } else if (label.includes('スラブ') || label.includes('slab')) {
                    // スラブとして認識された場合はSlabクラスを使用
                    polygon = new Slab(fabricPoints, {
                        slabId: annotation.id,
                        material: 'RC',
                        thickness_mm: 150,
                        confidence: annotation.confidence
                    } as any);
                } else {
                    // その他の場合は標準のPolygonを使用
                    polygon = new Polygon(points, {
                        fill: `${color}15`,
                        stroke: color,
                        strokeWidth: selectedId === annotation.id ? 3 : 2,
                        selectable: annotation.editable && !isLocked,
                        hasControls: annotation.editable && !isLocked,
                        hasBorders: annotation.editable && !isLocked,
                    });
                }

                // 独自クラスの場合、選択状態とレイヤー情報を設定
                if (polygon instanceof Wall || polygon instanceof Slab) {
                    polygon.set({
                        strokeWidth: selectedId === annotation.id ? 3 : 2,
                        selectable: annotation.editable && !isLocked,
                        hasControls: annotation.editable && !isLocked,
                        hasBorders: annotation.editable && !isLocked,
                    });
                }

                (polygon as any).annotationId = annotation.id;
                (polygon as any).layerId = annotation.layerId || 'default';
                canvas.add(polygon);

                // Add label
                if (points.length > 0) {
                    const text = new Text(
                        `${annotation.label} (${(annotation.confidence * 100).toFixed(0)}%)`,
                        {
                            left: points[0].x,
                            top: points[0].y - 25,
                            fontSize: 16,
                            fill: color,
                            fontWeight: 'bold',
                            selectable: false,
                            shadow: new Shadow({
                                color: 'white',
                                blur: 4,
                            }),
                        }
                    );

                    (text as any).annotationId = annotation.id;
                    canvas.add(text);
                }
            }
        });

        canvas.renderAll();
    }, [annotations, selectedId, isLoaded, layers]); // Add layers dependency

    // ========== Spatial Objects 2D Rendering (FSD Architecture) ==========
    // 空間オブジェクト（柱・梁・壁・床）を2Dキャンバスに描画
    // useSpatialRendererフックへ委譲
    const hasFittedViewRef = useRef<boolean>(false);

    useEffect(() => {
        if (!fabricCanvasRef.current || !isLoaded || spatialObjects.length === 0) return;
        const canvas = fabricCanvasRef.current;

        // 🎨 フックを使用して描画
        renderObjects(spatialObjects);

        // 自動ズーム・パン（初回のみ）
        if (!hasFittedViewRef.current) {
            const fitted = fitSpatialObjectsToView(canvas, setZoom);
            if (fitted) {
                hasFittedViewRef.current = true;
            }
        }

        // 北マーカー描画
        renderNorthMarker(canvas);

        // 編集イベントのリスナー登録
        const handleObjectModified = (e: any) => {
            const obj = e.target;
            if (!obj || !obj.isSpatialObject) return;

            if (onElementUpdate) {
                const SCALE_FACTOR = 100;
                const newWidth = (obj.width * obj.scaleX) / SCALE_FACTOR;
                const newDepth = (obj.height * obj.scaleY) / SCALE_FACTOR;
                const newX = (obj.left + (obj.width * obj.scaleX) / 2) / SCALE_FACTOR;
                const newZ = (obj.top + (obj.height * obj.scaleY) / 2) / SCALE_FACTOR;

                console.log(`✏️ 部材編集検知: ${obj.spatialObjectId}`, { newWidth, newDepth, newX, newZ });

                onElementUpdate({
                    id: obj.spatialObjectId,
                    type: obj.spatialObjectType,
                    changes: {
                        width: newWidth,
                        depth: newDepth,
                        position: [newX, 0, newZ]
                    },
                    fabricObject: obj
                });
            }
        };

        canvas.on('object:modified', handleObjectModified);

        return () => {
            canvas.off('object:modified', handleObjectModified);
        };

    }, [spatialObjects, isLoaded, renderObjects, setZoom, onElementUpdate]);

    // Inspector Event Listeners
    useEffect(() => {
        if (!fabricCanvasRef.current || !isLoaded) return;
        const canvas = fabricCanvasRef.current;

        const handleSelectionCreated = (e: any) => setActiveObject(e.selected[0]);
        const handleSelectionUpdated = (e: any) => setActiveObject(e.selected[0]);
        const handleSelectionCleared = () => setActiveObject(null);
        // We don't need to force re-render on every move for now, as panel handles its own state for edits.
        // If we need coord updates, we'd need a separate trigger.
        const handleObjectModified = (e: any) => setActiveObject(e.target);

        canvas.on('selection:created', handleSelectionCreated);
        canvas.on('selection:updated', handleSelectionUpdated);
        canvas.on('selection:cleared', handleSelectionCleared);
        canvas.on('object:modified', handleObjectModified);

        return () => {
            canvas.off('selection:created', handleSelectionCreated);
            canvas.off('selection:updated', handleSelectionUpdated);
            canvas.off('selection:cleared', handleSelectionCleared);
            canvas.off('object:modified', handleObjectModified);
        };
    }, [isLoaded]);

    // Handle object selection (User Interaction)
    useEffect(() => {
        if (!fabricCanvasRef.current || !isLoaded) return;

        const canvas = fabricCanvasRef.current;

        const handleSelection = (e: any) => {
            const obj = e.selected?.[0];

            // Phase 4: Prioritize estimationItemId for bidirectional linking
            let newId = null;
            if (obj) {
                // If shape has estimationItemId, use it for EstimationPanel selection
                if ((obj as any).estimationItemId) {
                    newId = (obj as any).estimationItemId;
                } else if ((obj as any).annotationId) {
                    newId = (obj as any).annotationId;
                }
            }

            // Zustandストアを更新
            setSelectedObjectId(newId);
            if (onSelect) onSelect(newId);
        };

        const handleCleared = () => {
            // Zustandストアを更新
            setSelectedObjectId(null);
            if (onSelect) onSelect(null);
        }

        canvas.on('selection:created', handleSelection);
        canvas.on('selection:updated', handleSelection);
        canvas.on('selection:cleared', handleCleared);

        return () => {
            canvas.off('selection:created', handleSelection);
            canvas.off('selection:updated', handleSelection);
            canvas.off('selection:cleared', handleCleared);
        };
    }, [isLoaded, onSelect]);

    // Real-time dimension display on hover
    useEffect(() => {
        if (!fabricCanvasRef.current || !isLoaded) return;
        const canvas = fabricCanvasRef.current;

        const handleMouseMove = (opt: any) => {
            const pointer = canvas.getPointer(opt.e);
            const target = canvas.findTarget(opt.e);

            if (target && (target.type === 'rect' || target.type === 'polygon')) {
                const measurements = getShapeMeasurements(target, scale);
                if (measurements.area > 0) {
                    setHoverTooltip({
                        x: opt.e.clientX,
                        y: opt.e.clientY,
                        text: `${measurements.area.toFixed(2)} m²`
                    });
                } else {
                    setHoverTooltip(null);
                }
            } else {
                setHoverTooltip(null);
            }
        };

        canvas.on('mouse:move', handleMouseMove);
        return () => canvas.off('mouse:move', handleMouseMove);
    }, [isLoaded, scale]);

    // StatusBar state propagation
    useEffect(() => {
        if (onToolChange) onToolChange(tool);
    }, [tool, onToolChange]);

    // Label Settings Update
    useEffect(() => {
        updateLabelSettings(labelMode, labelContent);
    }, [labelMode, labelContent, updateLabelSettings]);

    useEffect(() => {
        if (onLayerChange) {
            const layer = layers.find(l => l.id === activeLayerId);
            if (layer) {
                onLayerChange({ name: layer.name, color: layer.color });
            }
        }
    }, [activeLayerId, layers, onLayerChange]);

    useEffect(() => {
        if (onZoomChange) onZoomChange(zoom);
    }, [zoom, onZoomChange]);

    useEffect(() => {
        if (onSelectionAreaChange && activeObject) {
            const measurements = getShapeMeasurements(activeObject, scale);
            onSelectionAreaChange(measurements.area > 0 ? measurements.area : undefined);
        } else if (onSelectionAreaChange && !activeObject) {
            onSelectionAreaChange(undefined);
        }
    }, [activeObject, scale, onSelectionAreaChange]);

    // Handle object modification (Geometry Calculation)
    useEffect(() => {
        if (!fabricCanvasRef.current || !isLoaded) return;

        const canvas = fabricCanvasRef.current;

        const handleModified = (e: any) => {
            const obj = e.target;
            if (!obj || !(obj as any).annotationId) return;

            const annotationId = (obj as any).annotationId;

            // 1. Update Points & Calculate Area
            let newPoints: number[] = [];
            let areaPx = 0;

            if (obj.type === 'rect' || obj.type === 'rect') {
                // Account for scaling
                const w = (obj.width || 0) * (obj.scaleX || 1);
                const h = (obj.height || 0) * (obj.scaleY || 1);
                areaPx = w * h;

                newPoints = [
                    obj.left || 0,
                    obj.top || 0,
                    w,
                    h,
                ];
            } else if (obj.type === 'polygon') {
                const matrix = obj.calcTransformMatrix();
                // @ts-ignore
                const points = (obj as Polygon).points || [];
                const finalPoints = points.map((p: any) => {
                    // Direct coordinate transformation without Point class
                    return { x: p.x, y: p.y };
                });

                // Calculate area
                let area = 0;
                for (let i = 0; i < finalPoints.length; i++) {
                    const j = (i + 1) % finalPoints.length;
                    area += finalPoints[i].x * finalPoints[j].y;
                    area -= finalPoints[j].x * finalPoints[i].y;
                }
                areaPx = Math.abs(area / 2);

                points.forEach((p: any) => {
                    newPoints.push(p.x, p.y);
                });
            }

            // 2. Emit Point Update
            if (onAnnotationUpdate && newPoints.length > 0) {
                onAnnotationUpdate(annotationId, newPoints);
            }

            // 3. Emit Measurement Update (Net Area with Deduction)
            if (onMeasure) {
                const netAreaM2 = calculateNetArea(obj, canvas.getObjects(), scale);
                onMeasure(annotationId, { area: netAreaM2, unit: 'm2' });
            }
        };

        canvas.on('object:modified', handleModified);

        return () => {
            canvas.off('object:modified', handleModified);
        };
    }, [onAnnotationUpdate, onMeasure, scale, isLoaded]);

    // Handle object moving with snap
    // Grid snap calculation
    const calculateGridSnap = useCallback((value: number): number => {
        if (!snapEnabled) return value;

        const nearestGrid = Math.round(value / gridSize) * gridSize;
        const distance = Math.abs(value - nearestGrid);

        if (distance < snapThreshold) {
            return nearestGrid;
        }
        return value;
    }, [snapEnabled, gridSize, snapThreshold]);

    // Object snap calculation
    const calculateObjectSnap = useCallback((target: any, canvas: Canvas): { x: number; y: number } => {
        if (!snapEnabled) return { x: target.left || 0, y: target.top || 0 };

        const objects = canvas.getObjects().filter((obj: any) => obj !== target && !obj.isSnapGuide);
        const targetBounds = target.getBoundingRect();

        let snapX = targetBounds.left;
        let snapY = targetBounds.top;
        let minDistanceX = snapThreshold;
        let minDistanceY = snapThreshold;

        // Check edges and corners of other objects
        objects.forEach((obj: any) => {
            const objBounds = obj.getBoundingRect();

            // Vertical snap points (left, center, right)
            const verticalPoints = [
                objBounds.left,
                objBounds.left + objBounds.width / 2,
                objBounds.left + objBounds.width
            ];

            // Horizontal snap points (top, middle, bottom)
            const horizontalPoints = [
                objBounds.top,
                objBounds.top + objBounds.height / 2,
                objBounds.top + objBounds.height
            ];

            // Find nearest vertical snap
            verticalPoints.forEach(point => {
                const distance = Math.abs(targetBounds.left - point);
                if (distance < minDistanceX) {
                    minDistanceX = distance;
                    snapX = point;
                }
            });

            // Find nearest horizontal snap
            horizontalPoints.forEach(point => {
                const distance = Math.abs(targetBounds.top - point);
                if (distance < minDistanceY) {
                    minDistanceY = distance;
                    snapY = point;
                }
            });
        });

        return { x: snapX, y: snapY };
    }, [snapEnabled, snapThreshold]);

    useEffect(() => {
        if (!fabricCanvasRef.current || !isLoaded) return;

        const canvas = fabricCanvasRef.current;

        const handleMoving = (e: any) => {
            const target = e.target;
            if (!target || !snapEnabled) return;

            // Apply grid snap first
            let snappedLeft = calculateGridSnap(target.left || 0);
            let snappedTop = calculateGridSnap(target.top || 0);

            // Then apply object snap (overrides grid snap if closer)
            const objectSnap = calculateObjectSnap(target, canvas);

            // Use object snap if it's closer than grid snap
            const gridDistanceX = Math.abs((target.left || 0) - snappedLeft);
            const objectDistanceX = Math.abs((target.left || 0) - objectSnap.x);
            const gridDistanceY = Math.abs((target.top || 0) - snappedTop);
            const objectDistanceY = Math.abs((target.top || 0) - objectSnap.y);

            if (objectDistanceX < gridDistanceX && objectDistanceX < snapThreshold) {
                snappedLeft = objectSnap.x;
            }
            if (objectDistanceY < gridDistanceY && objectDistanceY < snapThreshold) {
                snappedTop = objectSnap.y;
            }

            // Apply snapped position
            target.set({
                left: snappedLeft,
                top: snappedTop
            });
        };

        canvas.on('object:moving', handleMoving);

        return () => {
            canvas.off('object:moving', handleMoving);
        };
    }, [isLoaded, snapEnabled, gridSize, snapThreshold, calculateGridSnap, calculateObjectSnap]);

    // Handle Measure Tool Events
    useEffect(() => {
        const canvas = fabricCanvasRef.current;
        if (!canvas) return;

        // Cleanup previous measure events if any
        canvas.off('mouse:down');
        canvas.off('mouse:move');
        canvas.off('mouse:up');

        // Set selection mode based on tool
        if (tool === 'select') {
            canvas.selection = true;
            canvas.forEachObject((obj) => {
                obj.set('selectable', true);
                obj.set('evented', true);
            });
        } else {
            // Disable selection for drawing tools
            canvas.selection = false;
            canvas.forEachObject((obj) => {
                obj.set('selectable', false);
                obj.set('evented', false);
            });
        }

        const handleMouseDown = (opt: any) => {
            let pointer = canvas.getPointer(opt.e);

            // JW_CAD: Right click = Read Point (Snap)
            if (activeSnapPointRef.current && (opt.e.button === 2 || opt.button === 3)) {
                pointer = activeSnapPointRef.current;
            }

            // Rectangle tool
            if (tool === 'rectangle') {
                setIsDrawingRect(true);
                rectStartRef.current = { x: pointer.x, y: pointer.y };

                const rect = new Rect({
                    left: pointer.x,
                    top: pointer.y,
                    width: 0,
                    height: 0,
                    fill: 'rgba(0, 123, 255, 0.3)',
                    stroke: '#007bff',
                    strokeWidth: 2,
                    selectable: false,
                    evented: false
                });

                canvas.add(rect);
                tempRectRef.current = rect;
                canvas.renderAll();
                return;
            }

            // Polygon tool
            if (tool === 'polygon') {
                const newPoint = { x: pointer.x, y: pointer.y };
                const newPoints = [...polygonPoints, newPoint];
                setPolygonPoints(newPoints);

                // Add vertex marker (small circle)
                const marker = new Circle({
                    left: pointer.x,
                    top: pointer.y,
                    radius: 4,
                    fill: '#007bff',
                    stroke: '#ffffff',
                    strokeWidth: 2,
                    selectable: false,
                    evented: false,
                    originX: 'center',
                    originY: 'center'
                });
                canvas.add(marker);
                polygonMarkersRef.current.push(marker);

                // Remove temp polygon if exists
                if (tempPolygonRef.current) {
                    canvas.remove(tempPolygonRef.current);
                }

                // Create temp polygon preview
                if (newPoints.length >= 2) {
                    const polygon = new Polygon(newPoints, {
                        fill: 'rgba(0, 123, 255, 0.3)',
                        stroke: '#007bff',
                        strokeWidth: 2,
                        selectable: false,
                        evented: false
                    });

                    canvas.add(polygon);
                    tempPolygonRef.current = polygon;
                }

                canvas.renderAll();
                return;
            }

            // Measure tool (existing logic)
            if (tool === 'measure') {
                tempMeasureRef.current.start = { x: pointer.x, y: pointer.y };

                // Create temp objects
                const line = new Line([pointer.x, pointer.y, pointer.x, pointer.y], {
                    stroke: 'blue',
                    strokeWidth: 2,
                    selectable: false,
                    evented: false,
                    originX: 'center',
                    originY: 'center'
                });

                // Arrowheads logic is complex for rotation, simplified for now:
                // Just use a Line and Text first to verify logic
                const text = new IText('0 mm', {
                    fontSize: 14,
                    fill: 'blue',
                    backgroundColor: 'rgba(255, 255, 255, 0.8)',
                    selectable: false,
                    evented: false,
                    originX: 'center',
                    originY: 'center',
                    left: pointer.x,
                    top: pointer.y
                });

                canvas.add(line, text);
                tempMeasureRef.current.line = line;
                tempMeasureRef.current.text = text;
            }
        };

        const handleMouseMove = (opt: any) => {
            const pointer = canvas.getPointer(opt.e);

            // Rectangle tool
            if (tool === 'rectangle' && isDrawingRect && rectStartRef.current && tempRectRef.current) {
                const start = rectStartRef.current;
                const width = pointer.x - start.x;
                const height = pointer.y - start.y;

                tempRectRef.current.set({
                    width: Math.abs(width),
                    height: Math.abs(height),
                    left: width < 0 ? pointer.x : start.x,
                    top: height < 0 ? pointer.y : start.y
                });

                // canvas.renderAll(); // Defer render to end
                // return; // Allow fall-through to Area Display
            }

            // Measure tool (existing logic)
            if (tool === 'measure') {
                if (!tempMeasureRef.current.start || !tempMeasureRef.current.line) return;
                const start = tempMeasureRef.current.start;
                const line = tempMeasureRef.current.line;
                const text = tempMeasureRef.current.text!;

                // Update line
                line.set({ x2: pointer.x, y2: pointer.y });

                // Calculate distance
                const dx = pointer.x - start.x;
                const dy = pointer.y - start.y;
                const distance = Math.sqrt(dx * dx + dy * dy);
                const distanceMm = Math.round(distance * scale);

                // Update text
                text.set({
                    text: `${distanceMm} mm`,
                    left: start.x + dx / 2,
                    top: start.y + dy / 2
                });

                canvas.renderAll();
            }

            // Real-time Area Display (Polygon & Rect)
            if ((tool === 'polygon' && polygonPoints.length > 0) || (tool === 'rectangle' && isDrawingRect && rectStartRef.current)) {
                let currentAreaPx = 0;

                if (tool === 'polygon') {
                    // Calculate area with current pointer as last vertex
                    const points = [...polygonPoints, { x: pointer.x, y: pointer.y }];
                    // Shoelace formula
                    let area = 0;
                    for (let i = 0; i < points.length; i++) {
                        const j = (i + 1) % points.length;
                        area += points[i].x * points[j].y;
                        area -= points[j].x * points[i].y;
                    }
                    currentAreaPx = Math.abs(area / 2);
                } else if (tool === 'rectangle' && tempRectRef.current) {
                    currentAreaPx = (tempRectRef.current.width || 0) * (tempRectRef.current.height || 0);
                }

                // Convert to m2 (scale is px -> mm)
                const areaMm2 = currentAreaPx * scale * scale;
                const areaM2 = areaMm2 / 1000000;

                // Update Tooltip
                if (!cursorTooltipRef.current) {
                    const text = new Text('', {
                        fontSize: 14,
                        fill: 'white',
                        backgroundColor: 'rgba(0,0,0,0.7)',
                        selectable: false,
                        evented: false,
                        originX: 'left',
                        originY: 'bottom'
                    });
                    cursorTooltipRef.current = text;
                }

                const tooltip = cursorTooltipRef.current;
                // Ensure tooltip is always on top (remove and re-add)
                canvas.remove(tooltip);
                canvas.add(tooltip);
                tooltip.set({
                    text: `${areaM2.toFixed(2)} m²`,
                    left: pointer.x + 15,
                    top: pointer.y - 15,
                    visible: true
                });
                canvas.renderAll();
            } else {
                // Hide tooltip if not drawing
                if (cursorTooltipRef.current && cursorTooltipRef.current.visible) {
                    cursorTooltipRef.current.set({ visible: false });
                    // canvas.renderAll(); // optimize
                    canvas.requestRenderAll();
                }
            }
        };

        const handleMouseUp = () => {
            // Rectangle tool
            if (tool === 'rectangle' && isDrawingRect && tempRectRef.current) {
                const tempRect = tempRectRef.current;

                // Only create rectangle if it has meaningful size
                if (tempRect.width! > 5 && tempRect.height! > 5) {
                    // Remove temp rect
                    canvas.remove(tempRect);

                    // Create final selectable rectangle using custom member classes
                    let finalRect: Rect;

                    if (memberType === 'column') {
                        // 柱クラスを使用
                        finalRect = new Column({
                            left: tempRect.left,
                            top: tempRect.top,
                            width: tempRect.width,
                            height: tempRect.height,
                            columnId: `col-${Date.now()}`,
                            material: 'RC'
                        } as any);
                    } else if (memberType === 'beam') {
                        // 梁クラスを使用
                        finalRect = new Beam({
                            left: tempRect.left,
                            top: tempRect.top,
                            width: tempRect.width,
                            height: tempRect.height,
                            beamId: `beam-${Date.now()}`,
                            material: 'RC'
                        } as any);
                    } else {
                        // フォールバック: 標準のRect
                        finalRect = new Rect({
                            left: tempRect.left,
                            top: tempRect.top,
                            width: tempRect.width,
                            height: tempRect.height,
                            fill: 'rgba(0, 123, 255, 0.3)',
                            stroke: '#007bff',
                            strokeWidth: 2,
                            selectable: true,
                            evented: true
                        });
                    }

                    (finalRect as any).layerId = activeLayerId;
                    canvas.add(finalRect);
                    canvas.setActiveObject(finalRect);
                    addToHistory(); // Add to history after object is added
                } else {
                    // Remove temp rect if too small
                    canvas.remove(tempRect);
                }

                // Reset state
                setIsDrawingRect(false);
                rectStartRef.current = null;
                tempRectRef.current = null;
                canvas.renderAll();
                return;
            }

            // Measure tool (existing logic)
            if (tool === 'measure') {
                if (!tempMeasureRef.current.start || !tempMeasureRef.current.line) return;

                const { line, text } = tempMeasureRef.current;

                if (line && text) {
                    const group = new Group([line, text], {
                        selectable: true,
                        evented: true,
                        hasControls: true,
                        lockScalingX: true,
                        lockScalingY: true
                    });

                    // Custom property to identify dimension lines
                    (group as any).isDimension = true;

                    canvas.remove(line, text);
                    canvas.add(group);
                    canvas.setActiveObject(group);
                    addToHistory(); // Add to history after object is added
                }

                // Reset temp ref
                tempMeasureRef.current = { line: null, arrow1: null, arrow2: null, text: null, start: null };
                canvas.renderAll();
            }
        };

        // Polygon completion handler (double-click)
        const handleDblClick = () => {
            // Polygon tool - Double-click or Escape to finish
            if (tool === 'polygon' && polygonPoints.length >= 3) {
                // Remove temporary polygon and markers
                if (tempPolygonRef.current) {
                    canvas.remove(tempPolygonRef.current);
                    tempPolygonRef.current = null;
                }
                polygonMarkersRef.current.forEach(marker => canvas.remove(marker));
                polygonMarkersRef.current = [];

                // Create final selectable polygon using custom member classes
                const points = polygonPoints.map(p => new Point(p.x, p.y));
                let finalPolygon: Polygon;

                if (memberType === 'wall') {
                    // 壁クラスを使用
                    finalPolygon = new Wall(points, {
                        wallId: `wall-${Date.now()}`,
                        material: 'RC',
                        thickness_mm: 180
                    } as any);
                } else if (memberType === 'slab') {
                    // スラブクラスを使用
                    finalPolygon = new Slab(points, {
                        slabId: `slab-${Date.now()}`,
                        material: 'RC',
                        thickness_mm: 150
                    } as any);
                } else {
                    // フォールバック: 標準のPolygon
                    finalPolygon = new Polygon(polygonPoints, {
                        fill: 'rgba(0, 123, 255, 0.3)',
                        stroke: '#007bff',
                        strokeWidth: 2,
                        selectable: true,
                        evented: true
                    });
                }

                (finalPolygon as any).layerId = activeLayerId;
                canvas.add(finalPolygon);
                canvas.setActiveObject(finalPolygon);
                addToHistory(); // Add to history after object is added

                // Reset state
                setPolygonPoints([]);
                tempPolygonRef.current = null;
                canvas.renderAll();
            }
        };

        // Keyboard handler for polygon (Esc to cancel)
        const handleKeyDown = (e: KeyboardEvent) => {
            if (e.key === 'Escape' && tool === 'polygon') {
                if (polygonPoints.length > 0) {
                    // Remove last point (Undo one step)
                    const newPoints = polygonPoints.slice(0, -1);
                    setPolygonPoints(newPoints);

                    // Remove last marker
                    const lastMarker = polygonMarkersRef.current.pop();
                    if (lastMarker) {
                        canvas.remove(lastMarker);
                    }

                    // Re-draw temp polygon
                    if (tempPolygonRef.current) {
                        canvas.remove(tempPolygonRef.current);
                        tempPolygonRef.current = null;
                    }

                    if (newPoints.length >= 2) {
                        const polygon = new Polygon(newPoints, {
                            fill: 'rgba(0, 123, 255, 0.3)',
                            stroke: '#007bff',
                            strokeWidth: 2,
                            selectable: false,
                            evented: false
                        });
                        canvas.add(polygon);
                        tempPolygonRef.current = polygon;
                    }

                    canvas.renderAll();
                } else {
                    // Cancel tool if no points
                    // tool state cancellation logic is managed by toolbar, here we just ensure clean state
                    setIsDrawingPolygon(false);
                }
            }
        };

        canvas.on('mouse:down', handleMouseDown);
        canvas.on('mouse:move', handleMouseMove);
        canvas.on('mouse:up', handleMouseUp);
        canvas.on('mouse:dblclick', handleDblClick);
        window.addEventListener('keydown', handleKeyDown);

        return () => {
            canvas.off('mouse:down', handleMouseDown);
            canvas.off('mouse:move', handleMouseMove);
            canvas.off('mouse:up', handleMouseUp);
            canvas.off('mouse:dblclick', handleDblClick);
            window.removeEventListener('keydown', handleKeyDown);

            // Re-enable selection on unmount of measure mode
            if (canvas) {
                canvas.selection = true;
                canvas.forEachObject((obj) => {
                    obj.set('selectable', true);
                    obj.set('evented', true);
                });
            }
        };
    }, [tool, scale, isDrawingRect, polygonPoints, isDrawingPolygon, activeLayerId, addToHistory]);

    // Persistence Logic
    const handleSave = async () => {
        if (!fabricCanvasRef.current) return;
        setIsSaving(true);
        try {
            const canvas = fabricCanvasRef.current;
            // Include custom properties in JSON export
            const json = (canvas as any).toJSON([
                'annotationId', 'id', 'label', 'confidence', 'editable', 'layerId', 'isDeduction', // Annotations
                'isDimension', 'selectable', 'evented', 'lockScalingX', 'lockScalingY' // Dimensions
            ]);

            // Use provided project ID or fallback
            // const projectId = '00000000-0000-0000-0000-000000000001';

            // Generate Thumbnail (Defensive)
            let thumbnail: string | undefined;
            try {
                thumbnail = canvas.toDataURL({
                    format: 'png',
                    multiplier: 0.2,
                    quality: 0.8
                });
            } catch (thumbError) {
                console.warn('⚠️ Thumbnail generation failed:', thumbError);
                // Continue saving even if thumbnail fails
            }

            const targetProjectId = projectId || '00000000-0000-0000-0000-000000000001';
            const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';
            const response = await fetch(`${apiBase}/api/projects/${targetProjectId}/cad-data`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    data: json,
                    layers: layers,
                    thumbnail: thumbnail // Send thumbnail
                }),
            });

            if (!response.ok) throw new Error('Failed to save');

            console.log('✅ Project saved successfully');
            if (onSaveSuccess) onSaveSuccess(); // Notify parent of successful save
        } catch (error) {
            console.error('❌ Save failed:', error);
            alert('Failed to save project');
        } finally {
            setIsSaving(false);
        }
    };

    // Keyboard Shortcuts
    useEffect(() => {
        const handleKeyDown = (e: KeyboardEvent) => {
            // Ignore if typing in input/textarea
            const target = e.target as HTMLElement;
            if (target.tagName === 'INPUT' || target.tagName === 'TEXTAREA') return;

            // Ctrl+S: Save
            if ((e.ctrlKey || e.metaKey) && e.key === 's') {
                e.preventDefault();
                handleSave();
                return;
            }

            // Esc: Deselect / Cancel tool
            if (e.key === 'Escape') {
                if (isDrawingPolygon) {
                    // Cancel polygon drawing
                    setIsDrawingPolygon(false);
                    setPolygonPoints([]);
                    if (tempPolygonRef.current && fabricCanvasRef.current) {
                        fabricCanvasRef.current.remove(tempPolygonRef.current);
                        tempPolygonRef.current = null;
                    }
                    polygonMarkersRef.current.forEach(marker => {
                        if (fabricCanvasRef.current) fabricCanvasRef.current.remove(marker);
                    });
                    polygonMarkersRef.current = [];
                } else if (isDrawingRect) {
                    // Cancel rectangle drawing
                    setIsDrawingRect(false);
                    rectStartRef.current = null;
                    if (tempRectRef.current && fabricCanvasRef.current) {
                        fabricCanvasRef.current.remove(tempRectRef.current);
                        tempRectRef.current = null;
                    }
                } else {
                    // Deselect object
                    setTool('select');
                    fabricCanvasRef.current?.discardActiveObject();
                    fabricCanvasRef.current?.requestRenderAll();
                }
                return;
            }

            // Space: Temporary Pan mode
            if (e.key === ' ' && !e.repeat) {
                e.preventDefault();
                const prevTool = tool;
                setTool('pan');

                // Return to previous tool on key up
                const handleKeyUp = (upE: KeyboardEvent) => {
                    if (upE.key === ' ') {
                        setTool(prevTool);
                        window.removeEventListener('keyup', handleKeyUp);
                    }
                };
                window.addEventListener('keyup', handleKeyUp);
                return;
            }

            // 1-9: Tool switching
            if (e.key >= '1' && e.key <= '9') {
                const tools: Array<'select' | 'pan' | 'rectangle' | 'polygon' | 'measure' | 'line' | 'circle' | 'text'> = [
                    'select',    // 1
                    'rectangle', // 2
                    'polygon',   // 3
                    'measure',   // 4
                    'line',      // 5
                    'circle',    // 6
                    'text',      // 7
                    'pan'        // 8
                ];
                const index = parseInt(e.key) - 1;
                if (tools[index]) {
                    setTool(tools[index]);
                }
                return;
            }
        };

        window.addEventListener('keydown', handleKeyDown);
        return () => window.removeEventListener('keydown', handleKeyDown);
    }, [tool, isDrawingPolygon, isDrawingRect, handleSave]);

    // Load data on mount
    useEffect(() => {
        if (!isLoaded || !fabricCanvasRef.current) return;

        const loadData = async () => {
            try {
                const targetProjectId = projectId || '00000000-0000-0000-0000-000000000001';
                const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';
                const response = await fetch(`${apiBase}/api/projects/${targetProjectId}/cad-data`);

                // Silently skip if no data exists (404 is expected on first load)
                if (!response.ok) {
                    if (response.status !== 404) {
                        console.warn('Failed to load CAD data:', response.statusText);
                    }
                    return;
                }

                const result = await response.json();
                if (!result.data) return;

                const canvas = fabricCanvasRef.current;
                if (!canvas) return;

                // Load from JSON
                await canvas.loadFromJSON(result.data);

                // Load Layers if available
                if (result.layers && Array.isArray(result.layers)) {
                    setLayers(result.layers);
                }

                // Re-setup background image if needed (loadFromJSON might handle it if it was saved)
                // However, background image logic is separate in our component, so we might need to be careful.
                // Our current implementation saves background image in JSON? Yes, Fabric.js default.

                // We need to re-render
                canvas.renderAll();
                console.log('✅ Project loaded successfully');
            } catch (error) {
                // Silently ignore network errors on initial load
                // console.error('❌ Load failed:', error);
            }
        };

        loadData();
    }, [isLoaded, projectId]); // Rely on projectId changes

    // Zoom controls
    const handleZoomIn = () => {
        if (!fabricCanvasRef.current) return;
        const newZoom = Math.min(10, zoom * 1.2);
        fabricCanvasRef.current.setZoom(newZoom);
        setZoom(newZoom);
    };

    // JW_CAD handleZoomOut is defined earlier

    const handleResetView = () => {
        if (!fabricCanvasRef.current) return;
        fabricCanvasRef.current.setZoom(1);
        fabricCanvasRef.current.viewportTransform = [1, 0, 0, 1, 0, 0];
        setZoom(1);
        fabricCanvasRef.current.renderAll();
    };



    // Confidence-based color
    const getConfidenceColor = (confidence: number): string => {
        if (confidence >= 0.9) return '#10b981'; // Green
        if (confidence >= 0.7) return '#f59e0b'; // Yellow
        return '#ef4444'; // Red
    };

    const handleAddLayer = (name: string) => {
        const newLayer: Layer = {
            id: `layer-${Date.now()}`,
            name,
            visible: true,
            locked: false,
            color: '#000000'
        };
        setLayers([...layers, newLayer]);
    };

    const handleDeleteLayer = (id: string) => {
        if (id === 'default') return;
        setLayers(layers.filter(l => l.id !== id));
        // Trigger deletion of annotations in this layer
        if (onAnnotationDelete) {
            annotations.forEach(ann => {
                if (ann.layerId === id) onAnnotationDelete(ann.id);
            });
        }
    };

    const handleToggleLayerVisible = (id: string) => {
        setLayers(layers.map(l => l.id === id ? { ...l, visible: !l.visible } : l));
    };

    const handleToggleLayerLock = (id: string) => {
        setLayers(layers.map(l => l.id === id ? { ...l, locked: !l.locked } : l));
    };

    const handleUpdateLayerColor = (id: string, color: string) => {
        setLayers(layers.map(l => l.id === id ? { ...l, color } : l));
    };

    return (
        <div className="relative w-full h-screen bg-gray-900">
            {/* Loading Overlay */}
            {!isLoaded && (
                <div className="absolute inset-0 flex items-center justify-center bg-gray-900 z-50">
                    <div className="text-white text-xl">Loading CAD Engine...</div>
                </div>
            )}

            {/* Inspector Panel */}
            <InspectorPanel
                selectedObject={activeObject}
                onUpdate={(updates) => {
                    if (!activeObject || !fabricCanvasRef.current) return;
                    activeObject.set(updates);
                    activeObject.setCoords(); // Crucial for bounding box updates
                    fabricCanvasRef.current.renderAll();
                }}
                onDelete={() => {
                    if (!activeObject || !fabricCanvasRef.current) return;
                    const canvas = fabricCanvasRef.current;
                    canvas.remove(activeObject);
                    canvas.discardActiveObject();
                    canvas.renderAll();
                    setActiveObject(null);
                }}
                area={activeObject && fabricCanvasRef.current ? calculateNetArea(activeObject, fabricCanvasRef.current.getObjects(), scale) : undefined}
            />

            {/* Toolbar */}
            <div className="absolute top-4 left-4 z-10 bg-white p-3 rounded-lg shadow-xl border border-gray-200">
                <div className="flex flex-col gap-2">
                    <div className="flex gap-2">
                        <button
                            onClick={handleSave}
                            disabled={isSaving}
                            className={`p-2 rounded transition-colors ${isSaving ? 'bg-yellow-100' : 'bg-gray-100 hover:bg-gray-200'}`}
                            title="プロジェクトを保存"
                        >
                            <Save className={`w-5 h-5 ${isSaving ? 'animate-pulse text-yellow-600' : 'text-gray-700'}`} />
                        </button>
                        <div className="w-[1px] bg-gray-300 mx-1 h-6 self-center"></div>
                        <button
                            onClick={handleUndo}
                            disabled={historyStep <= 0}
                            className={`p-2 rounded transition-colors ${historyStep <= 0 ? 'opacity-50 cursor-not-allowed bg-gray-50' : 'bg-gray-100 hover:bg-gray-200'}`}
                            title="元に戻す (Ctrl+Z)"
                        >
                            <Undo className="w-5 h-5 text-gray-700" />
                        </button>
                        <button
                            onClick={handleRedo}
                            disabled={historyStep >= history.length - 1}
                            className={`p-2 rounded transition-colors ${historyStep >= history.length - 1 ? 'opacity-50 cursor-not-allowed bg-gray-50' : 'bg-gray-100 hover:bg-gray-200'}`}
                            title="やり直し (Ctrl+Y)"
                        >
                            <Redo className="w-5 h-5 text-gray-700" />
                        </button>
                        <div className="w-[1px] bg-gray-300 mx-1 h-6 self-center"></div>
                        <button
                            onClick={toggleCompareMode}
                            className={`p-2 rounded transition-colors ${isCompareMode ? 'bg-red-100 text-red-700 animate-pulse' : 'bg-gray-100 hover:bg-gray-200'}`}
                            title="変更比較 (初期状態を赤で表示)"
                        >
                            <History className="w-5 h-5" />
                        </button>
                    </div>
                    <div className="border-t border-gray-300 my-1"></div>

                    <div className="flex gap-2">
                        <button
                            onClick={() => setTool('select')}
                            className={`p-2 rounded transition-colors ${tool === 'select' ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
                                }`}
                            title="選択ツール"
                        >
                            <MousePointer className="w-5 h-5" />
                        </button>
                        <button
                            onClick={() => setTool('rectangle')}
                            className={`p-2 rounded transition-colors ${tool === 'rectangle' ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
                                }`}
                            title="矩形ツール"
                        >
                            <Square className="w-5 h-5" />
                        </button>
                        <button
                            onClick={() => setTool('polygon')}
                            className={`p-2 rounded transition-colors ${tool === 'polygon' ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
                                }`}
                            title="多角形ツール (クリックで点追加、ダブルクリックで完了)"
                        >
                            <Pentagon className="w-5 h-5" />
                        </button>

                        {/* 部材選択ボタン */}
                        {(tool === 'rectangle' || tool === 'polygon') && (
                            <>
                                <div className="w-[1px] bg-gray-300 mx-1 h-6 self-center"></div>
                                <div className="flex gap-1">
                                    <button
                                        onClick={() => setMemberType('column')}
                                        className={`px-2 py-1 rounded text-xs transition-colors ${memberType === 'column' ? 'bg-red-600 text-white' : 'bg-gray-100 hover:bg-gray-200'}`}
                                        title="柱"
                                    >
                                        柱
                                    </button>
                                    <button
                                        onClick={() => setMemberType('beam')}
                                        className={`px-2 py-1 rounded text-xs transition-colors ${memberType === 'beam' ? 'bg-green-600 text-white' : 'bg-gray-100 hover:bg-gray-200'}`}
                                        title="梁"
                                    >
                                        梁
                                    </button>
                                    <button
                                        onClick={() => setMemberType('wall')}
                                        className={`px-2 py-1 rounded text-xs transition-colors ${memberType === 'wall' ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'}`}
                                        title="壁"
                                    >
                                        壁
                                    </button>
                                    <button
                                        onClick={() => setMemberType('slab')}
                                        className={`px-2 py-1 rounded text-xs transition-colors ${memberType === 'slab' ? 'bg-yellow-600 text-white' : 'bg-gray-100 hover:bg-gray-200'}`}
                                        title="スラブ"
                                    >
                                        スラブ
                                    </button>
                                </div>
                            </>
                        )}

                        <button
                            onClick={() => setTool('measure')}
                            className={`p-2 rounded transition-colors ${tool === 'measure' ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
                                }`}
                            title="計測ツール (寸法線)"
                        >
                            <Ruler className="w-5 h-5" />
                        </button>
                        <button
                            onClick={() => setShowLayerPanel(!showLayerPanel)}
                            className={`p-2 rounded transition-colors ${showLayerPanel ? 'bg-blue-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
                                }`}
                            title="レイヤーパネル"
                        >
                            <Layers className="w-5 h-5" />
                        </button>
                        <div className="w-[1px] bg-gray-300 mx-1 h-6 self-center"></div>
                        <button
                            onClick={() => setSettingsOpen(true)}
                            className="p-2 rounded transition-colors bg-gray-100 hover:bg-gray-200"
                            title="設定"
                        >
                            <Settings className="w-5 h-5" />
                        </button>
                        <button
                            onClick={() => setHelpOpen(true)}
                            className="p-2 rounded transition-colors bg-gray-100 hover:bg-gray-200"
                            title="ヘルプ"
                        >
                            <HelpCircle className="w-5 h-5" />
                        </button>
                    </div>

                    <div className="border-t border-gray-300 my-1"></div>

                    {/* Scale Calibration */}
                    <button
                        onClick={() => setShowCalibration(!showCalibration)}
                        className={`p-2 rounded w-full flex items-center justify-center gap-2 transition-colors ${showCalibration ? 'bg-blue-100 text-blue-800' : 'bg-gray-100 hover:bg-gray-200'}`}
                        title="スケール補正"
                    >
                        <Settings className="w-4 h-4" />
                        <span className="text-xs">倍率: {scale.toFixed(2)}</span>
                    </button>

                    {showCalibration && (
                        <div className="p-2 bg-gray-50 rounded border border-gray-200 text-xs">
                            <div className="mb-2">100pxの実寸法を入力:</div>
                            <div className="flex gap-1">
                                <input
                                    type="number"
                                    value={calibrationDistance}
                                    onChange={(e) => setCalibrationDistance(e.target.value)}
                                    className="w-16 px-1 border rounded"
                                    aria-label="100pxの実寸法(mm)"
                                />
                                <span className="flex items-center">mm</span>
                            </div>
                            <button
                                onClick={() => {
                                    const dist = parseFloat(calibrationDistance);
                                    if (dist > 0) {
                                        const newScale = dist / 100; // 100px = dist mm -> scale = dist/100 mm/px
                                        setScale(newScale);
                                        setShowCalibration(false);
                                        if (onScaleChange) onScaleChange(newScale);
                                    }
                                }}
                                className="mt-2 w-full bg-blue-600 text-white rounded py-1 hover:bg-blue-700"
                            >
                                適用 (100px基準)
                            </button>
                        </div>
                    )}

                    <div className="border-t border-gray-300 my-1"></div>

                    {/* Layer Selector */}
                    <div className="flex flex-col gap-2 p-2 bg-gray-50 rounded">
                        <label className="text-xs text-gray-600 font-semibold">アクティブレイヤー</label>
                        <div className="flex items-center gap-2">
                            <div
                                className="w-4 h-4 rounded border-2 border-gray-300 flex-shrink-0"
                                style={{ backgroundColor: layers.find(l => l.id === activeLayerId)?.color }}
                                title="レイヤーカラー"
                            ></div>
                            <select
                                value={activeLayerId}
                                onChange={(e) => setActiveLayerId(e.target.value)}
                                className="flex-1 px-2 py-1 border rounded text-xs bg-white"
                                title="作図するレイヤーを選択"
                            >
                                {layers.filter(l => !l.locked).map(layer => (
                                    <option key={layer.id} value={layer.id}>
                                        {layer.name}
                                    </option>
                                ))}
                            </select>
                        </div>
                        <div className="text-xs text-gray-500 mt-1">
                            {activeLayerId === 'ai-detection' && '⚠️ AI認識レイヤー'}
                            {activeLayerId === 'manual-drawing' && '✏️ 手動作図レイヤー'}
                            {activeLayerId === 'dimensions' && '📏 寸法線レイヤー'}
                            {activeLayerId === 'annotations' && '📝 注釈レイヤー'}
                        </div>
                    </div>

                    <div className="border-t border-gray-300 my-1"></div>

                    <div className="flex gap-2">
                        <button
                            onClick={handleZoomIn}
                            className="p-2 bg-gray-100 rounded hover:bg-gray-200 transition-colors"
                            title="Zoom In"
                        >
                            <ZoomIn className="w-5 h-5" />
                        </button>
                        <button
                            onClick={handleZoomOut}
                            className="p-2 bg-gray-100 rounded hover:bg-gray-200 transition-colors"
                            title="Zoom Out"
                        >
                            <ZoomOut className="w-5 h-5" />
                        </button>
                        <button
                            onClick={handleResetView}
                            className="p-2 bg-gray-100 rounded hover:bg-gray-200 transition-colors"
                            title="Reset View"
                        >
                            <Maximize2 className="w-5 h-5" />
                        </button>
                    </div>

                    <div className="border-t border-gray-300 my-1"></div>

                    {/* Snap Controls */}
                    <div className="flex flex-col gap-2">
                        <button
                            onClick={() => setSnapEnabled(!snapEnabled)}
                            className={`p-2 rounded transition-colors ${snapEnabled ? 'bg-green-600 text-white' : 'bg-gray-100 hover:bg-gray-200'
                                }`}
                            title={snapEnabled ? "Snap: ON" : "Snap: OFF"}
                        >
                            <Grid className="w-5 h-5" />
                        </button>

                        {snapEnabled && (
                            <select
                                value={gridSize}
                                onChange={(e) => setGridSize(Number(e.target.value))}
                                className="px-2 py-1 text-xs border rounded bg-white"
                                title="Grid Size"
                            >
                                <option value={10}>10px</option>
                                <option value={25}>25px</option>
                                <option value={50}>50px</option>
                                <option value={100}>100px</option>
                            </select>
                        )}
                    </div>

                    <div className="text-xs text-gray-600 text-center mt-1">
                        {(zoom * 100).toFixed(0)}%
                    </div>
                </div>
            </div>

            {/* Legend */}
            <div className="absolute top-4 right-4 z-10 bg-white p-4 rounded-lg shadow-xl border border-gray-200">
                <h3 className="font-bold mb-3 text-sm">AI Confidence</h3>
                <div className="space-y-2 text-xs">
                    <div className="flex items-center gap-2">
                        <div className="w-4 h-4 bg-green-500 rounded border border-green-600"></div>
                        <span>High (90-100%)</span>
                    </div>
                    <div className="flex items-center gap-2">
                        <div className="w-4 h-4 bg-yellow-500 rounded border border-yellow-600"></div>
                        <span>Medium (70-89%)</span>
                    </div>
                    <div className="flex items-center gap-2">
                        <div className="w-4 h-4 bg-red-500 rounded border border-red-600"></div>
                        <span>Low (&lt;70%)</span>
                    </div>
                </div>

                <div className="mt-4 pt-3 border-t border-gray-200">
                    <div className="text-xs text-gray-600">
                        <div>Annotations: {annotations.length}</div>
                        <div className="mt-1">
                            Low Confidence: {annotations.filter(a => a.confidence < 0.7).length}
                        </div>
                    </div>
                </div>
            </div>

            {/* Fabric Canvas */}
            <canvas ref={canvasEl} className="cursor-crosshair" />

            {/* Instructions */}
            <div className="absolute bottom-4 left-4 z-10 bg-black bg-opacity-75 text-white px-4 py-2 rounded-lg text-sm">
                <div className="flex gap-4">
                    <span>🖱️ Scroll: Zoom</span>
                    <span>✋ Drag: Pan</span>
                    <span>🎯 Click: Select</span>
                </div>
            </div>

            {showLayerPanel && (
                <LayerPanel
                    layers={layers}
                    activeLayerId={activeLayerId}
                    onToggleVisible={handleToggleLayerVisible}
                    onToggleLock={handleToggleLayerLock}
                    onSetActive={setActiveLayerId}
                    onAddLayer={handleAddLayer}
                    onDeleteLayer={handleDeleteLayer}
                    onUpdateLayerColor={handleUpdateLayerColor}
                />
            )}

            {/* Context Menu */}
            {contextMenu && (
                <ContextMenu
                    x={contextMenu.x}
                    y={contextMenu.y}
                    onAddToEstimation={handleAddToEstimation}
                    onToggleDeduction={handleToggleDeduction}
                    isDeduction={(contextMenu.object as any).isDeduction}
                    onClose={() => setContextMenu(null)}
                />
            )}

            {/* Estimation Dialog */}
            {showEstimationDialog && selectedShapeForEstimation && fabricCanvasRef.current && (
                <EstimationDialog
                    area={calculateNetArea(selectedShapeForEstimation, fabricCanvasRef.current.getObjects(), scale)}
                    shapeType={(selectedShapeForEstimation as any).type}
                    onConfirm={handleEstimationConfirm}
                    onCancel={() => {
                        setShowEstimationDialog(false);
                        setSelectedShapeForEstimation(null);
                        setContextMenu(null);
                    }}
                />
            )}

            <SettingsDialog
                isOpen={settingsOpen}
                onClose={() => setSettingsOpen(false)}
                gridSize={gridSize}
                snapThreshold={snapThreshold}
                onSave={handleSaveSettings}
            />

            <HelpDialog
                isOpen={helpOpen}
                onClose={() => setHelpOpen(false)}
            />

            {/* Real-time dimension tooltip */}
            {hoverTooltip && (
                <div
                    className="fixed z-50 bg-black text-white px-2 py-1 rounded text-xs pointer-events-none"
                    style={{
                        left: hoverTooltip.x + 10,
                        top: hoverTooltip.y + 10
                    }}
                >
                    {hoverTooltip.text}
                </div>
            )}

            {/* Debug Overlay */}
            <div className="absolute top-0 right-0 p-4 pointer-events-none z-50">
                <div className="bg-black/80 text-white p-4 rounded shadow-lg text-xs font-mono">
                    <h3 className="font-bold text-yellow-500 mb-2">🚀 SYSTEM STATUS MONITOR</h3>
                    <div className="grid grid-cols-2 gap-2">
                        <span>Project ID:</span>
                        <span className="text-blue-300">{projectId?.slice(0, 8)}...</span>

                        <span>Objects Loaded:</span>
                        <span className={`font-bold ${spatialObjects.length > 0 ? 'text-green-400' : 'text-red-500'}`}>
                            {spatialObjects.length} items
                        </span>

                        <span>Canvas Ready:</span>
                        <span className={fabricCanvasRef.current ? 'text-green-400' : 'text-red-500'}>
                            {fabricCanvasRef.current ? 'YES' : 'NO'}
                        </span>

                        <span>Loading:</span>
                        <span>{false ? 'YES' : 'NO'}</span>
                    </div>
                    {spatialObjects.length === 0 && (
                        <div className="mt-2 text-red-400 font-bold border-t border-red-500 pt-1">
                            ⚠️ NO DATA LOADED
                        </div>
                    )}
                    <div className="mt-2 text-gray-400">
                        {spatialObjects.length > 0 && `First: ${spatialObjects[0].type} at ${spatialObjects[0].position}`}
                    </div>
                </div>
            </div>
            {/* Inspector Panel */}
            {selectedObjectId && (
                <InspectorPanel
                    elementId={selectedObjectId}
                    onClose={() => setSelectedObjectId(null)}
                    onUpdate={onElementUpdate}
                />
            )}
            <IntegrityMonitor
                canvasObjectCount={spatialObjects.length}
                isCanvasLoaded={isLoaded}
                onFitView={() => {
                    if (fabricCanvasRef.current) {
                        fitSpatialObjectsToView(fabricCanvasRef.current, setZoom);
                    }
                }}
                onInspect={() => {
                    if (!fabricCanvasRef.current) {
                        alert("FATAL: fabricCanvasRef.current is NULL");
                        return;
                    }
                    const c = fabricCanvasRef.current;
                    const objs = c.getObjects();
                    const spatial = objs.filter((o: any) => o.isSpatialObject);
                    const vp = c.getViewportTransform();

                    const report = [
                        `Canvas Size: ${c.width} x ${c.height}`,
                        `Total Objects: ${objs.length}`,
                        `Spatial Objects: ${spatial.length}`,
                        `Raw Data Count: ${spatialObjects.length}`,
                        `Zoom: ${c.getZoom().toFixed(3)}`,
                        `Pan: X=${vp ? vp[4].toFixed(1) : '?'}, Y=${vp ? vp[5].toFixed(1) : '?'}`
                    ];

                    if (spatial.length > 0) {
                        const first = spatial[0];
                        report.push(`First Obj: L=${first.left?.toFixed(1)}, T=${first.top?.toFixed(1)}, W=${first.width}, H=${first.height}`);
                    } else if (spatialObjects.length > 0) {
                        const raw = spatialObjects[0];
                        report.push(`[WARN] No Rendered! Raw[0]: Pos=[${raw.position.join(', ')}]`);
                    }

                    alert(report.join('\n'));
                }}
            />
        </div>
    );
}

export default FabricCanvas;
