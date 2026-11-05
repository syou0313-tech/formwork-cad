import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn(), redirect: null as string | null }));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ replace: mocks.replace, push: mocks.push }),
    useSearchParams: () => ({ get: () => mocks.redirect }),
}));

const mockFetch = vi.fn();
global.fetch = mockFetch;

import LoginPage from './page';
import { useAuthStore } from '@/store/useAuthStore';

async function logIn() {
    mockFetch.mockResolvedValueOnce({
        ok: true,
        json: async () => ({ user: { id: 'u1', email: 'a@example.com', full_name: 'A', role: 'member', organization_id: 'o1' } }),
    });
    render(<LoginPage />);
    fireEvent.change(screen.getByLabelText('メールアドレス'), { target: { value: 'a@example.com' } });
    fireEvent.change(screen.getByLabelText('パスワード'), { target: { value: 'password123' } });
    fireEvent.click(screen.getByRole('button', { name: 'ログイン' }));
    await waitFor(() => expect(mocks.replace).toHaveBeenCalled());
}

describe('ログインの戻り先', () => {
    beforeEach(() => {
        mocks.replace.mockClear();
        mocks.push.mockClear();
        mockFetch.mockReset();
        useAuthStore.setState({ user: null, isAuthenticated: false, isLoading: false, error: null });
    });

    it.each(['javascript:alert(1)', '//evil.com', 'https://evil.com'])('%s は /projects へ移動する', async redirect => {
        mocks.redirect = redirect;
        const before = window.location.href;
        await logIn();
        expect(mocks.replace).toHaveBeenCalledWith('/projects');
        expect(window.location.href).toBe(before);
    });

    it('自サイトのパスはそこへ移動する', async () => {
        mocks.redirect = '/projects/abc';
        await logIn();
        expect(mocks.replace).toHaveBeenCalledWith('/projects/abc');
    });

    it('失敗の理由を画面に出し、移動しない', async () => {
        mocks.redirect = '/projects/abc';
        mockFetch.mockResolvedValueOnce({
            ok: false, status: 401,
            json: async () => ({ error: { code: 'UNAUTHORIZED', message: 'メールアドレスまたはパスワードが正しくありません', details: {} } }),
        });
        render(<LoginPage />);
        fireEvent.change(screen.getByLabelText('メールアドレス'), { target: { value: 'a@example.com' } });
        fireEvent.change(screen.getByLabelText('パスワード'), { target: { value: 'wrong' } });
        fireEvent.click(screen.getByRole('button', { name: 'ログイン' }));
        expect(await screen.findByText(/メールアドレスまたはパスワードが正しくありません/)).toBeInTheDocument();
        expect(mocks.replace).not.toHaveBeenCalled();
    });
});
