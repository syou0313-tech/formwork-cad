/**
 * useAuthStore テスト
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { act, renderHook } from '@testing-library/react';
import { useAuthStore } from '@/store/useAuthStore';

// fetch モック
const mockFetch = vi.fn();
global.fetch = mockFetch;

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

            mockFetch.mockResolvedValueOnce({
                ok: true,
                json: async () => mockUser,
            });

            const { result } = renderHook(() => useAuthStore());

            await act(async () => {
                await result.current.checkAuth();
            });

            expect(result.current.user).toEqual(mockUser);
            expect(result.current.isAuthenticated).toBe(true);
        });

        it('未認証時はログアウト状態を維持', async () => {
            mockFetch.mockResolvedValueOnce({
                ok: false,
                status: 401,
            });

            const { result } = renderHook(() => useAuthStore());

            await act(async () => {
                await result.current.checkAuth();
            });

            expect(result.current.user).toBeNull();
            expect(result.current.isAuthenticated).toBe(false);
        });
    });
});
