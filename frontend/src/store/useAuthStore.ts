/**
 * 認証状態管理 (Zustand)
 */
import { messageFromErrorBody } from '@/constants/errorMessages';
import { create } from 'zustand';
import { api } from '@/services/api';

interface User {
    id: string;
    email: string;
    full_name: string | null;
    role: string;
    organization_id: string;
}

interface AuthState {
    user: User | null;
    isAuthenticated: boolean;
    isLoading: boolean;
    error: string | null;

    // Actions
    setUser: (user: User | null) => void;
    setLoading: (loading: boolean) => void;
    setError: (error: string | null) => void;
    login: (email: string, password: string) => Promise<boolean>;
    logout: () => Promise<void>;
    checkAuth: () => Promise<void>;
}

export const useAuthStore = create<AuthState>((set) => ({
    user: null,
    isAuthenticated: false,
    isLoading: true,
    error: null,

    setUser: (user) => set({
        user,
        isAuthenticated: !!user,
        error: null,
    }),

    setLoading: (isLoading) => set({ isLoading }),

    setError: (error) => set({ error }),

    // login / logout は素の fetch のまま（意図的）。
    // 401 の自動リフレッシュは interceptor 側で認証エンドポイント自身を除外しており、
    // ここを共有クライアントに通すと「パスワード違い」に共通エラートーストが二重で出る。
    login: async (email: string, password: string) => {
        set({ isLoading: true, error: null });

        try {
            const response = await fetch('/api/auth/login', {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                },
                body: JSON.stringify({ email, password }),
                credentials: 'include', // Cookie を含める
            });

            if (!response.ok) {
                // HTML の 502 など本文を読めない時も、通信断と誤って伝えない
                const data = await response.json().catch(() => null);
                set({
                    error: messageFromErrorBody(
                        response.status, data, 'ログインに失敗しました。時間をおいてもう一度お試しください。',
                    ),
                    isLoading: false,
                });
                return false;
            }

            const data = await response.json();
            set({
                user: data.user,
                isAuthenticated: true,
                isLoading: false,
                error: null,
            });

            return true;

        } catch {
            set({
                error: 'ネットワークエラーが発生しました',
                isLoading: false,
            });
            return false;
        }
    },

    logout: async () => {
        try {
            await fetch('/api/auth/logout', {
                method: 'POST',
                credentials: 'include',
            });
        } catch {
            // エラーは無視
        }

        set({
            user: null,
            isAuthenticated: false,
            error: null,
        });

        // ログインページへリダイレクト
        window.location.href = '/login';
    },

    // 共有 api クライアント経由（2026-07-31）。素の fetch では 401 の自動リフレッシュを
    // 迂回するため、アクセストークンが切れた瞬間に「未ログイン」と判定してしまう。
    // 同じ画面（/projects）の projectsApi はリフレッシュして成功するので、
    // ヘッダーだけログアウト表示になる不整合が起きていた。
    checkAuth: async () => {
        set({ isLoading: true });

        try {
            const response = await api.get('/api/auth/me');
            set({
                user: response.data,
                isAuthenticated: true,
                isLoading: false,
            });
        } catch {
            set({
                user: null,
                isAuthenticated: false,
                isLoading: false,
            });
        }
    },
}));
