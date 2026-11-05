import React from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    auth: { user: { id: 'u1', role: 'admin' }, isAuthenticated: true, checkAuth: vi.fn() },
}));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn(), replace: vi.fn() }) }));
vi.mock('@/store/useAuthStore', () => ({ useAuthStore: () => mocks.auth }));
vi.mock('@/services/api', () => ({
    organizationsApi: { users: vi.fn().mockResolvedValue([]), listUsers: vi.fn().mockResolvedValue([]), members: vi.fn().mockResolvedValue([]) },
    invitationsApi: { list: vi.fn().mockResolvedValue([]), create: vi.fn(), revoke: vi.fn() },
    apiErrorMessage: (_e: unknown, fallback: string) => fallback,
}));

import UsersSettingsPage from './page';

async function openInviteForm() {
    render(<UsersSettingsPage />);
    fireEvent.click(await screen.findByRole('button', { name: /招待/ }));
    return screen.getByLabelText('ロール') as HTMLSelectElement;
}

describe('招待の役割', () => {
    beforeEach(() => vi.clearAllMocks());

    it('管理者にオーナーの選択肢は出ない', async () => {
        mocks.auth.user.role = 'admin';
        const select = await openInviteForm();
        expect(Array.from(select.options).map(o => o.textContent)).toEqual(['管理者', 'メンバー', '閲覧者']);
    });

    it('オーナーには出て、選んだ時だけ警告を出す', async () => {
        mocks.auth.user.role = 'owner';
        const select = await openInviteForm();
        expect(Array.from(select.options).map(o => o.textContent)).toEqual(['オーナー', '管理者', 'メンバー', '閲覧者']);
        expect(screen.queryByText('オーナーは招待後に画面から外せません')).toBeNull();
        fireEvent.change(select, { target: { value: 'owner' } });
        expect(screen.getByText('オーナーは招待後に画面から外せません')).toBeInTheDocument();
    });
});
