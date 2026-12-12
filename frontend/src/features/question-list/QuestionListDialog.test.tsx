/**
 * 質問の一覧の画面（C4・2026-11-22）
 *
 * 固定する仕様:
 *   - 7 段の見出しを聞く順に出し、行はサーバーの並びのまま段の下に置く。答えが要る問いの無い段も見出しを残す
 *   - 推奨の答えがあれば「推奨: …」、無ければ「推奨なし」（答えの要る行だけ）
 *   - 行から今ある画面（積算の設定・見落としの疑い・壁の質問・積算の実行）へ移り、一覧は閉じる。開けない画面は場所を案内する
 *   - 読めなかった確かめを黙って隠さない
 *   - 「すべて」に切り替えると済の行も出る
 * ストアは実物を使い、API だけをモックする。
 */
import { StrictMode } from 'react';
import { act, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import sample from '@/features/reading-v2/表示用のまとめ-見本.json';

const mocks = vi.hoisted(() => ({ get: vi.fn(), getSummary: vi.fn(), getRerun: vi.fn(), pilotState: vi.fn() }));
vi.mock('@/features/reading-v2/readingV2ViewApi', () => ({ readingV2ViewApi: {
    getSummary: mocks.getSummary, getRerun: mocks.getRerun,
} }));
vi.mock('@/services/api', () => ({
    questionListApi: { get: mocks.get }, readingV2Api: { state: mocks.pilotState },
    projectsApi: {}, readinessApi: {}, calculationApi: {}, membersApi: {},
}));

import { useProjectStore } from '@/store/useProjectStore';
import { QuestionListDialog } from './QuestionListDialog';
import { amountText, groupByStage } from './questionListModel';
import type { QuestionRow } from '@/services/api';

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
        questionListOpen: true, calculationSettingsOpen: false, watchOpen: false, wallQuestionsOpen: false,
    } as never);
}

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
        // 開けない画面は場所を案内する
        expect(screen.getByTestId('question-approval:approve').textContent).toContain('左の欄の「承認して確定」');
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
