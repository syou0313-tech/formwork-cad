/**
 * 質問の一覧の画面（C4・2026-11-22）
 *
 * 固定する仕様:
 *   - 7 段の見出しを聞く順に出し、行はサーバーの並びのまま段の下に置く。答えが要る問いの無い段も見出しを残す
 *   - 推奨の答えがあれば「推奨: …」、無ければ「推奨なし」（答えの要る行だけ）
 *   - 行から今ある画面（積算の設定・見落としの疑い・壁の質問・積算の実行）へ移り、一覧は閉じる。承認条件の確認では自動で確定しない
 *   - 読めなかった確かめを黙って隠さない
 *   - 「すべて」に切り替えると済の行も出る
 * ストアは実物を使い、API だけをモックする。
 */
import { StrictMode } from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import sample from '@/features/reading-v2/表示用のまとめ-見本.json';

const mocks = vi.hoisted(() => ({
    get: vi.fn(), getConnection: vi.fn(), getSummary: vi.fn(), getRerun: vi.fn(), pilotState: vi.fn(),
    readiness: vi.fn(), update: vi.fn(), project: vi.fn(), calculation: vi.fn(),
    coverage: vi.fn(), saveCoverage: vi.fn(), scope: vi.fn(), approve: vi.fn(),
}));
vi.mock('@/features/reading-v2/readingV2ViewApi', () => ({ readingV2ViewApi: {
    getConnection: mocks.getConnection, getSummary: mocks.getSummary, getRerun: mocks.getRerun,
} }));
vi.mock('@/services/api', () => ({
    questionListApi: { get: mocks.get }, readingV2Api: { state: mocks.pilotState },
    projectsApi: {
        get: mocks.project, drawingCoverage: mocks.coverage, confirmDrawingCoverage: mocks.saveCoverage,
        calculationScope: mocks.scope, approve: mocks.approve,
    },
    readinessApi: { get: mocks.readiness }, calculationApi: { get: mocks.calculation },
    floorsApi: { update: mocks.update }, membersApi: {},
}));

import { useAuthStore } from '@/store/useAuthStore';
import { useProjectStore } from '@/store/useProjectStore';
import { QuestionListDialog } from './QuestionListDialog';
import { amountText, groupByStage } from './questionListModel';
import type { QuestionRow } from '@/services/api';

const setRole = (role: string | null, isLoading = false) =>
    useAuthStore.setState({ user: role ? { role } as never : null, isLoading });

beforeEach(() => setRole('member'));

const TITLES = ['建物の条件', '通り芯', '図面の割り当て', '部材リスト', '伏図の読取確認', '積算と要確認', '承認と帳票'];

function q(id: string, stage: number, extra: Partial<QuestionRow> = {}): QuestionRow {
    const [source, key] = id.split(':');
    return {
        id, stage, stage_title: TITLES[stage - 1], member: null, member_title: null, source: source as QuestionRow['source'],
        key, title: `${id} の問い`, detail: null, count: null, state: 'open', recommended: null, target: null,
        target_key: null, level: null, low_m2: null, high_m2: null, ...extra,
    };
}

function list(rows: QuestionRow[], extra: Record<string, unknown> = {}) {
    return {
        version: 1,
        stages: TITLES.map((title, i) => ({
            stage: i + 1, title, total: rows.filter(r => r.stage === i + 1).length,
            open: rows.filter(r => r.stage === i + 1 && (r.state === 'open' || r.state === 'default')).length,
        })),
        questions: rows,
        summary: { total: rows.length, open: rows.filter(r => r.state === 'open' || r.state === 'default').length,
            open_without_recommended: rows.filter(r => r.state === 'open' && !r.recommended).length, first_open_stage: 1 },
        unmapped_kinds: [], failed_sources: [], ...extra,
    };
}

const ROWS = () => [
    q('settings:structure_type', 1, { state: 'default', recommended: 'ラーメン構造', target: 'calculation_settings',
        title: '構造の種類', detail: '今の値: ラーメン構造（既定のまま）' }),
    q('watch:slab_tops:1', 5, { member: 'slab', member_title: '床板', target: 'watch', high_m2: 12.5, low_m2: 3 }),
    q('walls:sections', 5, { member: 'wall', member_title: '壁', target: 'wall_questions', count: 4,
        recommended: '軸組図の下書き 2 区間' }),
    q('reading:floors', 5, { state: 'info', target: 'reading_review' }),
    q('readiness:calculation_stale', 6, { target: 'calculate' }),
    q('approval:approve', 7, { target: 'approval', count: 2 }),
    q('watch:off_grid_beams:2F', 2, { state: 'done', target: 'watch' }),
];

