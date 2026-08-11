import React, { useState, useEffect, useCallback } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { operationLogsApi, aiAgentApi, apiErrorMessage } from '@/services/api';
import { formatApiError } from '@/constants/errorMessages';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';

interface AIAnalysisPanelProps {
    onClose: () => void;
}

// 1画面に出す履歴の件数。旧実装は limit を渡さず既定20件・ページングも無かったため
// 21件目以降が到達不能だった。当面は上限を引き上げて到達できる範囲を広げる
// （本格的なページングは別途）。
const HISTORY_LIMIT = 200;

/** 監査ログの時刻表示（2026-08-03 段階4 是正）
 *
 * created_at は timestamp without time zone で、DB の TimeZone は Etc/UTC
 * ＝値は naive な UTC。API はタイムゾーン情報なしの ISO 文字列で返すため、
 * `new Date(s)` に素で渡すとブラウザがローカル（JST）として解釈し、
 * 表示が実時刻より9時間前になる。UTC と明示してから現地時刻へ直す。
 */
function formatLogTime(raw: string): string {
    const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(raw);
    const d = new Date(hasZone ? raw : `${raw}Z`);
    return Number.isNaN(d.getTime()) ? raw : d.toLocaleString('ja-JP');
}

interface OperationLog {
    id: string;
    action_type: string;
    target_table: string;
    target_name: string | null;
    // 2026-08-03 段階4 是正: API は前から user_email / old_value / new_value を
    // 返していたのに、この画面の型が受け取っていなかった（＝捨てていた）。
    // 「誰が・いくつからいくつへ直したか」が監査ログの目的そのもの。
    user_email: string | null;
    old_value: Record<string, unknown> | null;
    new_value: Record<string, unknown> | null;
    ai_instruction: string | null;
    created_at: string;
}

/** 監査ログの操作種別を日本語にする（生の英大文字を業務画面に出さない） */
const ACTION_LABELS_JA: Record<string, string> = {
    INSERT: '追加', CREATE: '追加', UPDATE: '変更', DELETE: '削除',
    UNDO: '取り消し', AUTO_ADJUST: '自動追随', RESTORE: '復元', IMPORT: '取込',
    APPROVE: '承認', REVOKE_APPROVAL: '承認取消', SETTINGS_UPDATE: '案件設定の変更',
    AUX_OVERRIDE: '補助項目の上書き', AUX_OVERRIDE_CLEAR: '補助項目の上書き解除',
};

const FIELD_LABELS_JA: Record<string, string> = {
    name: '名称', type: '種別', width: '幅', depth: '奥行', height: '高さ',
    pos_x: 'X', pos_y: 'Y', pos_z: 'Z',
    formwork_type: '型枠区分', location_type: '部位区分',
    is_confirmed: '確認済み', is_locked: 'ロック', is_deleted: '削除',
    needs_review: '要確認', review_reason: '要確認の理由', properties: '詳細属性',
    status: '状態', safety_factor: '安全率', edge_face_policy: '小口の扱い',
    embedded_hardware: '打込み金物',
};

/** 変更前後の値から「何を いくつから いくつへ」の行を作る
 *
 * old_value / new_value は監査対象列の全体スナップショットなので、
 * **変わった列だけ**を出す（全部並べると読めない）。
 */
