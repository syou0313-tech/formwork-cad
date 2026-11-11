import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    calculationGet: vi.fn(),
    calculationModalProps: vi.fn(),
    calculationRecalc: vi.fn(),
    cancelTask: vi.fn(),
    confirmReadinessGate: vi.fn(),
    fetchProject: vi.fn(),
    getTaskStatus: vi.fn(),
    toastError: vi.fn(),
    toastInfo: vi.fn(),
    toastLoading: vi.fn(),
    toastPromise: vi.fn(),
    toastSuccess: vi.fn(),
    toastWarning: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: {
        error: mocks.toastError,
        info: mocks.toastInfo,
        loading: mocks.toastLoading,
        promise: mocks.toastPromise,
        success: mocks.toastSuccess,
        warning: mocks.toastWarning,
    },
}));

vi.mock('@/services/api', () => ({
    calculationApi: {
        get: mocks.calculationGet,
        recalc: mocks.calculationRecalc,
    },
    spatialCalcApi: {
        cancelTask: mocks.cancelTask,
        getTaskStatus: mocks.getTaskStatus,
    },
    apiErrorStatus: (e: { response?: { status?: number } }) => e?.response?.status,
}));

vi.mock('@/store/useProjectStore', () => {
    const project = {
        id: 'project-1',
        name: '案件1',
        settings: {},
        floors: [{
            id: 'floor-1',
            name: '1F',
            elevation: 0,
            story_height: 3,
            members: [],
        }],
    };
    const state = {
        currentProject: project,
        currentFloorId: 'floor-1',
        selectedMemberIds: [],
        setCurrentFloor: vi.fn(),
        selectMember: vi.fn(),
        clearSelection: vi.fn(),
        showAllFloors: false,
        toggleShowAllFloors: vi.fn(),
        fetchProject: mocks.fetchProject,
    };
    return {
        useProjectStore: Object.assign(() => state, { getState: () => state }),
    };
});

vi.mock('@/features/readiness/ReadinessChips', () => ({
    confirmReadinessGate: mocks.confirmReadinessGate,
}));

vi.mock('@/features/readiness/NextActionGuide', () => ({ NextActionGuide: () => null }));
vi.mock('./CalculationModal', () => ({
    CalculationModal: (props: { isOpen: boolean }) => {
        mocks.calculationModalProps(props);
        return props.isOpen ? <div data-testid="calculation-modal">積算結果</div> : null;
    },
}));
vi.mock('./MemberGroup', () => ({ MemberGroup: () => null }));
vi.mock('../features/editor/components/AIAnalysisPanel', () => ({ AIAnalysisPanel: () => null }));
vi.mock('./MLITExportPanel', () => ({ MLITExportPanel: () => null }));
vi.mock('./AccuracyCheckModal', () => ({ AccuracyCheckModal: () => null }));
vi.mock('./DimensionOracleModal', () => ({ DimensionOracleModal: () => null }));
vi.mock('./ApprovalModal', () => ({ ApprovalModal: () => null }));
vi.mock('./CalculationDetailPanel', () => ({ CalculationDetailPanel: () => null }));
vi.mock('./MemberEditor', () => ({ MemberEditor: () => null }));
vi.mock('./WarningList', () => ({ WarningList: () => null }));
vi.mock('./AIVisionImportPanel', () => ({ AIVisionImportPanel: () => null }));
vi.mock('@/features/import-wizard/ImportWizard', () => ({ ImportWizard: () => null }));
vi.mock('./GridEditor', () => ({ GridEditor: () => null }));

import Sidebar from './Sidebar';

const calculationReport = {
    project_id: 'project-1',
    total_formwork_area: 10,
    total_concrete_volume: 5,
    by_floor: {},
    by_type: {},
    details: [],
};

async function startAndPollCalculation(taskStatus: Record<string, unknown>) {
    mocks.getTaskStatus.mockResolvedValue(taskStatus);
    render(<Sidebar />);

    fireEvent.click(screen.getByRole('button', { name: '厳密積算を実行' }));
    await act(async () => {
        await Promise.resolve();
        await vi.advanceTimersByTimeAsync(2_000);
        await vi.advanceTimersByTimeAsync(500);
    });
}

