import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), save: vi.fn(), extend: vi.fn() }));
vi.mock('@/services/api', () => ({
    adminApi: { getAiCost: mocks.get, saveAiCostLimits: mocks.save, extendAiCostToday: mocks.extend },
    apiErrorMessage: (e: Error) => e.message,
}));

import { AiCostPanel } from './AiCostPanel';

const limits = { request: 10, page: 15, import: 70, org_day: 100 };
const summary = (extra = {}) => ({
    enforced: true, today_usd: 3.26, today_limit_usd: 100, today_extension_usd: 0, month_usd: 41.5, month_requests: 18,
    month_unconfirmed_requests: 0, limits, defaults: limits, overrides: {}, overrides_unreadable: false, ...extra,
});

beforeEach(() => { vi.clearAllMocks(); mocks.get.mockResolvedValue(summary()); });

describe('AI の費用と上限', () => {
    it('今日・今月の額を出し、変えた段だけを送る。空欄は既定のまま', async () => {
        mocks.save.mockResolvedValue(summary({ overrides: { page: 20 }, limits: { ...limits, page: 20 } }));
        render(<AiCostPanel />);
        expect(await screen.findByText('3.26')).toBeInTheDocument();
        expect(screen.getByText('41.50')).toBeInTheDocument();
        fireEvent.change(screen.getByLabelText('1 頁の上限（米ドル）'), { target: { value: '20' } });
        fireEvent.click(screen.getByRole('button', { name: '上限を保存' }));
        await waitFor(() => expect(mocks.save).toHaveBeenCalledWith({ request: '', page: '20', import: '', org_day: '' }));
        expect(await screen.findByText('上限を保存しました')).toBeInTheDocument();
    });

    it('今日だけ増やす。書きかけの上限は消さない', async () => {
        mocks.extend.mockResolvedValue(summary({ today_limit_usd: 200, today_extension_usd: 100 }));
        render(<AiCostPanel />);
        await screen.findByText('3.26');
        fireEvent.change(screen.getByLabelText('1 頁の上限（米ドル）'), { target: { value: '18' } });
        fireEvent.click(screen.getByRole('button', { name: /今日の上限を 1 日分増やす/ }));
        expect(await screen.findByText(/今日だけ 100.00 増やしています/)).toBeInTheDocument();
        expect(screen.getByLabelText('1 頁の上限（米ドル）')).toHaveValue('18');
    });

    it('断られた理由・読めない上限・使用量の届かない要求・働かない提供元を出す', async () => {
        mocks.get.mockResolvedValue(summary({ overrides_unreadable: true, month_unconfirmed_requests: 2, enforced: false }));
        mocks.save.mockRejectedValue(new Error('上限は 0.01〜10,000 米ドルで入力してください'));
        render(<AiCostPanel />);
        expect(await screen.findByText(/保存した上限を読めない/)).toBeInTheDocument();
        expect(screen.getByText(/今月のうち 2 回は使用量が届かず/)).toBeInTheDocument();
        expect(screen.getByText(/上限と費用の記録は働きません/)).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: '上限を保存' }));
        expect(await screen.findByText('上限は 0.01〜10,000 米ドルで入力してください')).toBeInTheDocument();
    });
});