function openList(readingV2Pilot = false) {
    useProjectStore.setState({
        currentProject: { id: 'p1', name: '案件1', reading_v2_pilot: readingV2Pilot, floors: [], settings: {}, calculation_stale_at: null, calculation_stale_reason: null },
        questionListOpen: true, questionVisit: null, calculationSettingsOpen: false, watchOpen: false, wallQuestionsOpen: false, nextStep: null,
        importWizardOpen: false, importWizardDrawingId: null, watchTargetKey: null, currentFloorId: 'f1', selectedMemberIds: [],
    } as never);
}

describe('保存した読取結果との接続', () => {
    function openSaved(startsWithPilot = false) {
        openList(true);
        const currentProject = useProjectStore.getState().currentProject!;
        useProjectStore.setState({ currentProject: { ...currentProject, reading_v2_saved: true }, questionListStartsWithPilot: startsWithPilot });
    }

    beforeEach(() => {
        vi.resetAllMocks();
        mocks.get.mockResolvedValue(list([]));
        mocks.getRerun.mockResolvedValue({ 状態: '未実行' });
        mocks.pilotState.mockResolvedValue({ pilot: null });
    });
    afterEach(() => {
        act(() => useProjectStore.setState({ questionListOpen: false, questionListStartsWithPilot: false, importWizardOpen: false }));
    });

    it('未接続では古いまとめを要求せず図面取込へ戻れる', async () => {
        openSaved();
        mocks.getConnection.mockResolvedValue({ status: 'idle', drawing_id: null, message: '' });
        render(<QuestionListDialog />);
        fireEvent.click(await screen.findByRole('button', { name: '図面取込を開く' }));
        expect(useProjectStore.getState()).toMatchObject({ questionListOpen: false, importWizardOpen: true });
        expect(mocks.getSummary).not.toHaveBeenCalled();
        expect(mocks.pilotState).not.toHaveBeenCalled();
    });

    it('接続した図面との一致を確かめ、別の図面の結果や帳票を表示しない', async () => {
        openSaved();
        mocks.getConnection.mockResolvedValue({ status: 'completed', drawing_id: 'd1', message: '' });
        mocks.getSummary.mockResolvedValueOnce({ ...sample, 行: [], 原図: { 図面の番号: 'd2', ファイル名: '別紙.pdf' } })
            .mockResolvedValueOnce({ ...sample, 行: [], 原図: { 図面の番号: 'd1', ファイル名: '照合済み.pdf' },
                社内帳票: { 取得可能: true, 理由: '社内確認用です。' } });
        render(<QuestionListDialog />);
        expect(await screen.findByRole('alert')).toHaveTextContent('接続した図面と読取結果を照合できませんでした');
        expect(screen.queryByText('別紙.pdf')).toBeNull();
        expect(screen.queryByRole('button', { name: 'Excelを取得' })).toBeNull();

        fireEvent.click(screen.getByRole('button', { name: '状態を読み直す' }));
        expect(await screen.findByText('照合済み.pdf')).toBeVisible();
        expect(screen.getByRole('button', { name: 'Excelを取得' })).toBeEnabled();
        expect(screen.getByText('社内確認用です。')).toBeVisible();
    });

    it('両方が有効でも柱の取込からは柱一本の確認へ進む', async () => {
        openSaved(true);
        render(<QuestionListDialog />);
        expect(await screen.findByRole('heading', { name: '新しい読み取り（開発用）' })).toBeVisible();
        expect(mocks.pilotState).toHaveBeenCalledWith('p1');
        expect(mocks.getConnection).not.toHaveBeenCalled();
    });
});

