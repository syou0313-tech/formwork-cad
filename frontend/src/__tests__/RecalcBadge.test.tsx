import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';

vi.mock('sonner', () => ({
    toast: { info: vi.fn(), success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));
vi.mock('@/services/api', () => ({
    membersApi: {}, projectsApi: {}, calculationApi: {},
}));

import { RecalcBadge } from '@/features/calculation/RecalcBadge';
import { useProjectStore } from '@/store/useProjectStore';

const STALE_AT = '2026-11-15T00:00:00Z';

function setProject(staleAt: string | null, reason: string | null = '部材の更新') {
    useProjectStore.setState({
        currentProject: {
            id: 'p', floors: [], calculation_stale_at: staleAt, calculation_stale_reason: reason,
        },
    } as never);
}

describe('RecalcBadge', () => {
    afterEach(() => {
        act(() => useProjectStore.setState({ currentProject: null } as never));
    });

    it('案件がない時と、要再計算の印がない時は表示しない', () => {
        render(<RecalcBadge />);
        expect(screen.queryByTestId('recalc-badge')).toBeNull();
        act(() => setProject(null, '再計算開始'));
        expect(screen.queryByTestId('recalc-badge')).toBeNull();
    });

    it.each([
        ['入力の変更', '部材の更新', '部材の更新'],
        ['再計算の開始', '再計算開始', '再計算開始'],
        ['理由未設定', null, '計算の未完了'],
    ])('%sでも保存値の新旧を断定せず、途中更新の可能性と次の操作を伝える', (_case, reason, displayedReason) => {
        setProject(STALE_AT, reason);
        render(<RecalcBadge />);
        const badge = screen.getByTestId('recalc-badge');
        const title = badge.getAttribute('title');

        expect(badge).toHaveTextContent('再計算が必要です');
        expect(badge).toHaveTextContent(displayedReason!);
        expect(title).toContain('現在の入力・設定での計算が完了していません');
        expect(title).toContain('保存済みの数量には、途中まで更新された値が含まれる場合があります');
        expect(title).toContain('提出前に再計算してください');
        expect(title).not.toContain('変更前の数量');
        expect(title).not.toContain('まだ再計算していません');
        expect(screen.queryByRole('button')).toBeNull();
    });

    it('一度押すと再計算を一度呼び、印が消えると表示も消える', () => {
        setProject(STALE_AT);
        const recalculate = vi.fn();
        render(<RecalcBadge onRecalculate={recalculate} />);

        fireEvent.click(screen.getByRole('button', { name: /再計算が必要です/ }));
        expect(recalculate).toHaveBeenCalledTimes(1);
        expect(screen.getByTestId('recalc-badge')).toBeInTheDocument();

        act(() => setProject(null));
        expect(screen.queryByTestId('recalc-badge')).toBeNull();
        expect(recalculate).toHaveBeenCalledTimes(1);
    });
});
