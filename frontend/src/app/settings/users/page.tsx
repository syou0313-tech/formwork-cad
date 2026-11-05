'use client';

/**
 * ユーザー管理ページ
 */
import { useState, useEffect } from 'react';
import { useRouter } from 'next/navigation';
import { useAuthStore } from '@/store/useAuthStore';
import { organizationsApi, invitationsApi, apiErrorMessage } from '@/services/api';
import { ROLE_LABELS, assignableRoles } from '@/constants/roles';

interface User {
    id: string;
    email: string;
    full_name: string | null;
    role: string;
    is_active: boolean;
    last_login_at: string | null;
    created_at: string;
}

interface Invitation {
    id: string;
    email: string;
    role: string;
    invitation_link: string;
    expires_at: string;
    // 招待は作れたが管理者に知らせるべきことがある場合の一言（2026-08-04）。
    // 例: 同じアドレスへ別の組織からも招待が出ている（先着だけが成立する）。
    // 拒否せず作らせる代わりに、黙って通さないための欄
    warning?: string | null;
}

export default function UsersSettingsPage() {
    const router = useRouter();
    const { user: currentUser, isAuthenticated, checkAuth } = useAuthStore();

    const [users, setUsers] = useState<User[]>([]);
    const [invitations, setInvitations] = useState<Invitation[]>([]);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [success, setSuccess] = useState<string | null>(null);

    // 招待フォーム
    const [showInviteForm, setShowInviteForm] = useState(false);
    const [inviteEmail, setInviteEmail] = useState('');
    const [inviteRole, setInviteRole] = useState('member');
    const [inviting, setInviting] = useState(false);

    // コピー成功
    const [copiedId, setCopiedId] = useState<string | null>(null);

    const canManage = currentUser?.role === 'owner' || currentUser?.role === 'admin';

    // データ取得
    useEffect(() => {
        const fetchData = async () => {
            try {
                const [usersData, invitationsData] = await Promise.all([
                    organizationsApi.users<User[]>(),
                    invitationsApi.list<Invitation[]>(),
                ]);

                setUsers(usersData);
                setInvitations(invitationsData);
            } catch {
                setError('データの取得に失敗しました');
            } finally {
                setLoading(false);
            }
        };

        // このページはアプリ内にリンクが無く URL 直打ちで開く＝毎回フルリロードになる。
        // その場合ストアは空（isAuthenticated=false）なので、旧実装は取得が一度も走らず
        // スピナーのまま固まっていた（実測: API 呼び出し 0 件）。まず認証状態を復元する。
        if (!isAuthenticated) {
            checkAuth();
            return;
        }
        fetchData();
    }, [isAuthenticated, checkAuth]);

    // 招待を作成
    const handleInvite = async (e: React.FormEvent) => {
        e.preventDefault();
        if (!canManage) return;

        setInviting(true);
        setError(null);
        setSuccess(null);

        try {
            const newInvitation = await invitationsApi.create<Invitation>({
                email: inviteEmail,
                role: inviteRole,
            });
            setInvitations([newInvitation, ...invitations]);
            // サーバーが警告を返したら必ず画面に出す。
            // 「作れた」だけを表示して警告を捨てると、成功に見える沈黙になる
            if (newInvitation.warning) {
                setSuccess(`${inviteEmail} への招待を作成しました。${newInvitation.warning}`);
            } else {
                setSuccess(`${inviteEmail} への招待を作成しました`);
            }
            setInviteEmail('');
            setShowInviteForm(false);
        } catch (err) {
            setError(apiErrorMessage(err, '招待の作成に失敗しました'));
        } finally {
            setInviting(false);
        }
    };

    // 招待リンクをコピー
    const copyInviteLink = async (invitation: Invitation) => {
        try {
            await navigator.clipboard.writeText(invitation.invitation_link);
            setCopiedId(invitation.id);
            setTimeout(() => setCopiedId(null), 2000);
        } catch {
            setError('クリップボードへのコピーに失敗しました');
        }
    };

    // 招待を取り消し
    const revokeInvitation = async (invitationId: string) => {
        if (!confirm('この招待を取り消しますか？')) return;

        try {
            await invitationsApi.revoke(invitationId);
            setInvitations(invitations.filter(i => i.id !== invitationId));
            setSuccess('招待を取り消しました');
        } catch (err) {
            setError(apiErrorMessage(err, '招待の取り消しに失敗しました'));
        }
    };

    if (loading) {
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
                    <h1 className="text-xl font-bold">ユーザー管理</h1>
                    <button
                        onClick={() => router.push('/settings/organization')}
                        className="px-4 py-2 text-gray-400 hover:text-white"
                    >
                        ← 組織設定へ
                    </button>
                </div>
            </header>

            {/* コンテンツ */}
            <main className="max-w-4xl mx-auto p-6 space-y-6">
                {/* メッセージ */}
                {error && (
                    <div className="p-4 bg-red-900/50 border border-red-500 rounded-lg text-red-200">
                        {error}
                    </div>
                )}
                {success && (
                    <div className="p-4 bg-green-900/50 border border-green-500 rounded-lg text-green-200">
                        {success}
                    </div>
                )}

                {/* 招待ボタン */}
                {canManage && (
                    <div className="flex justify-end">
                        <button
                            onClick={() => setShowInviteForm(!showInviteForm)}
                            className="px-4 py-2 bg-green-600 hover:bg-green-700 text-white rounded-lg transition-colors"
                        >
                            + 新規招待
                        </button>
                    </div>
                )}

                {/* 招待フォーム */}
                {showInviteForm && (
                    <div className="bg-gray-800 rounded-xl border border-gray-700 p-6">
                        <h2 className="text-lg font-semibold mb-4">新規招待</h2>
                        <form onSubmit={handleInvite} className="space-y-4">
                            <div>
                                <label htmlFor="email" className="block text-sm font-medium text-gray-300 mb-2">
                                    メールアドレス
                                </label>
                                <input
                                    id="email"
                                    type="email"
                                    value={inviteEmail}
                                    onChange={(e) => setInviteEmail(e.target.value)}
                                    required
                                    className="w-full px-4 py-3 bg-gray-700 border border-gray-600 rounded-lg text-white focus:outline-none focus:ring-2 focus:ring-blue-500"
                                    placeholder="user@example.com"
                                />
                            </div>
                            <div>
                                <label htmlFor="role" className="block text-sm font-medium text-gray-300 mb-2">
                                    ロール
                                </label>
                                <select
                                    id="role"
                                    value={inviteRole}
                                    onChange={(e) => setInviteRole(e.target.value)}
                                    className="w-full px-4 py-3 bg-gray-700 border border-gray-600 rounded-lg text-white focus:outline-none focus:ring-2 focus:ring-blue-500"
                                >
                                    {assignableRoles(currentUser?.role).map(role => (
                                        <option key={role} value={role}>{ROLE_LABELS[role]}</option>
                                    ))}
                                </select>
                                {inviteRole === 'owner' && (
                                    <p className="mt-2 text-sm text-amber-300">
                                        オーナーは招待後に画面から外せません
                                    </p>
                                )}
                            </div>
                            <div className="flex gap-3">
                                <button
                                    type="submit"
                                    disabled={inviting || !inviteEmail}
                                    className="px-4 py-2 bg-blue-600 hover:bg-blue-700 disabled:bg-gray-600 text-white rounded-lg transition-colors"
                                >
                                    {inviting ? '作成中...' : '招待を作成'}
                                </button>
                                <button
                                    type="button"
                                    onClick={() => setShowInviteForm(false)}
                                    className="px-4 py-2 bg-gray-700 hover:bg-gray-600 text-white rounded-lg transition-colors"
                                >
                                    キャンセル
                                </button>
                            </div>
                        </form>
                    </div>
                )}

                {/* 保留中の招待 */}
                {invitations.length > 0 && (
                    <div className="bg-gray-800 rounded-xl border border-gray-700 p-6">
                        <h2 className="text-lg font-semibold mb-4">保留中の招待</h2>
                        <div className="space-y-3">
                            {invitations.map((invitation) => (
                                <div
                                    key={invitation.id}
                                    className="flex items-center justify-between p-4 bg-gray-700/50 rounded-lg"
                                >
                                    <div>
                                        <p className="font-medium">{invitation.email}</p>
                                        <p className="text-sm text-gray-400">
                                            {ROLE_LABELS[invitation.role]} •
                                            有効期限: {new Date(invitation.expires_at).toLocaleString('ja-JP')}
                                        </p>
                                    </div>
                                    <div className="flex gap-2">
                                        <button
                                            onClick={() => copyInviteLink(invitation)}
                                            className="px-3 py-1.5 bg-blue-600 hover:bg-blue-700 text-white text-sm rounded transition-colors"
                                        >
                                            {copiedId === invitation.id ? '✓ コピー済み' : 'リンクをコピー'}
                                        </button>
                                        {canManage && (
                                            <button
                                                onClick={() => revokeInvitation(invitation.id)}
                                                className="px-3 py-1.5 bg-red-600 hover:bg-red-700 text-white text-sm rounded transition-colors"
                                            >
                                                取り消し
                                            </button>
                                        )}
                                    </div>
                                </div>
                            ))}
                        </div>
                    </div>
                )}

                {/* ユーザー一覧 */}
                <div className="bg-gray-800 rounded-xl border border-gray-700 p-6">
                    <h2 className="text-lg font-semibold mb-4">メンバー ({users.length})</h2>
                    <div className="space-y-3">
                        {users.map((user) => (
                            <div
                                key={user.id}
                                className="flex items-center justify-between p-4 bg-gray-700/50 rounded-lg"
                            >
                                <div className="flex items-center gap-4">
                                    <div className="w-10 h-10 bg-blue-600 rounded-full flex items-center justify-center text-white font-bold">
                                        {(user.full_name || user.email).charAt(0).toUpperCase()}
                                    </div>
                                    <div>
                                        <p className="font-medium">
                                            {user.full_name || user.email}
                                            {user.id === currentUser?.id && (
                                                <span className="ml-2 text-xs bg-blue-500 px-2 py-0.5 rounded">
                                                    あなた
                                                </span>
                                            )}
                                        </p>
                                        <p className="text-sm text-gray-400">
                                            {user.email}
                                        </p>
                                    </div>
                                </div>
                                <div className="text-right">
                                    <span className={`inline-block px-2 py-1 rounded text-sm ${user.role === 'owner' ? 'bg-purple-600' :
                                            user.role === 'admin' ? 'bg-blue-600' :
                                                user.role === 'member' ? 'bg-green-600' :
                                                    'bg-gray-600'
                                        }`}>
                                        {ROLE_LABELS[user.role]}
                                    </span>
                                    {!user.is_active && (
                                        <span className="ml-2 text-xs text-red-400">無効</span>
                                    )}
                                </div>
                            </div>
                        ))}
                    </div>
                </div>
            </main>
        </div>
    );
}
