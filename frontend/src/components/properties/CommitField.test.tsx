import React, { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

const toastError = vi.hoisted(() => vi.fn());
vi.mock('sonner', () => ({ toast: { error: toastError } }));

import { CommitField } from './CommitField';

const onCommit = vi.fn();
beforeEach(() => vi.clearAllMocks());
afterEach(cleanup);
const box = () => screen.getByRole('textbox') as HTMLInputElement;
const type = (value: string) => fireEvent.change(box(), { target: { value } });

describe('打ち始めた後に届いた他の人の値を、確認なしで上書きしない', () => {
    const typed = () => {
        const view = render(<CommitField value={4} kind="number" emptyAs="revert" onCommit={onCommit} />);
        type('5');
        view.rerender(<CommitField value={6} kind="number" emptyAs="revert" onCommit={onCommit} />);
        return view;
    };

    it('Enter の 1 回目は今の値を伝えて止まり、下書きを残す。2 回目で保存する', () => {
        typed();
        fireEvent.keyDown(box(), { key: 'Enter' });
        expect(onCommit).not.toHaveBeenCalled();
        expect(box().value).toBe('5');
        expect(toastError.mock.calls.at(-1)?.[0]).toContain('6');
        fireEvent.keyDown(box(), { key: 'Enter' });
        expect(onCommit).toHaveBeenCalledTimes(1);
        expect(onCommit).toHaveBeenCalledWith(5);
    });

    it('Enter の後の Esc は今の値へ戻して保存しない', () => {
        typed();
        fireEvent.keyDown(box(), { key: 'Enter' });
        fireEvent.keyDown(box(), { key: 'Escape' });
        expect(box().value).toBe('6');
        expect(onCommit).not.toHaveBeenCalled();
    });

    it('blur は保存せず、打った値と今の値を伝えて今の値へ戻す', () => {
        typed();
        fireEvent.blur(box());
        expect(onCommit).not.toHaveBeenCalled();
        const message = toastError.mock.calls.at(-1)?.[0] as string;
        expect(message).toContain('5');
        expect(message).toContain('6');
        expect(box().value).toBe('6');
    });

    it('部材の切替で消える時も保存せず伝える', () => {
        const view = typed();
        view.unmount();
        expect(onCommit).not.toHaveBeenCalled();
        expect(toastError.mock.calls.at(-1)?.[0]).toContain('5');
    });

    it('届いた値と同じ値を打って確定しても、保存も通知もしない', () => {
        const view = render(<CommitField value={4} kind="number" emptyAs="revert" onCommit={onCommit} />);
        type('6');
        view.rerender(<CommitField value={6} kind="number" emptyAs="revert" onCommit={onCommit} />);
        fireEvent.keyDown(box(), { key: 'Enter' });
        expect(onCommit).not.toHaveBeenCalled();
        expect(toastError).not.toHaveBeenCalled();
    });

    it('打ち始める前に届いた値は普通に表示され、確定で保存する', () => {
        const view = render(<CommitField value={4} kind="number" emptyAs="revert" onCommit={onCommit} />);
        view.rerender(<CommitField value={6} kind="number" emptyAs="revert" onCommit={onCommit} />);
        expect(box().value).toBe('6');
        type('5');
        fireEvent.keyDown(box(), { key: 'Enter' });
        expect(onCommit).toHaveBeenCalledWith(5);
    });
});

describe('確定時に保存する入力欄', () => {
    it('打鍵では呼ばず、blur で 1 回だけ確定する', () => {
        render(<CommitField value={1} kind="number" emptyAs="revert" onCommit={onCommit} />);
        type('2'); type('2.5');
        expect(onCommit).not.toHaveBeenCalled();
        fireEvent.blur(box());
        fireEvent.blur(box());
        expect(onCommit).toHaveBeenCalledTimes(1);
        expect(onCommit).toHaveBeenCalledWith(2.5);
    });

    it('Enter で確定し、続く blur で 2 回確定しない', () => {
        render(<CommitField value={1} kind="number" emptyAs="revert" onCommit={onCommit} />);
        type('2');
        fireEvent.keyDown(box(), { key: 'Enter' });
        fireEvent.blur(box());
        expect(onCommit).toHaveBeenCalledTimes(1);
    });

    it('Esc で破棄して元の値へ戻す', () => {
        render(<CommitField value={1} kind="number" emptyAs="revert" onCommit={onCommit} />);
        type('2');
        fireEvent.keyDown(box(), { key: 'Escape' });
        expect(box().value).toBe('1');
        fireEvent.blur(box());
        expect(onCommit).not.toHaveBeenCalled();
    });

    it('変換中の Enter は確定しない', () => {
        render(<CommitField value="A" kind="text" emptyAs="revert" onCommit={onCommit} />);
        type('かしら');
        fireEvent.keyDown(box(), { key: 'Enter', isComposing: true });
        fireEvent.keyDown(box(), { key: 'Enter', keyCode: 229 });
        expect(onCommit).not.toHaveBeenCalled();
        expect(box().value).toBe('かしら');
    });

    it('編集中に外の値が変わっても下書きを保つ。編集していない時は追従する', () => {
        const { rerender } = render(<CommitField value={1} kind="number" emptyAs="revert" onCommit={onCommit} />);
        rerender(<CommitField value={2} kind="number" emptyAs="revert" onCommit={onCommit} />);
        expect(box().value).toBe('2');
        type('3');
        rerender(<CommitField value={9} kind="number" emptyAs="revert" onCommit={onCommit} />);
        expect(box().value).toBe('3');
    });

    it('値が同じなら呼ばない', () => {
        render(<CommitField value={1.5} kind="number" emptyAs="revert" onCommit={onCommit} />);
        type('1.50');
        fireEvent.blur(box());
        expect(onCommit).not.toHaveBeenCalled();
    });

    it('未確定のままアンマウントされたら、その時点の onCommit で確定する', () => {
        const Host = () => {
            const [show, setShow] = useState(true);
            const [target, setTarget] = useState('old');
            return (
                <>
                    {show && <CommitField value={1} kind="number" emptyAs="revert" onCommit={v => onCommit(target, v)} />}
                    <button onClick={() => setTarget('new')}>更新</button>
                    <button onClick={() => setShow(false)}>消す</button>
                </>
            );
        };
        render(<Host />);
        type('5');
        fireEvent.click(screen.getByText('更新'));
        fireEvent.click(screen.getByText('消す'));
        expect(onCommit).toHaveBeenCalledTimes(1);
        expect(onCommit).toHaveBeenCalledWith('new', 5);
    });

    it('空欄の remove は null を確定する。最初から空なら呼ばない', () => {
        const { rerender } = render(<CommitField value={200} kind="number" emptyAs="remove" onCommit={onCommit} />);
        type('');
        fireEvent.blur(box());
        expect(onCommit).toHaveBeenCalledWith(null);
        onCommit.mockClear();
        rerender(<CommitField value={null} kind="number" emptyAs="remove" onCommit={onCommit} />);
        type('');
        fireEvent.blur(box());
        expect(onCommit).not.toHaveBeenCalled();
    });

    it('空欄の revert は元の値へ戻して保存しない', () => {
        render(<CommitField value={1} kind="number" emptyAs="revert" onCommit={onCommit} />);
        type('');
        fireEvent.blur(box());
        expect(onCommit).not.toHaveBeenCalled();
        expect(box().value).toBe('1');
    });

    it.each(['1e3', '0x10', '1,000', 'abc', 'Infinity'])('%s は読めないので保存せず元の値へ戻し、理由を出す', text => {
        render(<CommitField value={1} kind="number" emptyAs="revert" label="幅" onCommit={onCommit} />);
        type(text);
        fireEvent.blur(box());
        expect(onCommit).not.toHaveBeenCalled();
        expect(box().value).toBe('1');
        expect(toastError.mock.calls[0][0]).toContain('幅');
        expect(box().title).toContain('数値として読めません');
    });

    it('全角の数字と「。」を受ける（表のセルと同じ）', () => {
        render(<CommitField value={1} kind="number" emptyAs="revert" onCommit={onCommit} />);
        type('３。５');
        fireEvent.blur(box());
        expect(onCommit).toHaveBeenCalledWith(3.5);
    });

    it('400 桁の数字は拒否する（保存本文で null に化けない）', () => {
        render(<CommitField value={1} kind="number" emptyAs="revert" onCommit={onCommit} />);
        type('9'.repeat(400));
        fireEvent.blur(box());
        expect(onCommit).not.toHaveBeenCalled();
    });

    it('整数の欄は小数を拒否し、下限より小さい値も拒否する', () => {
        render(<CommitField value={12} kind="integer" emptyAs="remove" min={1} onCommit={onCommit} />);
        type('1.5');
        fireEvent.blur(box());
        type('0');
        fireEvent.blur(box());
        expect(onCommit).not.toHaveBeenCalled();
        expect(toastError).toHaveBeenCalledTimes(2);
        type('13');
        fireEvent.blur(box());
        expect(onCommit).toHaveBeenCalledWith(13);
    });

    it('文字の欄は前後の空白を落とし、空白だけは元へ戻す', () => {
        render(<CommitField value="C1" kind="text" emptyAs="revert" onCommit={onCommit} />);
        type('   ');
        fireEvent.blur(box());
        expect(onCommit).not.toHaveBeenCalled();
        type(' C2 ');
        fireEvent.blur(box());
        expect(onCommit).toHaveBeenCalledWith('C2');
    });
});
