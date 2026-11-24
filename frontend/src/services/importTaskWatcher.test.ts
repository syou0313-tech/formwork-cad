import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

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

    afterEach(() => {
        vi.clearAllTimers();
        vi.useRealTimers();
    });

    it('通信断が続いても処理失敗とは断定せず、最後の進捗と取得不能を表示する', async () => {
        mocks.getTaskStatus
            .mockResolvedValueOnce({ status: 'RUNNING', result: { progress: 42 } })
            .mockRejectedValue(new Error('offline'));
        importTaskWatcher.start({
            taskId: 'task-offline', projectId: 'project-1', floorId: 'floor-1',
        });

        await vi.advanceTimersByTimeAsync(304000);

        expect(mocks.setActiveImportTask).toHaveBeenLastCalledWith(
            expect.objectContaining({
                taskId: 'task-offline',
                status: 'RUNNING',
                lastResult: { progress: 42 },
                statusUnavailable: true,
                stalledSince: expect.any(Number),
            }),
        );
        expect(mocks.toastError).not.toHaveBeenCalled();
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(sessionStorage.getItem('formwork.activeImportTask')).toContain('task-offline');
    });

    it('AI の応答待ちの実況が変わっている間は、進捗が同じでも詰まった扱いにしない', async () => {
        // 処理担当は AI の応答を受け取っている間、30 秒ごとに ai_note（経過）だけを書き換える。
        // 進捗の % と文は 10 分近く変わらない。これを「5分間更新なし」と数えると、利用者が読取の途中で中止してしまう
        let seconds = 0;
        mocks.getTaskStatus.mockImplementation(async () => {
            seconds += 2;
            const note = `AIが図面を読んでいます（${Math.floor(seconds / 30) * 30}秒経過）`;
            return { status: 'RUNNING', result: { progress: 15, phase: 'AI_EXTRACT', message: '解析しています', ai_note: note } };
        });
        importTaskWatcher.start({ taskId: 'task-long', projectId: 'project-1', floorId: 'floor-1' });

        await vi.advanceTimersByTimeAsync(9 * 60 * 1000);

        const last = mocks.setActiveImportTask.mock.lastCall?.[0];
        expect(last).toEqual(expect.objectContaining({ taskId: 'task-long', status: 'RUNNING', stalledSince: null }));
        expect(last.lastResult.ai_note).toContain('経過');
    });

    it('実況も進捗も 5 分変わらなければ、詰まっている可能性として示す', async () => {
        mocks.getTaskStatus.mockResolvedValue({
            status: 'RUNNING',
            result: { progress: 15, phase: 'AI_EXTRACT', message: '解析しています', ai_note: 'AIが図面を読んでいます（30秒経過）' },
        });
        importTaskWatcher.start({ taskId: 'task-stuck', projectId: 'project-1', floorId: 'floor-1' });

        await vi.advanceTimersByTimeAsync(4 * 60 * 1000);
        expect(mocks.setActiveImportTask.mock.lastCall?.[0].stalledSince).toBeNull();
        await vi.advanceTimersByTimeAsync(70 * 1000);
        expect(mocks.setActiveImportTask.mock.lastCall?.[0].stalledSince).toEqual(expect.any(Number));
    });

    it('通信が戻れば同じタスクの監視へ復帰し、取得不能表示を解除する', async () => {
        mocks.getTaskStatus
            .mockRejectedValueOnce(new Error('offline'))
            .mockResolvedValue({ status: 'RUNNING', result: { progress: 60 } });
        importTaskWatcher.start({
            taskId: 'task-recovered', projectId: 'project-1', floorId: 'floor-1',
        });

        await vi.advanceTimersByTimeAsync(2000);
        expect(mocks.setActiveImportTask).toHaveBeenLastCalledWith(
            expect.objectContaining({ statusUnavailable: true }),
        );
        await vi.advanceTimersByTimeAsync(2000);
        const recovered = mocks.setActiveImportTask.mock.calls.at(-1)?.[0];
        expect(recovered).toMatchObject({
            taskId: 'task-recovered', status: 'RUNNING', lastResult: { progress: 60 },
        });
        expect(recovered.statusUnavailable).not.toBe(true);
        expect(mocks.getTaskStatus.mock.calls).toEqual([
            ['task-recovered'],
            ['task-recovered'],
        ]);
    });

    it('遅い進捗リクエストが終わるまで同じタスクへの要求を重ねない', async () => {
        let resolveStatus!: (value: unknown) => void;
        mocks.getTaskStatus.mockImplementationOnce(() => new Promise(resolve => {
            resolveStatus = resolve;
        }));
        importTaskWatcher.start({
            taskId: 'task-slow', projectId: 'project-1', floorId: 'floor-1',
        });

        await vi.advanceTimersByTimeAsync(8000);
        expect(mocks.getTaskStatus).toHaveBeenCalledTimes(1);
        resolveStatus({ status: 'RUNNING', result: { progress: 30 } });
        await vi.advanceTimersByTimeAsync(0);
        expect(mocks.setActiveImportTask).toHaveBeenLastCalledWith(
            expect.objectContaining({ taskId: 'task-slow', status: 'RUNNING' }),
        );
    });

    it('15秒の通信タイムアウト後も最後の進捗を保ち、次のポーリングで復帰する', async () => {
        mocks.getTaskStatus
            .mockResolvedValueOnce({ status: 'RUNNING', result: { progress: 42 } })
            .mockImplementationOnce(() => new Promise((_resolve, reject) => {
                setTimeout(() => reject(new Error('timeout of 15000ms exceeded')), 15000);
            }))
            .mockResolvedValue({ status: 'RUNNING', result: { progress: 60 } });
        importTaskWatcher.start({
            taskId: 'task-timeout', projectId: 'project-1', floorId: 'floor-1',
        });

        await vi.advanceTimersByTimeAsync(18000);
        expect(mocks.getTaskStatus).toHaveBeenCalledTimes(2);
        await vi.advanceTimersByTimeAsync(1000);
        expect(mocks.setActiveImportTask).toHaveBeenLastCalledWith(expect.objectContaining({
            taskId: 'task-timeout', status: 'RUNNING',
            lastResult: { progress: 42 }, statusUnavailable: true,
        }));
        expect(sessionStorage.getItem('formwork.activeImportTask')).toContain('task-timeout');
        expect(mocks.toastError).not.toHaveBeenCalled();
        await vi.advanceTimersByTimeAsync(1000);
        expect(mocks.getTaskStatus).toHaveBeenCalledTimes(3);
        const recovered = mocks.setActiveImportTask.mock.calls.at(-1)?.[0];
        expect(recovered).toMatchObject({
            taskId: 'task-timeout', status: 'RUNNING', lastResult: { progress: 60 },
        });
        expect(recovered.statusUnavailable).not.toBe(true);
    });

    it('進捗リクエスト自体が5分応答しなくても取得不能を示し、要求を重ねない', async () => {
        mocks.getTaskStatus.mockImplementationOnce(() => new Promise(() => {}));
        importTaskWatcher.start({
            taskId: 'task-hanging', projectId: 'project-1', floorId: 'floor-1',
        });

        await vi.advanceTimersByTimeAsync(304000);

        expect(mocks.getTaskStatus).toHaveBeenCalledTimes(1);
        expect(mocks.setActiveImportTask).toHaveBeenLastCalledWith(
            expect.objectContaining({
                taskId: 'task-hanging', status: 'PENDING', statusUnavailable: true,
            }),
        );
        expect(mocks.toastError).not.toHaveBeenCalled();
    });

    it('追跡対象の切替後に届く旧タスク完了を無視し、新タスクの監視を維持する', async () => {
        let resolveOld!: (value: unknown) => void;
        mocks.getTaskStatus
            .mockImplementationOnce(() => new Promise(resolve => { resolveOld = resolve; }))
            .mockResolvedValue({ status: 'RUNNING', result: { progress: 25 } });
        importTaskWatcher.start({
            taskId: 'task-old', projectId: 'project-1', floorId: 'floor-1',
        });
        await vi.advanceTimersByTimeAsync(2000);
        importTaskWatcher.start({
            taskId: 'task-new', projectId: 'project-1', floorId: 'floor-1',
        });
        resolveOld({ status: 'COMPLETED', result: { members_created: 3 } });
        await vi.advanceTimersByTimeAsync(0);
        await vi.advanceTimersByTimeAsync(2000);

        expect(mocks.setActiveImportTask).toHaveBeenLastCalledWith(
            expect.objectContaining({ taskId: 'task-new', status: 'RUNNING' }),
        );
        expect(mocks.getTaskStatus).toHaveBeenLastCalledWith('task-new');
        expect(mocks.fetchProject).not.toHaveBeenCalled();
        expect(sessionStorage.getItem('formwork.activeImportTask')).toContain('task-new');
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

    it('計算まで済んだ取込の警告（一部の部材が要確認）は、復元や再計算を求めず、次にすることへ送る', async () => {
        mocks.fetchProject.mockResolvedValue(true);
        mocks.getTaskStatus.mockResolvedValue({
            status: 'COMPLETED',
            result: { status: 'warning', members_created: 66, data_committed: true, calculation_completed: true,
                warning: '一部の部材（1件）の通り芯参照を解決できませんでした。該当部材は要確認にしました。' },
        });
        importTaskWatcher.start({ taskId: 'task-w', projectId: 'project-1', floorId: 'floor-1', toastId: 'toast-w' });
        await vi.advanceTimersByTimeAsync(2000);
        const warning = mocks.toastWarning.mock.calls[0][0];
        expect(warning).toContain('部材 66 件');
        expect(warning).toContain('通り芯参照');
        expect(warning).toContain('次にすること');
        expect(warning).not.toMatch(/復元|再計算|読めなかった頁/);

        // 読めなかった頁があれば、警告があっても必ず伝える
        mocks.toastWarning.mockClear();
        mocks.getTaskStatus.mockResolvedValue({
            status: 'COMPLETED',
            result: { status: 'warning', members_created: 9, data_committed: true, calculation_completed: true,
                pages: [{ page: 1, status: 'done' }, { page: 2, status: 'failed' }], warning: '柱を1本も検出できませんでした' },
        });
        importTaskWatcher.start({ taskId: 'task-f', projectId: 'project-1', floorId: 'floor-1', toastId: 'toast-f' });
        await vi.advanceTimersByTimeAsync(2000);
        expect(mocks.toastWarning.mock.calls[0][0]).toContain('読めなかった頁が 1 頁あります（入った部材はそのままです）。柱を1本も検出できませんでした。次に');
    });

    it('失敗の通知は表示用の文だけを使い、生の例外文を出さない', async () => {
        mocks.getTaskStatus.mockResolvedValue({
            status: 'FAILED',
            error: 'psycopg.errors.Foo host=10.0.0.1',
            result: { status: 'failed' },
        });

        importTaskWatcher.start({
            taskId: 'task-raw-error',
            projectId: 'project-1',
            floorId: 'floor-1',
            toastId: 'toast-raw-error',
        });
        await vi.advanceTimersByTimeAsync(2000);

        expect(mocks.toastError).toHaveBeenCalledWith(
            'AI解析に失敗しました',
            expect.objectContaining({ id: 'toast-raw-error' }),
        );
    });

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
