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
import { StrictMode } from 'react';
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

import { useAuthStore } from '@/store/useAuthStore';
import { useProjectStore } from '@/store/useProjectStore';
import { wallMillimetres } from './WallAnswerForm';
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
        watchOpen: true, watchTargetKey: null, watchReview: null,
        readinessRevision: 0,
    } as never);
}

describe('見落としの疑いの画面', () => {
    beforeEach(() => {
        useAuthStore.setState({ user: { role: 'member' } as never, isLoading: false });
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

    it('未解決で面積が分からない疑いを絞り、答えた後も作業が残るものを含める。0㎡は不明に入れない', async () => {
        const unknown = { low_m2: null, high_m2: null };
        mocks.get.mockResolvedValue(result([
            suspicion('未回答', unknown),
            suspicion('答え直し', { ...unknown, state: 'stale' }),
            suspicion('計算済み', { low_m2: 0, high_m2: 0 }),
            suspicion('推奨', { state: 'auto', chosen: 'separate', resolved: true }),
            suspicion('未反映', { ...unknown, state: 'answered', chosen: 'add' }),
            suspicion('別途', { ...unknown, state: 'answered', chosen: 'separate', resolved: true }),
        ]));
        openFor();
        render(<WatchDialog />);
        const list = within(await screen.findByTestId('watch-suspicions'));
        const visible = () => list.getAllByRole('article').map(item => item.dataset.key);
        const complete = list.getByRole('button', { name: 'すべて 6件' });
        const unresolved = list.getByRole('button', { name: '未解決 4件' });
        const unmeasured = list.getByRole('button', { name: '未解決・面積不明 3件' });
        expect(complete.getAttribute('aria-pressed')).toBe('true');
        fireEvent.click(unresolved);
        expect(visible()).toEqual(['未回答', '答え直し', '計算済み', '未反映']);
        fireEvent.click(unmeasured);
        expect(visible()).toEqual(['未回答', '答え直し', '未反映']);
        expect(list.getByText('回答済み・未解決')).toBeTruthy();
        expect(list.getByText(/3件を非表示/)).toBeTruthy();
        expect(list.getByText(/面積不明の疑いは見込みの合計に含みません/)).toBeTruthy();
        expect(screen.getByText('案件全体の集計')).toBeTruthy();
        fireEvent.click(complete);
        expect(visible()).toHaveLength(6);
        expect(mocks.answer).not.toHaveBeenCalled();
        expect(mocks.fix).not.toHaveBeenCalled();
    });

    it('絞り込み中の回答は押した1件だけを送り、0件になっても全体の未解決を隠さない', async () => {
        const a = suspicion('上限不明', { low_m2: 0, high_m2: null });
        const b = suspicion('見込あり');
        mocks.get.mockResolvedValue(result([a, b]));
        mocks.answer.mockResolvedValue(result([b, { ...a, state: 'answered', chosen: 'separate', resolved: true }]));
        openFor();
        render(<WatchDialog />);
        const list = within(await screen.findByTestId('watch-suspicions'));
        const draft = within(list.getAllByRole('article')[1]).getByRole('textbox') as HTMLInputElement;
        fireEvent.change(draft, { target: { value: '確認中の控え' } });
        fireEvent.click(list.getByRole('button', { name: '未解決・面積不明 1件' }));
        expect(draft.disabled).toBe(true);
        fireEvent.click(list.getByRole('button', { name: /別途/ }));
        expect(await list.findByText(/絞り込みに該当する疑いはありません/)).toBeTruthy();
        expect(screen.queryByText('見落としの疑いはありません。')).toBeNull();
        expect(list.getByRole('button', { name: '未解決 1件' })).toBeTruthy();
        expect(mocks.answer).toHaveBeenCalledTimes(1);
        expect(mocks.answer).toHaveBeenCalledWith('p1', [
            { key: a.key, answer: 'separate', reason: '', fingerprint: a.fingerprint },
        ]);
        fireEvent.click(list.getByRole('button', { name: 'すべて 2件' }));
        expect(list.getByDisplayValue('確認中の控え')).toBeTruthy();
    });

    it('原図を開くと案件・図面・頁・版を固定し、別の図へ移ると前の図と拡大状態を残さない', async () => {
        const digest = 'a'.repeat(64);
        const location = { drawing: '断面図.pdf', drawing_id: 'd1', page: 3, source_sha256: digest };
        mocks.get.mockResolvedValue(result([
            suspicion('A', { kind: 'section_reconciliation', location, low_m2: null, high_m2: null }),
            suspicion('B', { location: { ...location, drawing_id: 'd2', source_sha256: undefined } }),
        ]));
        openFor({ status: 'approved' });
        render(<WatchDialog />);
        const list = within(await screen.findByTestId('watch-suspicions'));
        const [first, second] = list.getAllByRole('article').map(card => within(card));
        expect(list.queryByRole('img')).toBeNull();
        fireEvent.click(first.getByRole('button', { name: /原図を見る/ }));
        const image = first.getByRole('img');
        expect(image.getAttribute('src')).toBe(`/api/projects/p1/drawings/d1/pages/3/image?source_sha256=${digest}`);
        expect(image.getAttribute('alt')).toContain('断面図.pdf');
        fireEvent.load(image);
        fireEvent.click(first.getByRole('button', { name: '拡大' }));
        fireEvent.click(second.getByRole('button', { name: /原図を見る/ }));
        expect(first.queryByRole('img')).toBeNull();
        const next = second.getByRole('img');
        expect(next.getAttribute('src')).toBe('/api/projects/p1/drawings/d2/pages/3/image');
        fireEvent.error(image);
        fireEvent.load(next);
        expect(second.queryByRole('alert')).toBeNull();
        expect(second.getByText('100%')).toBeTruthy();
        fireEvent.error(next);
        expect(second.getByRole('alert').textContent).toContain('原図を開けませんでした');
        expect(list.queryByRole('img')).toBeNull();
        expect(mocks.fix).not.toHaveBeenCalled();
        expect(mocks.answer).not.toHaveBeenCalled();
    });

    it('図面名だけ・頁不明・不正な参照で原図を推測しない', async () => {
        const locations = [
            { drawing: '同名.pdf', page: 1 }, { drawing_id: 'd1' }, { drawing_id: 'd1', page: 0 },
            { drawing_id: 'd1', page: 1.2 }, { drawing_id: '../d2', page: 1 },
            { drawing_id: 'd1', page: 1, source_sha256: 'invalid' },
        ];
        mocks.get.mockResolvedValue(result(locations.map((location, i) => suspicion(String(i), { location }))));
        openFor();
        render(<WatchDialog />);
        expect(await screen.findAllByRole('article')).toHaveLength(locations.length);
        expect(screen.queryByRole('button', { name: /原図を見る/ })).toBeNull();
    });

    it('照合した原図を読み込んでから断面の見出しを選べる。同名の別位置は残し、範囲外・版不明は強調しない', async () => {
        const location = {
            drawing_id: 'd1', page: 2, section_view_boxes: [
                { view: 'A-A', bbox_2d: [0.1, 0.2, 0.3, 0.4] },
                { view: 'A-A', bbox_2d: [0.5, 0.6, 0.7, 0.8] },
                { view: '範囲外', bbox_2d: [0, 0.1, 0.5, 1.01] },
                { view: '逆転', bbox_2d: [0.4, 0.3, 0.1, 0.6] },
                { view: '幅なし', bbox_2d: [0.1, 0.2, 0.1, 0.3] },
                { view: '不正', bbox_2d: [0.2, '0.3', 0.4, 0.5] },
            ],
        };
        mocks.get.mockResolvedValue(result([
            suspicion('版あり', { location: { ...location, source_sha256: 'a'.repeat(64) } }),
            suspicion('版なし', { location }),
        ]));
        openFor();
        render(<WatchDialog />);
        const [first, second] = (await screen.findAllByRole('article')).map(card => within(card));
        fireEvent.click(first.getByRole('button', { name: /原図を見る/ }));
        expect(screen.queryByTestId('watch-heading-mark')).toBeNull();
        fireEvent.load(first.getByRole('img'));
        const headings = first.getAllByTestId('watch-heading-mark');
        expect(headings).toHaveLength(2);
        expect(headings[1].style.left).toBe('50%');
        expect(headings[1].style.top).toBe('60%');
        const buttons = within(first.getByRole('group', { name: '断面の見出しへ移動' })).getAllByRole('button');
        expect(buttons.map(button => button.textContent)).toEqual(['1　A-A', '2　A-A']);
        fireEvent.click(buttons[1]);
        expect(buttons[1].getAttribute('aria-pressed')).toBe('true');
        expect(buttons[0].getAttribute('aria-pressed')).toBe('false');
        expect(first.getByText('400%')).toBeTruthy();
        fireEvent.click(second.getByRole('button', { name: /原図を見る/ }));
        fireEvent.load(second.getByRole('img'));
        expect(screen.queryByTestId('watch-heading-mark')).toBeNull();
        expect(screen.queryByRole('group', { name: '断面の見出しへ移動' })).toBeNull();
    });

    it('断面の回答は追加操作の照合値と区別し、根拠が変わったら書きかけの判断と原図を保留する', async () => {
        const row = suspicion('plan_sections:d1:1', {
            kind: 'plan_sections', location: { drawing_id: 'd1', page: 1 },
            fingerprint: 'fp-placement', answer_fingerprint: 'fp-views',
        });
        mocks.get.mockResolvedValueOnce(result([row]))
            .mockResolvedValueOnce(result([{ ...row, answer_fingerprint: 'fp-new-views' }]));
        mocks.answer.mockRejectedValue({ response: { status: 409, data: { error: { code: 'WATCH_CHANGED' } } } });
        openFor();
        render(<WatchDialog />);
        fireEvent.click(await screen.findByRole('button', { name: /原図を見る/ }));
        fireEvent.change(screen.getByRole('textbox'), { target: { value: '検査前' } });
        fireEvent.click(screen.getByRole('button', { name: /別途/ }));
        await screen.findByRole('alert');
        expect(mocks.answer).toHaveBeenCalledWith('p1', [
            { key: row.key, answer: 'separate', reason: '検査前', fingerprint: 'fp-views' },
        ]);
        expect(screen.queryByRole('img')).toBeNull();
        expect((screen.getByRole('textbox') as HTMLInputElement).value).toBe('');
    });

    it('再読込で同じ鍵の図面が差し替わったら、開いていた原図と書きかけの理由を引き継がない', async () => {
        mocks.get.mockResolvedValueOnce(result([suspicion('k', { location: { drawing_id: 'd1', page: 1 } })]))
            .mockResolvedValueOnce(result([suspicion('k', { location: { drawing_id: 'd2', page: 1 }, fingerprint: 'fp-new' })]));
        mocks.answer.mockRejectedValue({ response: { status: 409, data: { error: { code: 'WATCH_CHANGED' } } } });
        openFor();
        render(<WatchDialog />);
        fireEvent.click(await screen.findByRole('button', { name: /原図を見る/ }));
        fireEvent.change(screen.getByRole('textbox'), { target: { value: '前の図の判断' } });
        fireEvent.click(screen.getByRole('button', { name: /別途/ }));
        await screen.findByRole('alert');
        expect(screen.queryByRole('img')).toBeNull();
        expect((screen.getByRole('textbox') as HTMLInputElement).value).toBe('');
        fireEvent.click(screen.getByRole('button', { name: /原図を見る/ }));
        expect(screen.getByRole('img').getAttribute('src')).toBe('/api/projects/p1/drawings/d2/pages/1/image');
    });

    it('再読込より遅れて最初の応答が届いても、新しい原図の参照を保つ', async () => {
        let finish: (value: ReturnType<typeof result>) => void;
        const delayed = new Promise<ReturnType<typeof result>>(resolve => { finish = resolve; });
        mocks.get.mockReturnValueOnce(delayed)
            .mockResolvedValueOnce(result([suspicion('k', { location: { drawing_id: 'new', page: 1 } })]));
        openFor();
        render(<StrictMode><WatchDialog /></StrictMode>);
        fireEvent.click(await screen.findByRole('button', { name: /原図を見る/ }));
        await act(async () => { finish(result([suspicion('k', { location: { drawing_id: 'old', page: 1 } })])); });
        expect(screen.getByRole('img').getAttribute('src')).toBe('/api/projects/p1/drawings/new/pages/1/image');
    });

    it.each([false, true])('見張りが止まった時に「疑いなし」や「確定」を出さない（全体失敗 %s）', async whole => {
        const data = result([]);
        mocks.get.mockResolvedValue({
            ...data, error: whole ? 'RuntimeError' : undefined,
            totals: { ...data.totals, unresolved: 0, flagged_low_m2: 0, flagged_high_m2: 0 },
            failed_watches: [{ watch: 'floor_coverage', label: '床の網羅', error: 'RuntimeError', skipped_by: null }],
            checks: [{ watch: 'floor_coverage', label: '床の網羅', result: 'skipped', target: '案件全体', detail: '検査失敗' }],
        });
        openFor();
        render(<WatchDialog />);
        expect((await screen.findByRole('alert')).textContent).toContain('床の網羅');
        expect(screen.queryByText('見落としの疑いはありません。')).toBeNull();
        expect(screen.queryByText(/見張りの分は確定/)).toBeNull();
        expect(screen.queryByText('対象外')).toBeNull();
        expect(screen.getByText('確認できず')).toBeTruthy();
        if (whole) expect(screen.queryByTestId('watch-flagged')).toBeNull();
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

    it('伏図の見出しの位置をまだ読んでいない場合にも読み直せる', async () => {
        mocks.get.mockResolvedValue({ ...result([]), words: {
            drawings: 1, read: 1, unread: 0, failed: 0, section_stale: 1, unreadable_pages: 0,
        } });
        openFor();
        render(<WatchDialog />);
        const words = await screen.findByTestId('watch-words');
        expect(words.textContent).toContain('断面の見出しと寸法線の読み直しが要る図面 1 件');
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
            options: [{ value: 'add', label: '描かれている（寸法を入力する）', resolves: false },
                      { value: 'none', label: 'どの図面にも無い', resolves: true }],
            recommended: null, fingerprint: 'fp-walls', answer_fingerprint: 'fp-views',
            fix: { count: 0, walls: true, floors: ['f1'] },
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
        expect(form.textContent).toContain('未登録の腰壁・立上りの寸法を入力');
        expect(form.textContent).toContain('複数の断面で切っていても1枚');
        const create = within(form).getByTestId('watch-walls-create') as HTMLButtonElement;
        expect((within(form).getByLabelText('1 行目の階') as HTMLSelectElement).value).toBe('f1');
        expect((within(form).getByLabelText('1 行目の名前') as HTMLInputElement).value).toBe('腰壁');
        expect(create.disabled).toBe(true);
        expect(create.textContent).toContain('入力待ち');
        expect(create.textContent).not.toContain('0㎡');
        fireEvent.change(within(form).getByLabelText('1 行目の長さ（mm）'), { target: { value: '66.75m' } });
        fireEvent.change(within(form).getByLabelText('1 行目の高さ（mm）'), { target: { value: '1000' } });
        expect(create.disabled).toBe(true);                         // 厚さが無い（推定で埋めない）
        fireEvent.change(within(form).getByLabelText('1 行目の厚さ（mm）'), { target: { value: '150' } });
        expect(create.disabled).toBe(false);
        await waitFor(() => expect(within(form).getAllByRole('option', { name: '化粧打放型枠' })).toHaveLength(1));
        fireEvent.change(within(form).getByLabelText('1 行目の側面の区分'), { target: { value: 'DECORATIVE' } });
        fireEvent.click(within(form).getByRole('button', { name: '行を足す' }));
        expect((within(form).getByLabelText('2 行目の名前') as HTMLInputElement).value).toBe('立上り');
        expect(create.textContent).toContain('入力待ち');
        expect(create.textContent).not.toContain('133.50㎡');
        fireEvent.change(within(form).getByLabelText('2 行目の長さ（mm）'), { target: { value: '9.6m' } });
        fireEvent.change(within(form).getByLabelText('2 行目の高さ（mm）'), { target: { value: '7000' } });
        fireEvent.change(within(form).getByLabelText('2 行目の厚さ（mm）'), { target: { value: '150' } });
        expect(create.disabled).toBe(true);                         // 高さ 6,000mm を超える
        fireEvent.change(within(form).getByLabelText('2 行目の高さ（mm）'), { target: { value: '1000' } });
        expect(create.textContent).toContain('2枚を仮配置する（参考 152.70㎡）');   // 66.75×1.0×2 ＋ 9.6×1.0×2
        fireEvent.click(create);
        await waitFor(() => expect(mocks.fix).toHaveBeenCalledWith('p1', 'plan_sections:d1:1', 'fp-walls', undefined, {
            answerFingerprint: 'fp-views',
            walls: [
                { floor_id: 'f1', length_m: 66.75, height_m: 1, thickness_m: 0.15, name: '腰壁', side_class: 'DECORATIVE' },
                { floor_id: 'f1', length_m: 9.6, height_m: 1, thickness_m: 0.15, name: '立上り' },
            ],
        }));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(CREATED(2, '枚')));
    });

    describe('腰壁の照合', () => {
        const page = { drawing: '伏図.pdf', drawing_id: 'd', page: 3, source_sha256: 'a'.repeat(64) };
        const row = suspicion('plan_sections:d:3', {
            kind: 'plan_sections', location: page, low_m2: null, high_m2: null,
            options: [{ value: 'add', label: '描かれている', resolves: false }, { value: 'none', label: '無い', resolves: true }],
            fingerprint: 'fp-walls', answer_fingerprint: 'fp-views', fix: { count: 0, walls: true, floors: ['f1'] },
        });
        const target = { member_id: 'w1', floor_id: 'f1', name: '腰壁', from_question: true };
        const review = suspicion('section_reconciliation:d:3', {
            kind: 'section_reconciliation', location: { ...page, section_walls: [target] }, low_m2: null, high_m2: null,
            options: [{ value: 'checked', label: '原図と照合し、必要な壁は登録済み', resolves: true }],
        });
        function setup(rows: unknown[], key: string | null = row.key) {
            mocks.get.mockResolvedValue(result(rows));
            mocks.getFaceClasses.mockResolvedValue({ classes: [] });
            mocks.listMembers.mockResolvedValue({ data: { members: [] } });
            mocks.getProject.mockResolvedValue({ data: { settings: {}, calculation_stale_at: '2026-12-13' } });
            openFor();
            useProjectStore.setState(state => ({
                currentProject: { ...state.currentProject,
                    floors: [{ id: 'f1', project_id: 'p1', name: '1F', elevation: 0 }] },
                watchTargetKey: key,
            }) as never);
            render(<WatchDialog />);
        }
        function fill(label: string, value: string) {
            fireEvent.change(screen.getByLabelText('1 行目の' + label + '（mm）'), { target: { value } });
        }
        function input() {
            fill('長さ', '１０，０００');
            fill('高さ', '３００');
            fill('厚さ', '１２０');
        }
        afterEach(() => {
            act(() => { useProjectStore.setState({ watchTargetKey: null } as never); });
            vi.restoreAllMocks();
        });
        it('閲覧者にも原図を表示し、腰壁の入力・回答・仮配置を止める', async () => {
            useAuthStore.setState({ user: { role: 'viewer' } as never });
            setup([row]);
            expect(await screen.findByRole('region', { name: '照合中の原図' })).toBeVisible();
            expect(screen.getByRole('note')).toHaveTextContent('閲覧者');
            expect(screen.getByLabelText('1 行目の長さ（mm）')).toBeDisabled();
            expect(screen.getByRole('button', { name: /描かれている/ })).toBeDisabled();
            expect(screen.getByTestId('watch-walls-create')).toBeDisabled();
            expect(mocks.fix).not.toHaveBeenCalled();
            expect(mocks.answer).not.toHaveBeenCalled();
        });

        it('仮配置が403なら、承認済みとは表示せず寸法を残して再送を止める', async () => {
            mocks.fix.mockRejectedValueOnce({ response: { status: 403 } });
            setup([row]);
            await screen.findByRole('region', { name: '照合中の原図' });
            input();
            const create = screen.getByTestId('watch-walls-create');
            fireEvent.click(create);
            expect(await screen.findByRole('note')).toHaveTextContent('編集が許可されません');
            expect(screen.queryByText(/承認（確定）済み/)).toBeNull();
            expect(screen.getByLabelText('1 行目の長さ（mm）')).toHaveValue('１０，０００');
            expect(create).toBeDisabled();
            expect(mocks.fix).toHaveBeenCalledOnce();
        });

        it('長さはmmを標準にし、単位を明示すればmも読める。不正な桁や単位を補完しない', () => {
            for (const text of ['10m', '１０Ｍ', '１０，０００ｍｍ', '10,000 ㎜', '10.0000m', '10000']) {
                expect(wallMillimetres(text, 'length')).toBe(10000);
            }
            for (const text of ['10', '10,00', '1,00,000', '1,2', '999.', '-100', '1e3', '100.09', '2.00001m',
                '100mmm', '1000cm', '3000m', '1 000', '0x10a', '∞', '', '２，０００，０００．１']) {
                expect(wallMillimetres(text, 'length')).toBeNull();
            }
            expect(wallMillimetres('2000m', 'length')).toBe(2_000_000);
            expect(wallMillimetres('１０，０００．１', 'length')).toBe(10000.1);
            expect(wallMillimetres('0.1m', 'length')).toBe(100);
            expect(wallMillimetres('1m', 'height')).toBeNull();
            expect(wallMillimetres('50', 'height')).toBe(50);
            expect(wallMillimetres('49.9', 'thickness')).toBeNull();
        });
        it('指定された質問を原図と並べ、回答後の移動でも寸法を失わず、作成した壁の照合へ進む', async () => {
            setup([suspicion('別の質問'), row]);
            const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
            await screen.findByRole('region', { name: '照合中の原図' });
            expect(screen.getAllByRole('article')).toHaveLength(1);
            expect(screen.getByRole('article').getAttribute('data-key')).toBe(row.key);
            expect(screen.getByRole('article').getAttribute('aria-current')).toBe('true');
            const image = screen.getByRole('img');
            expect(image.getAttribute('src')).toContain('pages/3/image?source_sha256=' + page.source_sha256);
            fireEvent.load(image);
            fireEvent.click(screen.getByRole('button', { name: '拡大' }));
            input();
            const create = screen.getByTestId('watch-walls-create') as HTMLButtonElement;
            expect(create.disabled).toBe(false);
            expect(screen.getByText('6.00㎡').parentElement?.textContent).toContain('10.000m × 0.300m × 2面');
            expect(screen.getByText(/参考面積は側面2面のみ/).textContent).toContain('小口の加算や接続部の控除');
            fill('長さ', '10');
            expect(create.disabled).toBe(true);
            expect(screen.getByLabelText('1 行目の長さ（mm）').getAttribute('aria-invalid')).toBe('true');
            fill('長さ', '10,000');
            mocks.answer.mockResolvedValue(result([suspicion('別の質問'), { ...row, state: 'answered', chosen: 'add' }]));
            fireEvent.click(screen.getByRole('button', { name: /描かれている/ }));
            await screen.findByText(/壁はまだ登録されていません/);
            expect(screen.getByText('200%')).toBeTruthy();
            expect(screen.getByDisplayValue('10,000')).toBeTruthy();
            expect(screen.getByTestId('watch-walls-create')).toBe(create);
            expect(mocks.fix).not.toHaveBeenCalled();
            mocks.fix.mockResolvedValue({ ...result([review]), fixed: { count: 1, floor_ids: ['f1'] } });
            fireEvent.click(create);
            fireEvent.click(create);
            const link = await screen.findByRole('link', { name: '読取確認で位置と寸法を確かめる' });
            expect(mocks.fix).toHaveBeenCalledTimes(1);
            expect(mocks.fix).toHaveBeenCalledWith('p1', row.key, 'fp-walls', undefined, {
                answerFingerprint: 'fp-views',
                walls: [{ name: '腰壁', floor_id: 'f1', length_m: 10, height_m: .3, thickness_m: .12 }],
            });
            expect(link.getAttribute('href')).toBe('/projects/p1/review?floor=f1&member=w1&drawing=d&page=3&source_sha256=' + page.source_sha256);
            expect(screen.getByText('200%')).toBeTruthy();
            expect(screen.queryByTestId('watch-walls-create')).toBeNull();
            await screen.findByText(/要再計算です。確認と修正/);
            expect(confirm).not.toHaveBeenCalled();
        });
        it('回答を外しても壁と階は残り、同じ名前でも識別子を選んで照合できる', async () => {
            const other = { ...target, member_id: 'w2', from_question: false };
            const r = { ...review, location: { ...page, section_walls: [target, other] } };
            setup([{ ...r, resolved: true, state: 'answered', chosen: 'checked' }], r.key);
            mocks.answer.mockResolvedValue(result([r]));
            fireEvent.change(await screen.findByRole('combobox', { name: '確認する壁' }), { target: { value: 'w2' } });
            fireEvent.click(screen.getByRole('button', { name: /回答だけを取り消す/ }));
            await waitFor(() => expect(mocks.answer).toHaveBeenCalledWith('p1',
                [{ key: r.key, answer: null, reason: '', fingerprint: r.fingerprint }]));
            const link = await screen.findByRole('link');
            expect(link.getAttribute('href')).toContain('floor=f1&member=w2');
            expect(mocks.fix).not.toHaveBeenCalled();
            expect(mocks.undoFix).not.toHaveBeenCalled();
            expect(screen.queryByTestId('watch-walls-create')).toBeNull();
        });
        it('存在しなくなった質問の代わりに別の原図を開かない', async () => {
            setup([review], 'unknown');
            await screen.findByText(/指定された質問を確認できません/);
            expect(screen.queryByRole('img')).toBeNull();
            expect(screen.getByRole('article').getAttribute('aria-current')).toBeNull();
        });
        it('仮配置の応答が途切れても再送せず、再取得できるまで入力を維持する', async () => {
            setup([row]);
            await screen.findByRole('region', { name: '照合中の原図' });
            input();
            const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
            mocks.fix.mockRejectedValue(new Error('offline'));
            mocks.get.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(result([review]));
            const create = screen.getByTestId('watch-walls-create') as HTMLButtonElement;
            fireEvent.click(create);
            const verify = await screen.findByRole('button', { name: '登録状況を再確認' });
            expect(create.disabled).toBe(true);
            expect(screen.getByDisplayValue('１０，０００')).toBeTruthy();
            expect(confirm).not.toHaveBeenCalled();
            fireEvent.click(verify);
            const link = await screen.findByRole('link');
            expect(confirm).toHaveBeenCalledOnce();
            expect(confirm).toHaveBeenCalledWith(expect.stringContaining('登録済みの壁1枚を照合'));
            expect(link.getAttribute('href')).toContain('member=w1');
            expect(mocks.fix).toHaveBeenCalledTimes(1);
            expect(mocks.listMembers).toHaveBeenCalledWith('f1');
        });
        it('別の頁にも入力がある時は仮配置の前に警告し、中止すれば両方の寸法を保つ', async () => {
            const second = { ...row, key: 'plan_sections:d:4', location: { ...page, page: 4 } };
            setup([row, second], null);
            const [firstCard, secondCard] = await screen.findAllByRole('article');
            fireEvent.change(within(secondCard).getByLabelText('1 行目の長さ（mm）'), { target: { value: '6,100' } });
            fireEvent.click(within(firstCard).getByRole('button', { name: /原図を見る/ }));
            for (const [label, value] of [['長さ', '10,000'], ['高さ', '300'], ['厚さ', '120']]) {
                fireEvent.change(within(firstCard).getByLabelText(`1 行目の${label}（mm）`), { target: { value } });
            }
            const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
            const create = within(firstCard).getByTestId('watch-walls-create');
            fireEvent.click(create);
            expect(confirm).toHaveBeenCalledWith(expect.stringContaining('伏図.pdf 4頁'));
            expect(mocks.fix).not.toHaveBeenCalled();
            expect(within(firstCard).getByDisplayValue('10,000')).toBeVisible();
            expect(within(secondCard).getByDisplayValue('6,100')).toBeInTheDocument();
            confirm.mockReturnValue(true);
            mocks.fix.mockResolvedValue({ ...result([review]), fixed: { count: 1, floor_ids: ['f1'] } });
            fireEvent.click(create);
            await screen.findByRole('link');
            expect(mocks.fix).toHaveBeenCalledOnce();
            expect(mocks.fix.mock.calls[0][1]).toBe(row.key);
            expect(mocks.fix.mock.calls[0][4].walls).toHaveLength(1);
        });

        it.each([
            ['全体の失敗', { error: 'unavailable' }],
            ['一部の失敗', { failed_watches: [{ watch: 'section_reconciliation', label: '照合' }] }],
        ])('応答断後に見張りが200でも%sなら、入力を保持し再送せず登録結果を再確認する', async (_, failure) => {
            setup([row]);
            await screen.findByRole('region', { name: '照合中の原図' });
            input();
            const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true);
            mocks.fix.mockRejectedValue(new Error('offline'));
            mocks.get.mockResolvedValueOnce({ ...result([]), ...failure }).mockResolvedValue(result([review]));
            const create = screen.getByTestId('watch-walls-create');
            fireEvent.click(create);
            const retry = await screen.findByRole('button', { name: '登録状況を再確認' });
            expect(screen.getByText(/見張りの結果が不完全/)).toBeVisible();
            expect(screen.getByDisplayValue('１０，０００')).toBeDisabled();
            expect(create).toBeDisabled();
            fireEvent.click(create);
            expect(confirm).not.toHaveBeenCalled();
            fireEvent.click(retry);
            expect(await screen.findByRole('link')).toHaveAttribute('href', expect.stringContaining('member=w1'));
            expect(confirm).toHaveBeenCalledOnce();
            expect(confirm).toHaveBeenCalledWith(expect.stringContaining('登録済みの壁1枚を照合'));
            expect(mocks.fix).toHaveBeenCalledOnce();
            expect(mocks.get).toHaveBeenCalledTimes(3);
        });

        it.each(['仮配置の競合', '仮配置の通信断', '回答の競合'])(
            '%sで別の壁2枚が登録済みでも、同意するまで寸法を残し、再送せずに再確認する', async scenario => {
                setup([row]);
                await screen.findByRole('region', { name: '照合中の原図' });
                input();
                const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValue(true);
                const conflict = { response: { status: 409, data: { error: { code: 'WATCH_CHANGED' } } } };
                const answering = scenario === '回答の競合';
                if (answering) mocks.answer.mockRejectedValue(conflict);
                else mocks.fix.mockRejectedValue(scenario === '仮配置の通信断' ? new Error('offline') : conflict);
                const other = { ...review, location: { ...page, section_walls: [
                    { ...target, member_id: 'w-7', name: '北の腰壁' },
                    { ...target, member_id: 'w-8', name: '南の腰壁' },
                    { ...target, member_id: 'w-9', from_question: false },
                ] } };
                mocks.get.mockResolvedValue(result([other]));
                const create = screen.getByTestId('watch-walls-create');
                const answer = screen.getByRole('button', { name: /描かれている/ });
                fireEvent.click(answering ? answer : create);

                const retry = await screen.findByRole('button', { name: '登録状況を再確認' });
                expect(confirm).toHaveBeenCalledOnce();
                expect(confirm).toHaveBeenCalledWith(expect.stringContaining('別の人が壁を登録した可能性'));
                expect(confirm).toHaveBeenCalledWith(expect.stringContaining('この画面の入力を破棄して、登録済みの壁2枚を照合'));
                expect(screen.getByText(/入力を残しました/)).toBeVisible();
                expect(screen.getByDisplayValue('１０，０００')).toBeDisabled();
                expect(screen.getByDisplayValue('３００')).toBeDisabled();
                expect(screen.getByDisplayValue('１２０')).toBeDisabled();
                expect(create).toBeDisabled();
                expect(answer).toBeDisabled();
                expect(screen.queryByRole('link')).toBeNull();
                expect(useProjectStore.getState().watchReview).toBeNull();
                expect(mocks.listMembers).not.toHaveBeenCalled();
                fireEvent.click(create);
                fireEvent.click(answer);

                fireEvent.click(retry);
                const link = await screen.findByRole('link', { name: '読取確認で位置と寸法を確かめる' });
                expect(link.getAttribute('href')).toContain('floor=f1&member=w-7');
                expect(confirm).toHaveBeenCalledTimes(2);
                expect(confirm).toHaveBeenLastCalledWith(expect.stringContaining('登録済みの壁2枚を照合'));
                expect(mocks.get).toHaveBeenCalledTimes(3);
                expect(mocks.fix).toHaveBeenCalledTimes(answering ? 0 : 1);
                expect(mocks.answer).toHaveBeenCalledTimes(answering ? 1 : 0);
                expect(mocks.toastSuccess).not.toHaveBeenCalled();
                expect(screen.queryByTestId('watch-walls-create')).toBeNull();
            },
        );

        it('競合後の再取得に失敗しても残し、新しい版や解決済みの質問へ古い寸法を転用しない', async () => {
            setup([row]);
            await screen.findByRole('region', { name: '照合中の原図' });
            input();
            const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
            mocks.fix.mockRejectedValue({ response: { status: 409, data: { error: { code: 'WATCH_CHANGED' } } } });
            mocks.get.mockRejectedValueOnce(new Error('offline'))
                .mockResolvedValueOnce(result([{ ...row, resolved: true }]))
                .mockResolvedValueOnce(result([{ ...row, fingerprint: 'new' }]));
            const create = screen.getByTestId('watch-walls-create');
            fireEvent.click(create);
            fireEvent.click(await screen.findByRole('button', { name: '登録状況を再確認' }));
            await screen.findByText(/古い入力を表示しています/);
            expect(screen.getByDisplayValue('１０，０００')).toBeDisabled();
            expect(create).toBeDisabled();
            expect(confirm).toHaveBeenCalledOnce();
            confirm.mockReturnValue(true);
            fireEvent.click(screen.getByRole('button', { name: '登録状況を再確認' }));
            await screen.findByText(/図面や登録状況が変わりました/);
            expect(screen.getByLabelText('1 行目の長さ（mm）')).toHaveValue('');
            expect(screen.getByTestId('watch-walls-create')).toBeDisabled();
            expect(mocks.fix).toHaveBeenCalledOnce();
        });

        it('競合後の再取得が失敗したら、同じ未解決の質問を読み直すまで再登録できない', async () => {
            setup([row]);
            await screen.findByRole('region', { name: '照合中の原図' });
            input();
            mocks.fix.mockRejectedValue({ response: { status: 409, data: { error: { code: 'WATCH_CHANGED' } } } });
            mocks.get.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(result([row]));
            const create = screen.getByTestId('watch-walls-create');
            fireEvent.click(create);
            const retry = await screen.findByRole('button', { name: '登録状況を再確認' });
            expect(create).toBeDisabled();
            expect(screen.getByDisplayValue('１０，０００')).toBeDisabled();
            fireEvent.click(retry);
            await screen.findByText(/登録した壁はまだ確認できません/);
            expect(create).toBeEnabled();
            expect(screen.getByDisplayValue('１０，０００')).toBeEnabled();
            expect(mocks.fix).toHaveBeenCalledOnce();
        });

        it('閉じる操作、再読み込み、回答で未登録の寸法を黙って失わない', async () => {
            setup([row]);
            await screen.findByTestId('watch-walls');
            input();
            const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
            fireEvent.click(screen.getByRole('button', { name: '無い' }));
            expect(mocks.answer).not.toHaveBeenCalled();
            fireEvent.click(screen.getByRole('button', { name: '閉じる' }));
            expect(screen.getByDisplayValue('１０，０００')).toBeTruthy();
            expect(confirm).toHaveBeenCalledTimes(2);
            const leave = new Event('beforeunload', { cancelable: true });
            window.dispatchEvent(leave);
            expect(leave.defaultPrevented).toBe(true);
            confirm.mockReturnValue(true);
            fireEvent.keyDown(window, { key: 'Escape' });
            expect(useProjectStore.getState().watchOpen).toBe(false);
        });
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
