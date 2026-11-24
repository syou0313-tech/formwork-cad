/**
 * 見落としの疑いの画面（2026-11-12・計画の追記 9）
 *
 * 固定する仕様:
 *   - 答えが要る疑い（不足の見込みの大きい順）→ 推奨で進めたもの・知らせ → 答えたもの、の順に出す。右に確かめた項目
 *   - 選択肢を押すと、疑いの鍵・答え・理由・画面が見ていた指紋を送る。保存できたら積算準備を取り直す
 *   - 疑いの中身が変わっていた（409 WATCH_CHANGED）時は読み直す。承認済みは押せない
 *   - 直し方を持つ疑い（2026-11-13・梁の天端）は「直す」で部材をサーバーが直す（鍵と指紋を送る）。根拠の内訳を出し、
 *     直した記録を右に出して取り消せる。直した・取り消した後は、変わった階の部材と案件の状態を読み直す
 * ストアは実物を使い、API だけをモックする。
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    get: vi.fn(),
    answer: vi.fn(),
    readWords: vi.fn(),
    taskStatus: vi.fn(),
    toastSuccess: vi.fn(),
    fix: vi.fn(),
    undoFix: vi.fn(),
    listMembers: vi.fn(),
    getProject: vi.fn(),
    toastInfo: vi.fn(),
    getFaceClasses: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: { success: mocks.toastSuccess, error: vi.fn(), warning: vi.fn(), info: mocks.toastInfo },
}));
vi.mock('@/services/api', () => ({
    watchApi: { get: mocks.get, answer: mocks.answer, readWords: mocks.readWords, fix: mocks.fix, undoFix: mocks.undoFix },
    spatialCalcApi: { getTaskStatus: mocks.taskStatus },
    projectsApi: { get: mocks.getProject }, readinessApi: {}, calculationApi: {}, membersApi: { list: mocks.listMembers },
    faceClassesApi: { get: mocks.getFaceClasses },
}));

import { useProjectStore } from '@/store/useProjectStore';
import {
    ANSWER_REMOVED_STALE, ANSWER_SAVED, ANSWER_SAVED_STALE, CREATED, FIXED, NOTHING_FIXED, UNDONE, WORDS_READ,
    WORDS_STILL_READING, WatchDialog, localTime, unitOf,
} from './WatchDialog';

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
        mocks.readWords.mockReset();
        mocks.taskStatus.mockReset();
        mocks.toastSuccess.mockReset();
        mocks.fix.mockReset();
        mocks.undoFix.mockReset();
        mocks.listMembers.mockReset();
        mocks.getProject.mockReset();
        mocks.toastInfo.mockReset();
    });
    afterEach(() => {
        act(() => { useProjectStore.setState({ watchOpen: false } as never); });
    });

    it('壁の答えの疑いから、壁の質問の画面へ移れる（C4）', async () => {
        mocks.get.mockResolvedValue(result([suspicion('wall', { kind: 'wall_answer_asks', title: '2Fの壁の答えから作れなかった区間' })]));
        openFor();
        render(<WatchDialog />);
        fireEvent.click(await screen.findByTestId('watch-open-wall-questions'));
        expect(useProjectStore.getState().watchOpen).toBe(false);
        expect(useProjectStore.getState().wallQuestionsOpen).toBe(true);
        act(() => { useProjectStore.setState({ wallQuestionsOpen: false } as never); });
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

    it('未読の図面があれば「図面の文字を読む」を出し、読み終えたら読み直す', async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            const unread = { ...result([]), words: { drawings: 2, read: 1, unread: 1, failed: 0, unreadable_pages: 3 } };
            const done = { ...result([]), words: { drawings: 2, read: 2, unread: 0, failed: 0, unreadable_pages: 3 } };
            mocks.get.mockResolvedValueOnce(unread).mockResolvedValueOnce(done);
            mocks.readWords.mockResolvedValue({ task_id: 't1', started: true, message: '' });
            mocks.taskStatus.mockResolvedValueOnce({ status: 'RUNNING' }).mockResolvedValueOnce({ status: 'COMPLETED' });
            openFor();
            render(<WatchDialog />);
            const words = await screen.findByTestId('watch-words');
            expect(words.textContent).toContain('未読 1 件');
            fireEvent.click(within(words).getByRole('button', { name: /図面の文字を読む/ }));
            await act(async () => { await vi.advanceTimersByTimeAsync(4100); });
            await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(WORDS_READ));
            expect(mocks.readWords).toHaveBeenCalledWith('p1');
            expect(mocks.taskStatus).toHaveBeenCalledWith('t1');
            expect(mocks.get).toHaveBeenCalledTimes(2);
            expect(within(screen.getByTestId('watch-words')).queryByRole('button')).toBeNull();
            expect(useProjectStore.getState().readinessRevision).toBe(1);
        } finally {
            vi.useRealTimers();
        }
    });

    it('壁の帯の材料が古い図面があれば、全部読んだ後でも読み直しのボタンを出す（2026-11-18）', async () => {
        const stale = { ...result([]), words: { drawings: 2, read: 2, unread: 0, failed: 0, wall_stale: 1, unreadable_pages: 0 } };
        mocks.get.mockResolvedValue(stale);
        openFor();
        render(<WatchDialog />);
        const words = await screen.findByTestId('watch-words');
        expect(words.textContent).toContain('壁の帯の読み直しが要る図面 1 件');
        expect(within(words).getByRole('button', { name: /図面の文字を読む/ })).toBeTruthy();
    });

    it('待つ時間を過ぎても読み終わらなければ、読み終えたとは言わない', async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        try {
            const unread = { ...result([]), words: { drawings: 1, read: 0, unread: 1, failed: 0, unreadable_pages: 0 } };
            mocks.get.mockResolvedValue(unread);
            mocks.readWords.mockResolvedValue({ task_id: 't2', started: true, message: '' });
            mocks.taskStatus.mockResolvedValue({ status: 'RUNNING' });
            openFor();
            render(<WatchDialog />);
            const words = await screen.findByTestId('watch-words');
            fireEvent.click(within(words).getByRole('button', { name: /図面の文字を読む/ }));
            await act(async () => { await vi.advanceTimersByTimeAsync(601_000); });
            expect((await screen.findByRole('alert')).textContent).toContain(WORDS_STILL_READING);
            expect(mocks.toastSuccess).not.toHaveBeenCalled();
            expect(useProjectStore.getState().readinessRevision).toBe(0);
        } finally {
            vi.useRealTimers();
        }
    });

    it('直し方を持つ疑いは「直す」で直し、直した記録から取り消せる', async () => {
        const details = ['【】付き（注記「】付き符号の梁天端は、SGL-500」）: 天端 SGL-250 → SGL-500: FG4B 2 本'];
        const fixRow = suspicion('beam_tops:fix:d1:37', {
            kind: 'beam_tops', title: '注記と違う梁の天端 2 本（構造図.pdf の 37 頁）', low_m2: null, high_m2: null,
            options: [{ value: 'fix', label: '直す（注記の天端にする）', resolves: false },
                      { value: 'as_is', label: 'このまま（今の天端で数える）', resolves: true }],
            recommended: 'fix', fix: { count: 2 }, fingerprint: 'fp-fix', details,
        });
        const record = { id: 'x1', key: fixRow.key, title: fixRow.title, details, at: '2026-11-13T09:00:00',
                         count: 2, undone_at: null };
        mocks.get.mockResolvedValue(result([fixRow]));
        mocks.fix.mockResolvedValue({ ...result([]), fixes: [record], fixed: { id: 'x1', count: 2, floor_ids: ['f1'] } });
        mocks.undoFix.mockResolvedValue({ ...result([fixRow]), fixes: [{ ...record, undone_at: '2026-11-13T09:05:00' }],
                                          undone: { id: 'x1', count: 2, floor_ids: ['f1'] } });
        mocks.listMembers.mockResolvedValue({ data: { members: [] } });
        mocks.getProject.mockResolvedValue({ data: { settings: {}, calculation_stale_at: '2026-11-13T09:00:00' } });
        openFor();
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        expect(within(card).getByTestId('watch-details').textContent).toContain('FG4B 2 本');
        fireEvent.click(within(card).getByTestId('watch-fix-button'));
        await waitFor(() => expect(mocks.fix).toHaveBeenCalledWith('p1', 'beam_tops:fix:d1:37', 'fp-fix'));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(FIXED(2)));
        expect(mocks.answer).not.toHaveBeenCalled();
        expect(mocks.listMembers).toHaveBeenCalledWith('f1');
        expect(useProjectStore.getState().currentProject?.calculation_stale_at).toBe('2026-11-13T09:00:00');
        expect(useProjectStore.getState().readinessRevision).toBe(1);
        const fixes = await screen.findByTestId('watch-fixes');
        fireEvent.click(within(fixes).getByRole('button', { name: /取り消す/ }));
        await waitFor(() => expect(mocks.undoFix).toHaveBeenCalledWith('p1', 'x1'));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(UNDONE(2)));
        expect(await within(screen.getByTestId('watch-fixes')).findByText('取り消し済み')).toBeTruthy();
    });

    it('直す前に部材が変わっていたら（409）読み直し、直したとは言わない', async () => {
        const fixRow = suspicion('beam_tops:fix:d1:37', {
            kind: 'beam_tops', options: [{ value: 'fix', label: '直す（注記の天端にする）', resolves: false }],
            recommended: 'fix', fix: { count: 1 }, details: [],
        });
        mocks.get.mockResolvedValue(result([fixRow]));
        mocks.fix.mockRejectedValue({ response: { status: 409, data: { error: { code: 'WATCH_CHANGED', message: '変わりました' } } } });
        openFor();
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        fireEvent.click(within(card).getByTestId('watch-fix-button'));
        await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(2));
        expect(await screen.findByRole('alert')).toBeTruthy();
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.listMembers).not.toHaveBeenCalled();
    });

    it('サーバーが何も変えなかった時は、直したとは言わない', async () => {
        const fixRow = suspicion('beam_tops:fix:d1:37', {
            kind: 'beam_tops', options: [{ value: 'fix', label: '直す（注記の天端にする）', resolves: false }],
            recommended: 'fix', fix: { count: 1 }, details: [],
        });
        mocks.get.mockResolvedValue(result([fixRow]));
        mocks.fix.mockResolvedValue({ ...result([]), fixes: [], fixed: { id: null, count: 0, floor_ids: [] } });
        openFor();
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        fireEvent.click(within(card).getByTestId('watch-fix-button'));
        await waitFor(() => expect(mocks.toastInfo).toHaveBeenCalledWith(NOTHING_FIXED));
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.listMembers).not.toHaveBeenCalled();
        expect(useProjectStore.getState().readinessRevision).toBe(0);
    });

    it('床板の天端の質問: 推奨を付けず、「その他の値」は mm で入れて直す（2026-11-13・反省の台帳 12）', async () => {
        const slabRow = suspicion('slab_tops:fix:f2:s10', {
            kind: 'slab_tops', title: '梁と床板が上下に離れた区画（2F・床板 1 枚）', low_m2: null, high_m2: null,
            options: [{ value: 'fix', label: '梁の天端に合わせて下げる（2FL-500 1 枚）', resolves: false },
                      { value: 'fix_value', label: 'その他の値（天端を入れて直す）', resolves: false },
                      { value: 'as_is', label: 'このまま（床板は下がらない）', resolves: true }],
            recommended: null, fix: { count: 1, value: true }, fingerprint: 'fp-slab', details: ['区画の境の床板 3 枚'],
        });
        const record = { id: 'y1', key: slabRow.key, title: slabRow.title, details: [], at: '2026-11-13T09:00:00',
                         count: 1, undone_at: null };
        mocks.get.mockResolvedValue(result([slabRow]));
        mocks.fix.mockResolvedValue({ ...result([]), fixes: [record], fixed: { id: 'y1', count: 1, floor_ids: ['f2'] } });
        mocks.listMembers.mockResolvedValue({ data: { members: [] } });
        mocks.getProject.mockResolvedValue({ data: { settings: {}, calculation_stale_at: '2026-11-13T09:00:00' } });
        openFor();
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        expect(within(card).queryByText('推奨')).toBeNull();
        const button = within(card).getByTestId('watch-fix-value-button') as HTMLButtonElement;
        expect(button.disabled).toBe(true);                      // 値を入れるまで押せない
        fireEvent.change(within(card).getByTestId('watch-fix-value-input'), { target: { value: '20000' } });
        expect(button.disabled).toBe(true);                      // 範囲の外（±10m）は押せない
        fireEvent.change(within(card).getByTestId('watch-fix-value-input'), { target: { value: '-450' } });
        expect(button.disabled).toBe(false);
        fireEvent.click(button);
        await waitFor(() => expect(mocks.fix).toHaveBeenCalledWith('p1', 'slab_tops:fix:f2:s10', 'fp-slab', -0.45));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(FIXED(1, '枚')));
        expect(mocks.answer).not.toHaveBeenCalled();
        expect(within(await screen.findByTestId('watch-fixes')).getByRole('button', { name: '取り消す（1 枚を元に戻す）' }))
            .toBeTruthy();
    });

    it('床の候補（2026-11-13・1 階の床の段）: 作る区画を選び、外した区画の鍵を送る。作った記録は「消す」で取り消す', async () => {
        const items = [1, 2, 3].map(n => ({ key: `0.000:${n}`, part: 'slab', name: 'S15', area: 36, top_m: -0.01, thickness: 0.15 }));
        const fillRow = suspicion('floor_fill:0.000', {
            kind: 'floor_fill', title: '1Fの床板の候補（3 区画・108㎡）', low_m2: null, high_m2: null,
            options: [{ value: 'fix', label: '床板を足す（選んだ区画・最大 3 区画）', resolves: false },
                      { value: 'review', label: '読取確認で 1 区画ずつ足す・確かめる', resolves: false }],
            recommended: 'fix', fix: { count: 3, create: items, choose: true, thickness_required: false },
            fingerprint: 'fp-fill', details: ['区画 3（108.0㎡・区画の芯から芯）'],
        });
        const record = { id: 'z1', key: fillRow.key, title: fillRow.title, details: [], at: '2026-11-13T09:00:00',
                         count: 2, created: 2, undone_at: null };
        mocks.get.mockResolvedValue(result([fillRow]));
        mocks.fix.mockResolvedValue({ ...result([]), fixes: [record], fixed: { id: 'z1', count: 2, floor_ids: ['f1'] } });
        mocks.listMembers.mockResolvedValue({ data: { members: [] } });
        mocks.getProject.mockResolvedValue({ data: { settings: {}, calculation_stale_at: '2026-11-13T09:00:00' } });
        openFor();
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        const boxes = within(card).getAllByTestId('watch-create-item') as HTMLInputElement[];
        expect(boxes).toHaveLength(3);
        expect(boxes.every(box => box.checked)).toBe(true);
        fireEvent.click(boxes[1]);                                // 2 つ目の区画を外す
        expect(within(card).getByText(/作る区画を選ぶ（2 \/ 3 区画/)).toBeTruthy();
        fireEvent.click(within(card).getByTestId('watch-fix-button'));
        await waitFor(() => expect(mocks.fix).toHaveBeenCalledWith('p1', 'floor_fill:0.000', 'fp-fill', undefined,
                                                                 { skip: ['0.000:2'] }));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(CREATED(2, '枚')));
        expect(within(await screen.findByTestId('watch-fixes')).getByRole('button', { name: '取り消す（作った 2 枚を消す）' }))
            .toBeTruthy();
    });

    it('床の候補: 読み直して区画の鍵が変わったら、前に外した鍵は数えず送らない（レビューの指摘 2026-11-13）', async () => {
        const make = (keys: string[], fingerprint: string) => suspicion('floor_fill:0.000', {
            kind: 'floor_fill', title: `1Fの床板の候補（${keys.length} 区画）`, low_m2: null, high_m2: null,
            options: [{ value: 'fix', label: '床板を足す', resolves: false }], recommended: 'fix', fingerprint,
            fix: { count: keys.length, choose: true, thickness_required: false,
                   create: keys.map(key => ({ key, part: 'slab', name: 'S15', area: 36, top_m: 0, thickness: 0.15 })) },
        });
        mocks.get.mockResolvedValueOnce(result([make(['a', 'b', 'c'], 'fp-1')]))
            .mockResolvedValue(result([make(['a:0', 'a:1'], 'fp-2')]));
        mocks.fix.mockRejectedValueOnce({ response: { status: 409, data: { error: { code: 'WATCH_CHANGED', message: '変わりました' } } } })
            .mockResolvedValue({ ...result([]), fixes: [], fixed: { id: 'z3', count: 2, floor_ids: ['f1'] } });
        mocks.listMembers.mockResolvedValue({ data: { members: [] } });
        mocks.getProject.mockResolvedValue({ data: { settings: {}, calculation_stale_at: null } });
        openFor();
        render(<WatchDialog />);
        let card = (await screen.findAllByTestId('watch-suspicion'))[0];
        fireEvent.click((within(card).getAllByTestId('watch-create-item') as HTMLInputElement[])[1]);   // b を外す
        fireEvent.click(within(card).getByTestId('watch-fix-button'));
        await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(2));                // 409 で読み直す
        card = (await screen.findAllByTestId('watch-suspicion'))[0];
        await waitFor(() => expect(within(card).getByText(/作る区画を選ぶ（2 \/ 2 区画/)).toBeTruthy());
        fireEvent.click(within(card).getByTestId('watch-fix-button'));
        await waitFor(() => expect(mocks.fix).toHaveBeenLastCalledWith('p1', 'floor_fill:0.000', 'fp-2', undefined, {}));
    });

    it('床の候補: 厚さが読めない時は、厚さを入れるまで作れない（mm で入れて m で送る）', async () => {
        const fillRow = suspicion('floor_fill:0.000', {
            kind: 'floor_fill', title: '1Fの床板の候補（1 区画・36㎡）', low_m2: null, high_m2: null,
            options: [{ value: 'fix', label: '床板を足す（選んだ区画・最大 1 区画）', resolves: false }],
            recommended: null, fingerprint: 'fp-fill2',
            fix: { count: 1, create: [{ key: 'k1', part: 'slab', name: '床板', area: 36, top_m: 0, thickness: null }],
                   choose: true, thickness_required: true },
        });
        mocks.get.mockResolvedValue(result([fillRow]));
        mocks.fix.mockResolvedValue({ ...result([]), fixes: [], fixed: { id: 'z2', count: 1, floor_ids: ['f1'] } });
        mocks.listMembers.mockResolvedValue({ data: { members: [] } });
        mocks.getProject.mockResolvedValue({ data: { settings: {}, calculation_stale_at: null } });
        openFor();
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        const button = within(card).getByTestId('watch-fix-button') as HTMLButtonElement;
        expect(button.disabled).toBe(true);
        const input = within(within(card).getByTestId('watch-create-thickness')).getByRole('spinbutton');
        fireEvent.change(input, { target: { value: '5' } });
        expect(button.disabled).toBe(true);                       // 30mm 未満は作れない
        fireEvent.change(input, { target: { value: '150' } });
        expect(button.disabled).toBe(false);
        fireEvent.click(button);
        await waitFor(() => expect(mocks.fix).toHaveBeenCalledWith('p1', 'floor_fill:0.000', 'fp-fill2', undefined,
                                                                 { thicknessM: 0.15 }));
    });

    it('設備基礎の質問（C5）: 注記の寸法を最初の行に入れ、階と個数を入れるまで作れない。mm で入れて m で送る', async () => {
        const row = suspicion('expected_equipment', {
            kind: 'expected_equipment', title: '設備基礎がありません', low_m2: null, high_m2: null,
            options: [{ value: 'add', label: '設備基礎を足す', resolves: false },
                      { value: 'none', label: '無い', resolves: true },
                      { value: 'separate', label: '別途（この見積に含めない）', resolves: true }],
            recommended: 'add', fingerprint: 'fp-eq',
            fix: { count: 0, equipment: true, specs: [
                { width_mm: 600, depth_mm: 600, height_mm: 600, notes: 24 },
                { width_mm: null, depth_mm: null, height_mm: 200, notes: 6 }] },
        });
        mocks.get.mockResolvedValue(result([row]));
        mocks.fix.mockResolvedValue({ ...result([]), fixes: [], fixed: { id: 'e1', count: 5, floor_ids: ['f1', 'f9'] } });
        mocks.listMembers.mockResolvedValue({ data: { members: [] } });
        mocks.getProject.mockResolvedValue({ data: { settings: {}, calculation_stale_at: null } });
        useProjectStore.setState({
            currentProject: { id: 'p1', name: '案件1', settings: {}, calculation_stale_at: null, calculation_stale_reason: null,
                              floors: [{ id: 'f1', project_id: 'p1', name: '1F', elevation: 0 },
                                       { id: 'f9', project_id: 'p1', name: 'RF', elevation: 16 }] },
            watchOpen: true, readinessRevision: 0,
        } as never);
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        const form = within(card).getByTestId('watch-equipment');
        const create = within(form).getByTestId('watch-equipment-create') as HTMLButtonElement;
        // 最初の行は注記の多い寸法（600×600×H600）。階と個数は空（人が図面で数える）
        expect((within(form).getByLabelText('1 行目の幅（mm）') as HTMLInputElement).value).toBe('600');
        expect((within(form).getByLabelText('1 行目の高さ（mm）') as HTMLInputElement).value).toBe('600');
        expect(create.disabled).toBe(true);
        fireEvent.change(within(form).getByLabelText('1 行目の階'), { target: { value: 'f9' } });
        fireEvent.change(within(form).getByLabelText('1 行目の個数'), { target: { value: '4' } });
        expect(create.disabled).toBe(false);
        // 高さだけの注記を押すと、幅と奥行の空いた行が増え、入れるまで作れない
        fireEvent.click(within(form).getAllByTestId('watch-equipment-spec')[1]);
        expect(within(form).getAllByTestId('watch-equipment-row')).toHaveLength(2);
        expect((within(form).getByLabelText('2 行目の高さ（mm）') as HTMLInputElement).value).toBe('200');
        expect(create.disabled).toBe(true);
        fireEvent.change(within(form).getByLabelText('2 行目の階'), { target: { value: 'f1' } });
        fireEvent.change(within(form).getByLabelText('2 行目の幅（mm）'), { target: { value: '1200' } });
        fireEvent.change(within(form).getByLabelText('2 行目の奥行（mm）'), { target: { value: '50' } });
        fireEvent.change(within(form).getByLabelText('2 行目の個数'), { target: { value: '1' } });
        expect(create.disabled).toBe(true);                        // 奥行 100mm 未満は作れない
        fireEvent.change(within(form).getByLabelText('2 行目の奥行（mm）'), { target: { value: '800' } });
        fireEvent.change(within(form).getByLabelText('2 行目の個数'), { target: { value: '1.5' } });
        expect(create.disabled).toBe(true);                        // 個数は整数
        fireEvent.change(within(form).getByLabelText('2 行目の個数'), { target: { value: '1' } });
        expect(create.textContent).toContain('合計 5 個');
        fireEvent.click(create);
        await waitFor(() => expect(mocks.fix).toHaveBeenCalledWith('p1', 'expected_equipment', 'fp-eq', undefined, {
            equipment: [
                { floor_id: 'f9', width_m: 0.6, depth_m: 0.6, height_m: 0.6, count: 4 },
                { floor_id: 'f1', width_m: 1.2, depth_m: 0.8, height_m: 0.2, count: 1 },
            ],
        }));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(CREATED(5, '個')));
    });

    it('設備基礎の質問: 合計が 300 個を超えると作れない', async () => {
        const row = suspicion('expected_equipment', {
            kind: 'expected_equipment', title: '設備基礎がありません', low_m2: null, high_m2: null,
            options: [{ value: 'add', label: '設備基礎を足す', resolves: false }], recommended: 'add', fingerprint: 'fp-eq2',
            fix: { count: 0, equipment: true, specs: [] },
        });
        mocks.get.mockResolvedValue(result([row]));
        useProjectStore.setState({
            currentProject: { id: 'p1', name: '案件1', settings: {}, calculation_stale_at: null, calculation_stale_reason: null,
                              floors: [{ id: 'f1', project_id: 'p1', name: '1F', elevation: 0 }] },
            watchOpen: true, readinessRevision: 0,
        } as never);
        render(<WatchDialog />);
        const form = await screen.findByTestId('watch-equipment');
        expect(within(form).queryByTestId('watch-equipment-specs')).toBeNull();   // 注記が読めない時は推奨の寸法を出さない
        fireEvent.change(within(form).getByLabelText('1 行目の階'), { target: { value: 'f1' } });
        for (const [label, value] of [['幅', '600'], ['奥行', '600'], ['高さ', '600']]) {
            fireEvent.change(within(form).getByLabelText(`1 行目の${label}（mm）`), { target: { value } });
        }
        fireEvent.change(within(form).getByLabelText('1 行目の個数'), { target: { value: '301' } });
        expect((within(form).getByTestId('watch-equipment-create') as HTMLButtonElement).disabled).toBe(true);
        expect(form.textContent).toContain('300 個まで');
        fireEvent.change(within(form).getByLabelText('1 行目の個数'), { target: { value: '300' } });
        expect((within(form).getByTestId('watch-equipment-create') as HTMLButtonElement).disabled).toBe(false);
    });

    it('伏図の頁の断面の図の質問（決定 16）: 頁の階を初めに選び、長さ・高さ・厚さを入れるまで作れない。区分は案件の一覧から', async () => {
        const row = suspicion('plan_sections:d1:1', {
            kind: 'plan_sections', title: '伏図の頁に断面の図（A-A）があるのに、壁が 1 枚もありません（1F）',
            low_m2: null, high_m2: null,
            options: [{ value: 'add', label: '描かれている（下の欄に長さと高さを入れて壁を作る）', resolves: false },
                      { value: 'none', label: 'どの図面にも無い', resolves: true }],
            recommended: null, fingerprint: 'fp-walls', fix: { count: 0, walls: true, floors: ['f1'] },
        });
        mocks.get.mockResolvedValue(result([row]));
        mocks.getFaceClasses.mockResolvedValue({ classes: [{ code: 'NORMAL', name: '普通型枠' },
                                                           { code: 'DECORATIVE', name: '化粧打放型枠' }] });
        mocks.fix.mockResolvedValue({ ...result([]), fixes: [], fixed: { id: 'w1', count: 2, floor_ids: ['f1'] } });
        mocks.listMembers.mockResolvedValue({ data: { members: [] } });
        mocks.getProject.mockResolvedValue({ data: { settings: {}, calculation_stale_at: null } });
        useProjectStore.setState({
            currentProject: { id: 'p1', name: '案件1', settings: {}, calculation_stale_at: null, calculation_stale_reason: null,
                              floors: [{ id: 'f0', project_id: 'p1', name: '基礎', elevation: -1 },
                                       { id: 'f1', project_id: 'p1', name: '1F', elevation: 0 }] },
            watchOpen: true, readinessRevision: 0,
        } as never);
        render(<WatchDialog />);
        const form = await screen.findByTestId('watch-walls');
        expect(form.textContent).toContain('断面の図か、別の図面（矩計図・意匠図）で数えた腰壁・立上りを入れて作る');
        const create = within(form).getByTestId('watch-walls-create') as HTMLButtonElement;
        expect((within(form).getByLabelText('1 行目の階') as HTMLSelectElement).value).toBe('f1');
        expect((within(form).getByLabelText('1 行目の名前') as HTMLInputElement).value).toBe('腰壁');
        expect(create.disabled).toBe(true);
        fireEvent.change(within(form).getByLabelText('1 行目の長さ（m）'), { target: { value: '66.75' } });
        fireEvent.change(within(form).getByLabelText('1 行目の高さ（mm）'), { target: { value: '1000' } });
        expect(create.disabled).toBe(true);                         // 厚さが無い（推定で埋めない）
        fireEvent.change(within(form).getByLabelText('1 行目の厚さ（mm）'), { target: { value: '150' } });
        expect(create.disabled).toBe(false);
        await waitFor(() => expect(within(form).getAllByRole('option', { name: '化粧打放型枠' })).toHaveLength(1));
        fireEvent.change(within(form).getByLabelText('1 行目の側面の区分'), { target: { value: 'DECORATIVE' } });
        fireEvent.click(within(form).getByRole('button', { name: '行を足す' }));
        expect((within(form).getByLabelText('2 行目の名前') as HTMLInputElement).value).toBe('立上り');
        fireEvent.change(within(form).getByLabelText('2 行目の長さ（m）'), { target: { value: '9.6' } });
        fireEvent.change(within(form).getByLabelText('2 行目の高さ（mm）'), { target: { value: '7000' } });
        fireEvent.change(within(form).getByLabelText('2 行目の厚さ（mm）'), { target: { value: '150' } });
        expect(create.disabled).toBe(true);                         // 高さ 6,000mm を超える
        fireEvent.change(within(form).getByLabelText('2 行目の高さ（mm）'), { target: { value: '1000' } });
        expect(create.textContent).toContain('2 枚・型枠 152.7㎡');   // 66.75×1.0×2 ＋ 9.6×1.0×2
        fireEvent.click(create);
        await waitFor(() => expect(mocks.fix).toHaveBeenCalledWith('p1', 'plan_sections:d1:1', 'fp-walls', undefined, {
            walls: [
                { floor_id: 'f1', length_m: 66.75, height_m: 1, thickness_m: 0.15, name: '腰壁', side_class: 'DECORATIVE' },
                { floor_id: 'f1', length_m: 9.6, height_m: 1, thickness_m: 0.15, name: '立上り' },
            ],
        }));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(CREATED(2, '枚')));
    });

    it('数え方: 床板の質問（梁と床板の上下・床板の天端の凡例）は「枚」・梁は「本」', () => {
        expect(unitOf('slab_tops:region:f2:b1')).toBe('枚');
        expect(unitOf('slab_legend:fix:d1:39:2FL-10')).toBe('枚');
        expect(unitOf('floor_fill:0.000')).toBe('枚');
        expect(unitOf('floor_fill:relation:0.000')).toBe('本');
        expect(unitOf('beam_tops:fix:d1:37')).toBe('本');
        expect(unitOf(null)).toBe('本');
        expect(unitOf('expected_equipment')).toBe('個');
    });

    it('見込みが 0 の問いは「約 0〜0㎡」でなく文で出し、根拠の文は行を分ける（2026-11-14 壁打ち）', async () => {
        const mixed = suspicion('lowest_column:mixed_tops:1F', {
            kind: 'lowest_columns', title: '柱のまわりの基礎梁の天端が 2 通り以上の柱 1 本（1F）', low_m2: 0, high_m2: 0,
            amount_note: 'どの天端を選んでも型枠の合計は変わりません（階の床からにすると柱 −8.6㎡）',
            evidence: '1 行目です。\n2 行目です。\n3 行目（基準 第4編第1章第2節(2)）', state: 'auto', chosen: 'highest',
            resolved: true, changes_quantities: true,
            options: [{ value: 'highest', label: '一番高い天端まで（既定・基準の文に一番近い）', resolves: true },
                      { value: 'floor', label: '延ばさない・階の床から（柱 −8.6㎡）', resolves: true }],
            recommended: 'highest',
        });
        const unknown = suspicion('lowest_column:no_foundation:1F', { kind: 'lowest_columns', low_m2: null, high_m2: null });
        mocks.get.mockResolvedValue({
            ...result([mixed, unknown]),
            totals: { count: 2, unresolved: 1, unknown: 1, flagged_low_m2: 0, flagged_high_m2: 0,
                      unresolved_low_m2: 0, unresolved_high_m2: 0, unresolved_unknown: 1 },
        });
        openFor();
        render(<WatchDialog />);
        const list = await screen.findByTestId('watch-suspicions');
        const card = within(list).getAllByTestId('watch-suspicion').find(c => c.getAttribute('data-key') === mixed.key)!;
        expect(within(card).getByText('どの天端を選んでも型枠の合計は変わりません（階の床からにすると柱 −8.6㎡）')).toBeTruthy();
        const evidence = within(card).getByTestId('watch-evidence');
        expect(evidence.textContent).toBe('1 行目です。\n2 行目です。\n3 行目（基準 第4編第1章第2節(2)）');
        expect(evidence.className).toContain('whitespace-pre-line');
        expect(screen.getByTestId('watch-flagged').textContent)
            .toBe('ソフトが自分で見つけた疑い 2 件: 量の分かる不足はありません（量の分からない疑い 1 件）');
        expect(screen.getByTestId('watch-unresolved').textContent)
            .toContain('片付いていない分: 1 件（量の分かる不足は無し・量の分からない疑い 1 件）');
        expect(screen.getByTestId('watch-dialog').textContent).not.toContain('0〜0');
    });

    it('答えると数量が変わる問い（最下階の柱）は、保存した・外した時に「要再計算」と知らせる（面積は変わりませんと言わない）', async () => {
        const row = suspicion('lowest_column:no_foundation:1F', {
            kind: 'lowest_columns', low_m2: null, high_m2: null, changes_quantities: true,
            options: [{ value: 'keep', label: '基礎は無い（今のまま・基礎梁の下端まで数える）', resolves: true },
                      { value: 'no_foundation_column', label: '基礎柱は数えない（柱 −7.0㎡・−1.75m³）', resolves: true }],
            recommended: 'keep',
        });
        mocks.get.mockResolvedValue(result([row]));
        mocks.answer.mockResolvedValueOnce(result([{ ...row, state: 'answered', chosen: 'no_foundation_column', resolved: true }]))
            .mockResolvedValueOnce(result([row]));
        openFor();
        render(<WatchDialog />);
        const card = (await screen.findAllByTestId('watch-suspicion'))[0];
        fireEvent.click(within(card).getByRole('button', { name: /基礎柱は数えない/ }));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(ANSWER_SAVED_STALE));
        fireEvent.click(await screen.findByRole('button', { name: '答えを外す' }));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(ANSWER_REMOVED_STALE));
        expect(mocks.toastSuccess).not.toHaveBeenCalledWith(ANSWER_SAVED);
    });

    it('直した記録の時刻は日本の時刻で出す（サーバーは世界標準時で残す）', () => {
        expect(localTime('2026-11-13T04:00:30+00:00')).toBe('2026/11/13 13:00');
        expect(localTime(null)).toBe('');
    });
});
