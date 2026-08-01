import React, { useState } from 'react';
import { CalculationResult } from '../types';
import { calculationApi, auditApi } from '../services/api';
import { toast } from 'sonner';

// 積算モード定義
type CalculationMode = 'standard' | 'net' | 'diff';

const MODE_LABELS: Record<CalculationMode, { label: string; description: string; color: string }> = {
    standard: { label: '標準積算', description: '見積用（基準準拠）', color: 'blue' },
    net: { label: '実数量', description: '実数量（施工管理用）', color: 'emerald' },
    diff: { label: '差分分析', description: '差分分析', color: 'purple' },
};

interface CalculationProgress {
    current: number;
    total: number;
    percent: number;
    memberName?: string;
    memberType?: string;
    elapsedSeconds?: number;
    remainingSeconds?: number | null;
}

interface AuditData {
    original_volume_param: number;
    total_deducted_volume: number;
    standard_priority_deductions: Array<{
        source_type: string;
        source_name: string;
        description: string;
        deducted_volume: number;
    }>;
    opening_deductions: Array<{
        width: number;
        height: number;
        area: number;
        deducted_volume: number;
    }>;
}

interface CalculationModalProps {
    isOpen: boolean;
    onClose: () => void;
    result: CalculationResult | null;
    isLoading: boolean;
    progress?: CalculationProgress | null;  // SSE進捗用
    currentMode?: CalculationMode;
    onModeChange?: (mode: CalculationMode) => void;
}

