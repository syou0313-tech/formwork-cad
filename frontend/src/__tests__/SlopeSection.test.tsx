/**
 * 傾斜上面の型枠（勾配 n/10 超・ハンチ）の入力UI — 2026-08-12
 *
 * 固定する仕様:
 *   - 対象部材型（梁・基礎梁・スラブ）でだけ出る。柱・壁には出さない
 *     ＝無関係な欄を並べると、本当に入れるべき欄が埋もれる
 *   - 単位は mm（階段の蹴上・踏面と揃える）
 *   - 入力した勾配が「計上されるか」を積算を回す前に見せる
 *     ＝「入れたのに数量が変わらない」で悩ませない
 *   - 判定は 3/10 を **超える**（等号では計上しない＝基準の文言どおり）
 *   - 片方だけの入力は判定不能と伝える
 *   - 欄を空にしたらキーごと消す（0 で保存すると「勾配0」と区別できない）
 */
import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';

const updateMemberMock = vi.fn();
vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: () => ({ updateMember: updateMemberMock }),
}));

import { SlopeSection } from '@/components/properties/SlopeSection';

const member = (over: Record<string, unknown> = {}) => ({
    id: 'm1', type: 'GIR', name: 'G1',
    is_locked: false, is_deleted: false, properties: {},
    ...over,
// eslint-disable-next-line @typescript-eslint/no-explicit-any
}) as any;

beforeEach(() => updateMemberMock.mockReset());

describe('傾斜上面の入力UI', () => {
    it('梁では「ハンチ」として出る', () => {
        render(<SlopeSection member={member({ type: 'GIR' })} />);
        expect(screen.getByText('ハンチ（傾斜上面）')).toBeTruthy();
    });

    it('スラブでは「勾配」として出る', () => {
        render(<SlopeSection member={member({ type: 'SLB' })} />);
        expect(screen.getByText('勾配（傾斜上面）')).toBeTruthy();
    });

    it('対象外の部材型では何も出さない', () => {
        // 柱・壁に勾配欄が並ぶと、本当に入れるべき欄が埋もれる
        const { container } = render(<SlopeSection member={member({ type: 'COL' })} />);
        expect(container).toBeEmptyDOMElement();
    });

    it('面数の欄は梁だけに出す（スラブの上面は1つ）', () => {
        const { rerender } = render(<SlopeSection member={member({ type: 'GIR' })} />);
        expect(screen.getByPlaceholderText('2（両側）')).toBeTruthy();
        rerender(<SlopeSection member={member({ type: 'SLB' })} />);
        expect(screen.queryByPlaceholderText('2（両側）')).toBeNull();
    });

    it('mm で保存する', () => {
        render(<SlopeSection member={member()} />);
        const inputs = screen.getAllByPlaceholderText('未入力');
        fireEvent.change(inputs[0], { target: { value: '300' } });
        // 打っている間は保存しない。確定した時に 1 回だけ保存する
        expect(updateMemberMock).not.toHaveBeenCalled();
        fireEvent.blur(inputs[0]);
        expect(updateMemberMock).toHaveBeenCalledTimes(1);
        expect(updateMemberMock).toHaveBeenCalledWith('m1', {
            properties: { slope_rise: 300 },
        });
    });

    it('欄を空にしたらキーごと消す（0 で保存しない）', () => {
        // 0 を保存すると「勾配 0」と「未入力」が区別できず、
        // 積算側が「入れていないから計上していない」と言えなくなる
        render(<SlopeSection member={member({ properties: { slope_rise: 300 } })} />);
        const inputs = screen.getAllByPlaceholderText('未入力');
        fireEvent.change(inputs[0], { target: { value: '' } });
        fireEvent.blur(inputs[0]);
        expect(updateMemberMock).toHaveBeenCalledWith('m1', { properties: {} });
    });

    it('3/10 を超えるとき「計上します」と出す', () => {
        render(<SlopeSection member={member({
            properties: { slope_rise: 300, slope_run: 600 },
        })} />);
        expect(screen.getByText(/計上します/)).toBeTruthy();
        expect(screen.getByText(/0\.500/)).toBeTruthy();
    });

    it('ちょうど 3/10 は計上しない（等号では計測しない）', () => {
        render(<SlopeSection member={member({
            properties: { slope_rise: 300, slope_run: 1000 },
        })} />);
        expect(screen.getByText(/計上しません/)).toBeTruthy();
    });

    it('片方だけの入力は判定できないと伝える', () => {
        render(<SlopeSection member={member({ properties: { slope_rise: 300 } })} />);
        expect(screen.getByText(/両方を入れてください/)).toBeTruthy();
    });

    it('ロック中は編集できない', () => {
        render(<SlopeSection member={member({ is_locked: true })} />);
        const inputs = screen.getAllByPlaceholderText('未入力') as HTMLInputElement[];
        expect(inputs.every(i => i.disabled)).toBe(true);
    });
});
