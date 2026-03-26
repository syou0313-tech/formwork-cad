'use client';

/**
 * 招待受諾ページ
 */
import { useState, useEffect } from 'react';
import { useRouter, useParams } from 'next/navigation';

interface InvitationInfo {
    valid: boolean;
    email: string | null;
    organization_name: string | null;
    role: string | null;
}

export default function InviteAcceptPage() {
    const router = useRouter();
    const params = useParams();
    const token = params.token as string;

    const [invitationInfo, setInvitationInfo] = useState<InvitationInfo | null>(null);
    const [loading, setLoading] = useState(true);
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const [password, setPassword] = useState('');
    const [passwordConfirm, setPasswordConfirm] = useState('');
    const [fullName, setFullName] = useState('');

    // 招待情報を取得
    useEffect(() => {
        const verifyInvitation = async () => {
            try {
                const response = await fetch(`/api/invitations/verify/${token}`);
                const data = await response.json();
                setInvitationInfo(data);
            } catch {
                setInvitationInfo({ valid: false, email: null, organization_name: null, role: null });
            } finally {
                setLoading(false);
            }
        };

        if (token) {
            verifyInvitation();
        }
    }, [token]);

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setError(null);

        // バリデーション
        if (password.length < 8) {
            setError('パスワードは8文字以上で入力してください');
            return;
        }
        if (password !== passwordConfirm) {
            setError('パスワードが一致しません');
            return;
        }
        if (!fullName.trim()) {
            setError('氏名を入力してください');
            return;
        }

        setSubmitting(true);

        try {
            const response = await fetch('/api/invitations/accept', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include',
                body: JSON.stringify({
                    token,
                    password,
                    full_name: fullName.trim(),
                }),
            });

            if (!response.ok) {
                const data = await response.json();
                setError(data.detail || '登録に失敗しました');
                setSubmitting(false);
                return;
            }

            // 成功 - プロジェクト一覧へ
            router.push('/projects');

        } catch {
            setError('ネットワークエラーが発生しました');
            setSubmitting(false);
        }
    };

    // ローディング中
    if (loading) {
        return (
            <div className="min-h-screen bg-gradient-to-br from-gray-900 via-gray-800 to-gray-900 flex items-center justify-center">
                <div className="animate-spin h-12 w-12 border-4 border-blue-500 border-t-transparent rounded-full"></div>
            </div>
        );
    }

    // 招待が無効
    if (!invitationInfo?.valid) {
        return (
            <div className="min-h-screen bg-gradient-to-br from-gray-900 via-gray-800 to-gray-900 flex items-center justify-center p-4">
                <div className="bg-gray-800 rounded-xl p-8 border border-gray-700 max-w-md w-full text-center">
                    <div className="text-6xl mb-4">❌</div>
                    <h1 className="text-2xl font-bold text-white mb-4">
                        招待が無効です
                    </h1>
                    <p className="text-gray-400 mb-6">
                        この招待リンクは無効、または有効期限が切れています。
                        管理者に新しい招待を依頼してください。
                    </p>
                    <a
                        href="/login"
                        className="inline-block px-6 py-3 bg-blue-600 hover:bg-blue-700 text-white rounded-lg transition-colors"
                    >
                        ログインページへ
                    </a>
                </div>
            </div>
        );
    }

    // 招待が有効 - 登録フォーム
    return (
        <div className="min-h-screen bg-gradient-to-br from-gray-900 via-gray-800 to-gray-900 flex items-center justify-center p-4">
            <div className="w-full max-w-md">
                {/* ヘッダー */}
                <div className="text-center mb-8">
                    <h1 className="text-3xl font-bold text-white mb-2">
                        招待を受諾
                    </h1>
                    <p className="text-gray-400">
                        <span className="text-blue-400">{invitationInfo.organization_name}</span>
                        {' '}への招待
                    </p>
                </div>

                {/* 登録フォーム */}
                <form
                    onSubmit={handleSubmit}
                    className="bg-gray-800 rounded-xl shadow-xl p-8 border border-gray-700"
                >
                    {/* 招待情報 */}
                    <div className="mb-6 p-4 bg-blue-900/30 border border-blue-700 rounded-lg">
                        <p className="text-sm text-gray-400">招待メール</p>
                        <p className="text-white font-medium">{invitationInfo.email}</p>
                        <p className="text-sm text-gray-400 mt-2">ロール</p>
                        <p className="text-white font-medium capitalize">{invitationInfo.role}</p>
                    </div>

                    {/* エラー */}
                    {error && (
                        <div className="mb-6 p-4 bg-red-900/50 border border-red-500 rounded-lg text-red-200">
                            {error}
                        </div>
                    )}

                    {/* 氏名 */}
                    <div className="mb-6">
                        <label htmlFor="fullName" className="block text-sm font-medium text-gray-300 mb-2">
                            氏名
                        </label>
                        <input
                            id="fullName"
                            type="text"
                            value={fullName}
                            onChange={(e) => setFullName(e.target.value)}
                            required
                            className="w-full px-4 py-3 bg-gray-700 border border-gray-600 rounded-lg text-white placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500"
                            placeholder="山田 太郎"
                        />
                    </div>

                    {/* パスワード */}
                    <div className="mb-6">
                        <label htmlFor="password" className="block text-sm font-medium text-gray-300 mb-2">
                            パスワード (8文字以上)
                        </label>
                        <input
                            id="password"
                            type="password"
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            required
                            minLength={8}
                            className="w-full px-4 py-3 bg-gray-700 border border-gray-600 rounded-lg text-white placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500"
                            placeholder="••••••••"
                        />
                    </div>

                    {/* パスワード確認 */}
                    <div className="mb-6">
                        <label htmlFor="passwordConfirm" className="block text-sm font-medium text-gray-300 mb-2">
                            パスワード (確認)
                        </label>
                        <input
                            id="passwordConfirm"
                            type="password"
                            value={passwordConfirm}
                            onChange={(e) => setPasswordConfirm(e.target.value)}
                            required
                            minLength={8}
                            className="w-full px-4 py-3 bg-gray-700 border border-gray-600 rounded-lg text-white placeholder-gray-400 focus:outline-none focus:ring-2 focus:ring-blue-500"
                            placeholder="••••••••"
                        />
                    </div>

                    {/* 登録ボタン */}
                    <button
                        type="submit"
                        disabled={submitting}
                        className="w-full py-3 px-4 bg-green-600 hover:bg-green-700 disabled:bg-gray-600 disabled:cursor-not-allowed text-white font-medium rounded-lg transition-colors flex items-center justify-center gap-2"
                    >
                        {submitting ? (
                            <>
                                <span className="animate-spin h-5 w-5 border-2 border-white border-t-transparent rounded-full"></span>
                                登録中...
                            </>
                        ) : (
                            '登録して開始'
                        )}
                    </button>
                </form>
            </div>
        </div>
    );
}
