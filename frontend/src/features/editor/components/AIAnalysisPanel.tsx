import React, { useState, useEffect, useCallback } from 'react';
import { useProjectStore } from '@/store/useProjectStore';

interface AIAnalysisPanelProps {
    onClose: () => void;
}

interface OperationLog {
    id: string;
    action_type: string;
    target_name: string | null;
    ai_instruction: string | null;
    created_at: string;
}

interface PreviewResponse {
    success: boolean;
    confirmation_token?: string;
    action_type?: string;
    target_name?: string;
    field?: string;
    old_value?: string;
    new_value?: string;
    description: string;
    expires_at?: string;
}

export const AIAnalysisPanel: React.FC<AIAnalysisPanelProps> = ({ onClose }) => {
    const { currentProject } = useProjectStore();
    const projectId = currentProject?.id;
    const [instructions, setInstructions] = useState("C1の高さを3mに変更して");
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [result, setResult] = useState<{ success: boolean; message: string } | null>(null);

    // 2段階フロー: プレビュー結果
    const [preview, setPreview] = useState<PreviewResponse | null>(null);
    const [showConfirm, setShowConfirm] = useState(false);

    // 操作履歴
    const [showHistory, setShowHistory] = useState(false);
    const [history, setHistory] = useState<OperationLog[]>([]);

    // 履歴取得
    const fetchHistory = useCallback(async () => {
        if (!projectId) return;
        try {
            const res = await fetch(`/api/operation-logs?project_id=${projectId}`, {
                credentials: 'include'
            });
            if (res.ok) {
                setHistory(await res.json());
            }
        } catch {
            console.error('履歴取得エラー');
        }
    }, [projectId]);

    useEffect(() => {
        if (showHistory) fetchHistory();
    }, [showHistory, projectId, fetchHistory]);

    // ステップ1: プレビュー取得
    const handlePreview = async () => {
        if (!projectId) return;

        setLoading(true);
        setError(null);
        setResult(null);

        try {
            const res = await fetch(`/api/ai-agent/preview?project_id=${projectId}`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include',
                body: JSON.stringify({ instruction: instructions }),
            });

            const data: PreviewResponse = await res.json();

            if (data.success && data.confirmation_token) {
                setPreview(data);
                setShowConfirm(true);
            } else {
                setError(data.description);
            }
        } catch {
            setError('プレビュー取得に失敗しました');
        } finally {
            setLoading(false);
        }
    };

    // ステップ2: 確認後に実行（トークン付き）
    const handleExecute = async () => {
        if (!preview?.confirmation_token) return;

        setLoading(true);
        setShowConfirm(false);

        try {
            const res = await fetch('/api/ai-agent/execute', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include',
                body: JSON.stringify({ confirmation_token: preview.confirmation_token }),
            });

            const data = await res.json();

            if (data.success) {
                setResult({ success: true, message: data.message });
                fetchHistory();
            } else {
                setError(data.message || data.detail);
            }
        } catch {
            setError('実行に失敗しました');
        } finally {
            setLoading(false);
            setPreview(null);
        }
    };

    // キャンセル
    const handleCancel = () => {
        setShowConfirm(false);
        setPreview(null);
    };

    // 元に戻す
    const handleUndo = async () => {
        if (!projectId) return;

        try {
            const res = await fetch(`/api/operation-logs/undo?project_id=${projectId}`, {
                method: 'POST',
                credentials: 'include',
            });
            const data = await res.json();
            if (data.success) {
                setResult({ success: true, message: data.message });
                fetchHistory();
            } else {
                setError(data.message);
            }
        } catch {
            setError('元に戻すに失敗しました');
        }
    };

    return (
        <div className="absolute top-16 right-4 w-[420px] bg-gray-900 border border-gray-700 shadow-xl rounded-lg p-4 text-white z-50 max-h-[80vh] overflow-y-auto">
            {/* ヘッダー */}
            <div className="flex justify-between items-center mb-4">
                <h2 className="text-xl font-bold text-teal-400">🤖 AI窓口エージェント</h2>
                <button onClick={onClose} className="text-gray-400 hover:text-white text-xl">✕</button>
            </div>

            {/* ツールバー */}
            <div className="flex gap-2 mb-4">
                <button
                    onClick={() => setShowHistory(!showHistory)}
                    className={`px-3 py-1.5 rounded text-sm font-medium ${showHistory ? 'bg-teal-600' : 'bg-gray-700 hover:bg-gray-600'}`}
                >
                    📜 履歴
                </button>
                <button
                    onClick={handleUndo}
                    className="px-3 py-1.5 bg-gray-700 hover:bg-orange-600 rounded text-sm font-medium"
                >
                    ↩️ 元に戻す
                </button>
            </div>

            {/* 操作履歴 */}
            {showHistory && (
                <div className="mb-4 p-3 bg-gray-800 rounded border border-gray-600 max-h-40 overflow-y-auto">
                    <h3 className="text-sm font-bold text-gray-300 mb-2">操作履歴</h3>
                    {history.length === 0 ? (
                        <div className="text-sm text-gray-500">履歴がありません</div>
                    ) : (
                        <div className="space-y-2">
                            {history.map((log) => (
                                <div key={log.id} className="text-xs p-2 bg-gray-700 rounded">
                                    <div className="flex justify-between">
                                        <span className="text-teal-300">{log.action_type}</span>
                                        <span className="text-gray-400">
                                            {new Date(log.created_at).toLocaleString('ja-JP')}
                                        </span>
                                    </div>
                                    <div className="text-gray-300 mt-1">
                                        {log.target_name && `${log.target_name}: `}
                                        {log.ai_instruction || '手動操作'}
                                    </div>
                                </div>
                            ))}
                        </div>
                    )}
                </div>
            )}

            {/* 安全機構の説明 */}
            <div className="mb-4 p-3 bg-blue-900/30 border border-blue-500 rounded">
                <div className="flex items-center gap-2 text-blue-300 font-bold text-sm">
                    <span>🛡️</span>
                    <span>安全機構: 2段階確認</span>
                </div>
                <div className="text-xs text-blue-200 mt-1">
                    変更は必ず確認画面を経由します。スナップショットで復元も可能。
                </div>
            </div>

            {/* 指示入力 */}
            <div className="mb-4">
                <label className="block text-sm text-gray-400 mb-1">AIへの指示</label>
                <textarea
                    className="w-full h-20 bg-gray-800 border border-gray-600 rounded p-2 text-sm focus:border-teal-500 focus:outline-none"
                    value={instructions}
                    onChange={(e) => setInstructions(e.target.value)}
                    placeholder="例: C1の高さを3mに変更して"
                />
            </div>

            {/* 実行ボタン */}
            <button
                onClick={handlePreview}
                disabled={loading}
                className={`w-full py-2.5 rounded font-bold transition-all ${loading
                    ? "bg-gray-600 cursor-not-allowed"
                    : "bg-gradient-to-r from-teal-500 to-blue-500 hover:from-teal-400 hover:to-blue-400"
                    }`}
            >
                {loading ? "解析中..." : "🔍 プレビュー"}
            </button>

            {/* 確認モーダル（プログラム強制） */}
            {showConfirm && preview && (
                <div className="fixed inset-0 bg-black/70 flex items-center justify-center z-[100]">
                    <div className="bg-gray-800 border-2 border-amber-500 rounded-lg p-6 max-w-md shadow-2xl">
                        <h3 className="text-lg font-bold text-amber-400 mb-4 flex items-center gap-2">
                            <span>⚠️</span>
                            <span>実行確認（必須）</span>
                        </h3>

                        <p className="text-white mb-4">{preview.description}</p>

                        {preview.old_value && preview.new_value && (
                            <div className="bg-gray-900 p-3 rounded mb-4 font-mono text-sm border border-gray-600">
                                <div className="text-red-400">- {preview.field}: {preview.old_value}</div>
                                <div className="text-green-400">+ {preview.field}: {preview.new_value}</div>
                            </div>
                        )}

                        <div className="text-xs text-gray-400 mb-4">
                            ✅ 実行前にスナップショットが作成されます<br />
                            ✅ 「元に戻す」で復元可能です
                        </div>

                        <p className="text-gray-300 mb-4 font-bold">よろしいですか？</p>

                        <div className="flex gap-3">
                            <button
                                onClick={handleExecute}
                                className="flex-1 py-2.5 bg-teal-600 hover:bg-teal-500 rounded font-bold"
                            >
                                ✅ はい、実行
                            </button>
                            <button
                                onClick={handleCancel}
                                className="flex-1 py-2.5 bg-gray-600 hover:bg-gray-500 rounded font-bold"
                            >
                                ❌ いいえ
                            </button>
                        </div>
                    </div>
                </div>
            )}

            {/* エラー表示 */}
            {error && (
                <div className="mt-4 p-3 bg-red-900/50 border border-red-500 rounded text-red-200 text-sm">
                    ❌ {error}
                </div>
            )}

            {/* 結果表示 */}
            {result && (
                <div className="mt-4 p-3 bg-green-900/30 border border-green-500 rounded">
                    <div className="font-bold text-green-400 mb-1">✅ 実行完了</div>
                    <div className="text-sm text-gray-300">{result.message}</div>
                </div>
            )}

            {/* 使い方 */}
            <div className="mt-4 pt-4 border-t border-gray-700 text-xs text-gray-400">
                <div className="font-bold mb-1">使い方</div>
                <ul className="list-disc pl-4 space-y-1">
                    <li>「C1の高さを3mに変更して」→ 部材編集</li>
                    <li>「元に戻して」→ 直前操作を取り消し</li>
                    <li>「1階だけ積算して」→ 部分計算</li>
                </ul>
            </div>
        </div>
    );
};