describe('質問の一覧の画面', () => {
    beforeEach(() => { vi.resetAllMocks(); });
    afterEach(() => {
        vi.restoreAllMocks();
        act(() => {
            useProjectStore.setState({ questionListOpen: false, calculationSettingsOpen: false, watchOpen: false,
                wallQuestionsOpen: false } as never);
        });
    });

    it('不足項目と部材数を別々に示し、同じ符号でも該当階の読取確認を開く', async () => {
        mocks.get.mockResolvedValue(list(['1階', '2階'].map((floor, index) =>
            q(`scope:MISSING_REQUIRED_DIMENSIONS:m${index}`, 5, {
                title: `${floor}　柱　C1 の寸法不足`, detail: index === 0 ? '幅が未入力' : '高さが未入力',
                count: index + 1, target: 'reading_review', target_key: `f${index}`,
            }))));
        openList();
        render(<QuestionListDialog />);
        const lower = await screen.findByTestId('question-scope:MISSING_REQUIRED_DIMENSIONS:m0');
        const upper = screen.getByTestId('question-scope:MISSING_REQUIRED_DIMENSIONS:m1');
        expect(lower.textContent).toContain('幅が未入力');
        expect(upper.textContent).toContain('高さが未入力');
        expect(upper.textContent).toContain('2部材');
        expect(within(lower).getByRole('link').getAttribute('href')).toBe('/projects/p1/review?floor=f0');
        expect(within(upper).getByRole('link').getAttribute('href')).toBe('/projects/p1/review?floor=f1');
    });

    it('7 段を聞く順に出し、推奨のある問いと推奨なしの問いを分けて見せる', async () => {
        mocks.get.mockResolvedValue(list(ROWS()));
        openList();
        render(<QuestionListDialog onRunCalculation={vi.fn()} />);
        await screen.findByTestId('question-settings:structure_type');
        const headings = screen.getAllByRole('heading', { level: 3 }).map(h => h.textContent ?? '');
        expect(headings.map(h => h.match(/段 (\d)/)?.[1])).toEqual(['1', '2', '3', '4', '5', '6', '7']);
        // 済の行は既定の絞り込みでは出さないが、段の見出しは残す。数えていない行（読取の確認）は隠さない
        expect(screen.queryByTestId('question-watch:off_grid_beams:2F')).toBeNull();
        expect(within(screen.getByTestId('question-stage-2')).getByText('この段で残っている問いはありません')).toBeTruthy();
        expect(screen.getByTestId('question-settings:structure_type').textContent).toContain('推奨: ラーメン構造');
        expect(screen.getByTestId('question-settings:structure_type').textContent).toContain('既定のまま');
        expect(screen.getByTestId('question-watch:slab_tops:1').textContent).toContain('推奨なし');
        expect(screen.getByTestId('question-watch:slab_tops:1').textContent).toContain('約 3〜12.5㎡');
        // 段 5 の中はサーバーの並び（床板 → 壁）のまま
        const stage5 = within(screen.getByTestId('question-stage-5')).getAllByRole('listitem').map(li => li.dataset.testid);
        expect(stage5).toEqual(['question-watch:slab_tops:1', 'question-walls:sections', 'question-reading:floors']);
        // 場所の説明を探さず直接、承認条件の画面を開ける
        expect(within(screen.getByTestId('question-approval:approve')).getByRole('button', { name: '承認の条件を確認する' })).toBeEnabled();
        // 読取の確認は頁へのリンク
        const link = within(screen.getByTestId('question-reading:floors')).getByRole('link');
        expect(link.getAttribute('href')).toBe('/projects/p1/review');

        fireEvent.click(screen.getByRole('button', { name: 'すべて' }));
        expect(screen.getByTestId('question-watch:off_grid_beams:2F').textContent).toContain('済');
    });

    it('通信失敗を示し、再試行で得たまとめを1回の取得で表示する', async () => {
        mocks.get.mockResolvedValue(list(ROWS()));
        mocks.getSummary.mockRejectedValueOnce(new Error('Network Error'))
            .mockResolvedValue({ ...sample, 行: [], 問い: [] });
        mocks.getRerun.mockResolvedValue({ 状態: '未実行' });
        openList(true);
        render(<QuestionListDialog />);
        expect(await screen.findByRole('alert')).toHaveTextContent('サーバーに接続できません');
        expect(mocks.pilotState).not.toHaveBeenCalled();
        fireEvent.click(screen.getByRole('button', { name: '読み取り結果を再試行' }));
        expect(await screen.findByText('結果の行はありません')).toBeVisible();
        expect(mocks.getSummary).toHaveBeenCalledTimes(2);

        fireEvent.click(screen.getByRole('button', { name: '今までの質問の一覧を見る' }));
        mocks.getSummary.mockRejectedValueOnce({ response: { status: 409,
            data: { error: { code: 'CONFLICT', message: '図面の指紋が一致しません' } } } });
        fireEvent.click(screen.getByRole('button', { name: '新しい読み取りの結果を見る' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('図面の指紋が一致しません');
        expect(mocks.pilotState).not.toHaveBeenCalled();
    });

    it('未作成の時だけ以前の確認欄を出し、読み直すと新しい結果に切り替わる', async () => {
        mocks.get.mockResolvedValue(list(ROWS()));
        mocks.getSummary.mockRejectedValueOnce({ response: { status: 409,
            data: { error: { code: 'READING_SUMMARY_NOT_READY' } } } })
            .mockResolvedValue({ ...sample, 行: [], 問い: [] });
        mocks.pilotState.mockResolvedValue({ reading: null, pilot: null });
        mocks.getRerun.mockResolvedValue({ 状態: '未実行' });
        openList(true);
        render(<QuestionListDialog />);
        expect(await screen.findByText(/図面取込で「新しい読み取りを試す」/)).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: '読み直す' }));
        expect(await screen.findByText('結果の行はありません')).toBeVisible();
        expect(mocks.getSummary).toHaveBeenCalledTimes(2);
    });

    it('開いた直後に副作用を再実行しても既存の問いを表示する', async () => {
        mocks.get.mockResolvedValue(list(ROWS()));
        openList();
        render(<StrictMode><QuestionListDialog /></StrictMode>);
        expect(await screen.findByTestId('question-settings:structure_type')).toBeTruthy();
    });

    it('行から今ある画面へ移り、一覧を閉じる', async () => {
        mocks.get.mockResolvedValue(list(ROWS()));
        const run = vi.fn();
        openList();
        const { unmount } = render(<QuestionListDialog onRunCalculation={run} />);
        fireEvent.click(await screen.findByRole('button', { name: '壁の質問を開く' }));
        expect(useProjectStore.getState().wallQuestionsOpen).toBe(true);
        expect(useProjectStore.getState().questionListOpen).toBe(false);
        unmount();

        openList();
        render(<QuestionListDialog onRunCalculation={run} />);
        fireEvent.click(await screen.findByRole('button', { name: '積算の設定を開く' }));
        expect(useProjectStore.getState().calculationSettingsOpen).toBe(true);
    });

    it('積算の実行と見落としの疑いへ移る', async () => {
        mocks.get.mockResolvedValue(list(ROWS()));
        const run = vi.fn();
        openList();
        const { unmount } = render(<QuestionListDialog onRunCalculation={run} />);
        fireEvent.click(await screen.findByRole('button', { name: '積算を実行する' }));
        expect(run).toHaveBeenCalledTimes(1);
        unmount();
        openList();
        render(<QuestionListDialog onRunCalculation={run} />);
        fireEvent.click(await screen.findByRole('button', { name: '見落としの疑いを開く' }));
        expect(useProjectStore.getState().watchOpen).toBe(true);
    });

    it('読めなかった確かめと読み込みの失敗を隠さない', async () => {
        mocks.get.mockResolvedValueOnce(list(ROWS(), {
            failed_sources: [{ source: 'walls', label_ja: '壁の質問', error: 'RuntimeError' }] }));
        openList();
        const { unmount } = render(<QuestionListDialog />);
        expect((await screen.findByTestId('question-list-failed')).textContent).toContain('壁の質問');
        unmount();

        mocks.get.mockRejectedValueOnce(new Error('network'));
        openList();
        render(<QuestionListDialog />);
        expect((await screen.findByRole('alert')).textContent).toContain('質問の一覧を読めませんでした');
    });
});

