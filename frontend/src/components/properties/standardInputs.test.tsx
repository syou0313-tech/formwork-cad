/** 基準どおりの入力の入口（基礎梁・床板の底面の指定、階段の入力不足の表示）。 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Member } from '@/store/useProjectStore';
import { ClassificationSection } from './ClassificationSection';
import { StairSection } from './StairSection';

const updateMember = vi.fn();
const bumpReadiness = vi.fn();
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({ updateMember, bumpReadiness }) }));

const member = (overrides: Partial<Member>) => ({ id: 'm1', name: 'M', type: 'FGB', width: 4, depth: 0.4, height: 0.8, ...overrides }) as Member;

describe('基礎梁の底面型枠', () => {
    beforeEach(() => updateMember.mockClear());

    it('基礎梁だけに出る。既定は計上しない', () => {
        const { rerender } = render(<ClassificationSection member={member({})} />);
        expect((screen.getByLabelText('基礎梁の底面型枠') as HTMLSelectElement).value).toBe('default');
        rerender(<ClassificationSection member={member({ type: 'GIR' })} />);
        expect(screen.queryByLabelText('基礎梁の底面型枠')).toBeNull();
    });

    it('計上するを選ぶと include、戻すと null を保存する', () => {
        const { rerender } = render(<ClassificationSection member={member({})} />);
        fireEvent.change(screen.getByLabelText('基礎梁の底面型枠'), { target: { value: 'include' } });
        expect(updateMember).toHaveBeenLastCalledWith('m1', { bottom_face_policy: 'include' });
        rerender(<ClassificationSection member={member({ bottom_face_policy: 'include' })} />);
        fireEvent.change(screen.getByLabelText('基礎梁の底面型枠'), { target: { value: 'default' } });
        expect(updateMember).toHaveBeenLastCalledWith('m1', { bottom_face_policy: null });
    });

    it('基礎梁には床板の選択肢を出さない', () => {
        render(<ClassificationSection member={member({})} />);
        expect(screen.queryByLabelText('底面型枠')).toBeNull();
    });
});

describe('床板の底面型枠（底盤）', () => {
    beforeEach(() => {
        updateMember.mockReset().mockResolvedValue(true);
        bumpReadiness.mockReset();
    });

    it.each(['SLB', 'SLA'])('%s に出る。既定は自動（床板として計上）。床板と確かめたら「計上する」を選べる', type => {
        render(<ClassificationSection member={member({ type })} />);
        const select = screen.getByLabelText('底面型枠') as HTMLSelectElement;
        expect(select.value).toBe('auto');
        expect(select.selectedOptions[0].textContent).toBe('自動（床板として計上）');
        expect(Array.from(select.options).map(option => option.textContent)).toEqual([
            '自動（床板として計上）', '計上する（床板として確認済み）', '計上しない（土間など地面に打つ床）',
            '底盤（基礎として先に計る・計上しない）',
        ]);
        expect(screen.queryByLabelText('基礎梁の底面型枠')).toBeNull();
    });

    it('柱・梁・壁と土間には出さない（土間の底面は計算がもともと数えない）', () => {
        for (const type of ['COL', 'GIR', 'WAL', 'DOM']) {
            const { unmount } = render(<ClassificationSection member={member({ type })} />);
            expect(screen.queryByLabelText('底面型枠')).toBeNull();
            unmount();
        }
    });

    it('計上しないを選ぶと exclude、自動に戻すと null を保存し、保存できたら積算準備を取り直す', async () => {
        const { rerender } = render(<ClassificationSection member={member({ type: 'SLB' })} />);
        fireEvent.change(screen.getByLabelText('底面型枠'), { target: { value: 'exclude' } });
        expect(updateMember).toHaveBeenLastCalledWith('m1', { bottom_face_policy: 'exclude' });
        await waitFor(() => expect(bumpReadiness).toHaveBeenCalledTimes(1));

        rerender(<ClassificationSection member={member({ type: 'SLB', bottom_face_policy: 'exclude' })} />);
        expect((screen.getByLabelText('底面型枠') as HTMLSelectElement).value).toBe('exclude');
        fireEvent.change(screen.getByLabelText('底面型枠'), { target: { value: 'auto' } });
        expect(updateMember).toHaveBeenLastCalledWith('m1', { bottom_face_policy: null });
        await waitFor(() => expect(bumpReadiness).toHaveBeenCalledTimes(2));
    });

    it('底盤を選ぶと base を保存し、その値のまま見せる（基礎として先に計る・2026-11-12）', async () => {
        const { rerender } = render(<ClassificationSection member={member({ type: 'SLB' })} />);
        fireEvent.change(screen.getByLabelText('底面型枠'), { target: { value: 'base' } });
        expect(updateMember).toHaveBeenLastCalledWith('m1', { bottom_face_policy: 'base' });
        await waitFor(() => expect(bumpReadiness).toHaveBeenCalledTimes(1));

        rerender(<ClassificationSection member={member({ type: 'SLB', bottom_face_policy: 'base' })} />);
        expect((screen.getByLabelText('底面型枠') as HTMLSelectElement).value).toBe('base');
        expect((screen.getByLabelText('底面型枠') as HTMLSelectElement).selectedOptions[0].textContent)
            .toBe('底盤（基礎として先に計る・計上しない）');
    });

    it('保存できなかった時は積算準備を取り直さない', async () => {
        updateMember.mockResolvedValue(false);
        render(<ClassificationSection member={member({ type: 'SLA' })} />);
        fireEvent.change(screen.getByLabelText('底面型枠'), { target: { value: 'exclude' } });
        await waitFor(() => expect(updateMember).toHaveBeenCalledTimes(1));
        await Promise.resolve();
        expect(bumpReadiness).not.toHaveBeenCalled();
    });

    it('「計上する」を付けた床板は、その値のまま見せる（自動と言い換えない）。選ぶと include を保存する', async () => {
        const { rerender } = render(<ClassificationSection member={member({ type: 'SLB' })} />);
        fireEvent.change(screen.getByLabelText('底面型枠'), { target: { value: 'include' } });
        expect(updateMember).toHaveBeenLastCalledWith('m1', { bottom_face_policy: 'include' });
        await waitFor(() => expect(bumpReadiness).toHaveBeenCalledTimes(1));

        rerender(<ClassificationSection member={member({ type: 'SLB', bottom_face_policy: 'include' })} />);
        const select = screen.getByLabelText('底面型枠') as HTMLSelectElement;
        expect(select.value).toBe('include');
        expect(select.selectedOptions[0].textContent).toBe('計上する（床板として確認済み）');
    });

    it('ロック中の部材は変えられない', () => {
        render(<ClassificationSection member={member({ type: 'SLB', is_locked: true })} />);
        expect(screen.getByLabelText('底面型枠')).toBeDisabled();
    });
});

describe('階段の入力不足', () => {
    const status = (missing: string[]) => ({ required_fields: [], missing_fields: missing, issues: [], confirmation_required: false, can_confirm: false, is_confirmed: false });

    it('段数・蹴上・踏面の不足を名指しする', () => {
        render(<StairSection member={member({ type: 'STR', input_status: status(['step_count', 'tread']) })} />);
        expect(screen.getByRole('alert').textContent).toContain('入力不足: 段数、踏面が未入力のため、この階段は計算対象外です');
    });

    it('不足がなければ出さない', () => {
        render(<StairSection member={member({ type: 'STR', input_status: status([]) })} />);
        expect(screen.queryByRole('alert')).toBeNull();
    });
});