function describeChanges(
    oldValue: Record<string, unknown> | null,
    newValue: Record<string, unknown> | null,
): string[] {
    const show = (v: unknown) =>
        v === null || v === undefined || v === ''
            ? '(未設定)'
            : typeof v === 'object' ? JSON.stringify(v) : String(v);

    if (oldValue && newValue) {
        return Object.keys({ ...oldValue, ...newValue })
            .filter(k => show(oldValue[k]) !== show(newValue[k]))
            .map(k => `${FIELD_LABELS_JA[k] ?? k}: ${show(oldValue[k])} → ${show(newValue[k])}`);
    }
    if (newValue) {
        return Object.entries(newValue)
            .filter(([, v]) => v !== null && v !== undefined && v !== '')
            .map(([k, v]) => `${FIELD_LABELS_JA[k] ?? k}: ${show(v)}`);
    }
    if (oldValue) {
        return Object.entries(oldValue)
            .filter(([, v]) => v !== null && v !== undefined && v !== '')
            .map(([k, v]) => `${FIELD_LABELS_JA[k] ?? k}（削除前）: ${show(v)}`);
    }
    return [];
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
    // Esc で閉じる（2026-08-11 UX検査）
    useEscapeToClose(onClose);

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
    // 2026-08-03 段階4 是正: 旧実装は catch で console.error するだけで state を
    // 空のまま残していた。結果、500 でも 404（他組織）でも画面表示は
    // 『履歴がありません』になり、バックエンドで潰した沈黙をフロントが作り直していた。
    const [historyError, setHistoryError] = useState<string | null>(null);
    const fetchHistory = useCallback(async () => {
        if (!projectId) return;
        try {
            setHistory(await operationLogsApi.list<OperationLog[]>(projectId, HISTORY_LIMIT));
            setHistoryError(null);
        } catch (e) {
            setHistory([]);
            setHistoryError(formatApiError(e));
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
            const data = await aiAgentApi.preview<PreviewResponse>(projectId, instructions);

            if (data.success && data.confirmation_token) {
                setPreview(data);
                setShowConfirm(true);
            } else {
                setError(data.description);
            }
        } catch (err) {
            setError(apiErrorMessage(err, 'プレビュー取得に失敗しました'));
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
            const data = await aiAgentApi.execute<{ success: boolean; message: string }>(
                preview.confirmation_token
            );

            if (data.success) {
                setResult({ success: true, message: data.message });
                fetchHistory();
            } else {
                setError(data.message);
            }
        } catch (err) {
            setError(apiErrorMessage(err, '実行に失敗しました'));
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
            const data = await operationLogsApi.undo<{ success: boolean; message: string }>(projectId);
            if (data.success) {
                setResult({ success: true, message: data.message });
                fetchHistory();
            } else {
                setError(data.message);
            }
        } catch (err) {
            setError(apiErrorMessage(err, '元に戻すに失敗しました'));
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
                    <h3 className="text-sm font-bold text-gray-300 mb-2">
                        操作履歴（新しい順・最大 {HISTORY_LIMIT} 件）
                    </h3>
                    {historyError ? (
                        <div className="text-sm text-red-300">
                            履歴を取得できませんでした: {historyError}
                        </div>
                    ) : history.length === 0 ? (
                        <div className="text-sm text-gray-500">履歴がありません</div>
                    ) : (
                        <div className="space-y-2">
                            {history.map((log) => {
                                const changes = describeChanges(log.old_value, log.new_value);
                                return (
                                    <div key={log.id} className="text-xs p-2 bg-gray-700 rounded">
                                        <div className="flex justify-between gap-2">
                                            <span className="text-teal-300">
                                                {ACTION_LABELS_JA[log.action_type] ?? log.action_type}
                                                {log.target_name ? `: ${log.target_name}` : ''}
                                            </span>
                                            <span className="text-gray-400 shrink-0">
                                                {formatLogTime(log.created_at)}
                                            </span>
                                        </div>
                                        {/* 誰が直したか。監査ログの中心なので必ず出す */}
                                        <div className="text-gray-400 mt-0.5">
                                            操作者: {log.user_email || '(不明)'}
                                        </div>
                                        {/* いくつから いくつへ */}
                                        {changes.length > 0 && (
                                            <ul className="text-gray-200 mt-1 space-y-0.5">
                                                {changes.map((c, i) => (
                                                    <li key={i} className="font-mono">{c}</li>
                                                ))}
                                            </ul>
                                        )}
                                        {log.ai_instruction && (
                                            <div className="text-gray-400 mt-1">
                                                指示: {log.ai_instruction}
                                            </div>
                                        )}
                                    </div>
                                );
                            })}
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
