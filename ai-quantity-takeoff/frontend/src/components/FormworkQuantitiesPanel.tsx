import React, { useEffect, useState, useCallback } from 'react';
import { useFormworkCalculation, Element3D } from '@/hooks/useFormworkCalculation';
import { spatialApi, CalculationResponse, QuantitySummary } from '../api/spatial';

interface FormworkQuantitiesPanelProps {
    projectId: string;
    className?: string;
    /** クライアント計算用の部材データ */
    elements?: Element3D[];
    /** 計算モード */
    mode?: 'server' | 'client';
}

export default function FormworkQuantitiesPanel({
    projectId,
    className,
    elements = [],
    mode = 'server'
}: FormworkQuantitiesPanelProps) {
    const [data, setData] = useState<CalculationResponse | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [calculationMode, setCalculationMode] = useState<'server' | 'client'>(mode);

    // クライアントサイド計算フック
    const manifoldCalc = useFormworkCalculation();

    // サーバーサイド計算
    const fetchFromServer = useCallback(async () => {
        setLoading(true);
        setError(null);
        try {
            // 新しいAPIクライアントを使用
            const result = await spatialApi.calculateQuantities(projectId);
            console.log("Calculation Result:", result);
            setData(result);
        } catch (err: unknown) {
            const message = err instanceof Error ? err.message : 'Unknown error';
            console.error('Calculation error:', message);
            setError(message);
        } finally {
            setLoading(false);
        }
    }, [projectId]);

    // Finish Type Logic
    const [finishType, setFinishType] = useState<'standard' | 'exposed' | 'coated'>('standard');

    // Load initial settings
    useEffect(() => {
        if (!projectId) return;
        import('@/api/projects').then(({ getProject }) => {
            getProject(projectId).then(p => {
                if (p.settings?.formwork?.finish_type) {
                    setFinishType(p.settings.formwork.finish_type);
                }
            });
        });
    }, [projectId]);

    const handleFinishChange = async (type: 'standard' | 'exposed' | 'coated') => {
        setFinishType(type);
        try {
            const { updateProject } = await import('@/api/projects');
            await updateProject(projectId, {
                settings: {
                    formwork: {
                        finish_type: type,
                        reuse_count: type === 'exposed' ? 1 : (type === 'coated' ? 10 : 3)
                    }
                }
            });
            // Update Parent if callback provided? 
            // Trigger recalculation (although Backend calculateQuantities doesn't use it yet, 
            // but we ensure DB Persistence for 3D view)

            // Reload page or trigger valid callback to reload 3D view settings?
            // "window.location.reload()" is too harsh.
            // Ideally we pass a callback `onSettingsChange` to this panel.
            window.dispatchEvent(new Event('project-settings-updated')); // Quick hack for decoupled components or use prop

        } catch (e) {
            console.error("Failed to update settings", e);
        }
    };

    // クライアントサイド計算（Manifold-3d）
    const calculateClient = useCallback(async () => {
        if (elements.length === 0) {
            setError('部材データがありません');
            return;
        }

        try {
            const result = await manifoldCalc.calculate(elements);

            // サーバーレスポンス形式に変換
            const converted: CalculationResponse = {
                project_id: projectId,
                message: "Client Calculation",
                total_formwork_area_sqm: result.totalArea,
                columns: {
                    total_count: result.columns.count,
                    total_formwork_sqm: result.columns.totalArea,
                    total_volume_m3: 0, // クライアント計算では省略
                },
                beams: {
                    total_count: result.beams.count,
                    total_formwork_sqm: result.beams.totalArea,
                    total_volume_m3: 0,
                },
                walls: {
                    total_count: result.walls.count,
                    total_formwork_sqm: result.walls.totalArea,
                    total_volume_m3: 0,
                    total_deduction_sqm: result.walls.details.reduce((sum, w) => sum + w.deductionArea, 0),
                },
                slabs: {
                    total_count: result.slabs.count,
                    total_formwork_sqm: result.slabs.totalArea,
                    total_volume_m3: 0,
                },
            };
            setData(converted);
            setError(null);
        } catch (err: unknown) {
            const message = err instanceof Error ? err.message : 'Unknown error';
            setError(message);
        }
    }, [elements, manifoldCalc, projectId]);

    // 計算実行
    const fetchData = useCallback(async () => {
        if (calculationMode === 'server') {
            await fetchFromServer();
        } else {
            await calculateClient();
        }
    }, [calculationMode, calculateClient, fetchFromServer]);

    // 初回ロード時のみ計算を実行（projectIdが変更されたとき）
    // eslint-disable-next-line react-hooks/exhaustive-deps
    useEffect(() => {
        if (projectId) {
            fetchFromServer();  // 初回は常にサーバーから取得
        }
    }, [projectId, fetchFromServer]);  // projectIdのみに依存（無限ループ防止） -> fetchFromServer is stable via useCallback

    // クライアントモードで部材が変更されたら自動再計算
    useEffect(() => {
        if (calculationMode === 'client' && elements.length > 0) {
            calculateClient();
        }
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [calculationMode, elements.length]);

    const isLoading = loading || manifoldCalc.isCalculating;
    const displayError = error || manifoldCalc.error;

    if (isLoading) return <div className="p-4 text-gray-400">計算中...</div>;
    // エラー時もデータがあれば表示し続ける（あるいは再試行ボタンを表示）

    // サマリーカード表示コンポーネント
    const renderElementCard = (title: string, icon: string, summary: QuantitySummary | undefined) => {
        const safeSum = summary || {
            total_count: 0,
            total_formwork_sqm: 0,
            total_volume_m3: 0,
            total_deduction_sqm: 0
        };

        return (
            <div className="bg-gray-800/50 rounded-lg p-4 border border-gray-700/50 hover:border-cyan-500/30 transition-colors">
                <h3 className="font-bold text-gray-200 mb-3 flex items-center gap-2">
                    <span>{icon}</span>
                    <span>{title}</span>
                </h3>
                <div className="space-y-2">
                    <div className="flex justify-between text-sm">
                        <span className="text-gray-400">数量:</span>
                        <span className="font-mono text-white">{safeSum.total_count}個</span>
                    </div>
                    <div className="flex justify-between text-sm">
                        <span className="text-gray-400">型枠面積:</span>
                        <span className="font-mono text-cyan-400 font-bold">{safeSum.total_formwork_sqm.toFixed(2)} ㎡</span>
                    </div>
                    {/* 体積は必須ではないが、あると良い */}
                    <div className="flex justify-between text-sm">
                        <span className="text-gray-400">体積:</span>
                        <span className="font-mono text-white">{safeSum.total_volume_m3.toFixed(2)} m³</span>
                    </div>

                    {/* 控除面積の強調表示 */}
                    {safeSum.total_deduction_sqm !== undefined && safeSum.total_deduction_sqm > 0 && (
                        <div className="flex justify-between text-sm pt-2 border-t border-gray-700 mt-2">
                            <span className="text-red-300 font-semibold">▼ 控除面積:</span>
                            <span className="font-mono text-red-400 font-bold">-{safeSum.total_deduction_sqm.toFixed(2)} ㎡</span>
                        </div>
                    )}
                </div>
            </div>
        );
    };

    if (displayError && !data) return <div className="p-4 text-red-500">エラー: {displayError} <button onClick={fetchData} className="underline ml-2">再試行</button></div>;
    if (!data) return <div className="p-4 text-gray-400">データなし</div>;

    return (
        <div className={`bg-gray-900 border-l border-gray-700 h-full flex flex-col ${className}`}>
            {/* ヘッダー */}
            <div className="p-4 border-b border-gray-700 bg-gray-800/50">
                <div className="flex justify-between items-center">
                    <h2 className="text-lg font-bold text-white flex items-center gap-2">
                        🏗️ 型枠数量
                    </h2>
                    <div className="flex items-center gap-2">
                        {/* 仕上げ区分セレクター */}
                        <div className="flex items-center bg-gray-700/50 rounded px-2 py-1">
                            <span className="text-[10px] text-gray-400 mr-2">仕上:</span>
                            <select
                                value={finishType}
                                onChange={(e) => handleFinishChange(e.target.value as any)}
                                className="bg-transparent text-white text-xs border-none outline-none cursor-pointer"
                                aria-label="仕上げ区分"
                            >
                                <option value="standard">普通合板</option>
                                <option value="exposed">化粧打放</option>
                                <option value="coated">塗装合板</option>
                            </select>
                        </div>

                        <div className="flex rounded overflow-hidden text-xs">
                            <button
                                onClick={() => setCalculationMode('server')}
                                className={`px-2 py-1 ${calculationMode === 'server' ? 'bg-blue-600 text-white' : 'bg-gray-700 text-gray-400'}`}
                                title="サーバー計算 (PostGIS)"
                            >
                                🌐 Server
                            </button>
                            <button
                                onClick={() => setCalculationMode('client')}
                                className={`px-2 py-1 ${calculationMode === 'client' ? 'bg-green-600 text-white' : 'bg-gray-700 text-gray-400'}`}
                                title="クライアント計算 (Manifold)"
                            >
                                ⚡ Client
                            </button>
                        </div>
                        <button
                            onClick={fetchData}
                            disabled={isLoading}
                            className="px-3 py-1.5 rounded bg-cyan-600 hover:bg-cyan-700 text-white text-sm font-medium transition-colors disabled:bg-gray-600 disabled:cursor-not-allowed"
                            title="再計算"
                        >
                            {isLoading ? '...' : '🔄'}
                        </button>
                    </div>
                </div>

                {/* 合計表示エリア */}
                <div className="mt-3 text-right bg-gradient-to-r from-cyan-900/30 to-blue-900/30 rounded p-3 border border-cyan-900/50">
                    <div className="text-xs text-gray-400 mr-1 mb-1">合計型枠面積 (Total Formwork)</div>
                    <div className="text-3xl font-bold text-cyan-400 tracking-wider">
                        {data.total_formwork_area_sqm.toFixed(2)} <span className="text-sm">㎡</span>
                    </div>
                    {/* 合計控除の表示（もし各部材の控除合計があれば） */}
                    {/* 現状のAPIレスポンスには合計控除がないため、各部材から計算 */}
                    {(() => {
                        const totalDeduction =
                            (data.walls.total_deduction_sqm || 0) +
                            (data.slabs.total_deduction_sqm || 0);
                        if (totalDeduction > 0) {
                            return (
                                <div className="text-xs text-red-400 mt-1 font-mono">
                                    (うち控除: -{totalDeduction.toFixed(2)} ㎡)
                                </div>
                            );
                        }
                    })()}
                </div>

                {calculationMode === 'client' && (
                    <div className="mt-2 text-xs text-green-400 flex items-center gap-1 justify-end">
                        <span>⚡ Manifold-3d Mode</span>
                        {manifoldCalc.isReady && <span className="text-green-500">✓</span>}
                    </div>
                )}
                {calculationMode === 'server' && (
                    <div className="mt-2 text-xs text-blue-400 flex items-center gap-1 justify-end">
                        <span>🌐 Verified Engine Mode</span>
                    </div>
                )}
            </div>

            {/* 部材ごとの集計リスト */}
            <div className="flex-1 overflow-y-auto p-4 space-y-4 custom-scrollbar">
                {renderElementCard('柱 (Columns)', '🏛️', data.columns)}
                {renderElementCard('梁 (Beams)', '🏗️', data.beams)}
                {renderElementCard('壁 (Walls)', '🧱', data.walls)}
                {renderElementCard('スラブ (Slabs)', '⬜', data.slabs)}
            </div>

            {/* フッター */}
            <div className="p-3 border-t border-gray-700 bg-gray-800/30 text-[10px] text-gray-500 text-center">
                ※ 優先順位: 柱 &gt; 梁 &gt; 壁 &gt; スラブ (Priority Rule)
            </div>
        </div>
    );
}
