import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Member } from '@/store/useProjectStore';
const mocks = vi.hoisted(() => ({ updateMember: vi.fn(), confirmMemberInput: vi.fn() }));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({ ...mocks, currentProject: { quantity_basis: 'shop' } }) }));
import { MemberInputReviewForm } from './MemberInputReviewForm';
import { DimensionSection } from './properties/DimensionSection';

const member: Member = { id: 'm1', type: 'FGB', name: 'FG1', width: .6, depth: 4, height: 2.4, pos_x: 1, pos_y: 2, pos_z: 0,
    ai_extracted: { width: .6, height: 3 }, properties: { retained: 'preserve' },
    input_status: { required_fields: ['width', 'depth', 'height'], missing_fields: [], issues: [], confirmation_required: true, can_confirm: false, is_confirmed: false } };
const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
function fillReview() {
    change('採用寸法の基準', 'shop'); change('標高の基準', 'top'); change('階基準からの標高 (m)', '-0.350');
    change('採用根拠', '基礎伏図1頁 FG1外寸・天端 -350 を照合');
    screen.getAllByRole('checkbox').forEach(checkbox => fireEvent.click(checkbox));
}
beforeEach(() => { vi.clearAllMocks(); mocks.updateMember.mockResolvedValue(true); mocks.confirmMemberInput.mockResolvedValue(true); });
afterEach(cleanup);

describe('原図照合の保存と明示確認', () => {
    it('空に戻した寸法は未入力0で保存し、確認要求や原読取の変更を送らない', async () => {
        render(<MemberInputReviewForm member={member} />);
        change('幅（X寸法） (m)', ''); fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        const payload = mocks.updateMember.mock.calls[0][1];
        expect(payload.width).toBe(0); expect(payload.is_confirmed).toBeUndefined(); expect(payload.ai_extracted).toBeUndefined();
        expect(payload.properties.retained).toBe('preserve'); expect(mocks.confirmMemberInput).not.toHaveBeenCalled();
        expect(await screen.findByText('入力を保存しました。確認済みにはしていません。')).toBeVisible();
    });
    it('未読寸法・根拠・照合チェックが不足する場合は確認要求しない', () => {
        render(<MemberInputReviewForm member={{ ...member, height: 0 }} />);
        fillReview(); fireEvent.click(screen.getByRole('button', { name: '照合して確認済みにする' }));
        expect(mocks.confirmMemberInput).not.toHaveBeenCalled();
        expect(screen.getByText(/必要な寸法を正の数値/)).toBeVisible();
    });
    it('天端値と基準を明示確認へ送り、中心への換算はサーバーに委ねる', async () => {
        render(<MemberInputReviewForm member={member} />); fillReview();
        expect(screen.getByText(/中心高さ: -1.55 m/)).toBeVisible();
        fireEvent.click(screen.getByRole('button', { name: '照合して確認済みにする' }));
        await waitFor(() => expect(mocks.confirmMemberInput).toHaveBeenCalledOnce());
        const payload = mocks.confirmMemberInput.mock.calls[0][1];
        expect(payload.properties.input_review).toMatchObject({ basis: 'shop', level_reference: 'top', level_value_m: -.35,
            level_datum: 'floor', dimensions_checked: true, position_checked: true });
        expect(payload.pos_z).toBeUndefined(); expect(mocks.updateMember).not.toHaveBeenCalled();
    });
    it('確認チェック後の寸法変更はチェックを外し、そのまま確認できない', () => {
        render(<MemberInputReviewForm member={member} />); fillReview(); change('幅（X寸法） (m)', '.601');
        fireEvent.click(screen.getByRole('button', { name: '照合して確認済みにする' }));
        expect(mocks.confirmMemberInput).not.toHaveBeenCalled();
        expect(screen.getByText(/2つの照合チェック/)).toBeVisible();
    });
    it('保存失敗を成功や確認済みと表示しない', async () => {
        mocks.updateMember.mockResolvedValue(false); render(<MemberInputReviewForm member={member} />);
        fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
        expect(await screen.findByText(/保存できませんでした/)).toBeVisible();
        expect(screen.queryByText('入力を保存しました。確認済みにはしていません。')).not.toBeInTheDocument();
    });
    it('既存寸法欄のちょうど1mm変更も保存される', () => {
        render(<DimensionSection member={member} />);
        const width = screen.getByLabelText('幅'); fireEvent.change(width, { target: { value: '.601' } }); fireEvent.blur(width);
        expect(mocks.updateMember).toHaveBeenCalledWith('m1', { width: .601 });
    });
    it.each(['中心 X (m)', '中心 Y (m)'])('通り芯なしの%sの空欄は保存も明示確認も拒否する', label => {
        render(<MemberInputReviewForm member={member} />); change(label, ''); fillReview();
        fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
        fireEvent.click(screen.getByRole('button', { name: '照合して確認済みにする' }));
        expect(mocks.updateMember).not.toHaveBeenCalled(); expect(mocks.confirmMemberInput).not.toHaveBeenCalled();
        expect(screen.getByText(/位置・偏心が空欄/)).toBeVisible();
    });
    it.each(['X 偏心 (m)', 'Y 偏心 (m)'])('通り芯ありの%sの空欄は中心座標があっても拒否する', label => {
        render(<MemberInputReviewForm member={{ ...member, grid_id_x: 'gx', grid_id_y: 'gy', offset_x: 0, offset_y: 0 }} />);
        change(label, ''); fillReview(); fireEvent.click(screen.getByRole('button', { name: '照合して確認済みにする' }));
        expect(mocks.confirmMemberInput).not.toHaveBeenCalled(); expect(screen.getByText(/位置・偏心が空欄/)).toBeVisible();
    });
    it.each([false, true])('位置・偏心の明示0は有効な確認入力として送る（通り芯=%s）', grid => {
        render(<MemberInputReviewForm member={{ ...member, grid_id_x: grid ? 'gx' : null, grid_id_y: grid ? 'gy' : null }} />);
        change(grid ? 'X 偏心 (m)' : '中心 X (m)', '0'); change(grid ? 'Y 偏心 (m)' : '中心 Y (m)', '0');
        fillReview(); fireEvent.click(screen.getByRole('button', { name: '照合して確認済みにする' }));
        expect(mocks.confirmMemberInput).toHaveBeenCalledOnce();
        expect(mocks.confirmMemberInput.mock.calls[0][1][grid ? 'offset_x' : 'pos_x']).toBe(0);
    });
});
