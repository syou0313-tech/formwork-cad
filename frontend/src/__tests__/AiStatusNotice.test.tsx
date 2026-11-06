import React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { AiStatus } from '@/services/api';

let role: string | undefined = 'member';
vi.mock('@/store/useAuthStore', () => ({
    useAuthStore: (selector: (s: { user: { role?: string } }) => unknown) => selector({ user: { role } }),
}));

import { AiStatusNotice } from '@/components/AiStatusNotice';

const base: AiStatus = {
    available: true, reason: 'valid', message: 'AI の読み取りを使えます', source: 'environment',
    expires_at: null, expires_soon: false,
};
const show = (status: AiStatus | null, failed = false) =>
    render(<AiStatusNotice state={{ status, failed, blocked: !!status && !status.available }} />);

describe('AI の状態の案内', () => {
    it('未設定なら理由と代わりの手段を出す', () => {
        show({ ...base, available: false, reason: 'not_configured', message: 'AI のキーが設定されていません', source: 'none' });
        const alert = screen.getByRole('alert');
        expect(alert.textContent).toContain('AI のキーが設定されていません');
        expect(alert.textContent).toContain('DXF');
        expect(alert.textContent).toContain('貼り付け');
    });

    it('期限切れなら期限の日時を日本時間で出す', () => {
        show({ ...base, available: false, reason: 'expired', message: 'AI のキーの有効期限が切れています', expires_at: '2026-10-30T15:43:00+09:00' });
        expect(screen.getByRole('alert').textContent).toContain('2026/10/30 15:43:00 JST');
    });

    it('有効なら何も出さない', () => {
        const { container } = show(base);
        expect(container.textContent).toBe('');
    });

    it('期限が近い警告は管理者にだけ出す', () => {
        role = 'member';
        const soon = { ...base, expires_soon: true, expires_at: '2026-11-15T00:00:00+09:00' };
        const first = show(soon);
        expect(first.container.textContent).toBe('');
        first.unmount();
        role = 'admin';
        show(soon);
        expect(screen.getByRole('status').textContent).toContain('期限が近づいています');
    });

    it('確かめられなかった時は使えるとも使えないとも言わない', () => {
        show(null, true);
        expect(screen.getByRole('status').textContent).toContain('確かめられませんでした');
    });
});
