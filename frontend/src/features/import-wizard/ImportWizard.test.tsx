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
    jwwPreview: vi.fn(),
    readingPlan: vi.fn(),
    drawingUpload: vi.fn(),
    schedulesList: vi.fn(),
    toastLoading: vi.fn(() => 'toast-id'),
    toastSuccess: vi.fn(),
    toastError: vi.fn(),
    toastWarning: vi.fn(),
    classifyPages: vi.fn(),
    getTaskStatus: vi.fn(),
    floorsCreate: vi.fn(),
    batchStart: vi.fn(),
    projectUpdate: vi.fn(),
    connectSaved: vi.fn(),
    setQuestionListOpen: vi.fn(),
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
    projectsApi: { importDxf: mocks.importDxf, update: mocks.projectUpdate },
    drawingsApi: {
        list: mocks.drawingsList,
        jwwPreview: mocks.jwwPreview,
        readingPlan: mocks.readingPlan,
        upload: mocks.drawingUpload,
        classifyPages: mocks.classifyPages,
        thumbnailUrl: vi.fn(),
    },
    schedulesApi: { list: mocks.schedulesList, review: async () => ({ items: [], can_apply: true }) },
    floorsApi: { create: mocks.floorsCreate },
    batchImportApi: { start: mocks.batchStart },
    spatialCalcApi: { getTaskStatus: mocks.getTaskStatus },
    apiErrorStatus: (e: { response?: { status?: number } }) => e?.response?.status,
}));

const storeState = {
    currentProject: {
        id: 'project-1',
        floors: [{ id: 'floor-1', name: '1F', members: [] }] as { id: string; name: string; members: never[] }[],
        settings: {} as Record<string, unknown>,
        reading_v2_saved: false,
    },
    currentFloorId: 'floor-1',
    activeImportTask: null as ActiveImportTask | null,
    nextStep: null as unknown,
    fetchProject: mocks.fetchProject,
    setQuestionListOpen: mocks.setQuestionListOpen,
};

vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: Object.assign((selector?: (state: typeof storeState) => unknown) => (
        selector ? selector(storeState) : storeState
    ), { getState: () => storeState }),
}));
vi.mock('@/hooks/useProjectEditRestriction', () => ({ useProjectEditRestriction: () => ({ restriction: null }) }));
vi.mock('@/features/reading-v2/readingV2ViewApi', () => ({ readingV2ViewApi: { connect: mocks.connectSaved } }));
vi.mock('@/services/importTaskWatcher', () => ({
    importTaskWatcher: { start: vi.fn() },
}));
vi.mock('@/components/ImportProgressCard', () => ({ ImportProgressCard: () => null }));
vi.mock('@/hooks/useEscapeToClose', () => ({ useEscapeToClose: vi.fn() }));

import { ImportWizard } from './ImportWizard';

beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    mocks.aiStatus.mockResolvedValue({
        available: true, reason: 'valid', message: '', source: 'environment', expires_at: null, expires_soon: false,
    });
    storeState.activeImportTask = null;
    storeState.currentProject.floors = [{ id: 'floor-1', name: '1F', members: [] }];
    storeState.currentProject.settings = {};
    storeState.currentProject.reading_v2_saved = false;
    mocks.projectUpdate.mockResolvedValue({ data: {} });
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

    const drop = (name: string) => fireEvent.drop(screen.getByText('＋ 選択またはドロップ').parentElement!, {
        dataTransfer: { files: [new File(['%PDF'], name, { type: 'application/pdf' })] } });
    const uploaded = { id: 'drawing-9', filename: 'plan.pdf', page_count: 1, size_bytes: 2048, message: '保管しました' };

    it('選んだ登録済みのPDFだけを保存読取に接続して確認事項を開く', async () => {
        storeState.currentProject.reading_v2_saved = true;
        mocks.drawingsList.mockResolvedValue({ drawings: [
            { ...uploaded, page_count: 12, mime: 'application/pdf' },
            { ...uploaded, id: 'drawing-image', filename: 'photo.png', mime: 'image/png' },
        ] });
        mocks.connectSaved.mockResolvedValue({ status: 'pending', drawing_id: uploaded.id, message: '' });
        render(<ImportWizard onClose={mocks.onClose} />);

        const connect = await screen.findByRole('button', { name: '保存した読取結果を開く' });
        fireEvent.click(await screen.findByRole('button', { name: /photo\.png/ }));
        expect(connect).toBeDisabled();
        fireEvent.click(screen.getByRole('button', { name: /plan\.pdf/ }));
        expect(connect).toBeEnabled();
        fireEvent.click(connect);
        await waitFor(() => expect(mocks.setQuestionListOpen).toHaveBeenCalledWith(true, null));
        expect(mocks.connectSaved).toHaveBeenCalledExactlyOnceWith('project-1', uploaded.id);
        expect(mocks.onClose).toHaveBeenCalledOnce();
        expect(mocks.classifyPages).not.toHaveBeenCalled();
        expect(mocks.batchStart).not.toHaveBeenCalled();
    });

    it.each(['FLOOR_PLAN', 'SCHEDULE'])('JWWの範囲を原図に結び、全図の判定をせずに %s を送る', async role => {
        const region = { x1: 0, y1: 0, x2: 10, y2: 5 };
        const view = { source_sha256: 'b'.repeat(64), image: 'AA==', jww_regions: [], suggested_region: region,
            bbox: { min_x: 0, max_x: 100, min_y: 0, max_y: 50 }, margin_pixels: 0,
            image_width: 100, image_height: 50, scale_pixels_per_unit: 1 };
        mocks.drawingsList.mockResolvedValue({ drawings: [{ ...uploaded, filename: 'plan.JWW', page_roles: [{ role: 'DETAIL', page: 1 }] }] });
        mocks.jwwPreview.mockResolvedValueOnce(view).mockResolvedValueOnce({ ...view, jww_regions: [region] });
        mocks.batchStart.mockResolvedValue({ task_id: 'batch' });
        render(<ImportWizard onClose={mocks.onClose} initialDrawingId={uploaded.id} />);
        fireEvent.click(await screen.findByText('範囲を選ぶ'));
        expect(screen.queryByText('選択した図面の頁を判定する →')).toBeNull();
        fireEvent.click(await screen.findByText('本体の候補を拡大して確認'));
        fireEvent.click(await screen.findByText('この範囲を使用'));
        fireEvent.click(screen.getByText(role === 'FLOOR_PLAN' ? '伏図として階を選ぶ' : '断面リストとして確認へ'));
        expect(screen.queryByText('頁をもう一度判定する')).toBeNull();
        await waitFor(() => expect(screen.getByText(/読み取りを始める ▶/)).toBeEnabled());
        fireEvent.click(screen.getByText(/読み取りを始める ▶/));
        await waitFor(() => expect(mocks.batchStart).toHaveBeenCalledWith(
            'project-1', 'floor-1', uploaded.id, 'replace', [{
                page: 1, role, floor_id: role === 'FLOOR_PLAN' ? 'floor-1' : null,
                jww_selection: { source_sha256: view.source_sha256, regions: [region] },
            }]));
        expect(mocks.classifyPages).not.toHaveBeenCalled();
    });

    it('保管図面を選んで明示的に開いた時だけ用途を求め、取得失敗から再試行できる', async () => {
        mocks.drawingsList.mockResolvedValue({ drawings: [uploaded] });
        mocks.readingPlan.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({
            recommended_kind_label: '構造図',
            pages: [{ page: 1, title: '基礎伏図', role_label: '伏図', destination_label: '部材配置', reason: null }],
        });
        render(<ImportWizard onClose={mocks.onClose} />);
        fireEvent.click(await screen.findByRole('button', { name: /plan\.pdf/ }));
        const show = screen.getByRole('button', { name: '資料の種類・頁を確認' });
        expect(show).toHaveAttribute('aria-expanded', 'false');
        expect(mocks.readingPlan).not.toHaveBeenCalled();
        fireEvent.click(show);
        expect(await screen.findByRole('alert')).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: 'もう一度確認する' }));
        expect(await screen.findByRole('region', { name: '各頁の用途と確認先' })).toHaveTextContent('基礎伏図');
        expect(mocks.classifyPages).not.toHaveBeenCalled();
        fireEvent.click(show);
        expect(screen.queryByRole('region', { name: '各頁の用途と確認先' })).toBeNull();
    });

    it('保管の後に一覧を取り直せなくても、保管した図面の判定を始められる', async () => {
        mocks.drawingsList.mockResolvedValueOnce({ drawings: [] }).mockRejectedValue(new Error('network'));
        mocks.drawingUpload.mockResolvedValue(uploaded);
        mocks.classifyPages.mockResolvedValue({ task_id: 'task-1' });
        mocks.getTaskStatus.mockResolvedValue({ status: 'RUNNING', result: {} });
        render(<ImportWizard onClose={mocks.onClose} />);
        await screen.findByText('まだ保管された図面がありません');
        drop('plan.pdf');
        await screen.findByText(/plan\.pdf/);
        await waitFor(() => expect(screen.getByText('選択した図面の頁を判定する →')).toBeEnabled());
        fireEvent.click(screen.getByText('選択した図面の頁を判定する →'));
        await waitFor(() => expect(mocks.classifyPages).toHaveBeenCalledWith('project-1', 'drawing-9'));
    });

    it('開いた時の一覧が保管の後に遅れて届いても、保管した図面が消えない', async () => {
        let late: (value: unknown) => void = () => undefined;
        mocks.drawingsList.mockReturnValueOnce(new Promise(resolve => { late = resolve; }))
            .mockResolvedValue({ drawings: [uploaded] });
        mocks.drawingUpload.mockResolvedValue(uploaded);
        render(<ImportWizard onClose={mocks.onClose} />);
        drop('plan.pdf');
        await screen.findByText(/plan\.pdf/);
        await act(async () => late({ drawings: [] }));
        expect(screen.getByText(/plan\.pdf/)).toBeInTheDocument();
        await waitFor(() => expect(screen.getByText('選択した図面の頁を判定する →')).toBeEnabled());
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
    // 手動の選択: 全頁が対象外の間は始められず、伏図を選べば始められる
    const manualChoiceStarts = () => {
        expect(screen.getByText('読み取りを始める ▶')).toBeDisabled();
        fireEvent.change(screen.getByLabelText('p1 の役割'), { target: { value: 'FLOOR_PLAN' } });
        fireEvent.change(screen.getByLabelText('p1 の階'), { target: { value: 'floor-1' } });
        expect(screen.getByText('読み取りを始める ▶')).toBeEnabled();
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
        expect(screen.getByText('読み取りを始める ▶')).toBeDisabled();
        expect(screen.getByText('頁の判定が終わると押せます')).toBeInTheDocument();

        await advancePolls(1);
        expect(mocks.toastWarning).toHaveBeenCalledWith(MANUAL);
        expect(screen.queryByText(/AIが頁の種類を判定中/)).toBeNull();
        manualChoiceStarts();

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
        manualChoiceStarts();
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

describe('ImportWizardの頁の役割と階の初期値（2026-11-11）', () => {
    const POLL_MS = 2000;
    const byTitle = { confidence: 0.95, ok: true, source: 'title_text' };
    const PAGES = [
        { page: 1, role: 'FLOOR_PLAN', title: '1階伏図', floor_label: '1F', floor_elevation: 0, ...byTitle },
        { page: 2, role: 'FLOOR_PLAN', title: '2階伏図', floor_label: '2F', floor_elevation: 5,
          floor_elevation_note: '2FL=1FL+5,000', ...byTitle },
        { page: 3, role: 'COLUMN_KEY', title: '柱芯線図', floor_label: null, ...byTitle },
        { page: 4, role: 'SCHEDULE', title: '柱リスト', floor_label: null, ...byTitle },
        { page: 5, role: 'FLOOR_PLAN', title: '基礎伏図', floor_label: '基礎', ...byTitle },
        { page: 6, role: 'DETAIL', title: '雑詳細図', floor_label: null, ...byTitle },
    ];
    const value = (label: string) => (screen.getByLabelText(label) as HTMLSelectElement | HTMLInputElement).value;

    beforeEach(() => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        mocks.drawingsList.mockResolvedValue({
            drawings: [{ id: 'drawing-1', filename: 'structure.pdf', page_count: 6, size_bytes: 1024 }],
        });
        mocks.classifyPages.mockResolvedValue({ task_id: 'task-1' });
        mocks.getTaskStatus.mockResolvedValue({ status: 'COMPLETED', result: { pages: PAGES } });
        mocks.batchStart.mockResolvedValue({ task_id: 'batch-1' });
        mocks.floorsCreate.mockImplementation(async (_projectId: string, data: { name: string }) => {
            // 階を作ると、案件の再取得でその階が一覧に入る
            storeState.currentProject.floors = [
                ...storeState.currentProject.floors, { id: `floor-${data.name}`, name: data.name, members: [] }];
            return { id: `floor-${data.name}`, name: data.name };
        });
    });

    afterEach(() => {
        vi.clearAllTimers();
        vi.useRealTimers();
    });

    const classify = async () => {
        render(<ImportWizard onClose={mocks.onClose} />);
        fireEvent.click(await screen.findByText(/structure\.pdf/));
        fireEvent.click(screen.getByText('選択した図面の頁を判定する →'));
        await waitFor(() => expect(mocks.classifyPages).toHaveBeenCalledOnce());
        await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS); });
        await screen.findByLabelText('p6 の役割');
    };

    it('役割と階を最初から入れる。図面の階が案件に無い伏図は未選択にし、今見ている階へ入れない', async () => {
        await classify();
        expect([1, 2, 3, 4, 5, 6].map(n => value(`p${n} の役割`))).toEqual(
            ['FLOOR_PLAN', 'FLOOR_PLAN', 'COLUMN_KEY', 'SCHEDULE', 'FLOOR_PLAN', 'DETAIL']);
        expect(value('p1 の階')).toBe('floor-1');
        expect(value('p2 の階')).toBe('');
        expect(screen.getByLabelText('p2 の階').textContent).toContain('未選択（図面は 2F）');

        // 案件に無い階: 注記から読めた高さは入れてあり、読めなかった階は空のまま（推測で入れない）
        expect(screen.getByLabelText('案件に無い階').textContent).toContain('案件にまだ 2 件ありません');
        expect(value('2F の高さ（m）')).toBe('5');
        expect(value('基礎 の高さ（m）')).toBe('');

        expect(screen.getByText('読み取りを始める ▶')).toBeDisabled();
        expect(screen.getByText(/高さが入っていない階があります（基礎）/)).toBeInTheDocument();
    });

    it('「読み取りを始める」1 回で、案件に無い階を作ってから取込へ送る（高さは画面に出ている値のまま）', async () => {
        await classify();
        fireEvent.change(screen.getByLabelText('基礎 の高さ（m）'), { target: { value: '-1.5' } });
        expect(screen.getByTestId('reading-estimate').textContent).toContain('階を 2 件（2F・基礎）作ってから');
        fireEvent.click(screen.getByText('読み取りを始める ▶'));
        await waitFor(() => expect(mocks.batchStart).toHaveBeenCalledOnce());
        expect(mocks.floorsCreate.mock.calls).toEqual([
            ['project-1', { name: '2F', elevation: 5 }],
            ['project-1', { name: '基礎', elevation: -1.5 }],
        ]);
        expect(mocks.batchStart.mock.calls[0][4]).toEqual([
            { page: 4, role: 'SCHEDULE', floor_id: null },
            { page: 3, role: 'COLUMN_KEY', floor_id: null },
            { page: 1, role: 'FLOOR_PLAN', floor_id: 'floor-1' },
            { page: 2, role: 'FLOOR_PLAN', floor_id: 'floor-2F' },
            { page: 5, role: 'FLOOR_PLAN', floor_id: 'floor-基礎' },
            { page: 6, role: 'DETAIL', floor_id: null },   // 詳細図は伏図の後に図ごとに読む（2026-11-28 W5 の (6) の 2）
        ]);
    });

    it('階を作れなかった時は、読み取りを始めない（もう一度押せる）', async () => {
        mocks.floorsCreate.mockRejectedValueOnce({ response: { status: 400, data: { detail: '階の高さが不正です' } } });
        await classify();
        fireEvent.change(screen.getByLabelText('基礎 の高さ（m）'), { target: { value: '-1.5' } });
        fireEvent.click(screen.getByText('読み取りを始める ▶'));
        await waitFor(() => expect(mocks.floorsCreate).toHaveBeenCalledOnce());
        await waitFor(() => expect(screen.getByText('読み取りを始める ▶')).toBeEnabled());
        expect(mocks.batchStart).not.toHaveBeenCalled();
    });

    it('時間と AI の費用の目安を、押す前に出す', async () => {
        await classify();
        // 伏図 3・柱の符号の図 1・断面リスト 1 と、図ごとに読む詳細図 1（1〜7 分・0.1〜0.5 米ドル）
        expect(screen.getByTestId('reading-estimate').textContent).toMatch(/約 26〜50 分.*AI の費用の目安は 8〜17 米ドル/);
    });

    it('高さが入っていない階があれば作らない。入れれば作って割り当て、柱の符号の図も一括取込へ送る', async () => {
        await classify();
        fireEvent.click(screen.getByText('この階を作って割り当てる'));
        expect(mocks.toastError).toHaveBeenCalledWith(expect.stringContaining('高さが入っていない階があります'));
        expect(mocks.floorsCreate).not.toHaveBeenCalled();

        fireEvent.change(screen.getByLabelText('基礎 の高さ（m）'), { target: { value: '-1.5' } });
        fireEvent.click(screen.getByText('この階を作って割り当てる'));
        await waitFor(() => expect(mocks.floorsCreate).toHaveBeenCalledTimes(2));
        expect(mocks.floorsCreate.mock.calls).toEqual([
            ['project-1', { name: '2F', elevation: 5 }],
            ['project-1', { name: '基礎', elevation: -1.5 }],
        ]);
        await waitFor(() => expect(screen.queryByLabelText('案件に無い階')).toBeNull());
        expect(mocks.fetchProject).toHaveBeenCalledWith('project-1', { onlyIfCurrent: true });
        expect(value('p2 の階')).toBe('floor-2F');
        expect(value('p5 の階')).toBe('floor-基礎');

        expect(screen.getByText(/柱の符号の図から柱の符号を読取/).parentElement!.textContent).toContain('p3');
        fireEvent.click(screen.getByText('読み取りを始める ▶'));
        await waitFor(() => expect(mocks.batchStart).toHaveBeenCalledOnce());
        expect(mocks.batchStart).toHaveBeenCalledWith('project-1', 'floor-1', 'drawing-1', 'replace', [
            { page: 4, role: 'SCHEDULE', floor_id: null },
            { page: 3, role: 'COLUMN_KEY', floor_id: null },
            { page: 1, role: 'FLOOR_PLAN', floor_id: 'floor-1' },
            { page: 2, role: 'FLOOR_PLAN', floor_id: 'floor-2F' },
            { page: 5, role: 'FLOOR_PLAN', floor_id: 'floor-基礎' },
            { page: 6, role: 'DETAIL', floor_id: null },   // 詳細図は伏図の後に図ごとに読む（2026-11-28 W5 の (6) の 2）
        ]);
    });

    describe('伏図の柱・壁の階', () => {
        const ALL_FLOORS = [
            { id: 'floor-1', name: '1F', members: [] as never[] },
            { id: 'floor-2F', name: '2F', members: [] as never[] },
            { id: 'floor-基礎', name: '基礎', members: [] as never[] },
        ];
        const toConfirm = async () => {
            storeState.currentProject.floors = ALL_FLOORS;
            await classify();
            return screen.getByLabelText('伏図の柱・壁の階') as HTMLSelectElement;
        };

        it('最初は「その階の床から上」が入っている。変えなければ設定を保存せずに取込を始める', async () => {
            const select = await toConfirm();
            expect(select.value).toBe('above');
            expect(screen.getByText(/その階の伏図の柱・壁を、その階の部材として登録します/)).toBeInTheDocument();

            fireEvent.click(screen.getByText('読み取りを始める ▶'));
            await waitFor(() => expect(mocks.batchStart).toHaveBeenCalledOnce());
            expect(mocks.projectUpdate).not.toHaveBeenCalled();
        });

        it('「1 つ下の階」を選ぶと、案件の設定へ保存してから取込を始める', async () => {
            const select = await toConfirm();
            fireEvent.change(select, { target: { value: 'below' } });
            expect(screen.getByText(/1 つ下の階の部材として登録します/)).toBeInTheDocument();

            fireEvent.click(screen.getByText('読み取りを始める ▶'));
            await waitFor(() => expect(mocks.batchStart).toHaveBeenCalledOnce());
            expect(mocks.projectUpdate).toHaveBeenCalledWith('project-1', { settings: { plan_vertical_members: 'below' } });
            expect(mocks.projectUpdate.mock.invocationCallOrder[0])
                .toBeLessThan(mocks.batchStart.mock.invocationCallOrder[0]);
        });

        it('設定の保存に失敗したら、取込を始めない', async () => {
            mocks.projectUpdate.mockRejectedValue({ response: { status: 409, data: { detail: '承認済みです' } } });
            const select = await toConfirm();
            fireEvent.change(select, { target: { value: 'below' } });

            fireEvent.click(screen.getByText('読み取りを始める ▶'));
            await waitFor(() => expect(mocks.projectUpdate).toHaveBeenCalledOnce());
            expect(mocks.batchStart).not.toHaveBeenCalled();
        });

        it('保存済みの選択から始まり、同じままなら保存し直さない', async () => {
            storeState.currentProject.settings = { plan_vertical_members: 'below' };
            const select = await toConfirm();
            expect(select.value).toBe('below');

            fireEvent.click(screen.getByText('読み取りを始める ▶'));
            await waitFor(() => expect(mocks.batchStart).toHaveBeenCalledOnce());
            expect(mocks.projectUpdate).not.toHaveBeenCalled();
        });

        it('前回の取込が残した候補を最初から入れて理由を示し、そのまま実行すれば人の選択として保存する', async () => {
            storeState.currentProject.settings = { plan_vertical_members_suggested: {
                value: 'below', reason: 'SC1（柱リストで 2F から始まる）は 2F の伏図に無く、3F の伏図に 1 本あります' } };
            const select = await toConfirm();
            expect(select.value).toBe('below');
            expect(screen.getByText(
                /前回の取込の結果から「1 つ下の階の柱・壁（その階の床を支える）」を入れてあります（SC1（柱リストで 2F から始まる）は 2F の伏図に無く、3F の伏図に 1 本あります）。図面を確かめて/,
            )).toBeInTheDocument();

            fireEvent.click(screen.getByText('読み取りを始める ▶'));
            await waitFor(() => expect(mocks.batchStart).toHaveBeenCalledOnce());
            expect(mocks.projectUpdate).toHaveBeenCalledWith('project-1', { settings: { plan_vertical_members: 'below' } });
        });

        it('候補を採らずに「その階の床から上」へ戻して実行すると、その選択を保存する（次に同じ候補を入れない）', async () => {
            storeState.currentProject.settings = { plan_vertical_members_suggested: { value: 'below', reason: '理由' } };
            const select = await toConfirm();
            fireEvent.change(select, { target: { value: 'above' } });

            fireEvent.click(screen.getByText('読み取りを始める ▶'));
            await waitFor(() => expect(mocks.batchStart).toHaveBeenCalledOnce());
            expect(mocks.projectUpdate).toHaveBeenCalledWith('project-1', { settings: { plan_vertical_members: 'above' } });
        });
    });

    it('階の作成が途中で失敗しても、作れた階は割り当てる', async () => {
        mocks.floorsCreate.mockImplementationOnce(async (_projectId: string, data: { name: string }) => {
            storeState.currentProject.floors = [
                ...storeState.currentProject.floors, { id: 'floor-2F', name: data.name, members: [] }];
            return { id: 'floor-2F', name: data.name };
        });
        mocks.floorsCreate.mockRejectedValueOnce({ response: { status: 400, data: { detail: '階の高さが不正です' } } });
        await classify();
        fireEvent.change(screen.getByLabelText('基礎 の高さ（m）'), { target: { value: '-1.5' } });
        fireEvent.click(screen.getByText('この階を作って割り当てる'));

        await waitFor(() => expect(value('p2 の階')).toBe('floor-2F'));
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(screen.getByLabelText('案件に無い階').textContent).toContain('案件にまだ 1 件ありません');
        expect(value('p5 の階')).toBe('');
        // 読み取りは始まっていない。残りの階は「読み取りを始める」で作り直せる
        expect(mocks.batchStart).not.toHaveBeenCalled();
        expect(screen.getByText('読み取りを始める ▶')).toBeEnabled();
    });

    it('伏図が 1 枚だけの図面は、これまでどおり今見ている階が初期値（階の一覧も出さない）', async () => {
        // 基礎伏図 1 枚だけを 1F の案件へ読む、これまでの使い方を変えない
        mocks.getTaskStatus.mockResolvedValue({ status: 'COMPLETED', result: { pages: [
            { page: 1, role: 'FLOOR_PLAN', title: '基礎伏図', floor_label: '基礎', ...byTitle },
            ...PAGES.slice(2).map(p => p.role === 'FLOOR_PLAN' ? { ...p, role: 'DETAIL' } : p),
        ] } });
        await classify();
        expect(value('p1 の役割')).toBe('FLOOR_PLAN');
        expect(value('p1 の階')).toBe('floor-1');
        expect(screen.queryByLabelText('案件に無い階')).toBeNull();
        expect(screen.getByText('読み取りを始める ▶')).toBeEnabled();
    });

    it('既にある階を人が選べば、階を作らずに進める', async () => {
        await classify();
        fireEvent.change(screen.getByLabelText('p2 の階'), { target: { value: 'floor-1' } });
        fireEvent.change(screen.getByLabelText('p5 の役割'), { target: { value: 'SKIP' } });
        expect(screen.queryByLabelText('案件に無い階')).toBeNull();
        expect(screen.getByText('読み取りを始める ▶')).toBeEnabled();
    });

    it('頁の多い図面では、対象外の頁を畳んで内訳を 1 行で示す（人が役割を変えた頁は畳まない）', async () => {
        const many = [
            ...PAGES,
            ...Array.from({ length: 20 }, (_, i) => ({ page: 7 + i, role: 'COVER_OR_NOTES', title: `仕様書(${i + 1})`, floor_label: null, ...byTitle })),
            { page: 27, role: 'OTHER', title: null, floor_label: null, confidence: 0, ok: false, error: '混雑しています' },
        ];
        mocks.drawingsList.mockResolvedValue({
            drawings: [{ id: 'drawing-1', filename: 'structure.pdf', page_count: 27, size_bytes: 1024 }],
        });
        mocks.getTaskStatus.mockResolvedValue({ status: 'COMPLETED', result: { pages: many } });
        render(<ImportWizard onClose={mocks.onClose} />);
        fireEvent.click(await screen.findByText(/structure\.pdf/));
        fireEvent.click(screen.getByText('選択した図面の頁を判定する →'));
        await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS); });
        await screen.findByLabelText('p5 の役割');

        const summary = screen.getByLabelText('頁の内訳').textContent ?? '';
        expect(summary).toContain('伏図 3 頁（1F・2F（未選択）・基礎（未選択））');
        expect(summary).toContain('断面リスト 1 頁');
        expect(summary).toContain('柱の符号の図 1 頁');
        expect(summary).toContain('断面図・詳細図 1 頁');
        expect(summary).toContain('対象外 21 頁');
        // 対象外の頁は畳む。判定できなかった頁（p27）と図ごとに読む頁（p6 の詳細図）は畳まない
        expect(screen.getByLabelText('p6 の役割')).toBeInTheDocument();
        expect(screen.queryByLabelText('p7 の役割')).toBeNull();
        expect(screen.queryByLabelText('p10 の役割')).toBeNull();
        expect(screen.getByLabelText('p27 の役割')).toBeInTheDocument();

        fireEvent.click(screen.getByText('対象外の頁も表示する'));
        expect(screen.getByLabelText('p10 の役割')).toBeInTheDocument();
        // 人が対象外へ変えた頁は、畳んでも見えたままにする（戻せるように）
        fireEvent.change(screen.getByLabelText('p4 の役割'), { target: { value: 'SKIP' } });
        fireEvent.click(screen.getByText('対象外の頁を畳む'));
        expect(screen.queryByLabelText('p10 の役割')).toBeNull();
        expect(screen.getByLabelText('p4 の役割')).toBeInTheDocument();
    });

    it('前回の判定の控えを表示した後で判定が失敗しても、控えを白紙に戻さない', async () => {
        mocks.classifyPages.mockResolvedValue({ task_id: 'task-1', cached_page_roles: PAGES });
        mocks.getTaskStatus.mockResolvedValue({ status: 'FAILED', result: {} });
        render(<ImportWizard onClose={mocks.onClose} />);
        fireEvent.click(await screen.findByText(/structure\.pdf/));
        fireEvent.click(screen.getByText('選択した図面の頁を判定する →'));
        await screen.findByLabelText('p6 の役割');
        await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS * 2); });
        await waitFor(() => expect(mocks.toastWarning).toHaveBeenCalledWith(
            expect.stringContaining('全頁を手動で選択してください')));
        // 控えの役割と階は残っている（すべて「対象外」に戻らない）
        expect([1, 3, 4, 6].map(n => value(`p${n} の役割`))).toEqual(['FLOOR_PLAN', 'COLUMN_KEY', 'SCHEDULE', 'DETAIL']);
        expect(value('p1 の階')).toBe('floor-1');
    });

    it('図名に階が複数ある伏図は、最初の階を入れたうえで、複数あることを示す', async () => {
        mocks.getTaskStatus.mockResolvedValue({ status: 'COMPLETED', result: { pages: [
            ...PAGES.slice(0, 5),
            { page: 6, role: 'FLOOR_PLAN', title: 'R階伏図・PHR階伏図', floor_label: 'RF', floor_labels: ['RF', 'PHRF'],
              confidence: 0.6, ok: true, source: 'title_text' },
        ] } });
        await classify();
        expect(screen.getByText('図名に階が複数（RF・PHRF）')).toBeInTheDocument();
        expect(screen.getByLabelText('p6 の階').textContent).toContain('未選択（図面は RF）');
    });

    it('判定を待っている間に人が直した頁は、後から届いた判定で上書きしない', async () => {
        // 前回の判定の控えがすぐ出て、新しい判定は後から届く
        mocks.classifyPages.mockResolvedValue({
            task_id: 'task-1',
            cached_page_roles: PAGES.map(p => p.page === 3 ? { ...p, role: 'OTHER' } : p),
        });
        mocks.getTaskStatus.mockResolvedValueOnce({ status: 'RUNNING', result: { progress: 50 } });
        render(<ImportWizard onClose={mocks.onClose} />);
        fireEvent.click(await screen.findByText(/structure\.pdf/));
        fireEvent.click(screen.getByText('選択した図面の頁を判定する →'));
        await screen.findByLabelText('p6 の役割');
        expect(value('p3 の役割')).toBe('SKIP');
        fireEvent.change(screen.getByLabelText('p6 の役割'), { target: { value: 'FLOOR_PLAN' } });

        await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS * 2); });
        await waitFor(() => expect(value('p3 の役割')).toBe('COLUMN_KEY'));   // 人が触っていない頁は新しい判定に従う
        expect(value('p6 の役割')).toBe('FLOOR_PLAN');                          // 人が直した頁はそのまま
        expect(value('p6 の階')).toBe('floor-1');
    });
});

