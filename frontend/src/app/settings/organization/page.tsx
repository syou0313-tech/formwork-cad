'use client';

/**
 * 組織設定ページ
 */
import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useAuthStore } from '@/store/useAuthStore';

interface Organization {
    id: string;
    name: string;
    slug: string;
    is_active: boolean;
    created_at: string;
}

export default function OrganizationSettingsPage() {
    const router = useRouter();
    const { user, isAuthenticated, isLoading } = useAuthStore();

    const [organization, setOrganization] = useState<Organization | null>(null);
    const [loading, setLoading] = useState(true);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [success, setSuccess] = useState<string | null>(null);

    const [name, setName] = useState('');

    // 組織情報を取得
    useEffect(() => {
        const fetchOrganization = async () => {
            try {
                const response = await fetch('/api/organizations/current', {
                    credentials: 'include',
                });
                if (response.ok) {
                    const data = await response.json();
                    setOrganization(data);
                    setName(data.name);
                }
            } catch {
                setError('組織情報の取得に失敗しました');
            } finally {
                setLoading(false);
            }
        };

        if (isAuthenticated) {
            fetchOrganization();
        }
    }, [isAuthenticated]);

    // 権限チェック (ownerのみ)
    const canEdit = user?.role === 'owner';

    const handleSave = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!canEdit) return;

        setSaving(true);
        setError(null);
        setSuccess(null);

        try {
            const response = await fetch('/api/organizations/current', {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include',
                body: JSON.stringify({ name }),
            });

            if (response.ok) {
                setSuccess('組織名を更新しました');
                const data = await response.json();
                setOrganization(data);
            } else {
                const data = await response.json();
                setError(data.detail || '更新に失敗しました');
            }
        } catch {
            setError('ネットワークエラーが発生しました');
        } finally {
            setSaving(false);
        }
    };

    if (isLoading || loading) {
        return (
            <div className="min-h-screen bg-gray-900 flex items-center justify-center">
                <div className="animate-spin h-12 w-12 border-4 border-blue-500 border-t-transparent rounded-full"></div>
            </div>
        );
    }

    return (
        <div className="min-h-screen bg-gray-900 text-white">
            {/* ヘッダー */}
            <header className="bg-gray-800 border-b border-gray-700 px-6 py-4">
                <div className="max-w-4xl mx-auto flex items-center justify-between">
                    <h1 className="text-xl font-bold">組織設定</h1>
                    <button
                        onClick={() => router.push('/projects')}
                        className="px-4 py-2 text-gray-400 hover:text-white"
                    >
                        ← プロジェクト一覧へ
                    </button>
                </div>
            </header>

            {/* コンテンツ */}
            <main className="max-w-4xl mx-auto p-6">
                <div className="bg-gray-800 rounded-xl border border-gray-700 p-6">
                    <h2 className="text-lg font-semibold mb-6">基本情報</h2>

                    {/* メッセージ */}
                    {error && (
                        <div className="mb-6 p-4 bg-red-900/50 border border-red-500 rounded-lg text-red-200">
                            {error}
                        </div>
                    )}
                    {success && (
                        <div className="mb-6 p-4 bg-green-900/50 border border-green-500 rounded-lg text-green-200">
                            {success}
                        </div>
                    )}

                    <form onSubmit={handleSave} className="space-y-6">
                        {/* 組織名 */}
                        <div>
                            <label htmlFor="name" className="block text-sm font-medium text-gray-300 mb-2">
                                組織名
                            </label>
                            <input
                                id="name"
                                type="text"
                                value={name}
                                onChange={(e) => setName(e.target.value)}
                                disabled={!canEdit}
                                className="w-full px-4 py-3 bg-gray-700 border border-gray-600 rounded-lg text-white disabled:opacity-50 focus:outline-none focus:ring-2 focus:ring-blue-500"
                            />
                            {!canEdit && (
                                <p className="mt-2 text-sm text-gray-500">
                                    組織名の変更はオーナーのみ可能です
                                </p>
                            )}
                        </div>

                        {/* Slug (読み取り専用) */}
                        <div>
                            <label htmlFor="slug" className="block text-sm font-medium text-gray-300 mb-2">
                                Slug (識別子)
                            </label>
                            <input
                                id="slug"
                                title="Slug"
                                placeholder="Slug"
                                type="text"
                                value={organization?.slug || ''}
                                readOnly
                                disabled
                                className="w-full px-4 py-3 bg-gray-700/50 border border-gray-600 rounded-lg text-gray-400"
                            />
                        </div>

                        {/* 作成日 */}
                        <div>
                            <label htmlFor="created_at" className="block text-sm font-medium text-gray-300 mb-2">
                                作成日
                            </label>
                            <input
                                id="created_at"
                                title="作成日"
                                placeholder="作成日"
                                type="text"
                                value={organization?.created_at ? new Date(organization.created_at).toLocaleDateString('ja-JP') : ''}
                                readOnly
                                disabled
                                className="w-full px-4 py-3 bg-gray-700/50 border border-gray-600 rounded-lg text-gray-400"
                            />
                        </div>

                        {/* 保存ボタン */}
                        {canEdit && (
                            <button
                                type="submit"
                                disabled={saving || !name}
                                className="px-6 py-3 bg-blue-600 hover:bg-blue-700 disabled:bg-gray-600 disabled:cursor-not-allowed text-white font-medium rounded-lg transition-colors"
                            >
                                {saving ? '保存中...' : '保存'}
                            </button>
                        )}
                    </form>
                </div>

                {/* ユーザー管理リンク */}
                <div className="mt-6 bg-gray-800 rounded-xl border border-gray-700 p-6">
                    <h2 className="text-lg font-semibold mb-4">ユーザー管理</h2>
                    <p className="text-gray-400 mb-4">
                        組織のメンバーを管理できます。
                    </p>
                    <button
                        onClick={() => router.push('/settings/users')}
                        className="px-4 py-2 bg-gray-700 hover:bg-gray-600 text-white rounded-lg transition-colors"
                    >
                        ユーザー管理へ →
                    </button>
                </div>
            </main>
        </div>
    );
}
