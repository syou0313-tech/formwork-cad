import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { OpeningListResponse } from '@/services/api';
import type { Opening } from '@/store/useProjectStore';

const mocks = vi.hoisted(() => ({
    list: vi.fn(), create: vi.fn(), update: vi.fn(), bulkCreate: vi.fn(), delete: vi.fn(),
    fetchProject: vi.fn(), error: vi.fn(), success: vi.fn(), warning: vi.fn(),
}));
vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: () => ({ currentProject: { id: 'project-1' }, fetchProject: mocks.fetchProject }),
}));
vi.mock('@/services/api', () => ({
    openingsApi: mocks, apiErrorMessage: (_error: unknown, fallback: string) => fallback,
}));
vi.mock('sonner', () => ({ toast: { error: mocks.error, success: mocks.success, warning: mocks.warning } }));

import { OpeningEditor } from './OpeningEditor';

const opening = (overrides: Partial<Opening> = {}): Opening => ({
    id: 'opening-1', member_id: 'member-1', type: 'WINDOW', name: 'W1', shape: 'rect',
    width: .7, height: .7, offset_x: 1, offset_z: .5, area: .49, is_deducted: true,
    ...overrides,
});
const list = (openings: Opening[] = [], overrides: Partial<OpeningListResponse> = {}): OpeningListResponse => ({
    openings, total: openings.length, warning: null, member_type: 'WAL',
    is_quantity_reflected: true, type_notice: null, ignored_count: 0,
    small_opening_threshold_m2: .2, ...overrides,
});
async function showAdd() {
    render(<OpeningEditor memberId="member-1" memberType="WAL" />);
    fireEvent.click(await screen.findByRole('button', { name: '+ 追加' }));
}

