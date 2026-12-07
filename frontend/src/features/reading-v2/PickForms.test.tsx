import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { QuestionDetails } from './QuestionDetails';
import { paperOf, pixelOf, type AnswerField, type CropFrame, type PointMaterial, type Question } from './readingV2ViewApi';

// 切り出しは紙の (80, 80)-(180, 160)。長い辺を 1000 画素にする倍率は 10 画素/pt。画面には半分の大きさで出る。
const frame: CropFrame = { box_pt: [80, 80, 180, 160], scale_px_per_pt: 10, origin_px: [800, 800], size_px: [1000, 800] };
const SHOWN = { width: 500, height: 400, left: 0, top: 0 };

const base: Question = {
    番号: 'Q-pick', 段: 'S5', 問いの文: '図で指してください', 理由: '理由', 入力の型: 'I2',
    候補: [], 答えると決まる行: [], 状態: '開いている', 答え: null,
    見せる図: { 頁: 1, 範囲_紙pt: [80, 80, 180, 160], 印: [] },
};
const loadCrop = () => Promise.resolve({ blob: new Blob(['png'], { type: 'image/png' }), frame });

beforeEach(() => {
    vi.stubGlobal('URL', class extends URL {
        static createObjectURL = () => 'blob:pick-crop';
        static revokeObjectURL = vi.fn();
    });
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

function show(field: AnswerField, onSave = vi.fn().mockResolvedValue(null)) {
    render(<QuestionDetails question={{ ...base, 答える欄: field }} busy={false} onSave={onSave} loadCrop={loadCrop} />);
    return onSave;
}

async function clickPaper(name: RegExp, x: number, y: number) {
    const image = await screen.findByRole('img', { name });
    image.getBoundingClientRect = () => ({ ...SHOWN, right: SHOWN.width, bottom: SHOWN.height, x: 0, y: 0, toJSON: () => '' });
    // 画面の 1 点は切り出しの 2 画素。紙の pt から画面の位置を同じ式で作る。
    const [u, v] = pixelOf(frame, [x, y]);
    fireEvent.click(image, { clientX: u / 2, clientY: v / 2 });
}

it('画素と紙の pt の換算は往復で元に戻る', () => {
    for (const point of [[80, 80], [180, 160], [123.4, 99.9]]) {
        expect(paperOf(frame, pixelOf(frame, point))).toEqual(point.map(v => expect.closeTo(v, 9)));
    }
    expect(pixelOf(frame, [80, 80])).toEqual([0, 0]);
    expect(paperOf(frame, [1000, 800])).toEqual([180, 160]);
});

const pointMaterial: PointMaterial = {
    図の範囲_紙pt: [0, 0, 400, 400], 縮尺_mm_per_紙pt: 100, 交点_紙pt: [[100, 100]], 交点の許容_mm: 20,
    交点の確認_mm: 600, 交点の外: false, 四角_紙pt: [],
};
const pointField: AnswerField = { 種類: '図の点', 材料: pointMaterial };

it('交点を指す問いは、交点の近くを押すと交点の紙の位置で送る', async () => {
    const onSave = show(pointField);
    await clickPaper(/位置を指す/, 100.6, 100.4);
    await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
    expect(onSave).toHaveBeenCalledWith({ fields: { 点_紙pt: [100, 100] } });
});

it('交点を指す問いで交点から外れた点は送れない', async () => {
    const onSave = show(pointField);
    await clickPaper(/位置を指す/, 140, 130);
    expect(screen.getByText(/通り芯の交点を指してください/)).toBeVisible();
    expect(screen.getByRole('button', { name: '回答を保存' })).toBeDisabled();
    expect(onSave).not.toHaveBeenCalled();
});

it('交点の外も指せる問いは、遠い点を確かめてから送る', async () => {
    const onSave = show({ 種類: '図の点', 材料: { ...pointMaterial, 交点の外: true } });
    await clickPaper(/位置を指す/, 140, 130);
    expect(screen.getByText(/5,000 mm 離れた位置です/)).toBeVisible();
    expect(screen.getByRole('button', { name: '回答を保存' })).toBeDisabled();
    await userEvent.click(screen.getByRole('checkbox'));
    await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
    const sent = onSave.mock.calls[0][0].fields;
    expect(sent.確かめた).toBe('はい');
    expect(sent.点_紙pt).toEqual([expect.closeTo(140, 1), expect.closeTo(130, 1)]);
});

it('足りない線は両端を図で指し、種類と原線を選んで送る', async () => {
    const onSave = show({ 種類: '足りない線', 材料: {
        図の範囲_紙pt: [0, 0, 400, 400], 縮尺_mm_per_紙pt: 10, 足りない辺_紙pt: [[100, 90], [100, 150]],
        原線の候補: [3, 7], 種類の候補: ['独立基礎', '杭'],
    } });
    await clickPaper(/両端を指す/, 100.5, 150.3);
    await clickPaper(/両端を指す/, 99.6, 90.2);
    expect(screen.getByText(/指した端 2 \/ 2/)).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: '杭' }));
    expect(screen.getByRole('button', { name: '回答を保存' })).toBeDisabled();
    await userEvent.selectOptions(screen.getByRole('combobox'), '7');
    await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
    expect(onSave).toHaveBeenCalledWith({ fields: { 選んだ: '杭', 原線: '7', 辺_紙pt: [[100, 150], [100, 90]] } });
});

