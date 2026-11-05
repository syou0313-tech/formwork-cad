import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    calculate: vi.fn(),
    getCalculation: vi.fn(),
    getTaskStatus: vi.fn(),
    fetchProject: vi.fn(),
    toastError: vi.fn(),
    toastInfo: vi.fn(),
    toastSuccess: vi.fn(),
    toastWarning: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: {
        error: mocks.toastError,
        info: mocks.toastInfo,
        success: mocks.toastSuccess,
        warning: mocks.toastWarning,
    },
}));

vi.mock('@/services/CalculationService', () => ({
    CalculationService: { getCalculation: mocks.getCalculation },
}));

vi.mock('@/services/api', () => ({
    calculationApi: { calculate: mocks.calculate },
    spatialCalcApi: { getTaskStatus: mocks.getTaskStatus },
    apiErrorMessage: (_error: unknown, fallback: string) => fallback,
}));

vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: {
        getState: () => ({ fetchProject: mocks.fetchProject }),
    },
}));

type EventListener = (event: MessageEvent<string>) => void | Promise<void>;

class EventSourceMock {
    static instances: EventSourceMock[] = [];

    readonly close = vi.fn();
    private readonly listeners = new Map<string, EventListener[]>();

    constructor() {
        EventSourceMock.instances.push(this);
    }

    addEventListener(type: string, listener: EventListener) {
        const listeners = this.listeners.get(type) ?? [];
        listeners.push(listener);
        this.listeners.set(type, listeners);
    }

    async emit(type: string, data: unknown = {}) {
        const event = { data: JSON.stringify(data) } as MessageEvent<string>;
        await Promise.all((this.listeners.get(type) ?? []).map(listener => listener(event)));
    }
}

import { useCalculation } from './useCalculation';
import { CalculationModal } from '@/components/CalculationModal';

const calculationReport = {
    project_id: 'project-1',
    mode: 'standard',
    total_formwork_area: 12.5,
    total_concrete_volume: 5.25,
    by_floor: {},
    by_type: {},
    details: [],
};

function CalculationModalConsumer() {
    const calculation = useCalculation({ projectId: 'project-1' });
    return (
        <>
            <button onClick={() => void calculation.handleCalculate()}>start</button>
            <CalculationModal
                isOpen
                onClose={() => undefined}
                result={calculation.calculationResult}
                isLoading={calculation.isCalculating}
                progress={calculation.calculationProgress}
                currentMode={calculation.calculationMode}
                onModeChange={calculation.handleModeChange}
            />
        </>
    );
}

