import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ReadingV2View } from './ReadingV2View';
import { RerunPanel } from './RerunPanel';
import sample from './表示用のまとめ-見本.json';

const api = vi.hoisted(() => ({
    getSummary: vi.fn(),
    getCrop: vi.fn(),
    saveAnswer: vi.fn(),
    getRerun: vi.fn(),
    startRerun: vi.fn(),
}));
vi.mock('./readingV2ViewApi', () => ({ readingV2ViewApi: api }));

const projectId = 'test-project';
const running = { 状態: '流し直し中', 始めた時刻: 't', 流す段: 'S2', 理由: null, 直せなかった答え: [] };
const finished = {
    状態: '済', 始めた時刻: 't', 終えた時刻: 't2', 流す段: 'S2', 理由: null, 直せなかった答え: [],
    結果: {
        前の版: 3, 新しい版: 4,
        閉じた問い: [{ 番号: 'Q-A', 答え: '100', 理由: null }],
        開いたままの答え: [{ 番号: 'Q-B', 答え: '200', 理由: '流し直しで通しが答えを受けず、問いは開いたままです' }],
        確認待ちの答え: [{ 番号: 'Q-C', 答え: { 選んだ: '直す', 理由: '寸法が違う' }, 理由: '直した内容の確認を待っています（人の確認待ち）' }],
        確かめられない答え: [],
        前の一覧に無かった問い: { 件数: 2, 番号: ['Q-D', 'Q-E'], うち管理者宛て: 1, 前の一覧が上限で切れていた: false },
        開いている問い: { 前: 5, 後: 6 },
        管理者宛ての問い: { 前: 1, 後: 2 },
    },
};
const refused = (status: number, message: string, details: unknown) => ({
    response: { status, data: { error: { code: 'READING_RERUN_REFUSED', message, details } } },
});

beforeEach(() => {
    vi.resetAllMocks();
    api.getSummary.mockResolvedValue(structuredClone(sample));
    api.getCrop.mockResolvedValue(new Blob(['切り出し'], { type: 'image/png' }));
    vi.stubGlobal('URL', class extends URL {
        static createObjectURL = () => 'blob:view-crop';
        static revokeObjectURL = vi.fn();
    });
});

afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
    vi.useRealTimers();
});

