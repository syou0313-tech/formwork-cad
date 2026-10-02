import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    calculationGet: vi.fn(),
    calculationModalProps: vi.fn(),
    calculationRecalc: vi.fn(),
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
        cancelTask: vi.fn(),
        getTaskStatus: mocks.getTaskStatus,
    },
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
