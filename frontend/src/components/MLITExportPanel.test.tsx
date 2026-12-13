import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import { MLITExportPanel } from './MLITExportPanel';

const project = { id: 'p1', name: '数量の試験', floors: [] };
const result = {
    project_id: 'p1', total_formwork_area: 8, total_concrete_volume: 1,
    by_floor: {}, by_type: {}, details: [],
    completion: { status: 'partial' as const, calculated_count: 4, excluded_count: 1,
        unconfirmed_count: 2, provisional_count: 3 },
};
const button = (name: string) => screen.getByRole('button', { name });
const download = vi.fn();
const xlsx = '数量表を保存（Excel）';
const pdf = '計算根拠書を保存（PDF）';
const blob = new Blob(['report']);
const response = { data: blob, headers: { 'content-disposition': 'attachment; filename=calculation_p1.xlsx' } };

beforeEach(() => {
    useProjectStore.setState({
        ...useProjectStore.getInitialState(),
        currentProject: project,
        calculationResult: result,
    });
    HTMLDialogElement.prototype.showModal = function () { this.open = true; };
    HTMLDialogElement.prototype.close = function () { this.open = false; };
    URL.createObjectURL = vi.fn(() => 'blob:report');
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
        download(this.href, this.download);
    });
    vi.spyOn(api, 'get').mockResolvedValue(response);
    vi.spyOn(api, 'post').mockRejectedValue(new Error('出力時の書き込みは禁止'));
});
afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    download.mockClear();
});

