import React from 'react';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ActiveImportTask } from '@/store/useProjectStore';

const mocks = vi.hoisted(() => ({
    aiStatus: vi.fn(),
    importDxf: vi.fn(),
    fetchProject: vi.fn(),
    onClose: vi.fn(),
    drawingsList: vi.fn(),
    schedulesList: vi.fn(),
    toastLoading: vi.fn(() => 'toast-id'),
    toastSuccess: vi.fn(),
    toastError: vi.fn(),
    toastWarning: vi.fn(),
    classifyPages: vi.fn(),
    getTaskStatus: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: {
        loading: mocks.toastLoading,
        success: mocks.toastSuccess,
        error: mocks.toastError,
        warning: mocks.toastWarning,
    },
}));

vi.mock('@/services/api', () => ({
    aiStatusApi: { get: () => mocks.aiStatus() },
    projectsApi: { importDxf: mocks.importDxf },
    drawingsApi: {
        list: mocks.drawingsList,
        upload: vi.fn(),
        classifyPages: mocks.classifyPages,
        thumbnailUrl: vi.fn(),
    },
    schedulesApi: { list: mocks.schedulesList },
    batchImportApi: { start: vi.fn() },
    spatialCalcApi: { getTaskStatus: mocks.getTaskStatus },
    apiErrorStatus: (e: { response?: { status?: number } }) => e?.response?.status,
}));

const storeState = {
    currentProject: {
        id: 'project-1',
        floors: [{ id: 'floor-1', name: '1F', members: [] }],
    },
    currentFloorId: 'floor-1',
    activeImportTask: null as ActiveImportTask | null,
    fetchProject: mocks.fetchProject,
};

vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: (selector?: (state: typeof storeState) => unknown) => (
        selector ? selector(storeState) : storeState
    ),
}));
vi.mock('@/services/importTaskWatcher', () => ({
    importTaskWatcher: { start: vi.fn() },
}));
vi.mock('@/components/ImportProgressCard', () => ({ ImportProgressCard: () => null }));
vi.mock('@/hooks/useEscapeToClose', () => ({ useEscapeToClose: vi.fn() }));

import { ImportWizard } from './ImportWizard';

beforeEach(() => {
    vi.clearAllMocks();
    mocks.aiStatus.mockResolvedValue({
        available: true, reason: 'valid', message: '', source: 'environment', expires_at: null, expires_soon: false,
    });
    storeState.activeImportTask = null;
    mocks.drawingsList.mockResolvedValue({ drawings: [] });
    mocks.schedulesList.mockResolvedValue({ total: 0 });
    mocks.importDxf.mockResolvedValue({ count: 2 });
    mocks.fetchProject.mockResolvedValue(true);
});

describe('ImportWizardの初期ファイル取込', () => {
    it.each(['PENDING', 'RUNNING'] as const)('%sの取込中に開き直すと新規取込ではなく監視へ戻る', async status => {
        storeState.activeImportTask = {
            taskId: 'active-task', projectId: 'project-1', floorId: 'floor-1',
            startedAt: Date.now(), status, lastResult: null, stalledSince: null,
            statusUnavailable: true,
        };
        render(<ImportWizard onClose={mocks.onClose} />);
        await screen.findByText(/このウィザードを閉じても取込は続き/);
        expect(screen.queryByText('＋ 選択またはドロップ')).toBeNull();
        expect(mocks.importDxf).not.toHaveBeenCalled();
    });

    it('ドロップされたDXFを現在の階のCAD直接取込へ送る', async () => {
        render(<ImportWizard onClose={mocks.onClose} />);
        const dxf = new File(['dxf'], 'frame.dxf', { type: 'application/dxf' });
        const dropTarget = screen.getByText('＋ 選択またはドロップ').parentElement!;

        fireEvent.drop(dropTarget, { dataTransfer: { files: [dxf] } });

        await waitFor(() => expect(mocks.importDxf).toHaveBeenCalledWith(
            'project-1', 'floor-1', dxf,
        ));
        expect(mocks.fetchProject).toHaveBeenCalledWith(
            'project-1',
            { onlyIfCurrent: true },
        );
        expect(mocks.onClose).toHaveBeenCalledOnce();
    });

    it('DXF保存後の画面再取得に失敗した場合は成功表示せずウィザードを閉じない', async () => {
        mocks.fetchProject.mockResolvedValueOnce(false);
        render(<ImportWizard onClose={mocks.onClose} />);
        const dxf = new File(['dxf'], 'frame.dxf', { type: 'application/dxf' });
        const dropTarget = screen.getByText('＋ 選択またはドロップ').parentElement!;

        fireEvent.drop(dropTarget, { dataTransfer: { files: [dxf] } });

        await waitFor(() => expect(mocks.toastWarning).toHaveBeenCalledWith(
            expect.stringContaining('保存は完了しましたが、画面を更新できませんでした'),
            expect.objectContaining({ id: 'toast-id' }),
        ));
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.onClose).not.toHaveBeenCalled();
    });
});

