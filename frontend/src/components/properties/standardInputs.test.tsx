/** 基準どおりの入力の入口（基礎梁の底面の指定、階段の入力不足の表示）。 */
import { fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Member } from '@/store/useProjectStore';
import { ClassificationSection } from './ClassificationSection';
import { StairSection } from './StairSection';

const updateMember = vi.fn();
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({ updateMember }) }));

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
