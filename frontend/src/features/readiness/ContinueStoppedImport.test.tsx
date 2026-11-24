import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ readiness: vi.fn(), go: vi.fn(), watch: vi.fn(), me: vi.fn() }));
vi.mock('sonner', () => ({
    toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn(), dismiss: vi.fn(), loading: vi.fn(() => 'toast') },
}));
vi.mock('@/services/api', () => ({
    readinessApi: { get: mocks.readiness }, batchImportApi: { continueStopped: mocks.go },
    api: { get: mocks.me }, membersApi: {}, projectsApi: {}, calculationApi: { get: vi.fn() },
}));
vi.mock('@/services/importTaskWatcher', () => ({ importTaskWatcher: { start: mocks.watch } }));

import { useAuthStore } from '@/store/useAuthStore';
import { useProjectStore, type Project } from '@/store/useProjectStore';
import { EmptyProjectGuide } from './EmptyProjectGuide';
import { NextActionGuide } from './NextActionGuide';

const ACTION = {
    key: 'continue_import', target: 'continue_import', task_id: 't1', drawing_id: 'd1', label_ja: '止めた頁の続きを読み取る（2頁）',
    hint_ja: 'AI の費用の上限（1 回の取込 70 米ドル）で、読み取りを止めました。会社の管理者が押せます',
};
const STOP = { task_id: 't1', drawing_id: 'd1', pages: [3, 4], schedule: false, limit: 'import', limit_name: '1 回の取込', limit_usd: '70', used_usd: '68' };
const answer = (action: unknown, empty: boolean, stop: unknown = STOP) => ({
    items: [{ key: 'members', level: empty ? 'error' : 'ok', label_ja: '部材', count: 0 },
        { key: 'drawing_stored', level: 'ok', label_ja: '保管図面 1 件', count: 1, cost_stop: stop }],
    next_action: action, summary: { errors: 0, warnings: 0, ok: 1, can_calculate: true },
});
const show = () => render(<>
    <NextActionGuide onRunCalculation={vi.fn()} onOpenImportWizard={vi.fn()} isCalculating={false} />
    <EmptyProjectGuide />
</>);
const role = (value: string) => useAuthStore.setState({ user: { role: value } as never });

beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    role('owner');
    mocks.go.mockResolvedValue({ task_id: 't2' });
    useProjectStore.setState({
        currentProject: { id: 'p1', name: '案件', settings: {}, floors: [{ id: 'f1', name: '1F', elevation: 0, members: [] }] } as unknown as Project,
        currentFloorId: 'f1', activeImportTask: null, drawMode: null, isMeasurementMode: false, nextStep: null, readinessRevision: 0,
    });
});

describe('費用の上限で止めた取込の続き', () => {
    it('部材 0 件では、次の一手と真ん中の案内の両方から続けられる（取込の画面は開かない）', async () => {
        mocks.readiness.mockResolvedValue(answer(ACTION, true));
        show();
        await waitFor(() => expect(screen.getAllByRole('button', { name: '止めた頁の続きを読み取る（2頁） ▶' })).toHaveLength(2));
        const buttons = screen.getAllByRole('button', { name: '止めた頁の続きを読み取る（2頁） ▶' });
        fireEvent.click(buttons[0]);
        await waitFor(() => expect(mocks.watch).toHaveBeenCalledWith(
            { taskId: 't2', projectId: 'p1', floorId: 'f1', toastId: 'toast' }));
        expect(mocks.go).toHaveBeenCalledExactlyOnceWith('p1', 't1');
        expect(useProjectStore.getState().importWizardOpen).toBe(false);
        // 目印は、次の一手と重ねて出さない
        expect(screen.queryByTestId('cost-stop')).toBeNull();
    });

    it('部材がある案件では、次の一手はそのまま、止めた頁と段を目印に出す', async () => {
        mocks.readiness.mockResolvedValue(answer({ key: 'run_calculation', target: 'calculate', label_ja: '積算を実行する' }, false));
        show();
        const mark = await screen.findByTestId('cost-stop');
        expect(mark.textContent).toContain('2 頁（3頁目・4頁目）は、AI の費用の上限（1 回の取込 70 米ドル）で止めました');
        expect(screen.getByTestId('next-action-primary').textContent).toContain('積算を実行する');
        fireEvent.click(screen.getByTestId('cost-stop-continue'));
        await waitFor(() => expect(mocks.go).toHaveBeenCalledWith('p1', 't1'));
    });

    it('管理者でなければ押せず、誰に頼むかが出る', async () => {
        role('member');
        mocks.readiness.mockResolvedValue(answer(ACTION, true));
        show();
        for (const button of await screen.findAllByRole('button', { name: '止めた頁の続きを読み取る（2頁） ▶' })) {
            expect(button).toBeDisabled();
        }
        expect(screen.getAllByText(/会社の管理者に/).length).toBeGreaterThan(0);
        // 頼まずに、読み取る頁を選び直す道は残っている
        fireEvent.click(screen.getAllByRole('button', { name: '読み取る頁を選び直す' })[0]);
        expect(useProjectStore.getState().importWizardDrawingId).toBe('d1');
        expect(mocks.go).not.toHaveBeenCalled();
    });

    it('開き直した直後（役割がまだ読まれていない）も押せて、読めたら役割に合わせる', async () => {
        useAuthStore.setState({ user: null });
        let answerMe: (value: unknown) => void = () => undefined;
        mocks.me.mockReturnValue(new Promise(resolve => { answerMe = resolve; }));
        mocks.readiness.mockResolvedValue(answer(ACTION, true));
        show();
        await waitFor(() => expect(screen.getAllByRole('button', { name: '止めた頁の続きを読み取る（2頁） ▶' })).toHaveLength(2));
        expect(screen.getAllByRole('button', { name: '止めた頁の続きを読み取る（2頁） ▶' })[0]).toBeEnabled();
        expect(screen.queryByText(/会社の管理者に、この案件/)).toBeNull();
        expect(mocks.me).toHaveBeenCalledWith('/api/auth/me');
        answerMe({ data: { role: 'member' } });
        expect((await screen.findAllByText(/会社の管理者に、この案件/)).length).toBeGreaterThan(0);
    });

    it('取込が動いている間と、断られた後（積算準備を取り直す）', async () => {
        mocks.readiness.mockResolvedValue(answer({ key: 'run_calculation', target: 'calculate', label_ja: '積算を実行する' }, false));
        mocks.go.mockRejectedValue(new Error('止めた後に、別の取込をしています'));
        show();
        fireEvent.click(await screen.findByTestId('cost-stop-continue'));
        await waitFor(() => expect(mocks.readiness.mock.calls.length).toBeGreaterThan(1));
        expect(mocks.watch).not.toHaveBeenCalled();
    });
});
