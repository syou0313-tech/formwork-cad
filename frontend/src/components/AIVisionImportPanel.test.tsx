import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ActiveImportTask } from '@/store/useProjectStore';

const mocks = vi.hoisted(() => ({
    aiStatus: vi.fn(),
    importAI: vi.fn(),
    importDxf: vi.fn(),
    inspectImportFile: vi.fn(),
    fetchProject: vi.fn(),
    onClose: vi.fn(),
    drawingsList: vi.fn(),
    jwwPreview: vi.fn(),
    drawingsUpload: vi.fn(),
    schedulesList: vi.fn(),
    review: vi.fn(),
    updateSchedule: vi.fn(),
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
        info: vi.fn(),
    },
}));

vi.mock('@/services/api', () => ({
    aiStatusApi: { get: () => mocks.aiStatus() },
    projectsApi: {
        importAI: mocks.importAI,
        importDxf: mocks.importDxf,
        inspectImportFile: mocks.inspectImportFile,
    },
    drawingsApi: {
        list: mocks.drawingsList,
        jwwPreview: mocks.jwwPreview,
        upload: mocks.drawingsUpload,
    },
    schedulesApi: {
        list: mocks.schedulesList,
        review: mocks.review,
        update: mocks.updateSchedule,
        importSchedule: vi.fn(),
        bulkCreateManual: vi.fn(),
        remove: vi.fn(),
    },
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

vi.mock('@/store/useProjectStore', () => {
    const useProjectStore = (selector?: (state: typeof storeState) => unknown) => (
        selector ? selector(storeState) : storeState
    );
    useProjectStore.getState = () => storeState;
    return { useProjectStore };
});

vi.mock('@/services/importTaskWatcher', () => ({
    importTaskWatcher: { start: vi.fn() },
}));
vi.mock('@/components/ImportProgressCard', () => ({ ImportProgressCard: () => null }));
vi.mock('@/hooks/useEscapeToClose', () => ({ useEscapeToClose: vi.fn() }));

import { AIVisionImportPanel } from './AIVisionImportPanel';

function localDrawingInput(container: HTMLElement): HTMLInputElement {
    const input = container.querySelector<HTMLInputElement>('input[type="file"][accept*=".dxf"]');
    if (!input) throw new Error('図面ファイルinputが見つかりません');
    return input;
}

beforeEach(() => {
    vi.clearAllMocks();
    storeState.activeImportTask = null;
    mocks.drawingsList.mockResolvedValue({
        drawings: [{ id: 'drawing-1', filename: 'stored.pdf', page_count: 2, size_bytes: 1000 }],
    });
    mocks.schedulesList.mockResolvedValue({ total: 0, schedules: [] });
    mocks.review.mockResolvedValue({ items: [], can_apply: true });
    mocks.updateSchedule.mockResolvedValue({});
    mocks.inspectImportFile.mockResolvedValue({ mime: 'application/pdf', is_pdf: true, page_count: 1 });
    mocks.importAI.mockResolvedValue({ task_id: 'task-1' });
    mocks.importDxf.mockResolvedValue({ count: 3 });
    mocks.fetchProject.mockResolvedValue(true);
});

describe('AI が使えない時の AI窓口', () => {
    it('理由を最初から出し、読み取りを始められない', async () => {
        mocks.aiStatus.mockResolvedValueOnce({
            available: false, reason: 'expired', message: 'AI のキーの有効期限が切れています',
            source: 'environment', expires_at: '2026-10-30T15:43:00+09:00', expires_soon: false,
        });
        render(<AIVisionImportPanel onClose={mocks.onClose} />);
        expect((await screen.findByRole('alert')).textContent).toContain('有効期限が切れています');
        const storedOption = await screen.findByRole('option', { name: /stored\.pdf/ });
        fireEvent.change(storedOption.parentElement!, { target: { value: 'drawing-1' } });
        const button = screen.getByRole('button', { name: /AI解析を開始/ });
        expect(button).toBeDisabled();
        fireEvent.click(button);
        expect(mocks.importAI).not.toHaveBeenCalled();
    });
});

describe('AIVisionImportPanelの取込元', () => {
    it('保存した断面の変更箇所だけをミリ単位で送り、伏図を読み直さず再照合する', async () => {
        const row = { id: 's1', symbol: 'W1', member_type: 'WAL', floor_scope: '2F', width: 0.15,
            depth: null, updated_at: '2026-12-13T01:12:50.123' };
        mocks.schedulesList.mockResolvedValueOnce({ total: 1, schedules: [row] });
        render(<AIVisionImportPanel onClose={mocks.onClose} />);
        fireEvent.click(await screen.findByRole('button', { name: '2F W1 の断面を編集' }));
        const input = screen.getByLabelText('厚さ（mm）');
        expect(input).toHaveValue(150);
        fireEvent.change(input, { target: { value: '180' } });
        fireEvent.click(screen.getByRole('button', { name: '断面を保存' }));
        await waitFor(() => expect(mocks.review).toHaveBeenCalledTimes(2));
        expect(mocks.updateSchedule).toHaveBeenCalledWith('project-1', 's1', {
            width_mm: 180, expected_updated_at: row.updated_at,
        });
        expect(mocks.importAI).not.toHaveBeenCalled();
    });

    it.each(['PENDING', 'RUNNING'] as const)('同じ案件の%s取込を追跡中は通信断でも二重送信しない', async status => {
        storeState.activeImportTask = {
            taskId: 'active-task', projectId: 'project-1', floorId: 'floor-1',
            startedAt: Date.now(), status, lastResult: null, stalledSince: null,
            statusUnavailable: true,
        };
        render(<AIVisionImportPanel onClose={mocks.onClose} />);
        const storedOption = await screen.findByRole('option', { name: /stored\.pdf/ });
        fireEvent.change(storedOption.parentElement!, { target: { value: 'drawing-1' } });
        const button = screen.getByRole('button', { name: /AI解析を開始/ });
        expect(button).toBeDisabled();
        fireEvent.click(button);
        expect(mocks.importAI).not.toHaveBeenCalled();
        expect(mocks.importDxf).not.toHaveBeenCalled();
        expect(screen.getByText(/進行中の取込が完了してから/)).toBeInTheDocument();
    });

    it.each(['COMPLETED', 'FAILED'] as const)('%sの完了カードが残っていても次の取込を始められる', async status => {
        storeState.activeImportTask = {
            taskId: 'finished-task', projectId: 'project-1', floorId: 'floor-1',
            startedAt: Date.now(), status, lastResult: null, stalledSince: null,
        };
        render(<AIVisionImportPanel onClose={mocks.onClose} />);
        const storedOption = await screen.findByRole('option', { name: /stored\.pdf/ });
        fireEvent.change(storedOption.parentElement!, { target: { value: 'drawing-1' } });
        const button = screen.getByRole('button', { name: /AI解析を開始/ });
        expect(button).not.toBeDisabled();
        fireEvent.click(button);
        await waitFor(() => expect(mocks.importAI).toHaveBeenCalledOnce());
    });

    it('新しいローカル図面を選ぶと、以前の保管済みdrawing_idを送らない', async () => {
        const { container } = render(<AIVisionImportPanel onClose={mocks.onClose} />);

        const storedOption = await screen.findByRole('option', { name: /stored\.pdf/ });
        fireEvent.change(storedOption.parentElement!, { target: { value: 'drawing-1' } });

        const localPdf = new File(['pdf'], 'new-plan.pdf', { type: 'application/pdf' });
        fireEvent.change(localDrawingInput(container), { target: { files: [localPdf] } });
        await screen.findByText('new-plan.pdf');
        fireEvent.click(screen.getByRole('button', { name: /AI解析を開始/ }));

        await waitFor(() => expect(mocks.importAI).toHaveBeenCalledOnce());
        expect(mocks.importAI).toHaveBeenCalledWith(
            'project-1', 'floor-1', localPdf, false, 1, 'replace', null,
        );
    });

    it('ローカル図面の後で保管済み図面を選ぶと、fileを送らずdrawing_idを送る', async () => {
        const { container } = render(<AIVisionImportPanel onClose={mocks.onClose} />);
        const localPdf = new File(['pdf'], 'new-plan.pdf', { type: 'application/pdf' });
        fireEvent.change(localDrawingInput(container), { target: { files: [localPdf] } });
        await screen.findByText('new-plan.pdf');

        const storedOption = await screen.findByRole('option', { name: /stored\.pdf/ });
        fireEvent.change(storedOption.parentElement!, { target: { value: 'drawing-1' } });
        expect(screen.queryByText('new-plan.pdf')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: /AI解析を開始/ }));

        await waitFor(() => expect(mocks.importAI).toHaveBeenCalledOnce());
        expect(mocks.importAI).toHaveBeenCalledWith(
            'project-1', 'floor-1', null, false, 1, 'replace', 'drawing-1',
        );
    });

    it('DXFはAI APIではなくCAD直接取込APIへ送る', async () => {
        const { container } = render(<AIVisionImportPanel onClose={mocks.onClose} />);
        const dxf = new File(['dxf'], 'frame.dxf', { type: 'application/dxf' });
        fireEvent.change(localDrawingInput(container), { target: { files: [dxf] } });
        await screen.findByText('frame.dxf');
        fireEvent.click(screen.getByRole('button', { name: /DXFを現在の階へ取り込む/ }));

        await waitFor(() => expect(mocks.importDxf).toHaveBeenCalledWith(
            'project-1', 'floor-1', dxf,
        ));
        expect(mocks.importAI).not.toHaveBeenCalled();
        expect(mocks.fetchProject).toHaveBeenCalledWith(
            'project-1',
            { onlyIfCurrent: true },
        );
        await waitFor(() => expect(mocks.onClose).toHaveBeenCalledOnce());
    });

    it('DXF保存後の画面再取得に失敗した場合は成功表示せず再送元を破棄する', async () => {
        mocks.fetchProject.mockResolvedValueOnce(false);
        const { container } = render(<AIVisionImportPanel onClose={mocks.onClose} />);
        const dxf = new File(['dxf'], 'frame.dxf', { type: 'application/dxf' });

        fireEvent.change(localDrawingInput(container), { target: { files: [dxf] } });
        await screen.findByText('frame.dxf');
        fireEvent.click(screen.getByRole('button', { name: /DXFを現在の階へ取り込む/ }));

        await waitFor(() => expect(mocks.toastWarning).toHaveBeenCalledWith(
            expect.stringContaining('保存は完了しましたが、画面を更新できませんでした'),
            expect.objectContaining({ id: 'toast-id' }),
        ));
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.onClose).not.toHaveBeenCalled();
        await waitFor(() => expect(screen.queryByText('frame.dxf')).toBeNull());
    });

    it('同期AI取込後の画面再取得失敗でも成功表示せず再送元を破棄する', async () => {
        mocks.importAI.mockResolvedValueOnce({ extracted_count: 4 });
        mocks.fetchProject.mockResolvedValueOnce(false);
        const { container } = render(<AIVisionImportPanel onClose={mocks.onClose} />);
        const pdf = new File(['pdf'], 'frame.pdf', { type: 'application/pdf' });

        fireEvent.change(localDrawingInput(container), { target: { files: [pdf] } });
        await screen.findByText('frame.pdf');
        fireEvent.click(screen.getByRole('button', { name: /AI解析を開始/ }));

        await waitFor(() => expect(mocks.toastWarning).toHaveBeenCalledWith(
            expect.stringContaining('保存は完了しましたが、画面を更新できませんでした'),
            expect.objectContaining({ id: 'toast-id' }),
        ));
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.onClose).not.toHaveBeenCalled();
        await waitFor(() => expect(screen.queryByText('frame.pdf')).toBeNull());
    });

    it('JWWの選択中は原本の保管で範囲を失わず、確認した分だけを解析する', async () => {
        const region = { x1: 2, y1: 1, x2: 7, y2: 3 };
        const view = { image: 'AA==', source_sha256: 'a'.repeat(64), suggested_region: region,
            bbox: { min_x: 0, max_x: 10, min_y: 0, max_y: 5 }, image_width: 100, image_height: 50 };
        mocks.jwwPreview.mockResolvedValueOnce(view).mockResolvedValueOnce({ ...view, jww_regions: [region] });
        const { container } = render(<AIVisionImportPanel onClose={mocks.onClose} />);
        const file = new File(['JwwData.fixture'], '基礎伏図.jww');
        fireEvent.change(localDrawingInput(container), { target: { files: [file] } });
        fireEvent.click(await screen.findByText('範囲を選ぶ'));
        expect(screen.getByRole('button', { name: /AI解析を開始/ })).toBeDisabled();
        fireEvent.click(await screen.findByText('本体の候補を拡大して確認'));
        fireEvent.click(await screen.findByText('この範囲を使用'));
        expect(screen.queryByRole('button', { name: /この図面を保管して再利用/ })).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: /AI解析を開始/ }));
        await waitFor(() => expect(mocks.importAI).toHaveBeenCalledWith(
            'project-1', 'floor-1', file, false, 1, 'replace', null,
            { source_sha256: view.source_sha256, regions: [region] }));
    });

    it('JWW原本は変換せずAI APIへ送る', async () => {
        const { container } = render(<AIVisionImportPanel onClose={mocks.onClose} />);
        const jww = new File(['JwwData.fixture'], '基礎伏図.jww', {
            type: 'application/x-jww',
        });
        fireEvent.change(localDrawingInput(container), { target: { files: [jww] } });
        await screen.findByText('基礎伏図.jww');
        fireEvent.click(screen.getByRole('button', { name: /AI解析を開始/ }));

        await waitFor(() => expect(mocks.importAI).toHaveBeenCalledWith(
            'project-1', 'floor-1', jww, false, 1, 'replace', null,
        ));
        expect(mocks.importDxf).not.toHaveBeenCalled();
    });
});

