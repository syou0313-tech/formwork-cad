import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { ReadingDrawing } from './ReadingDrawing';
afterEach(cleanup);
const props = { imageUrl: '/local-source?hash=a', overlay: null, marks: [], missing: [], onSelectMember: vi.fn() };

it('reports source loading, success, failure and removal without preserving old success', () => {
    const status = vi.fn();
    const ui = render(<ReadingDrawing {...props} onImageStateChange={status} />);
    expect(status).toHaveBeenLastCalledWith('loading');
    const image = screen.getByAltText('原図');
    Object.defineProperty(image, 'naturalWidth', { value: 100 });
    Object.defineProperty(image, 'naturalHeight', { value: 200 });
    fireEvent.load(image);
    expect(status).toHaveBeenLastCalledWith('loaded');
    fireEvent.error(screen.getByAltText('原図'));
    expect(status).toHaveBeenLastCalledWith('failed');
    ui.rerender(<ReadingDrawing {...props} imageUrl={null} onImageStateChange={status} />);
    expect(status).toHaveBeenLastCalledWith('unavailable');
});

it('rejects old-image success after a new image starts loading', () => {
    const status = vi.fn();
    const ui = render(<ReadingDrawing {...props} onImageStateChange={status} />);
    const old = screen.getByAltText('原図');
    Object.defineProperty(old, 'naturalWidth', { value: 100 });
    Object.defineProperty(old, 'naturalHeight', { value: 200 });
    fireEvent.load(old);
    ui.rerender(<ReadingDrawing {...props} imageUrl="/new-source?hash=b" onImageStateChange={status} />);
    expect(status).toHaveBeenLastCalledWith('loading');
    fireEvent.load(old);
    expect(status).toHaveBeenLastCalledWith('loading');
});
