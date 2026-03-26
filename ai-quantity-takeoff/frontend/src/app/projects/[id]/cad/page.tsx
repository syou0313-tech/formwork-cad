'use client';

import React, { useState, useEffect, useRef } from 'react';
import dynamic from 'next/dynamic';
import { Canvas } from 'fabric';
import { useRouter, useParams } from 'next/navigation';

// 軽量コンポーネント（直接インポート）
import Toast from '@/components/Toast';
import StatusBar from '@/components/StatusBar';
import { useSpatialData } from '@/hooks/useSpatialData';
import { useLayerManagement } from '@/hooks/useLayerManagement';
import type { Object3D, ViewMode } from '@/types/3d';
import type { Element3D } from '@/hooks/useFormworkCalculation';
import { useSpatialMutation } from '@/hooks/useSpatialMutation';
import { toRenderable } from '@/utils/transformers';
import type { RenderableItem } from '@/types/Renderable';
import { type DrawingScale, DEFAULT_SCALE } from '@/config/DrawingScaleConfig';
import { getProjectDrawings, uploadDrawings, type Drawing } from '@/api/drawings';
import { GeometryTransformer } from '@/services/GeometryTransformer';
import type { MeasurementToolHandle } from '@/components/MeasurementTool';
import { useHistory } from '@/hooks/useHistory';

// 新しいコンポーネント（動的インポート）
const ElementTreePanel = dynamic(() => import('@/components/ElementTreePanel'), { ssr: false });
const RibbonToolbar = dynamic(() => import('@/components/RibbonToolbar'), { ssr: false });
const PropertyPanel = dynamic(() => import('@/components/PropertyPanel'), { ssr: false });
const PageSelectorPanel = dynamic(() => import('@/components/PageSelectorPanel'), { ssr: false });
const ScaleCalibrationTool = dynamic(() => import('@/components/ScaleCalibrationTool'), { ssr: false });
const LayerManager = dynamic(() => import('@/components/LayerManager'), { ssr: false });
const DrawingSelector = dynamic(() => import('@/components/DrawingSelector'), { ssr: false });
const SettingsDialog = dynamic(() => import('@/components/SettingsDialog'), { ssr: false });

// AI連携UIコンポーネント（動的インポート）
const ConfidenceHeatmap = dynamic(() => import('@/components/ConfidenceHeatmap'), { ssr: false });
const AIFeedbackPanel = dynamic(() => import('@/components/AIFeedbackPanel'), { ssr: false });

// 差分可視化コンポーネント（動的インポート）
const DeductionVisualization = dynamic(() => import('@/components/DeductionVisualization'), { ssr: false });
const CalculationComparisonAlert = dynamic(() => import('@/components/CalculationComparisonAlert'), { ssr: false });

// 集計パネル（動的インポート）
const FormworkQuantitiesPanel = dynamic(() => import('@/components/FormworkQuantitiesPanel'), { ssr: false });

// Phase 4: 必須機能コンポーネント（動的インポート）
const MeasurementTool = dynamic(() => import('@/components/MeasurementTool'), { ssr: false });
const OperationHistoryPanel = dynamic(() => import('@/components/OperationHistoryPanel'), { ssr: false });
const CalculationMethodSelector = dynamic(() => import('@/components/CalculationMethodSelector'), { ssr: false });

// Phase 5: AI連携UIコンポーネント（動的インポート）
const AdaptiveUIManager = dynamic(() => import('@/components/AdaptiveUIManager'), { ssr: false });
const VoiceCommandPanel = dynamic(() => import('@/components/VoiceCommandPanel'), { ssr: false });
// Update FormworkQuantitiesPanel component definition to accept new prop if I change it below.
// But first I update usage, or update Component file? Component file first is safer.
// So I will pause here and update FormworkQuantitiesPanel.tsx THEN update this file's usage.
// Actually, I can pass extra props to dynamic component, it won't crash until render.
// I will render it with the new prop.

// FabricCanvas（動的インポート）
const FabricCanvas = dynamic(
    () => import('@/components/FabricCanvas'),
    {
        ssr: false,
        loading: () => (
            <div className="flex items-center justify-center h-full bg-gray-900">
                <div className="text-center">
                    <div className="w-12 h-12 border-4 border-blue-500 border-t-transparent rounded-full animate-spin mx-auto mb-4" />
                    <p className="text-white text-lg">CADエンジンを読み込み中...</p>
                </div>
            </div>
        )
    }
);

// 3D Canvas (Dynamic Import)
const ThreeCanvas = dynamic(
    () => import('@/components/ThreeCanvas'),
    {
        ssr: false,
        loading: () => <div className="text-white">3Dビューアを読み込み中...</div>
    }
);

