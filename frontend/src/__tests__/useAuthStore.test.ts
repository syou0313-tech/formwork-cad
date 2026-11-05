/**
 * useAuthStore テスト
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useAuthStore } from '@/store/useAuthStore';
import { api } from '@/services/api';

// fetch モック（login / logout は認証エンドポイント自身のため素の fetch のまま）
const mockFetch = vi.fn();
global.fetch = mockFetch;

// checkAuth は共有 api クライアント経由（401 自動リフレッシュを効かせるため・2026-07-31）
vi.mock('@/services/api', () => ({
    api: { get: vi.fn() },
}));
const mockApiGet = vi.mocked(api.get);

describe('useAuthStore', () => {
    beforeEach(() => {
        // ストアをリセット
        useAuthStore.setState({
            user: null,
            isAuthenticated: false,
            isLoading: false,
            error: null,
        });
        mockFetch.mockClear();
        mockApiGet.mockReset();
    });

    describe('login', () => {
        it('ログイン成功時にユーザー情報を設定', async () => {
            const mockUser = {
                id: '123',
                email: 'test@test.com',
                full_name: 'テストユーザー',
                role: 'admin',
                organization_id: 'org_123',
            };

            mockFetch.mockResolvedValueOnce({
                ok: true,
                json: async () => ({ status: 'success', user: mockUser }),
            });

            const { result } = renderHook(() => useAuthStore());

            await act(async () => {
                await result.current.login('test@test.com', 'password123');
            });

            expect(result.current.user).toEqual(mockUser);
            expect(result.current.isAuthenticated).toBe(true);
            expect(result.current.error).toBeNull();
        });

        it('ログイン失敗時にエラーを設定', async () => {
            mockFetch.mockResolvedValueOnce({
                ok: false,
                json: async () => ({ detail: 'パスワードが正しくありません' }),
            });

            const { result } = renderHook(() => useAuthStore());

            await act(async () => {
                await result.current.login('test@test.com', 'wrongpassword');
            });

            expect(result.current.user).toBeNull();
            expect(result.current.isAuthenticated).toBe(false);
            expect(result.current.error).toBe('パスワードが正しくありません');
        });

        const loginError = async (status: number, json: () => Promise<unknown>) => {
            mockFetch.mockResolvedValueOnce({ ok: false, status, json });
            const { result } = renderHook(() => useAuthStore());
            await act(async () => {
                await result.current.login('test@test.com', 'x');
            });
            return result.current.error as string;
        };

        it.each([
            ['誤パスワード 401', 401, 'メールアドレスまたはパスワードが正しくありません'],
            ['無効化 403', 403, 'このアカウントは無効化されています'],
            ['重複 409', 409, 'このメールアドレスは既に登録されています'],
        ])('%s は error.message の日本語をそのまま出す', async (_name, status, message) => {
            const error = await loginError(status, async () => ({ error: { code: 'X', message, details: {} } }));
            expect(error).toBe(message);
        });

        it('文字列の error を返す 429 は待ち時間を案内する', async () => {
            const error = await loginError(429, async () => ({ error: 'Rate limit exceeded: 10 per 1 minute' }));
            expect(error).toBe('操作の回数が上限に達しました。1 分ほど待ってからもう一度お試しください。');
        });

        it('detail 配列の 422 は日本語 1 文で、[object Object] と英語を含まない', async () => {
            const error = await loginError(422, async () => ({
                detail: [{ loc: ['body', 'email'], msg: 'value is not a valid email address', type: 'value_error' }],
            }));
            expect(error).toBe('入力内容を確認してください（1 件）。');
        });

        it('本文を読めない 502 をネットワークエラーと誤って伝えない', async () => {
            const error = await loginError(502, async () => { throw new SyntaxError('Unexpected token <'); });
            expect(error).toBe('ログインに失敗しました。時間をおいてもう一度お試しください。');
        });
    });

    describe('logout', () => {
        it('ログアウト時に状態をクリア', async () => {
            // 初期状態: ログイン済み
            useAuthStore.setState({
                user: { id: '123', email: 'test@test.com', full_name: 'Test', role: 'admin', organization_id: 'org_123' },
                isAuthenticated: true,
            });

            mockFetch.mockResolvedValueOnce({
                ok: true,
                json: async () => ({}),
            });

            const { result } = renderHook(() => useAuthStore());

            await act(async () => {
                await result.current.logout();
            });

            expect(result.current.user).toBeNull();
            expect(result.current.isAuthenticated).toBe(false);
        });
    });

    describe('checkAuth', () => {
        it('認証済みユーザーの情報を取得', async () => {
            const mockUser = {
                id: '456',
                email: 'authed@test.com',
                full_name: '認証ユーザー',
                role: 'member',
                organization_id: 'org_456',
            };

            mockApiGet.mockResolvedValueOnce({ data: mockUser });

            const { result } = renderHook(() => useAuthStore());

            await act(async () => {
                await result.current.checkAuth();
            });

            expect(mockApiGet).toHaveBeenCalledWith('/api/auth/me');
            expect(result.current.user).toEqual(mockUser);
            expect(result.current.isAuthenticated).toBe(true);
        });

        it('未認証時はログアウト状態を維持', async () => {
            // 共有クライアントは非2xxで reject する（リフレッシュ失敗後もここに来る）
            mockApiGet.mockRejectedValueOnce(new Error('Request failed with status code 401'));

            const { result } = renderHook(() => useAuthStore());

            await act(async () => {
                await result.current.checkAuth();
            });

            expect(result.current.user).toBeNull();
            expect(result.current.isAuthenticated).toBe(false);
        });
    });
});
