import { act, cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { AxiosError } from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ReadingV2View } from './ReadingV2View';
import type { Summary } from './readingV2ViewApi';
import sample from './表示用のまとめ-見本.json';

const api = vi.hoisted(() => ({
    getSummary: vi.fn(),
    getCrop: vi.fn(),
    saveAnswer: vi.fn(),
    getRerun: vi.fn(),
    startRerun: vi.fn(),
    downloadReport: vi.fn(),
}));
vi.mock('./readingV2ViewApi', () => ({ readingV2ViewApi: api }));

const projectId = 'test-project';
const fingerprint = sample.原本の指紋;
const revision = sample.版;
const question = sample.問い[0];

beforeEach(() => {
    vi.resetAllMocks();
    api.getSummary.mockResolvedValue(structuredClone(sample));
    api.getCrop.mockResolvedValue(new Blob(['画面試験の切り出し'], { type: 'image/png' }));
    api.getRerun.mockResolvedValue({ 状態: '未実行' });
    vi.stubGlobal('URL', class extends URL {
        static createObjectURL = () => 'blob:view-crop';
        static revokeObjectURL = vi.fn();
    });
});

afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
});

async function selectRow(symbol: string) {
    const button = await screen.findByRole('button', { name: symbol });
    await userEvent.click(button);
    return button.closest('tr')!;
}

describe('表示用のまとめから数量の根拠と問いを確かめる', () => {
    it('選び直した行の場所・読んだ値・拾い方・数式と原図を表示する', async () => {
        render(<ReadingV2View projectId={projectId} />);
        await selectRow('F9');
        await selectRow('FG9');

        expect(api.getSummary).toHaveBeenCalledWith(projectId);
        expect(api.getCrop).toHaveBeenLastCalledWith(projectId, 'rows', 'R-0001', fingerprint, revision);
        expect(await screen.findByRole('img', { name: /原図/ })).toHaveAttribute('src', 'blob:view-crop');
        const row = screen.getByRole('row', { name: /FG9/ });
        expect(row).toHaveTextContent('Y1');
        expect(row).toHaveTextContent('X1');
        expect(row).toHaveTextContent('X2');
        const values = screen.getByRole('region', { name: '読んだ値' });
        expect(values).toHaveTextContent('幅');
        expect(values).toHaveTextContent(/450\s*mm/);
        expect(screen.getByText(/柱を通す（基礎梁は柱の面から面まで）/)).toBeVisible();
        expect(screen.getByText(/側面 2 面 × 6.200m × 0.900m ＝ 11.16/)).toBeVisible();
        expect(screen.getByText(/0.450m × 0.900m × 6.200m ＝ 2.511/)).toBeVisible();
    });

    it('不明の行は面積と体積を空欄にし、足りない入力とその理由を示す', async () => {
        render(<ReadingV2View projectId={projectId} />);
        const row = await selectRow('F9');
        const table = row.closest('table')!;
        const headers = within(table).getAllByRole('columnheader');
        const cells = within(row).getAllByRole('cell');
        for (const name of ['面積', '体積']) {
            const index = headers.findIndex(h => h.textContent?.includes(name));
            expect(index).toBeGreaterThanOrEqual(0);
            expect(cells[index]).toHaveTextContent(/^$/);
        }
        expect(screen.getByText('断面が決まらない')).toBeVisible();
        const values = screen.getByRole('region', { name: '読んだ値' });
        expect(values).toHaveTextContent('同じ符号の断面が台帳にない');
        expect(values).not.toHaveTextContent(/0\s*mm/);
    });

    it('柱の台の拾い方に帳票の区分を示し、ほかの拾い方の注釈を保持する', async () => {
        const row = { ...sample.行[0], 区分: '柱の台', 拾い方: [
            { 項目: '帳票の区分', 採った扱い: '基礎柱', 既定: false },
            { 項目: '型枠の面', 採った扱い: '両側面', 既定: false },
        ] };
        api.getSummary.mockResolvedValue({ ...sample, 行: [row] });
        render(<ReadingV2View projectId={projectId} />);

        expect(await screen.findByRole('row', { name: /柱の台/ })).toBeVisible();
        const section = screen.getByRole('region', { name: '拾い方' });
        expect(within(section).getByText('帳票の区分')).toBeVisible();
        expect(within(section).getByText('基礎柱', { exact: true })).toBeVisible();
        expect(within(section).getByText('両側面（個別指定）')).toBeVisible();
    });

    it('各行の値について図面の文字・人・AI・仮の値の出どころを保持する', async () => {
        const withSources = structuredClone(sample);
        const values = withSources.行[0].読んだ値;
        values[1].出どころ = 'AI の答え';
        values[2].出どころ = '仮の値';
        api.getSummary.mockResolvedValue(withSources);

        render(<ReadingV2View projectId={projectId} />);
        await selectRow('FG9');
        const evidence = screen.getByRole('region', { name: '読んだ値' });
        for (const source of ['図面の文字', '人の答え', 'AI の答え', '仮の値']) {
            expect(evidence).toHaveTextContent(source);
        }
        await selectRow('F9');
        expect(screen.getByRole('region', { name: '読んだ値' })).not.toHaveTextContent('仮の値');
    });

    it('不明の行から対応する問いへ進み、同じ原本・版の回答を保存する', async () => {
        const answer = '幅 600 mm、せい 900 mm';
        const updated = {
            ...sample, 版: revision + 1,
            問い: [{ ...question, 状態: '回答済み', 答え: answer }],
            数: { ...sample.数, 開いている問い: 0 },
        };
        api.saveAnswer.mockResolvedValue(updated);

        render(<ReadingV2View projectId={projectId} />);
        await selectRow('F9');
        await userEvent.click(screen.getByRole('button', { name: /先に答える問い/ }));
        expect(api.getCrop).toHaveBeenLastCalledWith(projectId, 'questions', question.番号, fingerprint, revision);
        expect(screen.getAllByText(question.問いの文).length).toBeGreaterThan(0);
        expect(document.body).toHaveTextContent(/答えると決まる行\s*[：:]?\s*1\s*(?:件|行)/);
        await userEvent.click(screen.getByRole('button', { name: /どれでもない/ }));
        await userEvent.type(screen.getByRole('textbox'), answer);
        await userEvent.click(screen.getByRole('button', { name: /保存/ }));

        await waitFor(() => expect(api.saveAnswer).toHaveBeenCalledExactlyOnceWith(
            projectId, question.番号,
            { fingerprint, revision, fields: { 選んだ: 'どれでもない（入力する）', 文字: answer } },
        ));
    });
});

