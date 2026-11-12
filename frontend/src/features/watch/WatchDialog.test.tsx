/**
 * 見落としの疑いの画面（2026-11-12・計画の追記 9）
 *
 * 固定する仕様:
 *   - 答えが要る疑い（不足の見込みの大きい順）→ 推奨で進めたもの・知らせ → 答えたもの、の順に出す。右に確かめた項目
 *   - 選択肢を押すと、疑いの鍵・答え・理由・画面が見ていた指紋を送る。保存できたら積算準備を取り直す
 *   - 疑いの中身が変わっていた（409 WATCH_CHANGED）時は読み直す。承認済みは押せない
 * ストアは実物を使い、API だけをモックする。
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    get: vi.fn(),
    answer: vi.fn(),
    toastSuccess: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: { success: mocks.toastSuccess, error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}));
vi.mock('@/services/api', () => ({
    watchApi: { get: mocks.get, answer: mocks.answer },
    projectsApi: {}, readinessApi: {}, calculationApi: {}, membersApi: {},
}));

import { useProjectStore } from '@/store/useProjectStore';
import { ANSWER_SAVED, WatchDialog } from './WatchDialog';

const OPTIONS = [
    { value: 'add', label: '床板を足す（取込で読み直すか、手で足す）', resolves: false },
    { value: 'separate', label: '別途（この見積に含めない）', resolves: true },
];

function suspicion(key: string, extra: Record<string, unknown> = {}) {
    return {
        key, kind: 'floor_coverage', title: `${key} の床が足りない疑い`, location: { floors: [key] },
        evidence: '範囲 4,082㎡ のうち床板 17㎡（0%）', low_m2: 2392, high_m2: 3257, handling: 'ask',
        question: '1階の床を支える梁は、基礎伏図に描かれていますか', options: OPTIONS, recommended: 'add',
        convention: 13, fingerprint: `fp-${key}`, state: 'unanswered', answer: null, chosen: null, resolved: false,
        condition: null, ...extra,
    };
}

function result(suspicions: unknown[]) {
    return {
        version: '1', suspicions, thresholds: {}, conditions: [],
        checks: [{ watch: 'floor_coverage', label: '床の網羅', target: '1F（高さ 0.00m）', result: 'suspect', detail: '範囲…' },
                 { watch: 'floor_coverage', label: '床の網羅', target: '2F（高さ 5.00m）', result: 'ok', detail: '範囲…' }],
        totals: { count: suspicions.length, unresolved: 1, unknown: 0, flagged_low_m2: 2419, flagged_high_m2: 3847,
                  unresolved_low_m2: 2392, unresolved_high_m2: 3257, unresolved_unknown: 0 },
    };
}

function openFor(settings: Record<string, unknown> = {}) {
    useProjectStore.setState({
        currentProject: { id: 'p1', name: '案件1', floors: [], settings, calculation_stale_at: null, calculation_stale_reason: null },
        watchOpen: true,
        readinessRevision: 0,
    } as never);
}

describe('見落としの疑いの画面', () => {
    beforeEach(() => {
        mocks.get.mockReset();
        mocks.answer.mockReset();
        mocks.toastSuccess.mockReset();
    });
    afterEach(() => {
        act(() => { useProjectStore.setState({ watchOpen: false } as never); });
    });

    it('答えが要る疑いを先に、確かめた項目を右に出す', async () => {
        mocks.get.mockResolvedValue(result([
            suspicion('RF', { low_m2: 28, high_m2: 591, state: 'auto', chosen: 'separate', resolved: true }),
            suspicion('1F'),
        ]));
        openFor();
        render(<WatchDialog />);
        const list = await screen.findByTestId('watch-suspicions');
        const cards = within(list).getAllByTestId('watch-suspicion');
        expect(cards.map(card => card.getAttribute('data-key'))).toEqual(['1F', 'RF']);
        expect(within(cards[0]).getByText('見込み 約 2,392〜3,257㎡')).toBeTruthy();
        expect(within(cards[0]).getByText('推奨')).toBeTruthy();
        expect(within(list).getByText('推奨で進めたもの・知らせ（あとで直せます）')).toBeTruthy();
        const checks = screen.getByTestId('watch-checks');
        expect(within(checks).getByText('疑い')).toBeTruthy();
        expect(within(checks).getByText('問題なし')).toBeTruthy();
    });

    it('選択肢を押すと鍵・答え・理由・指紋を送り、積算準備を取り直す', async () => {
        mocks.get.mockResolvedValue(result([suspicion('1F')]));
        mocks.answer.mockResolvedValue(result([suspicion('1F', { state: 'answered', chosen: 'separate', resolved: true })]));
        openFor();
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        fireEvent.change(within(card).getByRole('textbox'), { target: { value: '別工事' } });
        fireEvent.click(within(card).getByRole('button', { name: /別途/ }));
        await waitFor(() => expect(mocks.answer).toHaveBeenCalledWith('p1', [
            { key: '1F', answer: 'separate', reason: '別工事', fingerprint: 'fp-1F' }]));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(ANSWER_SAVED));
        expect(useProjectStore.getState().readinessRevision).toBe(1);
        expect(await screen.findByText('答えたもの')).toBeTruthy();
    });

    it('疑いの中身が変わっていたら読み直す', async () => {
        mocks.get.mockResolvedValue(result([suspicion('1F')]));
        mocks.answer.mockRejectedValue({ response: { status: 409, data: { error: { code: 'WATCH_CHANGED', message: '変わりました' } } } });
        openFor();
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        fireEvent.click(within(card).getByRole('button', { name: /別途/ }));
        await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(2));
        expect(await screen.findByRole('alert')).toBeTruthy();
        expect(within(card).getByRole('button', { name: /別途/ }).hasAttribute('disabled')).toBe(false);
    });

    it('承認済みの案件は押せない', async () => {
        mocks.get.mockResolvedValue(result([suspicion('1F')]));
        openFor({ status: 'approved' });
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        expect(within(card).getByRole('button', { name: /別途/ }).hasAttribute('disabled')).toBe(true);
        expect(screen.getByRole('note').textContent).toContain('承認');
    });
});
