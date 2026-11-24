import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ActiveImportTask } from '@/store/useProjectStore';

const mocks = vi.hoisted(() => ({
    activeImportTask: null as ActiveImportTask | null,
}));

vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: (selector: (state: typeof mocks) => unknown) => selector(mocks),
}));
vi.mock('@/services/importTaskWatcher', () => ({
    importTaskWatcher: { cancel: vi.fn() },
}));

import { ImportProgressCard } from './ImportProgressCard';

describe('ImportProgressCard monitoring failures', () => {
    beforeEach(() => {
        mocks.activeImportTask = {
            taskId: 'task-1', projectId: 'project-1', floorId: 'floor-1',
            startedAt: Date.now() - 360000,
            status: 'RUNNING', lastResult: { progress: 42 },
            stalledSince: Date.now() - 300001,
        };
    });
    afterEach(cleanup);

    it('通信断は処理停止と断定せず、再取込禁止と自動復帰を案内する', () => {
        mocks.activeImportTask!.statusUnavailable = true;
        render(<ImportProgressCard />);

        expect(screen.getByRole('status')).toHaveTextContent('進捗を確認できません');
        expect(screen.getByRole('status')).toHaveTextContent('接続が戻ると自動で確認');
        expect(screen.getByRole('status')).toHaveTextContent('同じ図面を再取込しないで');
        expect(screen.queryByText(/処理が詰まっている可能性/)).not.toBeInTheDocument();
        expect(screen.getByRole('button', { name: '中止する' })).toBeVisible();
    });

    it('通信復帰後は取得不能の案内を解除する', () => {
        mocks.activeImportTask!.statusUnavailable = true;
        const { rerender } = render(<ImportProgressCard />);
        mocks.activeImportTask = {
            ...mocks.activeImportTask!, statusUnavailable: false, stalledSince: null,
        };
        rerender(<ImportProgressCard />);

        expect(screen.queryByRole('status')).not.toBeInTheDocument();
        expect(screen.queryByText(/処理が詰まっている可能性/)).not.toBeInTheDocument();
    });

    it('終わった取込は、確認が必要な点を頁の番号つきで並べる（途中では出さない）', () => {
        const warnings = [
            { code: 'W_COLUMNS_END_BELOW', message: '柱リストでこの階に無い符号の柱 5 本を、下の階で終わる柱として外しました（C3 2 本・C5 3 本）。', page: 39 },
            { code: 'W_LABEL_READING_UNPLACED', message: '図面の符号 3 個は位置を決められず、部材にしていません（b12・b13・S15）。', page: 39 },
        ];
        mocks.activeImportTask = { ...mocks.activeImportTask!, stalledSince: null, lastResult: { progress: 60, warnings } };
        const { rerender } = render(<ImportProgressCard />);
        expect(screen.queryByRole('region', { name: '確認が必要な点' })).not.toBeInTheDocument();

        mocks.activeImportTask = {
            ...mocks.activeImportTask!, status: 'COMPLETED',
            lastResult: { progress: 100, status: 'warning', message: '一括取込完了（警告2件）', warnings },
        };
        rerender(<ImportProgressCard />);
        const region = screen.getByRole('region', { name: '確認が必要な点' });
        expect(region).toHaveTextContent('確認が必要な点（2 件）');
        expect(region).toHaveTextContent('p39: 柱リストでこの階に無い符号の柱 5 本を、下の階で終わる柱として外しました');
        expect(region).toHaveTextContent('p39: 図面の符号 3 個は位置を決められず');
    });

    it('通信できているが進捗が変わらない場合は既存のstall警告を表示する', () => {
        render(<ImportProgressCard />);

        expect(screen.getByText(/進捗が5分間更新されていません/)).toBeVisible();
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });
});

describe('費用の上限で止めた頁', () => {
    afterEach(cleanup);

    it('読めなかった頁（✕）と区別して、理由を出す', () => {
        mocks.activeImportTask = {
            taskId: 'task-1', projectId: 'project-1', floorId: 'floor-1', startedAt: Date.now(), status: 'COMPLETED', stalledSince: null,
            lastResult: { progress: 100, pages: [
                { page: 2, role: 'FLOOR_PLAN', status: 'done', members_created: 12 },
                { page: 3, role: 'FLOOR_PLAN', status: 'failed' },
                { page: 4, role: 'FLOOR_PLAN', status: 'failed', stop_reason: 'cost_limit' },
            ] },
        };
        render(<ImportProgressCard />);
        expect(screen.getByText('p2 ✓12')).toBeInTheDocument();
        expect(screen.getByText('p3 ✕')).toBeInTheDocument();
        expect(screen.getByText('p4 費用の上限で停止')).toHaveAttribute('title', 'p4：AIの費用の上限で止めました');
    });
});