function refusal(detail: string) {
    return new AxiosError('Unprocessable Entity', 'ERR_BAD_REQUEST', undefined, undefined,
        { status: 422, data: { detail }, statusText: '', headers: {}, config: {} } as never);
}

it('審査の問いは「直す／このままでよい」と理由を保存し、受けない理由は問いを開いたまま示す', async () => {
    const review = { ...question, 番号: 'Q-S4-review', 段: 'S4', 問いの文: '審査の指摘を確かめてください',
        入力の型: 'I6', 候補: ['直す', 'このままでよい'] };
    api.getSummary.mockResolvedValue({ ...sample, 問い: [review] });
    api.saveAnswer.mockRejectedValueOnce(refusal('直す時は訂正した答えの入力が必要です'));
    render(<ReadingV2View projectId={projectId} initialView="questions" />);
    await userEvent.click(await screen.findByRole('button', { name: '直す' }));
    const save = screen.getByRole('button', { name: '回答を保存' });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByRole('textbox', { name: /理由/ }), '梁のせいが図と違う');
    await userEvent.click(save);

    expect(await screen.findByRole('alert')).toHaveTextContent('直す時は訂正した答えの入力が必要です');
    expect(api.saveAnswer).toHaveBeenCalledWith(projectId, 'Q-S4-review',
        { fingerprint, revision, fields: { 選んだ: '直す', 理由: '梁のせいが図と違う' } });
    expect(screen.getByRole('textbox', { name: /理由/ })).toHaveValue('梁のせいが図と違う');
    expect(screen.queryByRole('button', { name: '読み直す' })).toBeNull();

    api.saveAnswer.mockResolvedValueOnce({ ...sample, 版: revision + 1,
        問い: [{ ...review, 状態: '回答済み', 答え: { 選んだ: 'このままでよい', 理由: '梁のせいが図と違う' } }] });
    await userEvent.click(screen.getByRole('button', { name: 'このままでよい' }));
    await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
    expect(await screen.findByText('選んだ: このままでよい')).toBeVisible();
    expect(screen.queryByRole('alert')).toBeNull();
});

