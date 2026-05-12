/**
 * 左サイドバー
 * 部材一覧 + 階切替
 */
'use client';

import { useRef, useEffect } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { CalculationResult } from '@/types';

import { useState } from 'react';
import toast from 'react-hot-toast';
import AnalysisModal from './AnalysisModal';
import { CalculationModal } from './CalculationModal';
import { MemberGroup } from './MemberGroup';
import { AIAnalysisPanel } from '../features/editor/components/AIAnalysisPanel';
import { MLITExportPanel } from './MLITExportPanel';
import { CalculationDetailPanel } from './CalculationDetailPanel';
import { MemberEditor } from './MemberEditor';
import { WarningList } from './WarningList';
import { AIVisionImportPanel } from './AIVisionImportPanel';
import { GridEditor } from './GridEditor';

export default function Sidebar() {
    // ハイドレーションガード: SSR/CSR不一致によるinsertBeforeエラーを防止
    const [isHydrated, setIsHydrated] = useState(false);
    useEffect(() => { setIsHydrated(true); }, []);

    // モバイル開閉状態
    const [isMobileOpen, setIsMobileOpen] = useState(false);

    const [isAnalysisModalOpen, setIsAnalysisModalOpen] = useState(false);
    const [isAIAnalysisPanelOpen, setIsAIAnalysisPanelOpen] = useState(false);
    const [isCalculationModalOpen, setIsCalculationModalOpen] = useState(false);
    const [isMLITExportPanelOpen, setIsMLITExportPanelOpen] = useState(false);
    const [isVisionImportPanelOpen, setIsVisionImportPanelOpen] = useState(false);
    const [isCalcDetailPanelOpen, setIsCalcDetailPanelOpen] = useState(false);
    const [calculationResult, setCalculationResult] = useState<CalculationResult | null>(null);
    const [isCalculating, setIsCalculating] = useState(false);
    const {
        currentProject,
        currentFloorId,
        setCurrentFloor,
        selectedMemberIds,
        selectMember,
        clearSelection,
        showAllFloors,
        toggleShowAllFloors,
    } = useProjectStore();


    // UX: Check if any member on the current floor has dirty geometry
    const currentFloor = currentProject?.floors.find(f => f.id === currentFloorId);
    const hasDirtyMembers = currentFloor?.members.some(m => m.isDirty) ?? false;

    // Calculation progress state
    const [calculationProgress, setCalculationProgress] = useState(0);
    const [calculationMessage, setCalculationMessage] = useState('');

    const progressBarRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        if (progressBarRef.current) {
            progressBarRef.current.style.width = `${calculationProgress}%`;
        }
    }, [calculationProgress]);

    // Phase 9: 承認状態
    const [isApproving, setIsApproving] = useState(false);
    const isApproved = currentProject?.settings?.status === 'approved';

    const handleApprove = async () => {
        if (!currentProject) return;
        setIsApproving(true);

        try {
            const { projectsApi } = await import('@/services/api');
            await projectsApi.approve(currentProject.id, { safety_factor: 1.0, comment: '最終確認完了' });
            toast.success('プロジェクトを承認しました');
            await useProjectStore.getState().fetchProject(currentProject.id);
        } catch {
            toast.error('承認に失敗しました');
        } finally {
            setIsApproving(false);
        }
    };

    const handleCalculate = async () => {
        if (!currentProject) return;
        setIsCalculating(true);
        setCalculationProgress(0);
        setCalculationMessage('計算ジョブを初期化中...');

        // Use a promise toast for better UX
        const promise = (async () => {
            const { spatialCalcApi, calculationApi, API_URL } = await import('@/services/api');

            // Step 1: Start background job (returns immediately with task_id, though we poll by project_id)
            await spatialCalcApi.startCalculation(currentProject.id);

            // Step 2: Subscribe to SSE Stream
            // Note: EventSource doesn't go through Next.js proxy, so we need direct backend URL
            // When API_URL is empty (Next.js proxy mode), use localhost:8000 for direct SSE connection
            const sseBaseUrl = API_URL || 'http://localhost:8000';
            const streamUrl = `${sseBaseUrl}/api/projects/${currentProject.id}/calculation/stream`;

            return new Promise<void>((resolve, reject) => {
                const eventSource = new EventSource(streamUrl, { withCredentials: true });

                eventSource.onopen = () => {};

                eventSource.addEventListener('progress', (event) => {
                    try {
                        const data = JSON.parse((event as MessageEvent).data);
                        setCalculationProgress(data.percent);
                        setCalculationMessage(data.message || '処理中...');
                    } catch { }
                });

                eventSource.addEventListener('complete', async () => {
                    try {
                        eventSource.close();

                        // Step 3: Fetch updated report & Refresh UI
                        const report = await calculationApi.get(currentProject.id);
                        setCalculationResult(report.data);
                        await useProjectStore.getState().fetchProject(currentProject.id);

                        setCalculationMessage('完了');
                        setCalculationProgress(100);

                        // Step 5: Open modal (delay slightly for UX)
                        setTimeout(() => setIsCalculationModalOpen(true), 500);

                        resolve();
                    } catch (e) {
                        reject(e);
                    }
                });

                eventSource.addEventListener('error', (event) => {
                    const errorData = (event as MessageEvent).data;
                    let errorMsg = '通信エラーが発生しました';
                    if (errorData) {
                        try {
                            const parsed = JSON.parse(errorData);
                            errorMsg = parsed.message || errorMsg;
                        } catch { }
                    }

                    eventSource.close();
                    reject(new Error(errorMsg));
                });
            });
        })();

        toast.promise(promise, {
            loading: '厳密積算を開始しました...',
            success: '積算が完了しました',
            error: (err) => `エラーが発生しました: ${err.message}`,
        });

        try {
            await promise;
        } catch {
        } finally {
            setIsCalculating(false);
            setCalculationProgress(0);
            setCalculationMessage('');
        }
    };

    if (!currentProject) {
        return (
            <aside role="complementary" aria-label="サイドバー" className="sidebar w-64 border-r flex flex-col shrink-0">
                <div className="p-4 text-gray-400">
                    プロジェクトを選択してください
                </div>
            </aside>
        );
    }

    return (
        <>
            {/* モバイル用ハンバーガーボタン（md以上では非表示） */}
            <button
                onClick={() => setIsMobileOpen(prev => !prev)}
                aria-label={isMobileOpen ? 'サイドバーを閉じる' : 'サイドバーを開く'}
                aria-expanded={isMobileOpen}
                aria-controls="main-sidebar"
                className="md:hidden fixed top-14 left-2 z-40 p-2 bg-gray-800 border border-gray-700 rounded shadow-lg text-white"
            >
                {isMobileOpen ? (
                    <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>
                ) : (
                    <svg xmlns="http://www.w3.org/2000/svg" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"><line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/></svg>
                )}
            </button>

            {/* モバイル時オーバーレイ */}
            {isMobileOpen && (
                <div
                    className="md:hidden fixed inset-0 z-30 bg-black/50"
                    onClick={() => setIsMobileOpen(false)}
                    aria-hidden="true"
                />
            )}

        <aside
            id="main-sidebar"
            role="complementary"
            aria-label="プロジェクトナビゲーション"
            className={`sidebar border-r flex flex-col h-full shrink-0
                w-64
                md:relative md:translate-x-0 md:flex
                fixed top-0 left-0 z-40 transition-transform duration-300
                ${isMobileOpen ? 'translate-x-0' : '-translate-x-full md:translate-x-0'}
            `}
        >
            {/* プロジェクト名 */}
            <div className="p-4 border-b border-border">
                <h2 className="font-semibold truncate">{currentProject.name}</h2>
            </div>

            {/* 階切替 */}
            <nav aria-label="階切替" className="p-2 border-b border-border">
                <div className="text-xs text-gray-400 mb-2">階</div>
                <div className="flex flex-wrap gap-1">
                    {currentProject.floors.map((floor) => (
                        <button
                            key={floor.id}
                            onClick={() => setCurrentFloor(floor.id)}
                            aria-label={`${floor.name}に切替`}
                            aria-current={floor.id === currentFloorId ? 'page' : undefined}
                            className={`px-3 py-1 text-sm rounded ${floor.id === currentFloorId
                                ? 'bg-primary text-white'
                                : 'bg-secondary hover:bg-border'
                                }`}
                        >
                            {floor.name}
                        </button>
                    ))}
                </div>
                <div className="mt-2 pt-2 border-t border-gray-700/50">
                    <button
                        onClick={toggleShowAllFloors}
                        aria-pressed={showAllFloors}
                        aria-label="全階層表示を切替"
                        className={`w-full px-3 py-1.5 text-xs font-medium rounded flex items-center justify-center gap-2 transition-colors ${showAllFloors
                            ? 'bg-cyan-600 text-white shadow-lg shadow-cyan-900/20'
                            : 'bg-secondary hover:bg-gray-700 text-gray-400'
                            }`}
                    >
                        <span>🏢</span> 全階層表示 (Global View)
                    </button>
                </div>
            </nav>

            {/* Phase 9: 警告リスト */}
            <div className="border-b border-zinc-700">
                <WarningList />
            </div>

            {/* 数値編集エディタ (Single Selection Only) */}
            {selectedMemberIds.length === 1 && (
                <MemberEditor memberId={selectedMemberIds[0]} />
            )}

            {/* Revive Panel (Garbage Recovery) */}
            {selectedMemberIds.length > 0 && currentFloor?.members.some(m => selectedMemberIds.includes(m.id) && m.integrity_status === 'IGNORED') && (
                <div className="p-2 bg-amber-900/30 border-b border-amber-800 animate-slide-in">
                    <div className="text-xs text-amber-200 mb-2 font-bold flex items-center gap-2">
                        <span>♻️</span> ゴミ箱から救出 (Revive)
                    </div>
                    <div className="grid grid-cols-1 gap-2">
                        <button
                            onClick={async () => {
                                const { membersApi } = await import('@/services/api');
                                const { updateMember, clearSelection } = useProjectStore.getState();

                                for (const id of selectedMemberIds) {
                                    const member = currentFloor?.members.find(m => m.id === id);
                                    if (!member || member.integrity_status !== 'IGNORED') continue;

                                    const newName = (member.name === 'Unknown' || !member.name) ? '(NO NAME)' : member.name;

                                    try {
                                        await membersApi.update(id, {
                                            integrity_status: 'VALID',
                                            type: 'COL',
                                            name: newName
                                        });
                                        updateMember(id, { integrity_status: 'VALID', type: 'COL', name: newName });
                                        toast.success(`復活しました: ${newName}`);
                                    } catch {
                                        toast.error('復活に失敗しました');
                                    }
                                }
                                clearSelection();
                            }}
                            className="w-full py-1.5 bg-amber-600 hover:bg-amber-500 text-white rounded text-xs font-bold shadow-sm"
                        >
                            柱として復活 (Revive as Column)
                        </button>
                        <button
                            onClick={async () => {
                                const { membersApi } = await import('@/services/api');
                                const { updateMember, clearSelection } = useProjectStore.getState();

                                for (const id of selectedMemberIds) {
                                    const member = currentFloor?.members.find(m => m.id === id);
                                    if (!member || member.integrity_status !== 'IGNORED') continue;

                                    const newName = (member.name === 'Unknown' || !member.name) ? '(NO NAME)' : member.name;

                                    try {
                                        await membersApi.update(id, {
                                            integrity_status: 'VALID',
                                            type: 'WAL',
                                            name: newName
                                        });
                                        updateMember(id, { integrity_status: 'VALID', type: 'WAL', name: newName });
                                        toast.success(`復活しました: ${newName}`);
                                    } catch {
                                        toast.error('復活に失敗しました');
                                    }
                                }
                                clearSelection();
                            }}
                            className="w-full py-1.5 bg-zinc-600 hover:bg-zinc-500 text-white rounded text-xs shadow-sm"
                        >
                            壁として復活 (Revive as Wall)
                        </button>
                    </div>
                </div>
            )}

            {/* Ghost Creation (Missing Member Recovery) */}
            <div className="p-2 border-b border-gray-700">
                <button
                    onClick={() => {
                        useProjectStore.getState().setCalculationMode('standard');
                    }}
                    className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded text-xs font-bold transition-colors shadow-lg"
                >
                    <span>👻</span> 柱を追加 (Ghost Creation)
                </button>
            </div>

            {/* 通り芯エディタ */}
            {currentFloorId && <GridEditor />}

            {/* 部材一覧 */}
            <div className="flex-1 overflow-y-auto p-2">
                <div className="text-xs text-gray-400 mb-2">
                    部材 ({currentFloor?.members.length || 0})
                </div>
                <div className="space-y-1">
                    {Object.entries(
                        currentFloor?.members.reduce((acc, member) => {
                            const type = member.type;
                            if (!acc[type]) acc[type] = [];
                            acc[type].push(member);
                            return acc;
                        }, {} as Record<string, typeof currentFloor.members>) || {}
                    ).sort(([typeA], [typeB]) => {
                        const order = ['COL', 'GIR', 'BEM', 'WAL', 'SLB', 'STR', 'FND', 'FGB', 'RWL', 'PAR', 'PIT', 'OTH'];
                        return order.indexOf(typeA) - order.indexOf(typeB);
                    }).map(([type, members]) => (
                        <MemberGroup
                            key={type}
                            type={type}
                            members={members}
                            selectedMemberIds={selectedMemberIds}
                            onSelect={(id) => {
                                clearSelection();
                                selectMember(id);
                            }}
                        />
                    ))}
                </div>
            </div>

            {/* ショートカットヘルプ */}
            <div className="p-2 border-t border-border text-xs text-gray-500">
                <div>1-9: 階切替</div>
                <div>Space: 2D/3D</div>
                <div>M: 計測</div>
            </div>

            {/* Calculation Progress Display - Professional UI */}
            <div className="p-2 border-t border-border flex flex-col gap-2">
                {isCalculating && (
                    <div className="bg-secondary/50 rounded-md p-3 border border-border animate-fade-in">
                        <div className="flex items-center justify-between text-xs text-gray-300 mb-2">
                            <span className="font-medium animate-pulse">{calculationMessage}</span>
                            <span className="font-mono">{calculationProgress}%</span>
                        </div>
                        <div className="w-full bg-gray-700 rounded-full h-1.5 overflow-hidden">
                            <div
                                ref={progressBarRef}
                                className="bg-primary h-full rounded-full transition-all duration-300 ease-out"
                            />
                        </div>
                    </div>
                )}

                <button
                    onClick={handleCalculate}
                    disabled={isCalculating}
                    aria-label={isCalculating ? '積算を実行中' : hasDirtyMembers ? '厳密積算を再実行' : '厳密積算を実行'}
                    aria-busy={isCalculating}
                    className={`
                        w-full py-3 text-white rounded-md text-sm font-bold flex items-center justify-center gap-2
                        transition-all duration-200 shadow-lg hover:shadow-xl hover:-translate-y-0.5
                        disabled:opacity-50 disabled:cursor-not-allowed disabled:transform-none disabled:shadow-none
                        ${hasDirtyMembers
                            ? 'bg-amber-600 hover:bg-amber-700 shadow-amber-900/20'
                            : 'bg-emerald-600 hover:bg-emerald-700 shadow-emerald-900/20'
                        }
                    `}
                >
                    {isCalculating ? (
                        <span className="animate-spin h-4 w-4 border-2 border-white border-t-transparent rounded-full"></span>
                    ) : (
                        <span className="text-lg">📐</span>
                    )}
                    <span>
                        {isCalculating ? '積算を実行中...' : hasDirtyMembers ? '厳密積算を実行 (再計算)' : '厳密積算を実行'}
                    </span>
                </button>

                {/* 機能ボタングリッド */}
                <div className="grid grid-cols-2 gap-2 mt-2">
                    <button
                        onClick={() => setIsAIAnalysisPanelOpen(true)}
                        aria-label="AI窓口を開く"
                        className="py-2 px-3 bg-indigo-600 hover:bg-indigo-500 text-white rounded text-xs flex items-center justify-center gap-1.5 transition-colors shadow-lg shadow-indigo-900/20"
                    >
                        <span>🤖</span> AI窓口
                    </button>
                    <button
                        onClick={() => setIsCalcDetailPanelOpen(true)}
                        aria-label="計算詳細を開く"
                        className="py-2 px-3 bg-purple-600 hover:bg-purple-500 text-white rounded text-xs flex items-center justify-center gap-1.5 transition-colors shadow-lg shadow-purple-900/20"
                    >
                        <span>📊</span> 計算詳細
                    </button>
                    <button
                        onClick={() => setIsVisionImportPanelOpen(true)}
                        aria-label="AI Vision Importを開く"
                        className="col-span-2 py-2 px-3 bg-emerald-600 hover:bg-emerald-500 text-white rounded text-xs flex items-center justify-center gap-1.5 transition-colors shadow-lg shadow-emerald-900/20 font-bold"
                    >
                        <span>👁️</span> AI Vision Import (New)
                    </button>
                </div>
                <div className="grid grid-cols-2 gap-2">
                    <button
                        onClick={() => setIsMLITExportPanelOpen(true)}
                        aria-label="官公庁帳票パネルを開く"
                        className="py-2 px-3 bg-amber-600 hover:bg-amber-500 text-white rounded text-xs flex items-center justify-center gap-1.5 transition-colors shadow-lg shadow-amber-900/20"
                    >
                        <span>🏛️</span> 官公庁帳票
                    </button>
                    <button
                        onClick={handleApprove}
                        disabled={isApproved || isApproving}
                        aria-label={isApproved ? '承認済み' : 'プロジェクトを承認して確定する'}
                        className={`py-2 px-3 text-white rounded text-xs flex items-center justify-center gap-1.5 transition-colors shadow-lg ${isApproved
                            ? 'bg-gray-600 cursor-not-allowed'
                            : 'bg-green-600 hover:bg-green-500 shadow-green-900/20'
                            }`}
                    >
                        {isApproving ? (
                            <span className="animate-spin h-3 w-3 border-2 border-white border-t-transparent rounded-full"></span>
                        ) : (
                            <span>{isApproved ? '✅' : '📋'}</span>
                        )}
                        {isApproved ? '承認済み' : '承認して確定'}
                    </button>
                </div>
            </div>

            {/* モーダル群: ハイドレーション後のみ描画 */}
            {isHydrated && (
                <>
                    <AnalysisModal
                        isOpen={isAnalysisModalOpen}
                        onClose={() => setIsAnalysisModalOpen(false)}
                        projectId={currentProject!.id}
                    />

                    {isAIAnalysisPanelOpen && (
                        <AIAnalysisPanel
                            onClose={() => setIsAIAnalysisPanelOpen(false)}
                        />
                    )}

                    {isMLITExportPanelOpen && (
                        <MLITExportPanel
                            onClose={() => setIsMLITExportPanelOpen(false)}
                        />
                    )}

                    {isCalcDetailPanelOpen && (
                        <CalculationDetailPanel
                            onClose={() => setIsCalcDetailPanelOpen(false)}
                        />
                    )}

                    {isVisionImportPanelOpen && (
                        <AIVisionImportPanel
                            onClose={() => setIsVisionImportPanelOpen(false)}
                        />
                    )}

                    <CalculationModal
                        isOpen={isCalculationModalOpen}
                        onClose={() => setIsCalculationModalOpen(false)}
                        result={calculationResult}
                        isLoading={isCalculating}
                        progress={isCalculating ? {
                            current: Math.round((calculationProgress / 100) * (currentFloor?.members.length || 0)),
                            total: currentFloor?.members.length || 0,
                            percent: calculationProgress,
                            memberName: calculationMessage,
                        } : null}
                    />
                </>
            )}
        </aside>
        </>
    );
}