export const CalculationModal: React.FC<CalculationModalProps> = ({
    isOpen,
    onClose,
    result,
    isLoading,
    progress,
    currentMode = 'standard',
    onModeChange,
}) => {
    const [activeTab, setActiveTab] = useState<'dashboard' | 'details'>('dashboard');
    const [expandedAuditId, setExpandedAuditId] = useState<string | null>(null);
    const [auditData, setAuditData] = useState<AuditData | null>(null);
    const [isLoadingAudit, setIsLoadingAudit] = useState(false);
    const [auditError, setAuditError] = useState<string | null>(null);
    const [lastAuditMemberId, setLastAuditMemberId] = useState<string | null>(null);

    const handleAuditClick = async (memberId: string) => {
        if (expandedAuditId === memberId) {
            setExpandedAuditId(null);
            setAuditData(null);
            setAuditError(null);
            return;
        }

        setIsLoadingAudit(true);
        setExpandedAuditId(memberId);
        setLastAuditMemberId(memberId);
        setAuditError(null);
        try {
            const data = await auditApi.getMemberAudit(memberId);
            setAuditData(data);
        } catch (error) {
            console.error('Audit failed:', error);
            const msg = error instanceof Error ? error.message : 'Audit情報の取得に失敗しました';
            setAuditError(msg);
            setExpandedAuditId(null);
        } finally {
            setIsLoadingAudit(false);
        }
    };

    const handleRetryAudit = () => {
        if (lastAuditMemberId) {
            setAuditError(null);
            handleAuditClick(lastAuditMemberId);
        }
    };

    if (!isOpen) return null;

    const handleExport = (format: 'csv' | 'excel' | 'pdf') => {
        if (!result) return;
        const url = calculationApi.getExportUrl(result.project_id, format);
        window.location.href = url;
    };

    // 計算根拠報告書（元請へ出す根拠書）。上の 'pdf' は積算結果レポートという
    // 別文書で、部材別の採用値・その根拠・出所別内訳・承認情報を含まない。
    // 画面からこの経路が無いと、単一系統に揃えた根拠書を誰も出力できない
    const handleExportAuditReport = () => {
        if (!result) return;
        window.location.href = calculationApi.getAuditReportUrl(result.project_id);
    };

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-md p-4 transition-all duration-300">
            <div
                role="dialog"
                aria-modal="true"
                aria-labelledby="calculation-modal-title"
                className="bg-gray-900 border border-gray-700 rounded-xl shadow-2xl w-full max-w-5xl h-[85vh] flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-200"
            >
                {/* Header */}
                <div className="flex-none p-5 border-b border-gray-800 bg-gray-900/50 flex justify-between items-center">
                    <div className="flex items-center gap-3">
                        <div className="p-2 bg-blue-500/10 rounded-lg text-blue-400">
                            <svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect width="18" height="18" x="3" y="4" rx="2" ry="2" /><line x1="16" x2="16" y1="2" y2="6" /><line x1="8" x2="8" y1="2" y2="6" /><line x1="3" x2="21" y1="10" y2="10" /><path d="m9 16 2 2 4-4" /></svg>
                        </div>
                        <div>
                            <h2 id="calculation-modal-title" className="text-xl font-bold text-white tracking-tight">積算結果レポート</h2>
                            <div className="flex items-center gap-2 mt-0.5">
                                <span className="bg-blue-500/20 text-blue-300 text-[10px] font-bold px-2 py-0.5 rounded border border-blue-500/30 uppercase tracking-widest">
                                    SFCGAL Verified
                                </span>
                                <span className="text-xs text-gray-500 font-medium">PostGIS厳密幾何演算</span>
                            </div>
                        </div>
                    </div>
                    <div className="flex items-center gap-4">
                        {/* エクスポートボタン */}
                        {result && (
                            <div className="flex items-center gap-1">
                                <a
                                    href={`/api/projects/${result.project_id}/export/csv`}
                                    download
                                    className="bg-green-700 hover:bg-green-600 text-white text-xs px-3 py-1.5 rounded flex items-center gap-1 transition-colors"
                                    title="CSVエクスポート"
                                >
                                    📄 CSV
                                </a>
                                <a
                                    href={`/api/projects/${result.project_id}/export/excel`}
                                    download
                                    className="bg-blue-700 hover:bg-blue-600 text-white text-xs px-3 py-1.5 rounded flex items-center gap-1 transition-colors"
                                    title="Excelエクスポート"
                                >
                                    📊 Excel
                                </a>
                            </div>
                        )}
                        {/* モード選択ドロップダウン */}
                        {onModeChange && (
                            <div className="flex items-center gap-2">
                                <span className="text-xs text-gray-500">Mode:</span>
                                <select
                                    value={currentMode}
                                    onChange={(e) => onModeChange(e.target.value as CalculationMode)}
                                    title="計算モードを選択"
                                    className="bg-gray-800 border border-gray-700 text-white text-sm rounded-lg px-3 py-1.5 focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                                >
                                    {Object.entries(MODE_LABELS).map(([mode, { label }]) => (
                                        <option key={mode} value={mode}>
                                            {label}
                                        </option>
                                    ))}
                                </select>
                                {/* Mode Description Tooltip */}
                                <div className="group relative ml-1">
                                    <span className="text-gray-500 cursor-help">ⓘ</span>
                                    <div className="absolute right-0 top-full mt-2 w-64 bg-gray-900 border border-gray-700 p-3 rounded shadow-xl text-xs z-50 invisible group-hover:visible transition-all">
                                        <div className="font-bold text-white mb-1">{MODE_LABELS[currentMode].label}</div>
                                        <div className="text-gray-300 mb-2">{MODE_LABELS[currentMode].description}</div>
                                        {currentMode === 'standard' && <div className="text-blue-400">※公共建築数量積算基準に準拠。0.5㎡以下の開口は無視されます。</div>}
                                        {currentMode === 'net' && <div className="text-emerald-400">※全ての開口部を控除した実体積/実面積です。</div>}
                                        {currentMode === 'diff' && <div className="text-purple-400">※標準(Standard)と実質(Net)の差分を表示します。</div>}
                                    </div>
                                </div>
                            </div>
                        )}
                        <button
                            onClick={onClose}
                            className="text-gray-400 hover:text-white hover:bg-white/10 w-8 h-8 flex items-center justify-center rounded-full transition-all"
                        >
                            ✕
                        </button>
                    </div>
                </div>

                {/* Body */}
                <div className="flex-1 flex flex-col min-h-0">
                    {isLoading ? (
                        <div className="flex-1 flex flex-col justify-center items-center gap-6 px-8">
                            {/* ローディングスピナー */}
                            <div className="relative">
                                <div className="animate-spin rounded-full h-12 w-12 border-t-2 border-b-2 border-blue-500"></div>
                                <div className="absolute inset-0 flex items-center justify-center">
                                    <div className="h-2 w-2 bg-blue-500 rounded-full animate-pulse"></div>
                                </div>
                            </div>

                            {/* プログレスバー */}
                            {progress ? (
                                <div className="w-full max-w-md space-y-3">
                                    {/* メインプログレスバー */}
                                    <div className="w-full bg-gray-800 rounded-full h-3 overflow-hidden">
                                        <div
                                            className="h-full bg-gradient-to-r from-blue-500 to-blue-400 rounded-full transition-all duration-300 ease-out"
                                            style={{ width: `${progress.percent}%` }}
                                        ></div>
                                    </div>

                                    {/* 進捗詳細 */}
                                    <div className="flex justify-between items-center text-sm">
                                        <span className="text-blue-400 font-bold">{progress.percent}%</span>
                                        <span className="text-gray-500">
                                            {progress.current} / {progress.total} 部材
                                        </span>
                                    </div>

                                    {/* 現在処理中の部材 */}
                                    {progress.memberName && (
                                        <div className="text-center text-gray-400 text-sm">
                                            <span className="text-gray-500">処理中: </span>
                                            <span className="text-white font-medium">{progress.memberName}</span>
                                            {progress.memberType && (
                                                <span className="ml-2 px-2 py-0.5 rounded text-xs bg-gray-700 text-gray-300">
                                                    {progress.memberType}
                                                </span>
                                            )}
                                        </div>
                                    )}

                                    {/* 残り時間表示 */}
                                    {progress.remainingSeconds !== undefined && progress.remainingSeconds !== null && (
                                        <div className="text-center text-gray-500 text-xs mt-2">
                                            ⏳ 残り約 {progress.remainingSeconds} 秒
                                        </div>
                                    )}
                                </div>
                            ) : (
                                <span className="text-blue-400 font-medium animate-pulse">
                                    PostGISによる厳密幾何演算を実行中...
                                </span>
                            )}
                        </div>
                    ) : result ? (
                        <>
                            {/* Tabs */}
                            <div className="flex px-6 border-b border-gray-800 bg-gray-900/30">
                                <button
                                    onClick={() => setActiveTab('dashboard')}
                                    className={`px-4 py-3 text-sm font-medium border-b-2 transition-colors flex items-center gap-2 ${activeTab === 'dashboard' ? 'border-blue-500 text-blue-400' : 'border-transparent text-gray-400 hover:text-gray-200'}`}
                                >
                                    <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><rect width="7" height="9" x="3" y="3" rx="1" /><rect width="7" height="5" x="14" y="3" rx="1" /><rect width="7" height="9" x="14" y="12" rx="1" /><rect width="7" height="5" x="3" y="16" rx="1" /></svg>
                                    ダッシュボード
                                </button>
                                <button
                                    onClick={() => setActiveTab('details')}
                                    className={`px-4 py-3 text-sm font-medium border-b-2 transition-colors flex items-center gap-2 ${activeTab === 'details' ? 'border-blue-500 text-blue-400' : 'border-transparent text-gray-400 hover:text-gray-200'}`}
                                >
                                    <svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><line x1="8" x2="21" y1="6" y2="6" /><line x1="8" x2="21" y1="12" y2="12" /><line x1="8" x2="21" y1="18" y2="18" /><line x1="3" x2="3.01" y1="6" y2="6" /><line x1="3" x2="3.01" y1="12" y2="12" /><line x1="3" x2="3.01" y1="18" y2="18" /></svg>
                                    詳細データ
                                </button>
                            </div>

                            {/* Content */}
                            <div className="flex-1 overflow-auto p-6 scrollbar-thin scrollbar-thumb-gray-700 scrollbar-track-transparent">
                                {activeTab === 'dashboard' ? (
                                    <div className="space-y-8 animate-in slide-in-from-bottom-2 duration-300">
                                        {/* KPI Cards */}
                                        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                                            <div className="bg-gradient-to-br from-gray-800 to-gray-900 p-6 rounded-xl border border-gray-700 shadow-lg relative group overflow-hidden">
                                                <div className="absolute inset-0 bg-blue-500/5 group-hover:bg-blue-500/10 transition-colors"></div>
                                                <div className="relative z-10">
                                                    <h3 className="text-gray-400 text-xs font-semibold uppercase tracking-wider mb-1">Total Formwork Area</h3>
                                                    <div className="flex items-baseline gap-3">
                                                        <span className="text-4xl font-bold text-white tracking-tight">{result.total_formwork_area.toFixed(2)}</span>
                                                        <span className="text-gray-500 font-medium">m²</span>
                                                    </div>
                                                    {result.diff && (
                                                        <div className={`mt-3 text-sm font-medium flex items-center gap-1 ${result.diff.formwork_area > 0 ? "text-red-400" : result.diff.formwork_area < 0 ? "text-emerald-400" : "text-gray-500"}`}>
                                                            {result.diff.formwork_area !== 0 && (
                                                                <span>{result.diff.formwork_area > 0 ? "▲" : "▼"} 前回比: {result.diff.formwork_area > 0 ? "+" : ""}{result.diff.formwork_area.toFixed(2)} m²</span>
                                                            )}
                                                            {result.diff.formwork_area === 0 && <span>前回と同じ</span>}
                                                        </div>
                                                    )}
                                                </div>
                                                <div className="absolute top-4 right-4 text-blue-500/20 group-hover:text-blue-500/30 transition-colors">
                                                    <svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z" /><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z" /></svg>
                                                </div>
                                            </div>

                                            <div className="bg-gradient-to-br from-gray-800 to-gray-900 p-6 rounded-xl border border-gray-700 shadow-lg relative group overflow-hidden">
                                                <div className="absolute inset-0 bg-emerald-500/5 group-hover:bg-emerald-500/10 transition-colors"></div>
                                                <div className="relative z-10">
                                                    <h3 className="text-gray-400 text-xs font-semibold uppercase tracking-wider mb-1">Total Concrete Volume</h3>
                                                    <div className="flex items-baseline gap-3">
                                                        <span className="text-4xl font-bold text-white tracking-tight">{result.total_concrete_volume.toFixed(2)}</span>
                                                        <span className="text-gray-500 font-medium">m³</span>
                                                    </div>
                                                    {result.diff && (
                                                        <div className={`mt-3 text-sm font-medium flex items-center gap-1 ${result.diff.concrete_volume > 0 ? "text-red-400" : result.diff.concrete_volume < 0 ? "text-emerald-400" : "text-gray-500"}`}>
                                                            {result.diff.concrete_volume !== 0 && (
                                                                <span>{result.diff.concrete_volume > 0 ? "▲" : "▼"} 前回比: {result.diff.concrete_volume > 0 ? "+" : ""}{result.diff.concrete_volume.toFixed(2)} m³</span>
                                                            )}
                                                            {result.diff.concrete_volume === 0 && <span>前回と同じ</span>}
                                                        </div>
                                                    )}
                                                </div>
                                                <div className="absolute top-4 right-4 text-emerald-500/20 group-hover:text-emerald-500/30 transition-colors">
                                                    <svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round"><path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" /><polyline points="3.27 6.96 12 12.01 20.73 6.96" /><line x1="12" y1="22.08" x2="12" y2="12" /></svg>
                                                </div>
                                            </div>
                                        </div>

                                        {/* Breakdown Grid */}
                                        <div className="grid grid-cols-1 lg:grid-cols-2 gap-8">
                                            {/* By Type */}
                                            <div>
                                                <h4 className="text-sm font-semibold text-gray-400 mb-4 flex items-center gap-2">
                                                    <span className="w-2 h-2 rounded-full bg-blue-500"></span>
                                                    部材別内訳
                                                </h4>
                                                <div className="space-y-3">
                                                    {Object.entries(result.by_type).map(([type, data]) => (
                                                        <div key={type} className="bg-gray-800/40 rounded-lg p-3 border border-gray-700/50 flex flex-col gap-2">
                                                            <div className="flex justify-between items-center">
                                                                <span className="font-bold text-gray-200">{type}</span>
                                                                <span className="text-xs text-gray-500">{data.formwork.toFixed(2)} m²</span>
                                                            </div>
                                                            {/* Simple Bar Chart */}
                                                            <div className="h-1.5 w-full bg-gray-700 rounded-full overflow-hidden">
                                                                <div
                                                                    className="h-full bg-blue-500 rounded-full"
                                                                    style={{ width: `${(data.formwork / result.total_formwork_area) * 100}%` }}
                                                                ></div>
                                                            </div>
                                                        </div>
                                                    ))}
                                                </div>
                                            </div>

                                            {/* By Floor */}
                                            <div>
                                                <h4 className="text-sm font-semibold text-gray-400 mb-4 flex items-center gap-2">
                                                    <span className="w-2 h-2 rounded-full bg-purple-500"></span>
                                                    階別内訳
                                                </h4>
                                                <div className="bg-gray-800/40 rounded-lg border border-gray-700/50 overflow-hidden">
                                                    <table className="w-full text-sm">
                                                        <thead className="bg-gray-800 text-gray-400 text-xs uppercase">
                                                            <tr>
                                                                <th className="px-4 py-2 text-left font-medium">Floor</th>
                                                                <th className="px-4 py-2 text-right font-medium">Area (m²)</th>
                                                                <th className="px-4 py-2 text-right font-medium">Vol (m³)</th>
                                                            </tr>
                                                        </thead>
                                                        <tbody className="divide-y divide-gray-700/50">
                                                            {Object.entries(result.by_floor).map(([floor, data]) => (
                                                                <tr key={floor} className="hover:bg-gray-700/30 transition-colors">
                                                                    <td className="px-4 py-2 font-medium text-gray-300">{floor}</td>
                                                                    <td className="px-4 py-2 text-right text-blue-300 font-mono">{data.formwork.toFixed(2)}</td>
                                                                    <td className="px-4 py-2 text-right text-green-300 font-mono">{data.concrete.toFixed(2)}</td>
                                                                </tr>
                                                            ))}
                                                        </tbody>
                                                    </table>
                                                </div>
                                            </div>
                                        </div>
                                    </div>
                                ) : (
                                    <div className="h-full animate-in slide-in-from-right-2 duration-300">
                                        {/* Details Table */}
                                        <div className="border border-gray-700 rounded-lg overflow-hidden bg-gray-800/20">
                                            <table className="w-full text-sm text-left text-gray-300">
                                                <thead className="text-xs text-gray-400 uppercase bg-gray-800 sticky top-0">
                                                    <tr>
                                                        <th className="px-4 py-3 font-medium">Name</th>
                                                        <th className="px-4 py-3 font-medium">Type</th>
                                                        <th className="px-4 py-3 font-medium">Floor</th>
                                                        <th className="px-4 py-3 font-medium text-right">Formwork (m²)</th>
                                                        <th className="px-4 py-3 font-medium text-right">Concrete (m³)</th>
                                                        <th className="px-4 py-3 font-medium text-center">Action</th>
                                                    </tr>
                                                </thead>
                                                <tbody className="divide-y divide-gray-700/50">
                                                    {result.details.map((item, index) => (
                                                        <React.Fragment key={index}>
                                                            <tr className={`hover:bg-gray-700/30 transition-colors ${expandedAuditId === item.id ? 'bg-gray-800' : ''}`}>
                                                                <td className="px-4 py-2.5 font-medium text-white">{item.name}</td>
                                                                <td className="px-4 py-2.5">
                                                                    <span className="px-2 py-0.5 rounded text-xs bg-gray-700 text-gray-300">{item.type}</span>
                                                                </td>
                                                                <td className="px-4 py-2.5">{item.floor_name}</td>
                                                                <td className="px-4 py-2.5 text-right font-mono text-blue-300">{item.formwork_area.toFixed(2)}</td>
                                                                <td className="px-4 py-2.5 text-right font-mono text-green-300">{item.concrete_volume.toFixed(2)}</td>
                                                                <td className="px-4 py-2.5 text-center">
                                                                    <button
                                                                        onClick={() => handleAuditClick(item.id)}
                                                                        disabled={isLoadingAudit}
                                                                        aria-label={`部材 ${item.name} の監査情報を表示`}
                                                                        className="text-xs px-2 py-1 bg-gray-700 hover:bg-gray-600 text-gray-300 rounded border border-gray-600 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
                                                                    >
                                                                        {isLoadingAudit && expandedAuditId === item.id ? 'Loading...' : 'Audit'}
                                                                    </button>
                                                                </td>
                                                            </tr>
                                                            {auditError && lastAuditMemberId === item.id && (
                                                                <tr className="bg-gray-900/50">
                                                                    <td colSpan={6} className="px-4 py-2">
                                                                        <div className="text-sm text-red-400 bg-red-500/10 rounded p-2 flex items-center justify-between border border-red-500/20">
                                                                            <span>{auditError}</span>
                                                                            <button
                                                                                onClick={handleRetryAudit}
                                                                                className="text-xs underline ml-2 hover:text-red-300"
                                                                            >
                                                                                再試行
                                                                            </button>
                                                                        </div>
                                                                    </td>
                                                                </tr>
                                                            )}
                                                            {expandedAuditId === item.id && auditData && (
                                                                <tr className="bg-gray-900/50">
                                                                    <td colSpan={6} className="p-4">
                                                                        <div className="bg-black/40 rounded border border-gray-700 p-4 text-sm">
                                                                            <h5 className="font-bold text-gray-300 mb-2 border-b border-gray-700 pb-1 flex justify-between">
                                                                                <span>積算根拠監査レポート</span>
                                                                                <span className="text-xs font-normal text-gray-500">ID: {item.id}</span>
                                                                            </h5>
                                                                            <div className="grid grid-cols-2 gap-4 mb-4">
                                                                                <div>
                                                                                    <p className="text-gray-500 text-xs">基本体積 (Parametric)</p>
                                                                                    <p className="font-mono text-white">{auditData.original_volume_param} m³</p>
                                                                                </div>
                                                                                <div>
                                                                                    <p className="text-gray-500 text-xs text-red-400">総控除体積</p>
                                                                                    <p className="font-mono text-red-400">-{auditData.total_deducted_volume} m³</p>
                                                                                </div>
                                                                            </div>

                                                                            {/* Deductions List */}
                                                                            <div className="space-y-2">
                                                                                <p className="text-xs font-semibold text-gray-400">控除内訳:</p>
                                                                                {auditData.standard_priority_deductions.length === 0 && auditData.opening_deductions.length === 0 ? (
                                                                                    <p className="text-gray-600 italic">控除要因なし</p>
                                                                                ) : (
                                                                                    <ul className="space-y-1">
                                                                                        {auditData.standard_priority_deductions.map((d, i) => (
                                                                                            <li key={`mem-${i}`} className="text-xs flex justify-between bg-red-500/10 px-2 py-1 rounded border border-red-500/20">
                                                                                                <span className="text-red-300">[{d.source_type}] {d.source_name}: {d.description}</span>
                                                                                                <span className="font-mono text-red-400">-{d.deducted_volume} m³</span>
                                                                                            </li>
                                                                                        ))}
                                                                                        {auditData.opening_deductions.map((o, i) => (
                                                                                            <li key={`op-${i}`} className="text-xs flex justify-between bg-yellow-500/10 px-2 py-1 rounded border border-yellow-500/20">
                                                                                                <span className="text-yellow-300">
                                                                                                    [OPENING] {o.width}x{o.height}m ({o.area}m²)
                                                                                                    {o.deducted_volume === 0 ? " (無視)" : ": 控除"}
                                                                                                </span>
                                                                                                <span className={`font-mono ${o.deducted_volume > 0 ? "text-red-400" : "text-gray-500"}`}>
                                                                                                    {o.deducted_volume > 0 ? `-${o.deducted_volume}` : "0.0"} m³
                                                                                                </span>
                                                                                            </li>
                                                                                        ))}
                                                                                    </ul>
                                                                                )}
                                                                            </div>
                                                                        </div>
                                                                    </td>
                                                                </tr>
                                                            )}
                                                        </React.Fragment>
                                                    ))}
                                                </tbody>
                                            </table>
                                        </div>
                                    </div>
                                )}
                            </div>
                        </>
                    ) : (
                        <div className="flex-1 flex flex-col items-center justify-center text-gray-500">
                            <span className="text-6xl mb-4 opacity-20">📊</span>
                            <p>データがありません。積算を実行してください。</p>
                        </div>
                    )}
                </div>

                {/* Footer */}
                <div className="flex-none p-4 border-t border-gray-800 bg-gray-900/50 flex justify-between items-center">
                    <p className="text-xs text-gray-600">
                        * 値はPostGIS(SFCGAL extension)により計算された厳密値です
                    </p>
                    <div className="flex gap-3">
                        {result && (
                            <>
                                <button
                                    onClick={() => handleExport('csv')}
                                    className="px-4 py-2 bg-gray-800 text-gray-300 hover:text-white hover:bg-gray-700 rounded-lg text-sm font-medium transition-colors flex items-center gap-2 border border-gray-700"
                                >
                                    CSV
                                </button>
                                <button
                                    onClick={() => handleExport('excel')}
                                    className="px-4 py-2 bg-emerald-600/20 text-emerald-400 hover:bg-emerald-600/30 border border-emerald-500/30 rounded-lg text-sm font-medium transition-colors flex items-center gap-2"
                                >
                                    Excel
                                </button>
                                <button
                                    onClick={() => handleExport('pdf')}
                                    title="積算結果レポートPDF（部材ごとの計算結果一覧）"
                                    className="px-4 py-2 bg-red-600/20 text-red-400 hover:bg-red-600/30 border border-red-500/30 rounded-lg text-sm font-medium transition-colors flex items-center gap-2"
                                >
                                    PDF
                                </button>
                                <button
                                    onClick={handleExportAuditReport}
                                    title="計算根拠報告書PDF（採用値とその根拠・出所別内訳・承認情報。元請提出用）"
                                    className="px-4 py-2 bg-red-600/30 text-red-200 hover:bg-red-600/40 border border-red-500/40 rounded-lg text-sm font-bold transition-colors flex items-center gap-2"
                                >
                                    根拠書PDF
                                </button>
                            </>
                        )}
                    </div>
                </div>
            </div>
        </div>
    );
};

