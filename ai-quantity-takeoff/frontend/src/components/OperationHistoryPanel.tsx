/**
 * OperationHistoryPanel - 操作ログ・履歴表示パネル
 * 
 * 機能:
 * - 操作履歴の記録と表示
 * - フィルター機能 (操作種別)
 * - 履歴のクリア
 * - タイムスタンプ表示
 */

'use client';

import React, { useState, useEffect } from 'react';
import { History, Filter, Trash2, Clock } from 'lucide-react';

export type OperationType =
    | 'create'
    | 'update'
    | 'delete'
    | 'import'
    | 'export'
    | 'calculate'
    | 'calibrate'
    | 'measure'
    | 'other';

export interface OperationLog {
    id: string;
    type: OperationType;
    description: string;
    timestamp: Date;
    user?: string;
    details?: Record<string, any>;
}

interface OperationHistoryPanelProps {
    /** 操作ログのリスト */
    logs: OperationLog[];
    /** ログ追加時のコールバック */
    onAddLog?: (log: Omit<OperationLog, 'id' | 'timestamp'>) => void;
    /** ログクリア時のコールバック */
    onClearLogs?: () => void;
    /** パネルを閉じる時のコールバック */
    onClose?: () => void;
}

// 操作種別のラベル
const OPERATION_TYPE_LABELS: Record<OperationType, string> = {
    create: '作成',
    update: '更新',
    delete: '削除',
    import: 'インポート',
    export: 'エクスポート',
    calculate: '計算',
    calibrate: 'キャリブレーション',
    measure: '測定',
    other: 'その他'
};

// 操作種別のアイコン
const OPERATION_TYPE_ICONS: Record<OperationType, string> = {
    create: '➕',
    update: '✏️',
    delete: '🗑️',
    import: '📥',
    export: '📤',
    calculate: '🧮',
    calibrate: '📏',
    measure: '📐',
    other: '📝'
};

// 操作種別の色
const OPERATION_TYPE_COLORS: Record<OperationType, string> = {
    create: 'bg-green-100 text-green-700 border-green-200',
    update: 'bg-blue-100 text-blue-700 border-blue-200',
    delete: 'bg-red-100 text-red-700 border-red-200',
    import: 'bg-purple-100 text-purple-700 border-purple-200',
    export: 'bg-indigo-100 text-indigo-700 border-indigo-200',
    calculate: 'bg-yellow-100 text-yellow-700 border-yellow-200',
    calibrate: 'bg-cyan-100 text-cyan-700 border-cyan-200',
    measure: 'bg-pink-100 text-pink-700 border-pink-200',
    other: 'bg-gray-100 text-gray-700 border-gray-200'
};

// 相対時間表示
const formatRelativeTime = (date: Date): string => {
    const now = new Date();
    const diffMs = now.getTime() - date.getTime();
    const diffSec = Math.floor(diffMs / 1000);
    const diffMin = Math.floor(diffSec / 60);
    const diffHour = Math.floor(diffMin / 60);
    const diffDay = Math.floor(diffHour / 24);

    if (diffSec < 60) return `${diffSec}秒前`;
    if (diffMin < 60) return `${diffMin}分前`;
    if (diffHour < 24) return `${diffHour}時間前`;
    if (diffDay < 7) return `${diffDay}日前`;

    return date.toLocaleDateString('ja-JP');
};

