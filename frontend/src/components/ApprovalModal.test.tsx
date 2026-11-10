import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { CalculationScope } from '@/services/api';

const mocks = vi.hoisted(() => ({ calculationScope: vi.fn(), approve: vi.fn(),
    drawingCoverage: vi.fn(), confirmDrawingCoverage: vi.fn(), invalidateCalculation: vi.fn(),
    fetchProject: vi.fn(), success: vi.fn(), error: vi.fn() }));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({
    currentProject: { id: 'p1', settings: {}, floors: [] }, fetchProject: mocks.fetchProject, invalidateCalculation: mocks.invalidateCalculation,
}) }));
vi.mock('@/services/api', () => ({ projectsApi: mocks }));
vi.mock('sonner', () => ({ toast: { success: mocks.success, error: mocks.error } }));
import { ApprovalModal } from './ApprovalModal';

const scope = (level?: 'blocker' | 'review'): CalculationScope => ({
    version: '1', fingerprint: 'current-input', adopted_basis: 'saved_standard',
    issues: level ? [{ code: 'test', level, member_id: 'm1', member_name: 'C1',
        message_ja: '柱の開口は自動控除されません', hint_ja: '別途計算を確認してください' }] : [],
    summary: { blockers: level === 'blocker' ? 1 : 0, reviews: level === 'review' ? 1 : 0,
        can_approve: level !== 'blocker', requires_scope_review: level === 'review' },
});
const approveButton = () => screen.getByRole('button', { name: '承認して確定する' });

describe('Approval calculation scope', () => {
    beforeEach(() => {
        vi.resetAllMocks();
        mocks.calculationScope.mockResolvedValue(scope());
        mocks.drawingCoverage.mockResolvedValue({ required: false, pages: [], possible_duplicates: [], unassigned_count: 0 });
        mocks.approve.mockResolvedValue({ locked_member_count: 1 });
        mocks.invalidateCalculation.mockReturnValue(true);
        mocks.fetchProject.mockResolvedValue(true);
    });
    afterEach(cleanup);

    it('取得失敗を確認済みとせず、再読込後に確定できる', async () => {
        mocks.calculationScope.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(scope());
        render(<ApprovalModal onClose={vi.fn()} />);
        expect(approveButton()).toBeDisabled();
        expect(await screen.findByRole('alert')).toHaveTextContent('取得できません');
        expect(approveButton()).toBeDisabled();
        fireEvent.click(screen.getByRole('button', { name: '再読み込み' }));
        await waitFor(() => expect(approveButton()).toBeEnabled());
    });

    it('未解決エラーは承認ボタンで回避できない', async () => {
        mocks.calculationScope.mockResolvedValue(scope('blocker'));
        render(<ApprovalModal onClose={vi.fn()} />);
        expect(await screen.findByText('修正が必要：C1')).toBeVisible();
        expect(approveButton()).toBeDisabled();
        expect(mocks.approve).not.toHaveBeenCalled();
    });

    it('基準外条件の根拠と選択が両方そろった現在入力だけを送る', async () => {
        mocks.calculationScope.mockResolvedValue(scope('review'));
        render(<ApprovalModal onClose={vi.fn()} />);
        const reason = await screen.findByLabelText('対応範囲外の条件を採用する根拠（必須）');
        expect(approveButton()).toBeDisabled();
        fireEvent.change(reason, { target: { value: '別途計算書のC1控除を照合済み' } });
        expect(approveButton()).toBeDisabled();
        fireEvent.click(screen.getByRole('checkbox'));
        expect(approveButton()).toBeEnabled();
        fireEvent.click(approveButton());
        await waitFor(() => expect(mocks.approve).toHaveBeenCalledWith('p1', {
            safety_factor: 1, comment: '', scope_fingerprint: 'current-input', scope_review: {
                fingerprint: 'current-input', reason: '別途計算書のC1控除を照合済み',
            },
        }));
    });

    it('根拠を書き換えたら採用選択を解除する', async () => {
        mocks.calculationScope.mockResolvedValue(scope('review'));
        render(<ApprovalModal onClose={vi.fn()} />);
        const reason = await screen.findByLabelText('対応範囲外の条件を採用する根拠（必須）');
        fireEvent.change(reason, { target: { value: '図面を照合' } });
        fireEvent.click(screen.getByRole('checkbox'));
        fireEvent.change(reason, { target: { value: '別の条件' } });
        expect(approveButton()).toBeDisabled();
        expect(screen.getByRole('checkbox')).not.toBeChecked();
    });

    it('標準保存値を承認することを明示し、問題なしは追加選択しない', async () => {
        render(<ApprovalModal onClose={vi.fn()} />);
        await waitFor(() => expect(approveButton()).toBeEnabled());
        expect(screen.getByText(/比較表示のNET・差分分析の値は確定対象になりません/)).toBeVisible();
        expect(screen.queryByRole('checkbox')).not.toBeInTheDocument();
        fireEvent.click(approveButton());
        await waitFor(() => expect(mocks.approve).toHaveBeenCalledWith('p1', {
            safety_factor: 1, comment: '', scope_fingerprint: 'current-input',
        }));
    });
    it('図面途中保存後は旧数量を先に失効し、同一案件だけを安全に再取得する', async () => {
        const coverage = { version: 2, fingerprint: 'f1', required: true, is_confirmed: false, review_state: 'none',
            summary: { total_page_count: 1, reviewed_page_count: 0, excluded_page_count: 0, pending_page_count: 1, failed_page_count: 0, unresolved_page_count: 1 },
            issues: ['未確認の頁があります'], pages: [{ drawing_id: 'd1', page: 1, filename: '合成.pdf', member_count: 0,
                status: 'pending', note: '', content_sha256: null, classification_role: null, classification_failed: false }],
            possible_duplicates: [], unassigned_count: 0, review: null,
        };
        mocks.drawingCoverage.mockResolvedValue(coverage);
        mocks.confirmDrawingCoverage.mockResolvedValue({ ...coverage, fingerprint: 'f2' });
        render(<ApprovalModal onClose={vi.fn()} />);
        fireEvent.click(await screen.findByRole('button', { name: '途中保存（未完了）' }));
        await waitFor(() => expect(mocks.fetchProject).toHaveBeenCalledWith('p1', { onlyIfCurrent: true }));
        expect(mocks.invalidateCalculation).toHaveBeenCalledWith('p1');
        expect(mocks.invalidateCalculation.mock.invocationCallOrder[0]).toBeLessThan(mocks.fetchProject.mock.invocationCallOrder[0]);
        expect(mocks.calculationScope).toHaveBeenCalledTimes(2);
    });

});
