import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('next/navigation', () => ({
    useRouter: () => ({ push: vi.fn(), replace: vi.fn() }),
    useParams: () => ({ token: 'token-1' }),
}));

const mockFetch = vi.fn();
global.fetch = mockFetch;

import InviteAcceptPage from './page';

const info = (allowTransfer: boolean) => ({
    ok: true,
    json: async () => ({
        valid: true, email: 'a@example.com', organization_name: '試験株式会社', role: 'member',
        allow_transfer: allowTransfer, existing_account: allowTransfer, reason: null,
    }),
});

function expectConsentLinks() {
    const terms = screen.getByRole('link', { name: '利用規約' });
    const privacy = screen.getByRole('link', { name: 'プライバシーポリシー' });
    expect(terms).toHaveAttribute('href', '/terms');
    expect(terms).toHaveAttribute('target', '_blank');
    expect(privacy).toHaveAttribute('href', '/privacy');
    expect(privacy).toHaveAttribute('target', '_blank');
    expect(screen.getByText(/に同意したものとします/)).toBeInTheDocument();
}

describe('招待の受諾画面', () => {
    beforeEach(() => mockFetch.mockReset());

    it('新規の登録に規約のリンクと同意文がある', async () => {
        mockFetch.mockResolvedValueOnce(info(false));
        render(<InviteAcceptPage />);
        await screen.findByRole('button', { name: '登録して開始' });
        expectConsentLinks();
    });

    it('転籍にも規約のリンクと同意文がある', async () => {
        mockFetch.mockResolvedValueOnce(info(true));
        render(<InviteAcceptPage />);
        await screen.findByRole('button', { name: '所属を移して開始' });
        expectConsentLinks();
    });

    it('サーバーの理由を表示する', async () => {
        mockFetch.mockResolvedValueOnce(info(false));
        mockFetch.mockResolvedValueOnce({
            ok: false, status: 409,
            json: async () => ({ error: { code: 'CONFLICT', message: '既にアカウントがあります', details: {} } }),
        });
        const { container } = render(<InviteAcceptPage />);
        await screen.findByRole('button', { name: '登録して開始' });
        const inputs = container.querySelectorAll('input');
        inputs.forEach(input => fireEvent.change(input, {
            target: { value: input.type === 'password' ? 'password123' : '試験 太郎' },
        }));
        fireEvent.submit(container.querySelector('form')!);
        expect(await screen.findByText(/既にアカウントがあります/)).toBeInTheDocument();
    });

    it('本文を読めない応答を通信エラーと誤って伝えない', async () => {
        mockFetch.mockResolvedValueOnce(info(false));
        mockFetch.mockResolvedValueOnce({
            ok: false, status: 502, json: async () => { throw new Error('not json'); },
        });
        const { container } = render(<InviteAcceptPage />);
        await screen.findByRole('button', { name: '登録して開始' });
        container.querySelectorAll('input').forEach(input => fireEvent.change(input, {
            target: { value: input.type === 'password' ? 'password123' : '試験 太郎' },
        }));
        fireEvent.submit(container.querySelector('form')!);
        expect(await screen.findByText(/登録に失敗しました/)).toBeInTheDocument();
        expect(screen.queryByText(/ネットワークエラー/)).toBeNull();
    });
});
