import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ drawingCoverage: vi.fn(), confirmDrawingCoverage: vi.fn() }));
vi.mock('@/services/api', () => ({ projectsApi: mocks }));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({ currentProject: { floors: [{ members: [{ id: 'm1', name: 'FG1基礎' }, { id: 'm2', name: 'FG1土間' }] }] } }) }));
import { DrawingCoverageReview } from './DrawingCoverageReview';
const coverage = { fingerprint: 'geometry-now', required: true, is_confirmed: false, pages: [
    { drawing_id: 'd1', filename: '基礎.pdf', page: 1, member_count: 2 },
    { drawing_id: 'd2', filename: '土間.pdf', page: 1, member_count: 0 },
], possible_duplicates: [['m1', 'm2']], unassigned_count: 1, review: null };
beforeEach(() => { vi.resetAllMocks(); mocks.drawingCoverage.mockResolvedValue(coverage); });
afterEach(cleanup);
describe('図面全体照合', () => {
    it('抽出0件の頁と重複候補を表示し、チェックだけでは保存しない', async () => {
        render(<DrawingCoverageReview projectId="p1" onSaved={vi.fn()} />);
        expect(await screen.findByRole('link', { name: '土間.pdf — 1頁' })).toBeVisible();
        expect(screen.getByText('FG1基礎 / FG1土間')).toBeVisible();
        fireEvent.click(screen.getByRole('checkbox'));
        expect(screen.getByRole('button', { name: '図面全体の照合を保存' })).toBeDisabled();
        expect(mocks.confirmDrawingCoverage).not.toHaveBeenCalled();
    });
    it('現在指紋と根拠を保存し、変更後の指紋競合は成功扱いしない', async () => {
        const onSaved = vi.fn(); mocks.confirmDrawingCoverage.mockRejectedValue({ response: { status: 409, data: { detail: '図面・部材が変更されました。再照合してください' } } });
        render(<DrawingCoverageReview projectId="p1" onSaved={onSaved} />);
        const note = await screen.findByLabelText('図面全体の照合根拠');
        fireEvent.change(note, { target: { value: '土間1頁の欠落を追記し基礎FG1の再掲は除外' } });
        fireEvent.click(screen.getByRole('checkbox')); fireEvent.click(screen.getByRole('button', { name: '図面全体の照合を保存' }));
        await waitFor(() => expect(mocks.confirmDrawingCoverage).toHaveBeenCalledWith('p1', { fingerprint: 'geometry-now', checked: true, note: '土間1頁の欠落を追記し基礎FG1の再掲は除外' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('再照合'); expect(onSaved).not.toHaveBeenCalled();
        expect(screen.getByRole('checkbox')).not.toBeChecked();
    });
    it('成功後はサーバーの確認済み状態を再取得する', async () => {
        const onSaved = vi.fn(); mocks.confirmDrawingCoverage.mockResolvedValue({});
        render(<DrawingCoverageReview projectId="p1" onSaved={onSaved} />);
        fireEvent.change(await screen.findByLabelText('図面全体の照合根拠'), { target: { value: '全2頁を図面と照合済み' } });
        fireEvent.click(screen.getByRole('checkbox'));
        mocks.drawingCoverage.mockResolvedValue({ ...coverage, is_confirmed: true, review: { note: '全2頁を図面と照合済み' } });
        fireEvent.click(screen.getByRole('button', { name: '図面全体の照合を保存' }));
        expect(await screen.findByText(/図面全体を照合済み/)).toBeVisible(); expect(onSaved).toHaveBeenCalledOnce();
    });
});
