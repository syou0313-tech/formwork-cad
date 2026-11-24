import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ readiness: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), warning: vi.fn(), error: vi.fn(), info: vi.fn(), dismiss: vi.fn() } }));
vi.mock('@/services/api', () => ({
    readinessApi: { get: mocks.readiness }, membersApi: {}, projectsApi: {}, calculationApi: { get: vi.fn() },
}));

import { useProjectStore, type Project } from '@/store/useProjectStore';
import { EmptyProjectGuide } from './EmptyProjectGuide';
import { NextActionGuide } from './NextActionGuide';

const project = (members: unknown[] = []) => ({
    id: 'p1', name: '案件', settings: {}, floors: [{ id: 'f1', name: '1F', elevation: 0, members }],
}) as unknown as Project;
const RESUME = {
    key: 'resume_import', target: 'import_wizard', drawing_id: 'd1',
    label_ja: '図面の読み取りを始める（頁の判定は済み）', hint_ja: '「基礎伏図.pdf」の頁の判定は済んでいます。',
};
const answer = (action: unknown, options: { members?: 'error' | 'ok'; pending?: unknown } = {}) => ({
    items: [
        { key: 'members', level: options.members ?? 'error', label_ja: '部材', count: 0 },
        { key: 'drawing_stored', level: 'ok', label_ja: '保管図面 1 件', count: 1, pending_import: options.pending ?? null },
    ],
    next_action: action, summary: { errors: 1, warnings: 0, ok: 1, can_calculate: false },
});
const screenOf = () => render(<>
    <NextActionGuide onRunCalculation={vi.fn()} onOpenImportWizard={id => useProjectStore.getState().openImportWizard(id)} isCalculating={false} />
    <EmptyProjectGuide />
</>);
const guide = () => screen.findByRole('region', { name: 'この案件で次にすること' });

beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    useProjectStore.setState({
        currentProject: project(), currentFloorId: 'f1', activeImportTask: null, drawMode: null, isMeasurementMode: false,
        nextStep: null, importWizardOpen: false, importWizardDrawingId: null, readinessRevision: 0,
    });
    mocks.readiness.mockResolvedValue(answer(RESUME));
});

describe('部材 0 件の案件の案内', () => {
    it('サイドバーと同じ次の一手を出し、押すとその図面の続きから取込の画面を開く（積算準備は 1 回だけ取る）', async () => {
        screenOf();
        const box = await guide();
        expect(box.textContent).toContain('まだ部材がありません');
        expect(box.textContent).toContain('基礎伏図.pdf');
        fireEvent.click(screen.getByRole('button', { name: '図面の読み取りを始める（頁の判定は済み） ▶' }));
        expect(useProjectStore.getState().importWizardOpen).toBe(true);
        expect(useProjectStore.getState().importWizardDrawingId).toBe('d1');
        expect(mocks.readiness).toHaveBeenCalledOnce();
    });

    it('取込の画面を閉じたら、次の一手を取り直す', async () => {
        screenOf();
        await guide();
        act(() => useProjectStore.getState().closeImportWizard());
        await waitFor(() => expect(mocks.readiness).toHaveBeenCalledTimes(2));
    });

    it('読み取り中は押す所を出さない', async () => {
        mocks.readiness.mockResolvedValue(answer({ key: 'import_running', target: 'wait', label_ja: '図面を読み取っています' }));
        screenOf();
        const box = await guide();
        expect(box.textContent).toContain('図面を読み取っています');
        expect(screen.queryByRole('button', { name: /▶/ })).toBeNull();
        // サイドバーの案内も、押せない表示になる
        expect(screen.getByTestId('next-action-guide').textContent).toContain('図面を読み取っています');
        expect(screen.queryByRole('button', { name: '図面を読み取っています' })).toBeNull();
    });

    it('部材がある案件・読み込み中の案件には出さない', async () => {
        mocks.readiness.mockResolvedValue(answer({ key: 'run_calculation', target: 'calculate', label_ja: '積算を実行する' }, { members: 'ok' }));
        screenOf();
        await screen.findByRole('button', { name: '積算を実行する' });
        expect(screen.queryByRole('region', { name: 'この案件で次にすること' })).toBeNull();
    });

    it('作図中と、閉じた後は出さない（手で部材をかき足せる）', async () => {
        screenOf();
        await guide();
        act(() => useProjectStore.setState({ drawMode: 'WAL' }));
        expect(screen.queryByRole('region', { name: 'この案件で次にすること' })).toBeNull();
        act(() => useProjectStore.setState({ drawMode: null }));
        fireEvent.click(screen.getByRole('button', { name: 'この案内を閉じる' }));
        expect(screen.queryByRole('region', { name: 'この案件で次にすること' })).toBeNull();
    });

    it('別の案件の次の一手は使わない', async () => {
        screenOf();
        await guide();
        mocks.readiness.mockResolvedValue(answer({ key: 'run_calculation', target: 'calculate', label_ja: '積算を実行する' }, { members: 'ok' }));
        act(() => useProjectStore.setState({ currentProject: { ...project(), id: 'p2' } as Project }));
        expect(screen.queryByRole('region', { name: 'この案件で次にすること' })).toBeNull();
        await screen.findByRole('button', { name: '積算を実行する' });
        expect(screen.queryByRole('region', { name: 'この案件で次にすること' })).toBeNull();
    });
});

describe('取込の途中の図面の目印（部材がある案件）', () => {
    const STALE = { key: 'run_calculation', target: 'calculate', label_ja: '積算を実行する' };
    const PENDING = { drawing_id: 'd2', filename: '2階伏図.pdf', plan_pages: 1, schedule_pages: 0, column_key_pages: 0 };

    it('次の一手は変えず、続きを開く目印を出す', async () => {
        mocks.readiness.mockResolvedValue(answer(STALE, { members: 'ok', pending: PENDING }));
        screenOf();
        fireEvent.click(await screen.findByTestId('resume-import'));
        expect(screen.getByRole('button', { name: '積算を実行する' })).toBeInTheDocument();
        expect(useProjectStore.getState().importWizardDrawingId).toBe('d2');
    });

    it('読み取る頁が無い図面（意匠図など）は目印を出さない', async () => {
        mocks.readiness.mockResolvedValue(answer(STALE, { members: 'ok', pending: { ...PENDING, plan_pages: 0 } }));
        screenOf();
        await screen.findByRole('button', { name: '積算を実行する' });
        expect(screen.queryByTestId('resume-import')).toBeNull();
    });
});
