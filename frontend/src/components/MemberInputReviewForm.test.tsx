import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Member } from '@/store/useProjectStore';
const mocks = vi.hoisted(() => ({ updateMember: vi.fn(), confirmMemberInput: vi.fn(), saved: null as unknown }));
// フォームの保存は submitMemberReview に一本化。試験では confirm で振り分けて、渡した内容を見る
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({
    updateMember: mocks.updateMember,
    submitMemberReview: async (id: string, updates: Record<string, unknown>, options: { confirm: boolean }) => {
        const ok = await (options.confirm ? mocks.confirmMemberInput : mocks.updateMember)(id, updates, options);
        return ok ? (mocks.saved ?? { id, ...updates }) : null;
    },
    currentProject: { quantity_basis: 'shop' },
}) }));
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
beforeEach(() => { vi.clearAllMocks(); mocks.saved = null; mocks.updateMember.mockResolvedValue(true); mocks.confirmMemberInput.mockResolvedValue(true); });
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
    it('変えた項目だけを渡す。開いた後に他の人が変えた項目を送り返さない', async () => {
        render(<MemberInputReviewForm member={member} />);
        change('幅（X寸法） (m)', '.7'); fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        const payload = mocks.updateMember.mock.calls[0][1];
        expect(payload.width).toBe(.7);
        for (const key of ['depth', 'height', 'pos_x', 'pos_y', 'offset_x', 'offset_y']) expect(payload).not.toHaveProperty(key);
    });
    it('図面が未選択で保存値にも図面がない時は、取り込んだ頁と枠を消さない', async () => {
        render(<MemberInputReviewForm member={{ ...member, source_drawing_id: null, source_page: 3, source_bbox: [0, 0, 1, 1] }} />);
        fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
        await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
        const payload = mocks.updateMember.mock.calls[0][1];
        for (const key of ['source_drawing_id', 'source_page', 'source_bbox']) expect(payload).not.toHaveProperty(key);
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
    it('未入力の寸法は保存値が 0 でも 0 と出さず空にして「未入力」を出す', () => {
        render(<DimensionSection member={{ ...member, width: 0, input_status: { ...member.input_status!, missing_fields: ['width'] } }} />);
        const width = screen.getByLabelText('幅') as HTMLInputElement;
        expect(width.value).toBe(''); expect(width.placeholder).toBe('未入力');
        fireEvent.change(width, { target: { value: '' } }); fireEvent.blur(width);
        expect(mocks.updateMember).not.toHaveBeenCalled();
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

    describe('開いた後に保存値が変わった時（フォームの表示と確認・保存を結び付ける）', () => {
        const withFp = (fingerprint: string, extra: Partial<Member> = {}): Member => ({ ...member, ...extra,
            input_status: { ...member.input_status!, input_fingerprint: fingerprint } });
        const value = (label: string) => (screen.getByLabelText(label) as HTMLInputElement).value;
        const DEPTH = '奥行（Y寸法） (m)';

        it('未編集の欄は新しい値へ入れ直し、照合のチェックを外して伝える。古い表示のまま確認済みにしない', async () => {
            const { rerender } = render(<MemberInputReviewForm member={withFp('fp-1')} />); fillReview();
            rerender(<MemberInputReviewForm member={withFp('fp-2', { depth: 8 })} />);
            expect(value(DEPTH)).toBe('8');
            screen.getAllByRole('checkbox').forEach(box => expect(box).not.toBeChecked());
            expect(screen.getByText(/他の変更を反映しました（奥行/)).toBeVisible();

            fireEvent.click(screen.getByRole('button', { name: '照合して確認済みにする' }));
            expect(mocks.confirmMemberInput).not.toHaveBeenCalled();
            expect(screen.getByText(/2つの照合チェック/)).toBeVisible();

            screen.getAllByRole('checkbox').forEach(box => fireEvent.click(box));
            fireEvent.click(screen.getByRole('button', { name: '照合して確認済みにする' }));
            await waitFor(() => expect(mocks.confirmMemberInput).toHaveBeenCalledOnce());
            const [, payload, options] = mocks.confirmMemberInput.mock.calls[0];
            expect(payload).not.toHaveProperty('depth');
            expect(options.seen.inputFingerprint).toBe('fp-2');
        });
        it('表示に出ない項目だけが変わっても照合のチェックを外す', () => {
            const { rerender } = render(<MemberInputReviewForm member={withFp('fp-1')} />); fillReview();
            rerender(<MemberInputReviewForm member={withFp('fp-2', { name: 'FG9' })} />);
            screen.getAllByRole('checkbox').forEach(box => expect(box).not.toBeChecked());
            expect(screen.getByText(/他の変更があったため照合のチェックを外しました/)).toBeVisible();
        });
        it('保存の見ていた値と指紋は、ストアの値でなくフォームが見せていた内容から作る', async () => {
            render(<MemberInputReviewForm member={withFp('fp-1')} />);
            change(DEPTH, '4.5'); fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
            await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
            const [, payload, options] = mocks.updateMember.mock.calls[0];
            expect(payload.depth).toBe(4.5);
            expect(options.seen.values.depth).toBe(4);
            expect(options.seen.inputFingerprint).toBe('fp-1');
        });
        it('編集中の欄で保存値も変わったら入力を残し、見ていた値を進めない（保存すると確認画面に出る）', async () => {
            const { rerender } = render(<MemberInputReviewForm member={withFp('fp-1')} />);
            change(DEPTH, '4.5');
            rerender(<MemberInputReviewForm member={withFp('fp-2', { depth: 8 })} />);
            expect(value(DEPTH)).toBe('4.5');
            expect(screen.getByText(/奥行（Y寸法）は保存値も変わっています/)).toBeVisible();
            fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
            await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
            const [, payload, options] = mocks.updateMember.mock.calls[0];
            expect(payload.depth).toBe(4.5);
            expect(options.seen.values.depth).toBe(4);
            expect(options.seen.inputFingerprint).toBe('fp-2');
        });
        it('見ていた値へ打ち直した欄も、保存値と違えば送る（古い値の表示のまま確認済みにしない）', async () => {
            const { rerender } = render(<MemberInputReviewForm member={withFp('fp-1')} />);
            change(DEPTH, '4.5');
            rerender(<MemberInputReviewForm member={withFp('fp-2', { depth: 8 })} />);
            change(DEPTH, '4'); fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
            await waitFor(() => expect(mocks.updateMember).toHaveBeenCalledOnce());
            const [, payload, options] = mocks.updateMember.mock.calls[0];
            expect(payload.depth).toBe(4);
            expect(options.seen.values.depth).toBe(4);
        });
        it('入力と同じ値が届いた欄は重なりとして扱わない', () => {
            const { rerender } = render(<MemberInputReviewForm member={withFp('fp-1')} />);
            change(DEPTH, '8.0');
            rerender(<MemberInputReviewForm member={withFp('fp-2', { depth: 8 })} />);
            expect(screen.queryByText(/保存値も変わっています/)).not.toBeInTheDocument();
        });
        it('自分の保存の応答では照合のチェックを外さず、他の変更と伝えない', async () => {
            const saved = withFp('fp-2', { width: .7 });
            mocks.saved = saved;
            const { rerender } = render(<MemberInputReviewForm member={withFp('fp-1')} />); fillReview();
            fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
            await screen.findByText('入力を保存しました。確認済みにはしていません。');
            rerender(<MemberInputReviewForm member={saved} />);
            expect(screen.queryByText(/他の変更/)).not.toBeInTheDocument();
            screen.getAllByRole('checkbox').forEach(box => expect(box).toBeChecked());
            expect(value('幅（X寸法） (m)')).toBe('0.7');
        });
        it('自分の保存の後に届いた他の変更は反映して伝える', async () => {
            const saved = withFp('fp-2');
            mocks.saved = saved;
            const { rerender } = render(<MemberInputReviewForm member={withFp('fp-1')} />); fillReview();
            fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
            await screen.findByText('入力を保存しました。確認済みにはしていません。');
            rerender(<MemberInputReviewForm member={saved} />);
            rerender(<MemberInputReviewForm member={withFp('fp-3', { depth: 8 })} />);
            expect(value(DEPTH)).toBe('8');
            screen.getAllByRole('checkbox').forEach(box => expect(box).not.toBeChecked());
        });
        it('他の人の根拠の変更も未編集なら入れ直す', () => {
            const review = { basis: 'design', note: '他の人の根拠', level_reference: 'center', level_value_m: 1, level_datum: 'floor', dimensions_checked: true, position_checked: true };
            const { rerender } = render(<MemberInputReviewForm member={withFp('fp-1')} />);
            rerender(<MemberInputReviewForm member={withFp('fp-2', { properties: { input_review: review } })} />);
            expect(value('採用根拠')).toBe('他の人の根拠');
            expect(value('採用寸法の基準')).toBe('design');
            screen.getAllByRole('checkbox').forEach(box => expect(box).not.toBeChecked());
        });
    });
});