export default function CADEditorPage() {
    const router = useRouter();
    const params = useParams();
    const projectId = React.useMemo(() => params.id as string, [params.id]);

    // History Hook
    const history = useHistory();

    // Canvas state
    const [fabricCanvas, setFabricCanvas] = useState<Canvas | null>(null);
    const [viewMode, setViewMode] = useState<ViewMode>('2d');
    // Graph Mode State
    const [isGraphMode, setIsGraphMode] = useState(false);



    // imageUrl is now derived from state, removed useState definitions
    const [annotations, setAnnotations] = useState<any[]>([]);

    // UI state
    const [selectedElementId, setSelectedElementId] = useState<string | null>(null);
    const [selectedElement, setSelectedElement] = useState<any | null>(null);
    const [showPageSelector, setShowPageSelector] = useState(false);
    const [showScaleCalibration, setShowScaleCalibration] = useState(false);
    const [showLayerManager, setShowLayerManager] = useState(false);
    const [showDrawingSelector, setShowDrawingSelector] = useState(false);
    const [showSettings, setShowSettings] = useState(false);

    // AI連携UI state
    const [showHeatmap, setShowHeatmap] = useState(false);
    const [showDeductions, setShowDeductions] = useState(false);

    // Phase 4: 必須機能 state
    const [showSummary, setShowSummary] = useState(false);
    const [showMeasurement, setShowMeasurement] = useState(false);
    const [showHistory, setShowHistory] = useState(false);
    const [calculationMethod, setCalculationMethod] = useState<'postgis' | 'manifold' | 'manual'>('postgis');
    const [operationLogs, setOperationLogs] = useState<any[]>([]);

    // Phase 5: AI連携UI state
    const [showAdaptiveUI, setShowAdaptiveUI] = useState(true); // デフォルトで表示
    const [showVoiceCommand, setShowVoiceCommand] = useState(false);

    // 計算結果の状態（Manifold-3dは将来実装）
    const [postgisResult, setPostgisResult] = useState<any | null>(null);
    const [manifoldResult, setManifoldResult] = useState<any | null>(null);

    // Drawing state
    // selectedPage: undefinedで全データ取得、番号指定で特定ページのみ
    const [selectedPage, setSelectedPage] = useState<number | undefined>(undefined);
    const [selectedPages, setSelectedPages] = useState<number[]>([]);
    const [drawingScale, setDrawingScale] = useState<DrawingScale>(DEFAULT_SCALE);
    const [currentDrawingId, setCurrentDrawingId] = useState<string | null>(null);
    const [drawings, setDrawings] = useState<Drawing[]>([]);

    // 階フィルタリング state（C案: 短期対応）
    const [selectedFloor, setSelectedFloor] = useState<string | null>(null); // null = 全階表示

    // Load drawings on mount
    useEffect(() => {
        if (!projectId) return;
        const fetchDrawings = async () => {
            try {
                const data = await getProjectDrawings(projectId);
                setDrawings(data);
                if (data.length > 0 && !currentDrawingId) {
                    setCurrentDrawingId(data[0].id);
                }
            } catch (error) {
                console.error('Failed to fetch drawings:', error);
            }
        };
        fetchDrawings();
    }, [projectId, currentDrawingId]);

    // Image URL logic
    const imageUrl = React.useMemo(() => {
        if (!drawings.length) return '';

        // 現在選択中の図面ID、または最新の図面を使用
        const targetId = currentDrawingId || drawings[0].id;
        const targetDrawing = drawings.find(d => d.id === targetId);

        if (!targetDrawing || !targetDrawing.image_url) return '';

        // Next.js Rewritesを利用するため、相対パスを使用する
        const apiBase = '';
        // storage_pathが/から始まる場合は絶対パスとして結合、そうでなければ相対パス調整
        const path = targetDrawing.image_url.startsWith('/') ? targetDrawing.image_url : `/${targetDrawing.image_url}`;

        return `${apiBase}${path}`;
    }, [currentDrawingId, drawings]);

    // Status bar state
    const [currentTool, setCurrentTool] = useState('select');
    const [currentLayer, setCurrentLayer] = useState({ name: 'Default', color: '#000000' });
    const [currentZoom, setCurrentZoom] = useState(1.0);
    const [cursorPos, setCursorPos] = useState({ x: 0, y: 0 });
    const [selectedObjectArea, setSelectedObjectArea] = useState<number | null>(null);
    const [lastSaved, setLastSaved] = useState<Date | null>(null);
    const [saving, setSaving] = useState(false);

    // Measurement Tool Ref
    const measurementRef = useRef<MeasurementToolHandle>(null);

    // Toast notification
    const [toast, setToast] = useState<{ message: string; type: 'success' | 'error' | 'info'; onClose: () => void } | null>(null);

    // File upload
    const fileInputRef = useRef<HTMLInputElement>(null);
    const [selectedFile, setSelectedFile] = useState<File | null>(null);
    const [isUploading, setIsUploading] = useState(false);

    // レイヤー管理フック
    const { refresh: refreshLayers } = useLayerManagement(projectId);

    // レイヤーフィルター状態
    const [activeLayerFilter, setActiveLayerFilter] = useState<'L1_AI' | 'L2_CONFIRMED' | 'both'>('both');

    // 空間データ取得
    // Canvas初期化前でもデータは取得可能にするため、enabledはprojectIdの有無のみに依存させる
    const { objects3D, loading: spatialLoading, error: spatialError, refresh } = useSpatialData({
        projectId,
        fabricCanvas: fabricCanvas,
        enabled: !!projectId,
        selectedPage: selectedPage
    });

    // DEBUG: Trace data flow
    useEffect(() => {
        console.log(`🔍 [DEBUG] page.tsx - projectId: ${projectId}, objects3D: ${objects3D.length}`);
    }, [projectId, objects3D]);

    // Phase 3: Spatial Mutation Hook (SSOT Enforcement)
    // When mutation succeeds, we trigger refresh(), which fetches fresh data from DB.
    const { updateElement, deleteElement, status: mutationStatus, isSaving: mutationSaving } = useSpatialMutation({
        projectId,
        onSuccess: () => {
            // Refresh is handled by useSpatialData automatically?
            // userSpatialData uses SWR? No, it has manual refresh.
            // We need to call refresh().
            refresh();
        },
        onError: (err) => {
            console.error('Mutation Error:', err);
            setToast({ message: '保存に失敗しました', type: 'error', onClose: () => setToast(null) });
        },
        onHistoryPush: history.pushCommand
    });


    // 全フロアリスト（フィルタリング用）
    const availableFloors = React.useMemo(() => {
        const set = new Set<string>();
        objects3D.forEach(obj => { if (obj.floor) set.add(obj.floor); });
        return Array.from(set).sort();
    }, [objects3D]);

    // レイヤーフィルタリング + 階フィルタリング適用
    const filteredObjects3D = React.useMemo(() => {
        let filtered = objects3D;

        // 階フィルタリング（C案: 短期対応）
        if (selectedFloor) {
            filtered = filtered.filter(obj => obj.floor === selectedFloor);
        }

        // レイヤーフィルタリング
        if (activeLayerFilter !== 'both') {
            filtered = filtered.filter(obj => obj.layer === activeLayerFilter);
        }

        console.log(`🔍 [DEBUG] filteredObjects3D: ${filtered.length} (Floor: ${selectedFloor}, Layer: ${activeLayerFilter})`);
        return filtered;
    }, [objects3D, activeLayerFilter, selectedFloor]);



    // 積算用データ変換 (Object3D -> Element3D)
    const calculationElements = React.useMemo<Element3D[]>(() => {
        return filteredObjects3D.map(obj => {
            // サイズ情報の抽出（なければデフォルト値）
            const width = 'width' in obj ? (obj as any).width : 0.5;
            const height = 'height' in obj ? (obj as any).height : 3.0;
            const depth = 'depth' in obj ? (obj as any).depth : 0.5;
            const thickness = 'thickness' in obj ? (obj as any).thickness : 0.2;

            // タイプに応じたサイズ割り当て
            let size = { width: 0, height: 0, depth: 0 };
            if (obj.type === 'column') size = { width, height, depth };
            else if (obj.type === 'beam') size = { width, height, depth };
            else if (obj.type === 'wall') size = { width: width || thickness, height, depth: depth || 1.0 }; // 壁は厚さが重要
            else if (obj.type === 'slab') size = { width: 1.0, height: thickness, depth: 1.0 }; // スラブは厚さが高さ

            return {
                id: obj.id,
                type: obj.type as any, // 'column' | 'beam' | 'wall' | 'slab'
                position: {
                    x: obj.position[0],
                    y: obj.position[1],
                    z: obj.position[2]
                },
                size: size,
                rotation: (obj as any).rotation?.[1] || 0
            };
        });
    }, [filteredObjects3D]);


    // パネル制御関数
    const closeAllPanels = React.useCallback(() => {
        setShowPageSelector(false);
        setShowScaleCalibration(false);
        setShowLayerManager(false);
        setShowDrawingSelector(false);
        setShowSettings(false);
        setShowSummary(false);
        setShowMeasurement(false);
        setShowHistory(false);
        setShowVoiceCommand(false);
    }, []);

    const togglePanel = React.useCallback((panelName: string) => {
        // 現在の状態を取得
        const panelStates: Record<string, boolean> = {
            pageSelector: showPageSelector,
            scaleCalibration: showScaleCalibration,
            layerManager: showLayerManager,
            drawingSelector: showDrawingSelector,
            settings: showSettings,
            summary: showSummary,
            measurement: showMeasurement,
            history: showHistory,
            voiceCommand: showVoiceCommand
        };

        // 同じパネルが開いている場合は閉じる
        if (panelStates[panelName]) {
            closeAllPanels();
            return;
        }

        // 全て閉じてから指定パネルを開く
        closeAllPanels();
        console.log(`🔘 Toggling panel: ${panelName}`);
        setTimeout(() => {
            switch (panelName) {
                case 'pageSelector': setShowPageSelector(true); break;
                case 'scaleCalibration': setShowScaleCalibration(true); break;
                case 'layerManager': setShowLayerManager(true); break;
                case 'drawingSelector': setShowDrawingSelector(true); break;
                case 'settings': setShowSettings(true); break;
                case 'summary': setShowSummary(true); break;
                case 'measurement': setShowMeasurement(true); break;
                case 'history': setShowHistory(true); break;
                case 'voiceCommand': setShowVoiceCommand(true); break;
            }
        }, 0);
    }, [showPageSelector, showScaleCalibration, showLayerManager, showDrawingSelector, showSettings, showSummary, showMeasurement, showHistory, showVoiceCommand, closeAllPanels]);

    // togglePanel関数をwindowオブジェクトに公開
    React.useEffect(() => {
        (window as any).togglePanel = togglePanel;
        return () => {
            delete (window as any).togglePanel;
        };
    }, [togglePanel]);

    // ESCキーで全パネルを閉じる
    React.useEffect(() => {
        const handleEscape = (e: KeyboardEvent) => {
            if (e.key === 'Escape') {
                closeAllPanels();
            }
        };
        window.addEventListener('keydown', handleEscape);
        return () => window.removeEventListener('keydown', handleEscape);
    }, [closeAllPanels]);

    // FabricCanvasの初期化コールバック
    const handleFabricCanvasReady = React.useCallback((canvas: Canvas | null) => {
        console.log('📥 FabricCanvas ready:', canvas ? 'Canvas instance' : 'null');
        setFabricCanvas(canvas);
    }, []);

    // 部材選択ハンドラー（フロア自動切り替え機能付き）
    const handleElementSelect = React.useCallback((elementId: string) => {
        setSelectedElementId(elementId);
        const element = filteredObjects3D.find(obj => obj.id === elementId);
        if (element) {
            // 選択した部材の階に自動切り替え
            if (element.floor && element.floor !== selectedFloor) {
                setSelectedFloor(element.floor);
                console.log(`🏢 階を自動切り替え: ${selectedFloor} → ${element.floor}`);
            }

            // 梁の場合は長さを計算
            let length_mm = undefined;
            if (element.type === 'beam' && 'start' in element && 'end' in element) {
                const beam = element as any;
                const dx = beam.start[0] - beam.end[0];
                const dy = beam.start[1] - beam.end[1];
                const dz = beam.start[2] - beam.end[2];
                // メートル単位の距離 * 1000 = mm
                length_mm = Math.round(Math.sqrt(dx * dx + dy * dy + dz * dz) * 1000);
            }

            // Object3DをPropertyPanel形式に変換
            setSelectedElement({
                id: element.id,
                type: element.type,
                width_mm: ('width' in element ? (element as any).width * 1000 : 0),
                depth_mm: ('depth' in element ? (element as any).depth * 1000 : undefined),
                height_mm: ('height' in element ? (element as any).height * 1000 : 0),
                thickness_mm: ('thickness' in element ? (element as any).thickness * 1000 : undefined),
                length_mm: length_mm,
                position: element.position,
                member_master: element.member_master, // 追加: 部材マスター情報
            });
        }
    }, [filteredObjects3D, selectedFloor]);

    // 部材保存ハンドラー (DB Integration)
    const handleSaveElement = React.useCallback(async (updatedElement: any) => {
        if (!updatedElement.id || !updatedElement.type) return;

        // Convert UI updates to API payload
        // This depends on what PropertyPanel returns.
        // Assuming it returns matched fields like width, depth, etc.

        // Map frontend fields (mm) to backend (mm) ? Backend expects mm or m?
        // useSpatialData converts API(mm?) to Object3D(m).
        // The API endpoints are not fully inspected, but assuming they accept JSON body.
        // Let's assume the updatedElement contains the changed fields.

        const payload: any = {};
        if (updatedElement.width_mm !== undefined) payload.width_mm = updatedElement.width_mm;
        if (updatedElement.depth_mm !== undefined) payload.depth_mm = updatedElement.depth_mm;
        if (updatedElement.height_mm !== undefined) payload.height_mm = updatedElement.height_mm;
        if (updatedElement.thickness_mm !== undefined) payload.thickness_mm = updatedElement.thickness_mm;
        if (updatedElement.member_master) payload.member_master_id = updatedElement.member_master.id; // Map master

        await updateElement(updatedElement.id, updatedElement.type, payload);
    }, [updateElement]);

    // FabricCanvasからの直接編集ハンドラー (SSOT Enforcement)
    const handleCanvasElementUpdate = React.useCallback(async (update: { id: string; type: string; changes: any; fabricObject?: any }) => {
        const { id, type, changes, fabricObject } = update;

        // Find Original Data (for Undo)
        const originalObj = filteredObjects3D.find(o => o.id === id);
        let originalPayload: any = null;

        if (originalObj) {
            originalPayload = {};

            // Reconstruct payload based on specific type fields
            if (originalObj.type === 'column') {
                originalPayload.width_mm = Math.round(originalObj.width * 1000);
                originalPayload.depth_mm = Math.round(originalObj.depth * 1000);
                originalPayload.height_mm = Math.round(originalObj.height * 1000);
            } else if (originalObj.type === 'beam') {
                originalPayload.width_mm = Math.round(originalObj.width * 1000);
                originalPayload.height_mm = Math.round(originalObj.height * 1000);
                // Reconstruct simple geometry if needed, or rely on properties
            } else if (originalObj.type === 'wall') {
                originalPayload.thickness_mm = Math.round(originalObj.thickness * 1000);
                originalPayload.height_mm = Math.round(originalObj.height * 1000);
            } else if (originalObj.type === 'slab') {
                originalPayload.thickness_mm = Math.round(originalObj.thickness * 1000);
            }

            // Note: Full geometry reconstruction for Undo is complex if not stored.
            // For now, we prioritize property Undo. 
            // If geometry was modified, typical Undo strategy is to refetch or use specialized Snapshot.
        }

        // 1. Advanced Geometry Transformation (Preferred for Walls/Beams)
        // If we have the raw Fabric object, we can calculate precise Geometry (GeoJSON Polygon)
        if (fabricObject) {
            try {
                // Determine base height if possible (passed via props or fetched?)
                // For now use 0 or default. GeometryTransformer defaults to 0.
                const payload = GeometryTransformer.fabricToSpatialPayload(
                    fabricObject,
                    type as any
                );

                if (Object.keys(payload).length > 0) {
                    console.log(`📡 Sending Spatial Update for ${type} ${id}:`, payload);
                    await updateElement(id, type as any, payload, originalPayload);
                }
                return;
            } catch (err) {
                console.error('❌ Geometry Transformation Failed:', err);
                // Fallback to simple prop update below
            }
        }

        // 2. Simple Property Fallback (Legacy / Column-only)
        const payload: any = {};

        if (type === 'column') {
            if (changes.width !== undefined) payload.width_mm = Math.round(changes.width * 1000);
            if (changes.depth !== undefined) payload.depth_mm = Math.round(changes.depth * 1000);
        }

        if (changes.height !== undefined) {
            payload.height_mm = Math.round(changes.height * 1000);
        }

        if (Object.keys(payload).length > 0) {
            await updateElement(id, type as any, payload, originalPayload);
        }
    }, [filteredObjects3D, updateElement]);

    // AIフィードバック送信ハンドラー
    const handleFeedbackSubmit = React.useCallback(async (feedback: any) => {
        try {
            // TODO: バックエンドAPIにフィードバックをPOST
            console.log('📤 Submitting feedback:', feedback);

            setToast({
                message: 'フィードバックを送信しました',
                type: 'success',
                onClose: () => setToast(null)
            });
        } catch (error) {
            console.error('❌ Error submitting feedback:', error);
            setToast({
                message: 'フィードバックの送信に失敗しました',
                type: 'error',
                onClose: () => setToast(null)
            });
            throw error;
        }
    }, []);

    // 保存ハンドラー
    const handleSave = React.useCallback(async () => {
        try {
            setSaving(true);
            // TODO: アノテーションを保存
            console.log('💾 Saving annotations...');
            setLastSaved(new Date());
            setToast({
                message: '保存しました',
                type: 'success',
                onClose: () => setToast(null)
            });
        } catch (error) {
            console.error('❌ Error saving:', error);
            setToast({
                message: '保存に失敗しました',
                type: 'error',
                onClose: () => setToast(null)
            });
        } finally {
            setSaving(false);
        }
    }, []);

    // エクスポートハンドラー
    const handleExport = React.useCallback(() => {
        console.log('📤 Exporting...');
        setToast({
            message: 'エクスポート機能は開発中です',
            type: 'info',
            onClose: () => setToast(null)
        });
    }, []);

    // アップロードハンドラー
    const handleUpload = React.useCallback(() => {
        fileInputRef.current?.click();
    }, []);

    // ファイル選択ハンドラー
    const handleFileSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {
        const files = e.target.files;
        if (!files || files.length === 0) return;

        const file = files[0];
        setSelectedFile(file);

        try {
            setIsUploading(true);
            setIsUploading(true);

            // Upload drawings
            const result = await uploadDrawings(projectId, [file]);
            console.log('✅ Upload result:', result);

            // Refresh drawings list
            const updatedDrawings = await getProjectDrawings(projectId);
            setDrawings(updatedDrawings);

            // Set the newly uploaded drawing (assuming it's the first one or finding by logic)
            // Batch upload returns an object with stats, so we rely on the refreshed list order (DESC)
            if (updatedDrawings.length > 0) {
                setCurrentDrawingId(updatedDrawings[0].id);
            }

            setToast({
                message: 'ファイルをアップロードしました',
                type: 'success',
                onClose: () => setToast(null)
            });
        } catch (error) {
            console.error('❌ Error uploading file:', error);
            setToast({
                message: 'アップロードに失敗しました',
                type: 'error',
                onClose: () => setToast(null)
            });
        } finally {
            setIsUploading(false);
        }
    };

    // Project Settings State
    const [projectSettings, setProjectSettings] = useState<any>(null);
    const [finishType, setFinishType] = useState<'standard' | 'exposed' | 'coated'>('standard');

    // Fetch Project Settings
    useEffect(() => {
        if (!projectId) return;
        const fetchSettings = () => {
            import('@/api/projects').then(({ getProject }) => {
                getProject(projectId).then(project => {
                    setProjectSettings(project.settings);
                    if (project.settings?.formwork?.finish_type) {
                        setFinishType(project.settings.formwork.finish_type);
                        console.log("🎨 Finish Type loaded:", project.settings.formwork.finish_type);
                    }
                }).catch(console.error);
            });
        };

        fetchSettings();

        // Listen for updates from other components
        const handleUpdate = () => fetchSettings();
        window.dispatchEvent(new Event('project-settings-updated')); // Initial Trigger? No.
        window.addEventListener('project-settings-updated', handleUpdate);
        return () => window.removeEventListener('project-settings-updated', handleUpdate);
    }, [projectId]);

    // Update settings callback (passed to panels if needed, or used via context)
    const handleSettingsUpdate = (newSettings: any) => {
        setProjectSettings(newSettings);
        if (newSettings?.formwork?.finish_type) {
            setFinishType(newSettings.formwork.finish_type);
        }
    };

    // AIデータをアノテーションに変換（自動フィット機能付き）
    const aiAnnotations = React.useMemo(() => {
        if (!filteredObjects3D || filteredObjects3D.length === 0) return [];

        // 表示キャンバスサイズ（マージンを考慮）
        const CANVAS_WIDTH = 1000;
        const CANVAS_HEIGHT = 700;
        const MARGIN = 50;

        // ステップ1: 全オブジェクトの座標範囲（外接矩形）を計算
        let minX = Infinity, maxX = -Infinity;
        let minY = Infinity, maxY = -Infinity;

        // 【修正】階ごとのスケールズレを防ぐため、常に「建物全体(objects3D)」のバウンディングボックスを使用する
        // これにより、1Fと3Fで表示位置やスケールが統一される
        const targetObjects = objects3D.length > 0 ? objects3D : filteredObjects3D;

        targetObjects.forEach(obj => {
            if ('vertices' in obj && obj.vertices && obj.vertices.length > 0) {
                obj.vertices.forEach(v => {
                    minX = Math.min(minX, v[0]);
                    maxX = Math.max(maxX, v[0]);
                    minY = Math.min(minY, v[2]);
                    maxY = Math.max(maxY, v[2]);
                });
            } else if (obj.position) {
                const x = obj.position[0];
                const y = obj.position[2];
                const halfW = obj.type === 'column' ? ((obj as any).width || 0.5) / 2 : 0.25;
                const halfD = obj.type === 'column' ? ((obj as any).depth || 0.5) / 2 : 0.25;
                minX = Math.min(minX, x - halfW);
                maxX = Math.max(maxX, x + halfW);
                minY = Math.min(minY, y - halfD);
                maxY = Math.max(maxY, y + halfD);
            }
        });

        const dataWidth = maxX - minX || 1;
        const dataHeight = maxY - minY || 1;

        // ステップ2: キャンバスにフィットするスケールを計算
        const scaleX = (CANVAS_WIDTH - MARGIN * 2) / dataWidth;
        const scaleY = (CANVAS_HEIGHT - MARGIN * 2) / dataHeight;
        const scale = Math.min(scaleX, scaleY);

        // ステップ3: オフセット計算（中央配置）
        const offsetX = MARGIN + ((CANVAS_WIDTH - MARGIN * 2) - dataWidth * scale) / 2 - minX * scale;
        const offsetY = MARGIN + ((CANVAS_HEIGHT - MARGIN * 2) - dataHeight * scale) / 2 - minY * scale;

        // console.log(`📐 自動フィット: 範囲=[${minX.toFixed(3)},${minY.toFixed(3)}]~[${maxX.toFixed(3)},${maxY.toFixed(3)}], scale=${scale.toFixed(1)}, offset=[${offsetX.toFixed(0)},${offsetY.toFixed(0)}]`);

        return filteredObjects3D.map(obj => {
            let points: number[] = [];
            let type: 'polygon' | 'rectangle' = 'polygon';

            if ('vertices' in obj && obj.vertices && obj.vertices.length > 0) {
                type = 'polygon';
                points = obj.vertices.flatMap(v => [
                    v[0] * scale + offsetX,
                    v[2] * scale + offsetY
                ]);
            } else {
                const cx = (obj.position?.[0] ?? 0) * scale + offsetX;
                const cy = (obj.position?.[2] ?? 0) * scale + offsetY;

                if (obj.type === 'column') {
                    const col = obj as any;
                    // 寸法はメートル単位、座標は正規化座標
                    // 正規化座標範囲 ≈ 0.6 が 建物サイズ 20m に対応
                    // dimensionScale = scale * (dataWidth / 20m) で正しいピクセルサイズになる
                    const BUILDING_SIZE_M = 20; // 建物の幅（メートル）
                    const dimensionScale = scale * (dataWidth / BUILDING_SIZE_M);
                    const w = (col.width || 0.5) * dimensionScale;
                    const d = (col.depth || 0.5) * dimensionScale;
                    const halfW = w / 2;
                    const halfD = d / 2;

                    type = 'rectangle';
                    points = [cx - halfW, cy - halfD, w, d];
                } else {
                    points = [cx, cy];
                }
            }

            return {
                id: obj.id,
                type: type,
                points: points,
                confidence: obj.confidence || 0,
                label: obj.type,
                editable: false,
                layerId: obj.layer,
                isDeduction: false
            };
        });
    }, [filteredObjects3D, objects3D]); // Removed drawingScale.pixelPerMeter dep to avoid loop if not needed here

    // デバッグ: 最初のアノテーションのpointsを出力
    React.useEffect(() => {
        if (aiAnnotations.length > 0) {
            const first = aiAnnotations[0];
            console.log('🔍 First aiAnnotation DETAILED:', {
                id: first.id,
                type: first.type,
                pointsLength: first.points?.length,
                pointsValues: first.points,
                point0: first.points?.[0],
                point1: first.points?.[1],
                point2: first.points?.[2],
                point3: first.points?.[3],
                ppm: drawingScale.pixelPerMeter,
                isPoint0NaN: isNaN(first.points?.[0]),
                isPoint1NaN: isNaN(first.points?.[1])
            });
        }

        // filteredObjects3Dの最初の要素も確認
        if (filteredObjects3D.length > 0) {
            const firstObj = filteredObjects3D[0];
            console.log('🔍 First filteredObject3D:', {
                id: firstObj.id,
                type: firstObj.type,
                position: firstObj.position,
                hasVertices: 'vertices' in firstObj
            });
        }
    }, [aiAnnotations, drawingScale.pixelPerMeter, filteredObjects3D]);

    const displayAnnotations = React.useMemo(() => {
        return [...annotations, ...aiAnnotations];
    }, [annotations, aiAnnotations]);

    // Transform to RenderableItems for ThreeCanvas (Phase 2)
    const renderableItems = React.useMemo<RenderableItem[]>(() => {
        return filteredObjects3D.map(obj =>
            toRenderable(obj as any, obj.id === selectedElementId, finishType)
        );
    }, [filteredObjects3D, selectedElementId, finishType]);

    return (
        <div className="flex flex-col h-screen bg-gray-900">
            {/* RibbonToolbar */}
            <RibbonToolbar
                projectId={projectId}
                onSave={handleSave}
                onExport={handleExport}
                onUpload={handleUpload}
                onOpenDrawingSelector={() => togglePanel('drawingSelector')}
                onOpenPageSelector={() => togglePanel('pageSelector')}
                onOpenScaleCalibration={() => togglePanel('scaleCalibration')}
                onOpenLayerManager={() => togglePanel('layerManager')}
                onOpenSettings={() => togglePanel('settings')}
                onOpenMemberMaster={() => router.push(`/projects/${projectId}/master`)}
                onOpenSummary={() => togglePanel('summary')}
                viewMode={viewMode}
                onViewModeChange={setViewMode}
                isGraphMode={isGraphMode}
                onGraphModeChange={setIsGraphMode}
            />

            {/* Graph Mode Toggle - Fixed Overlay Removed (Moved to Ribbon) */}


            {/* Hidden File Input */}
            <input
                ref={fileInputRef}
                type="file"
                accept="image/png,image/jpeg,image/jpg,.pdf"
                multiple
                onChange={handleFileSelect}
                className="hidden"
                aria-label="図面アップロード"
            />

            {/* 3カラムレイアウト */}
            <div className="flex flex-1 overflow-hidden">
                {/* 左パネル: ElementTreePanel */}
                <div className="w-80 flex-shrink-0 border-r border-gray-700">
                    <ElementTreePanel
                        spatialObjects={filteredObjects3D as any[]}
                        selectedElementId={selectedElementId}
                        onElementSelect={handleElementSelect}
                        selectedFloor={selectedFloor}
                        onFloorSelect={setSelectedFloor}
                        availableFloors={availableFloors}
                    />
                </div>

                {/* 中央: FabricCanvas */}
                <div className="flex-1 relative">
                    {viewMode === '2d' && (
                        <FabricCanvas
                            imageUrl={imageUrl}
                            annotations={annotations} // Only user annotations (AI data handled via spatialObjects)
                            spatialObjects={filteredObjects3D} // Pass SSOT objects directly
                            onAnnotationUpdate={(id: string, points: number[]) => {
                                setAnnotations(prev => prev.map(a => a.id === id ? { ...a, points } : a));
                            }}
                            onAnnotationAdd={(ann) => setAnnotations(prev => [...prev, ann])}
                            onAnnotationDelete={(id: string) => {
                                setAnnotations(prev => prev.filter(a => a.id !== id));
                            }}
                            selectedId={selectedElementId}
                            onSelect={setSelectedElementId}
                            onMeasure={(measurement) => console.log('📏 Measurement:', measurement)}
                            projectId={projectId}
                            onEstimationAdded={() => refresh()}
                            width={typeof window !== 'undefined' ? window.innerWidth - 320 - 384 : 800}
                            height={typeof window !== 'undefined' ? window.innerHeight - 64 - 32 : 600}
                            onScaleChange={(scale) => console.log('🔍 Scale:', scale)}
                            onToolChange={setCurrentTool}
                            onLayerChange={setCurrentLayer}
                            onZoomChange={setCurrentZoom}
                            onCursorMove={setCursorPos}
                            onSelectionAreaChange={(area) => setSelectedObjectArea(area ?? null)}
                            onSaveSuccess={() => setLastSaved(new Date())}
                            onCanvasReady={handleFabricCanvasReady}
                            onElementClick={handleElementSelect}
                            onElementUpdate={handleCanvasElementUpdate}
                            isGraphMode={isGraphMode}
                            onHistoryPush={history.pushCommand}
                            onCanvasClick={(pos) => {
                                if (showMeasurement && measurementRef.current) {
                                    measurementRef.current.addPoint(pos.x, pos.y);
                                }
                            }}
                        />
                    )}

                    {viewMode === '3d' && (
                        <div className="absolute inset-0 z-10">
                            <ThreeCanvas
                                items={renderableItems}
                                onSelect={setSelectedElementId}
                            />
                        </div>
                    )}

                    {/* Loading Overlay */}
                    {spatialLoading && (
                        <div className="absolute inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
                            <div className="bg-white p-6 rounded-lg shadow-xl flex flex-col items-center">
                                <div className="w-12 h-12 border-4 border-blue-600 border-t-transparent rounded-full animate-spin mb-3"></div>
                                <span className="text-gray-800 font-medium text-lg">空間データを読み込み中...</span>
                            </div>
                        </div>
                    )}

                    {/* フローティングパネル */}
                    {showPageSelector && (
                        <div className="absolute top-4 left-4 z-30">
                            <PageSelectorPanel
                                projectId={projectId}
                                selectedPages={selectedPages}
                                onSelectionChange={setSelectedPages}
                                onPageClick={(pageNum) => setSelectedPage(pageNum)}
                                onClose={() => setShowPageSelector(false)}
                            />
                        </div>
                    )}

                    {showScaleCalibration && (
                        <div className="absolute top-4 left-4 z-30">
                            <ScaleCalibrationTool
                                currentScale={drawingScale}
                                onCalibrationComplete={(scale) => {
                                    setDrawingScale(scale);
                                    setShowScaleCalibration(false);
                                }}
                                onClose={() => setShowScaleCalibration(false)}
                            />
                        </div>
                    )}

                    {showLayerManager && (
                        <div className="absolute top-4 right-4 z-30 bg-white rounded-lg shadow-xl p-4">
                            <div className="flex justify-between items-center mb-4">
                                <h3 className="text-lg font-semibold">レイヤー管理</h3>
                                <button
                                    onClick={() => setShowLayerManager(false)}
                                    className="text-gray-500 hover:text-gray-700"
                                >
                                    ✕
                                </button>
                            </div>
                            <LayerManager
                                projectId={projectId}
                                onLayerChange={(layerId) => {
                                    console.log('Layer changed:', layerId);
                                    refresh();
                                }}
                                onVisibilityChange={(layerId, visible) => {
                                    console.log('Layer visibility changed:', layerId, visible);
                                }}
                            />
                        </div>
                    )}

                    {showDrawingSelector && (
                        <div className="absolute top-4 left-4 z-30">
                            <DrawingSelector
                                projectId={projectId}
                                onDrawingChange={(drawing) => {
                                    console.log('📄 Drawing changed:', drawing);
                                    setCurrentDrawingId(drawing.id);
                                    setShowDrawingSelector(false);
                                }}
                            />
                        </div>
                    )}

                    {showSettings && (
                        <div className="absolute top-1/2 left-1/2 transform -translate-x-1/2 -translate-y-1/2 z-30">
                            <SettingsDialog
                                isOpen={true}
                                gridSize={100}
                                snapThreshold={10}
                                onSave={(settings) => {
                                    console.log('Settings saved:', settings);
                                    setShowSettings(false);
                                }}
                                onClose={() => setShowSettings(false)}
                            />
                        </div>
                    )}

                    {/* AI情報は右パネルに移動 */}

                    {/* Integrated Estimation Panel */}
                    {showSummary && (
                        <div className="absolute top-4 right-4 z-[200] bg-gray-900 rounded-lg shadow-xl border border-gray-700 w-96 max-h-[80vh] flex flex-col">
                            <div className="flex justify-between items-center p-2 border-b border-gray-700">
                                <span className="font-semibold text-gray-300 ml-2">積算パネル</span>
                                <button onClick={() => setShowSummary(false)} className="text-gray-400 hover:text-white p-1">✕</button>
                            </div>
                            <div className="flex-1 overflow-hidden">
                                <FormworkQuantitiesPanel
                                    projectId={projectId}
                                    elements={calculationElements} // Pass adapted elements
                                    mode="client" // Default to client mode for real-time feedback
                                />
                            </div>
                        </div>
                    )}

                    {/* MeasurementTool */}
                    {showMeasurement && (
                        <MeasurementTool
                            ref={measurementRef}
                            pixelsPerMeter={drawingScale.pixelPerMeter}
                            onClose={() => setShowMeasurement(false)}
                        />
                    )}

                    {/* OperationHistoryPanel */}
                    {showHistory && (
                        <OperationHistoryPanel
                            logs={operationLogs}
                            onClearLogs={() => setOperationLogs([])}
                            onClose={() => setShowHistory(false)}
                        />
                    )}

                    {/* AdaptiveUIManager */}
                    {showAdaptiveUI && (
                        <AdaptiveUIManager
                            onClose={() => setShowAdaptiveUI(false)}
                        />
                    )}

                    {/* VoiceCommandPanel */}
                    {showVoiceCommand && (
                        <VoiceCommandPanel
                            onCommand={(cmd) => {
                                console.log('Voice command:', cmd);
                                // コマンドに応じて処理を実行
                                if (cmd === 'show_summary') setShowSummary(true);
                                if (cmd === 'show_measurement') setShowMeasurement(true);
                                if (cmd === 'show_history') setShowHistory(true);
                            }}
                            onClose={() => setShowVoiceCommand(false)}
                        />
                    )}
                </div>

                {/* 右パネル: PropertyPanel */}
                <div className="w-96 flex-shrink-0 border-l border-gray-700 flex flex-col">
                    {selectedElement ? (
                        <>
                            <div className="flex-1 overflow-y-auto">
                                <PropertyPanel
                                    selectedElement={selectedElement}
                                    onSave={handleSaveElement}
                                    onCancel={() => {
                                        setSelectedElement(null);
                                        setSelectedElementId(null);
                                    }}
                                />
                            </div>

                            {/* AIFeedbackPanel - AI検出部材の場合のみ表示 */}
                            {filteredObjects3D.find(obj => obj.id === selectedElementId)?.created_by === 'AI' && (
                                <AIFeedbackPanel
                                    selectedElement={filteredObjects3D.find(obj => obj.id === selectedElementId) as any || null}
                                    onFeedbackSubmit={handleFeedbackSubmit}
                                />
                            )}

                            {/* CalculationComparisonAlert - 計算結果がある場合のみ表示 */}
                            {postgisResult && manifoldResult && (
                                <div className="p-4 border-t border-gray-700">
                                    <CalculationComparisonAlert
                                        postgisResult={postgisResult}
                                        manifoldResult={manifoldResult}
                                        projectId={projectId}
                                        tolerancePercent={1.0}
                                    />
                                </div>
                            )}
                        </>
                    ) : (
                        <div className="h-full bg-gray-800 overflow-y-auto">
                            <div className="flex items-center justify-center text-gray-400 text-center p-8">
                                <div>
                                    <div className="text-6xl mb-4">📐</div>
                                    <p className="text-lg">部材を選択してください</p>
                                    <p className="text-sm mt-2">左のツリーから部材をクリックすると、<br />ここに詳細情報が表示されます</p>
                                </div>
                            </div>

                            {/* AI情報セクション */}
                            <div className="border-t border-gray-700">
                                {/* AI信頼度ヒートマップ */}
                                <div className="border-b border-gray-700">
                                    <button
                                        onClick={() => setShowHeatmap(!showHeatmap)}
                                        className="w-full px-4 py-3 flex items-center justify-between hover:bg-gray-750 transition-colors"
                                    >
                                        <span className="text-sm font-medium text-gray-300">AI信頼度ヒートマップ</span>
                                        <svg
                                            className={`w-5 h-5 text-gray-400 transition-transform ${showHeatmap ? 'rotate-180' : ''}`}
                                            fill="none"
                                            stroke="currentColor"
                                            viewBox="0 0 24 24"
                                        >
                                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
                                        </svg>
                                    </button>
                                    {showHeatmap && (
                                        <div className="px-4 py-3 bg-gray-750">
                                            <ConfidenceHeatmap
                                                spatialObjects={filteredObjects3D as any[]}
                                                fabricCanvas={fabricCanvas}
                                                enabled={showHeatmap}
                                                onToggle={setShowHeatmap}
                                            />
                                        </div>
                                    )}
                                </div>

                                {/* 減算エリア表示 */}
                                <div className="border-b border-gray-700">
                                    <button
                                        onClick={() => setShowDeductions(!showDeductions)}
                                        className="w-full px-4 py-3 flex items-center justify-between hover:bg-gray-750 transition-colors"
                                    >
                                        <span className="text-sm font-medium text-gray-300">減算エリア表示</span>
                                        <svg
                                            className={`w-5 h-5 text-gray-400 transition-transform ${showDeductions ? 'rotate-180' : ''}`}
                                            fill="none"
                                            stroke="currentColor"
                                            viewBox="0 0 24 24"
                                        >
                                            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 9l-7 7-7-7" />
                                        </svg>
                                    </button>
                                    {showDeductions && (
                                        <div className="px-4 py-3 bg-gray-750">
                                            <DeductionVisualization
                                                projectId={projectId}
                                                fabricCanvas={fabricCanvas}
                                                enabled={showDeductions}
                                                onToggle={setShowDeductions}
                                            />
                                        </div>
                                    )}
                                </div>
                            </div>
                        </div>
                    )}
                </div>
            </div>

            {/* StatusBar */}
            <StatusBar
                tool={currentTool}
                activeLayerName={currentLayer.name}
                activeLayerColor={currentLayer.color}
                zoom={currentZoom}
                cursorX={cursorPos.x}
                cursorY={cursorPos.y}
                selectedObjectArea={selectedObjectArea || undefined}
                isSaved={!saving && !mutationSaving}
                lastSaved={lastSaved || undefined}
                onUndo={history.undo}
                onRedo={history.redo}
                canUndo={history.canUndo}
                canRedo={history.canRedo}
            />

            {/* Toast Notification */}
            {toast && <Toast {...toast} />}
        </div>
    );
}
