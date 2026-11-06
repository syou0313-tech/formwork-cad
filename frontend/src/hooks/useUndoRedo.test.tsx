import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render } from '@testing-library/react';

const mocks = vi.hoisted(() => ({ undo: vi.fn(), redo: vi.fn(), hasPendingSaves: false }));
vi.mock('@/store/useProjectStore', () => {
    const state = { undoMemberEdit: mocks.undo, redoMemberEdit: mocks.redo };
    const useProjectStore = (selector: (s: typeof state) => unknown) => selector(state);
    useProjectStore.getState = () => ({ ...state, hasPendingSaves: mocks.hasPendingSaves });
    return { useProjectStore };
});

import { useUndoRedo, useUnsavedGuard } from './useUndoRedo';

const Harness = () => {
    useUndoRedo();
    useUnsavedGuard();
    return (
        <div>
            <input data-testid="text" />
            <input data-testid="selected" data-mode="select" />
            <input data-testid="editing" data-mode="edit" />
            <input data-testid="check" type="checkbox" />
            <textarea data-testid="area" />
            <select data-testid="select" />
            <div data-testid="rich" contentEditable suppressContentEditableWarning />
            <button data-testid="button" />
        </div>
    );
};

beforeEach(() => { vi.clearAllMocks(); mocks.hasPendingSaves = false; });
afterEach(cleanup);

describe('取り消しのキー', () => {
    it.each([
        ['aria-modal', { 'aria-modal': true }],
        ['画面全体を覆うモーダル', { className: 'fixed inset-0' }],
    ])('%s が開いている間は効かない', (_label, attrs) => {
        const { getByTestId } = render(<><Harness /><div {...attrs} /></>);
        const notPrevented = fireEvent.keyDown(getByTestId('check'), { key: 'z', ctrlKey: true });
        expect(notPrevented).toBe(false);
        fireEvent.keyDown(document.body, { key: 'y', ctrlKey: true });
        // 文字の入力欄の中の取り消しはモーダルでもその欄のもの
        expect(fireEvent.keyDown(getByTestId('text'), { key: 'z', ctrlKey: true })).toBe(true);
        expect(mocks.undo).not.toHaveBeenCalled();
        expect(mocks.redo).not.toHaveBeenCalled();
    });

    it('隠れている・操作を通す覆いは開いている扱いにしない', () => {
        const { getByTestId } = render(<><Harness />
            <div className="fixed inset-0" style={{ display: 'none' }} />
            <div className="fixed inset-0" style={{ pointerEvents: 'none' }} /></>);
        fireEvent.keyDown(getByTestId('button'), { key: 'z', ctrlKey: true });
        expect(mocks.undo).toHaveBeenCalledOnce();
    });

    it.each(['text', 'editing', 'area', 'select', 'rich'])('%s の Ctrl+Z を奪わない（preventDefault しない）', id => {
        const { getByTestId } = render(<Harness />);
        const notPrevented = fireEvent.keyDown(getByTestId(id), { key: 'z', ctrlKey: true });
        expect(notPrevented).toBe(true);
        expect(mocks.undo).not.toHaveBeenCalled();
    });

    it.each(['selected', 'check', 'button'])('%s では取り消しになる（表のセルは選択中も入力欄にフォーカスがある）', id => {
        const { getByTestId } = render(<Harness />);
        const notPrevented = fireEvent.keyDown(getByTestId(id), { key: 'z', ctrlKey: true });
        expect(notPrevented).toBe(false);
        expect(mocks.undo).toHaveBeenCalledOnce();
    });

    it('Command+Z と大文字の Z（Shift）が効く', () => {
        const { getByTestId } = render(<Harness />);
        fireEvent.keyDown(getByTestId('button'), { key: 'z', metaKey: true });
        expect(mocks.undo).toHaveBeenCalledOnce();
        fireEvent.keyDown(getByTestId('button'), { key: 'Z', ctrlKey: true, shiftKey: true });
        fireEvent.keyDown(getByTestId('button'), { key: 'y', ctrlKey: true });
        expect(mocks.redo).toHaveBeenCalledTimes(2);
    });

    it('変換中は無視する', () => {
        const { getByTestId } = render(<Harness />);
        fireEvent.keyDown(getByTestId('button'), { key: 'z', ctrlKey: true, isComposing: true });
        expect(mocks.undo).not.toHaveBeenCalled();
    });

    it('Ctrl のない z は何もしない', () => {
        const { getByTestId } = render(<Harness />);
        fireEvent.keyDown(getByTestId('button'), { key: 'z' });
        expect(mocks.undo).not.toHaveBeenCalled();
    });
});

describe('未送信の間にタブを閉じる', () => {
    const fireUnload = () => {
        const event = new Event('beforeunload', { cancelable: true });
        window.dispatchEvent(event);
        return event.defaultPrevented;
    };
    it('未送信があれば警告し、無ければ何もしない', () => {
        render(<Harness />);
        expect(fireUnload()).toBe(false);
        mocks.hasPendingSaves = true;
        expect(fireUnload()).toBe(true);
    });
});
