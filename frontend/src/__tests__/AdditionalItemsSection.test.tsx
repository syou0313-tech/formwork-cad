/**
 * 別途計上（2026-08-12 G-2）の入力UI
 *
 * なぜこの機能が要るか:
 *   日本型枠工事業協会の標準見積内訳書は㎡建ての本体が9行に対し
 *   別途計上（補正割増・雑型枠・型枠関連雑）が約58行ある。
 *   製品側は補助項目5種＋特殊型枠7種＋金物手間しか無く、
 *   アンカーボルト・スリーブ・複雑形状の割増を書く場所が無かった。
 *
 * 固定する仕様:
 *   - 「＋ 行を足す」で行が増える。**その時点では保存しない**（名称が空だから）
 *   - 名称を入れた時点で保存され、保存後に内訳書を取り直す（onSaved）
 *   - 名称が空の行は保存対象から外れる（誰も読めない行を内訳書に出さない）
 *   - 労務比率が空欄だと法定福利費が出ないことを画面で伝える
 *   - ✕ で行を消せる
 */
import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

vi.mock('sonner', () => ({
    toast: { info: vi.fn(), success: vi.fn(), error: vi.fn() },
}));

const updateMock = vi.fn();
vi.mock('@/services/api', () => ({
    projectsApi: { update: (...args: unknown[]) => updateMock(...args) },
}));

const setProjectMock = vi.fn();
const refreshProjectStatusMock = vi.fn();
let currentProject: Record<string, unknown> | null = null;
vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: () => ({
        currentProject,
        setProject: setProjectMock,
        refreshProjectStatus: refreshProjectStatusMock,
    }),
}));

import { AdditionalItemsSection } from '@/components/properties/AdditionalItemsSection';

beforeEach(() => {
    updateMock.mockReset().mockResolvedValue({});
    setProjectMock.mockReset();
    refreshProjectStatusMock.mockReset().mockResolvedValue(undefined);
    currentProject = { id: 'p1', settings: {} };
});

