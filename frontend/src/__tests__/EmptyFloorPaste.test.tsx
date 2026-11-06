import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';

const bulkCreateMembers = vi.fn();
vi.mock('@/services/api', () => ({
    membersApi: { bulkCreateMembers: (...args: unknown[]) => bulkCreateMembers(...args) },
}));
const notifyApiError = vi.fn();
vi.mock('@/constants/errorMessages', () => ({
    notifyApiError: (...args: unknown[]) => notifyApiError(...args),
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() } }));

import { toast } from 'sonner';
import { EmptyFloorPaste } from '@/components/spreadsheet/EmptyFloorPaste';

const columns = ['name', 'width', 'depth', 'height', 'pos_x', 'pos_y', 'pos_z'] as const;
const coerce = (columnId: string, raw: unknown) => {
    if (columnId === 'name') return { ok: true, value: raw };
    const value = Number(raw);
    return Number.isFinite(value) ? { ok: true, value } : { ok: false, reason: `${columnId} が数値ではありません` };
};

const setup = () => {
    const onCreated = vi.fn().mockResolvedValue(undefined);
    render(<EmptyFloorPaste floorId="f1" floorName="1F" columns={columns} coerce={coerce} onCreated={onCreated} />);
    return { onCreated };
};
const paste = (text: string) => fireEvent.change(screen.getByLabelText('貼り付ける表'), { target: { value: text } });
const chooseType = (value: string) => fireEvent.change(screen.getByLabelText('貼り付ける部材の種別'), { target: { value } });

describe('空の階への貼り付け', () => {
    beforeEach(() => { bulkCreateMembers.mockReset().mockResolvedValue([]); notifyApiError.mockReset(); });

    it('追加できたら再読み込みに失敗しても本文を消し、もう一度押して重複させない', async () => {
        const onCreated = vi.fn().mockResolvedValue(false);
        render(<EmptyFloorPaste floorId="f1" floorName="1F" columns={columns} coerce={coerce} onCreated={onCreated} />);
        chooseType('COL');
        paste('C1\t0.9\t1.0\t3.3');
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: '1 件を追加する' })); });
        expect(bulkCreateMembers).toHaveBeenCalledTimes(1);
        expect((screen.getByLabelText('貼り付ける表') as HTMLTextAreaElement).value).toBe('');
        expect(screen.getByRole('button', { name: '0 件を追加する' })).toBeDisabled();
        expect(vi.mocked(toast.warning).mock.calls.at(-1)?.[0]).toContain('再読み込み');
    });

    it('再読み込みが例外でも同じ（追加済みなので失敗の通知にしない）', async () => {
        const onCreated = vi.fn().mockRejectedValue(new Error('network'));
        render(<EmptyFloorPaste floorId="f1" floorName="1F" columns={columns} coerce={coerce} onCreated={onCreated} />);
        chooseType('COL');
        paste('C1\t0.9\t1.0\t3.3');
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: '1 件を追加する' })); });
        expect((screen.getByLabelText('貼り付ける表') as HTMLTextAreaElement).value).toBe('');
        expect(notifyApiError).not.toHaveBeenCalled();
        expect(vi.mocked(toast.warning).mock.calls.at(-1)?.[0]).toContain('再読み込み');
    });

    it('追加に失敗したら本文を残し、1 件も追加していないと伝える', async () => {
        bulkCreateMembers.mockRejectedValue(new Error('boom'));
        const { onCreated } = setup();
        chooseType('COL');
        paste('C1\t0.9\t1.0\t3.3');
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: '1 件を追加する' })); });
        expect((screen.getByLabelText('貼り付ける表') as HTMLTextAreaElement).value).toContain('C1');
        expect(notifyApiError).toHaveBeenCalledTimes(1);
        expect(onCreated).not.toHaveBeenCalled();
    });

    it('種別を選ぶまで追加できない（既定の種別を入れない）', () => {
        setup();
        paste('C1\t0.9\t1.0\t3.3');
        expect(screen.getByRole('button', { name: '1 件を追加する' })).toBeDisabled();
        chooseType('COL');
        expect(screen.getByRole('button', { name: '1 件を追加する' })).toBeEnabled();
    });

    it('確定で一括作成を 1 回呼ぶ。空欄の寸法は送らない', async () => {
        const { onCreated } = setup();
        paste('C1\t0.9\t\t3.3\nC2\t0.8\t0.8\t3.3\t5\t6');
        chooseType('COL');
        const table = screen.getByRole('table', { name: '貼り付けた内容の確認' });
        expect(table.textContent).toContain('未入力');
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: '2 件を追加する' })); });
        expect(bulkCreateMembers).toHaveBeenCalledTimes(1);
        const [floorId, rows] = bulkCreateMembers.mock.calls[0];
        expect(floorId).toBe('f1');
        expect(rows).toEqual([
            { type: 'COL', name: 'C1', width: 0.9, height: 3.3, pos_x: 0, pos_y: 0, pos_z: 0 },
            { type: 'COL', name: 'C2', width: 0.8, depth: 0.8, height: 3.3, pos_x: 5, pos_y: 6, pos_z: 0 },
        ]);
        expect('depth' in rows[0]).toBe(false);
        expect(onCreated).toHaveBeenCalledTimes(1);
    });

    it('不正な行が 1 行でもあれば部分保存しない', () => {
        setup();
        paste('C1\t0.9\t1.0\t3.3\nC2\tabc');
        chooseType('COL');
        expect(screen.getByRole('alert', { name: '貼り付けの問題' }).textContent).toContain('2行目');
        const button = screen.getByRole('button', { name: '1 件を追加する' });
        expect(button).toBeDisabled();
        fireEvent.click(button);
        expect(bulkCreateMembers).not.toHaveBeenCalled();
    });

    it('サーバーが拒否したら読み直さず、1 件も入っていないと伝える', async () => {
        bulkCreateMembers.mockRejectedValue(new Error('422'));
        const { onCreated } = setup();
        paste('C1\t0.9\t1.0\t3.3');
        chooseType('COL');
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: '1 件を追加する' })); });
        expect(onCreated).not.toHaveBeenCalled();
        expect(String(notifyApiError.mock.calls[0][1].fallback)).toContain('1 件も追加していません');
    });
});