describe('useCalculation の警告付き完了', () => {
    beforeEach(() => {
        vi.useFakeTimers();
        vi.clearAllMocks();
        EventSourceMock.instances = [];
        vi.stubGlobal('EventSource', EventSourceMock);
        mocks.calculate.mockReset();
        mocks.calculate.mockResolvedValue({ task_id: 'task-1' });
        mocks.getCalculation.mockReset();
        mocks.getCalculation.mockResolvedValue(calculationReport);
        mocks.fetchProject.mockResolvedValue(true);
    });

    afterEach(() => {
        vi.clearAllTimers();
        vi.useRealTimers();
        vi.unstubAllGlobals();
    });

    it('SSE complete が warning なら成功表示せず本文を出し、案件を再取得する', async () => {
        const warningResult = {
            status: 'warning',
            message: 'B系統は完了しましたがA式に失敗しました。要再計算です',
            progress: 100,
        };
        const { result } = renderHook(() => useCalculation({ projectId: 'project-1' }));

        await act(async () => {
            await result.current.handleCalculate();
        });
        await act(async () => {
            await EventSourceMock.instances[0].emit('complete', { result: warningResult });
        });

        expect(mocks.toastWarning).toHaveBeenCalledWith(warningResult.message);
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.fetchProject).toHaveBeenCalledWith('project-1');
        expect(mocks.getCalculation).toHaveBeenCalledWith('project-1', 'standard');
        expect(result.current.calculationResult).toEqual(calculationReport);
    });

    it('fallback pollingのFAILEDでも生の例外文を通知に出さない', async () => {
        const secret = 'psycopg.errors.Foo host=10.0.0.1';
        mocks.getTaskStatus.mockResolvedValue({ status: 'FAILED', error: secret, result: { status: 'failed' } });
        const { result } = renderHook(() => useCalculation({ projectId: 'project-1' }));

        await act(async () => {
            await result.current.handleCalculate();
        });
        await act(async () => {
            await EventSourceMock.instances[0].emit('error');
            await vi.advanceTimersByTimeAsync(5_000);
        });

        const shown = mocks.toastError.mock.calls.map(call => String(call[0])).join('\n');
        expect(shown).toContain('計算失敗: 原因を確認できませんでした');
        expect(shown).not.toContain(secret);
    });

    it('SSE障害後のfallback pollingでも warning 本文を出し、案件を再取得する', async () => {
        const warningResult = {
            status: 'warning',
            message: '形状の不整合が残っています。要再計算です',
            progress: 100,
        };
        mocks.calculate
            .mockResolvedValueOnce({ task_id: 'task-original' })
            .mockResolvedValueOnce({ task_id: 'task-duplicate' });
        mocks.getTaskStatus.mockResolvedValue({
            status: 'COMPLETED',
            result: warningResult,
        });
        const { result } = renderHook(() => useCalculation({ projectId: 'project-1' }));

        await act(async () => {
            await result.current.handleCalculate();
        });
        await act(async () => {
            await EventSourceMock.instances[0].emit('error');
            await Promise.resolve();
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(2_000);
        });

        expect(mocks.toastWarning).toHaveBeenCalledWith(warningResult.message);
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.calculate).toHaveBeenCalledTimes(1);
        expect(mocks.getTaskStatus).toHaveBeenCalledWith('task-original');
        expect(mocks.fetchProject).toHaveBeenCalledWith('project-1');
        expect(mocks.getCalculation).toHaveBeenCalledWith('project-1', 'standard');
        expect(result.current.calculationResult).toEqual(calculationReport);
    });

    it('watchdog後にerror eventが重なっても同じtaskのpollingを一度だけ開始する', async () => {
        const warningResult = {
            status: 'warning',
            message: 'A式に失敗しました。要再計算です',
            progress: 100,
        };
        mocks.calculate
            .mockResolvedValueOnce({ task_id: 'task-original' })
            .mockResolvedValueOnce({ task_id: 'task-duplicate-1' })
            .mockResolvedValueOnce({ task_id: 'task-duplicate-2' });
        mocks.getTaskStatus.mockResolvedValue({
            status: 'COMPLETED',
            result: warningResult,
        });
        const { result } = renderHook(() => useCalculation({ projectId: 'project-1' }));

        await act(async () => {
            await result.current.handleCalculate();
        });
        await act(async () => {
            await vi.advanceTimersByTimeAsync(120_000);
            await EventSourceMock.instances[0].emit('error');
            await vi.advanceTimersByTimeAsync(2_000);
        });

        expect(mocks.calculate).toHaveBeenCalledTimes(1);
        expect(mocks.getTaskStatus).toHaveBeenCalledTimes(1);
        expect(mocks.getTaskStatus).toHaveBeenCalledWith('task-original');
        expect(mocks.toastWarning).toHaveBeenCalledWith(warningResult.message);
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.fetchProject).toHaveBeenCalledWith('project-1');
        expect(mocks.getCalculation).toHaveBeenCalledWith('project-1', 'standard');
        expect(result.current.calculationResult).toEqual(calculationReport);
    });

    it('warning metadataを表示結果へ渡さず実CalculationResultでmodalを描画する', async () => {
        const warningResult = {
            status: 'warning',
            message: 'B系統のみ完了しました。A式は要再計算です',
            progress: 100,
        };
        render(<CalculationModalConsumer />);

        await act(async () => {
            fireEvent.click(screen.getByRole('button', { name: 'start' }));
            await Promise.resolve();
        });
        await act(async () => {
            await EventSourceMock.instances[0].emit('complete', {
                result: warningResult,
            });
        });

        expect(mocks.toastWarning).toHaveBeenCalledWith(warningResult.message);
        expect(mocks.getCalculation).toHaveBeenCalledWith('project-1', 'standard');
        expect(screen.getByText('12.50')).toBeInTheDocument();
        expect(screen.getByText('5.25')).toBeInTheDocument();
    });
});
