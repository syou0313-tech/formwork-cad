import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DrawingCoverage } from '@/services/api';

const mocks = vi.hoisted(() => ({ drawingCoverage: vi.fn(), confirmDrawingCoverage: vi.fn(), approved: false }));
vi.mock('@/services/api', () => ({ projectsApi: mocks }));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({ currentProject: {
    settings: { status: mocks.approved ? 'approved' : 'draft' },
    floors: [{ members: [{ id: 'm1', name: 'FG1基礎' }, { id: 'm2', name: 'FG1土間' }] }],
} }) }));
import { DrawingCoverageReview } from './DrawingCoverageReview';

const coverage: DrawingCoverage = {
    version: 2, fingerprint: 'geometry-now', required: true, is_confirmed: false, review_state: 'none',
    summary: { total_page_count: 2, reviewed_page_count: 0, excluded_page_count: 0, pending_page_count: 2, failed_page_count: 0, unresolved_page_count: 2 },
    issues: ['未確認の頁があります'],
    pages: [
        { drawing_id: 'd1', filename: '基礎.pdf', page: 1, member_count: 2, content_sha256: 'hash1', classification_role: 'foundation', classification_failed: false, status: 'pending', note: '' },
        { drawing_id: 'd2', filename: '土間.pdf', page: 1, member_count: 0, content_sha256: 'hash2', classification_role: null, classification_failed: false, status: 'pending', note: '' },
    ], possible_duplicates: [['m1', 'm2']], unassigned_count: 1, review: null,
};
const fullButton = () => screen.getByRole('button', { name: '全頁を確認して照合完了' });
const draftButton = () => screen.getByRole('button', { name: '途中保存（未完了）' });
function reviewPage(filename: string, status = 'reviewed', note = '原図の対象範囲と部材を照合') {
    fireEvent.change(screen.getByLabelText(`${filename} 1頁の確認状態`), { target: { value: status } });
    fireEvent.change(screen.getByLabelText(`${filename} 1頁の確認根拠`), { target: { value: note } });
}
async function fillComplete() {
    await screen.findByLabelText('図面全体の照合根拠');
    reviewPage('基礎.pdf');
    reviewPage('土間.pdf', 'excluded', '表紙のため数量対象外');
    fireEvent.change(screen.getByLabelText('図面全体の照合根拠'), { target: { value: '全2頁の拾い漏れ・再掲を原図と照合済み' } });
    fireEvent.click(screen.getByRole('checkbox'));
}
beforeEach(() => { vi.resetAllMocks(); mocks.approved = false; mocks.drawingCoverage.mockResolvedValue(structuredClone(coverage)); });
afterEach(cleanup);

