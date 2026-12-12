import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import type { ScheduleReviewItem } from '@/services/api';
import { ScheduleReviewPanel } from './ScheduleReviewPanel';

const mocks = vi.hoisted(() => ({
    review: vi.fn(), applyReview: vi.fn(), fetchProject: vi.fn(),
}));
vi.mock('@/services/api', () => ({ schedulesApi: mocks }));
vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: (selector: (store: typeof mocks) => unknown) => selector(mocks),
}));

const candidate: ScheduleReviewItem = {
    id: 'm1', name: 'C1', floor: '2F', page: 4, scope: '共通', symbol: 'C1', schedule_page: 8,
    current: { type: 'COL', width: 0, depth: 0.5, height: 3 }, changes: { width: 0.55 },
    status: 'candidate', token: 'check1', message: '幅を反映できます。',
};
const items = [
    candidate, { ...candidate, id: 'm2', name: 'C2', token: 'check2' },
    { ...candidate, id: 'm3', status: 'protected', token: null, message: '確認済みです。' },
    { ...candidate, id: 'm4', status: 'steel', token: null, message: '鉄骨です。' },
];

beforeEach(() => {
    vi.clearAllMocks();
    mocks.review.mockResolvedValue({ can_apply: true, items });
    mocks.applyReview.mockResolvedValue({ applied: 1, needs_recalculation: true });
    mocks.fetchProject.mockResolvedValue(true);
});

it('伏図と断面のページ・変更前後を見て人が選んだ行だけを反映し、再計算を案内する', async () => {
    render(<ScheduleReviewPanel projectId="p1" />);
    expect(await screen.findByText('反映候補 2件 要確認 2件')).toBeInTheDocument();
    expect(screen.getAllByText(/伏図4頁/)).toHaveLength(4);
    expect(screen.getAllByText(/共通.*8頁/)).toHaveLength(4);
    expect(screen.getAllByText(/X方向 未入力 → 550 mm/)).toHaveLength(4);
    expect(screen.getAllByRole('checkbox')).toHaveLength(3);
    expect(screen.getByRole('button', { name: '選択した0件を反映' })).toBeDisabled();
    fireEvent.click(screen.getByRole('checkbox', { name: '反映候補をすべて選択' }));
    fireEvent.click(screen.getByRole('checkbox', { name: '2F C2 の候補 2' }));
    expect(mocks.applyReview).not.toHaveBeenCalled();
    mocks.review.mockResolvedValueOnce({ can_apply: true, items: [] });
    fireEvent.click(screen.getByRole('button', { name: '選択した1件を反映' }));
    expect(await screen.findByText(/1件に反映しました。.*再計算/)).toBeInTheDocument();
    expect(mocks.applyReview).toHaveBeenCalledWith('p1', { m1: 'check1' });
    expect(mocks.fetchProject).toHaveBeenCalledWith('p1', { onlyIfCurrent: true });
    expect(await screen.findByText(/差分や不足はありません/)).toBeInTheDocument();
});

it('確認後に断面が変わった場合は最新の候補を未選択の状態で出す', async () => {
    mocks.applyReview.mockRejectedValueOnce({ response: { status: 409, data: { detail: '選び直してください。' } } });
    render(<ScheduleReviewPanel projectId="p1" />);
    fireEvent.click(await screen.findByRole('checkbox', { name: '2F C1 の候補 1' }));
    fireEvent.click(screen.getByRole('button', { name: '選択した1件を反映' }));
    expect(await screen.findByText('選び直してください。')).toBeInTheDocument();
    await waitFor(() => expect(mocks.review).toHaveBeenCalledTimes(2));
    expect(await screen.findByRole('button', { name: '選択した0件を反映' })).toBeDisabled();
    expect(mocks.fetchProject).not.toHaveBeenCalled();
});

it('処理中は照合を待ち、閲覧のみの案件には反映操作を出さない', async () => {
    mocks.review.mockResolvedValueOnce({ can_apply: false, items });
    const { rerender } = render(<ScheduleReviewPanel disabled projectId="p1" />);
    expect(mocks.review).not.toHaveBeenCalled();
    rerender(<ScheduleReviewPanel projectId="p1" />);
    expect(await screen.findByText(/この案件は閲覧のみ/)).toBeInTheDocument();
    expect(screen.queryByRole('checkbox')).toBeNull();
    expect(screen.queryByRole('button', { name: /を反映/ })).toBeNull();
});
