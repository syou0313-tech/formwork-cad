/**
 * プロジェクト詳細ページ
 * 左サイドバー + 中央キャンバス + 右プロパティパネル
 */
'use client';

import { useState, useEffect } from 'react';
import Link from 'next/link';
import { toast } from 'sonner';
import { Canvas2D } from '@/components/Canvas2D';
import { Canvas3D } from '@/components/Canvas3D';
import Sidebar from '@/components/Sidebar';
import { PropertyPanel } from '@/components/PropertyPanel';
import { SpreadsheetPanel } from '@/components/SpreadsheetPanel';
import { MLITExportPanel } from '@/components/MLITExportPanel';
import { ErrorModal } from '@/components/ErrorModal';
import { CalculationModal } from '@/components/CalculationModal';
import { HistoryControl } from '@/components/HistoryControl';
import { useProjectStore } from '@/store/useProjectStore';
import { useAuthStore } from '@/store/useAuthStore';
import { ImportProgressCard } from '@/components/ImportProgressCard';
import { importTaskWatcher } from '@/services/importTaskWatcher';
import { ReadinessChips } from '@/features/readiness/ReadinessChips';
import { useUndoRedo } from '@/hooks/useUndoRedo';
import { useProjectLoading } from '@/hooks/useProjectLoading';
import { useCalculation } from '@/hooks/useCalculation';
import { projectsApi, membersApi, spatialCalcApi } from '@/services/api';

interface ProjectPageProps {
    params: { id: string };
}