describe('質問から該当箇所へ移り、残っている問いに戻る', () => {
    const heightRow = q('floors:story_height', 1, { target: 'floor_settings' });
    const readyRow = q('readiness:not_in_total', 5, { target: 'readiness', target_key: 'not_in_total' });
    const importRow = q('readiness:members', 5, { target: 'import_wizard' });
    const pageRow = q('coverage:pages', 3, { target: 'drawing_coverage' });
    const approveRow = q('approval:approve', 7, { target: 'approval' });
    const floors = [
        { id: 'f1', name: '1階', story_height: 2.8, members: [] },
        { id: 'f2', name: '2階', story_height: null, members: [] },
        { id: 'f3', name: '3階', story_height: null, members: [] },
    ];
    const project = { id: 'p1', name: '案件1', settings: {}, floors };
    beforeEach(() => {
        vi.resetAllMocks();
        openList();
        useProjectStore.setState({ currentProject: project } as never);
        mocks.project.mockResolvedValue({ data: project });
        mocks.calculation.mockResolvedValue({ data: null });
        mocks.coverage.mockResolvedValue({ required: false, pages: [] });
    });
    afterEach(() => {
        vi.restoreAllMocks();
        act(() => { useProjectStore.getState().setProject(null); });
    });

    it('取込の続きを開き、閉じた後に元の問いと絞り込みに戻る', async () => {
        mocks.get.mockResolvedValue(list([heightRow, importRow]));
        useProjectStore.setState({ nextStep: { projectId: 'p1', action: { target: 'import_wizard', drawing_id: 'd2' } } } as never);
        render(<QuestionListDialog />);
        await screen.findByText(importRow.title);
        fireEvent.click(screen.getByRole('button', { name: 'すべて' }));
        fireEvent.click(screen.getByRole('button', { name: '図面の取込を開く' }));
        expect(useProjectStore.getState()).toMatchObject({ importWizardOpen: true, importWizardDrawingId: 'd2', questionListOpen: false });
        expect(screen.queryByTestId('question-list-dialog')).toBeNull();
        act(() => { useProjectStore.getState().closeImportWizard(); });
        expect(await screen.findByRole('button', { name: '図面の取込を開く' })).toHaveFocus();
        expect(screen.getByRole('button', { name: 'すべて' })).toHaveAttribute('aria-pressed', 'true');
        expect(mocks.get).toHaveBeenCalledTimes(2);
    });

    it('未入力の階から選んだ1階分だけ保存し、再取得後は次の未解決へ進む', async () => {
        mocks.get.mockResolvedValueOnce(list([heightRow, readyRow])).mockResolvedValue(list([readyRow]));
        render(<QuestionListDialog />);
        fireEvent.click(await screen.findByRole('button', { name: '階高を入力する' }));
        const floor = screen.getByRole('combobox');
        expect(within(floor).queryByText('1階')).toBeNull();
        fireEvent.change(floor, { target: { value: 'f3' } });
        const input = screen.getByLabelText('階高（m）');
        fireEvent.change(input, { target: { value: '3.2m' } });
        const save = screen.getByRole('button', { name: '3階の階高を保存して一覧に戻る' });
        fireEvent.click(save);
        expect(screen.getByRole('alert')).toHaveTextContent('50以下');
        expect(mocks.update).not.toHaveBeenCalled();
        fireEvent.change(input, { target: { value: '３．２' } });
        fireEvent.click(save);
        fireEvent.click(save);
        expect(await screen.findByRole('button', { name: '積算準備の項目を開く' })).toHaveFocus();
        expect(mocks.update).toHaveBeenCalledTimes(1);
        expect(mocks.update).toHaveBeenCalledWith('f3', { story_height: 3.2, only_if_story_height_unset: true });
        expect(mocks.project).toHaveBeenCalledWith('p1');
        expect(useProjectStore.getState().currentFloorId).toBe('f1');
    });

    it('未保存の階高を黙って失わず、保存の競合は最新の値と区別する', async () => {
        mocks.get.mockResolvedValue(list([heightRow]));
        mocks.update.mockRejectedValue({ response: { status: 409 } });
        mocks.project.mockResolvedValue({ data: { ...project, floors: [{ ...floors[1], story_height: 4 }] } });
        const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
        render(<QuestionListDialog />);
        fireEvent.click(await screen.findByRole('button', { name: '階高を入力する' }));
        fireEvent.change(screen.getByLabelText('階高（m）'), { target: { value: '3.2' } });
        fireEvent.keyDown(window, { key: 'Escape' });
        expect(confirm).toHaveBeenCalledOnce();
        expect(screen.getByLabelText('階高（m）')).toHaveValue('3.2');
        fireEvent.click(screen.getByRole('button', { name: '2階の階高を保存して一覧に戻る' }));
        await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('4 m に設定済み'));
        expect(screen.getByRole('alert')).toHaveTextContent('3.2 m で上書きしていません');
        expect(mocks.update).toHaveBeenCalledOnce();
    });

    it('準備を読めなければ再取得し、該当の階の読取確認を案内する', async () => {
        mocks.get.mockResolvedValue(list([readyRow]));
        mocks.readiness.mockRejectedValueOnce(new Error('offline')).mockResolvedValue({ items: [
            { key: 'other', label_ja: '別の項目' },
            { key: 'not_in_total', level: 'warning', label_ja: '未算入部材', target: 'review', floor_id: 'f3' },
        ] });
        render(<QuestionListDialog />);
        fireEvent.click(await screen.findByRole('button', { name: '積算準備の項目を開く' }));
        fireEvent.click(await screen.findByRole('button', { name: '再取得' }));
        expect(await screen.findByRole('link', { name: '読取確認で開く' })).toHaveAttribute('href', '/projects/p1/review?floor=f3');
        expect(screen.queryByText('別の項目')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: '質問の一覧に戻る' }));
        expect(await screen.findByRole('button', { name: '積算準備の項目を開く' })).toHaveFocus();
    });

    it('読取確認では直せない部材は該当階で選択し、上のボタンで元の問いに戻れる', async () => {
        mocks.get.mockResolvedValue(list([readyRow]));
        mocks.readiness.mockResolvedValue({ items: [
            { key: 'not_in_total', target: 'member', floor_id: 'f2', member_id: 'stair' },
        ] });
        render(<QuestionListDialog />);
        fireEvent.click(await screen.findByRole('button', { name: '積算準備の項目を開く' }));
        fireEvent.click(await screen.findByRole('button', { name: '対象の部材を開く' }));
        expect(useProjectStore.getState()).toMatchObject({ currentFloorId: 'f2', selectedMemberIds: ['stair'], questionListOpen: false });
        act(() => useProjectStore.getState().setQuestionListOpen(true));
        expect(await screen.findByRole('button', { name: '積算準備の項目を開く' })).toHaveFocus();
    });

    it('頁の照合では承認ボタンを出さない。途中保存後に質問を再取得する', async () => {
        const coverage = { required: true, fingerprint: 'f1', summary: {}, issues: [], possible_duplicates: [],
            pages: [{ drawing_id: 'd1', filename: '伏図', page: 1, status: 'pending', note: '', member_count: 0 }] };
        mocks.get.mockResolvedValue(list([pageRow]));
        mocks.coverage.mockResolvedValue(coverage);
        mocks.saveCoverage.mockResolvedValue(coverage);
        render(<QuestionListDialog />);
        fireEvent.click(await screen.findByRole('button', { name: '頁ごとの照合を開く' }));
        const note = await screen.findByLabelText('伏図 1頁の確認根拠');
        expect(mocks.scope).not.toHaveBeenCalled();
        expect(screen.queryByRole('button', { name: '承認して確定する' })).not.toBeInTheDocument();
        fireEvent.change(note, { target: { value: '確認中' } });
        vi.spyOn(window, 'confirm').mockReturnValue(false);
        fireEvent.click(screen.getByRole('button', { name: '質問の一覧に戻る' }));
        expect(note).toHaveValue('確認中');
        fireEvent.click(screen.getByRole('button', { name: '途中保存（未完了）' }));
        expect(await screen.findByRole('button', { name: '頁ごとの照合を開く' })).toHaveFocus();
        expect(mocks.saveCoverage).toHaveBeenCalledWith('p1', expect.objectContaining({ checked: false }));
        expect(mocks.approve).not.toHaveBeenCalled();
    });

    it('承認条件を開くだけでは承認しない。戻った時に質問を読み直す', async () => {
        mocks.get.mockResolvedValue(list([approveRow]));
        mocks.scope.mockResolvedValue({ issues: [], summary: { can_approve: true } });
        render(<QuestionListDialog />);
        fireEvent.click(await screen.findByRole('button', { name: '承認の条件を確認する' }));
        await waitFor(() => expect(screen.getByRole('button', { name: '承認して確定する' })).toBeEnabled());
        fireEvent.keyDown(window, { key: 'Escape' });
        expect(await screen.findByRole('button', { name: '承認の条件を確認する' })).toHaveFocus();
        expect(mocks.approve).not.toHaveBeenCalled();
    });

    it('見落としの該当キーを渡し、案件変更時には別の案件で一覧を開き直さない', async () => {
        const key = 'plan_sections:draw1:3';
        mocks.get.mockResolvedValue(list([q(`watch:${key}`, 5, { target: 'watch', target_key: key })]));
        render(<QuestionListDialog />);
        fireEvent.click(await screen.findByRole('button', { name: '見落としの疑いを開く' }));
        expect(useProjectStore.getState().watchTargetKey).toBe(key);
        await act(async () => { useProjectStore.getState().setProject({ ...project, id: 'p2' } as never); });
        expect(useProjectStore.getState()).toMatchObject({ watchTargetKey: null, watchReview: null, watchOpen: false, questionListOpen: false, questionVisit: null });
        expect(mocks.get).toHaveBeenCalledOnce();
    });

    it('編集権限が未取得・不明・閲覧者なら入力を案内せず、原図の疑いを開く操作は残す', async () => {
        setRole(null, true);
        mocks.get.mockResolvedValue(list([heightRow, importRow,
            q('readiness:calculation_stale', 6, { target: 'calculate' }),
            q('watch:疑い', 5, { target: 'watch' })]));
        render(<QuestionListDialog onRunCalculation={vi.fn()} />);
        expect(await screen.findByRole('note')).toHaveTextContent('権限を確認中');
        await screen.findByRole('button', { name: '見落としの疑いを開く' });
        expect(screen.queryByRole('button', { name: '階高を入力する' })).toBeNull();
        act(() => setRole('unknown'));
        expect(screen.getByRole('note')).toHaveTextContent('権限を確認できません');
        act(() => setRole('viewer'));
        expect(screen.getByRole('note')).toHaveTextContent('閲覧者');
        expect(screen.getAllByText('閲覧のみ')).toHaveLength(3);
        expect(screen.queryByText(/承認済みのため/)).toBeNull();
        expect(screen.getByRole('button', { name: '見落としの疑いを開く' })).toBeEnabled();
        expect(mocks.update).not.toHaveBeenCalled();
        act(() => setRole('ADMIN'));
        expect(screen.getByRole('button', { name: '階高を入力する' })).toBeEnabled();
    });

    it('入力途中で権限が変わっても階高を失わず、送信を止める', async () => {
        setRole('owner');
        mocks.get.mockResolvedValue(list([heightRow]));
        render(<QuestionListDialog />);
        fireEvent.click(await screen.findByRole('button', { name: '階高を入力する' }));
        const input = screen.getByLabelText('階高（m）');
        fireEvent.change(input, { target: { value: '3.25' } });
        act(() => setRole('VIEWER'));
        expect(screen.getByRole('note')).toHaveTextContent('閲覧者');
        expect(input).toHaveValue('3.25');
        expect(input).toBeDisabled();
        const save = screen.getByRole('button', { name: /の階高を保存/ });
        expect(save).toBeDisabled();
        fireEvent.submit(input.closest('form')!);
        expect(mocks.update).not.toHaveBeenCalled();
        act(() => setRole('member'));
        mocks.update.mockRejectedValueOnce({ response: { status: 403 } });
        fireEvent.click(save);
        expect(await screen.findByRole('note')).toHaveTextContent('編集が許可されません');
        expect(input).toHaveValue('3.25');
        expect(save).toBeDisabled();
        expect(mocks.update).toHaveBeenCalledTimes(1);
    });

    it('承認済み案件では未入力の階高、取込、積算のボタンを出さない', async () => {
        useProjectStore.setState({ currentProject: { ...project, settings: { status: 'approved' } } } as never);
        mocks.get.mockResolvedValue(list([heightRow, importRow, q('readiness:calculation_stale', 6, { target: 'calculate' })]));
        render(<QuestionListDialog onRunCalculation={vi.fn()} />);
        expect(await screen.findAllByText('承認済みのため変更できません')).toHaveLength(3);
        expect(screen.queryByRole('button', { name: '階高を入力する' })).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: '図面の取込を開く' })).not.toBeInTheDocument();
        expect(screen.queryByRole('button', { name: '積算を実行する' })).not.toBeInTheDocument();
    });
});

describe('質問の一覧の決まり', () => {
    it('量の分からない行は量を出さない（0 にしない）', () => {
        expect(amountText(q('watch:a', 5))).toBeNull();
        expect(amountText(q('watch:a', 5, { high_m2: 4, low_m2: 4 }))).toBe('約 4㎡');
    });

    it('段ごとに束ね、絞り込みで行が無い段も残す', () => {
        const rows = ROWS();
        const groups = groupByStage(list(rows).stages, rows, 'open');
        expect(groups.map(g => g.stage)).toEqual([1, 2, 3, 4, 5, 6, 7]);
        expect(groups[1].rows).toHaveLength(0);
        expect(groupByStage(list(rows).stages, rows, 'all')[1].rows).toHaveLength(1);
    });
});
