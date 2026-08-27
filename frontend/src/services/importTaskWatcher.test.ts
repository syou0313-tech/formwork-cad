import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    getTaskStatus: vi.fn(),
    fetchProject: vi.fn(),
    setActiveImportTask: vi.fn(),
    toastSuccess: vi.fn(),
    toastWarning: vi.fn(),
    toastError: vi.fn(),
    toastInfo: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: {
        success: mocks.toastSuccess,
        warning: mocks.toastWarning,
        error: mocks.toastError,
        info: mocks.toastInfo,
    },
}));

vi.mock('@/services/api', () => ({
    spatialCalcApi: { getTaskStatus: mocks.getTaskStatus },
}));

const storeState = {
    currentProject: {
        id: 'project-1',
        floors: [{ id: 'floor-1', members: [] }],
    },
    confidenceThreshold: 0.7,
    activeImportTask: null,
    fetchProject: mocks.fetchProject,
    setActiveImportTask: mocks.setActiveImportTask,
    setAiReviewMode: vi.fn(),
};

vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: { getState: () => storeState },
}));

import { importTaskWatcher } from './importTaskWatcher';

describe('importTaskWatcher', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        vi.clearAllMocks();
        sessionStorage.clear();
        mocks.fetchProject.mockResolvedValue(false);
        mocks.getTaskStatus.mockResolvedValue({
            status: 'COMPLETED',
            result: { members_created: 3 },
        });
    });

    it('取込完了後の再取得失敗を成功表示にせず、再取込を促さない', async () => {
        importTaskWatcher.start({
            taskId: 'task-1',
            projectId: 'project-1',
            floorId: 'floor-1',
            toastId: 'toast-1',
        });

        await vi.advanceTimersByTimeAsync(2000);

        expect(mocks.fetchProject).toHaveBeenCalledWith(
            'project-1',
            { onlyIfCurrent: true },
        );
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.toastWarning).toHaveBeenCalledWith(
            expect.stringContaining('同じ図面を再取込せず'),
            expect.objectContaining({ id: 'toast-1' }),
        );
    });

    it.each(['partial', 'warning'])(
        '保存済み%s完了は再取得し、成功表示せず再計算・復元を案内する',
        async (status) => {
            mocks.fetchProject.mockResolvedValue(true);
            mocks.getTaskStatus.mockResolvedValue({
                status: 'COMPLETED',
                result: {
                    status,
                    members_created: 4,
                    data_committed: true,
                    calculation_completed: false,
                    warning: '後段計算に失敗しました',
                },
            });

            importTaskWatcher.start({
                taskId: `task-${status}`,
                projectId: 'project-1',
                floorId: 'floor-1',
                toastId: `toast-${status}`,
            });
            await vi.advanceTimersByTimeAsync(2000);

            expect(mocks.fetchProject).toHaveBeenCalledWith(
                'project-1',
                { onlyIfCurrent: true },
            );
            expect(mocks.toastSuccess).not.toHaveBeenCalled();
            const warning = mocks.toastWarning.mock.calls[0][0];
            expect(warning).toContain('保存済み');
            expect(warning).toContain('同じ図面を再取込せず');
            expect(warning).toContain('再計算');
            expect(warning).toContain('復元');
        },
    );

    it('保存後に中止された取込は案件を再取得して再取込禁止を警告する', async () => {
        mocks.fetchProject.mockResolvedValue(true);
        mocks.getTaskStatus.mockResolvedValue({
            status: 'FAILED',
            result: { status: 'cancelled', data_may_be_partial: true },
        });

        importTaskWatcher.start({
            taskId: 'task-cancelled',
            projectId: 'project-1',
            floorId: 'floor-1',
            toastId: 'toast-cancelled',
        });
        await vi.advanceTimersByTimeAsync(2000);

        expect(mocks.fetchProject).toHaveBeenCalledWith(
            'project-1',
            { onlyIfCurrent: true },
        );
        expect(mocks.toastInfo).not.toHaveBeenCalled();
        expect(mocks.toastWarning).toHaveBeenCalledWith(
            expect.stringContaining('同じ図面を再取込せず'),
            expect.objectContaining({ id: 'toast-cancelled' }),
        );
    });
});