describe('デモ用の解析の表示', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mocks.drawingsList.mockResolvedValue({ drawings: [] });
        mocks.schedulesList.mockResolvedValue({ schedules: [], total: 0 });
    });

    it('環境変数が無ければチェックを出さない', async () => {
        vi.stubEnv('NEXT_PUBLIC_ENABLE_MOCK_IMPORT', '');
        render(<AIVisionImportPanel onClose={mocks.onClose} />);
        await waitFor(() => expect(mocks.drawingsList).toHaveBeenCalled());
        expect(screen.queryByLabelText(/デモ用モックモード/)).toBeNull();
        vi.unstubAllEnvs();
    });

    it('構築時に明示した時だけ出す', async () => {
        vi.stubEnv('NEXT_PUBLIC_ENABLE_MOCK_IMPORT', 'true');
        render(<AIVisionImportPanel onClose={mocks.onClose} />);
        await waitFor(() => expect(mocks.drawingsList).toHaveBeenCalled());
        expect(screen.getByLabelText(/デモ用モックモード/)).toBeInTheDocument();
        vi.unstubAllEnvs();
    });

    it('一覧を取得できない時は空に見せず、理由を伝える', async () => {
        mocks.drawingsList.mockRejectedValue({ response: { status: 500, data: {} } });
        mocks.schedulesList.mockRejectedValue({ response: { status: 500, data: {} } });
        vi.spyOn(console, 'error').mockImplementation(() => {});
        render(<AIVisionImportPanel onClose={mocks.onClose} />);
        await waitFor(() => expect(mocks.toastError).toHaveBeenCalledTimes(2));
        expect(mocks.toastError.mock.calls.map(c => c[0]).sort()).toEqual([
            '保管済み図面の一覧を取得できませんでした', '断面リストの一覧を取得できませんでした',
        ].sort());
    });
});

