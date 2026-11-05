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

    it('通信できているが進捗が変わらない場合は既存のstall警告を表示する', () => {
        render(<ImportProgressCard />);

        expect(screen.getByText(/進捗が5分間更新されていません/)).toBeVisible();
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
    });
});
