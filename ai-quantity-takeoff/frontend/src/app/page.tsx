'use client';

import React, { useState, useEffect } from 'react';
import { Upload, FileText, CheckCircle, AlertCircle, Loader2, X, Info, Zap, TrendingUp, Shield, FolderOpen, Calendar, ChevronRight } from 'lucide-react';
import { useRouter } from 'next/navigation';

interface FileWithPreview {
    file: File;
    preview?: string;
}

interface Project {
    id: string;
    name: string;
    description: string | null;
    created_at: string;
    updated_at: string;
    thumbnail: string | null;
}

export default function Home() {
    const [files, setFiles] = useState<FileWithPreview[]>([]);
    const [isAnalyzing, setIsAnalyzing] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [showOpening, setShowOpening] = useState(true);
    const [projects, setProjects] = useState<Project[]>([]);
    const [isLoadingProjects, setIsLoadingProjects] = useState(true);
    const router = useRouter();

    // オープニングアニメーション（3秒後に自動で消える）
    useEffect(() => {
        const timer = setTimeout(() => {
            setShowOpening(false);
        }, 3000);
        return () => clearTimeout(timer);
    }, []);

    // プロジェクト一覧を取得
    useEffect(() => {
        const fetchProjects = async () => {
            try {
                const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';
                const res = await fetch(`${apiBase}/api/projects/`);
                if (res.ok) {
                    const data = await res.json();
                    setProjects(data);
                }
            } catch (err) {
                console.error('プロジェクト一覧の取得に失敗:', err);
            } finally {
                setIsLoadingProjects(false);
            }
        };
        fetchProjects();
    }, []);

    const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        if (e.target.files && e.target.files.length > 0) {
            const selectedFiles = Array.from(e.target.files).map(file => ({
                file,
                preview: undefined
            }));
            setFiles(prev => [...prev, ...selectedFiles]);
            setError(null);
        }
    };

    const removeFile = (index: number) => {
        setFiles(prev => prev.filter((_, i) => i !== index));
    };

    const handleCreateProject = async () => {
        if (files.length === 0) {
            setError('最低1枚の図面が必要です');
            return;
        }

        setIsAnalyzing(true);
        setError(null);

        try {
            const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

            // 1. プロジェクト作成
            const projectRes = await fetch(`${apiBase}/api/projects/`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({
                    name: `プロジェクト ${new Date().toLocaleDateString('ja-JP')}`,
                    description: "AI自動生成プロジェクト",
                })
            });

            if (!projectRes.ok) {
                throw new Error('プロジェクト作成に失敗しました');
            }

            const project = await projectRes.json();
            const projectId = project.id;

            console.log('✅ プロジェクト作成完了:', projectId);

            // 2. 図面を一括アップロード
            const formData = new FormData();
            files.forEach(({ file }) => {
                formData.append('files', file);
            });


            console.log(`📤 ${files.length}件の図面をアップロード中...`);

            // タイムアウト設定（5分）
            const controller = new AbortController();
            const timeoutId = setTimeout(() => controller.abort(), 300000); // 5分

            try {
                const uploadRes = await fetch(`${apiBase}/api/projects/${projectId}/drawings/batch-upload`, {
                    method: 'POST',
                    body: formData,
                    signal: controller.signal
                });

                clearTimeout(timeoutId);

                if (!uploadRes.ok) {
                    const errorData = await uploadRes.json();
                    throw new Error(errorData.detail || '図面のアップロードに失敗しました');
                }

                const uploadResult = await uploadRes.json();
                console.log('✅ アップロード完了:', uploadResult);
                console.log('📊 検出された図面種類:', uploadResult.drawing_types);

                // 3. CADページへ遷移
                router.push(`/projects/${projectId}/cad`);

            } catch (fetchError: any) {
                clearTimeout(timeoutId);

                if (fetchError.name === 'AbortError') {
                    throw new Error('処理がタイムアウトしました（5分以上）。PDFのページ数が多すぎる可能性があります。');
                }
                throw fetchError;
            }

        } catch (err: any) {
            console.error('❌ エラー:', err);
            setError(err.message || 'エラーが発生しました');
        } finally {
            setIsAnalyzing(false);
        }
    };

    // オープニング画面
    if (showOpening) {
        return (
            <div className="fixed inset-0 bg-gradient-to-br from-slate-900 via-blue-900 to-slate-900 flex items-center justify-center z-50 overflow-hidden">
                {/* 背景アニメーション */}
                <div className="absolute inset-0 opacity-20">
                    <div className="absolute top-1/4 left-1/4 w-96 h-96 bg-blue-500 rounded-full filter blur-3xl animate-pulse"></div>
                    <div className="absolute bottom-1/4 right-1/4 w-96 h-96 bg-cyan-500 rounded-full filter blur-3xl animate-pulse delay-1000"></div>
                </div>

                {/* メインコンテンツ */}
                <div className="relative z-10 text-center animate-in fade-in slide-in-from-bottom-8 duration-1000">
                    {/* アイコン */}
                    <div className="mb-8 relative">
                        <div className="w-32 h-32 mx-auto bg-gradient-to-br from-blue-400 to-cyan-400 rounded-2xl flex items-center justify-center shadow-2xl transform hover:scale-110 transition-transform duration-500">
                            <Zap className="w-16 h-16 text-white" strokeWidth={2.5} />
                        </div>
                        <div className="absolute -top-2 -right-2 w-8 h-8 bg-yellow-400 rounded-full animate-ping"></div>
                    </div>

                    {/* タイトル */}
                    <h1 className="text-6xl font-black text-white mb-4 tracking-tight">
                        型枠積算CAD
                    </h1>
                    <p className="text-2xl text-blue-200 font-semibold mb-8">
                        Professional Formwork Estimation System
                    </p>

                    {/* 特徴 */}
                    <div className="flex gap-8 justify-center text-white">
                        <div className="flex items-center gap-2">
                            <TrendingUp className="w-6 h-6 text-green-400" />
                            <span className="font-semibold">高速AI解析</span>
                        </div>
                        <div className="flex items-center gap-2">
                            <Shield className="w-6 h-6 text-blue-400" />
                            <span className="font-semibold">高精度計算</span>
                        </div>
                        <div className="flex items-center gap-2">
                            <Zap className="w-6 h-6 text-yellow-400" />
                            <span className="font-semibold">自動統合</span>
                        </div>
                    </div>

                    {/* ローディングバー */}
                    <div className="mt-12 w-64 mx-auto">
                        <div className="h-1 bg-slate-700 rounded-full overflow-hidden">
                            <div className="h-full bg-gradient-to-r from-blue-400 to-cyan-400 animate-loading-bar"></div>
                        </div>
                    </div>
                </div>

                <style jsx>{`
                    @keyframes loading-bar {
                        0% { width: 0%; }
                        100% { width: 100%; }
                    }
                    .animate-loading-bar {
                        animation: loading-bar 3s ease-in-out;
                    }
                `}</style>
            </div>
        );
    }

    // メイン画面
    return (
        <main className="min-h-screen bg-gradient-to-br from-slate-900 via-slate-800 to-slate-900 p-8">
            {/* ヘッダー */}
            <div className="max-w-7xl mx-auto mb-8">
                <div className="flex items-center justify-between">
                    <div className="flex items-center gap-4">
                        <div className="w-16 h-16 bg-gradient-to-br from-blue-500 to-cyan-500 rounded-xl flex items-center justify-center shadow-lg">
                            <Zap className="w-8 h-8 text-white" strokeWidth={2.5} />
                        </div>
                        <div>
                            <h1 className="text-3xl font-black text-white tracking-tight">型枠積算CAD</h1>
                            <p className="text-blue-300 text-sm font-semibold">Professional Formwork Estimation</p>
                        </div>
                    </div>
                </div>
            </div>

            {/* メインコンテンツ */}
            <div className="max-w-4xl mx-auto">
                <div className="bg-slate-800/50 backdrop-blur-xl p-8 rounded-2xl shadow-2xl border border-slate-700">
                    <div className="mb-8">
                        <h2 className="text-2xl font-bold text-white mb-2">新規プロジェクト作成</h2>
                        <p className="text-slate-300">建築図面をアップロードして、AI解析を開始します</p>
                    </div>

                    {/* アップロードエリア */}
                    <div className="mb-6">
                        <label className="block text-sm font-semibold text-slate-200 mb-3">
                            建築図面 <span className="text-blue-400">（意匠図・構造図など）</span>
                        </label>

                        <div className="p-10 border-2 border-dashed border-blue-500/50 rounded-xl bg-gradient-to-br from-blue-900/20 to-cyan-900/20 hover:from-blue-900/30 hover:to-cyan-900/30 transition-all mb-4 group">
                            <Upload className="w-14 h-14 text-blue-400 mb-4 mx-auto group-hover:scale-110 transition-transform" />
                            <input
                                type="file"
                                accept=".pdf,.png,.jpg,.jpeg"
                                onChange={handleFileChange}
                                className="hidden"
                                id="file-upload"
                                multiple
                            />
                            <label
                                htmlFor="file-upload"
                                className="cursor-pointer bg-gradient-to-r from-blue-600 to-cyan-600 hover:from-blue-700 hover:to-cyan-700 text-white px-8 py-3 rounded-lg transition-all block w-fit mx-auto font-bold shadow-lg hover:shadow-xl transform hover:scale-105"
                            >
                                図面を選択（複数可）
                            </label>
                            <p className="text-xs text-slate-400 mt-4 text-center">PDF, PNG, JPG形式 | 複数選択可能</p>
                        </div>

                        {/* AI説明 */}
                        <div className="p-4 bg-blue-900/30 rounded-lg border border-blue-500/30 mb-4">
                            <div className="flex items-start gap-3">
                                <Info className="w-5 h-5 text-blue-400 mt-0.5 flex-shrink-0" />
                                <div className="text-sm text-blue-200">
                                    <p className="font-semibold mb-1">AI自動判別機能</p>
                                    <p className="text-blue-300">アップロードされた図面の種類（意匠図・構造図・設備図）はAIが自動的に判別します。</p>
                                </div>
                            </div>
                        </div>

                        {/* ファイル一覧 */}
                        {files.length > 0 && (
                            <div className="space-y-2">
                                <p className="text-sm font-semibold text-slate-200 mb-3">
                                    選択された図面: <span className="text-blue-400">{files.length}件</span>
                                </p>
                                {files.map((item, index) => (
                                    <div
                                        key={index}
                                        className="flex items-center justify-between bg-slate-700/50 p-4 rounded-lg border border-slate-600 hover:border-blue-500/50 transition-all"
                                    >
                                        <div className="flex items-center gap-3 flex-1">
                                            <div className="bg-blue-600/20 p-2 rounded-lg">
                                                <FileText className="w-5 h-5 text-blue-400" />
                                            </div>
                                            <div className="flex-1 min-w-0">
                                                <p className="font-medium text-white truncate">
                                                    {item.file.name}
                                                </p>
                                                <p className="text-xs text-slate-400">
                                                    {(item.file.size / 1024 / 1024).toFixed(2)} MB
                                                </p>
                                            </div>
                                        </div>
                                        <button
                                            onClick={() => removeFile(index)}
                                            className="text-red-400 hover:text-red-300 hover:bg-red-900/20 p-2 rounded-lg transition-all"
                                            aria-label={`${item.file.name}を削除`}
                                        >
                                            <X className="w-5 h-5" />
                                        </button>
                                    </div>
                                ))}
                            </div>
                        )}
                    </div>

                    {error && (
                        <div className="mb-4 p-4 bg-red-900/50 text-red-200 rounded-lg flex items-center gap-2 border border-red-500/50">
                            <AlertCircle className="w-5 h-5 flex-shrink-0" />
                            <span>{error}</span>
                        </div>
                    )}

                    {/* アクションボタン */}
                    <button
                        onClick={handleCreateProject}
                        disabled={files.length === 0 || isAnalyzing}
                        className={`w-full py-5 rounded-xl font-bold text-xl flex items-center justify-center gap-3 transition-all transform
                            ${files.length === 0 || isAnalyzing
                                ? 'bg-slate-700 cursor-not-allowed text-slate-500'
                                : 'bg-gradient-to-r from-blue-600 via-cyan-600 to-blue-600 text-white hover:from-blue-700 hover:via-cyan-700 hover:to-blue-700 shadow-2xl hover:shadow-blue-500/50 hover:scale-105'
                            }
                        `}
                    >
                        {isAnalyzing ? (
                            <>
                                <Loader2 className="animate-spin w-7 h-7" />
                                AI解析中...
                            </>
                        ) : (
                            <>
                                <Zap className="w-7 h-7" />
                                プロジェクト作成 & AI解析開始
                            </>
                        )}
                    </button>
                </div>

                {/* プロジェクト一覧 */}
                <div className="mt-8 bg-slate-800/50 backdrop-blur-xl p-8 rounded-2xl shadow-2xl border border-slate-700">
                    <div className="mb-6">
                        <div className="flex items-center gap-3">
                            <FolderOpen className="w-6 h-6 text-blue-400" />
                            <h2 className="text-2xl font-bold text-white">プロジェクト一覧</h2>
                        </div>
                        <p className="text-slate-300 mt-1">既存のプロジェクトをクリックして編集</p>
                    </div>

                    {isLoadingProjects ? (
                        <div className="flex items-center justify-center py-12">
                            <Loader2 className="w-8 h-8 text-blue-400 animate-spin" />
                            <span className="ml-3 text-slate-300">読み込み中...</span>
                        </div>
                    ) : projects.length === 0 ? (
                        <div className="text-center py-12">
                            <FolderOpen className="w-16 h-16 text-slate-600 mx-auto mb-4" />
                            <p className="text-slate-400 text-lg">プロジェクトがありません</p>
                            <p className="text-slate-500 text-sm mt-2">上のフォームから新しいプロジェクトを作成してください</p>
                        </div>
                    ) : (
                        <div className="grid gap-4">
                            {projects.map((project) => (
                                <button
                                    key={project.id}
                                    onClick={() => router.push(`/projects/${project.id}/cad`)}
                                    className="w-full p-4 bg-slate-700/50 hover:bg-slate-600/50 rounded-xl border border-slate-600 hover:border-blue-500/50 transition-all group text-left"
                                >
                                    <div className="flex items-center gap-4">
                                        {/* サムネイル */}
                                        <div className="w-16 h-16 bg-slate-600 rounded-lg flex items-center justify-center overflow-hidden flex-shrink-0">
                                            {project.thumbnail ? (
                                                <img
                                                    src={project.thumbnail}
                                                    alt={project.name}
                                                    className="w-full h-full object-cover"
                                                />
                                            ) : (
                                                <FileText className="w-8 h-8 text-slate-400" />
                                            )}
                                        </div>

                                        {/* プロジェクト情報 */}
                                        <div className="flex-1 min-w-0">
                                            <h3 className="text-lg font-semibold text-white truncate group-hover:text-blue-400 transition-colors">
                                                {project.name}
                                            </h3>
                                            <div className="flex items-center gap-2 text-sm text-slate-400 mt-1">
                                                <Calendar className="w-4 h-4" />
                                                <span>
                                                    {new Date(project.created_at).toLocaleDateString('ja-JP', {
                                                        year: 'numeric',
                                                        month: 'long',
                                                        day: 'numeric'
                                                    })}
                                                </span>
                                            </div>
                                            {project.description && (
                                                <p className="text-sm text-slate-500 mt-1 truncate">
                                                    {project.description}
                                                </p>
                                            )}
                                        </div>

                                        {/* 矢印 */}
                                        <ChevronRight className="w-6 h-6 text-slate-500 group-hover:text-blue-400 group-hover:translate-x-1 transition-all flex-shrink-0" />
                                    </div>
                                </button>
                            ))}
                        </div>
                    )}
                </div>
            </div>
        </main>
    );
}