it('上流の問いから並べ、未接続の入力には回答欄を出さない', async () => {
    const upstream = { ...question, 番号: 'Q1', 段: 'S1', 問いの文: '建物の高さを確認', 入力の型: 'I1' };
    const late = { ...question, 番号: 'Q10', 段: 'S10', 問いの文: '数量を確認' };
    api.getSummary.mockResolvedValue({ ...sample, 問い: [late, question, upstream] });
    render(<ReadingV2View projectId={projectId} initialView="questions" />);
    const list = await screen.findByRole('list');
    const buttons = within(list).getAllByRole('button');
    expect(buttons.map(b => b.textContent?.split('　')[0])).toEqual(['第 1 段', '第 3 段', '第 10 段']);
    expect(screen.getByText(/この入力の型は未接続/)).toHaveTextContent('I1');
    expect(screen.queryByRole('button', { name: /回答を保存/ })).toBeNull();
    expect(api.saveAnswer).not.toHaveBeenCalled();
});

it.each([
    ['図', null],
    ['頁', { ...question.見せる図, 頁: null }],
    ['範囲', { ...question.見せる図, 範囲_紙pt: null }],
])('%sがない問いは切り出しを要求せず、場所の記録がないことを示す', async (_, place) => {
    api.getSummary.mockResolvedValue({ ...sample, 問い: [{ ...question, 見せる図: place }] });
    render(<ReadingV2View projectId={projectId} initialView="questions" />);
    expect(await screen.findByText('この問いには図の場所の記録がありません')).toBeVisible();
    expect(screen.queryByRole('button', { name: '再試行' })).toBeNull();
    expect(api.getCrop).not.toHaveBeenCalled();
});

it('図のある問いの取得に失敗した時は、同じ図を再試行できる', async () => {
    api.getCrop.mockRejectedValueOnce(new Error('取得失敗'));
    render(<ReadingV2View projectId={projectId} initialView="questions" />);
    await userEvent.click(await screen.findByRole('button', { name: '再試行' }));
    expect(await screen.findByRole('img')).toBeVisible();
    expect(api.getCrop).toHaveBeenCalledTimes(2);
    expect(api.getCrop).toHaveBeenLastCalledWith(projectId, 'questions', question.番号, fingerprint, revision);
});

it('件数を見て区分と状態を組み合わせ、対象から外れた行の詳細と選択を解除する', async () => {
    render(<ReadingV2View projectId={projectId} />);
    await selectRow('F9');
    const category = screen.getByRole('combobox', { name: '区分' });
    const status = screen.getByRole('combobox', { name: '状態' });
    expect(within(status).getByRole('option', { name: '不明（2）' })).toBeVisible();
    await userEvent.selectOptions(status, '不明');
    expect(screen.getByRole('button', { name: 'F9' })).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByRole('button', { name: 'FG9' })).toBeNull();
    const calls = api.getCrop.mock.calls.length;
    await userEvent.selectOptions(category, '種類が未確認');
    expect(screen.queryByRole('button', { name: 'F9' })).toBeNull();
    expect(screen.getByRole('button', { name: 'FP9' })).toHaveAttribute('aria-pressed', 'false');
    expect(screen.queryByRole('region', { name: '読んだ値' })).toBeNull();
    expect(screen.queryByRole('img')).toBeNull();
    await userEvent.selectOptions(category, '');
    expect(screen.getByRole('button', { name: 'F9' })).toHaveAttribute('aria-pressed', 'false');
    expect(api.getCrop).toHaveBeenCalledTimes(calls);
    await selectRow('FP9');
    expect(screen.getByRole('region', { name: '読んだ値' })).toBeVisible();
    await userEvent.selectOptions(status, '確定');
    expect(screen.getByText('条件に合う行はありません')).toBeVisible();
});

