/**
 * 型枠面積の列の表示（2026-11-06 B-3）
 *
 * 固定する仕様:
 *   - 値が無いものを 0 や「-」にせず「未計算」と出す（計算スキップで 0 が保存される経路を含む）
 *   - 要再計算の間は、保存値が変更前の値であることを分かるようにする
 *   - 人の確定値（ロック）は状態に左右されない
 *   - 表示の整形だけで、値そのものは変えない
 */
import React from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen } from '@testing-library/react';

vi.mock('sonner', () => ({
    toast: { info: vi.fn(), success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));
vi.mock('@/services/api', () => ({
    membersApi: {}, projectsApi: {}, calculationApi: {},
}));

import { AreaCell, AreaHeader, areaCellDisplay, STALE_AREA_TITLE } from '@/components/spreadsheet/AreaCell';
import { useProjectStore } from '@/store/useProjectStore';

describe('areaCellDisplay', () => {
    const base = { projectStale: false, isLocked: false, needsReview: false, reviewReason: null };

    it('値が無ければ「未計算」', () => {
        expect(areaCellDisplay({ ...base, value: null })).toEqual({ text: '未計算', tone: 'uncalculated' });
        expect(areaCellDisplay({ ...base, value: undefined })).toEqual({ text: '未計算', tone: 'uncalculated' });
    });

    it('数でない値も「未計算」（0 や - にしない）', () => {
        expect(areaCellDisplay({ ...base, value: 'x' }).text).toBe('未計算');
        expect(areaCellDisplay({ ...base, value: Number.NaN }).text).toBe('未計算');
    });

    it('計算済みの値は小数 2 桁で出す', () => {
        expect(areaCellDisplay({ ...base, value: 11.2 })).toEqual({ text: '11.20', tone: 'normal' });
    });

    it('0 で要確認の部材は計算スキップなので「未計算」とし、理由を添える', () => {
        expect(areaCellDisplay({ ...base, value: 0, needsReview: true, reviewReason: '寸法が不足' }))
            .toEqual({ text: '未計算', tone: 'uncalculated', title: '寸法が不足' });
    });

    it('0 でも要確認でなければ 0.00（本当の 0 を隠さない）', () => {
        expect(areaCellDisplay({ ...base, value: 0 })).toEqual({ text: '0.00', tone: 'normal' });
    });

    it('0 より大きければ要確認でも値を出す', () => {
        expect(areaCellDisplay({ ...base, value: 3, needsReview: true, reviewReason: '要確認' }).text).toBe('3.00');
    });

    it('要再計算の間は薄く出して変更前の値だと説明する', () => {
        expect(areaCellDisplay({ ...base, value: 11.2, projectStale: true }))
            .toEqual({ text: '11.20', tone: 'stale', title: STALE_AREA_TITLE });
        expect(STALE_AREA_TITLE).toBe('変更前の保存値です。積算を実行すると更新されます');
    });

    it('要再計算でも値が無ければ「未計算」', () => {
        expect(areaCellDisplay({ ...base, value: null, projectStale: true }).text).toBe('未計算');
    });

    it('ロックされた部材は人の確定値なので要再計算でもそのまま', () => {
        expect(areaCellDisplay({ ...base, value: 11.2, isLocked: true, projectStale: true }))
            .toEqual({ text: '11.20', tone: 'normal' });
        expect(areaCellDisplay({ ...base, value: 0, isLocked: true, needsReview: true, reviewReason: 'x' }))
            .toEqual({ text: '0.00', tone: 'normal' });
    });

    it('ロックされていても値が無ければ確定値を作らない', () => {
        expect(areaCellDisplay({ ...base, value: null, isLocked: true }).text).toBe('未計算');
    });
});

describe('状態を購読する表示', () => {
    afterEach(() => {
        useProjectStore.setState({ currentProject: null } as never);
    });

    const setStale = (stale: string | null) => {
        useProjectStore.setState({
            currentProject: { id: 'p', floors: [], calculation_stale_at: stale },
        } as never);
    };

    it('セルは案件の要再計算に合わせて、作り直されずに変わる', () => {
        setStale(null);
        render(<AreaCell value={11.2} member={{ is_locked: false } as never} />);
        const el = screen.getByText('11.20');
        expect(el).not.toHaveAttribute('title');
        act(() => setStale('2026-11-06T00:00:00Z'));
        expect(screen.getByText('11.20')).toBe(el);
        expect(el).toHaveAttribute('title', STALE_AREA_TITLE);
        expect(el.getAttribute('data-area-tone')).toBe('stale');
    });

    it('見出しは要再計算の間だけ「変更前の値」を添える', () => {
        setStale(null);
        render(<AreaHeader />);
        expect(screen.getByText('型枠面積 (m²)')).toBeInTheDocument();
        expect(screen.queryByText('変更前の値')).toBeNull();
        act(() => setStale('2026-11-06T00:00:00Z'));
        expect(screen.getByText('変更前の値')).toBeInTheDocument();
    });
});
