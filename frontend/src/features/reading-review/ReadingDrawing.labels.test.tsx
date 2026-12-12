/**
 * 原図の上の「部材になっていない符号」の印（2026-11-11）
 *
 * 固定する仕様:
 *   - 渡された項目だけに印を出す。印の色と説明は、表で選んでいる表示（決めるもの・鉄骨・対象外にしたもの）で変える
 *   - 表で選んだ符号の位置は、目立つ印にして後に描き（重なっても上に出る）、そこへ寄せる
 *   - 選んだ位置が印の中に無い時は、動かさない
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { MissingSymbol } from '@/services/api';
import { ReadingDrawing } from './ReadingDrawing';
import { positionKey } from './unplacedSymbols';

const overlay = { source: 'members' as const, x_scale: 1, x_offset: 0, y_scale: 1, y_offset: 0 };
function label(symbol: string, page_x: number, page_y = 0.21): MissingSymbol {
    return {
        symbol, type: 'GIR', type_source: 'schedule', x: page_x * 20, y: 2,
        bbox_2d: [page_x - 0.01, page_y - 0.01, page_x + 0.01, page_y + 0.01], page_x, page_y,
        sample_member_id: null, reason: 'NOT_READ', reason_text: '近くに同じ符号の部材がありません', schedule_types: [],
    };
}
const LABELS = [label('G1A', 0.11), label('G1A', 0.51), label('CS20', 0.4, 0.6)];
const props = { imageUrl: '/a?sha=a', overlay, marks: [], onSelectMember: vi.fn() };

/** 原図を読み込んだことにする（幅 100・高さ 200 の図面） */
function loadImage() {
    const image = screen.getByAltText('原図');
    Object.defineProperty(image, 'naturalWidth', { value: 100, configurable: true });
    Object.defineProperty(image, 'naturalHeight', { value: 200, configurable: true });
    fireEvent.load(image);
}
const labelMarks = () => Array.from(document.querySelectorAll('rect[data-label-mark]'));
const describeMark = (mark: Element) => [mark.getAttribute('data-label-mark'), mark.querySelector('title')?.textContent];
const viewTransform = () => (screen.getByAltText('原図').parentElement as HTMLElement).style.transform;

it('部材の重ね合わせが無くても取込元の有効な読取範囲を表示し、全体と切り替えられる', () => {
    render(<ReadingDrawing {...props} missing={[]} overlay={null} regions={[[0.2, 0.3, 0.4, 0.6], [1, 0, 0, 1]]} />);
    loadImage();
    const target = viewTransform();
    expect(target).not.toBe('translate(0px, 0px)');
    expect(screen.getByLabelText('選択した取込元の読取範囲').querySelectorAll('rect')).toHaveLength(1);
    fireEvent.click(screen.getByText('全体'));
    expect(viewTransform()).toBe('translate(0px, 0px)');
    fireEvent.click(screen.getByText('読取範囲'));
    expect(viewTransform()).toBe(target);
});

// jsdom は要素の大きさを持たない。原図の枠を 幅 400・高さ 800 として、寄せ方を確かめる
const clientWidth = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'clientWidth');
const clientHeight = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'clientHeight');
beforeEach(() => {
    Object.defineProperty(HTMLElement.prototype, 'clientWidth', { configurable: true, get: () => 400 });
    Object.defineProperty(HTMLElement.prototype, 'clientHeight', { configurable: true, get: () => 800 });
});
afterEach(() => {
    cleanup();
    if (clientWidth) Object.defineProperty(HTMLElement.prototype, 'clientWidth', clientWidth);
    if (clientHeight) Object.defineProperty(HTMLElement.prototype, 'clientHeight', clientHeight);
});

it('渡された項目に印を出す。既定は「決めるもの」の印（部材になっていない符号）', () => {
    render(<ReadingDrawing {...props} missing={LABELS} />);
    loadImage();
    expect(labelMarks().map(describeMark)).toEqual([
        ['decide', '部材になっていない符号: G1A'],
        ['decide', '部材になっていない符号: G1A'],
        ['decide', '部材になっていない符号: CS20'],
    ]);
    // 印は、符号の文字の範囲（頁に対する割合）を少し広げた枠
    const first = labelMarks()[0];
    expect(Number(first.getAttribute('x'))).toBeCloseTo(0.096, 5);
    expect(Number(first.getAttribute('y'))).toBeCloseTo(0.197, 5);
    expect(Number(first.getAttribute('width'))).toBeCloseTo(0.028, 5);
    expect(Number(first.getAttribute('height'))).toBeCloseTo(0.026, 5);
    expect(first).toHaveAttribute('stroke', '#dc2626');
    // 選んだ符号が無ければ、原図は動かさない
    expect(viewTransform()).toBe('translate(0px, 0px)');
});

