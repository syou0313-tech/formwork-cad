'use client';

/**
 * ログインページ
 */
import { useState, useEffect, Suspense } from 'react';
import { useRouter, useSearchParams } from 'next/navigation';
import { useAuthStore } from '@/store/useAuthStore';

function LoginForm() {
    const router = useRouter();
    const searchParams = useSearchParams();
    const redirect = searchParams.get('redirect') || '/projects';

    const { login, isAuthenticated, isLoading, error } = useAuthStore();

    const [email, setEmail] = useState('');
    const [password, setPassword] = useState('');
    const [submitting, setSubmitting] = useState(false);

    // 既に認証済みならリダイレクト
    useEffect(() => {
        if (isAuthenticated && !isLoading) {
            router.push(redirect);
        }
    }, [isAuthenticated, isLoading, redirect, router]);

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setSubmitting(true);

        const success = await login(email, password);
        if (success) {
            // router.pushが動作しない場合があるため、window.locationを使用
            window.location.href = redirect;
        }

        setSubmitting(false);
    };

    return (
        <div className="min-h-screen bg-[#0a0a0f] flex items-center justify-center p-4 relative overflow-hidden">
            {/* Ambient Background Glow */}
            <div className="absolute top-[-20%] left-[-10%] w-[500px] h-[500px] bg-blue-600/10 rounded-full blur-[100px] pointer-events-none" />
            <div className="absolute bottom-[-20%] right-[-10%] w-[500px] h-[500px] bg-amber-600/5 rounded-full blur-[100px] pointer-events-none" />

            <div className="w-full max-w-md relative z-10">
                {/* ロゴエリア */}
                <div className="text-center mb-8">
                    <h1 className="text-4xl font-bold mb-3 bg-gradient-to-r from-blue-500 to-amber-500 bg-clip-text text-transparent drop-shadow-sm">
                        型枠積算CAD
                    </h1>
                    <p className="text-gray-400 text-sm">
                        ログインして続行してください
                    </p>
                </div>

                {/* ログインフォーム */}
                <form
                    onSubmit={handleSubmit}
                    className="bg-[#111827]/80 backdrop-blur-sm rounded-xl shadow-2xl p-8 border border-gray-800/50 relative overflow-hidden group"
                >
                    {/* Top Accent Line */}
                    <div className="absolute top-0 left-0 w-full h-1 bg-gradient-to-r from-blue-500/50 to-amber-500/50 opacity-0 group-hover:opacity-100 transition-opacity duration-500" />

                    {/* エラーメッセージ */}
                    {error && (
                        <div className="mb-6 p-4 bg-red-900/20 border border-red-500/30 rounded-lg text-red-300 text-sm flex items-center gap-2">
                            <span className="text-red-500">⚠</span> {error}
                        </div>
                    )}

                    {/* メールアドレス */}
                    <div className="mb-5">
                        <label
                            htmlFor="email"
                            className="block text-xs font-medium text-gray-400 mb-1.5 uppercase tracking-wider"
                        >
                            メールアドレス
                        </label>
                        <input
                            id="email"
                            type="email"
                            value={email}
                            onChange={(e) => setEmail(e.target.value)}
                            required
                            autoComplete="email"
                            className="w-full px-4 py-3 bg-[#0a0a0f] border border-gray-800 rounded-lg text-gray-200 placeholder-gray-600 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500 transition-all font-light"
                            placeholder="例: admin@example.com"
                        />
                    </div>

                    {/* パスワード */}
                    <div className="mb-8">
                        <label
                            htmlFor="password"
                            className="block text-xs font-medium text-gray-400 mb-1.5 uppercase tracking-wider"
                        >
                            パスワード
                        </label>
                        <input
                            id="password"
                            type="password"
                            value={password}
                            onChange={(e) => setPassword(e.target.value)}
                            required
                            autoComplete="current-password"
                            className="w-full px-4 py-3 bg-[#0a0a0f] border border-gray-800 rounded-lg text-gray-200 placeholder-gray-600 focus:outline-none focus:border-blue-500 focus:ring-1 focus:ring-blue-500 transition-all font-light"
                            placeholder="••••••••"
                        />
                    </div>

                    {/* ログインボタン */}
                    <button
                        type="submit"
                        disabled={submitting || !email || !password}
                        className="w-full py-3 px-4 bg-blue-600 hover:bg-blue-500 hover:shadow-lg hover:shadow-blue-500/20 disabled:bg-gray-800 disabled:text-gray-500 disabled:cursor-not-allowed text-white font-medium rounded-lg transition-all duration-200 flex items-center justify-center gap-2"
                    >
                        {submitting ? (
                            <>
                                <span className="animate-spin h-4 w-4 border-2 border-white/30 border-t-white rounded-full"></span>
                                ログイン中...
                            </>
                        ) : (
                            'ログイン'
                        )}
                    </button>
                </form>

                {/* フッター */}
                <div className="text-center text-gray-600 text-xs mt-8 space-y-2">
                    <p>© 2026 Antigravity CAD. All rights reserved.</p>
                    <p>
                        <a href="/terms" className="hover:text-gray-400 underline underline-offset-2 transition-colors">利用規約</a>
                        <span className="mx-2">·</span>
                        <a href="/privacy" className="hover:text-gray-400 underline underline-offset-2 transition-colors">プライバシーポリシー</a>
                    </p>
                </div>
            </div>
        </div>
    );
}

function LoginFallback() {
    return (
        <div className="min-h-screen bg-[#0a0a0f] flex items-center justify-center">
            <div className="animate-spin h-8 w-8 border-2 border-blue-500/30 border-t-blue-500 rounded-full"></div>
        </div>
    );
}

export default function LoginPage() {
    return (
        <Suspense fallback={<LoginFallback />}>
            <LoginForm />
        </Suspense>
    );
}