it('問いの総数・表示件数・多い段を桁区切りの文で示す', async () => {
    api.getSummary.mockResolvedValue({ ...sample, 数: { ...sample.数, 開いている問い: 1234,
        多すぎる: { 問い: 1250, 段ごとの件数: { S4: { 問い: 1150 } } },
        確認用に抜いた問い: { 残した件数: 77 } } });
    render(<ReadingV2View projectId={projectId} />);
    expect(await screen.findByText('回答待ち 1,234 件')).toBeVisible();
    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('問いが全部で 1,250 件');
    expect(alert).toHaveTextContent('77 件だけ');
    expect(alert).toHaveTextContent('第 4 段 1,150 件');
});

function groupedSample() {
    const text = '見本の幅を確認してください';
    const group = Array.from({ length: 21 }, (_, i) => ({
        ...question, 段: 'S10', 番号: `見本-${i + 1}`, 問いの文: text, 理由: `見本の位置 ${i + 1}`,
    }));
    const early = { ...question, 段: 'S2', 番号: '見本-上流', 問いの文: text };
    return {
        ...sample,
        行: [{ ...sample.行[1], 先に答える問い: [group[20].番号] }],
        問い: [...group, early],
        数: { ...sample.数, 開いている問い: 39, 束ねる前の開いている問い: 39,
            今答えられる問い: 28, 上流の答え待ち: 3, 人に聞く物ではない候補: 8, 判定できなかった問い: 0,
            候補の理由ごとの件数: { '見本の補助線': 5, '見本の注記': 3 },
            問いの文ごとの件数: [
                { 段: 'S10', 問いの文: text, 件数: 27, 一覧に入れた件数: 21 },
                { 段: 'S2', 問いの文: text, 件数: 1, 一覧に入れた件数: 1 },
            ] },
    };
}

it('帯で今の内訳を読み、候補の件数から理由の内訳を開閉する', async () => {
    api.getSummary.mockResolvedValue(groupedSample());
    render(<ReadingV2View projectId={projectId} />);
    expect(await screen.findByText('今答えられる 28 件')).toBeVisible();
    expect(screen.getByText('上流の答え待ち 3 件')).toBeVisible();
    const toggle = screen.getByText('人に聞く物ではない候補 8 件');
    const reasons = screen.getByText('見本の補助線 5 件');
    expect(reasons).not.toBeVisible();
    await userEvent.click(toggle);
    expect(reasons).toBeVisible();
    expect(screen.getByText('見本の注記 3 件')).toBeVisible();
    await userEvent.click(toggle);
    expect(reasons).not.toBeVisible();
});

it('段と問いの文で束ね、全件数と表示件数を保ち、行が指す問いを開いて選ぶ', async () => {
    const summary = groupedSample();
    api.getSummary.mockResolvedValue(summary);
    render(<ReadingV2View projectId={projectId} initialView="questions" />);
    const list = await screen.findByRole('list', { name: '問いの種類' });
    const items = Array.from(list.children);
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent('第 2 段');
    expect(within(items[0] as HTMLElement).getByRole('button')).toHaveTextContent('開いている');
    const heading = within(items[1] as HTMLElement).getByText(/第 10 段.*27 件（うち 21 件を表示）/);
    expect(within(items[1] as HTMLElement).queryByText(/21 番目/)).not.toBeInTheDocument();
    await userEvent.click(heading);
    await userEvent.click(within(items[1] as HTMLElement).getByRole('button', { name: /^2 番目/ }));
    expect(screen.getByText('見本の位置 2')).toBeVisible();
    await userEvent.click(heading);

    await userEvent.click(screen.getByRole('button', { name: /結果の行/ }));
    await userEvent.click(screen.getByRole('button', { name: /先に答える問い/ }));
    const linkedQuestion = screen.getByRole('button', { name: /21 番目/ });
    expect(linkedQuestion).toHaveAttribute('aria-pressed', 'true');
    expect(linkedQuestion).toHaveFocus();
    expect(screen.getByText('見本の位置 21')).toBeVisible();
    expect(api.getCrop).toHaveBeenLastCalledWith(projectId, 'questions', '見本-21', fingerprint, revision);
});

