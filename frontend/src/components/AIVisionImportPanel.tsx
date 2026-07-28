
/**
 * AI Vision Import Panel
 * Phase 6: PDF/Image Upload & Pipeline Trigger
 */
'use client';

import React, { useState, useRef, useEffect } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { toast } from 'sonner';
import { projectsApi, spatialCalcApi } from '@/services/api';

interface AIVisionImportPanelProps {
    onClose: () => void;
}

export const AIVisionImportPanel: React.FC<AIVisionImportPanelProps> = ({ onClose }) => {
    const { currentProject, currentFloorId } = useProjectStore();
    const [file, setFile] = useState<File | null>(null);
    const [loading, setLoading] = useState(false);
    const [useMock, setUseMock] = useState(false);
    // 取込モード: replace=未確定部材を置き換え（自動スナップショット付き） / append=既存を残して追記
    const [importMode, setImportMode] = useState<'replace' | 'append'>('replace');
    // 多ページPDF対応: inspect API でページ数を取得し、解析ページを選択する
    const [pageCount, setPageCount] = useState<number | null>(null);
    const [page, setPage] = useState(1);
    const fileInputRef = useRef<HTMLInputElement>(null);
    // アンマウント後にポーリングを止める（パネルを閉じても裏で走り続ける野良ループ防止）
    const cancelledRef = useRef(false);
    useEffect(() => () => { cancelledRef.current = true; }, []);

    const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
        if (e.target.files && e.target.files[0]) {
            const selected = e.target.files[0];
            setFile(selected);
            setPage(1);
            setPageCount(null);

            // PDF ならページ数を取得（失敗しても取込自体は可能なので黙ってスキップ）
            if (currentProject && currentFloorId && selected.name.toLowerCase().endsWith('.pdf')) {
                try {
                    const info = await projectsApi.inspectImportFile(
                        currentProject.id, currentFloorId, selected
                    );
                    if (info.is_pdf) setPageCount(info.page_count);
                } catch {
                    // inspect 失敗は致命的でない（page=1 のまま取込可能）
                }
            }
        }
    };

    const handleImport = async () => {
        if (!currentProject || !currentFloorId) {
            toast.error('プロジェクトまたは階が選択されていません');
            return;
        }
        if (!file && !useMock) {
            toast.error('ファイルを選択してください');
            return;
        }

        setLoading(true);
        const toastId = toast.loading('AI解析を実行中... (これには時間がかかります)');

        try {
            // Mock mode doesn't strictly need a file, but API expects one.
            // If useMock is true and no file, create a dummy file.
            let uploadFile = file;
            if (useMock && !file) {
                uploadFile = new File(["dummy"], "mock_drawing.pdf", { type: "application/pdf" });
            }

            if (!uploadFile) throw new Error("File is required");

            const result = await projectsApi.importAI(
                currentProject.id,
                currentFloorId,
                uploadFile,
                useMock,
                page,
                importMode
            );

            // Celery 非同期経路（202 + task_id）は完了までポーリングする。
            // 旧実装は 202 応答に存在しない extracted_count を即読みし、解析中でも
            // 「インポート完了: undefined 部材」の成功偽装 toast を出していた。
            // ポーリングは axios 経由（素の fetch は 401 自動リフレッシュ契約を迂回する）
            let extractedCount: number = result.extracted_count ?? 0;
            let warningMessage: string | null = null;
            if (result.task_id) {
                const startedAt = Date.now();
                const TIMEOUT_MS = 10 * 60 * 1000;
                for (;;) {
                    await new Promise(resolve => setTimeout(resolve, 2000));
                    if (cancelledRef.current) {
                        toast.dismiss(toastId);
                        return;
                    }
                    if (Date.now() - startedAt > TIMEOUT_MS) {
                        throw new Error('AI解析がタイムアウトしました。時間をおいて再実行してください');
                    }
                    let task;
                    try {
                        task = await spatialCalcApi.getTaskStatus(result.task_id);
                    } catch {
                        continue;  // 一時的な通信断はリトライ（タイムアウトが上限）
                    }
                    if (task.status === 'COMPLETED') {
                        extractedCount = task.result?.members_created ?? 0;
                        warningMessage = task.result?.warning ?? null;
                        break;
                    }
                    if (task.status === 'FAILED') {
                        throw new Error(task.result?.message || task.error || 'AI解析に失敗しました');
                    }
                }
            }

            // Refresh project data to show new members（toast 集計に必要）
            await useProjectStore.getState().fetchProject(currentProject.id);

            // S1-1: 低確信度部材の件数を集計して CTA toast を出す
            const store = useProjectStore.getState();
            const threshold = store.confidenceThreshold;
            const floor = store.currentProject?.floors.find(f => f.id === currentFloorId);
            const lowConfidenceCount = floor?.members.filter(m => {
                if (m.is_deleted) return false;
                const conf = m.confidence_score ?? m.confidence ?? 1.0;
                return conf < threshold;
            }).length ?? 0;

            if (lowConfidenceCount > 0) {
                toast.success(
                    `インポート完了: ${extractedCount} 部材（確信度 < ${threshold.toFixed(1)} が ${lowConfidenceCount} 件）`,
                    {
                        id: toastId,
                        duration: 10000,
                        action: {
                            label: 'AI検査官モードで確認',
                            onClick: () => {
                                useProjectStore.getState().setAiReviewMode(true);
                            },
                        },
                    }
                );
            } else {
                toast.success(`インポート完了: ${extractedCount} 部材`, { id: toastId });
            }
            if (warningMessage) {
                toast.warning(`寸法検証の注意: ${warningMessage}`, { duration: 10000 });
            }

            onClose();

        } catch (error: any) {
            console.error(error);
            toast.error(`インポート失敗: ${error.response?.data?.detail || error.message}`, { id: toastId });
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="absolute top-16 left-64 w-[400px] bg-gray-900 border border-gray-700 shadow-xl rounded-lg p-5 text-white z-50 animate-fade-in-up">
            {/* Header */}
            <div className="flex justify-between items-center mb-5">
                <div className="flex items-center gap-2">
                    <span className="text-2xl">👁️</span>
                    <h2 className="text-lg font-bold">AI Vision Import</h2>
                </div>
                <button
                    onClick={onClose}
                    disabled={loading}
                    title={loading ? '解析中は閉じられません' : undefined}
                    className="text-gray-400 hover:text-white text-xl disabled:opacity-30 disabled:cursor-not-allowed"
                >✕</button>
            </div>

            {/* Content */}
            <div className="space-y-4">
                <div className="p-3 bg-indigo-900/30 border border-indigo-500/50 rounded text-sm text-indigo-200">
                    PDFまたは画像図面をアップロードして、
                    AIが「アンカー基準」で部材を自動抽出します。
                </div>

                {/* File Drop Area */}
                <div
                    className={`
                        border-2 border-dashed rounded-lg p-6 text-center cursor-pointer transition-colors
                        ${file ? 'border-emerald-500 bg-emerald-900/10' : 'border-gray-600 hover:border-indigo-400 hover:bg-gray-800'}
                    `}
                    onClick={() => fileInputRef.current?.click()}
                >
                    <input
                        type="file"
                        ref={fileInputRef}
                        onChange={handleFileChange}
                        className="hidden"
                        accept=".pdf,.png,.jpg,.jpeg"
                    />
                    {file ? (
                        <div>
                            <div className="text-2xl mb-2">📄</div>
                            <div className="font-bold text-emerald-400">{file.name}</div>
                            <div className="text-xs text-gray-400 mt-1">
                                {(file.size / 1024 / 1024).toFixed(2)} MB
                            </div>
                        </div>
                    ) : (
                        <div>
                            <div className="text-2xl mb-2">📤</div>
                            <div className="text-sm font-medium">クリックしてファイルを選択</div>
                            <div className="text-xs text-gray-500 mt-1">PDF, PNG, JPG (Max 10MB)</div>
                            <div className="text-xs text-gray-500">※ドラッグ&ドロップは未対応</div>
                        </div>
                    )}
                </div>

                {/* PDF ページ選択（多ページ PDF のみ表示・202頁級も指定ページだけ解析） */}
                {pageCount !== null && pageCount > 1 && (
                    <div className="flex items-center gap-2 p-2 bg-gray-800 rounded border border-gray-700">
                        <label htmlFor="pdfPage" className="text-sm text-gray-300 select-none">
                            📑 解析ページ
                        </label>
                        <input
                            type="number"
                            id="pdfPage"
                            min={1}
                            max={pageCount}
                            value={page}
                            onChange={(e) => {
                                const v = parseInt(e.target.value, 10);
                                if (!Number.isNaN(v)) setPage(Math.min(Math.max(v, 1), pageCount));
                            }}
                            className="w-20 px-2 py-1 bg-gray-700 border border-gray-600 rounded text-sm text-white"
                        />
                        <span className="text-xs text-gray-500">/ 全{pageCount}ページ（伏図のページを指定）</span>
                    </div>
                )}

                {/* 取込モード（2026-07-28 フェーズ1-4: 無警告の置き換えを廃止） */}
                <div className="mt-4 p-2 rounded bg-gray-800/70 border border-gray-700 space-y-1.5">
                    <div className="text-xs text-gray-400">取り込み方法</div>
                    <label className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
                        <input type="radio" name="importMode" checked={importMode === 'replace'}
                            onChange={() => setImportMode('replace')} className="mt-1" />
                        <span>
                            置き換え
                            {(() => {
                                const floor = currentProject?.floors.find(f => f.id === currentFloorId);
                                const unconfirmed = floor?.members.filter(
                                    m => !m.is_deleted && !m.is_locked && !m.is_confirmed).length ?? 0;
                                return unconfirmed > 0 ? (
                                    <span className="block text-xs text-amber-400">
                                        ⚠ この階の未確定部材 {unconfirmed} 件が置き換えられます
                                        （確定済み・ロック済みは保持。直前の状態は自動保存され復元できます）
                                    </span>
                                ) : (
                                    <span className="block text-xs text-gray-500">この階に読み取り結果を新規配置します</span>
                                );
                            })()}
                        </span>
                    </label>
                    <label className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
                        <input type="radio" name="importMode" checked={importMode === 'append'}
                            onChange={() => setImportMode('append')} className="mt-1" />
                        <span>
                            追記
                            <span className="block text-xs text-gray-500">
                                既存の部材を残したまま追加します（複数ページから1つの階を組み立てる時）
                            </span>
                        </span>
                    </label>
                </div>

                {/* Mock Mode Toggle */}
                <div className="flex items-center gap-2 mt-4">
                    <input
                        type="checkbox"
                        id="useMock"
                        checked={useMock}
                        onChange={(e) => setUseMock(e.target.checked)}
                        className="w-4 h-4 text-indigo-600 rounded focus:ring-indigo-500 bg-gray-700 border-gray-600"
                    />
                    <label htmlFor="useMock" className="text-sm text-gray-300 select-none cursor-pointer">
                        🧪 デモ用モックモードを使用 (API Key不要)
                    </label>
                </div>

                {/* Action Buttons */}
                <button
                    onClick={handleImport}
                    disabled={loading || (!file && !useMock)}
                    className={`w-full py-3 rounded font-bold text-sm shadow-lg flex items-center justify-center gap-2 transition-all
                        ${loading
                            ? 'bg-gray-600 cursor-not-allowed'
                            : 'bg-indigo-600 hover:bg-indigo-500 hover:shadow-indigo-500/20 hover:-translate-y-0.5'
                        }
                    `}
                >
                    {loading ? (
                        <>
                            <span className="animate-spin h-4 w-4 border-2 border-white border-t-transparent rounded-full"></span>
                            <span>解析中...</span>
                        </>
                    ) : (
                        <>
                            <span>🚀</span>
                            <span>解析開始 (Run Pipeline)</span>
                        </>
                    )}
                </button>
            </div>

            <div className="mt-4 pt-3 border-t border-gray-700 text-xs text-gray-500 flex justify-between">
                <span>Phase 6: Vision Integration</span>
                <span>Gemini 1.5 Pro</span>
            </div>
        </div>
    );
};
