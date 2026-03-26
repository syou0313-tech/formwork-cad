import React, { useState } from 'react';
import { Download, FileText, CheckCircle, AlertTriangle } from 'lucide-react';

interface JACICExportButtonProps {
    projectId: string;
    disabled?: boolean;
}

export default function JACICExportButton({ projectId, disabled = false }: JACICExportButtonProps) {
    const [isExporting, setIsExporting] = useState(false);
    const [exportStatus, setExportStatus] = useState<'idle' | 'success' | 'error'>('idle');
    const [errorMessage, setErrorMessage] = useState<string>('');

    const handleExport = async () => {
        setIsExporting(true);
        setExportStatus('idle');
        setErrorMessage('');

        try {
            // バックエンドのJACICエクスポートAPIを呼び出し
            const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';
            const response = await fetch(`${API_BASE}/api/export/jacic/${projectId}`, {
                method: 'GET',
            });

            if (!response.ok) {
                throw new Error('JACIC形式でのエクスポートに失敗しました');
            }

            // CSVファイルをダウンロード
            const blob = await response.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `jacic_bcs_${projectId}_${new Date().toISOString().slice(0, 10)}.csv`;
            document.body.appendChild(a);
            a.click();
            window.URL.revokeObjectURL(url);
            document.body.removeChild(a);

            setExportStatus('success');
            setTimeout(() => setExportStatus('idle'), 3000);
        } catch (error: any) {
            setExportStatus('error');
            setErrorMessage(error.message || 'エクスポートに失敗しました');
            console.error('JACIC Export Error:', error);
        } finally {
            setIsExporting(false);
        }
    };

    return (
        <div className="space-y-2">
            <button
                onClick={handleExport}
                disabled={disabled || isExporting}
                className="w-full flex items-center justify-center gap-2 px-4 py-3 bg-gradient-to-r from-green-600 to-emerald-600 hover:from-green-700 hover:to-emerald-700 text-white rounded-lg transition-all shadow-md hover:shadow-lg disabled:opacity-50 disabled:cursor-not-allowed"
                title="JACIC BCS.CSV形式でエクスポート"
            >
                {isExporting ? (
                    <>
                        <div className="w-5 h-5 border-2 border-white border-t-transparent rounded-full animate-spin"></div>
                        <span className="font-medium">エクスポート中...</span>
                    </>
                ) : exportStatus === 'success' ? (
                    <>
                        <CheckCircle className="w-5 h-5" />
                        <span className="font-medium">エクスポート完了！</span>
                    </>
                ) : (
                    <>
                        <Download className="w-5 h-5" />
                        <span className="font-medium">JACIC形式でエクスポート</span>
                    </>
                )}
            </button>

            {/* エクスポート情報 */}
            <div className="bg-green-50 p-3 rounded-lg border border-green-200">
                <div className="flex items-start gap-2">
                    <FileText className="w-4 h-4 text-green-600 flex-shrink-0 mt-0.5" />
                    <div className="text-xs text-green-800">
                        <p className="font-semibold mb-1">JACIC BCS.CSV形式</p>
                        <ul className="space-y-0.5 text-green-700">
                            <li>• 既存の積算ソフトと連携可能</li>
                            <li>• Gaia、Cost-Navi、Tetra対応</li>
                            <li>• Shift-JISエンコード</li>
                            <li>• 工種・種別・細別コード自動付与</li>
                        </ul>
                    </div>
                </div>
            </div>

            {/* エラーメッセージ */}
            {exportStatus === 'error' && (
                <div className="bg-red-50 p-3 rounded-lg border border-red-200">
                    <div className="flex items-start gap-2">
                        <AlertTriangle className="w-4 h-4 text-red-600 flex-shrink-0 mt-0.5" />
                        <div className="text-xs text-red-800">
                            <p className="font-semibold">エクスポートエラー</p>
                            <p className="mt-1">{errorMessage}</p>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
