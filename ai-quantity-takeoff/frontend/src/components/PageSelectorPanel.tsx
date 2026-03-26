/**
 * ページ選択パネル
 * 
 * PDFの各ページをサムネイル表示し、積算対象ページの選択を行うコンポーネント
 */

'use client';

import React, { useState, useEffect, useCallback } from 'react';

interface PageInfo {
    page_num: number;
    page_type: string;
    floor: string | null;
    estimation_value: string | null;
    priority: number;
    priority_name: string;
    is_estimation_target: boolean;
}

interface PageAnalysisResult {
    total_pages: number;
    scanned_pages: number;
    estimation_pages: PageInfo[];
    all_pages: PageInfo[];
    summary: {
        estimation_target_count: number;
        by_type: Record<string, number>;
    };
}

interface PageSelectorPanelProps {
    /** プロジェクトID */
    projectId: string;
    /** PDF図面ID（オプション） */
    drawingId?: string;
    /** 選択されたページ番号の配列 */
    selectedPages?: number[];
    /** ページ選択変更時のコールバック */
    onSelectionChange?: (pages: number[]) => void;
    /** ページクリック時のコールバック */
    onPageClick?: (pageNum: number) => void;
    /** パネルを閉じる時のコールバック */
    onClose?: () => void;
    /** 最小化表示かどうか */
    minimized?: boolean;
}

/**
 * ページタイプの日本語ラベル
 */
const PAGE_TYPE_LABELS: Record<string, string> = {
    plan_floor: '伏図',
    section: '断面図',
    member_list: '部材リスト',
    foundation: '基礎伏図',
    elevation: '立面図',
    detail: '詳細図',
    cover: '表紙',
    other: 'その他'
};

/**
 * 優先度に応じたバッジカラー
 */
const PRIORITY_COLORS: Record<string, string> = {
    CRITICAL: 'bg-red-600',
    HIGH: 'bg-orange-500',
    MEDIUM: 'bg-yellow-500',
    LOW: 'bg-blue-500',
    SKIP: 'bg-gray-500'
};