describe('ImportWizardの続きから（2026-11-24・窓を閉じても始めからにならない）', () => {
    const FOUNDATION = [{ page: 1, role: 'FLOOR_PLAN', title: '基礎伏図', floor_label: '基礎', confidence: 0.95, ok: true, source: 'title_text' }];
    const value = (label: string) => (screen.getByLabelText(label) as HTMLSelectElement).value;
    beforeEach(() => {
        storeState.nextStep = null;
        mocks.drawingsList.mockResolvedValue({ drawings: [
            { id: 'drawing-1', filename: '基礎伏図.pdf', page_count: 1, size_bytes: 1024, page_roles: FOUNDATION },
        ] });
        mocks.batchStart.mockResolvedValue({ task_id: 'batch-1' });
    });

    it('頁の判定が済んだ図面を指定すると、AI を使わずに頁の確認から開き、1 回押せば始まる', async () => {
        render(<ImportWizard onClose={mocks.onClose} initialDrawingId="drawing-1" />);
        await screen.findByLabelText('p1 の役割');
        expect(value('p1 の役割')).toBe('FLOOR_PLAN');
        expect(value('p1 の階')).toBe('floor-1');
        expect(screen.getByTestId('reading-estimate').textContent).toContain('約 6〜10 分');

        await waitFor(() => expect(screen.getByText('読み取りを始める ▶')).toBeEnabled());
        fireEvent.click(screen.getByText('読み取りを始める ▶'));
        await waitFor(() => expect(mocks.batchStart).toHaveBeenCalledWith(
            'project-1', 'floor-1', 'drawing-1', 'replace', [{ page: 1, role: 'FLOOR_PLAN', floor_id: 'floor-1' }]));
        expect(mocks.classifyPages).not.toHaveBeenCalled();
    });

    it('指定が無くても 1 件だけの図面は選んであり、判定済みなら判定をやり直さずに進める', async () => {
        render(<ImportWizard onClose={mocks.onClose} />);
        fireEvent.click(await screen.findByText('頁の確認へ進む（判定済み）→'));
        await screen.findByLabelText('p1 の役割');
        expect(mocks.classifyPages).not.toHaveBeenCalled();
    });

    it('図面が 2 件以上ある時は、指定が無ければ勝手に選ばない', async () => {
        mocks.drawingsList.mockResolvedValue({ drawings: [
            { id: 'drawing-1', filename: 'a.pdf', page_count: 1, size_bytes: 1024, page_roles: FOUNDATION },
            { id: 'drawing-2', filename: 'b.pdf', page_count: 1, size_bytes: 1024 },
        ] });
        render(<ImportWizard onClose={mocks.onClose} />);
        await screen.findByText(/b\.pdf/);
        expect(screen.getByText('選択した図面の頁を判定する →')).toBeDisabled();
    });

    it('人が直した役割は、閉じて開き直しても残る。始めた後は控えを消す', async () => {
        const first = render(<ImportWizard onClose={mocks.onClose} initialDrawingId="drawing-1" />);
        await screen.findByLabelText('p1 の役割');
        fireEvent.change(screen.getByLabelText('p1 の役割'), { target: { value: 'SCHEDULE' } });
        first.unmount();

        render(<ImportWizard onClose={mocks.onClose} initialDrawingId="drawing-1" />);
        await screen.findByLabelText('p1 の役割');
        expect(value('p1 の役割')).toBe('SCHEDULE');
        await waitFor(() => expect(screen.getByText('読み取りを始める ▶')).toBeEnabled());
        fireEvent.click(screen.getByText('読み取りを始める ▶'));
        await waitFor(() => expect(mocks.batchStart).toHaveBeenCalledOnce());
        await waitFor(() => expect(localStorage.getItem('formwork.importWizard.drawing-1')).toBeNull());
    });

    it('控えの階が案件に無くなっていたら、その階へ入れない（未選択に戻す）', async () => {
        localStorage.setItem('formwork.importWizard.drawing-1', JSON.stringify({
            1: { role: 'FLOOR_PLAN', floorId: 'floor-gone', scheduleFloorId: null } }));
        render(<ImportWizard onClose={mocks.onClose} initialDrawingId="drawing-1" />);
        await screen.findByLabelText('p1 の役割');
        expect(value('p1 の階')).toBe('');
        expect(screen.getByText('読み取りを始める ▶')).toBeDisabled();
        expect(screen.getByText(/高さが入っていない階があります/)).toBeInTheDocument();
    });

    it('部材が無いと確かめた案件では「置き換え・追記」を選ばせない。それ以外は選ばせる', async () => {
        storeState.nextStep = { projectId: 'project-1', noMembers: true, action: { key: 'resume_import' } };
        const first = render(<ImportWizard onClose={mocks.onClose} initialDrawingId="drawing-1" />);
        await screen.findByLabelText('p1 の役割');
        expect(screen.queryByText(/今ある部材の扱い/)).toBeNull();
        first.unmount();

        storeState.nextStep = null;   // 積算準備の答えが無い間は、一覧が空でも選ばせる
        render(<ImportWizard onClose={mocks.onClose} initialDrawingId="drawing-1" />);
        await screen.findByLabelText('p1 の役割');
        expect(screen.getByText(/今ある部材の扱い/)).toBeInTheDocument();
    });

    it('判定を待つ間に別の図面を選んだら、届いた判定をその図面へ入れない', async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            mocks.drawingsList.mockResolvedValue({ drawings: [
                { id: 'drawing-1', filename: 'a.pdf', page_count: 1, size_bytes: 1024 },
                { id: 'drawing-2', filename: 'b.pdf', page_count: 1, size_bytes: 1024,
                  page_roles: [{ page: 1, role: 'SCHEDULE', ok: true }] },
            ] });
            mocks.classifyPages.mockResolvedValue({ task_id: 'task-1' });
            mocks.getTaskStatus.mockResolvedValue({ status: 'COMPLETED', result: { pages: FOUNDATION } });
            render(<ImportWizard onClose={mocks.onClose} />);
            fireEvent.click(await screen.findByText(/a\.pdf/));
            fireEvent.click(screen.getByText('選択した図面の頁を判定する →'));
            await waitFor(() => expect(mocks.classifyPages).toHaveBeenCalledOnce());
            fireEvent.click(screen.getByText('← 図面を選び直す'));
            fireEvent.click(screen.getByText(/b\.pdf/));
            fireEvent.click(screen.getByText('頁の確認へ進む（判定済み）→'));
            await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
            expect(value('p1 の役割')).toBe('SCHEDULE');
            expect(screen.getByText('読み取りを始める ▶')).toBeEnabled();
        } finally {
            vi.clearAllTimers();
            vi.useRealTimers();
        }
    });
});