describe('帳票の出力', () => {
    it.each([
        [xlsx, 'excel'],
        [pdf, 'audit-report'],
        ['社内内訳書を保存（Excel）', 'internal-breakdown'],
        ['数量集計表（総括）', 'mlit/summary'],
        ['符号別数量表（詳細）', 'mlit/detail'],
        ['階別集計表', 'mlit/floor'],
    ])('%s は明示的に押した時に対象の帳票だけを取得する', async (label, path) => {
        if (path === 'audit-report') vi.mocked(api.get).mockResolvedValueOnce({
            data: blob,
            headers: { 'content-disposition': `attachment; filename="audit.pdf"; filename*=UTF-8''${encodeURIComponent('計算根拠報告書.pdf')}` },
        });
        render(<MLITExportPanel onClose={vi.fn()} />);
        expect(api.get).not.toHaveBeenCalled();
        expect(screen.getByRole('dialog', { name: '帳票の出力' })).toHaveTextContent('案件は未承認（下書き）');
        expect(screen.getByText(/数量は未確定/)).toHaveTextContent(/小計 4件（うち仮の数量 3件）.*計算対象外 1件.*入力未確認 2件/);
        fireEvent.click(button(label));
        fireEvent.click(button(label));
        expect(api.get).toHaveBeenCalledTimes(1);
        expect(api.get).toHaveBeenCalledWith(`/api/projects/p1/export/${path}`, { responseType: 'blob', signal: expect.any(AbortSignal) });
        await waitFor(() => expect(download).toHaveBeenCalledWith('blob:report', path === 'audit-report' ? '計算根拠報告書.pdf' : 'calculation_p1.xlsx'));
        expect(api.post).not.toHaveBeenCalled();
        expect(button(label)).toBeEnabled();
    });

    it('図面照合の未確認・処理失敗の件数は一度ずつ示し、ほかの確認理由を残す', () => {
        useProjectStore.setState({ calculationResult: { ...result, completion: { ...result.completion,
            drawing_coverage: {
                status: 'partial', review_state: 'stale', total_page_count: 3, reviewed_page_count: 0,
                pending_page_count: 1, failed_page_count: 2, excluded_page_count: 0, unresolved_page_count: 3,
                issues: ['図面未確認 1頁', '図面処理失敗 2頁', '図面の変更により再確認が必要です'],
            },
        } } });
        render(<MLITExportPanel onClose={vi.fn()} />);
        expect(screen.getAllByText(/未確認 1頁/)).toHaveLength(1);
        expect(screen.getAllByText(/処理失敗 2頁/)).toHaveLength(1);
        expect(screen.getByText('図面の変更により再確認が必要です')).toBeVisible();
    });

    it('承認済みでも数量の未確定・要再計算を隠さず、質問を開ける', () => {
        useProjectStore.setState({
            currentProject: { ...project, settings: { status: 'approved', safety_factor: 1.05 },
                calculation_stale_at: '2026-12-13', calculation_stale_reason: '開口の変更' },
            nextStep: { projectId: 'p1', noMembers: false, action: { key: 'ready', target: 'export', label_ja: '準備完了' } },
        });
        const close = vi.fn();
        render(<MLITExportPanel onClose={close} />);
        expect(screen.getByText('案件は承認済み')).toBeVisible();
        expect(screen.getByText('承認時の安全率 1.05')).toBeVisible();
        expect(screen.getByText(/要再計算（開口の変更）/)).toBeVisible();
        expect(screen.getByText(/数量は未確定/)).toBeVisible();
        expect(screen.queryByText(/準備完了/)).toBeNull();
        fireEvent.click(button('質問の一覧を開く'));
        expect(close).toHaveBeenCalledOnce();
        expect(useProjectStore.getState().questionListOpen).toBe(true);
        expect(api.post).not.toHaveBeenCalled();
    });

    it('別案件の計算・次の作業は出さず、単価を確認する操作ではダウンロードしない', () => {
        useProjectStore.setState({
            calculationResult: { ...result, project_id: '別の案件' },
            nextStep: { projectId: '別の案件', noMembers: false, action: { key: 'fix', target: 'review', label_ja: '別の作業' } },
        });
        const close = vi.fn();
        render(<MLITExportPanel onClose={close} />);
        expect(screen.getByText('数量の確定状態を取得できていません。')).toBeVisible();
        expect(screen.queryByText(/小計|別の作業/)).toBeNull();
        fireEvent.click(button('内訳書で単価を確認'));
        expect(close).toHaveBeenCalledOnce();
        expect(useProjectStore.getState().breakdownRequest).toBe(1);
        expect(api.get).not.toHaveBeenCalled();
    });

    it('保存中は待ち、出力時に初めて判明した要再計算も表示する', async () => {
        useProjectStore.setState({ hasPendingSaves: true });
        vi.mocked(api.get).mockResolvedValueOnce({ data: blob, headers: { 'x-calculation-stale': 'true' } });
        render(<MLITExportPanel onClose={vi.fn()} />);
        expect(button(xlsx)).toBeDisabled();
        expect(button(pdf)).toBeDisabled();
        act(() => useProjectStore.setState({ hasPendingSaves: false }));
        fireEvent.click(button(pdf));
        expect(await screen.findByText(/要再計算のため/)).toBeVisible();
        expect(download).toHaveBeenCalledWith('blob:report', 'report_p1.pdf');
    });

    it('未計算409の理由を表示し、誤ってエラー本文をPDFとして保存しない', async () => {
        const body = new Blob();
        body.text = async () => JSON.stringify({ error: { message: '先に積算を実行してください。' } });
        vi.mocked(api.get).mockRejectedValueOnce({ isAxiosError: true, response: { status: 409, data: body } });
        render(<MLITExportPanel onClose={vi.fn()} />);
        fireEvent.click(button(pdf));
        expect(await screen.findByText('先に積算を実行してください。')).toBeVisible();
        expect(download).not.toHaveBeenCalled();
        expect(button(pdf)).toBeEnabled();
        expect(api.post).not.toHaveBeenCalled();
    });

    it('計算済みの部材がゼロなら注意を出し、正常応答で届いたHTMLも帳票にしない', async () => {
        useProjectStore.setState({ calculationResult: { ...result, completion: {
            status: 'complete', calculated_count: 0, excluded_count: 0, unconfirmed_count: 0,
        } } });
        vi.mocked(api.get).mockResolvedValueOnce({ data: new Blob(['login'], { type: 'text/html' }), headers: {} });
        render(<MLITExportPanel onClose={vi.fn()} />);
        expect(screen.getByText(/計算済みの部材がありません/)).toBeVisible();
        fireEvent.click(button(xlsx));
        expect(await screen.findByText(/帳票のファイルを取得できません/)).toBeVisible();
        expect(download).not.toHaveBeenCalled();
    });

    it('作成中に閉じたら取得を中止し、遅れて応答が届いても保存しない', async () => {
        const close = vi.fn();
        render(<MLITExportPanel onClose={close} />);
        fireEvent.click(button(pdf));
        fireEvent.click(button('中止して閉じる'));
        await act(async () => {});
        expect(close).toHaveBeenCalledOnce();
        expect(vi.mocked(api.get).mock.calls[0][1]?.signal?.aborted).toBe(true);
        expect(download).not.toHaveBeenCalled();
    });

    it('別案件に移った後に前の帳票の取得が終わっても保存しない', async () => {
        let finish!: () => void;
        vi.mocked(api.get).mockReturnValueOnce(new Promise(resolve => {
            finish = () => resolve(response);
        }));
        const close = vi.fn();
        render(<MLITExportPanel onClose={close} />);
        fireEvent.click(button(xlsx));
        expect(button('中止して閉じる')).toBeVisible();
        act(() => useProjectStore.setState({ currentProject: { ...project, id: 'p2' } }));
        expect(close).toHaveBeenCalledOnce();
        expect(screen.queryByRole('dialog')).toBeNull();
        expect(vi.mocked(api.get).mock.calls[0][1]?.signal?.aborted).toBe(true);
        await act(async () => { finish(); });
        expect(download).not.toHaveBeenCalled();
    });
});
