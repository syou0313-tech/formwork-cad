import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ActiveImportTask } from '@/store/useProjectStore';

const mocks = vi.hoisted(() => ({
    importDxf: vi.fn(),
    fetchProject: vi.fn(),
    onClose: vi.fn(),
    drawingsList: vi.fn(),
    schedulesList: vi.fn(),
    toastLoading: vi.fn(() => 'toast-id'),
    toastSuccess: vi.fn(),
    toastError: vi.fn(),
    toastWarning: vi.fn(),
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
    projectsApi: { importDxf: mocks.importDxf },
    drawingsApi: {
        list: mocks.drawingsList,
        upload: vi.fn(),
        classifyPages: vi.fn(),
        thumbnailUrl: vi.fn(),
    },
    schedulesApi: { list: mocks.schedulesList },
    batchImportApi: { start: vi.fn() },
    spatialCalcApi: { getTaskStatus: vi.fn() },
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