it('外周は角を順に指し、周長を入れて送る。保存できない理由は欄の下に出す', async () => {
    const onSave = vi.fn().mockResolvedValue('周長は mm で入力してください');
    show({ 種類: '外周', 材料: {
        図の範囲_紙pt: [0, 0, 400, 400], 縮尺_mm_per_紙pt: 10, 周長の目安_mm: 1600, 周長の許容_mm: 20,
        頂点: [[90, 90], [130, 90], [130, 130], [90, 130]].map(p => ({ 紙pt: p, mm: p.map(v => v * 10) })),
    } }, onSave);
    for (const [x, y] of [[90.4, 90.2], [130, 90], [150, 140]]) await clickPaper(/曲がり角/, x, y);
    // 印から外れた所は外周に足さない（段は角を寸法の端と突き合わせるので、外れた角は受けない）。
    expect(screen.getByRole('alert')).toHaveTextContent('印の付いた頂点を押してください');
    expect(screen.getByText(/^指した角/)).toHaveTextContent(/指した角 2 点/);
    await clickPaper(/曲がり角/, 129.7, 130.4);
    expect(screen.queryByRole('alert')).toBeNull();
    // キーボードでも頂点の一覧から足せる。
    await userEvent.click(screen.getByRole('button', { name: '頂点 4（900, 1,300 mm）を足す' }));
    expect(screen.getByText(/^指した角/)).toHaveTextContent(/指した角 4 点\s指した外周の長さ 約 1,600 mm/);
    await userEvent.type(screen.getByLabelText(/通り芯の寸法の和/), '1.6');
    await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
    expect(onSave).toHaveBeenCalledWith({ fields: {
        外周_紙pt: [[90, 90], [130, 90], [130, 130], [90, 130]], 周長_mm: '1.6' } });
    await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('周長は mm で入力してください'));
});

it('切り出しの換算を受け取れない時は指せないことを知らせる', async () => {
    render(<QuestionDetails question={{ ...base, 答える欄: pointField }} busy={false} onSave={vi.fn()}
        loadCrop={() => Promise.resolve({ blob: new Blob(['png']), frame: null })} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('図の位置の対応を受け取れませんでした');
    expect(screen.getByRole('button', { name: '回答を保存' })).toBeDisabled();
});

it('交点のボタンは通りの名前で、切り出しの中の交点を先に並べ、外の交点にはその旨を添える', async () => {
    const onSave = show({ 種類: '図の点', 材料: { ...pointMaterial, 交点_紙pt: [[300, 300], [170, 150], [100, 100]],
        交点の名前: ['X9-Y9', 'X3-Y2', 'X1-Y1'] } });
    await screen.findByRole('img', { name: /位置を指す/ });
    const names = screen.getAllByRole('button', { name: /^交点/ }).map(button => button.textContent);
    expect(names).toEqual(['交点 X1-Y1 を指す', '交点 X3-Y2 を指す', '交点 X9-Y9 を指す（切り出しの外）']);
    await userEvent.click(screen.getByRole('button', { name: '交点 X3-Y2 を指す' }));
    await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
    expect(onSave).toHaveBeenCalledWith({ fields: { 点_紙pt: [170, 150] } });
});
