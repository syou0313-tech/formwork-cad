import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ replace: vi.fn(), push: vi.fn(), documentReplace: vi.fn(), redirect: null as string | null }));
vi.mock('next/navigation', () => ({
    useRouter: () => ({ replace: mocks.replace, push: mocks.push }),
    useSearchParams: () => ({ get: () => mocks.redirect }),
}));

const mockFetch = vi.fn();
global.fetch = mockFetch;
const browserWindow = window;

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
    await waitFor(() => expect(mocks.documentReplace).toHaveBeenCalled());
}

describe('ログインの戻り先', () => {
    beforeEach(() => {
        mocks.replace.mockClear();
        mocks.push.mockClear();
        mocks.documentReplace.mockClear();
        // jsdom の Location は差し替え不可のため、画面遷移の境界だけを置き換える。
        vi.stubGlobal('window', Object.create(browserWindow, {
            location: { value: { replace: mocks.documentReplace } },
        }));
        mockFetch.mockReset();
        useAuthStore.setState({ user: null, isAuthenticated: false, isLoading: false, error: null });
    });

    afterEach(() => vi.unstubAllGlobals());

    it.each(['javascript:alert(1)', '//evil.com', 'https://evil.com', '/login'])('%s は /projects を読み直す', async redirect => {
        mocks.redirect = redirect;
        await logIn();
        expect(mocks.documentReplace).toHaveBeenCalledWith('/projects');
        expect(mocks.replace).not.toHaveBeenCalled();
    });

    it('自サイトのパスはそこへ移動する', async () => {
        mocks.redirect = '/projects/abc';
        await logIn();
        expect(mocks.documentReplace).toHaveBeenCalledWith('/projects/abc');
        expect(mocks.replace).not.toHaveBeenCalled();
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
        expect(mocks.documentReplace).not.toHaveBeenCalled();
        expect(mocks.replace).not.toHaveBeenCalled();
    });
});
