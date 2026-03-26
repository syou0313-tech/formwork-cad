'use client';

import React, { useRef, useState } from 'react';
import { Upload, FileText } from 'lucide-react';

interface CSVImportButtonProps {
    projectId: string;
    onSuccess: () => void;
}

export default function CSVImportButton({ projectId, onSuccess }: CSVImportButtonProps) {
    const fileInputRef = useRef<HTMLInputElement>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [result, setResult] = useState<any>(null);

    const handleFileSelect = async (e: React.ChangeEvent<HTMLInputElement>) => {
        const file = e.target.files?.[0];
        if (!file) return;

        setLoading(true);
        setError(null);
        setResult(null);

        try {
            const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

            const formData = new FormData();
            formData.append('file', file);

            const response = await fetch(`${apiBase}/api/projects/${projectId}/members/import-csv`, {
                method: 'POST',
                body: formData
            });

            if (!response.ok) {
                const errorData = await response.json();
                throw new Error(errorData.detail || 'CSVインポートに失敗しました');
            }

            const importResult = await response.json();
            console.log('✅ CSVインポート完了:', importResult);

            setResult(importResult);

            // 成功時のコールバック
            if (importResult.success_count > 0) {
                setTimeout(() => {
                    onSuccess();
                    setResult(null);
                }, 2000);
            }

        } catch (err: any) {
            console.error('❌ エラー:', err);
            setError(err.message || 'エラーが発生しました');
        } finally {
            setLoading(false);
            // ファイル選択をリセット
            if (fileInputRef.current) {
                fileInputRef.current.value = '';
            }
        }
    };

    return (
        <div className="relative">
            <input
                ref={fileInputRef}
                type="file"
                accept=".csv"
                onChange={handleFileSelect}
                className="hidden"
                id="csv-import"
            />
            <label
                htmlFor="csv-import"
                className={`
                    inline-flex items-center gap-2 px-4 py-2 rounded-lg font-semibold text-sm
                    transition-all cursor-pointer
                    ${loading
                        ? 'bg-slate-600 text-slate-400 cursor-not-allowed'
                        : 'bg-green-600 text-white hover:bg-green-700'
                    }
                `}
            >
                {loading ? (
                    <>
                        <div className="w-4 h-4 border-2 border-white border-t-transparent rounded-full animate-spin" />
                        インポート中...
                    </>
                ) : (
                    <>
                        <Upload className="w-4 h-4" />
                        CSVインポート
                    </>
                )}
            </label>

            {/* 結果表示 */}
            {result && (
                <div className="absolute top-full mt-2 right-0 w-80 bg-slate-800 rounded-lg shadow-xl p-4 border border-slate-700 z-50">
                    <div className="flex items-start gap-3">
                        <FileText className="w-5 h-5 text-green-400 flex-shrink-0 mt-0.5" />
                        <div className="flex-1">
                            <h4 className="font-semibold text-white mb-2">インポート結果</h4>
                            <div className="space-y-1 text-sm">
                                <div className="flex justify-between">
                                    <span className="text-slate-400">総行数:</span>
                                    <span className="text-white">{result.total_rows}行</span>
                                </div>
                                <div className="flex justify-between">
                                    <span className="text-slate-400">成功:</span>
                                    <span className="text-green-400">{result.success_count}件</span>
                                </div>
                                {result.error_count > 0 && (
                                    <div className="flex justify-between">
                                        <span className="text-slate-400">エラー:</span>
                                        <span className="text-red-400">{result.error_count}件</span>
                                    </div>
                                )}
                            </div>
                            {result.errors && result.errors.length > 0 && (
                                <div className="mt-3 p-2 bg-red-900/30 rounded text-xs text-red-300 max-h-32 overflow-y-auto">
                                    {result.errors.map((err: string, idx: number) => (
                                        <div key={idx}>{err}</div>
                                    ))}
                                </div>
                            )}
                        </div>
                    </div>
                </div>
            )}

            {/* エラー表示 */}
            {error && (
                <div className="absolute top-full mt-2 right-0 w-80 bg-red-900/50 rounded-lg shadow-xl p-4 border border-red-500/50 z-50">
                    <p className="text-red-200 text-sm">{error}</p>
                </div>
            )}
        </div>
    );
}
