/**
 * 部材表への複数行貼り付け（2026-08-03 段階4-7）
 *
 * 固定する仕様:
 *   - **50行貼ったら50行とも反映される**。旧実装は起点セルから DOM を辿って
 *     値を配っており、部材表は仮想化テーブル（画面に描かれている行しか DOM に無い）
 *     なので十数行で行き止まりになり、残りが無言で捨てられていた。
 *   - 表の行数を超えた分は **黙って捨てず、理由を出す**。
 *   - 単位は m。mm のつもりの 900 は保存せず、理由つきで拒否する。
 *
 * 仮想化を働かせるため jsdom では要素の高さが 0 になる点に注意。
 * このテストは「DOM に描かれている行数」ではなく「更新が呼ばれた回数」を見る
 * ＝ 実装がデータ配列に対して当てていることを直接確かめる。
 */
import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, act } from '@testing-library/react';

vi.mock('sonner', () => ({
    toast: { info: vi.fn(), success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

/**
 * 仮想化を「先頭 RENDERED_ROW_COUNT 行だけ DOM に出す」形に固定する。
 * jsdom は要素の高さが 0 なので本物の仮想化は1行も描かず、
 * 逆に「描画中の行だけ更新される」旧バグを再現できない。
 * ここで実運用と同じ条件（全60行のうち十数行しか DOM に無い）を作る。
 */
const RENDERED_ROW_COUNT = 12;
vi.mock('@tanstack/react-virtual', () => ({
    defaultRangeExtractor: () => [],
    useVirtualizer: ({ count }: { count: number }) => ({
        getTotalSize: () => count * 35,
        getVirtualItems: () =>
            Array.from({ length: Math.min(count, RENDERED_ROW_COUNT) }, (_, i) => ({
                index: i, key: i, start: i * 35, size: 35,
            })),
        scrollToIndex: () => undefined,
        measureElement: () => undefined,
    }),
}));

const bulkCreateMembers = vi.fn().mockResolvedValue([]);
const deleteMember = vi.fn().mockResolvedValue({});
vi.mock('@/services/api', () => ({
    membersApi: {
        delete: (...args: unknown[]) => deleteMember(...args), get: vi.fn(),
        bulkCreateMembers: (...args: unknown[]) => bulkCreateMembers(...args),
    },
}));

// 下部パネルの他タブ・集計は今回の対象外なので軽い置き換えにする
vi.mock('@/components/spreadsheet/CalculationSummaryPanel', () => ({
    CalculationSummaryPanel: () => <div data-testid="summary" />,
}));
vi.mock('@/components/spreadsheet/BreakdownPanel', () => ({
    BreakdownPanel: () => <div data-testid="breakdown" />,
}));
vi.mock('@/components/spreadsheet/BulkEditModal', () => ({
    BulkEditModal: ({ onApply }: { onApply: (updates: Record<string, unknown>) => Promise<void> }) => (
        <button onClick={() => onApply({ width: 0.9 })}>寸法を一括適用</button>
    ),
}));

const updateMember = vi.fn().mockResolvedValue(true);
const updateMembersBy = vi.fn().mockResolvedValue(true);
const batchOk = (items: unknown[]): { ok: boolean; updated: number; skipped: number; conflict?: boolean } =>
    ({ ok: true, updated: items.length, skipped: 0 });
const updateMembersBatch = vi.fn(async (items: unknown[]) => batchOk(items));
const dropMemberHistory = vi.fn();
const deselectMember = vi.fn();
// 1 回の要求に入った部材の変更
const pastedItems = () => updateMembersBatch.mock.calls.flatMap(c => c[0] as Array<{ memberId: string; updates: Record<string, unknown> }>);
const pastedUpdates = () => pastedItems().map(item => item.updates);

const MEMBER_COUNT = 60;

const makeMember = (i: number) => ({
    id: `m${i}`,
    type: 'COL',
    name: `C${i}`,
    width: 0.8,
    depth: 0.8,
    height: 3.0,
    pos_x: 0,
    pos_y: 0,
    pos_z: 0,
    formwork_type: 'NORMAL',
    location_type: 'ABOVE_GROUND',
    formwork_area: 1,
    is_locked: false,
    is_deleted: false,
    is_confirmed: false,
});

const storeState = {
    currentProject: {
        id: 'p1',
        floors: [{
            id: 'f1',
            members: Array.from({ length: MEMBER_COUNT }, (_, i) => makeMember(i)),
        }],
    },
    currentFloorId: 'f1',
    selectedMemberIds: [] as string[],
    selectMember: vi.fn(),
    clearSelection: vi.fn(),
    updateMember,
    updateMembersBy,
    updateMembersBatch,
    dropMemberHistory,
    deselectMember,
    fetchProject: vi.fn(),
    isAiReviewMode: false,
    confidenceThreshold: 0.8,
    setAiReviewMode: vi.fn(),
    setConfidenceThreshold: vi.fn(),
    bulkConfirmMembers: vi.fn(),
    calculationMode: 'standard',
};

vi.mock('@/store/useProjectStore', () => {
    const useProjectStore = (selector?: (s: typeof storeState) => unknown) =>
        selector ? selector(storeState) : storeState;
    // 型枠面積の表示ロジックが getState() を使う
    useProjectStore.getState = () => storeState;
    return { useProjectStore };
});

import { toast } from 'sonner';
import { SpreadsheetPanel } from '@/components/SpreadsheetPanel';
import { parsePasteMatrix } from '@/components/EditableCell';

/** 起点セル（1行目の「幅」列）へ貼り付ける
 *
 * 貼り付けは 1 回の一括要求で保存し、結果を見てから通知するので、
 * マイクロタスクを流し切ってから確かめる。
 */
const pasteInto = async (cell: Element, text: string) => {
    await act(async () => {
        fireEvent.paste(cell, {
            clipboardData: {
                getData: () => text,
            },
        });
        // 逐次 await のチェーンを最後まで流す
        for (let i = 0; i < 200; i++) await Promise.resolve();
    });
};

/** 部材表の「幅」列のセル（先頭行）。名称列は左端の編集セル */
const firstWidthCell = (): Element => {
    // 行の中の編集セルは 名称 → 幅 → 奥 → 高 → X → Y → Z の順に並ぶ
    const cells = document.querySelectorAll('[data-editable-cell]');
    expect(cells.length).toBeGreaterThan(1);
    return cells[1];
};

describe('部材表への複数行貼り付け', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        updateMembersBatch.mockImplementation(async (items: unknown[]) => batchOk(items));
        storeState.currentProject.floors[0].members =
            Array.from({ length: MEMBER_COUNT }, (_, i) => makeMember(i));
    });

    it('50行の貼り付けが50行とも反映される（描画中の行だけで止まらない）', async () => {
        render(<SpreadsheetPanel />);
        // 仮想化により DOM に出ている行は全体より少ない＝旧実装ならここで取りこぼす
        const renderedRows = document.querySelectorAll('[data-ss-row]').length;
        expect(renderedRows).toBeLessThan(50);

        const pasted = Array.from({ length: 50 }, (_, i) => `${1.0 + i / 100}`).join('\n');
        await pasteInto(firstWidthCell(), pasted);

        // 50 行が 1 回の要求に入る。行ごとの保存はしない
        expect(updateMembersBatch).toHaveBeenCalledTimes(1);
        expect(updateMember).not.toHaveBeenCalled();
        expect(pastedItems()).toHaveLength(50);
        // 1行目と50行目が、貼った値そのままで届いている（m 単位・mm 変換なし）
        expect(pastedItems()[0]).toEqual({ memberId: 'm0', updates: { width: 1.0 } });
        expect(pastedItems()[49]).toEqual({ memberId: 'm49', updates: { width: 1.49 } });
    });

    it('複数列（TSV）は右方向にも展開され、全部が 1 回の要求に入る', async () => {
        render(<SpreadsheetPanel />);
        await pasteInto(firstWidthCell(), '0.5\t0.6\t2.5\n0.7\t0.8\t2.6');

        expect(updateMembersBatch).toHaveBeenCalledTimes(1);
        expect(pastedUpdates()).toEqual([
            { width: 0.5, depth: 0.6, height: 2.5 },
            { width: 0.7, depth: 0.8, height: 2.6 },
        ]);
    });

    it('CSV をそのまま貼っても列に展開される', async () => {
        render(<SpreadsheetPanel />);
        await pasteInto(firstWidthCell(), '0.5,0.6,2.5');

        expect(pastedUpdates()).toEqual([
            { width: 0.5, depth: 0.6, height: 2.5 },
        ]);
    });

    it('表の行数を超えた分は黙って捨てず、理由を出す', async () => {
        render(<SpreadsheetPanel />);
        const pasted = Array.from({ length: MEMBER_COUNT + 5 }, () => '1.2').join('\n');
        await pasteInto(firstWidthCell(), pasted);

        expect(pastedItems()).toHaveLength(MEMBER_COUNT);
        const reported = vi.mocked(toast.error).mock.calls.map(c => String(c[0])).join('\n');
        expect(reported).toContain('5 行');
        expect(reported).toContain('表の行数を超えた');
    });

    it('S8: 名称列を含む貼り付けの超過行は「新しい部材」の確認パネルになり、追加で bulk が飛ぶ', async () => {
        render(<SpreadsheetPanel />);
        // 名称列（cells[0]）起点で、既存60行＋新規2行（名称+寸法つき）を貼る
        const nameCell = document.querySelectorAll('[data-editable-cell]')[0];
        const existing = Array.from({ length: MEMBER_COUNT }, (_, i) => `C${i}`);
        const lines = [...existing,
            '新規柱A\t0.9\t1.0\t3.3',
            '新規柱B\t0.75\t0.7\t3.3'].join('\n');
        await pasteInto(nameCell, lines);

        // 確認パネルが開き、勝手には作らない
        expect(bulkCreateMembers).not.toHaveBeenCalled();
        const panel = screen.getByRole('alertdialog');
        expect(panel.textContent).toContain('2 行');
        expect(panel.textContent).toContain('新規柱A');

        // 種別を選んで「追加する」→ bulk が1回・種別つきで飛ぶ
        fireEvent.change(panel.querySelector('select')!, { target: { value: 'PIT' } });
        await act(async () => {
            fireEvent.click(screen.getByText('追加する'));
            for (let i = 0; i < 50; i++) await Promise.resolve();
        });
        expect(bulkCreateMembers).toHaveBeenCalledTimes(1);
        const [floorId, rows] = bulkCreateMembers.mock.calls[0];
        expect(floorId).toBe('f1');
        expect(rows).toHaveLength(2);
        expect(rows[0]).toMatchObject(
            { type: 'PIT', name: '新規柱A', width: 0.9, depth: 1.0, height: 3.3 });
        expect(storeState.fetchProject).toHaveBeenCalled();
    });

    it('S8: 超過行に寸法が無ければ部材を作らず、理由を出す（0で作らない）', async () => {
        render(<SpreadsheetPanel />);
        const nameCell = document.querySelectorAll('[data-editable-cell]')[0];
        const existing = Array.from({ length: MEMBER_COUNT }, (_, i) => `C${i}`);
        // 名称だけの超過行（寸法なし）
        await pasteInto(nameCell, [...existing, '名前だけの行'].join('\n'));

        expect(screen.queryByRole('alertdialog')).toBeNull();
        expect(bulkCreateMembers).not.toHaveBeenCalled();
        const reported = vi.mocked(toast.error).mock.calls.map(c => String(c[0])).join('\n');
        expect(reported).toContain('部材を作れません');
    });

    it('mm のつもりの 900 は保存されず、理由が出る（単位は m）', async () => {
        render(<SpreadsheetPanel />);
        await pasteInto(firstWidthCell(), '900');

        expect(updateMembersBatch).not.toHaveBeenCalled();
        const reported = vi.mocked(toast.error).mock.calls.map(c => String(c[0])).join('\n');
        expect(reported).toContain('900');
        expect(reported).toContain('mm で入力していませんか');
    });

    it('数値として読めない値・負の値は取り込まず、他の行は取り込む', async () => {
        render(<SpreadsheetPanel />);
        await pasteInto(firstWidthCell(), '0.5\nあ\n-1\n0.9');

        expect(pastedUpdates()).toEqual([
            { width: 0.5 }, { width: 0.9 },
        ]);
        const reported = vi.mocked(toast.error).mock.calls.map(c => String(c[0])).join('\n');
        expect(reported).toContain('2 セル');
    });

    it('空欄のセルは「変更しない」（0 で上書きしない）', async () => {
        render(<SpreadsheetPanel />);
        await pasteInto(firstWidthCell(), '0.5\t\t2.5');

        // 奥行は空欄なので updates に入らない（0 で上書きしない）
        expect(pastedUpdates()).toEqual([
            { width: 0.5, height: 2.5 },
        ]);
    });

    describe('貼り付けの結果の通知', () => {
        it('全行保存できたら保存したセル数で成功を伝える', async () => {
            render(<SpreadsheetPanel />);
            await pasteInto(firstWidthCell(), '0.5\t0.6\n0.7\t0.8');
            expect(toast.success).toHaveBeenCalledWith('4 セルに貼り付けました（取り消しは Ctrl+Z 一回で戻せます）');
            expect(toast.warning).not.toHaveBeenCalled();
        });

        it('今の値と同じなら「戻せます」と言わない', async () => {
            updateMembersBatch.mockResolvedValueOnce({ ok: true, updated: 0, skipped: 0 });
            render(<SpreadsheetPanel />);
            await pasteInto(firstWidthCell(), '0.8');
            expect(toast.success).not.toHaveBeenCalled();
            expect(toast.info).toHaveBeenCalledWith('貼り付けた値は今の値と同じです。変更はありません');
        });

        it('保存できなかったら成功を出さず、1 セルも保存していないと伝える', async () => {
            updateMembersBatch.mockResolvedValueOnce({ ok: false, updated: 0, skipped: 0 });
            render(<SpreadsheetPanel />);
            await pasteInto(firstWidthCell(), '0.5\t0.6\n0.7\t0.8');
            expect(toast.success).not.toHaveBeenCalled();
            expect(toast.warning).toHaveBeenCalledWith('貼り付けた 4 セルは保存していません（理由は別の通知を確認してください）');
        });

        it('他の人の変更と重なったら成功を出さず、確認画面で選ぶと伝える', async () => {
            updateMembersBatch.mockResolvedValueOnce({ ok: false, updated: 0, skipped: 0, conflict: true });
            render(<SpreadsheetPanel />);
            await pasteInto(firstWidthCell(), '0.5\n0.7');
            expect(toast.success).not.toHaveBeenCalled();
            expect(vi.mocked(toast.warning).mock.calls[0][0]).toContain('確認画面で選んでください');
        });
    });

    describe('グループ表示の貼り付け', () => {
        it('代表行は同名・同種別の全部材へ広げて 1 回で送る', async () => {
            storeState.currentProject.floors[0].members = [
                { ...makeMember(0), name: 'S' }, { ...makeMember(1), name: 'S' }, { ...makeMember(2), name: 'T' },
            ];
            render(<SpreadsheetPanel />);
            fireEvent.click(screen.getByText('名前でグループ化'));
            await pasteInto(firstWidthCell(), '1.5');
            expect(updateMembersBatch).toHaveBeenCalledTimes(1);
            expect(pastedItems().map(item => item.memberId)).toEqual(['m0', 'm1']);
        });
    });

    describe('一括編集の結果の通知', () => {
        const applyBulkEdit = async () => {
            storeState.selectedMemberIds = ['m0', 'm1', 'm2'];
            render(<SpreadsheetPanel />);
            fireEvent.click(screen.getByLabelText('選択中の3件を一括編集'));
            await act(async () => {
                fireEvent.click(screen.getByText('寸法を一括適用'));
                await Promise.resolve();
            });
            await act(async () => { await Promise.resolve(); });
            storeState.selectedMemberIds = [];
        };

        it('1 回の要求で保存し、成功は結果を見てから出す', async () => {
            await applyBulkEdit();
            expect(updateMembersBatch).toHaveBeenCalledTimes(1);
            expect(updateMember).not.toHaveBeenCalled();
            expect(pastedItems().map(item => item.memberId)).toEqual(['m0', 'm1', 'm2']);
            expect(toast.success).toHaveBeenCalledWith('3件の寸法を更新しました');
            expect(storeState.clearSelection).toHaveBeenCalled();
        });

        it('保存できなければ成功を出さず、選択を残す', async () => {
            updateMembersBatch.mockResolvedValueOnce({ ok: false, updated: 0, skipped: 0 });
            await applyBulkEdit();
            expect(toast.success).not.toHaveBeenCalled();
            expect(toast.warning).toHaveBeenCalledWith('3件とも保存していません（理由は別の通知を確認してください）');
            expect(storeState.clearSelection).not.toHaveBeenCalled();
        });
    });

    describe('一覧からの削除', () => {
        const clickDelete = async () => {
            storeState.selectedMemberIds = ['m0', 'm1', 'm2'];
            render(<SpreadsheetPanel />);
            await act(async () => {
                fireEvent.click(screen.getByLabelText('選択中の3件を削除'));
                for (let i = 0; i < 50; i++) await Promise.resolve();
            });
            storeState.selectedMemberIds = [];
        };

        it('確認文に取り消せないと書き、やめたら何も消さない', async () => {
            const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(false);
            await clickDelete();
            expect(confirmSpy.mock.calls[0][0]).toContain('この操作は取り消せません');
            expect(deleteMember).not.toHaveBeenCalled();
            confirmSpy.mockRestore();
        });

        it('途中で失敗したら数を伝え、消した分の履歴を消し、必ず取り直す', async () => {
            const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true);
            deleteMember.mockResolvedValueOnce({}).mockRejectedValueOnce(new Error('offline')).mockResolvedValueOnce({});
            await clickDelete();
            expect(deleteMember).toHaveBeenCalledTimes(3);
            expect(toast.success).not.toHaveBeenCalled();
            expect(String(vi.mocked(toast.error).mock.calls[0][0])).toContain('3 件中 2 件を削除しました');
            expect(dropMemberHistory).toHaveBeenCalledWith(['m0', 'm2']);
            expect(storeState.fetchProject).toHaveBeenCalledWith('p1');
            confirmSpy.mockRestore();
        });

        it('全部消せたら数を伝え、履歴を消し、取り直す', async () => {
            const confirmSpy = vi.spyOn(window, 'confirm').mockReturnValue(true);
            await clickDelete();
            expect(toast.success).toHaveBeenCalledWith('3 件中 3 件を削除しました');
            expect(dropMemberHistory).toHaveBeenCalledWith(['m0', 'm1', 'm2']);
            expect(storeState.fetchProject).toHaveBeenCalledWith('p1');
            confirmSpy.mockRestore();
        });
    });

    it('部材表の寸法・座標の見出しが m 表記になっている', async () => {
        render(<SpreadsheetPanel />);
        expect(screen.getByText('幅 (m)')).toBeInTheDocument();
        expect(screen.getByText('高 (m)')).toBeInTheDocument();
        expect(screen.getByText('Z (m)')).toBeInTheDocument();
        expect(screen.queryByText('幅 (mm)')).toBeNull();
    });
});

describe('parsePasteMatrix', () => {
    it('末尾の改行だけ落とし、途中の空行は残す', async () => {
        expect(parsePasteMatrix('a\n\nb\n')).toEqual([['a'], [''], ['b']]);
    });

    it('タブがあればタブ区切り。タブが無ければカンマ区切り', async () => {
        expect(parsePasteMatrix('a\tb,c')).toEqual([['a', 'b,c']]);
        expect(parsePasteMatrix('a,b')).toEqual([['a', 'b']]);
    });

    it('CRLF を行区切りとして扱う（Windows の Excel からの貼り付け）', async () => {
        expect(parsePasteMatrix('a\r\nb')).toEqual([['a'], ['b']]);
    });
});
