import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ReadingDrawing } from './ReadingDrawing';
afterEach(cleanup);
const props = { imageUrl: '/a?sha=a', overlay: { source: 'members' as const, x_scale: 1, x_offset: 0, y_scale: 1, y_offset: 0 }, marks: [], missing: [], onSelectMember: vi.fn() };
it('resets natural dimensions, zoom, drag and overlays when source URL changes', () => {
    const ui = render(<ReadingDrawing {...props} />); const old = screen.getByAltText('原図');
    Object.defineProperty(old, 'naturalWidth', { value: 100 }); Object.defineProperty(old, 'naturalHeight', { value: 200 }); fireEvent.load(old);
    expect(screen.getByLabelText('部材の枠')).toBeVisible(); fireEvent.wheel(old, { deltaY: -1, clientX: 20, clientY: 20 });
    ui.rerender(<ReadingDrawing {...props} imageUrl="/b?sha=b" />);
    expect(screen.queryByLabelText('部材の枠')).toBeNull(); expect(screen.getByAltText('原図').parentElement).toHaveStyle({ transform: 'translate(0px, 0px)' });
    fireEvent.load(old); expect(screen.queryByLabelText('部材の枠')).toBeNull();
});
it('hides overlays on image failure and recovers with a new source', () => {
    const ui = render(<ReadingDrawing {...props} />); fireEvent.error(screen.getByAltText('原図')); expect(screen.getByRole('alert')).toHaveTextContent('原図を読み込めませんでした'); expect(screen.queryByLabelText('部材の枠')).toBeNull();
    ui.rerender(<ReadingDrawing {...props} imageUrl="/a?sha=new" />); expect(screen.queryByRole('alert')).toBeNull(); expect(screen.getByAltText('原図')).toHaveAttribute('src', '/a?sha=new');
});
it('shows that the drawing is loading until its size is known', () => {
    render(<ReadingDrawing {...props} />); expect(screen.getByRole('status')).toHaveTextContent('図面を読み込んでいます');
    fireEvent.load(screen.getByAltText('原図')); expect(screen.queryByRole('status')).toBeNull();
});
