/**
 * 認証状態管理 (Zustand)
 */
import { create } from 'zustand';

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
                const data = await response.json();
                let errorMessage = 'ログインに失敗しました';
                if (data.detail) {
                    if (typeof data.detail === 'string') {
                        errorMessage = data.detail;
                    } else if (Array.isArray(data.detail)) {
                        // Pydantic validation error
                        errorMessage = data.detail.map((e: { msg: string }) => e.msg).join(', ');
                    } else if (typeof data.detail === 'object') {
                        errorMessage = JSON.stringify(data.detail);
                    }
                }
                set({
                    error: errorMessage,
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

    checkAuth: async () => {
        set({ isLoading: true });

        try {
            const response = await fetch('/api/auth/me', {
                credentials: 'include',
            });

            if (response.ok) {
                const user = await response.json();
                set({
                    user,
                    isAuthenticated: true,
                    isLoading: false,
                });
            } else {
                set({
                    user: null,
                    isAuthenticated: false,
                    isLoading: false,
                });
            }
        } catch {
            set({
                user: null,
                isAuthenticated: false,
                isLoading: false,
            });
        }
    },
}));