describe('別途計上の入力UI', () => {
    it('案件が無ければ何も描かない', () => {
        currentProject = null;
        const { container } = render(<AdditionalItemsSection />);
        expect(container).toBeEmptyDOMElement();
    });

    it('最初は空で、足し方を案内する', () => {
        render(<AdditionalItemsSection />);
        expect(screen.getByText('別途計上')).toBeTruthy();
        expect(screen.getByText(/まだありません/)).toBeTruthy();
    });

    it('行を足しただけでは保存しない（名称が空のため）', () => {
        render(<AdditionalItemsSection />);
        fireEvent.click(screen.getByText('＋ 行を足す'));
        expect(screen.getByPlaceholderText(/項目名/)).toBeTruthy();
        expect(updateMock).not.toHaveBeenCalled();
        // 何をすれば保存されるかを画面で伝える
        expect(screen.getByText('項目名を入れると保存されます')).toBeTruthy();
    });

    it('名称を入れると保存され、保存後に内訳書を取り直す', async () => {
        const onSaved = vi.fn();
        render(<AdditionalItemsSection onSaved={onSaved} />);
        fireEvent.click(screen.getByText('＋ 行を足す'));
        fireEvent.change(screen.getByPlaceholderText(/項目名/), {
            target: { value: 'アンカーボルト取付' },
        });

        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        const [projectId, body] = updateMock.mock.calls[0] as [string, {
            settings: { additional_items: Array<Record<string, unknown>> };
        }];
        expect(projectId).toBe('p1');
        expect(body.settings.additional_items).toHaveLength(1);
        expect(body.settings.additional_items[0].name).toBe('アンカーボルト取付');
        // 入れた行がその場で内訳書に出ないと、効いたのか分からず二重入力を招く
        await waitFor(() => expect(onSaved).toHaveBeenCalled());
        // 保存の後は案件の状態（要再計算の印・settings）をサーバーから読み直す（2026-11-11）
        expect(refreshProjectStatusMock).toHaveBeenCalledTimes(1);
    });

    it('保存に失敗した時は案件の状態を読み直さない', async () => {
        updateMock.mockReset().mockRejectedValue(new Error('offline'));
        render(<AdditionalItemsSection />);
        fireEvent.click(screen.getByText('＋ 行を足す'));
        fireEvent.change(screen.getByPlaceholderText(/項目名/), { target: { value: 'X' } });
        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        await waitFor(() => expect(screen.queryByText('保存中…')).toBeNull());
        expect(refreshProjectStatusMock).not.toHaveBeenCalled();
    });

    it('単価と労務比率は行に直接入れられる（単価マスタに無くても金額が出る）', async () => {
        currentProject = {
            id: 'p1',
            settings: { additional_items: [{ name: 'スリーブ', quantity: 0, unit: 'ヶ所' }] },
        };
        render(<AdditionalItemsSection />);

        fireEvent.change(screen.getByPlaceholderText('単価'), { target: { value: '500' } });
        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        let body = updateMock.mock.calls.at(-1)![1] as {
            settings: { additional_items: Array<Record<string, unknown>> };
        };
        expect(body.settings.additional_items[0].unit_price).toBe(500);

        fireEvent.change(screen.getByPlaceholderText('0.00〜1.00'), { target: { value: '0.7' } });
        await waitFor(() => expect(updateMock.mock.calls.length).toBeGreaterThan(1));
        body = updateMock.mock.calls.at(-1)![1] as {
            settings: { additional_items: Array<Record<string, unknown>> };
        };
        expect(body.settings.additional_items[0].labor_ratio).toBe(0.7);
    });

    it('単価・労務比率を空にすると null で保存する（0 円と区別する）', async () => {
        currentProject = {
            id: 'p1',
            settings: {
                additional_items: [{
                    name: 'スリーブ', quantity: 1, unit: 'ヶ所', unit_price: 500,
                }],
            },
        };
        render(<AdditionalItemsSection />);
        fireEvent.change(screen.getByPlaceholderText('単価'), { target: { value: '' } });

        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        const body = updateMock.mock.calls.at(-1)![1] as {
            settings: { additional_items: Array<Record<string, unknown>> };
        };
        // 0 で保存すると「単価 0 円で登録済み」と区別できなくなる
        expect(body.settings.additional_items[0].unit_price).toBeNull();
    });

    it('労務比率が空欄だと法定福利費が出ないことを画面で伝える', () => {
        currentProject = {
            id: 'p1',
            settings: { additional_items: [{ name: 'スリーブ', quantity: 1, unit: 'ヶ所' }] },
        };
        render(<AdditionalItemsSection />);
        expect(screen.getByText('空欄だと法定福利費が出ません')).toBeTruthy();
    });

    it('✕ で行を消せる', async () => {
        currentProject = {
            id: 'p1',
            settings: {
                additional_items: [
                    { name: 'A', quantity: 1, unit: '式' },
                    { name: 'B', quantity: 2, unit: '式' },
                ],
            },
        };
        render(<AdditionalItemsSection />);
        fireEvent.click(screen.getAllByTitle('この行を消す')[0]);

        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        const body = updateMock.mock.calls.at(-1)![1] as {
            settings: { additional_items: Array<Record<string, unknown>> };
        };
        expect(body.settings.additional_items.map(i => i.name)).toEqual(['B']);
    });

    it('書きかけの行（名称が空）が、他の行の保存で消えない', async () => {
        // 実装レビューで見つけた事故（2026-08-12）:
        //   保存すると settings が更新され、それを依存にした useEffect が発火して
        //   「名称がまだ空の行＝保存対象外なので settings に無い行」が画面から消えた。
        //   2行目を書き足している最中に1行目を直すと、書きかけの2行目が丸ごと飛ぶ。
        currentProject = {
            id: 'p1',
            settings: { additional_items: [{ name: 'A', quantity: 1, unit: '式' }] },
        };
        const { rerender } = render(<AdditionalItemsSection />);

        // 2行目を足す（まだ名称は空＝保存されない）
        fireEvent.click(screen.getByText('＋ 行を足す'));
        expect(screen.getAllByPlaceholderText(/項目名/)).toHaveLength(2);

        // 1行目の備考を直す → 保存が走り、settings が [A] のまま更新される
        fireEvent.change(screen.getAllByPlaceholderText(/備考/)[0], {
            target: { value: '1〜3階分' },
        });
        await waitFor(() => expect(updateMock).toHaveBeenCalled());

        // ストアが更新された状態で再描画されても、書きかけの2行目は残る
        currentProject = {
            id: 'p1',
            settings: {
                additional_items: [{ name: 'A', quantity: 1, unit: '式', remark: '1〜3階分' }],
            },
        };
        rerender(<AdditionalItemsSection />);
        expect(screen.getAllByPlaceholderText(/項目名/)).toHaveLength(2);
    });

    it('既存の案件設定を壊さずに別途計上だけを差し替える', async () => {
        currentProject = {
            id: 'p1',
            settings: { embedded_hardware: [{ type: 'タラップ', quantity: 3 }] },
        };
        render(<AdditionalItemsSection />);
        fireEvent.click(screen.getByText('＋ 行を足す'));
        fireEvent.change(screen.getByPlaceholderText(/項目名/), { target: { value: 'X' } });

        await waitFor(() => expect(updateMock).toHaveBeenCalled());
        const body = updateMock.mock.calls.at(-1)![1] as {
            settings: Record<string, unknown>;
        };
        // 打込み金物手間など他の設定を巻き添えで消さない
        expect(body.settings.embedded_hardware).toBeTruthy();
        expect(body.settings.additional_items).toBeTruthy();
    });
});
