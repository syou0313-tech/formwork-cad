'use client';

import React, { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import { Plus, FolderOpen, Calendar, ArrowRight, Loader2, Download } from 'lucide-react';
import Link from 'next/link';

interface Project {
    id: string;
    name: string;
    description: string | null;
    created_at: string;
    thumbnail?: string | null;
}

export default function ProjectsPage() {
    const router = useRouter();
    const [projects, setProjects] = useState<Project[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);

    useEffect(() => {
        fetchProjects();
    }, []);

    const fetchProjects = async () => {
        try {
            const res = await fetch(`${process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085'}/api/projects/`);
            if (!res.ok) {
                throw new Error('Failed to fetch projects');
            }
            const data = await res.json();
            setProjects(data);
        } catch (err: any) {
            setError(err.message);
        } finally {
            setLoading(false);
        }
    };

    const handleExport = async (projectId: string, projectName: string) => {
        try {
            const apiUrl = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';
            const res = await fetch(`${apiUrl}/api/export/${projectId}`);

            if (!res.ok) {
                throw new Error('Export failed');
            }

            const blob = await res.blob();
            const url = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `estimation_${projectName}_${new Date().toISOString().slice(0, 10)}.xlsx`;
            document.body.appendChild(a);
            a.click();
            window.URL.revokeObjectURL(url);
            document.body.removeChild(a);
        } catch (err) {
            console.error('Export error:', err);
            alert('エクスポートに失敗しました。');
        }
    };

    const formatDate = (dateString: string) => {
        // Hydration mismatch prevention: Ensure consistent formatting
        const date = new Date(dateString);
        return date.toLocaleString('ja-JP', {
            year: 'numeric',
            month: 'long',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit'
        });
    };

    return (
        <main className="min-h-screen bg-slate-50 p-8 pt-32">
            <div className="max-w-6xl mx-auto">
                <div className="flex items-center justify-between mb-8">
                    <div>
                        <h1 className="text-3xl font-bold text-slate-900">プロジェクト一覧</h1>
                        <p className="text-slate-500 mt-2">過去の積算プロジェクトを管理・編集します</p>
                    </div>
                    <Link
                        href="/"
                        className="flex items-center gap-2 px-6 py-3 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition shadow-sm font-medium"
                    >
                        <Plus className="w-5 h-5" />
                        新規プロジェクト作成
                    </Link>
                </div>

                {loading ? (
                    <div className="flex justify-center items-center h-64">
                        <Loader2 className="w-10 h-10 text-blue-500 animate-spin" />
                    </div>
                ) : error ? (
                    <div className="bg-red-50 p-4 rounded-lg text-red-600 border border-red-200">
                        プロジェクトの取得に失敗しました: {error}
                    </div>
                ) : projects.length === 0 ? (
                    <div className="bg-white rounded-xl shadow-sm border border-slate-200 p-12 text-center">
                        <div className="w-16 h-16 bg-slate-100 rounded-full flex items-center justify-center mx-auto mb-4">
                            <FolderOpen className="w-8 h-8 text-slate-400" />
                        </div>
                        <h3 className="text-xl font-medium text-slate-900 mb-2">プロジェクトがありません</h3>
                        <p className="text-slate-500 mb-6">新しい図面をアップロードして、最初のプロジェクトを作成しましょう。</p>
                        <Link
                            href="/"
                            className="inline-flex items-center gap-2 px-6 py-2 bg-slate-900 text-white rounded-lg hover:bg-slate-800 transition"
                        >
                            <Plus className="w-4 h-4" />
                            作成する
                        </Link>
                    </div>
                ) : (
                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
                        {projects.map((project) => (
                            <div key={project.id} className="bg-white rounded-xl shadow-sm border border-slate-200 p-6 hover:shadow-md transition-shadow group">
                                <div className="flex items-start justify-between mb-4">
                                    <div className="w-full h-32 bg-gray-100 rounded-lg overflow-hidden mb-3 border border-gray-100 relative group-hover:border-blue-200 transition-colors">
                                        {project.thumbnail ? (
                                            <img
                                                src={project.thumbnail}
                                                alt={project.name}
                                                className="w-full h-full object-cover"
                                            />
                                        ) : (
                                            <div className="w-full h-full flex items-center justify-center text-blue-200">
                                                <FolderOpen className="w-12 h-12 opacity-50" />
                                            </div>
                                        )}
                                    </div>
                                    {/* ID Badge removed or moved */}
                                </div>

                                <h3 className="text-xl font-bold text-slate-900 mb-2 line-clamp-1">
                                    {project.name}
                                </h3>
                                <p className="text-slate-500 text-sm mb-4 line-clamp-2 h-10">
                                    {project.description || "説明なし"}
                                </p>

                                <div className="flex items-center gap-2 text-xs text-slate-400 mb-6">
                                    <Calendar className="w-4 h-4" />
                                    {formatDate(project.created_at)}
                                </div>

                                <div className="flex gap-2">
                                    <Link
                                        href={`/projects/${project.id}/cad`}
                                        className="flex-1 flex items-center justify-center gap-2 py-2.5 border border-slate-200 rounded-lg text-slate-600 font-medium hover:bg-slate-50 hover:border-slate-300 transition-colors"
                                    >
                                        開く
                                        <ArrowRight className="w-4 h-4" />
                                    </Link>
                                    <button
                                        onClick={() => handleExport(project.id, project.name)}
                                        className="flex items-center justify-center gap-2 px-4 py-2.5 bg-green-50 text-green-700 border border-green-200 rounded-lg font-medium hover:bg-green-100 hover:border-green-300 transition-colors"
                                        title="Excel見積書を出力"
                                    >
                                        <Download className="w-4 h-4" />
                                    </button>
                                </div>
                            </div>
                        ))}
                    </div>
                )}
            </div>
        </main>
    );
}
