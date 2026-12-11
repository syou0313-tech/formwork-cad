import { act, fireEvent, render, renderHook, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CalculationResult } from '@/types';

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

    it('別モードの取得に失敗したら表示中のモードと数量を保ち、再選択できる', async () => {
        const { result } = renderHook(() => useCalculation({ projectId: 'project-1' }));
        await act(async () => { await result.current.handleModeChange('net'); });
        mocks.getCalculation.mockRejectedValueOnce(new Error('unavailable'));
        await act(async () => { await result.current.handleModeChange('diff'); });

        expect(result.current.calculationMode).toBe('net');
        expect(result.current.calculationResult).toEqual(calculationReport);
        expect(result.current.isCalculating).toBe(false);
        expect(mocks.toastError).toHaveBeenCalled();

        await act(async () => { await result.current.handleModeChange('diff'); });
        expect(result.current.calculationMode).toBe('diff');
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


describe('通常積算ダイアログの頁照合不足', () => {
    const coverage = {
        status: 'partial' as const, review_state: 'stale' as const, total_page_count: 3,
        reviewed_page_count: 0, excluded_page_count: 0, pending_page_count: 2, failed_page_count: 1,
        unresolved_page_count: 3, issues: ['図面が変更されたため再照合してください'],
    };
    const partialResult = (excluded_count = 0, unconfirmed_count = 0): CalculationResult => ({
        ...calculationReport,
        completion: { status: 'partial', calculated_count: 1, excluded_count, unconfirmed_count, drawing_coverage: coverage },
    });

    it('頁照合のみ未完了なら頁数・理由と全体確認を案内し、再計算が必要と断定しない', () => {
        render(<CalculationModal isOpen onClose={() => undefined} result={partialResult()} isLoading={false} />);
        const warning = screen.getByLabelText('積算の未完了理由');
        expect(warning).toHaveTextContent('図面未確認 2頁 / 確認不能 1頁（全3頁）');
        expect(warning).toHaveTextContent('図面が変更されたため再照合してください');
        expect(warning).toHaveTextContent('全体確認を完了してください');
        expect(warning).not.toHaveTextContent('再計算');
        expect(screen.getByText('計算済み型枠面積 小計（未完了）')).toBeInTheDocument();
        expect(screen.getByText('12.50')).toBeInTheDocument();
    });

    it('部材不足もあれば部材の入力確認・再計算と頁照合を別に案内する', () => {
        render(<CalculationModal isOpen onClose={() => undefined} result={partialResult(1, 2)} isLoading={false} />);
        const warning = screen.getByLabelText('積算の未完了理由');
        expect(warning).toHaveTextContent('未計算 1件 / 入力未確認 2件');
        expect(warning).toHaveTextContent('必要な入力修正・再計算');
        expect(warning).toHaveTextContent('図面未確認 2頁 / 確認不能 1頁');
        expect(warning).toHaveTextContent('全体確認を完了してください');
    });

    it('図面なしの従来の部材不足は頁警告を作らず、入力確認・再計算を案内する', () => {
        const result = partialResult(1, 0);
        delete result.completion!.drawing_coverage;
        render(<CalculationModal isOpen onClose={() => undefined} result={result} isLoading={false} />);
        const warning = screen.getByLabelText('積算の未完了理由');
        expect(warning).toHaveTextContent('必要な入力修正・再計算');
        expect(warning).not.toHaveTextContent('図面未確認');
        expect(warning).not.toHaveTextContent('全体確認を完了してください');
    });
});
