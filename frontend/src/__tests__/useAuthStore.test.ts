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