describe('頁別の図面全体照合', () => {
    it('抽出0件の頁・重複候補と未確認理由を表示し、一括チェックだけでは完了できない', async () => {
        render(<DrawingCoverageReview projectId="p1" onSaved={vi.fn()} />);
        expect(await screen.findByRole('link', { name: '土間.pdf — 1頁' })).toHaveAttribute('href', '/api/projects/p1/drawings/d2/pages/1/image');
        expect(screen.getByText('FG1基礎 / FG1土間')).toBeVisible();
        expect(screen.getByText('未確認の頁があります')).toBeVisible();
        fireEvent.change(screen.getByLabelText('図面全体の照合根拠'), { target: { value: '一括確認だけ' } });
        expect(screen.getByRole('checkbox')).toBeDisabled();
        expect(fullButton()).toBeDisabled();
        expect(mocks.confirmDrawingCoverage).not.toHaveBeenCalled();
    });
    it('未確認を残す途中保存は全頁を明示し checked:false を送る', async () => {
        const onSaved = vi.fn(); mocks.confirmDrawingCoverage.mockResolvedValue({ ...coverage, fingerprint: 'saved-new' });
        render(<DrawingCoverageReview projectId="p1" onSaved={onSaved} />);
        await screen.findByLabelText('図面全体の照合根拠');
        reviewPage('基礎.pdf'); fireEvent.click(draftButton());
        await waitFor(() => expect(mocks.confirmDrawingCoverage).toHaveBeenCalledWith('p1', {
            fingerprint: 'geometry-now', checked: false, note: '', pages: [
                { drawing_id: 'd1', page: 1, status: 'reviewed', note: '原図の対象範囲と部材を照合' },
                { drawing_id: 'd2', page: 1, status: 'pending', note: '' },
            ],
        }));
        expect(await screen.findByText('途中保存しました。図面全体の照合完了にはしていません。')).toBeVisible();
        expect(onSaved).toHaveBeenCalledOnce();
    });
    it('確認済み・対象外・確認不能には頁の根拠が必要', async () => {
        render(<DrawingCoverageReview projectId="p1" onSaved={vi.fn()} />);
        await screen.findByLabelText('図面全体の照合根拠');
        for (const status of ['reviewed', 'excluded', 'failed']) {
            reviewPage('土間.pdf', status, '   ');
            expect(draftButton()).toBeDisabled(); expect(fullButton()).toBeDisabled();
        }
        reviewPage('土間.pdf', 'failed', '解像度不足で読めない');
        expect(draftButton()).toBeEnabled(); expect(fullButton()).toBeDisabled();
    });
    it('紐付いた部材のある頁を対象外にしない', async () => {
        render(<DrawingCoverageReview projectId="p1" onSaved={vi.fn()} />);
        const select = await screen.findByLabelText('基礎.pdf 1頁の確認状態');
        expect(select.querySelector('option[value="excluded"]')).toBeDisabled();
        // Guard even if an event is dispatched for the disabled option.
        reviewPage('基礎.pdf', 'excluded');
        expect(draftButton()).toBeDisabled(); expect(fullButton()).toBeDisabled();
    });
    it('分類失敗は原図確認と区別し、失敗状態を既読へ変えない', async () => {
        mocks.drawingCoverage.mockResolvedValue({ ...coverage, pages: [coverage.pages[0], { ...coverage.pages[1], status: 'failed', note: '画像を確認できない', classification_failed: true }] });
        render(<DrawingCoverageReview projectId="p1" onSaved={vi.fn()} />);
        expect(await screen.findByText('分類失敗（人の原図確認とは別）')).toBeVisible();
        expect(screen.getByLabelText('土間.pdf 1頁の確認状態')).toHaveValue('failed');
        expect(screen.getByRole('checkbox')).toBeDisabled();
        reviewPage('基礎.pdf'); reviewPage('土間.pdf');
        expect(screen.getByText('分類失敗（人の原図確認とは別）')).toBeVisible();
        fireEvent.change(screen.getByLabelText('図面全体の照合根拠'), { target: { value: 'AI分類失敗頁も人が原図確認済み' } });
        expect(screen.getByRole('checkbox')).toBeEnabled();
    });
    it.each(['legacy', 'stale'] as const)('%s の参考根拠を保持するが頁はサーバーの未確認状態を使う', async review_state => {
        mocks.drawingCoverage.mockResolvedValue({ ...coverage, review_state, review: { note: '以前の全体確認根拠' }, issues: ['再確認が必要です'] });
        render(<DrawingCoverageReview projectId="p1" onSaved={vi.fn()} />);
        expect(await screen.findByLabelText('図面全体の照合根拠')).toHaveValue('以前の全体確認根拠');
        expect(screen.getByLabelText('基礎.pdf 1頁の確認状態')).toHaveValue('pending');
        expect(screen.getByText('再確認が必要です')).toBeVisible(); expect(fullButton()).toBeDisabled();
    });
    it('全頁terminalと全体根拠を揃えて保存し、返された指紋と状態を採用する', async () => {
        const onSaved = vi.fn();
        const saved = { ...coverage, fingerprint: 'new-review-fingerprint', is_confirmed: true, review_state: 'current', issues: [],
            pages: coverage.pages.map(page => ({ ...page, status: 'reviewed', note: 'サーバーに保存済み' })), review: { note: '保存済み全体根拠' } };
        mocks.confirmDrawingCoverage.mockResolvedValue(saved);
        render(<DrawingCoverageReview projectId="p1" onSaved={onSaved} />);
        await fillComplete(); fireEvent.click(fullButton());
        await waitFor(() => expect(mocks.confirmDrawingCoverage).toHaveBeenCalledWith('p1', {
            fingerprint: 'geometry-now', checked: true, note: '全2頁の拾い漏れ・再掲を原図と照合済み', pages: [
                { drawing_id: 'd1', page: 1, status: 'reviewed', note: '原図の対象範囲と部材を照合' },
                { drawing_id: 'd2', page: 1, status: 'excluded', note: '表紙のため数量対象外' },
            ],
        }));
        expect(await screen.findByText(/図面全体を照合済み/)).toBeVisible();
        expect(screen.getByLabelText('図面全体の照合根拠')).toHaveValue('保存済み全体根拠');
        fireEvent.click(draftButton());
        await waitFor(() => expect(mocks.confirmDrawingCoverage.mock.calls[1][1].fingerprint).toBe('new-review-fingerprint'));
    });
    it('指紋競合は成功扱いせず編集を保持して再取得を促す', async () => {
        const onSaved = vi.fn(); mocks.confirmDrawingCoverage.mockRejectedValue({ response: { status: 409, data: { detail: '他の確認が更新されました。再照合してください' } } });
        render(<DrawingCoverageReview projectId="p1" onSaved={onSaved} />);
        await fillComplete(); fireEvent.click(fullButton());
        expect(await screen.findByRole('alert')).toHaveTextContent('再照合'); expect(onSaved).not.toHaveBeenCalled();
        expect(screen.getByRole('checkbox')).not.toBeChecked();
        expect(screen.getByLabelText('基礎.pdf 1頁の確認状態')).toHaveValue('reviewed');
        mocks.drawingCoverage.mockResolvedValue({ ...coverage, fingerprint: 'other-editor' });
        fireEvent.click(screen.getByRole('button', { name: '未保存の編集を破棄して再取得' }));
        await waitFor(() => expect(screen.getByLabelText('基礎.pdf 1頁の確認状態')).toHaveValue('pending'));
    });
    it('チェック後の頁編集で同意を解除し、保存中の二重送信を防ぐ', async () => {
        let resolve!: (value: DrawingCoverage) => void;
        mocks.confirmDrawingCoverage.mockReturnValue(new Promise<DrawingCoverage>(done => { resolve = done; }));
        render(<DrawingCoverageReview projectId="p1" onSaved={vi.fn()} />);
        await fillComplete(); reviewPage('土間.pdf', 'excluded', '表紙と凡例のみ');
        expect(screen.getByRole('checkbox')).not.toBeChecked();
        fireEvent.click(screen.getByRole('checkbox'));
        const button = fullButton(); fireEvent.click(button); fireEvent.click(button);
        expect(mocks.confirmDrawingCoverage).toHaveBeenCalledOnce();
        expect(screen.getByLabelText('基礎.pdf 1頁の確認状態')).toBeDisabled();
        await act(async () => { resolve(coverage); });
    });
    it('承認済みでは全入力と保存を禁止し、保存済みの値を変えない', async () => {
        mocks.approved = true; mocks.drawingCoverage.mockResolvedValue({ ...coverage, review: { note: '承認時の根拠' } });
        render(<DrawingCoverageReview projectId="p1" onSaved={vi.fn()} />);
        expect(await screen.findByText(/先に承認を解除/)).toBeVisible();
        for (const input of screen.getAllByRole('combobox')) expect(input).toBeDisabled();
        for (const input of screen.getAllByRole('textbox')) expect(input).toBeDisabled();
        expect(screen.getByLabelText('図面全体の照合根拠')).toHaveValue('承認時の根拠');
        expect(fullButton()).toBeDisabled(); expect(draftButton()).toBeDisabled();
        expect(mocks.confirmDrawingCoverage).not.toHaveBeenCalled();
    });
    it('図面なしの既存案内を維持し、保存操作を出さない', async () => {
        mocks.drawingCoverage.mockResolvedValue({ ...coverage, required: false, pages: [] });
        render(<DrawingCoverageReview projectId="p1" onSaved={vi.fn()} />);
        expect(await screen.findByText('保存された照合対象の図面はありません。')).toBeVisible();
        expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
    });
    it('案件切替後に遅れて届いた前案件の読取結果を反映しない', async () => {
        let resolve!: (value: DrawingCoverage) => void;
        mocks.drawingCoverage.mockImplementationOnce(() => new Promise<DrawingCoverage>(done => { resolve = done; }));
        const view = render(<DrawingCoverageReview projectId="old" onSaved={vi.fn()} />);
        mocks.drawingCoverage.mockResolvedValue({ ...coverage, required: false, pages: [] });
        view.rerender(<DrawingCoverageReview projectId="new" onSaved={vi.fn()} />);
        await screen.findByText('保存された照合対象の図面はありません。');
        await act(async () => { resolve(coverage); });
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
    });
    it('案件切替後に届いた前案件の保存応答で新案件や完了通知を更新しない', async () => {
        let resolve!: (value: DrawingCoverage) => void;
        const onSaved = vi.fn();
        mocks.confirmDrawingCoverage.mockReturnValue(new Promise<DrawingCoverage>(done => { resolve = done; }));
        const view = render(<DrawingCoverageReview projectId="old" onSaved={onSaved} />);
        await fillComplete(); fireEvent.click(fullButton());
        mocks.drawingCoverage.mockResolvedValue({ ...coverage, required: false, pages: [] });
        view.rerender(<DrawingCoverageReview projectId="new" onSaved={onSaved} />);
        await screen.findByText('保存された照合対象の図面はありません。');
        await act(async () => { resolve(coverage); });
        expect(screen.queryByRole('link')).not.toBeInTheDocument();
        expect(onSaved).not.toHaveBeenCalled();
    });

});