describe('ImportWizardの頁判定の待ち方', () => {
    const POLL_MS = 2000;
    const MANUAL = expect.stringContaining('全頁を手動で選択してください');

    beforeEach(() => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        mocks.drawingsList.mockResolvedValue({
            drawings: [{ id: 'drawing-1', filename: 'plan.pdf', page_count: 2, size_bytes: 1024 }],
        });
        mocks.classifyPages.mockResolvedValue({ task_id: 'task-1' });
    });

    afterEach(() => {
        vi.clearAllTimers();
        vi.useRealTimers();
    });

    const startClassify = async () => {
        render(<ImportWizard onClose={mocks.onClose} />);
        fireEvent.click(await screen.findByText(/plan\.pdf/));
        fireEvent.click(screen.getByText('選択した図面の頁を判定する →'));
        await waitFor(() => expect(mocks.classifyPages).toHaveBeenCalledOnce());
    };
    const advancePolls = (count: number) => act(async () => {
        await vi.advanceTimersByTimeAsync(POLL_MS * count);
    });

    it('AI が使えない時は理由を最初から出し、判定を始められない', async () => {
        mocks.aiStatus.mockResolvedValue({
            available: false, reason: 'not_configured', message: 'AI のキーが設定されていません',
            source: 'none', expires_at: null, expires_soon: false,
        });
        render(<ImportWizard onClose={mocks.onClose} />);
        fireEvent.click(await screen.findByText(/plan\.pdf/));
        expect((await screen.findByRole('alert')).textContent).toContain('AI のキーが設定されていません');
        const start = screen.getByText('選択した図面の頁を判定する →');
        expect(start).toBeDisabled();
        fireEvent.click(start);
        expect(mocks.classifyPages).not.toHaveBeenCalled();
    });

    it('状況の確認が 10 回続けて失敗すると、案内して手動選択へ進める', async () => {
        mocks.getTaskStatus.mockRejectedValue(new Error('Network Error'));
        await startClassify();

        await advancePolls(9);
        expect(mocks.toastWarning).not.toHaveBeenCalled();
        expect(screen.getByText(/AIが頁の種類を判定中/)).toBeInTheDocument();
        expect(screen.getByText('実行内容の確認 →')).toBeDisabled();

        await advancePolls(1);
        expect(mocks.toastWarning).toHaveBeenCalledWith(MANUAL);
        expect(screen.queryByText(/AIが頁の種類を判定中/)).toBeNull();
        expect(screen.getByText('実行内容の確認 →')).toBeEnabled();

        const calls = mocks.getTaskStatus.mock.calls.length;
        await advancePolls(5);
        expect(mocks.getTaskStatus.mock.calls.length).toBe(calls);
    });

    it('途中で応答が戻れば失敗を数え直し、完了まで待つ', async () => {
        for (let i = 0; i < 9; i += 1) mocks.getTaskStatus.mockRejectedValueOnce(new Error('Network Error'));
        mocks.getTaskStatus.mockResolvedValueOnce({ status: 'RUNNING' });
        for (let i = 0; i < 9; i += 1) mocks.getTaskStatus.mockRejectedValueOnce(new Error('Network Error'));
        mocks.getTaskStatus.mockResolvedValue({ status: 'COMPLETED', result: { pages: [] } });
        await startClassify();

        await advancePolls(20);
        expect(mocks.toastWarning).not.toHaveBeenCalled();
        expect(screen.queryByText(/AIが頁の種類を判定中/)).toBeNull();
    });

    it('タスクが無い 404 は待たずに手動選択へ', async () => {
        mocks.getTaskStatus.mockRejectedValue({ response: { status: 404 } });
        await startClassify();

        await advancePolls(1);
        expect(mocks.getTaskStatus).toHaveBeenCalledOnce();
        expect(mocks.toastWarning).toHaveBeenCalledWith(MANUAL);
    });

    it('進み具合が 5 分変わらなければ手動選択へ', async () => {
        mocks.getTaskStatus.mockResolvedValue({ status: 'RUNNING', result: { progress: 40, message: '3/8頁目' } });
        await startClassify();

        await act(async () => { await vi.advanceTimersByTimeAsync(4 * 60 * 1000); });
        expect(mocks.toastWarning).not.toHaveBeenCalled();
        // 最初の確認（開始の POLL_MS 後）から数えて 5 分を超えた、次の確認で切り替わる
        await act(async () => { await vi.advanceTimersByTimeAsync(61 * 1000 + 2 * POLL_MS); });
        expect(mocks.toastWarning).toHaveBeenCalledWith(expect.stringContaining('5分間進んでいない'));
        expect(mocks.toastWarning).toHaveBeenCalledWith(MANUAL);
        expect(screen.getByText('実行内容の確認 →')).toBeEnabled();
    });

    it('頁数の多い図面は、進んでいる限り 10 分を超えても待つ', async () => {
        // 100 頁を超える図面の判定は 10 分を超える。待ち時間そのものでは打ち切らない
        let page = 0;
        mocks.getTaskStatus.mockImplementation(async () => {
            page += 1;
            return { status: 'RUNNING', result: { progress: Math.min(99, page), message: `${page}/128頁目の種類を判定しています` } };
        });
        await startClassify();

        await act(async () => { await vi.advanceTimersByTimeAsync(25 * 60 * 1000); });
        expect(mocks.toastWarning).not.toHaveBeenCalled();
        expect(screen.getByText(/AIが頁の種類を判定中/)).toBeInTheDocument();
    });
});