export default function ProjectPage({ params }: ProjectPageProps) {
    const [isHydrated, setIsHydrated] = useState(false);
    useEffect(() => { setIsHydrated(true); }, []);

    // WS-C: リロード後もAI取込タスクの追跡を復帰する。
    // S10: sessionStorage が空でも（別タブ・別ブラウザ）サーバの走行中タスクから復帰
    useEffect(() => { void importTaskWatcher.resume(params.id); }, [params.id]);
    const activeImportTask = useProjectStore(s => s.activeImportTask);

    const [isCalculationModalOpen, setCalculationModalOpen] = useState(false);
    const [isExportPanelOpen, setExportPanelOpen] = useState(false);

    const {
        currentProject, currentFloorId, viewMode, isMeasurementMode, drawMode, setDrawMode,
        toggleViewMode, setMeasurementMode, setFloorMembers,
    } = useProjectStore();
    const { logout, user } = useAuthStore();

    // データ読み込み（プロジェクト + 部材）
    useProjectLoading({ projectId: params.id });
    // キーボードショートカット (Ctrl+Z/Y)
    useUndoRedo();
    // 積算ロジック（SSE + フォールバック）
    const {
        isCalculating, calculationResult, calculationProgress,
        calculationMode, handleCalculate, handleModeChange,
    } = useCalculation({ projectId: currentProject?.id });

    const onCalculateClick = async () => {
        setCalculationModalOpen(true);
        await handleCalculate();
    };

    const handleNudge = async () => {
        if (!currentProject) return;
        if (!window.confirm('通り芯から10mm以内の部材を吸着させますか？\nこの操作は元に戻せません。')) return;
        try {
            const toastId = toast.loading('補正中...');
            const res = await spatialCalcApi.applyNudge(currentProject.id);
            toast.dismiss(toastId);
            toast.success(`補正完了: ${res.snapped_count}個の部材をスナップしました`);
            if (currentFloorId) {
                const membersRes = await membersApi.list(currentFloorId);
                setFloorMembers(currentFloorId, membersRes.data.members);
            }
        } catch {
            toast.error('補正に失敗しました');
        }
    };

    const handleValidate = async () => {
        if (!currentProject) return;
        try {
            const toastId = toast.loading('整合性検証中...');
            const res = await spatialCalcApi.validate(currentProject.id);
            toast.dismiss(toastId);
            if (res.isolated_count > 0) {
                toast.warning(`検証完了: ${res.isolated_count}個の部材が支持不足です`);
            } else {
                toast.success('検証完了: 全ての部材が正常です');
            }
            if (currentFloorId) {
                const membersRes = await membersApi.list(currentFloorId);
                setFloorMembers(currentFloorId, membersRes.data.members);
            }
        } catch {
            toast.error('検証に失敗しました');
        }
    };

    return (
        <div className="h-screen flex flex-col">
            {/* WS-C: AI取込の進捗（右下浮遊・パネルを閉じても追跡が見える） */}
            {activeImportTask && <ImportProgressCard floating />}
            <header className="h-12 bg-card border-b border-border flex items-center px-4 gap-4">
                <Link href="/projects" className="hover:opacity-80 transition-opacity">
                    <h1 className="font-semibold text-lg tracking-tight">
                        <span className="text-blue-500">型枠</span>積算CAD
                    </h1>
                </Link>

                <div className="h-6 w-px bg-border mx-2" />
                <HistoryControl />

                <div className="flex-1 flex items-center gap-4">
                    <div className="text-sm text-muted-foreground flex items-center gap-2">
                        <span>{currentProject?.name || 'No Project'}</span>
                        {/* 拾いの基準（2026-08-10 P0）。この画面の数量がどちらの図面由来かを常時明示。
                            ヘッダーは 1440px で満杯（4-6 の実測）のため最小の文字数に留める */}
                        {currentProject && (
                            <span
                                title={currentProject.quantity_basis === 'shop'
                                    ? '施工図から拾う現場（職人への指示用の数量）'
                                    : '設計図（構造寸法）から拾う現場（組への見積用の数量）'}
                                className={`px-1.5 py-0.5 rounded text-[10px] font-medium border ${currentProject.quantity_basis === 'shop'
                                    ? 'bg-amber-900/60 text-amber-300 border-amber-700'
                                    : 'bg-secondary text-muted-foreground border-border'}`}
                            >
                                {currentProject.quantity_basis === 'shop' ? '施工図拾い' : '設計図拾い'}
                            </span>
                        )}
                    </div>
                    {/* WS-F: 積算準備チェック（足りない物を常時可視化） */}
                    <ReadinessChips />
                    {/* 4-6「要再計算」バッジはここ（ヘッダー）に置かない。
                        1440px でも既にチップと右側の操作ボタン群で埋まっており、
                        足すと重なって読めなくなることを視覚検証で実測した。
                        バッジは **数量が表示されている場所の隣**（型枠総面積の右・
                        components/spreadsheet/CalculationSummaryPanel）に置く。
                        古いのはその数字であり、出力ボタンもそこに並んでいる。
                        ヘッダー側は積算準備チェックの警告1件として出る */}
                </div>

                <div className="flex items-center gap-3">
                    <div className="text-xs text-muted-foreground mr-2">{user?.email}</div>

                    <button onClick={() => logout()} title="アカウントからログアウト"
                        className="px-3 py-1.5 text-xs font-medium bg-secondary border border-input text-secondary-foreground rounded hover:bg-accent transition-colors">
                        ログアウト
                    </button>

                    <div className="h-6 w-px bg-border mx-1" />

                    <button onClick={handleNudge} title="通り芯に吸着 (10mm以内の部材を自動補正)"
                        aria-label="通り芯に吸着"
                        className="px-3 py-1.5 text-xs font-medium bg-amber-600 hover:bg-amber-500 text-white rounded shadow-sm flex items-center gap-1.5 transition-all active:scale-95">
                        <span aria-hidden="true">🧲</span> 吸着
                    </button>

                    <button onClick={handleValidate} title="構造整合性チェック（支持不足部材を検出）"
                        aria-label="構造整合性を検証"
                        className="px-3 py-1.5 text-xs font-medium bg-rose-600 hover:bg-rose-500 text-white rounded shadow-sm flex items-center gap-1.5 transition-all active:scale-95">
                        <span aria-hidden="true">🛡️</span> 検証
                    </button>

                    <div className="h-6 w-px bg-border mx-1" />

                    <button onClick={onCalculateClick} disabled={!currentProject}
                        title="公共建築数量積算基準に基づく型枠積算を実行"
                        aria-label="積算を実行"
                        aria-disabled={!currentProject}
                        className={`px-4 py-1.5 text-sm font-medium rounded shadow-sm flex items-center gap-2 transition-all active:scale-95
                            ${!currentProject ? 'bg-gray-400 cursor-not-allowed opacity-50' : 'bg-green-600 hover:bg-green-500 text-white'}`}>
                        <span aria-hidden="true">📊</span> 積算実行
                    </button>

                    <div className="h-6 w-px bg-border mx-1" />

                    <button onClick={() => setExportPanelOpen(true)} title="国交省様式エクスポート（JACIC対応）"
                        aria-label="官公庁様式で出力"
                        className="px-3 py-1.5 text-xs font-medium bg-indigo-600 hover:bg-indigo-500 text-white rounded shadow-sm flex items-center gap-1.5 transition-all active:scale-95">
                        <span aria-hidden="true">🏛️</span> 官公庁出力
                    </button>

                    <div className="h-6 w-px bg-border mx-1" />

                    <button onClick={() => setMeasurementMode(!isMeasurementMode)}
                        title={isMeasurementMode ? '計測モードを終了' : '2点間の距離を計測'}
                        aria-label={isMeasurementMode ? '計測モードを終了' : '計測モードを開始'}
                        aria-pressed={isMeasurementMode}
                        className={`px-3 py-1.5 text-xs font-medium rounded border transition-colors flex items-center gap-1.5
                            ${isMeasurementMode ? 'bg-blue-600 border-blue-500 text-white' : 'bg-secondary border-input text-secondary-foreground hover:bg-accent'}`}>
                        <span aria-hidden="true">📏</span> 計測
                    </button>


                    <div className={`flex items-center gap-1 px-1.5 py-1 rounded border transition-colors
                        ${drawMode ? 'bg-blue-600/20 border-blue-500' : 'bg-secondary border-input'}`}>
                        <button onClick={() => setDrawMode(drawMode ? null : 'WAL')}
                            title={drawMode ? '作図モードを終了' : 'キャンバス上のドラッグで部材を作成'}
                            aria-label={drawMode ? '作図モードを終了' : '作図モードを開始'}
                            aria-pressed={!!drawMode}
                            className="text-xs font-medium flex items-center gap-1">
                            <span aria-hidden="true">✏️</span> 作図
                        </button>
                        {drawMode && (
                            <select
                                value={drawMode}
                                onChange={(e) => setDrawMode(e.target.value)}
                                title="作図する部材の種類"
                                className="text-xs bg-gray-800 border border-gray-600 rounded px-1 py-0.5"
                            >
                                <option value="WAL">壁</option>
                                <option value="COL">柱</option>
                                <option value="GIR">大梁</option>
                                <option value="BEM">小梁</option>
                                <option value="SLB">スラブ</option>
                                <option value="FND">基礎</option>
                            </select>
                        )}
                    </div>

                    <button onClick={toggleViewMode}
                        title={viewMode === '2d' ? '3Dビューに切り替え' : '2Dビューに切り替え'}
                        aria-label={viewMode === '2d' ? '3Dビューに切り替え' : '2Dビューに切り替え'}
                        className="px-3 py-1.5 text-xs font-medium bg-secondary border border-input text-secondary-foreground rounded hover:bg-accent transition-colors w-16 text-center">
                        {viewMode === '2d' ? '3D' : '2D'}
                    </button>

                    {/* 編集はセル/パネル単位で即時にサーバ保存される（旧「保存」ボタンは
                        onClick が無い死にボタンだったため、誤解を生まない状態表示に置換） */}
                    <div
                        className="px-3 py-1.5 text-xs text-muted-foreground flex items-center gap-1.5"
                        title="編集内容は変更のたびに自動でサーバへ保存されます"
                    >
                        <span className="w-2 h-2 rounded-full bg-green-500 inline-block" aria-hidden="true" />
                        自動保存
                    </div>
                </div>
            </header>

            <div className="flex-1 flex overflow-hidden">
                <Sidebar />

                <main className="flex-1 relative bg-background/50 flex flex-col">
                    <div className="flex-1 relative">
                        {viewMode === '2d' && <Canvas2D />}
                        {viewMode === '3d' && <Canvas3D />}

                        {isMeasurementMode && (
                            <div className="absolute top-4 left-4 bg-black/70 text-white px-3 py-1 rounded text-sm pointer-events-none">
                                計測モード: 始点と終点をクリック
                            </div>
                        )}
                        {drawMode && (
                            <div className="absolute top-4 left-4 bg-black/70 text-white px-3 py-1 rounded text-sm pointer-events-none">
                                作図モード: ドラッグした範囲に部材を作成します
                            </div>
                        )}
                    </div>

                    <div className="min-h-[160px] h-[28%] md:h-[35%] border-t border-border">
                        <SpreadsheetPanel />
                    </div>

                    {isHydrated && isExportPanelOpen && (
                        <MLITExportPanel onClose={() => setExportPanelOpen(false)} />
                    )}
                </main>

                <PropertyPanel />
            </div>

            {isHydrated && (
                <CalculationModal
                    isOpen={isCalculationModalOpen}
                    onClose={() => setCalculationModalOpen(false)}
                    result={calculationResult}
                    isLoading={isCalculating}
                    progress={calculationProgress}
                    currentMode={calculationMode}
                    onModeChange={handleModeChange}
                />
            )}

            {/* エラーモーダル（ストアの error state を監視） */}
            <ErrorModal />
        </div>
    );
}