it('集計欄のないまとめは一覧から数え、5件の束を開き、別の文と単独の問いを残す', async () => {
    const { 問い } = groupedSample();
    api.getSummary.mockResolvedValue({ ...sample, 問い: [
        ...問い.slice(0, 5), { ...問い[5], 問いの文: '見本の長さを確認してください' },
    ] });
    render(<ReadingV2View projectId={projectId} initialView="questions" />);
    const list = await screen.findByRole('list', { name: '問いの種類' });
    expect(list.children).toHaveLength(2);
    expect(list.children[0]).toHaveTextContent('5 件（うち 5 件を表示）');
    expect(within(list.children[0] as HTMLElement).getByRole('button', { name: /5 番目/ })).toBeVisible();
    expect(within(list.children[1] as HTMLElement).getByRole('button')).toHaveTextContent('見本の長さ');
    expect(screen.queryByText(/^今答えられる/)).toBeNull();
});

it('保存した読取は回答・流し直し・更新待ちの間に旧版の帳票を渡さない', async () => {
    const ready = { ...sample, 原図: { 図面の番号: 'd1', ファイル名: '見本.pdf' },
        社内帳票: { 取得可能: true, 理由: '社内確認用です。' } };
    const answered = { ...ready, 版: revision + 1, 社内帳票: { 取得可能: false, 理由: '流し直すと帳票を取得できます。' },
        問い: [{ ...question, 状態: '回答済み', 答え: '回答を保存' }] };
    let finish: (summary: Summary) => void = () => {};
    api.saveAnswer.mockResolvedValue(answered);
    api.startRerun.mockResolvedValue({ 状態: '済' });
    api.getSummary.mockReturnValueOnce(new Promise<Summary>(resolve => { finish = resolve; }));
    api.downloadReport.mockResolvedValue(new Blob(['帳票の見本'], { type: 'application/pdf' }));
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
    try {
        render(<ReadingV2View projectId={projectId} initialSummary={ready} savedDrawingId="d1" />);
        const pdf = screen.getByRole('button', { name: 'PDFを取得' });
        await userEvent.click(pdf);
        expect(api.downloadReport).toHaveBeenLastCalledWith(projectId, 'pdf', { fingerprint, revision }, expect.any(AbortSignal));

        await selectRow('F9');
        await userEvent.click(screen.getByRole('button', { name: /^先に答える問い/ }));
        await userEvent.click(screen.getByRole('button', { name: /どれでもない/ }));
        await userEvent.type(screen.getByRole('textbox'), '幅 600 mm、せい 900 mm');
        await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
        expect(await screen.findByText('流し直すと帳票を取得できます。')).toBeVisible();
        expect(pdf).toBeDisabled();

        await userEvent.click(screen.getByRole('button', { name: '答えで流し直す' }));
        expect(api.startRerun).toHaveBeenCalledWith(projectId, { fingerprint, revision: revision + 1 });
        expect(pdf).toBeDisabled();
        expect(api.downloadReport).toHaveBeenCalledTimes(1);

        await act(async () => finish({ ...ready, 版: revision + 2 }));
        expect(pdf).toBeEnabled();
        await userEvent.click(pdf);
        expect(api.downloadReport).toHaveBeenLastCalledWith(projectId, 'pdf', { fingerprint, revision: revision + 2 }, expect.any(AbortSignal));
        expect(click).toHaveBeenCalledTimes(2);
    } finally { click.mockRestore(); }
});
