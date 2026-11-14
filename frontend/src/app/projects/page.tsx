'use client';

/**
 * プロジェクト一覧ページ
 * 
 * 積算の鬼の視点で設計:
 * - パッと見て分かる現場名
 * - 階数・部材数・型枠面積
 * - 計算状況（未計算/済み）
 * - 削除機能
 */
import { notifyApiError } from '@/constants/errorMessages';
import { TERMS } from '@/constants/terms';
import { useEffect, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { projectsApi, type DrawingCoverageCompletion } from '@/services/api';
import { useAuthStore } from '@/store/useAuthStore';
import { toast } from 'sonner';

interface Project {
    id: string;
    name: string;
    description?: string;
    created_at: string;
    updated_at?: string;
    floor_count?: number;
    member_count?: number;
    total_formwork_area?: number | null;
    total_concrete_volume?: number | null;
    calculation_status?: 'not_calculated' | 'calculated' | 'outdated' | 'partial';
    completion?: { status: 'complete' | 'partial'; calculated_count: number; excluded_count: number; unconfirmed_count: number; drawing_coverage?: DrawingCoverageCompletion };
    // 要再計算の根拠（2026-08-03 段階4-6）。
    // 'outdated' は projects.calculation_stale_at が入っていることと同義。
    // 旧実装は存在しない列（members.is_dirty）を見ていたため**常に「計算済み」**だった
    calculation_stale_at?: string | null;
    calculation_stale_reason?: string | null;
    // 拾いの基準（2026-08-10 P0）。design=設計図（構造寸法）＝組向け／shop=施工図＝職人向け
    quantity_basis?: 'design' | 'shop';
    related_project_id?: string | null;
}

export default function ProjectsPage() {
    const router = useRouter();
    const { user, checkAuth } = useAuthStore();
    const [projects, setProjects] = useState<Project[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [isCreating, setIsCreating] = useState(false);
    const [newProjectName, setNewProjectName] = useState('');
    // 拾いの基準。既定=設計図（見積の入口は設計図しか無い段階が普通のため）
    const [newProjectBasis, setNewProjectBasis] = useState<'design' | 'shop'>('design');
    const [deletingId, setDeletingId] = useState<string | null>(null);
    const [confirmDelete, setConfirmDelete] = useState<{ id: string, name: string } | null>(null);

    useEffect(() => {
        loadProjects();
        checkAuth();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    const loadProjects = async () => {
        try {
            setLoading(true);
            const res = await projectsApi.list();
            setProjects(res.data.projects);
            setError(null);
        } catch (err) {
            console.error('Failed to load projects', err);
            setError('プロジェクトの読み込みに失敗しました');
        } finally {
            setLoading(false);
        }
    };

    const handleCreateProject = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!newProjectName.trim()) return;

        try {
            setIsCreating(true);
            const res = await projectsApi.create({
                name: newProjectName, quantity_basis: newProjectBasis,
            });
            const newProject = res.data;
            toast.success('プロジェクトを作成しました');
            router.push(`/projects/${newProject.id}`);
        } catch (err) {
            console.error('Failed to create project', err);
            // setError は一覧を消して差し替えるので使わない（作成の失敗で一覧が見えなくなる・通知が二重になる）
            notifyApiError(err, { fallback: 'プロジェクトの作成に失敗しました' });
            setIsCreating(false);
        }
    };

    const handleDeleteClick = (projectId: string, projectName: string, e: React.MouseEvent) => {
        e.preventDefault();
        e.stopPropagation();
        setConfirmDelete({ id: projectId, name: projectName });
    };

    const handleDeleteConfirm = async () => {
        if (!confirmDelete) return;

        console.log('Deleting project:', confirmDelete.id);

        try {
            setDeletingId(confirmDelete.id);
            await projectsApi.delete(confirmDelete.id);
            console.log('Delete successful');
            setProjects(projects.filter(p => p.id !== confirmDelete.id));
            toast.success(`「${confirmDelete.name}」を削除しました`);
        } catch (err) {
            console.error('Failed to delete project', err);
            notifyApiError(err, { fallback: 'プロジェクトの削除に失敗しました' });
        } finally {
            setDeletingId(null);
            setConfirmDelete(null);
        }
    };

    const handleDeleteCancel = () => {
        setConfirmDelete(null);
    };

    // 計算状況のラベル
    // 「要再計算」は理由付きで出す。理由の無い警告は読み飛ばされ、
    // 結局そのまま出力される（＝バッジがあっても沈黙と同じになる）
    const getStatusBadge = (status?: string, reason?: string | null, since?: string | null) => {
        switch (status) {
            case 'calculated':
                return <span className="px-2 py-0.5 text-xs rounded whitespace-nowrap bg-emerald-600/30 text-emerald-400 border border-emerald-500/50">✓ 計算済み</span>;
            case 'partial':
                return <span className="px-2 py-0.5 text-xs rounded whitespace-nowrap bg-amber-600/30 text-amber-400 border border-amber-500/50">未確定・一部計算</span>;
            case 'outdated':
                return <span
                    title={`${reason ?? '計算の未完了'}${since ? `（${new Date(since).toLocaleString('ja-JP')}）` : ''}。${TERMS.staleDescription}`}
                    className="px-2 py-0.5 text-xs rounded whitespace-nowrap bg-amber-600/30 text-amber-400 border border-amber-500/50">⚠ {TERMS.stale}</span>;
            default:
                return <span className="px-2 py-0.5 text-xs rounded whitespace-nowrap bg-gray-600/30 text-gray-400 border border-gray-500/50">未計算</span>;
        }
    };

    // 面積のフォーマット
    const formatArea = (area?: number | null) => {
        if (area == null || !Number.isFinite(area)) return '—';
        return area.toFixed(2) + ' m²';
    };

    // 体積のフォーマット
    const formatVolume = (vol?: number | null) => {
        if (vol == null || !Number.isFinite(vol)) return '—';
        return vol.toFixed(3) + ' m³';
    };

    return (
        <div className="min-h-screen p-8 bg-[#0a0a0f]">
            <header className="mb-8 flex justify-between items-center max-w-6xl mx-auto">
                <div>
                    <h1 className="text-3xl font-bold bg-gradient-to-r from-blue-500 to-amber-500 bg-clip-text text-transparent">
                        📋 現場一覧
                    </h1>
                    <p className="text-gray-400 mt-2">
                        積算の鬼: パッと見て分かる現場管理
                    </p>
                </div>
                <div className="flex items-center gap-4">
                    <span className="text-sm text-gray-500">
                        {projects.length} 現場
                    </span>
                    {user && ['owner', 'admin'].includes(user.role.toLowerCase()) && (
                        <Link
                            href="/admin"
                            className="text-sm px-3 py-1.5 rounded bg-amber-600/20 text-amber-400 border border-amber-600/40 hover:bg-amber-600/30 transition-colors"
                        >
                            ⚙️ 管理画面
                        </Link>
                    )}
                    <Link href="/" className="text-sm text-gray-500 hover:text-white transition-colors">
                        ← ホーム
                    </Link>
                </div>
            </header>

            <main className="max-w-6xl mx-auto">
                {/* 新規作成フォーム */}
                <div className="bg-gradient-to-r from-gray-900 to-gray-800 border border-gray-700 rounded-xl p-6 mb-8 shadow-lg">
                    <h2 className="text-xl font-semibold mb-4 flex items-center gap-2">
                        <span>🏗️</span> 新規現場作成
                    </h2>
                    <form onSubmit={handleCreateProject} className="flex gap-4">
                        <input
                            type="text"
                            value={newProjectName}
                            onChange={(e) => setNewProjectName(e.target.value)}
                            placeholder="現場名（例: ○○マンション新築工事、△△邸改修工事）"
                            className="flex-1 bg-[#0a0a0f] border border-gray-600 rounded-lg px-4 py-3 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500"
                            disabled={isCreating}
                        />
                        {/* 拾いの基準（2026-08-10 P0）。組へ出す見積は設計図ベース・
                            職人への作業指示は施工図ベース、という檀社長の業務構造を
                            案件の入口で宣言する。後からの機械判定は不可能なため作成時に問う */}
                        <select
                            value={newProjectBasis}
                            onChange={(e) => setNewProjectBasis(e.target.value as 'design' | 'shop')}
                            disabled={isCreating}
                            title="どちらの図面から数量を拾う現場か（帳票に明示されます）"
                            className="bg-[#0a0a0f] border border-gray-600 rounded-lg px-3 py-3 focus:outline-none focus:border-blue-500"
                        >
                            <option value="design">設計図から拾う（組への見積用）</option>
                            <option value="shop">施工図から拾う（職人への指示用）</option>
                        </select>
                        <button
                            type="submit"
                            disabled={!newProjectName.trim() || isCreating}
                            className={`px-8 py-3 bg-gradient-to-r from-blue-600 to-blue-500 hover:from-blue-500 hover:to-blue-400 text-white font-bold rounded-lg transition-all shadow-lg shadow-blue-500/20 ${(!newProjectName.trim() || isCreating) ? 'opacity-50 cursor-not-allowed' : ''
                                }`}
                        >
                            {isCreating ? '作成中...' : '作成して開始'}
                        </button>
                    </form>
                </div>

                {/* プロジェクトリスト */}
                {loading ? (
                    <div className="text-center py-12 text-gray-500">
                        <div className="animate-spin h-8 w-8 border-2 border-blue-500/30 border-t-blue-500 rounded-full mx-auto mb-4"></div>
                        読み込み中...
                    </div>
                ) : error ? (
                    <div className="text-center py-12 text-red-500 bg-red-900/20 rounded-lg border border-red-500/30">
                        {error}
                        <button onClick={loadProjects} className="block mx-auto mt-4 text-blue-400 hover:underline">
                            再読み込み
                        </button>
                    </div>
                ) : projects.length === 0 ? (
                    <div className="text-center py-16 text-gray-500 bg-gray-900/50 rounded-xl border border-dashed border-gray-700">
                        <div className="text-6xl mb-4">🏠</div>
                        <div className="text-xl mb-2">現場がありません</div>
                        <div className="text-sm">上のフォームから新しい現場を作成してください</div>
                    </div>
                ) : (
                    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
                        {projects.map((project) => (
                            <div
                                key={project.id}
                                data-testid="project-card"
                                className="relative bg-gradient-to-br from-gray-900 to-gray-800 border border-gray-700 rounded-xl overflow-hidden hover:border-blue-500/50 transition-all group shadow-lg hover:shadow-blue-500/10"
                            >
                                <Link
                                    href={`/projects/${project.id}`}
                                    className="block p-5"
                                >
                                    {/* ヘッダー */}
                                    <div className="flex justify-between items-start mb-3">
                                        <div>
                                            <h3 className="text-lg font-bold text-white group-hover:text-blue-400 transition-colors leading-tight">
                                                {project.name}
                                            </h3>
                                            {/* 拾いの基準（2026-08-10 P0）。施工図の現場だけ色を変えて目立たせる */}
                                            <span
                                                title={project.quantity_basis === 'shop'
                                                    ? '施工図から拾う現場（職人への指示用の数量）'
                                                    : '設計図（構造寸法）から拾う現場（組への見積用の数量）'}
                                                className={`inline-block mt-1 px-2 py-0.5 rounded text-xs font-medium ${project.quantity_basis === 'shop'
                                                    ? 'bg-amber-900/60 text-amber-300 border border-amber-700'
                                                    : 'bg-gray-800 text-gray-400 border border-gray-700'}`}
                                            >
                                                {project.quantity_basis === 'shop' ? '施工図拾い' : '設計図拾い'}
                                            </span>
                                        </div>
                                        {getStatusBadge(project.calculation_status,
                                            project.calculation_stale_reason,
                                            project.calculation_stale_at)}
                                    </div>

                                    {/* メトリクス */}
                                    <div className="grid grid-cols-2 gap-3 mb-4">
                                        <div className="bg-gray-800/50 rounded-lg p-3">
                                            <div className="text-xs text-gray-500 mb-1">階数</div>
                                            <div className="text-lg font-bold text-white">
                                                {project.floor_count ?? '—'} <span className="text-xs text-gray-400">階</span>
                                            </div>
                                        </div>
                                        <div className="bg-gray-800/50 rounded-lg p-3">
                                            <div className="text-xs text-gray-500 mb-1">部材数</div>
                                            <div className="text-lg font-bold text-white">
                                                {project.member_count ?? '—'} <span className="text-xs text-gray-400">個</span>
                                            </div>
                                        </div>
                                        <div className="bg-gray-800/50 rounded-lg p-3">
                                            <div className="text-xs text-gray-500 mb-1">型枠面積{project.completion?.status === 'partial' ? '（小計）' : ''}</div>
                                            <div className="text-sm font-bold text-amber-400">
                                                {formatArea(project.total_formwork_area)}
                                            </div>
                                        </div>
                                        <div className="bg-gray-800/50 rounded-lg p-3">
                                            <div className="text-xs text-gray-500 mb-1">コンクリート{project.completion?.status === 'partial' ? '（小計）' : ''}</div>
                                            <div className="text-sm font-bold text-blue-400">
                                                {formatVolume(project.total_concrete_volume)}
                                            </div>
                                        </div>
                                    </div>

                                    {project.completion?.status === 'partial' && (
                                        <p className="text-xs text-amber-400 mb-3">
                                            未計算 {project.completion.excluded_count}件・未確認 {project.completion.unconfirmed_count}件
                                        </p>
                                    )}

                                    {project.completion?.drawing_coverage?.status === 'partial' && (
                                        <div className="mb-3 space-y-1 text-xs text-amber-400" aria-label="図面照合の未完了">
                                            <p>図面未確認 {project.completion.drawing_coverage.pending_page_count}頁・確認不能 {project.completion.drawing_coverage.failed_page_count}頁</p>
                                            <p>図面照合が未完了のため、表示数量は確認済み部材の小計です。</p>
                                            {project.completion.drawing_coverage.issues.length > 0 && <ul className="list-disc pl-4">
                                                {project.completion.drawing_coverage.issues.map((issue, index) => <li key={index}>{issue}</li>)}
                                            </ul>}
                                        </div>
                                    )}

                                    {/* フッター */}
                                    <div className="flex justify-between items-center text-xs text-gray-500 pt-3 border-t border-gray-700/50">
                                        <span>作成: {new Date(project.created_at).toLocaleDateString('ja-JP')}</span>
                                        {project.updated_at && (
                                            <span>更新: {new Date(project.updated_at).toLocaleDateString('ja-JP')}</span>
                                        )}
                                    </div>
                                </Link>

                                {/* 削除ボタン */}
                                <button
                                    onClick={(e) => handleDeleteClick(project.id, project.name, e)}
                                    disabled={deletingId === project.id}
                                    className="absolute bottom-3 right-3 z-50 p-2 rounded-lg bg-red-600/20 text-red-400 hover:bg-red-600/40 hover:text-red-300 transition-all opacity-0 group-hover:opacity-100 pointer-events-auto"
                                    title="プロジェクトを削除"
                                >
                                    {deletingId === project.id ? (
                                        <span className="animate-spin h-4 w-4 border-2 border-red-400/30 border-t-red-400 rounded-full block"></span>
                                    ) : (
                                        <span>🗑️</span>
                                    )}
                                </button>
                            </div>
                        ))}
                    </div>
                )}

                {/* 凡例 */}
                {projects.length > 0 && (
                    <div className="mt-8 p-4 bg-gray-900/50 rounded-lg border border-gray-800 text-xs text-gray-500">
                        <div className="flex items-center gap-4 justify-center">
                            <span>凡例:</span>
                            <span className="px-2 py-0.5 rounded bg-emerald-600/30 text-emerald-400 border border-emerald-500/50">✓ 計算済み</span>
                            <span className="px-2 py-0.5 rounded bg-amber-600/30 text-amber-400 border border-amber-500/50">⚠ {TERMS.stale}</span>
                            <span className="px-2 py-0.5 rounded bg-gray-600/30 text-gray-400 border border-gray-500/50">未計算</span>
                        </div>
                    </div>
                )}
            </main>

            {/* 削除確認モーダル */}
            {confirmDelete && (
                <div className="fixed inset-0 z-[100] flex items-center justify-center bg-black/70 backdrop-blur-sm">
                    <div className="bg-gray-900 border border-gray-700 rounded-xl p-6 max-w-md w-full mx-4 shadow-2xl">
                        <div className="text-center">
                            <div className="text-5xl mb-4">⚠️</div>
                            <h3 className="text-xl font-bold text-white mb-2">プロジェクトを削除</h3>
                            <p className="text-gray-400 mb-6">
                                「<span className="text-red-400 font-semibold">{confirmDelete.name}</span>」を削除しますか？<br />
                                <span className="text-sm text-gray-500">この操作は取り消せません。</span>
                            </p>
                            <div className="flex gap-4 justify-center">
                                <button
                                    onClick={handleDeleteCancel}
                                    className="px-6 py-2 bg-gray-700 hover:bg-gray-600 text-white rounded-lg transition-colors"
                                >
                                    キャンセル
                                </button>
                                <button
                                    onClick={handleDeleteConfirm}
                                    disabled={deletingId !== null}
                                    className="px-6 py-2 bg-red-600 hover:bg-red-500 text-white rounded-lg transition-colors flex items-center gap-2"
                                >
                                    {deletingId ? (
                                        <>
                                            <span className="animate-spin h-4 w-4 border-2 border-white/30 border-t-white rounded-full"></span>
                                            削除中...
                                        </>
                                    ) : (
                                        '削除する'
                                    )}
                                </button>
                            </div>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
