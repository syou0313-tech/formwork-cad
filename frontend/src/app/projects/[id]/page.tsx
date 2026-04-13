/**
 * プロジェクト詳細ページ
 * 左サイドバー + 中央キャンバス + 右プロパティパネル
 */
'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { Canvas2D } from '@/components/Canvas2D';
import { Canvas3D } from '@/components/Canvas3D';
import Sidebar from '@/components/Sidebar';
import { PropertyPanel } from '@/components/PropertyPanel';
import { SpreadsheetPanel } from '@/components/SpreadsheetPanel';
import { MLITExportPanel } from '@/components/MLITExportPanel';
import { useProjectStore, Project } from '@/store/useProjectStore';
import { useAuthStore } from '@/store/useAuthStore';
import { useUndoRedo } from '@/hooks/useUndoRedo';
import { projectsApi, membersApi, spatialCalcApi } from '@/services/api';
import { CalculationService, CalculationMode } from '@/services/CalculationService';
import { CalculationModal } from '@/components/CalculationModal';
import { HistoryControl } from '@/components/HistoryControl';
import { CalculationResult } from '@/types';
import { toast } from 'sonner';

interface ProjectPageProps {
    params: {
        id: string;
    };
}

export default function ProjectPage({ params }: ProjectPageProps) {
    // ハイドレーションガード
    const [isHydrated, setIsHydrated] = useState(false);
    useEffect(() => { setIsHydrated(true); }, []);

    const {
        setProject,
        setCurrentFloor,
        currentFloorId,
        viewMode,
        toggleViewMode,
        currentProject,
        isMeasurementMode,
        setMeasurementMode,
        setFloorMembers
    } = useProjectStore();

    // 積算モーダルの状態
    const [isCalculationModalOpen, setCalculationModalOpen] = useState(false);
    const [calculationResult, setCalculationResult] = useState<CalculationResult | null>(null);
    const [isCalculating, setIsCalculating] = useState(false);
    const [calculationMode, setCalculationMode] = useState<CalculationMode>('standard');
    const [isExportPanelOpen, setExportPanelOpen] = useState(false);

    const { logout, user } = useAuthStore();

    // Undo/Redo キーボードショートカット (Ctrl+Z, Ctrl+Y)
    useUndoRedo();

    // Nudge Handler
    const handleNudge = async () => {
        if (!currentProject) return;
        const confirm = window.confirm("通り芯から10mm以内の部材を吸着させますか？\nこの操作は元に戻せません。");
        if (!confirm) return;

        try {
            const toastId = toast.loading("補正中...");
            const res = await spatialCalcApi.applyNudge(currentProject.id);
            toast.dismiss(toastId);
            toast.success(`補正完了: ${res.snapped_count}個の部材をスナップしました`);

            // Reload members for current floor to reflect changes
            if (currentFloorId) {
                const membersRes = await membersApi.list(currentFloorId);
                setFloorMembers(currentFloorId, membersRes.data.members);
            }
        } catch (e) {
            console.error("Nudge failed", e);
            toast.error("補正に失敗しました");
        }
    };

    // 1. プロジェクト基本データをロード
    useEffect(() => {
        const loadProject = async () => {
            try {
                // params.id が 'demo' の場合はデモモードとして扱う... というのもありだが、
                // 今回はルーティングを正したため、基本はUUIDが来るはず。
                console.log("Loading project:", params.id);
                const detailRes = await projectsApi.get(params.id);
                const projectData = detailRes.data;

                // APIから部材データも返ってくるようになったため、そのままセットする
                // Note: もしAPIがmembersを返さない場合でも、Project型定義上は許容されるか要確認だが
                // Backendを修正したので members: [...] が入っているはず。
                setProject(projectData as unknown as Project);

                // 初期階層の設定
                if (projectData.floors.length > 0) {
                    // すでにcurrentFloorIdが設定されていれば維持、なければ1階へ

                    // Note: setCurrentFloor呼出時に loadMembers がトリガーされるが、
                    // すでにデータがあるなら loadMembers の中で再フェッチする必要はないかもしれない。
                    // しかし、念のため整合性維持で走っても問題はない。
                    setCurrentFloor(projectData.floors[0].id);
                }
            } catch (e) {
                console.error("Failed to load project from API", e);
                // エラー表示が必要だが、とりあえずコンソールへ
                // 404の場合はプロジェクト一覧へ戻すなどの処理が理想
            }
        };

        if (params.id) {
            loadProject();
        }
    }, [params.id, setProject, setCurrentFloor]); // eslint-disable-next-line react-hooks/exhaustive-deps

    // 2. 階層が変更されたら、その階の部材をロード
    useEffect(() => {
        const loadMembers = async () => {
            if (!currentFloorId || !currentProject) return;

            try {
                console.log("Fetching members for floor:", currentFloorId);
                const res = await membersApi.list(currentFloorId);
                const members = res.data.members;

                // Storeを更新
                setFloorMembers(currentFloorId, members);
            } catch (e) {
                console.error("Failed to load members", e);
            }
        };

        loadMembers();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [currentFloorId, currentProject?.id, setFloorMembers]); // currentProject.idを含めることでプロジェクト切り替え時もトリガー

    // 積算進捗の状態（SSE用）
    const [calculationProgress, setCalculationProgress] = useState<{
        current: number;
        total: number;
        percent: number;
        memberName?: string;
        memberType?: string;
        elapsedSeconds?: number;
        remainingSeconds?: number | null;
    } | null>(null);

    // 3. 計算実行ハンドラ（SSEベース）
    const handleCalculate = async () => {
        console.log("handleCalculate invoked. currentProject:", currentProject);
        if (!currentProject) {
            console.warn("currentProject is null, aborting calculation.");
            return;
        }

        setCalculationModalOpen(true);
        setIsCalculating(true);
        setCalculationResult(null);
        setCalculationProgress(null);

        try {
            // Step 1: まず計算タスクを開始する（POST /recalc）
            console.log("Starting calculation task via POST /recalc...");
            const startRes = await fetch(`/api/projects/${currentProject.id}/calculation/recalc`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include'
            });

            if (!startRes.ok) {
                const errData = await startRes.json();
                throw new Error(errData.detail || 'Failed to start calculation');
            }

            const startData = await startRes.json();
            console.log("Calculation task started:", startData);

            // Step 2: SSEエンドポイントに接続してタスクの進捗を監視
            const eventSource = new EventSource(
                `/api/projects/${currentProject.id}/calculation/stream`,
                { withCredentials: true }
            );

            eventSource.addEventListener('start', (event) => {
                const data = JSON.parse((event as MessageEvent).data);
                console.log('SSE Start:', data);
                setCalculationProgress({
                    current: 0,
                    total: data.total_members,
                    percent: 0,
                });
            });

            eventSource.addEventListener('progress', (event) => {
                const data = JSON.parse((event as MessageEvent).data);
                console.log('SSE Progress:', data);
                setCalculationProgress({
                    current: data.current,
                    total: data.total,
                    percent: data.percent,
                    memberName: data.member_name,
                    memberType: data.member_type,
                    elapsedSeconds: data.elapsed_seconds,
                    remainingSeconds: data.remaining_seconds,
                });
            });

            eventSource.addEventListener('complete', (event) => {
                const data = JSON.parse((event as MessageEvent).data);
                console.log('SSE Complete:', data);
                setCalculationResult(data.result);
                setCalculationProgress(null);
                setIsCalculating(false);
                toast.success("積算が完了しました。");
                eventSource.close();
            });

            eventSource.addEventListener('error', () => {
                console.error('SSE Error');
                // SSEエラー時はフォールバック（従来のポーリング）
                eventSource.close();
                toast.error("SSE接続エラー。従来方式で再試行中...");
                fallbackCalculation();
            });
        } catch (e) {
            console.error('Failed to start calculation:', e);
            setIsCalculating(false);
            toast.error('計算を開始できませんでした');
        }
    };

    // SSEエラー時のフォールバック（従来のポーリング）
    const fallbackCalculation = async () => {
        if (!currentProject) return;

        try {
            // 計算リクエストを送信
            const startRes = await fetch(`/api/projects/${currentProject.id}/calculation/recalc`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include'
            });
            const startData = await startRes.json();
            const taskId = startData.task_id;

            if (!taskId) {
                throw new Error('タスクIDが取得できませんでした');
            }

            // ポーリングで状態を監視
            let completed = false;
            while (!completed) {
                await new Promise(resolve => setTimeout(resolve, 2000)); // 2秒待機

                const statusRes = await fetch(`/api/spatial-calc/tasks/${taskId}`, {
                    credentials: 'include'
                });
                const statusData = await statusRes.json();

                if (statusData.status === 'COMPLETED') {
                    completed = true;
                    setCalculationResult(statusData.result);
                    setCalculationProgress(null);
                    setIsCalculating(false);
                    toast.success("積算が完了しました。");
                } else if (statusData.status === 'FAILED') {
                    completed = true;
                    setIsCalculating(false);
                    toast.error(`計算失敗: ${statusData.error}`);
                } else {
                    // 進行中
                    const progress = statusData.result?.progress || 0;
                    setCalculationProgress({
                        current: progress,
                        total: 100,
                        percent: progress
                    });
                }
            }
        } catch (e) {
            console.error('Fallback calculation error:', e);
            setIsCalculating(false);
            toast.error('計算に失敗しました');
        }
    };

    return (
        <div className="h-screen flex flex-col">
            {/* ツールバー */}
            <header className="h-12 bg-card border-b border-border flex items-center px-4 gap-4">
                {/* ... (Previous header content) */}
                <Link href="/projects" className="hover:opacity-80 transition-opacity">
                    <h1 className="font-semibold text-lg tracking-tight">
                        <span className="text-blue-500">Antigravity</span> CAD
                    </h1>
                </Link>

                <div className="h-6 w-px bg-border mx-2" />

                {/* 履歴操作 */}
                <HistoryControl />

                <div className="flex-1 flex items-center gap-4">

                    <div className="text-sm text-muted-foreground">
                        {currentProject?.name || 'No Project'}
                    </div>
                </div>

                <div className="flex items-center gap-3">
                    <div className="text-xs text-muted-foreground mr-2">
                        {user?.email}
                    </div>
                    <button
                        onClick={() => logout()}
                        className="px-3 py-1.5 text-xs font-medium bg-secondary border border-input text-secondary-foreground rounded hover:bg-accent transition-colors"
                    >
                        ログアウト
                    </button>

                    <div className="h-6 w-px bg-border mx-1" />

                    <button
                        onClick={handleNudge}
                        className="px-3 py-1.5 text-xs font-medium bg-amber-600 hover:bg-amber-500 text-white rounded shadow-sm flex items-center gap-1.5 transition-all active:scale-95"
                        title="通り芯に吸着 (10mm以内)"
                    >
                        <span>🧲</span> 吸着
                    </button>

                    <button
                        onClick={async () => {
                            if (!currentProject) return;
                            try {
                                const toastId = toast.loading("整合性検証中...");
                                const res = await spatialCalcApi.validate(currentProject.id);
                                toast.dismiss(toastId);
                                const isolated = res.isolated_count;

                                if (isolated > 0) {
                                    toast.warning(`検証完了: ${isolated}個の部材が支持不足です`);
                                } else {
                                    toast.success(`検証完了: 全ての部材が正常です`);
                                }

                                if (currentFloorId) {
                                    const membersRes = await membersApi.list(currentFloorId);
                                    setFloorMembers(currentFloorId, membersRes.data.members);
                                }
                            } catch (e) {
                                console.error("Validation failed", e);
                                toast.error("検証に失敗しました");
                            }
                        }}
                        className="px-3 py-1.5 text-xs font-medium bg-rose-600 hover:bg-rose-500 text-white rounded shadow-sm flex items-center gap-1.5 transition-all active:scale-95"
                        title="構造整合性チェック (支持不足の検出)"
                    >
                        <span>🛡️</span> 検証
                    </button>

                    <div className="h-6 w-px bg-border mx-1" />

                    <button
                        onClick={handleCalculate}
                        disabled={!currentProject}
                        className={`px-4 py-1.5 text-sm font-medium rounded shadow-sm flex items-center gap-2 transition-all active:scale-95 
                            ${!currentProject ? 'bg-gray-400 cursor-not-allowed opacity-50' : 'bg-green-600 hover:bg-green-500 text-white'}`}
                    >
                        <span>📊</span> 積算実行
                    </button>

                    <div className="h-6 w-px bg-border mx-1" />

                    <button
                        onClick={() => setExportPanelOpen(true)}
                        className="px-3 py-1.5 text-xs font-medium bg-indigo-600 hover:bg-indigo-500 text-white rounded shadow-sm flex items-center gap-1.5 transition-all active:scale-95"
                        title="国交省様式エクスポート"
                    >
                        <span>🏛️</span> 官公庁出力
                    </button>

                    <div className="h-6 w-px bg-border mx-1" />

                    <button
                        onClick={() => setMeasurementMode(!isMeasurementMode)}
                        className={`px-3 py-1.5 text-xs font-medium rounded border transition-colors flex items-center gap-1.5 ${isMeasurementMode
                            ? 'bg-blue-600 border-blue-500 text-white'
                            : 'bg-secondary border-input text-secondary-foreground hover:bg-accent'
                            }`}
                    >
                        <span>📏</span> 計測
                    </button>

                    <button
                        onClick={toggleViewMode}
                        className="px-3 py-1.5 text-xs font-medium bg-secondary border border-input text-secondary-foreground rounded hover:bg-accent transition-colors w-16 text-center"
                    >
                        {viewMode === '2d' ? '3D' : '2D'}
                    </button>

                    <button className="px-4 py-1.5 text-sm font-medium bg-primary text-primary-foreground hover:bg-primary/90 rounded shadow-sm">
                        保存
                    </button>
                </div>
            </header>


            {/* メインコンテンツ */}
            <div className="flex-1 flex overflow-hidden">
                <Sidebar />

                <main className="flex-1 relative bg-background/50 flex flex-col">
                    <div className="flex-1 relative">
                        {viewMode === '2d' && <Canvas2D />}
                        {viewMode === '3d' && <Canvas3D />}

                        {/* Measurement Info Overlay (if needed) */}
                        {isMeasurementMode && (
                            <div className="absolute top-4 left-4 bg-black/70 text-white px-3 py-1 rounded text-sm pointer-events-none">
                                計測モード: 始点と終点をクリック
                            </div>
                        )}
                    </div>

                    {/* Data Grid Panel (30% height) */}
                    <div className="h-[35%] border-t border-border">
                        <SpreadsheetPanel />
                    </div>

                    {/* Export Panel Overlay */}
                    {isHydrated && isExportPanelOpen && (
                        <MLITExportPanel onClose={() => setExportPanelOpen(false)} />
                    )}
                </main>

                <PropertyPanel />
            </div>

            {/* 積算結果モーダル（ハイドレーション後のみ） */}
            {isHydrated && (
                <CalculationModal
                    isOpen={isCalculationModalOpen}
                    onClose={() => setCalculationModalOpen(false)}
                    result={calculationResult}
                    isLoading={isCalculating}
                    progress={calculationProgress}
                    currentMode={calculationMode}
                    onModeChange={async (newMode) => {
                        setCalculationMode(newMode);
                        if (currentProject && !isCalculating) {
                            setIsCalculating(true);
                            try {
                                const result = await CalculationService.getCalculation(currentProject.id, newMode);
                                setCalculationResult(result);
                            } finally {
                                setIsCalculating(false);
                            }
                        }
                    }}
                />
            )}
        </div>
    );
}
