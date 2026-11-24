'use client';

import React from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { ImportButton } from './ImportButton';
import { RecalcBadge } from '@/features/calculation/RecalcBadge';
import toolbarStyles from './SpreadsheetToolbar.module.css';

export const CalculationSummaryPanel = () => {
    const {
        calculationMode,
        setCalculationMode,
        calculationResult,
        fetchCalculation,
        isLoading,
        currentProject,
    } = useProjectStore();

    // 承認（確定）済みか。2026-08-03 段階4 是正:
    // バックエンドは承認済み案件の書込を約25経路まとめて 409 にしたが、
    // 画面側は承認状態をほぼ知らず（grep 実測で 'approved' を見ているのは
    // Sidebar の承認ボタンだけ）、スプレッドシートは承認済みでも
    // 編集できるように見えていた。**編集して拒否される前に**状態を出す。
    const isApproved = (currentProject?.settings as Record<string, unknown> | undefined)
        ?.status === 'approved';

    const handleModeChange = (mode: 'standard' | 'net' | 'diff') => {
        setCalculationMode(mode);
    };

    return (
        <div className={`bg-zinc-900 border-b border-zinc-700 p-2 text-sm ${toolbarStyles.summary}`} role="group" aria-label="積算結果と出力">
            <div className={toolbarStyles.toolbar}>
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
                <div className="contents">
                    {calculationResult ? (
                        <>
                            <div className={`text-zinc-300 ${toolbarStyles.summaryValue}`}>
                                {calculationResult.completion?.status === 'partial' ? '計算済み小計' : '型枠総面積'}: <span className="text-xl font-bold text-accent">{calculationResult.total_formwork_area?.toFixed(2) ?? '-'} m²</span>
                            </div>
                            {calculationResult.completion?.status === 'partial' && <div role="status" className="text-xs text-amber-300">
                                {calculationResult.completion.excluded_count || calculationResult.completion.unconfirmed_count
                                    || !calculationResult.completion.calculated_count || currentProject?.calculation_stale_at
                                    ? `未完了：計算済み ${calculationResult.completion.calculated_count}件 / 計算対象外 ${calculationResult.completion.excluded_count}件 / 入力未確認 ${calculationResult.completion.unconfirmed_count}件。原図照合で不足を補い、確認後に再計算してください。`
                                    : `未完了：${calculationResult.completion.calculated_count}件は全部、小計に入っています。残りの確認（拾い漏れ・重複など）は、左の「次にすること」に出ます。`}
                            </div>}
                            {/* 4-6: 「この数字は古い」を **数字のすぐ隣**に出す（2026-08-03）。
                                ヘッダーではなくここに置く理由は2つ:
                                  1. 古いのはこの合計値そのもの。離すと結び付かない
                                  2. すぐ右に内訳書・PDF 等の出力ボタンが並んでいる。
                                     古い数字を出す直前の位置に警告があるのが自然 */}
                            <RecalcBadge />
                            {calculationMode === 'diff' && calculationResult.difference && (
                                <div className="text-zinc-400 text-xs">
                                    差分: <span className="text-red-400">{calculationResult.difference.formwork_area > 0 ? '+' : ''}{calculationResult.difference.formwork_area} m²</span> ({calculationResult.difference.description})
                                </div>
                            )}
                        </>
                    ) : (
                        <div className="flex items-center gap-2">
                            <div className="text-zinc-500 text-xs">
                                未計算 (積算を実行してください)
                            </div>
                            {/* 未計算でもバッジを出す（2026-08-03 段階4 是正）。
                                取込直後は calculationResult が null になり得るのに、
                                旧実装は真側にしか RecalcBadge を置いていなかったため、
                                「図面の取込（部材N件）」という**理由**が画面から消えていた。
                                理由の無い警告は読み飛ばされる、という設計意図の片側が
                                失われていた */}
                            <RecalcBadge />
                        </div>
                    )}

                    {/* 承認（確定）済みの表示。編集を試す前に状態が分かる位置に置く */}
                    {isApproved && (
                        <div
                            title="確定済みです。編集するには承認を取り消してください"
                            className="flex items-center gap-1 rounded border border-green-500/50
                                bg-green-500/10 px-2 py-0.5 text-xs text-green-300"
                        >
                            <span>🔒</span>
                            <span>承認（確定）済み・編集不可</span>
                        </div>
                    )}

                    {/* Import Button (Always Visible) */}
                    <div className="flex items-center gap-1 border-l border-zinc-700 pl-2">
                        <ImportButton />
                    </div>

                    {/* Export Buttons (Always Visible) */}
                    <div className={`border-l border-zinc-700 pl-2 ${toolbarStyles.actions}`}>
                        <span className="text-xs text-zinc-500 mr-2">出力:</span>
                        <a
                            href={`/api/projects/${useProjectStore.getState().currentProject?.id}/export/internal-breakdown`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="bg-accent/80 hover:bg-accent text-white px-2 py-1 rounded text-xs no-underline flex items-center gap-1 font-bold"
                            title="社内フォーマットの内訳書Excelを出力（コア型枠・特殊型枠・補助項目・金物手間）"
                        >
                            {/* 同上。こちらは Excel ファイルが保存される側 */}
                            📑 内訳書Excelを保存
                        </a>
                        {/* 計算根拠報告書（元請へ出す根拠書）。明細も合計も採用値（契約数量）で
                            揃えた文書はこの経路にしかない。下の「PDF」は積算結果レポート
                            （ExportService.export_pdf）で、出所・根拠・承認情報を含まない別文書 */}
                        <a
                            href={`/api/projects/${useProjectStore.getState().currentProject?.id}/export/audit-report`}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="bg-red-900/60 hover:bg-red-900 text-red-100 px-2 py-1 rounded text-xs no-underline flex items-center gap-1 font-bold"
                            title="計算根拠報告書PDFを出力（部材別の提出する数量とその根拠・出所別内訳・承認情報。元請提出用）"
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
                        <div className="text-zinc-500 mb-1">標準モード</div>
                        <div className="flex justify-between">
                            <span>面積:</span>
                            <span>{calculationResult.standard?.total_formwork_area?.toFixed(2)} m²</span>
                        </div>
                    </div>
                    <div>
                        <div className="text-zinc-500 mb-1">実質モード</div>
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
