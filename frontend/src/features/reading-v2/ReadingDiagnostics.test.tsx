import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ReadingV2View } from './ReadingV2View';
import sample from './表示用のまとめ-見本.json';

const api = vi.hoisted(() => ({
    getSummary: vi.fn(),
    getCrop: vi.fn(),
    getRerun: vi.fn(),
}));
vi.mock('./readingV2ViewApi', () => ({ readingV2ViewApi: api }));

const projectId = 'test-project';
const fingerprint = sample.原本の指紋;
const revision = sample.版;
const question = sample.問い[0];

beforeEach(() => {
    vi.resetAllMocks();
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

it('行になる前の見落としを同じ理由で束ね、一覧にある質問から原図を開く', async () => {
    const diagnosis = { 項目: '引き渡し未確認', 段: 'S4', 理由: '拾った符号を照合できませんでした。',
        次の操作: '伏図と部材リストで符号を照合してください。' };
    const second = { ...question, 番号: '見本の別の質問', 見せる図: { ...question.見せる図, 頁: 2 } };
    api.getSummary.mockResolvedValue({ ...sample, 問い: [question, second], 数: { ...sample.数,
        行のない読取診断: [
            { ...diagnosis, 件数: 1200, 問いの番号: question.番号 },
            { ...diagnosis, 件数: 39, 問いの番号: '一覧に載っていない質問' },
            { ...diagnosis, 件数: 1, 問いの番号: second.番号 },
        ] } });
    render(<ReadingV2View projectId={projectId} initialView="diagnoses" />);

    const list = await screen.findByRole('region', { name: '結果の行になる前の確認' });
    expect(within(list).getAllByRole('button')).toHaveLength(1);
    expect(within(list).getByRole('button')).toHaveTextContent('1,240 件');
    const details = screen.getByRole('region', { name: '読取の確認内容' });
    expect(details).toHaveTextContent(diagnosis.理由);
    expect(details).toHaveTextContent(diagnosis.次の操作);
    const links = within(details).getAllByRole('button', { name: /^質問を開く/ });
    expect(links).toHaveLength(1);
    expect(within(details).getByText('2 件目を開く（2頁）')).not.toBeVisible();
    expect(api.getCrop).not.toHaveBeenCalled();
    fireEvent.click(within(details).getByText('同じ質問がほかに 1 件'));
    const secondLink = within(details).getByRole('button', { name: '2 件目を開く（2頁）' });
    expect(secondLink).toBeVisible();
    fireEvent.click(secondLink);
    expect(await screen.findByRole('img', { name: /原図/ })).toBeVisible();
    expect(api.getCrop).toHaveBeenLastCalledWith(projectId, 'questions', second.番号, fingerprint, revision);
});

it('部材の同じ未確認項目を一つに束ね、区分の絞り込みにかかわらず対象行と原図を開く', async () => {
    const diagnosis = { 項目: '断面', 段: 'S4', 理由: '採用できる断面が見つかりません。',
        次の操作: '断面リストで幅とせいを確認してください。' };
    api.getSummary.mockResolvedValue({ ...sample, 行: sample.行.map((row, i) =>
        i < 2 ? { ...row, 読取診断: [diagnosis] } : row), 数: { ...sample.数, 読取診断のある行: 2 } });
    render(<ReadingV2View projectId={projectId} />);

    fireEvent.change(await screen.findByRole('combobox', { name: '状態' }), { target: { value: '確定' } });
    fireEvent.click(screen.getByRole('button', { name: '読取の確認' }));
    const list = screen.getByRole('region', { name: '結果行の未確認項目' });
    expect(within(list).getAllByRole('button')).toHaveLength(1);
    expect(within(list).getByRole('button')).toHaveTextContent('2 行');
    fireEvent.click(screen.getByRole('button', { name: /結果と原図を見る F9/ }));
    expect(screen.getByRole('button', { name: 'F9' })).toHaveFocus();
    expect(screen.getByRole('combobox', { name: '状態' })).toHaveValue('');
    expect(screen.getByRole('region', { name: '読取の確認' })).toHaveTextContent(diagnosis.次の操作);
    expect(api.getCrop).toHaveBeenLastCalledWith(projectId, 'rows', sample.行[1].番号, fingerprint, revision);
    fireEvent.click(screen.getByRole('button', { name: /^先に答える問い/ }));
    expect(api.getCrop).toHaveBeenLastCalledWith(projectId, 'questions', question.番号, fingerprint, revision);
});

it('古い版の集計を表示し、位置のない行は原図を取得しない', async () => {
    api.getSummary.mockResolvedValue({ ...sample, 行: [{ ...sample.行[0], 場所: null }], 数: { ...sample.数,
        AI判定の内訳: { S4: { 再生記録なし: 3 } }, 部材ごとの未確認項目の件数: { 種類: 2 } } });
    render(<ReadingV2View projectId={projectId} initialView="diagnoses" />);

    expect(await screen.findByText(/箇所ごとの読取診断がありません/)).toBeVisible();
    fireEvent.click(screen.getByText('AI判定の内訳'));
    expect(screen.getByText(/再生記録なし\s+3 件/)).toBeVisible();
    fireEvent.click(screen.getByText('数量候補の未確認項目の内訳'));
    expect(screen.getByText(/種類\s+2 件/)).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: /結果の行/ }));
    expect(screen.getByText('この行には図の場所の記録がありません')).toBeVisible();
    expect(api.getCrop).not.toHaveBeenCalled();
});