describe('保存した答えで流し直す', () => {
    it('始めると実行中を示して状態を読み直し、終わったら新しいまとめを読ませて結果を示す', async () => {
        const onDone = vi.fn();
        api.getRerun.mockResolvedValueOnce({ 状態: '未実行' }).mockResolvedValueOnce(running).mockResolvedValue(finished);
        api.startRerun.mockResolvedValue(running);
        render(<RerunPanel projectId={projectId} onDone={onDone} pollMs={10} />);
        const button = await screen.findByRole('button', { name: '答えで流し直す' });
        await userEvent.click(button);
        expect(api.startRerun).toHaveBeenCalledWith(projectId);
        expect(await screen.findByText(/流し直し中です（第 2 段から）/)).toBeVisible();
        expect(button).toBeDisabled();
        const result = await screen.findByRole('status', { name: '流し直しの結果' });
        expect(onDone).toHaveBeenCalledTimes(1);
        expect(result).toHaveTextContent('版 3 → 4');
        expect(result).toHaveTextContent('回答待ち 5 → 6 件');
        expect(result).toHaveTextContent('閉じた問い 1 件');
        expect(result).toHaveTextContent('前の一覧に無かった問い 2 件');
        expect(result).toHaveTextContent('Q-B（答え: 200） — 流し直しで通しが答えを受けず、問いは開いたままです');
        expect(result).toHaveTextContent('Q-C（答え: 直す・寸法が違う） — 直した内容の確認を待っています');
        expect(result).toHaveTextContent('うち一覧の管理者宛て 1 → 2 件');
        expect(result).toHaveTextContent('前の一覧に無かった問い 2 件（うち管理者宛て 1 件）');
        expect(button).toBeEnabled();
    });

    it('失敗した時は理由と、前のまとめのままであることを示し、新しいまとめは読ませない', async () => {
        const onDone = vi.fn();
        api.getRerun.mockResolvedValueOnce(running).mockResolvedValue({
            ...running, 状態: '失敗', 終えた時刻: 't2',
            理由: 'AI の答えが無い問いに来たため止めました（保存済みの答えに無い問い 1 件: Q12-S0-gate）',
            'AI の答えが無い問い': ['Q12-S0-gate'],
        });
        render(<RerunPanel projectId={projectId} onDone={onDone} pollMs={10} />);
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('流し直しに失敗しました: AI の答えが無い問いに来たため止めました');
        expect(alert).toHaveTextContent('前のまとめのままです');
        expect(alert).toHaveTextContent('AI の答えが無い問い: Q12-S0-gate');
        expect(onDone).not.toHaveBeenCalled();
    });

    it('状態を続けて読めない時は、3 回で読み直しを止めて理由を示す', async () => {
        const onDone = vi.fn();
        api.getRerun.mockResolvedValueOnce(running).mockRejectedValue(Object.assign(new Error('x'), { response: { status: 503, data: {} } }));
        render(<RerunPanel projectId={projectId} onDone={onDone} pollMs={10} />);
        expect(await screen.findByText(/読み直しを止めました/)).toBeVisible();
        await new Promise(resolve => setTimeout(resolve, 80));
        expect(api.getRerun).toHaveBeenCalledTimes(4);
        expect(onDone).not.toHaveBeenCalled();
    });

    it('流し直しの元が消えた時は、押す前にボタンを止めて理由を示す', async () => {
        const reason = '流し直しの元が見つかりません（通しの出力先がありません。片付けや入れ替えで消えた可能性があります）';
        api.getRerun.mockResolvedValue({ 状態: '未実行', 流し直しの元: { 使える: false, 理由: reason } });
        render(<RerunPanel projectId={projectId} onDone={vi.fn()} />);
        expect(await screen.findByRole('note')).toHaveTextContent(`流し直せません: ${reason}`);
        expect(screen.getByRole('button', { name: '答えで流し直す' })).toBeDisabled();
        expect(api.startRerun).not.toHaveBeenCalled();
    });

    it('始められない時は理由と直せなかった答えを示し、状態を変えない', async () => {
        api.getRerun.mockResolvedValue({ 状態: '未実行' });
        api.startRerun.mockRejectedValue(refused(422, '流し直せる答えがありません', {
            直せなかった答え: [{ 番号: 'Q-S0-p1-scale-aa', 理由: '縮尺の分母を正の整数で入力してください' }],
        }));
        render(<RerunPanel projectId={projectId} onDone={vi.fn()} />);
        await userEvent.click(await screen.findByRole('button', { name: '答えで流し直す' }));
        const alert = await screen.findByRole('alert');
        expect(alert).toHaveTextContent('流し直せる答えがありません');
        expect(alert).toHaveTextContent('Q-S0-p1-scale-aa — 縮尺の分母を正の整数で入力してください');
        expect(screen.queryByText(/流し直し中です/)).toBeNull();
    });

    it('別の画面で既に実行中なら、拒否応答の状態を使って完了まで追跡する', async () => {
        const onDone = vi.fn();
        api.getRerun.mockResolvedValueOnce({ 状態: '未実行' }).mockResolvedValue(finished);
        api.startRerun.mockRejectedValue(refused(409, 'この案件は流し直し中です', { 流し直し: running }));
        render(<RerunPanel projectId={projectId} onDone={onDone} pollMs={10} />);
        await userEvent.click(screen.getByRole('button', { name: '答えで流し直す' }));
        expect(await screen.findByRole('status', { name: '流し直しの結果' })).toBeVisible();
        expect(onDone).toHaveBeenCalledTimes(1);
    });

    it('画面全体では、流し直し中に開くと状態を読み直し、終わると表示用のまとめを読み直して新しい版を出す', async () => {
        vi.useFakeTimers({ shouldAdvanceTime: true });
        const next = { ...structuredClone(sample), 版: sample.版 + 1 };
        api.getSummary.mockResolvedValueOnce(structuredClone(sample)).mockResolvedValue(next);
        api.getRerun.mockResolvedValueOnce(running).mockResolvedValue(finished);
        render(<ReadingV2View projectId={projectId} initialView="questions" />);
        expect(await screen.findByText(/流し直し中です/)).toBeVisible();
        expect(api.getSummary).toHaveBeenCalledTimes(1);
        await vi.advanceTimersByTimeAsync(5000);
        await waitFor(() => expect(api.getSummary).toHaveBeenCalledTimes(2));
        expect(await screen.findByRole('status', { name: '流し直しの結果' })).toBeVisible();
        await waitFor(() => expect(api.getCrop).toHaveBeenLastCalledWith(
            projectId, 'questions', expect.any(String), sample.原本の指紋, sample.版 + 1,
        ));
    });
});