export default function PageSelectorPanel({
    projectId,
    drawingId,
    selectedPages: initialSelectedPages = [],
    onSelectionChange,
    onPageClick,
    onClose,
    minimized = false
}: PageSelectorPanelProps) {
    const [pageData, setPageData] = useState<PageAnalysisResult | null>(null);
    const [selectedPages, setSelectedPages] = useState<Set<number>>(new Set(initialSelectedPages));
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [filter, setFilter] = useState<'all' | 'estimation'>('estimation');
    const [isMinimized, setIsMinimized] = useState(minimized);

    // PDFパスを取得（仮実装: 実際はdrawingIdからパスを取得）
    const getPdfPath = useCallback(async (): Promise<string | null> => {
        try {
            const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';
            const response = await fetch(`${apiBase}/api/projects/${projectId}`);
            if (!response.ok) return null;

            const project = await response.json();
            // プロジェクトの最初の図面を取得（簡易実装）
            if (project.drawings && project.drawings.length > 0) {
                return project.drawings[0].file_path;
            }
            return null;
        } catch {
            return null;
        }
    }, [projectId]);

    // ページ分析を実行
    const analyzePages = useCallback(async () => {
        setLoading(true);
        setError(null);

        try {
            const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

            // PDFパスを取得
            const pdfPath = await getPdfPath();
            if (!pdfPath) {
                // PDFがない場合はモックデータを表示
                setPageData({
                    total_pages: 0,
                    scanned_pages: 0,
                    estimation_pages: [],
                    all_pages: [],
                    summary: {
                        estimation_target_count: 0,
                        by_type: {}
                    }
                });
                return;
            }

            const response = await fetch(`${apiBase}/api/pages/analyze-path?pdf_path=${encodeURIComponent(pdfPath)}&quick_scan=true`, {
                method: 'POST'
            });

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }

            const result: PageAnalysisResult = await response.json();
            setPageData(result);

            // 積算対象ページを自動選択
            const estimationPages = result.estimation_pages.map(p => p.page_num);
            setSelectedPages(new Set(estimationPages));
            onSelectionChange?.(estimationPages);

        } catch (err) {
            console.error('ページ分析エラー:', err);
            setError(err instanceof Error ? err.message : 'ページ分析に失敗しました');
        } finally {
            setLoading(false);
        }
    }, [getPdfPath, onSelectionChange]);

    // 初期ロード
    useEffect(() => {
        analyzePages();
    }, [analyzePages]);

    // ページ選択切り替え
    const togglePage = (pageNum: number) => {
        const newSelected = new Set(selectedPages);
        if (newSelected.has(pageNum)) {
            newSelected.delete(pageNum);
        } else {
            newSelected.add(pageNum);
        }
        setSelectedPages(newSelected);
        onSelectionChange?.(Array.from(newSelected));
    };

    // 全選択/全解除
    const toggleAll = () => {
        if (!pageData) return;

        const displayedPages = filter === 'estimation'
            ? pageData.estimation_pages
            : pageData.all_pages;

        const allPageNums = displayedPages.map(p => p.page_num);
        const allSelected = allPageNums.every(p => selectedPages.has(p));

        if (allSelected) {
            setSelectedPages(new Set());
            onSelectionChange?.([]);
        } else {
            setSelectedPages(new Set(allPageNums));
            onSelectionChange?.(allPageNums);
        }
    };

    // 最小化表示
    if (isMinimized) {
        return (
            <div
                className="fixed bottom-4 right-4 bg-gray-800 rounded-lg shadow-lg p-3 cursor-pointer hover:bg-gray-700 transition-colors"
                onClick={() => setIsMinimized(false)}
            >
                <div className="flex items-center gap-2 text-white">
                    <span className="text-lg">📄</span>
                    <span className="font-medium">
                        ページ選択 ({selectedPages.size}件)
                    </span>
                    <span className="text-gray-400">▲</span>
                </div>
            </div>
        );
    }

    return (
        <div className="bg-gray-800 rounded-lg shadow-lg p-4 w-80 max-h-[80vh] overflow-hidden flex flex-col">
            {/* ヘッダー */}
            <div className="flex items-center justify-between mb-3">
                <h3 className="text-white font-semibold flex items-center gap-2">
                    <span>📄</span>
                    ページ選択
                </h3>
                <div className="flex items-center gap-2">
                    <button
                        onClick={() => setIsMinimized(true)}
                        className="text-gray-400 hover:text-white text-sm"
                        title="最小化"
                    >
                        ▼
                    </button>
                    {onClose && (
                        <button
                            onClick={onClose}
                            className="text-gray-400 hover:text-red-400 text-lg"
                            title="閉じる"
                        >
                            ×
                        </button>
                    )}
                </div>
            </div>

            {/* サマリー */}
            {pageData && (
                <div className="bg-gray-700 rounded p-2 mb-3 text-sm text-gray-300">
                    <div className="flex justify-between">
                        <span>総ページ数:</span>
                        <span className="text-white">{pageData.total_pages}</span>
                    </div>
                    <div className="flex justify-between">
                        <span>積算対象:</span>
                        <span className="text-green-400">{pageData.summary.estimation_target_count}</span>
                    </div>
                    <div className="flex justify-between">
                        <span>選択中:</span>
                        <span className="text-blue-400">{selectedPages.size}</span>
                    </div>
                </div>
            )}

            {/* フィルター */}
            <div className="flex gap-2 mb-3">
                <button
                    onClick={() => setFilter('estimation')}
                    className={`flex-1 py-1 px-2 rounded text-sm ${filter === 'estimation'
                            ? 'bg-blue-600 text-white'
                            : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                        }`}
                >
                    積算対象のみ
                </button>
                <button
                    onClick={() => setFilter('all')}
                    className={`flex-1 py-1 px-2 rounded text-sm ${filter === 'all'
                            ? 'bg-blue-600 text-white'
                            : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                        }`}
                >
                    全ページ
                </button>
            </div>

            {/* 全選択/全解除 */}
            <button
                onClick={toggleAll}
                className="w-full py-1 mb-3 bg-gray-700 text-gray-300 rounded hover:bg-gray-600 text-sm"
            >
                {filter === 'estimation'
                    ? (selectedPages.size === pageData?.estimation_pages.length ? '全解除' : '全選択')
                    : (selectedPages.size === pageData?.all_pages.length ? '全解除' : '全選択')
                }
            </button>

            {/* ローディング/エラー */}
            {loading && (
                <div className="text-center text-gray-400 py-8">
                    <div className="animate-spin inline-block w-6 h-6 border-2 border-gray-600 border-t-blue-500 rounded-full mb-2"></div>
                    <p>ページを分析中...</p>
                </div>
            )}

            {error && (
                <div className="bg-red-900/50 text-red-300 p-3 rounded mb-3 text-sm">
                    {error}
                    <button
                        onClick={analyzePages}
                        className="ml-2 text-blue-400 hover:underline"
                    >
                        再試行
                    </button>
                </div>
            )}

            {/* ページリスト */}
            {pageData && !loading && (
                <div className="flex-1 overflow-y-auto space-y-2">
                    {(filter === 'estimation' ? pageData.estimation_pages : pageData.all_pages).map((page) => (
                        <div
                            key={page.page_num}
                            className={`flex items-center gap-2 p-2 rounded cursor-pointer transition-colors ${selectedPages.has(page.page_num)
                                    ? 'bg-blue-600/30 border border-blue-500'
                                    : 'bg-gray-700 hover:bg-gray-600'
                                }`}
                            onClick={() => {
                                togglePage(page.page_num);
                                onPageClick?.(page.page_num);
                            }}
                        >
                            {/* チェックボックス */}
                            <input
                                type="checkbox"
                                checked={selectedPages.has(page.page_num)}
                                onChange={() => togglePage(page.page_num)}
                                className="w-4 h-4 rounded border-gray-600"
                            />

                            {/* ページ番号 */}
                            <div className="w-8 text-center text-white font-mono text-sm">
                                {page.page_num + 1}
                            </div>

                            {/* タイプ */}
                            <div className="flex-1">
                                <div className="text-white text-sm">
                                    {PAGE_TYPE_LABELS[page.page_type] || page.page_type}
                                </div>
                                {page.floor && (
                                    <div className="text-gray-400 text-xs">
                                        {page.floor}
                                    </div>
                                )}
                            </div>

                            {/* 優先度バッジ */}
                            <span className={`px-2 py-0.5 rounded text-xs text-white ${PRIORITY_COLORS[page.priority_name] || 'bg-gray-500'}`}>
                                {page.priority_name === 'CRITICAL' ? '重要' :
                                    page.priority_name === 'HIGH' ? '高' :
                                        page.priority_name === 'MEDIUM' ? '中' :
                                            page.priority_name === 'LOW' ? '低' : 'スキップ'}
                            </span>
                        </div>
                    ))}

                    {(filter === 'estimation' ? pageData.estimation_pages : pageData.all_pages).length === 0 && (
                        <div className="text-center text-gray-400 py-8">
                            <p className="text-2xl mb-2">📭</p>
                            <p>ページがありません</p>
                            <p className="text-sm mt-1">PDFをアップロードしてください</p>
                        </div>
                    )}
                </div>
            )}

            {/* ページタイプ凡例 */}
            {pageData && pageData.summary.by_type && Object.keys(pageData.summary.by_type).length > 0 && (
                <div className="mt-3 pt-3 border-t border-gray-700">
                    <p className="text-gray-400 text-xs mb-2">ページタイプ別</p>
                    <div className="flex flex-wrap gap-2">
                        {Object.entries(pageData.summary.by_type).map(([type, count]) => (
                            <span
                                key={type}
                                className="bg-gray-700 text-gray-300 px-2 py-0.5 rounded text-xs"
                            >
                                {PAGE_TYPE_LABELS[type] || type}: {count}
                            </span>
                        ))}
                    </div>
                </div>
            )}
        </div>
    );
}