it('結果行の診断と、行にならなかった数量候補を含む項目別の件数を両方開ける', async () => {
    const diagnosis = { 項目: '高さ', 段: 'S7', 理由: '高さが未確認です。', 次の操作: '断面図で確かめてください。' };
    api.getSummary.mockResolvedValue({ ...sample, 行: [{ ...sample.行[0], 読取診断: [diagnosis] }], 数: { ...sample.数,
        読取診断のある行: 1, 部材ごとの未確認項目の件数: { 符号: 95, 種類: 76 } } });
    render(<ReadingV2View projectId={projectId} initialView="diagnoses" />);

    const rows = await screen.findByRole('region', { name: '結果行の未確認項目' });
    expect(within(rows).getByRole('heading')).toHaveTextContent('1 行');
    fireEvent.click(screen.getByText('数量候補の未確認項目の内訳'));
    expect(screen.getByText(/符号\s+95 件/)).toBeVisible();
    expect(screen.getByText(/種類\s+76 件/)).toBeVisible();
    expect(screen.getByText(/同じ候補に複数の未確認項目がある場合は、項目ごとに数えます/)).toBeVisible();
});

it('件数にかかわらず通り芯の確認を先に開く', async () => {
    const axes = { 項目: '通り芯の確認', 段: 'S2', 件数: 1, 理由: '通り芯か未確認の線があります。',
        次の操作: '原図で通り芯か確かめてください。', 問いの番号: question.番号 };
    api.getSummary.mockResolvedValue({ ...sample, 数: { ...sample.数, 行のない読取診断: [
        { 項目: '部材と結べない符号', 段: 'S4', 件数: 200, 理由: '符号の引き渡しを確認できません。', 次の操作: '符号を照合してください。' },
        axes,
    ] } });
    render(<ReadingV2View projectId={projectId} initialView="diagnoses" />);

    const list = await screen.findByRole('region', { name: '結果の行になる前の確認' });
    const [first] = within(list).getAllByRole('button');
    expect(first).toHaveTextContent('通り芯の確認');
    expect(first).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('region', { name: '読取の確認内容' })).toHaveTextContent(axes.次の操作);
});

it('行や質問がない記録は重複しない頁と符号だけを示し、別の原図や行を開かない', async () => {
    const diagnosis = { 項目: '部材と結べない符号', 段: 'S4', 理由: '符号の引き渡しを確認できません。',
        次の操作: '指定された頁で部材リストと符号を照合してください。', 件数: 13,
        対応箇所の例: [{ 頁: 3, 符号: '見本1' }, { 頁: 3, 符号: '見本1' }, { 頁: 4, 符号: '見本1' }] };
    api.getSummary.mockResolvedValue({ ...sample, 数: { ...sample.数, 行のない読取診断: [diagnosis] } });
    render(<ReadingV2View projectId={projectId} initialView="diagnoses" />);

    const examples = await screen.findByRole('region', { name: '質問が掲載されていない箇所の例' });
    expect(within(examples).getAllByRole('listitem').map(item => item.textContent)).toEqual(['3頁　符号 見本1', '4頁　符号 見本1']);
    const details = screen.getByRole('region', { name: '読取の確認内容' });
    expect(details).toHaveTextContent('13 件');
    expect(within(details).queryByRole('button')).toBeNull();
    expect(api.getCrop).not.toHaveBeenCalled();
});

it('頁の役目の確認で符号のない頁を重複せず、頁番号だけで示す', async () => {
    const diagnosis = { 項目: '頁の行き先', 段: 'S1', 理由: '役目も確認の問いもありません。',
        次の操作: '該当頁の表題欄を確認してください。', 件数: 2,
        対応箇所の例: [{ 頁: 7 }, { 頁: 7 }, { 頁: 9 }] };
    api.getSummary.mockResolvedValue({ ...sample, 数: { ...sample.数, 行のない読取診断: [diagnosis] } });
    render(<ReadingV2View projectId={projectId} initialView="diagnoses" />);

    const examples = await screen.findByRole('region', { name: '質問が掲載されていない箇所の例' });
    expect(within(examples).getAllByRole('listitem').map(item => item.textContent)).toEqual(['7頁', '9頁']);
    expect(api.getCrop).not.toHaveBeenCalled();
});
