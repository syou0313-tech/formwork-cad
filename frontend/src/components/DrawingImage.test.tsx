import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { DrawingImage, SETTLE_MS } from './DrawingImage';

let shown = 700;
const fine = () => document.querySelector<HTMLImageElement>('[data-drawing-level]');
const props = { src: '/a/image?source_sha256=x', alt: '原図', viewKey: 1, onLoad: vi.fn(), onError: vi.fn() };
const settle = () => act(() => { vi.advanceTimersByTime(SETTLE_MS + 1); });
const load = () => {
    const image = screen.getByAltText('原図');
    Object.defineProperty(image, 'naturalWidth', { value: 1800, configurable: true });
    Object.defineProperty(image, 'naturalHeight', { value: 1272, configurable: true });
    fireEvent.load(image);
};
beforeEach(() => {
    vi.useFakeTimers();
    shown = 700;
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(() => ({ width: shown, height: shown * 0.7 }) as DOMRect);
});
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

it('全体の表示では 1 段目だけを読む', () => {
    render(<DrawingImage {...props} />); load(); settle();
    expect(screen.getByAltText('原図')).toHaveAttribute('src', props.src);
    expect(fine()).toBeNull();
    expect(props.onLoad).toHaveBeenCalled();
});

it('寄って止まったら合う段を読み、読めてから重ね、戻したら外す', () => {
    const ui = render(<DrawingImage {...props} />); load(); settle();
    shown = 9000; ui.rerender(<DrawingImage {...props} viewKey={12} />);
    expect(fine()).toBeNull();                                   // 拡大の途中では取りに行かない
    settle();
    expect(fine()).toHaveAttribute('src', '/a/image?source_sha256=x&level=3');
    expect(fine()).toHaveStyle({ visibility: 'hidden' });        // 読めるまでは 1 段目が見えている
    fireEvent.load(fine()!);
    expect(fine()).toHaveStyle({ visibility: 'visible' });
    shown = 2400; ui.rerender(<DrawingImage {...props} viewKey={3} />); settle();
    expect(fine()).toHaveAttribute('data-drawing-level', '2');
    expect(fine()).toHaveStyle({ visibility: 'hidden' });
    shown = 700; ui.rerender(<DrawingImage {...props} viewKey={1} />); settle();
    expect(fine()).toBeNull();
});

it('続けて拡大している間は、途中の段を取りに行かない', () => {
    const ui = render(<DrawingImage {...props} />); load(); settle();
    for (const [key, width] of [[2, 2400], [3, 4000], [4, 9000]]) {
        shown = width; ui.rerender(<DrawingImage {...props} viewKey={key} />);
        act(() => { vi.advanceTimersByTime(SETTLE_MS / 2); });
        expect(fine()).toBeNull();
    }
    settle();
    expect(fine()).toHaveAttribute('data-drawing-level', '3');
});

it('細かい段が読めなくても失敗にせず、1 段目を見せ続ける', () => {
    const onError = vi.fn();
    shown = 9000; render(<DrawingImage {...props} onError={onError} />); load(); settle();
    fireEvent.error(fine()!);
    expect(onError).not.toHaveBeenCalled();
    expect(fine()).toHaveStyle({ visibility: 'hidden' });
    expect(screen.getByAltText('原図')).toBeVisible();
});

it('図面が変わったら、前の図面の細かい段を残さない', () => {
    shown = 9000;
    const ui = render(<DrawingImage {...props} />); load(); settle(); fireEvent.load(fine()!);
    ui.rerender(<DrawingImage {...props} src="/b/image" />);
    expect(fine()).toBeNull();
    expect(screen.getByAltText('原図')).toHaveAttribute('src', '/b/image');
});

it('画面の大きさが変わったら選び直す', () => {
    render(<DrawingImage {...props} />); load(); settle();
    shown = 2400; act(() => { window.dispatchEvent(new Event('resize')); }); settle();
    expect(fine()).toHaveAttribute('data-drawing-level', '2');
});
