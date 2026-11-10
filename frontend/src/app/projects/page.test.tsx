import React from 'react';
import { render, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ list: vi.fn() }));
vi.mock('next/navigation', () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock('@/services/api', () => ({ projectsApi: { list: mocks.list } }));
vi.mock('@/store/useAuthStore', () => ({ useAuthStore: () => ({ user: null, checkAuth: vi.fn() }) }));

import ProjectsPage from './page';

beforeEach(() => { mocks.list.mockReset(); });

describe('案件一覧の数量安全表示', () => {
    it('未確定の部分計算は小計と未解決件数を表示し、0.001をゼロへ丸めない', async () => {
        mocks.list.mockResolvedValue({ data: { projects: [{
            id: 'partial', name: '部分計算', created_at: '2026-11-09',
            calculation_status: 'partial', total_formwork_area: 4, total_concrete_volume: 0.001,
            completion: { status: 'partial', calculated_count: 1, excluded_count: 1, unconfirmed_count: 2 },
        }] } });
        render(<ProjectsPage />);
        expect(await screen.findByText('未確定・一部計算')).toBeInTheDocument();
        expect(screen.getByText('型枠面積（小計）')).toBeInTheDocument();
        expect(screen.getByText('コンクリート（小計）')).toBeInTheDocument();
        expect(screen.getByText('未計算 1件・未確認 2件')).toBeInTheDocument();
        expect(screen.getByText('0.001 m³')).toBeInTheDocument();
        const card = screen.getByText('部分計算').closest('[data-testid=project-card]') as HTMLElement;
        expect(within(card).queryByText('✓ 計算済み')).not.toBeInTheDocument();
    });

    it('保存された真のゼロと未保存を区別する', async () => {
        mocks.list.mockResolvedValue({ data: { projects: [{
            id: 'zero', name: 'ゼロ保存済み', created_at: '2026-11-09', calculation_status: 'calculated',
            total_formwork_area: 0, total_concrete_volume: 0,
        }, {
            id: 'missing', name: '未保存', created_at: '2026-11-09', calculation_status: 'not_calculated',
            total_formwork_area: null, total_concrete_volume: null,
        }] } });
        render(<ProjectsPage />);
        await screen.findByText('ゼロ保存済み');
        expect(screen.getByText('0.00 m²')).toBeInTheDocument();
        expect(screen.getByText('0.000 m³')).toBeInTheDocument();
        const missingCard = screen.getByText('未保存').closest('[data-testid=project-card]') as HTMLElement;
        expect(within(missingCard).getByText('未計算')).toBeInTheDocument();
        expect(within(missingCard).queryByText('0.000 m³')).not.toBeInTheDocument();
    });
    it('図面未確認・確認不能と再確認理由を部材件数とは別に示し、安全小計を維持する', async () => {
        mocks.list.mockResolvedValue({ data: { projects: [{
            id: 'coverage', name: '図面再確認', created_at: '2026-11-09', calculation_status: 'partial',
            total_formwork_area: 4, total_concrete_volume: 0.001,
            completion: { status: 'partial', calculated_count: 1, excluded_count: 0, unconfirmed_count: 0,
                drawing_coverage: { status: 'partial', review_state: 'stale', total_page_count: 3,
                    reviewed_page_count: 0, excluded_page_count: 0, pending_page_count: 2, failed_page_count: 1,
                    unresolved_page_count: 3, issues: ['図面が変更されたため再照合してください'] },
            },
        }] } });
        render(<ProjectsPage />);
        const card = (await screen.findByText('図面再確認')).closest('[data-testid=project-card]') as HTMLElement;
        const scoped = within(card);
        expect(scoped.getByText('図面未確認 2頁・確認不能 1頁')).toBeInTheDocument();
        expect(scoped.getByText('図面が変更されたため再照合してください')).toBeInTheDocument();
        expect(scoped.getByText('未計算 0件・未確認 0件')).toBeInTheDocument();
        expect(scoped.getByText('型枠面積（小計）')).toBeInTheDocument();
        expect(scoped.getByText('4.00 m²')).toBeInTheDocument();
        expect(scoped.getByText('0.001 m³')).toBeInTheDocument();
        expect(scoped.queryByText('✓ 計算済み')).not.toBeInTheDocument();
    });

    it('図面確認済みと図面なしの案件には図面未完了の警告を出さない', async () => {
        mocks.list.mockResolvedValue({ data: { projects: [{
            id: 'complete', name: '照合済み', created_at: '2026-11-09', calculation_status: 'calculated',
            total_formwork_area: 4, total_concrete_volume: 0.001,
            completion: { status: 'complete', calculated_count: 1, excluded_count: 0, unconfirmed_count: 0,
                drawing_coverage: { status: 'complete', review_state: 'current', total_page_count: 1,
                    reviewed_page_count: 1, excluded_page_count: 0, pending_page_count: 0, failed_page_count: 0,
                    unresolved_page_count: 0, issues: [] },
            },
        }, { id: 'no-drawings', name: '図面なし', created_at: '2026-11-09', calculation_status: 'calculated' }] } });
        render(<ProjectsPage />);
        await screen.findByText('照合済み');
        expect(screen.queryByLabelText('図面照合の未完了')).not.toBeInTheDocument();
    });

});