export const OperationHistoryPanel: React.FC<OperationHistoryPanelProps> = ({
    logs,
    onAddLog,
    onClearLogs,
    onClose,
}) => {
    const [filterType, setFilterType] = useState<OperationType | 'all'>('all');
    const [showFilter, setShowFilter] = useState(false);

    // フィルター適用
    const filteredLogs = filterType === 'all'
        ? logs
        : logs.filter(log => log.type === filterType);

    // ログクリア確認
    const handleClearLogs = () => {
        if (confirm('すべての操作履歴を削除しますか?')) {
            onClearLogs?.();
        }
    };

    return (
        <div className="absolute top-20 right-4 z-20 bg-white rounded-lg shadow-xl border border-gray-200 w-96 flex flex-col max-h-[600px]">
            {/* ヘッダー */}
            <div className="p-3 border-b border-gray-200 flex justify-between items-center bg-gray-50 rounded-t-lg">
                <div className="flex items-center gap-2 font-semibold text-gray-700">
                    <History className="w-4 h-4" />
                    <span>操作履歴</span>
                    <span className="text-xs text-gray-500">({filteredLogs.length}件)</span>
                </div>
                <div className="flex gap-1">
                    <button
                        onClick={() => setShowFilter(!showFilter)}
                        className={`p-1 rounded hover:bg-gray-200 ${showFilter || filterType !== 'all'
                                ? 'text-blue-600'
                                : 'text-gray-600'
                            }`}
                        title="フィルター"
                    >
                        <Filter className="w-4 h-4" />
                    </button>
                    {logs.length > 0 && (
                        <button
                            onClick={handleClearLogs}
                            className="p-1 text-gray-600 hover:text-red-500 rounded hover:bg-gray-200"
                            title="履歴をクリア"
                        >
                            <Trash2 className="w-4 h-4" />
                        </button>
                    )}
                    {onClose && (
                        <button
                            onClick={onClose}
                            className="p-1 text-gray-600 hover:text-red-500 rounded hover:bg-gray-200"
                            title="閉じる"
                        >
                            ×
                        </button>
                    )}
                </div>
            </div>

            {/* フィルター */}
            {showFilter && (
                <div className="p-3 border-b border-gray-200 bg-gray-50">
                    <label className="block text-xs text-gray-600 mb-2">操作種別でフィルター</label>
                    <select
                        value={filterType}
                        onChange={(e) => setFilterType(e.target.value as OperationType | 'all')}
                        className="w-full px-3 py-2 text-sm border border-gray-300 rounded focus:outline-none focus:border-blue-500"
                    >
                        <option value="all">すべて</option>
                        {Object.entries(OPERATION_TYPE_LABELS).map(([type, label]) => (
                            <option key={type} value={type}>
                                {OPERATION_TYPE_ICONS[type as OperationType]} {label}
                            </option>
                        ))}
                    </select>
                </div>
            )}

            {/* ログリスト */}
            <div className="flex-1 overflow-y-auto p-3">
                {filteredLogs.length === 0 ? (
                    <div className="text-center py-8">
                        <History className="w-12 h-12 text-gray-300 mx-auto mb-2" />
                        <p className="text-gray-500 text-sm">操作履歴がありません</p>
                    </div>
                ) : (
                    <div className="space-y-2">
                        {filteredLogs.map((log) => (
                            <div
                                key={log.id}
                                className="p-3 bg-gray-50 rounded border border-gray-200 hover:bg-gray-100 transition-colors"
                            >
                                {/* ヘッダー */}
                                <div className="flex items-start justify-between mb-2">
                                    <div className="flex items-center gap-2">
                                        <span
                                            className={`px-2 py-1 rounded text-xs font-medium border ${OPERATION_TYPE_COLORS[log.type]
                                                }`}
                                        >
                                            {OPERATION_TYPE_ICONS[log.type]} {OPERATION_TYPE_LABELS[log.type]}
                                        </span>
                                    </div>
                                    <div className="flex items-center gap-1 text-xs text-gray-500">
                                        <Clock className="w-3 h-3" />
                                        <span>{formatRelativeTime(log.timestamp)}</span>
                                    </div>
                                </div>

                                {/* 説明 */}
                                <p className="text-sm text-gray-700 mb-1">{log.description}</p>

                                {/* 詳細 */}
                                {log.details && Object.keys(log.details).length > 0 && (
                                    <div className="mt-2 p-2 bg-white rounded border border-gray-200">
                                        <details className="text-xs">
                                            <summary className="cursor-pointer text-gray-600 hover:text-gray-800">
                                                詳細を表示
                                            </summary>
                                            <div className="mt-2 space-y-1">
                                                {Object.entries(log.details).map(([key, value]) => (
                                                    <div key={key} className="flex justify-between">
                                                        <span className="text-gray-500">{key}:</span>
                                                        <span className="text-gray-700 font-mono">
                                                            {typeof value === 'object'
                                                                ? JSON.stringify(value)
                                                                : String(value)}
                                                        </span>
                                                    </div>
                                                ))}
                                            </div>
                                        </details>
                                    </div>
                                )}

                                {/* ユーザー */}
                                {log.user && (
                                    <div className="mt-2 text-xs text-gray-500">
                                        👤 {log.user}
                                    </div>
                                )}

                                {/* タイムスタンプ */}
                                <div className="mt-1 text-xs text-gray-400">
                                    {log.timestamp.toLocaleString('ja-JP')}
                                </div>
                            </div>
                        ))}
                    </div>
                )}
            </div>

            {/* フッター */}
            <div className="p-3 bg-gray-50 border-t border-gray-200 rounded-b-lg">
                <p className="text-xs text-gray-500">
                    💡 操作履歴は自動的に記録されます
                </p>
            </div>
        </div>
    );
};

export default OperationHistoryPanel;