it('印の色と説明は、表で選んでいる表示で変える（鉄骨・対象外にしたものは目立たない色）', () => {
    const ui = render(<ReadingDrawing {...props} missing={LABELS.slice(0, 1)} missingKind="steel" />);
    loadImage();
    expect(labelMarks().map(describeMark)).toEqual([['steel', '鉄骨の符号（型枠の対象外）: G1A']]);
    expect(labelMarks()[0]).toHaveAttribute('stroke', '#475569');
    expect(labelMarks()[0]).not.toHaveAttribute('stroke-dasharray');

    ui.rerender(<ReadingDrawing {...props} missing={LABELS.slice(0, 1)} missingKind="dismissed" />);
    expect(labelMarks().map(describeMark)).toEqual([['dismissed', '対象外にした符号: G1A']]);
    expect(labelMarks()[0]).toHaveAttribute('stroke-dasharray', '4 3');

    ui.rerender(<ReadingDrawing {...props} missing={[]} missingKind="dismissed" />);
    expect(labelMarks()).toHaveLength(0);
});

it('表で選んだ符号の位置は、目立つ印にして後に描き、そこへ寄せる', () => {
    const ui = render(<ReadingDrawing {...props} missing={LABELS} />);
    loadImage();
    ui.rerender(<ReadingDrawing {...props} missing={LABELS} focusedMissing={[positionKey(LABELS[1])]} />);

    // 選んだ印（2 つ目の G1A）は最後に描く
    expect(labelMarks().map(describeMark)).toEqual([
        ['decide', '部材になっていない符号: G1A'],
        ['decide', '部材になっていない符号: CS20'],
        ['focused', '部材になっていない符号: G1A'],
    ]);
    const focused = labelMarks()[2];
    expect(Number(focused.getAttribute('x'))).toBeCloseTo(0.496, 5);
    expect(focused).toHaveAttribute('stroke', '#b45309');
    expect(focused).toHaveAttribute('stroke-width', '3.5');
    // 枠 400×800・図面 100×200 → 全体表示は 4 倍。1 か所なら最大（12 倍）まで寄り、印の中心（0.51, 0.21）が枠の中心に来る
    expect(viewTransform()).toBe('translate(-2248px, -1616px)');

    // 同じ符号の 2 か所を選ぶと、両方が収まるように寄せる（中心は 2 つの間）
    ui.rerender(<ReadingDrawing {...props} missing={LABELS} focusedMissing={LABELS.slice(0, 2).map(positionKey)} />);
    expect(labelMarks().map(mark => mark.getAttribute('data-label-mark'))).toEqual(['decide', 'focused', 'focused']);
    // 幅 0.42 の範囲 → 400 / (0.42 × 100 × 4 × 1.6) ≒ 1.488 倍。中心 x=0.31, y=0.21
    const zoom = 400 / (0.42 * 100 * 4 * 1.6);
    const [x, y] = /translate\((-?[\d.]+)px, (-?[\d.]+)px\)/.exec(viewTransform())!.slice(1).map(Number);
    expect(x).toBeCloseTo(200 - 0.31 * 100 * 4 * zoom, 3);
    expect(y).toBeCloseTo(400 - 0.21 * 200 * 4 * zoom, 3);
});

it('選んだ位置が印の中に無い時（別の表示の符号など）は、目立たせず、原図も動かさない', () => {
    render(<ReadingDrawing {...props} missing={LABELS} focusedMissing={['SG1@0.7,0.9']} />);
    loadImage();
    expect(labelMarks().map(mark => mark.getAttribute('data-label-mark'))).toEqual(['decide', 'decide', 'decide']);
    expect(viewTransform()).toBe('translate(0px, 0px)');
});

it('先に符号を選んでから原図が読み込まれた時も、読み込んだ後に寄せる', () => {
    render(<ReadingDrawing {...props} missing={LABELS} focusedMissing={[positionKey(LABELS[1])]} />);
    expect(viewTransform()).toBe('translate(0px, 0px)');
    loadImage();
    expect(viewTransform()).toBe('translate(-2248px, -1616px)');
});
