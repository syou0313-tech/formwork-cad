/**
 * 官公庁フォーマット出力パネル
 * 国土交通省様式でExcel帳票をダウンロード
 */
'use client';

import { notifyApiError } from '@/constants/errorMessages';
import React, { useState } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { toast } from 'sonner';
import { mlitExportApi } from '@/services/api';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';

interface MLITExportPanelProps {
    onClose: () => void;
}

export const MLITExportPanel: React.FC<MLITExportPanelProps> = ({ onClose }) => {
    // Esc で閉じる（2026-08-11 UX検査: 11モーダル中1つしか対応していなかった）
    useEscapeToClose(onClose);

    const { currentProject } = useProjectStore();
    const projectId = currentProject?.id;
    const [loading, setLoading] = useState<string | null>(null);

    const reportTypes = [
        {
            id: 'summary',
            name: '数量集計表（総括）',
            description: '部材種別ごとの型枠・コンクリート合計',
            icon: '📊',
        },
        {
            id: 'detail',
            name: '符号別数量表（詳細）',
            description: '各部材の寸法と数量一覧',
            icon: '📋',
        },
        {
            id: 'floor',
            name: '階別集計表',
            description: '階ごとの型枠・コンクリート集計',
            icon: '🏢',
        },
    ];

    const handleExport = async (reportType: string) => {
        if (!projectId) {
            toast.error('プロジェクトが選択されていません');
            return;
        }

        setLoading(reportType);

        try {
            // ファイル名は Content-Disposition から取得（RFC 5987 の UTF-8 エンコード対応）
            const { blob, filename } = await mlitExportApi.download(projectId, reportType);

            // ダウンロード処理
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = filename;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            window.URL.revokeObjectURL(url);

            toast.success(`${filename} をダウンロードしました`);
        } catch (error) {
            notifyApiError(error, { fallback: 'エクスポートに失敗しました' });
            console.error(error);
        } finally {
            setLoading(null);
        }
    };

    return (
        <div className="absolute top-16 right-4 w-[380px] bg-gray-900 border border-gray-700 shadow-xl rounded-lg p-4 text-white z-50">
            {/* ヘッダー */}
            <div className="flex justify-between items-center mb-4">
                <h2 className="text-xl font-bold text-amber-400">🏛️ 官公庁フォーマット</h2>
                <button onClick={onClose} className="text-gray-400 hover:text-white text-xl">✕</button>
            </div>

            {/* 説明 */}
            <div className="mb-4 p-3 bg-blue-900/30 border border-blue-500 rounded">
                <div className="text-sm text-blue-200">
                    国土交通省の数量表を参考にしたExcelファイルを出力します。
                    提出前に、数量の確認状態と提出先の指定様式を照合してください。
                </div>
            </div>

            {/* レポート種別 */}
            <div className="space-y-3">
                {reportTypes.map((report) => (
                    <button
                        key={report.id}
                        onClick={() => handleExport(report.id)}
                        disabled={loading !== null}
                        className={`w-full p-4 rounded-lg border transition-all text-left ${loading === report.id
                                ? 'bg-amber-600/30 border-amber-500'
                                : 'bg-gray-800 border-gray-600 hover:border-amber-500 hover:bg-gray-700'
                            }`}
                    >
                        <div className="flex items-center gap-3">
                            <span className="text-2xl">{report.icon}</span>
                            <div className="flex-1">
                                <div className="font-bold text-white">
                                    {loading === report.id ? '出力中...' : report.name}
                                </div>
                                <div className="text-sm text-gray-400">{report.description}</div>
                            </div>
                            <span className="text-gray-500">📥</span>
                        </div>
                    </button>
                ))}
            </div>

            {/* フッター */}
            <div className="mt-4 pt-4 border-t border-gray-700 text-xs text-gray-400">
                <div className="flex items-center gap-2">
                    <span>✅</span>
                    <span>JIS Z 8401準拠の数値丸め処理適用済み</span>
                </div>
            </div>
        </div>
    );
};
