import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

const resolve = vi.hoisted(() => vi.fn());
const state = vi.hoisted(() => ({ memberConflicts: [] as unknown[], resolveMemberConflict: resolve }));
vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: (selector: (s: typeof state) => unknown) => selector(state),
}));

import { MemberConflictDialog } from './MemberConflictDialog';
import { memberFieldValueText } from '@/constants/memberFieldLabels';

const row = (extra = {}) => ({ memberId: 'b', memberName: 'C7', field: 'width', propertyKey: null, expected: 0.6, current: 0.7, requested: 0.8, ...extra });
const group = (extra = {}) => ({
    id: 1, label: '貼り付け', allowOverwrite: true,
    items: [
        { memberId: 'a', memberName: 'C6', changes: { width: 0.8 } },
        { memberId: 'b', memberName: 'C7', changes: { width: 0.8 } },
    ],
    conflicts: [row()],
    ...extra,
});

beforeEach(() => { vi.clearAllMocks(); state.memberConflicts = []; });
afterEach(cleanup);

describe('競合の確認画面', () => {
    it('競合が無ければ何も出さない', () => {
        const { container } = render(<MemberConflictDialog />);
        expect(container).toBeEmptyDOMElement();
    });

    it('部材名と項目名を日本語で、値は単位 m を添えて並べ、保存していないと伝える', () => {
        state.memberConflicts = [group()];
        render(<MemberConflictDialog />);
        const cells = Array.from(document.querySelectorAll('[data-conflict-row] td')).map(td => td.textContent);
        expect(cells).toEqual(['C7', '幅', '0.6 m', '0.7 m', '0.8 m']);
        expect(screen.getByRole('alertdialog').textContent).toContain('2 件の部材のどれも保存していません');
    });

    it('階段の項目は mm と m を項目ごとに添え、未入力を 0 と出さない', () => {
        expect(memberFieldValueText('properties', 'riser', 200)).toBe('200 mm');
        expect(memberFieldValueText('properties', 'landing_width', 1.2)).toBe('1.2 m');
        expect(memberFieldValueText('properties', 'step_count', 12)).toBe('12');
        expect(memberFieldValueText('width', null, null)).toBe('未入力');
        expect(memberFieldValueText('formwork_type', null, 'EXPOSED')).toBe('打放');
        expect(memberFieldValueText('geometry', null, 'POLYGON((0 0))')).not.toContain('POLYGON');
        state.memberConflicts = [group({ conflicts: [row({ currentMissing: true, current: 0 })] })];
        render(<MemberConflictDialog />);
        expect(Array.from(document.querySelectorAll('[data-conflict-row] td')).map(td => td.textContent)[3]).toBe('未入力');
    });

    it('3 つの選択がそれぞれ届く。既定で保存側へ倒さない（Esc は保存しない）', () => {
        state.memberConflicts = [group()];
        render(<MemberConflictDialog />);
        fireEvent.click(screen.getByText('自分の入力で上書きして保存'));
        expect(resolve).toHaveBeenLastCalledWith(1, 'overwrite');
        fireEvent.click(screen.getByText('重なった項目は現在の保存値を残し、残りを保存'));
        expect(resolve).toHaveBeenLastCalledWith(1, 'keep-others');
        fireEvent.click(screen.getByText('保存しない（現在の保存値を残す）'));
        expect(resolve).toHaveBeenLastCalledWith(1, 'discard');
        resolve.mockClear();
        fireEvent.keyDown(window, { key: 'Escape' });
        expect(resolve).toHaveBeenCalledWith(1, 'discard');
    });

    it('フォーカスは保存しない側のボタンへ移り、閉じたら元の場所へ戻す（裏のセルへ打鍵が入らない）', () => {
        const cell = document.createElement('input');
        document.body.appendChild(cell);
        cell.focus();
        state.memberConflicts = [group()];
        const { rerender } = render(<MemberConflictDialog />);
        expect(document.activeElement?.textContent).toBe('保存しない（現在の保存値を残す）');
        state.memberConflicts = [];
        rerender(<MemberConflictDialog />);
        expect(document.activeElement).toBe(cell);
        cell.remove();
    });

    it('全部が重なった時は「残りを保存」を出さない', () => {
        state.memberConflicts = [group({ items: [{ memberId: 'b', memberName: 'C7', changes: { width: 0.8 } }] })];
        render(<MemberConflictDialog />);
        expect(screen.queryByText('重なった項目は現在の保存値を残し、残りを保存')).toBeNull();
    });

    it('入力確認は上書きの道を出さない', () => {
        state.memberConflicts = [group({ allowOverwrite: false, conflicts: [row({ field: 'input_fingerprint', expected: 'x', current: 'y', requested: null })] })];
        render(<MemberConflictDialog />);
        expect(screen.queryByText('自分の入力で上書きして保存')).toBeNull();
        expect(screen.getByText('閉じる')).toBeTruthy();
        expect(screen.getByRole('alertdialog').textContent).toContain('確認済みにしていません');
        expect(screen.getByRole('alertdialog').textContent).not.toContain('fp-');
    });
});
