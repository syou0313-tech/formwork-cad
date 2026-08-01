'use client';

import React from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { ImportButton } from './ImportButton';

export const CalculationSummaryPanel = () => {
    const {
        calculationMode,
        setCalculationMode,
        calculationResult,
        fetchCalculation,
        isLoading
    } = useProjectStore();

    const handleModeChange = (mode: 'standard' | 'net' | 'diff') => {
        setCalculationMode(mode);
    };

    return (
        <div className="bg-zinc-900 border-b border-zinc-700 p-2 text-sm">
            <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-2 bg-zinc-800 p-1 rounded" role="group" aria-label="積算モード選択">
                    {(['standard', 'net', 'diff'] as const).map((mode) => (
                        <button
                            key={mode}
                            onClick={() => handleModeChange(mode)}
                            aria-pressed={calculationMode === mode}
                            aria-label={mode === 'standard' ? '標準モード' : mode === 'net' ? '実質モード' : '差分モード'}
                            className={`px-3 py-1 rounded text-xs transition-colors ${calculationMode === mode
                                ? 'bg-accent text-white font-bold'
                                : 'text-zinc-400 hover:text-zinc-200'
                                }`}
                        >
                            {mode === 'standard' ? '標準' : mode === 'net' ? '実質' : '差分'}
                        </button>
                    ))}
                </div>
                <div className="flex items-center gap-4">
                    {calculationResult ? (
                        <>
                            <div className="text-zinc-300">
                                型枠総面積: <span className="text-xl font-bold text-accent">{calculationResult.total_formwork_area?.toFixed(2) ?? '-'} m²</span>
                            </div>
                            {calculationMode === 'diff' && calculationResult.difference && (
                                <div className="text-zinc-400 text-xs">
                                    差分: <span className="text-red-400">{calculationResult.difference.formwork_area > 0 ? '+' : ''}{calculationResult.difference.formwork_area} m²</span> ({calculationResult.difference.description})
                                </div>
                            )}
                        </>
                    ) : (
                        <div className="text-zinc-500 text-xs">
                            未計算 (積算を実行してください)
                        </div>
                    )}

                    {/* Import Button (Always Visible) */}
                    <div className="flex items-center gap-1 border-l border-zinc-700 pl-4 ml-4">
                        <ImportButton />
                    </div>

                    {/* Export Buttons (Always Visible) */}
                    <div className="flex items-center gap-1 border-l border-zinc-700 pl-4 ml-4">
                        <span className="text-xs text-zinc-500 mr-2">出力:</span>
                        <a
                            href={`/api/projects/${useProjectStore.getState().currentProject?.id}/export/internal-breakdown`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="bg-accent/80 hover:bg-accent text-white px-2 py-1 rounded text-xs no-underline flex items-center gap-1 font-bold"
                            title="社内フォーマットの内訳書Excelを出力（コア型枠・特殊型枠・補助項目・金物手間）"
                        >
                            📑 内訳書
                        </a>
                        {/* 計算根拠報告書（元請へ出す根拠書）。明細も合計も採用値（契約数量）で
                            揃えた文書はこの経路にしかない。下の「PDF」は積算結果レポート
                            （ExportService.export_pdf）で、出所・根拠・承認情報を含まない別文書 */}
                        <a
                            href={`/api/projects/${useProjectStore.getState().currentProject?.id}/export/audit-report`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="bg-red-900/60 hover:bg-red-900 text-red-100 px-2 py-1 rounded text-xs no-underline flex items-center gap-1 font-bold"
                            title="計算根拠報告書PDFを出力（部材別の採用値とその根拠・出所別内訳・承認情報。元請提出用）"
                        >
                            🧾 根拠書PDF
                        </a>
                        <a
                            href={`/api/projects/${useProjectStore.getState().currentProject?.id}/export/csv`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="bg-zinc-800 hover:bg-zinc-700 text-zinc-300 px-2 py-1 rounded text-xs no-underline flex items-center gap-1"
                            title="CSV出力"
                        >
                            📄 CSV
                        </a>
                        <a
                            href={`/api/projects/${useProjectStore.getState().currentProject?.id}/export/excel`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="bg-green-900/50 hover:bg-green-900 text-green-200 px-2 py-1 rounded text-xs no-underline flex items-center gap-1"
                            title="Excel出力"
                        >
                            📊 Excel
                        </a>
                        <a
                            href={`/api/projects/${useProjectStore.getState().currentProject?.id}/export/dxf`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="bg-yellow-900/50 hover:bg-yellow-900 text-yellow-200 px-2 py-1 rounded text-xs no-underline flex items-center gap-1"
                            title="JWW(DXF)出力"
                        >
                            📐 JWW(DXF)
                        </a>
                    </div>

                    <button
                        onClick={() => fetchCalculation()}
                        disabled={isLoading}
                        aria-label="積算結果を更新"
                        className="p-1 hover:bg-zinc-800 rounded text-zinc-400 disabled:opacity-50 ml-2"
                        title="積算結果を更新"
                    >
                        🔄
                    </button>
                </div>
            </div>

            {/* Diff Detailed View (Optional) */}
            {calculationResult && calculationMode === 'diff' && calculationResult.difference && (
                <div className="grid grid-cols-2 gap-4 text-xs mt-2 p-2 bg-zinc-950 rounded">
                    <div>
                        <div className="text-zinc-500 mb-1">標準モード (Standard)</div>
                        <div className="flex justify-between">
                            <span>面積:</span>
                            <span>{calculationResult.standard?.total_formwork_area?.toFixed(2)} m²</span>
                        </div>
                    </div>
                    <div>
                        <div className="text-zinc-500 mb-1">実質モード (Net)</div>
                        <div className="flex justify-between">
                            <span>面積:</span>
                            <span>{calculationResult.net?.total_formwork_area?.toFixed(2)} m²</span>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
};
