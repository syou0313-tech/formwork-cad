/**
 * 壁の質問の画面（C4・2026-11-21）
 *
 * 固定する仕様:
 *   - 区間ごとに推奨の答え（軸組図の下書き）と人の答え・今の状態を出す。推奨は押すまで答えにしない
 *   - 「推奨を受ける」「直して答える」「答えを外す」で PUT /wall-answers に区間と答えを送る。保存できたら表を読み直し、
 *     積算準備と要再計算の印を取り直す
 *   - まとめて受ける時は確かめてから、未回答で推奨のある区間だけを送る
 *   - 承認済みの案件は押せない。保存が 409 で断られたら見るだけにする
 *   - 軸組図の階が案件の階に当たらない区間・読み直しが要る図面を黙って隠さない
 * ストアは実物を使い、API だけをモックする。
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    questions: vi.fn(),
    put: vi.fn(),
    getProject: vi.fn(),
    toastSuccess: vi.fn(),
    toastInfo: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: { success: mocks.toastSuccess, error: vi.fn(), warning: vi.fn(), info: mocks.toastInfo },
}));
vi.mock('@/services/api', () => ({
    WALL_ANSWERS_PER_REQUEST: 200,
    wallAnswersApi: { questions: mocks.questions, put: mocks.put },
    projectsApi: { get: mocks.getProject }, readinessApi: {}, calculationApi: {}, membersApi: {},
}));

import { useAuthStore } from '@/store/useAuthStore';
import { useProjectStore } from '@/store/useProjectStore';
import { WallQuestionsDialog } from './WallQuestionsDialog';
import { REMOVED_STALE, SAVED_STALE } from './wallQuestionsModel';

function row(key: string, extra: Record<string, unknown> = {}) {
    const [floor, line, start, end] = key.split('|');
    return {
        key, floor_id: floor, floor_name: floor.toUpperCase(), line, start, end, sources: ['band', 'elevation'],
        answer: null, recommended: { kind: 'koshi', koshi_mm: 650, koshi_from: 'floor' },
        recommended_from: { drawing_id: 'd1', pages: [3] }, recommended_ask: null, differs: false,
        state: 'unanswered', state_code: null, state_reason: null, ...extra,
    };
}

function table(rows: unknown[], extra: Record<string, unknown> = {}) {
    return {
        rows,
        summary: { rows: rows.length, answered: 0, recommended: 1, differs: 0,
            by_state: { unanswered: rows.length, will_build: 0, built: 0, ask: 0, covered: 0, unmatched: 0, stale: 0, held: 0 },
            elevation_pages: 1, pending_drawings: 0 },
        unmapped_floors: [], ...extra,
    };
}

function openFor(settings: Record<string, unknown> = {}) {
    useProjectStore.setState({
        currentProject: { id: 'p1', name: '案件1', floors: [], settings, calculation_stale_at: null, calculation_stale_reason: null },
        wallQuestionsOpen: true,
        readinessRevision: 0,
    } as never);
}

const ROWS = () => [
    row('f2|Y1|X1|X2'),
    row('f2|Y1|X2|X3', { recommended: null, sources: ['band'],
        recommended_ask: { code: 'no_faces:unmatched', reason: '伏図の壁の帯にこの区間が無い（柱の面・上の部材の下端を測れない）' } }),
    row('f3|Y2|X1|X2', { answer: { kind: 'full', reason: '現地', by: 'u1', at: '2026-11-21T00:00:00Z' },
        differs: true, state: 'built' }),
];

describe('壁の質問の画面', () => {
    beforeEach(() => {
        useAuthStore.setState({ user: { role: 'member' } as never, isLoading: false });
        mocks.questions.mockReset();
        mocks.put.mockReset();
        mocks.getProject.mockReset();
        mocks.getProject.mockResolvedValue({ data: { settings: {}, calculation_stale_at: '2026-11-21T00:00:00Z',
            calculation_stale_reason: '壁の答えの変更' } });
        mocks.toastSuccess.mockReset();
        mocks.toastInfo.mockReset();
    });
    afterEach(() => {
        vi.restoreAllMocks();
        act(() => { useProjectStore.setState({ wallQuestionsOpen: false } as never); });
    });

    it('区間ごとに推奨の答え・人の答え・状態を出し、推奨にならない理由を隠さない', async () => {
        mocks.questions.mockResolvedValue(table(ROWS()));
        openFor();
        render(<WallQuestionsDialog />);
        const rows = await screen.findAllByTestId('wall-question-row');
        expect(rows).toHaveLength(3);
        expect(within(rows[0]).getByTestId('wall-recommended').textContent).toContain('腰壁（腰壁 650mm（その階の床（FL）から））');
        expect(within(rows[0]).getByTestId('wall-recommended').textContent).toContain('3 頁');
        expect(within(rows[0]).getByTestId('wall-answer').textContent).toBe('—');
        expect(within(rows[0]).getByTestId('wall-state').textContent).toContain('未回答');
        expect(within(rows[1]).getByTestId('wall-recommended').textContent).toContain('伏図の壁の帯にこの区間が無い');
        // 推奨と違う答えは「目が要る区間」に残し、印を付ける
        expect(within(rows[2]).getByTestId('wall-answer').textContent).toContain('推奨と違う');
        expect(within(rows[2]).getByTestId('wall-answer').textContent).toContain('理由: 現地');
        expect(mocks.put).not.toHaveBeenCalled();
    });

    it('推奨を受けると区間と推奨の形を送り、表と要再計算の印を読み直す', async () => {
        mocks.questions.mockResolvedValueOnce(table(ROWS()))
            .mockResolvedValueOnce(table([row('f2|Y1|X1|X2', { answer: { kind: 'koshi', koshi_mm: 650, koshi_from: 'floor' },
                state: 'will_build' })]));
        mocks.put.mockResolvedValue({ answers: {}, changed: ['f2|Y1|X1|X2'] });
        openFor();
        render(<WallQuestionsDialog />);
        const rows = await screen.findAllByTestId('wall-question-row');
        fireEvent.click(within(rows[0]).getByRole('button', { name: '推奨を受ける' }));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(SAVED_STALE(1)));
        expect(mocks.put).toHaveBeenCalledWith('p1', [{
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'koshi', koshi_mm: 650, koshi_from: 'floor',
            reason: '軸組図の下書き（推奨の答え）を受けた',
        }]);
        expect(mocks.questions).toHaveBeenCalledTimes(2);
        expect(useProjectStore.getState().readinessRevision).toBe(1);
        await waitFor(() => expect(useProjectStore.getState().currentProject?.calculation_stale_at).toBe('2026-11-21T00:00:00Z'));
    });

    it('直して答える: 種類に要る高さを入れて送る。範囲の外は送らない', async () => {
        mocks.questions.mockResolvedValue(table(ROWS()));
        mocks.put.mockResolvedValue({ answers: {}, changed: ['f2|Y1|X2|X3'] });
        openFor();
        render(<WallQuestionsDialog />);
        const rows = await screen.findAllByTestId('wall-question-row');
        fireEvent.click(within(rows[1]).getByRole('button', { name: '直して答える' }));
        const editor = screen.getByTestId('wall-answer-editor');
        fireEvent.change(within(editor).getByLabelText('壁の種類'), { target: { value: 'tare' } });
        fireEvent.change(within(editor).getByLabelText('垂壁の高さ（mm）'), { target: { value: '25000' } });
        fireEvent.click(within(editor).getByRole('button', { name: 'この答えを保存' }));
        expect(await within(editor).findByRole('alert')).toHaveTextContent('垂壁の高さは 0 より大きく 20,000mm 以下');
        expect(mocks.put).not.toHaveBeenCalled();
        fireEvent.change(within(editor).getByLabelText('垂壁の高さ（mm）'), { target: { value: '450' } });
        fireEvent.change(within(editor).getByLabelText('理由'), { target: { value: '矩計図で確認' } });
        fireEvent.click(within(editor).getByRole('button', { name: 'この答えを保存' }));
        await waitFor(() => expect(mocks.put).toHaveBeenCalledWith('p1', [{
            floor_id: 'f2', line: 'Y1', start: 'X2', end: 'X3', kind: 'tare', tare_mm: 450, reason: '矩計図で確認',
        }]));
        await waitFor(() => expect(screen.queryByTestId('wall-answer-editor')).toBeNull());
    });

    it('直して答える: 一部だけの壁の長さ・測る端・空きを入れて送る', async () => {
        // 2026-11-23 第 84 回: 入力の欄。端は区間の両端の通りから選ぶ（選ばなければ送らない）
        mocks.questions.mockResolvedValue(table(ROWS()));
        mocks.put.mockResolvedValue({ answers: {}, changed: ['f2|Y1|X2|X3'] });
        openFor();
        render(<WallQuestionsDialog />);
        const rows = await screen.findAllByTestId('wall-question-row');
        fireEvent.click(within(rows[1]).getByRole('button', { name: '直して答える' }));
        const editor = screen.getByTestId('wall-answer-editor');
        fireEvent.change(within(editor).getByLabelText('壁の種類'), { target: { value: 'full' } });
        const from = within(editor).getByLabelText('長さを測る端');
        expect(within(from).getAllByRole('option').map(o => o.getAttribute('value'))).toEqual(['', 'X2', 'X3']);
        fireEvent.change(within(editor).getByLabelText('端からの空き（mm）'), { target: { value: '300' } });
        fireEvent.click(within(editor).getByRole('button', { name: 'この答えを保存' }));
        expect(await within(editor).findByRole('alert')).toHaveTextContent('壁の長さと一緒に入れてください');
        expect(mocks.put).not.toHaveBeenCalled();
        fireEvent.change(within(editor).getByLabelText('壁の長さ（mm）'), { target: { value: '1800' } });
        fireEvent.change(from, { target: { value: 'X3' } });
        fireEvent.click(within(editor).getByRole('button', { name: 'この答えを保存' }));
        await waitFor(() => expect(mocks.put).toHaveBeenCalledWith('p1', [{
            floor_id: 'f2', line: 'Y1', start: 'X2', end: 'X3', kind: 'full',
            length_mm: 1800, range_from: 'X3', offset_mm: 300, reason: '',
        }]));
    });

    it('答えを外すと kind を null で送る', async () => {
        mocks.questions.mockResolvedValue(table(ROWS()));
        mocks.put.mockResolvedValue({ answers: {}, changed: ['f3|Y2|X1|X2'] });
        openFor();
        render(<WallQuestionsDialog />);
        fireEvent.click(await screen.findByRole('button', { name: '答えを外す' }));
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(REMOVED_STALE));
        expect(mocks.put).toHaveBeenCalledWith('p1', [{ floor_id: 'f3', line: 'Y2', start: 'X1', end: 'X2', kind: null }]);
    });

    it('まとめて受ける: 確かめてから、未回答で推奨のある区間だけを 200 件ごとに送る', async () => {
        const many = Array.from({ length: 201 }, (_, i) => row(`f2|Y1|X${i}|X${i + 1}`));
        mocks.questions.mockResolvedValue(table([...many, ...ROWS().slice(1)]));
        mocks.put.mockImplementation(async (_p: string, items: unknown[]) => ({ answers: {}, changed: items.map((_, i) => String(i)) }));
        const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true);
        openFor();
        render(<WallQuestionsDialog />);
        const button = await screen.findByTestId('wall-accept-all');
        expect(button).toHaveTextContent('201 区間');
        fireEvent.click(button);
        expect(confirm).toHaveBeenCalledTimes(1);
        expect(mocks.put).not.toHaveBeenCalled();
        fireEvent.click(button);
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(SAVED_STALE(201)));
        expect(mocks.put).toHaveBeenCalledTimes(2);
        expect(mocks.put.mock.calls[0][1]).toHaveLength(200);
        expect(mocks.put.mock.calls[1][1]).toHaveLength(1);
    });

    it('途中で断られたら、先に送れた分を知らせる。409 なら見るだけにする', async () => {
        const many = Array.from({ length: 201 }, (_, i) => row(`f2|Y1|X${i}|X${i + 1}`));
        mocks.questions.mockResolvedValue(table(many));
        mocks.put.mockResolvedValueOnce({ answers: {}, changed: ['a'] })
            .mockRejectedValueOnce({ response: { status: 409, data: { detail: '承認済みです' } } });
        vi.spyOn(window, 'confirm').mockReturnValue(true);
        openFor();
        render(<WallQuestionsDialog />);
        fireEvent.click(await screen.findByTestId('wall-accept-all'));
        expect(await screen.findByText(/先に送った 200 区間は保存しました/)).toBeInTheDocument();
        expect(screen.getByRole('note')).toHaveTextContent('承認（確定）済み');
        expect(screen.getByTestId('wall-accept-all')).toBeDisabled();
        // 一部は保存されたので、積算準備は取り直す
        expect(useProjectStore.getState().readinessRevision).toBe(1);
    });

    it('閲覧者は壁の候補を読めるが、個別の入力と推奨の一括反映はできない', async () => {
        useAuthStore.setState({ user: { role: 'viewer' } as never });
        mocks.questions.mockResolvedValue(table(ROWS()));
        openFor();
        render(<WallQuestionsDialog />);
        const rows = await screen.findAllByTestId('wall-question-row');
        expect(screen.getByRole('note')).toHaveTextContent('閲覧者');
        expect(within(rows[0]).getByRole('button', { name: '推奨を受ける' })).toBeDisabled();
        expect(within(rows[0]).getByRole('button', { expanded: false })).toBeDisabled();
        expect(screen.getByTestId('wall-accept-all')).toBeDisabled();
        expect(mocks.put).not.toHaveBeenCalled();
    });

    it('承認済みの案件は押せない', async () => {
        mocks.questions.mockResolvedValue(table(ROWS()));
        openFor({ status: 'approved' });
        render(<WallQuestionsDialog />);
        const rows = await screen.findAllByTestId('wall-question-row');
        expect(within(rows[0]).getByRole('button', { name: '推奨を受ける' })).toBeDisabled();
        expect(screen.getByTestId('wall-accept-all')).toBeDisabled();
    });

    it('当たらない軸組図の階と、読み直しが要る図面を出す', async () => {
        mocks.questions.mockResolvedValue(table(ROWS(), {
            unmapped_floors: [{ name: '5FL', why: 'no_floor', sections: 4 }],
            summary: { rows: 3, answered: 1, recommended: 1, differs: 1,
                by_state: { unanswered: 2, will_build: 0, built: 1, ask: 0, covered: 0, unmatched: 0, stale: 0, held: 0 },
                elevation_pages: 2, pending_drawings: 1 },
        }));
        openFor();
        render(<WallQuestionsDialog />);
        expect(await screen.findByTestId('wall-questions-unmapped')).toHaveTextContent('5FL 4 区間（案件に同じ名前の階が無い）');
        expect(screen.getByTestId('wall-questions-pending')).toHaveTextContent('壁の帯の読み直しが要る図面 1 件');
        expect(screen.getByTestId('wall-questions-summary')).toHaveTextContent('推奨と違う答え 1');
    });

    it('絞り込みと階の選択で表を絞る', async () => {
        mocks.questions.mockResolvedValue(table([...ROWS(), row('f3|Y3|X1|X2', { answer: { kind: 'full' }, state: 'built' })]));
        openFor();
        render(<WallQuestionsDialog />);
        expect(await screen.findAllByTestId('wall-question-row')).toHaveLength(3);
        fireEvent.click(screen.getByRole('button', { name: /^全部/ }));
        expect(screen.getAllByTestId('wall-question-row')).toHaveLength(4);
        fireEvent.change(screen.getByLabelText('階で絞る'), { target: { value: 'f3' } });
        expect(screen.getAllByTestId('wall-question-row')).toHaveLength(2);
        fireEvent.click(screen.getByRole('button', { name: /^推奨のある未回答/ }));
        expect(screen.queryAllByTestId('wall-question-row')).toHaveLength(0);
        expect(screen.getByText('この絞り込みに当たる区間はありません。')).toBeInTheDocument();
    });
});
