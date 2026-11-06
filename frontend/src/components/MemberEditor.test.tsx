import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Member } from '@/store/useProjectStore';

const mocks = vi.hoisted(() => ({ updateMember: vi.fn(), member: null as unknown }));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({
    currentFloorId: 'f1',
    currentProject: { floors: [{ id: 'f1', members: [mocks.member] }] },
    submitMemberReview: mocks.updateMember,
}) }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn() } }));

import { MemberEditor } from './MemberEditor';

const status = { required_fields: ['width', 'depth', 'height'], missing_fields: [] as string[], issues: [], confirmation_required: true, can_confirm: false, is_confirmed: false };
const base: Member = { id: 'm1', type: 'COL', name: 'C1', width: .6, depth: .8, height: 3, pos_x: 10, pos_y: 20, pos_z: 1.5, input_status: status };
const missing: Member = { ...base, width: 0, depth: 0, height: 0, input_status: { ...status, missing_fields: ['width', 'depth', 'height'] } };
const input = (id: string) => document.querySelector(`#member-${id}`) as HTMLInputElement;
const save = () => fireEvent.click(screen.getByRole('button', { name: '部材情報を更新する' }));

beforeEach(() => { vi.clearAllMocks(); mocks.updateMember.mockResolvedValue(base); mocks.member = base; });
afterEach(cleanup);

describe('左の編集欄が見ていた値', () => {
    it('打っている間に他の人の値が届いても、見ていた値はフォームが表示していた値のまま送る', async () => {
        const view = render(<MemberEditor memberId="m1" />);
        fireEvent.change(input('width'), { target: { value: '5' } });
        mocks.member = { ...base, width: 4 };
        view.rerender(<MemberEditor memberId="m1" />);
        expect(input('width').value).toBe('5');
        save();
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        const [, changes, options] = mocks.updateMember.mock.calls[0];
        expect(changes).toEqual({ width: 5 });
        expect(options.confirm).toBe(false);
        expect(options.seen.values.width).toBe(.6);
    });
    it('未入力の寸法の見ていた値は保存値の 0 のまま送る（誤って競合にしない）', async () => {
        mocks.member = missing; render(<MemberEditor memberId="m1" />);
        fireEvent.change(input('width'), { target: { value: '0.7' } });
        save();
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        expect(mocks.updateMember.mock.calls[0][2].seen.values.width).toBe(0);
    });
});

describe('左の編集欄の寸法', () => {
    it('未入力の寸法は 0 と出さず空欄にする', () => {
        mocks.member = missing; render(<MemberEditor memberId="m1" />);
        for (const id of ['width', 'depth', 'height']) {
            expect(input(id).value).toBe('');
            expect(input(id).placeholder).toBe('未入力');
        }
    });
    it('未入力のまま保存しても 0 を送らない', async () => {
        mocks.member = missing; render(<MemberEditor memberId="m1" />);
        save();
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        expect(mocks.updateMember.mock.calls[0][1]).toEqual({});
    });
    it('未入力の寸法に値を入れても位置をずらさず、その寸法だけ送る（端の位置がないので）', async () => {
        mocks.member = missing; render(<MemberEditor memberId="m1" />);
        fireEvent.click(screen.getByRole('button', { name: '◀ 左' }));
        fireEvent.change(input('width'), { target: { value: '0.5' } });
        fireEvent.change(input('width'), { target: { value: '0.7' } });
        save();
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        expect(mocks.updateMember.mock.calls[0][1]).toEqual({ width: .7 });
    });
    it('未入力で別の寸法だけ入れても、他の未入力は送らない', async () => {
        mocks.member = missing; render(<MemberEditor memberId="m1" />);
        fireEvent.change(input('height'), { target: { value: '3' } });
        save();
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        const sent = mocks.updateMember.mock.calls[0][1];
        expect(sent.height).toBe(3);
        expect(sent).not.toHaveProperty('width');
        expect(sent).not.toHaveProperty('depth');
    });
    it('値の入った寸法の 0 でない値は従来どおり表示し、基準点で位置をずらす', async () => {
        render(<MemberEditor memberId="m1" />);
        expect(input('width').value).toBe('0.6');
        fireEvent.click(screen.getByRole('button', { name: '◀ 左' }));
        fireEvent.change(input('width'), { target: { value: '0.8' } });
        save();
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        const sent = mocks.updateMember.mock.calls[0][1];
        expect(sent.width).toBe(.8);
        expect(sent.pos_x).toBeCloseTo(10.1, 9);
    });
    it('必要でない寸法の保存値 0 は未入力にしない', () => {
        mocks.member = { ...base, depth: 0, input_status: { ...status, required_fields: ['width', 'height'] } };
        render(<MemberEditor memberId="m1" />);
        expect(input('depth').value).toBe('0');
    });
    it('値の入った寸法を空欄にして保存すると、その寸法も位置も送らず保存値を表示に戻す', async () => {
        render(<MemberEditor memberId="m1" />);
        fireEvent.click(screen.getByRole('button', { name: '◀ 左' }));
        fireEvent.change(input('width'), { target: { value: '0.9' } });
        fireEvent.change(input('width'), { target: { value: '' } });
        expect(input('width').value).toBe('');
        save();
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        expect(mocks.updateMember.mock.calls[0][1]).toEqual({});
        await waitFor(() => expect(input('width').value).toBe('0.6'));
    });
    it('何度か打ち直してから空欄にしても、端数の残った位置を送らない', async () => {
        render(<MemberEditor memberId="m1" />);
        fireEvent.click(screen.getByRole('button', { name: '◀ 左' }));
        for (const value of ['0.7', '1.3', '0.9', '1.1', '']) fireEvent.change(input('width'), { target: { value } });
        save();
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        expect(mocks.updateMember.mock.calls[0][1]).toEqual({});
    });
    it('打ち直しの途中で空欄を挟んでも基準点の差分がずれない', async () => {
        render(<MemberEditor memberId="m1" />);
        fireEvent.click(screen.getByRole('button', { name: '◀ 左' }));
        fireEvent.change(input('width'), { target: { value: '' } });
        fireEvent.change(input('width'), { target: { value: '0.8' } });
        save();
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        expect(mocks.updateMember.mock.calls[0][1].pos_x).toBeCloseTo(10.1, 9);
    });
});