describe('Sidebar の積算完了通知', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        vi.clearAllMocks();
        mocks.confirmReadinessGate.mockResolvedValue(true);
        mocks.calculationRecalc.mockResolvedValue({ data: { task_id: 'task-1' } });
        mocks.calculationGet.mockResolvedValue({ data: calculationReport });
        mocks.fetchProject.mockResolvedValue(true);
        mocks.toastLoading.mockReturnValue('calculation-toast');
        mocks.toastPromise.mockImplementation((promise, options) => {
            void promise.then((value: unknown) => {
                const success = typeof options.success === 'function'
                    ? options.success(value)
                    : options.success;
                mocks.toastSuccess(success);
            });
        });
    });

    afterEach(() => {
        vi.clearAllTimers();
        vi.useRealTimers();
    });

    it('TaskStatus COMPLETEDでもresultがwarningならgreen successにせず本文を出し、結果と案件を更新する', async () => {
        const message = 'B系統は完了しましたがA式に失敗しました。要再計算です';

        await startAndPollCalculation({
            status: 'COMPLETED',
            result: { status: 'warning', message, progress: 100 },
        });

        expect(mocks.toastWarning).toHaveBeenCalledWith(
            message,
            { id: 'calculation-toast' },
        );
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.calculationGet).toHaveBeenCalledWith('project-1');
        expect(mocks.fetchProject).toHaveBeenCalledWith('project-1');
        expect(screen.queryByTestId('calculation-modal')).not.toBeInTheDocument();
        expect(mocks.calculationModalProps.mock.calls.some(
            ([props]) => (props as { isOpen: boolean }).isOpen,
        )).toBe(false);
    });

    it('warning完了後の結果取得が失敗しても警告本文を保ち、案件更新を試行する', async () => {
        const message = 'B系統は完了しましたがA式に失敗しました。要再計算です';
        mocks.calculationGet.mockRejectedValueOnce(new Error('結果帳票を取得できません'));

        await startAndPollCalculation({
            status: 'COMPLETED',
            result: { status: 'warning', message, progress: 100 },
        });

        expect(mocks.toastWarning).toHaveBeenCalledWith(
            message,
            { id: 'calculation-toast' },
        );
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.toastError).not.toHaveBeenCalled();
        expect(mocks.calculationGet).toHaveBeenCalledWith('project-1');
        expect(mocks.fetchProject).toHaveBeenCalledWith('project-1');
        expect(screen.queryByTestId('calculation-modal')).not.toBeInTheDocument();
        expect(mocks.calculationModalProps.mock.calls.some(
            ([props]) => (props as { isOpen: boolean }).isOpen,
        )).toBe(false);
    });

    it('通常のsuccess完了は従来どおり成功表示し、結果と案件を更新する', async () => {
        await startAndPollCalculation({
            status: 'COMPLETED',
            result: {
                status: 'success',
                message: '計算完了',
                progress: 100,
            },
        });

        expect(mocks.toastSuccess).toHaveBeenCalledWith(
            '積算が完了しました',
            { id: 'calculation-toast' },
        );
        expect(mocks.toastWarning).not.toHaveBeenCalled();
        expect(mocks.calculationGet).toHaveBeenCalledWith('project-1');
        expect(mocks.fetchProject).toHaveBeenCalledWith('project-1');
        expect(screen.getByTestId('calculation-modal')).toBeInTheDocument();
    });

    it('FAILEDは従来どおりerror本文を表示し、成功・警告扱いにしない', async () => {
        await startAndPollCalculation({
            status: 'FAILED',
            error: '計算エンジンで失敗しました',
            result: { status: 'failed' },
        });

        expect(mocks.toastError).toHaveBeenCalledWith(
            'エラーが発生しました: 計算エンジンで失敗しました',
            { id: 'calculation-toast' },
        );
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.toastWarning).not.toHaveBeenCalled();
        expect(mocks.calculationGet).not.toHaveBeenCalled();
        expect(mocks.fetchProject).not.toHaveBeenCalled();
    });

    it('FAILEDは表示用の文を出し、生の例外文は出さない', async () => {
        const secret = '(psycopg.errors.Foo) [SQL: UPDATE 柱A] host=10.0.0.1';
        await startAndPollCalculation({
            status: 'FAILED',
            error: secret,
            result: { status: 'failed', message: 'エラー: 処理中に内部エラーが発生しました。' },
        });

        expect(mocks.toastError).toHaveBeenCalledWith(
            'エラーが発生しました: 処理中に内部エラーが発生しました。',
            { id: 'calculation-toast' },
        );
    });

    it('状況の確認が続けて失敗すると通信断を画面に出し、戻れば続ける', async () => {
        for (let i = 0; i < 5; i += 1) mocks.getTaskStatus.mockRejectedValueOnce(new Error('Network Error'));
        mocks.getTaskStatus.mockResolvedValueOnce({ status: 'RUNNING' });
        mocks.getTaskStatus.mockRejectedValueOnce(new Error('Network Error'));
        mocks.getTaskStatus.mockResolvedValue({ status: 'RUNNING' });
        render(<Sidebar />);

        fireEvent.click(screen.getByRole('button', { name: '厳密積算を実行' }));
        await act(async () => {
            await Promise.resolve();
            await vi.advanceTimersByTimeAsync(2_000 * 4);
        });
        expect(screen.queryByText(/サーバーに接続できません/)).toBeNull();

        await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
        expect(screen.getByText(/サーバーに接続できません/)).toBeInTheDocument();
        expect(mocks.toastError).not.toHaveBeenCalled();

        await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
        expect(screen.getAllByText('積算を実行中...').length).toBeGreaterThan(0);
        expect(screen.queryByText(/サーバーに接続できません/)).toBeNull();

        // 戻った後の 1 回の失敗では出さない（数え直している）
        await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
        expect(screen.queryByText(/サーバーに接続できません/)).toBeNull();
    });

    it('35 分を超えても打ち切らず、進んでいる間は今の段と経過を出して待ち続ける', async () => {
        let tick = 0;
        // 処理担当は 30 秒ごとに経過（ai_note）を書く。画面は 2 秒ごとに確かめる
        mocks.getTaskStatus.mockImplementation(async () => {
            tick += 1;
            return { status: 'RUNNING', result: {
                progress: 85, phase: 'FORMWORK', message: '型枠面積を計算中... 2F（3/6階）',
                ai_note: `計算を続けています（${Math.floor(tick / 15)}回目）`,
            } };
        });
        render(<Sidebar />);

        fireEvent.click(screen.getByRole('button', { name: '厳密積算を実行' }));
        await act(async () => {
            await Promise.resolve();
            await vi.advanceTimersByTimeAsync(40 * 60 * 1000);
        });

        expect(mocks.cancelTask).not.toHaveBeenCalled();
        expect(mocks.toastError).not.toHaveBeenCalled();
        expect(screen.getByText('型枠面積を計算中... 2F（3/6階）（経過 40 分）')).toBeInTheDocument();
        expect(screen.queryByText(/止まっている可能性/)).toBeNull();
        // 今の段と経過は、いつも見える通知にも出す（進捗の欄は、階や要確認の多い案件では画面の外へ押し出される）。
        // 同じ通知を書き換える（増やさない）。文が変わった時だけ書き換える（2 秒ごとの確認のたびには書かない）
        const shown = mocks.toastLoading.mock.calls.map(call => call[0]);
        expect(shown[0]).toBe('厳密積算を開始しました...');
        expect(shown).toContain('型枠面積を計算中... 2F（3/6階）（経過 1 分）');
        expect(shown.at(-1)).toBe('型枠面積を計算中... 2F（3/6階）（経過 40 分）');
        expect(mocks.toastLoading.mock.calls.slice(1).every(call => call[1]?.id === 'calculation-toast')).toBe(true);
        expect(new Set(shown).size).toBe(shown.length);
        expect(shown.length).toBeLessThan(50);
    });

    it('進捗が 5 分変わらないと「止まっている可能性」を出し、中止はしない。変われば元の表示に戻る', async () => {
        const stuck = { status: 'RUNNING', result: { progress: 40, phase: 'BATCH_DIFF', message: 'WAL型部材の差分計算中...' } };
        mocks.getTaskStatus.mockResolvedValue(stuck);
        render(<Sidebar />);

        fireEvent.click(screen.getByRole('button', { name: '厳密積算を実行' }));
        await act(async () => {
            await Promise.resolve();
            await vi.advanceTimersByTimeAsync(4 * 60 * 1000);
        });
        expect(screen.queryByText(/止まっている可能性/)).toBeNull();
        expect(screen.getByText('WAL型部材の差分計算中...（経過 4 分）')).toBeInTheDocument();

        await act(async () => { await vi.advanceTimersByTimeAsync(2 * 60 * 1000); });
        expect(screen.getByText(/進捗が \d+ 分間変わっていません。処理が止まっている可能性があります/)).toBeInTheDocument();
        expect(mocks.cancelTask).not.toHaveBeenCalled();
        expect(mocks.toastError).not.toHaveBeenCalled();
        // 止まっている可能性は、いつも見える通知にも出す
        expect(mocks.toastLoading).toHaveBeenCalledWith(
            expect.stringMatching(/進捗が \d+ 分間変わっていません。処理が止まっている可能性があります/), { id: 'calculation-toast' });

        mocks.getTaskStatus.mockResolvedValue({ ...stuck, result: { ...stuck.result, ai_note: '計算を続けています（6分10秒経過）' } });
        await act(async () => { await vi.advanceTimersByTimeAsync(2_000); });
        expect(screen.queryByText(/止まっている可能性/)).toBeNull();
        expect(screen.getByText('WAL型部材の差分計算中...（経過 6 分）')).toBeInTheDocument();
    });

    it('状況の確認が 10 分ずっと失敗し続けたら、中止は送らずに案内して終える', async () => {
        mocks.getTaskStatus.mockRejectedValue(new Error('Network Error'));
        render(<Sidebar />);

        fireEvent.click(screen.getByRole('button', { name: '厳密積算を実行' }));
        await act(async () => {
            await Promise.resolve();
            await vi.advanceTimersByTimeAsync(9 * 60 * 1000);
        });
        expect(screen.getByText(/サーバーに接続できません/)).toBeInTheDocument();
        expect(mocks.toastError).not.toHaveBeenCalled();

        await act(async () => { await vi.advanceTimersByTimeAsync(2 * 60 * 1000); });
        expect(mocks.toastError).toHaveBeenCalledWith(
            expect.stringContaining('積算の状況を確認できない状態が続いています'), { id: 'calculation-toast' });
        expect(mocks.cancelTask).not.toHaveBeenCalled();
        expect(screen.queryByText(/サーバーに接続できません/)).toBeNull();
    });

    it('タスクが無くなった 404 は待ち続けず、結果の確認を案内する', async () => {
        mocks.getTaskStatus.mockRejectedValue({ response: { status: 404 } });
        render(<Sidebar />);

        fireEvent.click(screen.getByRole('button', { name: '厳密積算を実行' }));
        await act(async () => {
            await Promise.resolve();
            await vi.advanceTimersByTimeAsync(2_000);
            await vi.advanceTimersByTimeAsync(500);
        });

        expect(mocks.getTaskStatus).toHaveBeenCalledOnce();
        expect(mocks.toastError).toHaveBeenCalledWith(
            'エラーが発生しました: 積算の状況を確認できなくなりました。画面を更新して結果を確認してください',
            { id: 'calculation-toast' },
        );
    });

    it('cancelledは従来どおり中止としてerror本文を表示する', async () => {
        await startAndPollCalculation({
            status: 'FAILED',
            error: 'Task cancelled by user',
            result: { status: 'cancelled' },
        });

        expect(mocks.toastError).toHaveBeenCalledWith(
            'エラーが発生しました: 積算を中止しました',
            { id: 'calculation-toast' },
        );
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.toastWarning).not.toHaveBeenCalled();
    });
});