describe('OpeningEditor input and placement contract', () => {
    beforeEach(() => {
        vi.resetAllMocks();
        mocks.list.mockResolvedValue(list());
        mocks.create.mockResolvedValue({ id: 'new-opening' });
        mocks.update.mockResolvedValue({ id: 'opening-1' });
        mocks.bulkCreate.mockResolvedValue({ created: 2, message: '追加しました', warnings: [] });
        mocks.delete.mockResolvedValue({});
        mocks.fetchProject.mockResolvedValue(undefined);
    });
    afterEach(cleanup);

    it.each([
        ['幅 (m)', '0'], ['高さ (m)', ''], ['幅 (m)', '1e309'],
        ['位置X (m)', ''], ['位置Z (m)', '1e309'],
        ['個数', '1.5'], ['個数', '0'], ['個数', '201'],
    ])('%s=%sを既定値へ補正せず拒否する', async (label, value) => {
        await showAdd();
        fireEvent.change(screen.getByLabelText(label), { target: { value } });
        fireEvent.click(screen.getByRole('button', { name: '開口を追加' }));
        expect(mocks.error).toHaveBeenCalledOnce();
        expect(mocks.create).not.toHaveBeenCalled();
        expect(mocks.bulkCreate).not.toHaveBeenCalled();
    });

    it('円形の0直径を拒否する', async () => {
        await showAdd();
        fireEvent.change(screen.getByLabelText('形状'), { target: { value: 'circle' } });
        fireEvent.change(screen.getByLabelText('直径φ (m)'), { target: { value: '0' } });
        fireEvent.click(screen.getByRole('button', { name: '開口を追加' }));
        expect(mocks.error).toHaveBeenCalledWith(expect.stringContaining('直径'));
        expect(mocks.create).not.toHaveBeenCalled();
    });

    it('既存開口の寸法と位置をupdateへ送り、再取得で配置警告を更新する', async () => {
        mocks.list.mockResolvedValueOnce(list([opening({ placement_warning: '他の開口と重なっています' })]))
            .mockResolvedValueOnce(list([opening({ width: 1.2, offset_x: 3 })]));
        render(<OpeningEditor memberId="member-1" memberType="WAL" />);
        fireEvent.click(await screen.findByRole('button', { name: 'W1を編集' }));
        expect(screen.queryByLabelText('個数')).not.toBeInTheDocument();
        fireEvent.change(screen.getByLabelText('幅 (m)'), { target: { value: '1.2' } });
        fireEvent.change(screen.getByLabelText('位置X (m)'), { target: { value: '3' } });
        fireEvent.click(screen.getByRole('button', { name: '変更を保存' }));
        await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('opening-1', {
            type: 'WINDOW', name: 'W1', shape: 'rect', width: 1.2, height: .7, offset_x: 3, offset_z: .5,
        }));
        await waitFor(() => expect(mocks.list).toHaveBeenCalledTimes(2));
        expect(mocks.create).not.toHaveBeenCalled();
        expect(screen.queryByText('他の開口と重なっています')).not.toBeInTheDocument();
    });

    it('案件閾値0.2と0.49㎡のサーバー控除判定を表示する', async () => {
        mocks.list.mockResolvedValue(list([opening()]));
        render(<OpeningEditor memberId="member-1" memberType="WAL" />);
        expect(await screen.findByText(/案件の控除閾値: 0.2m²/)).toBeVisible();
        expect(screen.getByText(/0.49m² （控除）/)).toBeVisible();
        expect(screen.queryByText(/0.5m²以下/)).not.toBeInTheDocument();
    });

    it('読み込み失敗を0件と表示せず、再読み込みできる', async () => {
        mocks.list.mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce(list([opening()]));
        render(<OpeningEditor memberId="member-1" memberType="WAL" />);
        expect(await screen.findByRole('alert')).toHaveTextContent('取得できませんでした');
        expect(screen.queryByText('開口はありません')).not.toBeInTheDocument();
        expect(screen.queryByText('開口部 (0)')).not.toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: '再読み込み' }));
        expect(await screen.findByText('W1')).toBeVisible();
    });

    it('削除後は残る開口も再取得して重複警告を消す', async () => {
        mocks.list.mockResolvedValueOnce(list([
            opening({ placement_warning: '重複しています' }),
            opening({ id: 'opening-2', name: 'W2', placement_warning: '重複しています' }),
        ])).mockResolvedValueOnce(list([opening({ id: 'opening-2', name: 'W2' })]));
        render(<OpeningEditor memberId="member-1" memberType="WAL" />);
        fireEvent.click(await screen.findByRole('button', { name: 'W1を削除' }));
        await waitFor(() => expect(mocks.list).toHaveBeenCalledTimes(2));
        expect(screen.getByText('W2')).toBeVisible();
        expect(screen.queryByText('重複しています')).not.toBeInTheDocument();
    });

    it('編集キャンセル後の追加は既存開口を更新しない', async () => {
        mocks.list.mockResolvedValue(list([opening()]));
        render(<OpeningEditor memberId="member-1" memberType="WAL" />);
        fireEvent.click(await screen.findByRole('button', { name: 'W1を編集' }));
        fireEvent.click(screen.getByRole('button', { name: 'キャンセル' }));
        fireEvent.click(screen.getByRole('button', { name: '+ 追加' }));
        expect(screen.getByLabelText('個数')).toHaveValue(1);
        fireEvent.click(screen.getByRole('button', { name: '開口を追加' }));
        await waitFor(() => expect(mocks.create).toHaveBeenCalledOnce());
        expect(mocks.update).not.toHaveBeenCalled();
    });

    it('処理中の二重送信を防ぐ', async () => {
        let complete!: (value: { id: string }) => void;
        mocks.create.mockReturnValue(new Promise(resolve => { complete = resolve; }));
        await showAdd();
        const button = screen.getByRole('button', { name: '開口を追加' });
        fireEvent.click(button);
        fireEvent.click(button);
        expect(mocks.create).toHaveBeenCalledOnce();
        expect(screen.getByRole('button', { name: '保存中…' })).toBeDisabled();
        expect(screen.getByRole('button', { name: 'キャンセル' })).toBeDisabled();
        await act(async () => complete({ id: 'new-opening' }));
    });

    it('対象外部材の数量に反映されない注意を維持する', async () => {
        mocks.list.mockResolvedValue(list([opening()], {
            member_type: 'COL', is_quantity_reflected: false, type_notice: '柱の開口は型枠数量に反映しません',
        }));
        render(<OpeningEditor memberId="member-1" memberType="COL" />);
        expect(await screen.findByText('柱の開口は型枠数量に反映しません')).toBeVisible();
        expect(screen.getByText(/0.49m² （反映なし）/)).toBeVisible();
    });
});
