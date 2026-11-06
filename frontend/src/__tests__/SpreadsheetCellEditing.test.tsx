/**
 * 部材表のセル入力を、実物のストアと表で通す試験（2026-11-06 B-3）
 *
 * 固定する仕様:
 *   - 保存の後始末（楽観更新・応答・2.5 秒後の再取得）で編集中のセルが閉じない
 *   - 確定した値は、並べ替え・絞り込み・グループ表示・再取得の後でも、見ていた部材へ届く
 *   - 検証は打った文字列から行う（1e3・0x10・1,000 を受けない。全角は受ける）
 *
 * API の値はモック。期待値はすべて手書き。
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { Table } from '@tanstack/react-table';

vi.mock('sonner', () => ({
    toast: { info: vi.fn(), success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));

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

const api = vi.hoisted(() => ({
    patch: vi.fn(),
    batchPatch: vi.fn(),
    get: vi.fn(),
    projectGet: vi.fn(),
    calcGet: vi.fn(),
}));

vi.mock('@/services/api', () => ({
    membersApi: { patch: api.patch, batchPatch: api.batchPatch, get: api.get, delete: vi.fn(), bulkCreateMembers: vi.fn() },
    projectsApi: { get: api.projectGet },
    calculationApi: { get: api.calcGet },
}));

vi.mock('@/components/spreadsheet/CalculationSummaryPanel', () => ({
    CalculationSummaryPanel: () => <div data-testid="summary" />,
}));
vi.mock('@/components/spreadsheet/BreakdownPanel', () => ({ BreakdownPanel: () => null }));
vi.mock('@/components/spreadsheet/BottomFormworkPanel', () => ({ BottomFormworkPanel: () => null }));

// 実物の表を使いつつ、列定義の同一性を見るために table だけ手元に控える
const captured = vi.hoisted(() => ({ table: null as unknown }));
vi.mock('@/components/spreadsheet/SpreadsheetTable', async importOriginal => {
    const actual = await importOriginal<typeof import('@/components/spreadsheet/SpreadsheetTable')>();
    return {
        ...actual,
        SpreadsheetTable: (props: Parameters<typeof actual.SpreadsheetTable>[0]) => {
            captured.table = props.table;
            return <actual.SpreadsheetTable {...props} />;
        },
    };
});

import { toast } from 'sonner';
import { SpreadsheetPanel, coerceCellValue } from '@/components/SpreadsheetPanel';
import { includeActiveRow } from '@/components/spreadsheet/SpreadsheetTable';
import { useProjectStore, type Member } from '@/store/useProjectStore';

const makeMember = (i: number, overrides: Partial<Member> = {}): Member => ({
    id: `m${i}`,
    type: 'COL',
    name: `C${String(i).padStart(2, '0')}`,
    width: 0.8,
    depth: 0.8,
    height: 3,
    pos_x: i,
    pos_y: 0,
    pos_z: 0,
    formwork_type: 'NORMAL',
    location_type: 'ABOVE_GROUND',
    is_locked: false,
    is_deleted: false,
    ...overrides,
} as Member);

const setMembers = (members: Member[], extra: Record<string, unknown> = {}) => {
    useProjectStore.setState({
        currentProject: { id: 'p1', name: 'P', floors: [{ id: 'f1', members }], ...extra } as never,
        currentFloorId: 'f1',
        selectedMemberIds: [],
    } as never);
};

// 保存の要求（単体と一括の両方）を [部材 id, 変更] に開く
const saveCalls = (): Array<[string, Member]> => [
    ...api.patch.mock.calls.map(c => [c[0], c[1].changes] as [string, Member]),
    ...api.batchPatch.mock.calls.flatMap(c => (c[1] as Array<{ member_id: string; changes: Member }>)
        .map(item => [item.member_id, item.changes] as [string, Member])),
];
const clearSaves = () => { api.patch.mockClear(); api.batchPatch.mockClear(); };
const serverMember = (id: string, changes: Record<string, unknown>) => ({
    ...useProjectStore.getState().currentProject?.floors.flatMap(f => f.members).find(m => m.id === id),
    ...changes,
    id,
});

const rowOf = (name: string): HTMLElement => {
    const row = Array.from(document.querySelectorAll('[data-ss-row]'))
        .find(r => r.querySelector('[data-editable-cell]')?.textContent === name
            || (r.querySelector('[data-editable-cell]') as HTMLInputElement | null)?.value === name);
    if (!row) throw new Error(`行が見つかりません: ${name}`);
    return row as HTMLElement;
};
// 名称 → 幅 → 奥 → 高 → X → Y → Z
const COL = { name: 0, width: 1, depth: 2, height: 3, pos_x: 4 } as const;
const cell = (name: string, col: keyof typeof COL) =>
    rowOf(name).querySelectorAll('[data-editable-cell]')[COL[col]] as HTMLElement;
const active = () => document.activeElement as HTMLInputElement;
const rowNames = () => Array.from(document.querySelectorAll('[data-ss-row]'))
    .map(r => r.querySelector('[data-editable-cell]')?.textContent);

let user: ReturnType<typeof userEvent.setup>;

beforeEach(() => {
    vi.clearAllMocks();
    // Testing Library は jest の名前でだけ偽のタイマーを見分けるので、vitest の分を渡す
    vi.stubGlobal('jest', { advanceTimersByTime: (ms: number) => vi.advanceTimersByTime(ms) });
    vi.useFakeTimers({ shouldAdvanceTime: false });
    user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    api.patch.mockImplementation(async (id: string, body: { changes: Record<string, unknown> }) => ({ data: serverMember(id, body.changes) }));
    api.batchPatch.mockImplementation(async (_floorId: string, items: Array<{ member_id: string; changes: Record<string, unknown> }>) => ({
        data: { members: items.map(item => serverMember(item.member_id, item.changes)) },
    }));
    api.get.mockImplementation(async (id: string) => ({
        data: useProjectStore.getState().currentProject!.floors[0].members.find(m => m.id === id),
    }));
    api.projectGet.mockImplementation(async () => ({
        data: { settings: {}, calculation_stale_at: null, calculation_stale_reason: null },
    }));
});

afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    useProjectStore.setState({ currentProject: null, currentFloorId: null, selectedMemberIds: [] } as never);
    document.body.innerHTML = '';
});

const advance = async (ms: number) => {
    await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
};

describe('保存の後始末で編集が閉じない', () => {
    it('別の行の確定から 2.4 秒後に打ち始め、途中で 2.5 秒の再取得が来ても値が残り、その行へ保存される', async () => {
        setMembers([makeMember(1), makeMember(2)]);
        render(<SpreadsheetPanel />);

        await user.click(cell('C01', 'width'));
        await user.keyboard('0.9{Enter}');
        await advance(0);
        expect(saveCalls()).toHaveLength(1);
        expect(saveCalls()[0][0]).toBe('m1');
        expect(saveCalls()[0][1]).toMatchObject({ width: 0.9 });

        await advance(2400);
        clearSaves();

        await user.click(cell('C02', 'depth'));
        await user.keyboard('1.234');
        const input = active();
        expect(input.value).toBe('1.234');

        // ここで 2.5 秒の再取得が届く（新しい部材の配列になる）
        api.get.mockImplementationOnce(async () => ({ data: makeMember(1, { width: 0.9, formwork_area: 5 }) }));
        await advance(200);
        expect(api.get).toHaveBeenCalled();

        expect(active()).toBe(input);
        expect(input.value).toBe('1.234');

        await user.keyboard('5678{Enter}');
        await advance(0);
        expect(saveCalls()).toHaveLength(1);
        expect(saveCalls()[0][0]).toBe('m2');
        expect(saveCalls()[0][1]).toMatchObject({ depth: 1.2345678 });
    });

    it('Enter で下へ移った直後に楽観更新と応答が来ても、フォーカスは移動先に残る', async () => {
        setMembers([1, 2, 3, 4, 5, 6].map(i => makeMember(i)));
        render(<SpreadsheetPanel />);
        await user.click(cell('C01', 'width'));
        for (const [i, v] of ['1.1', '1.2', '1.3', '1.4', '1.5'].entries()) {
            await user.keyboard(`${v}{Enter}`);
            await advance(0);
            expect(document.activeElement?.tagName).toBe('INPUT');
            expect(rowOf(`C0${i + 2}`).contains(document.activeElement)).toBe(true);
        }
        expect(saveCalls().map(c => [c[0], (c[1] as Member).width])).toEqual([
            ['m1', 1.1], ['m2', 1.2], ['m3', 1.3], ['m4', 1.4], ['m5', 1.5],
        ]);
    });

    it('列の cell 関数は部材の更新の前後で同じ（作り直すとセルごと捨てられる）', async () => {
        setMembers([makeMember(1), makeMember(2)]);
        render(<SpreadsheetPanel />);
        const snapshot = () => (captured.table as Table<Member>).getAllColumns()
            .map(c => c.columnDef.cell);
        const before = snapshot();
        await user.click(cell('C01', 'width'));
        await user.keyboard('0.9{Enter}');
        await advance(0);
        const after = snapshot();
        expect(after).toHaveLength(before.length);
        after.forEach((fn, i) => expect(fn).toBe(before[i]));
    });
});

describe('確定した値は見ていた部材へ届く', () => {
    it('並べ替えの逆順でも、画面で見ていた部材へ届く', async () => {
        setMembers([makeMember(1), makeMember(2), makeMember(3)]);
        render(<SpreadsheetPanel />);
        fireEvent.click(screen.getByText(/^名称/));   // 名称の昇順 → 降順
        expect(rowNames()).toEqual(['C03', 'C02', 'C01']);
        await user.click(cell('C03', 'width'));
        await user.keyboard('0.91{Enter}');
        await advance(0);
        expect(saveCalls().map(c => c[0])).toEqual(['m3']);
    });

    it('絞り込み中は絞り込み後の行番号に惑わされない', async () => {
        setMembers([makeMember(1), makeMember(2), makeMember(3)]);
        render(<SpreadsheetPanel />);
        const filter = screen.getByLabelText('部材名称で検索');
        fireEvent.change(filter, { target: { value: 'C03' } });
        await user.click(cell('C03', 'width'));
        await user.keyboard('0.92{Enter}');
        await advance(0);
        expect(saveCalls().map(c => c[0])).toEqual(['m3']);
    });

    it('編集の途中で前の行が増えても、入力中の部材へ届く（行番号で引かない）', async () => {
        setMembers([makeMember(2), makeMember(3)]);
        render(<SpreadsheetPanel />);
        await user.click(cell('C03', 'width'));
        await user.keyboard('0.93');
        const input = active();
        // 再取得で先頭に部材が増えた（行番号が 1 → 2 にずれる）
        act(() => { setMembers([makeMember(1), makeMember(2), makeMember(3)]); });
        expect(active()).toBe(input);
        await user.keyboard('{Enter}');
        await advance(0);
        expect(saveCalls().map(c => c[0])).toEqual(['m3']);
    });

    it('編集の途中で並びが入れ替わっても、入力中の部材へ届く', async () => {
        setMembers([makeMember(1), makeMember(2), makeMember(3)]);
        render(<SpreadsheetPanel />);
        await user.click(cell('C02', 'width'));
        await user.keyboard('0.94');
        // 他の人が名称を変えて並びが変わった（C01 が末尾へ）
        act(() => {
            setMembers([makeMember(1, { name: 'C99' }), makeMember(2), makeMember(3)]);
        });
        await user.keyboard('{Enter}');
        await advance(0);
        expect(saveCalls().map(c => c[0])).toEqual(['m2']);
    });

    it('グループ表示の代表行は同名・同種別の部材すべてへ届き、他の名前へは届かない', async () => {
        setMembers([
            makeMember(1, { name: 'G1' }), makeMember(2, { name: 'G1' }), makeMember(3, { name: 'G2' }),
        ]);
        render(<SpreadsheetPanel />);
        fireEvent.click(screen.getByLabelText('名前でグループ化'));
        await user.click(cell('G1', 'width'));
        await user.keyboard('0.95{Enter}');
        await advance(0);
        expect(saveCalls().map(c => c[0]).sort()).toEqual(['m1', 'm2']);
        expect(saveCalls().every(c => (c[1] as Member).width === 0.95)).toBe(true);
    });

    it('編集中の行がデータから消えると保存せず、値を添えて伝える', async () => {
        setMembers([makeMember(1), makeMember(2)]);
        render(<SpreadsheetPanel />);
        await user.click(cell('C02', 'width'));
        await user.keyboard('0.96');
        act(() => { setMembers([makeMember(1)]); });
        await advance(0);
        expect(saveCalls()).toEqual([]);
        const warned = vi.mocked(toast.warning).mock.calls.map(c => String(c[0])).join('\n');
        expect(warned).toContain('0.96');
        expect(warned).toContain('保存していません');
    });
});

describe('確定で行が作り直されても、消えても、フォーカスを失わない', () => {
    const grid = () => document.querySelector('.spreadsheet-body') as HTMLElement;
    const groups = () => setMembers([
        makeMember(1, { name: 'A1' }), makeMember(2, { name: 'B1' }), makeMember(3, { name: 'B1' }), makeMember(4, { name: 'C1' }),
    ]);

    it('グループの名称を変えて Tab: 作り直された行の幅へ移り、続けて打った値が同じ名前の部材すべてへ届く', async () => {
        groups();
        render(<SpreadsheetPanel />);
        fireEvent.click(screen.getByLabelText('名前でグループ化'));
        await user.click(cell('B1', 'name'));
        await user.keyboard('B9{Tab}');
        await advance(0);
        expect(active().tagName).toBe('INPUT');
        expect(active().getAttribute('data-mode')).toBe('select');
        expect(active().closest('[data-ss-row]')?.getAttribute('data-row-id')).toBe('GROUP:COL:B9');
        expect(active().value).toBe('0.8');   // 幅の列
        await advance(10);
        clearSaves();

        await user.keyboard('7.5{Enter}');
        await advance(0);
        expect(saveCalls().map(c => c[0]).sort()).toEqual(['m2', 'm3']);
        // 変えた項目だけを 1 回の要求で送る。名称は前の確定で保存済み
        expect(api.batchPatch).toHaveBeenCalledTimes(1);
        expect(saveCalls().map(c => c[1])).toEqual([{ width: 7.5 }, { width: 7.5 }]);
        const members = useProjectStore.getState().currentProject!.floors[0].members;
        expect(members.filter(m => m.name === 'B9').map(m => m.width)).toEqual([7.5, 7.5]);
    });

    it('グループの名称を変えて Shift+Tab: 左にセルが無いので、作り直された行の名称に留まる', async () => {
        groups();
        render(<SpreadsheetPanel />);
        fireEvent.click(screen.getByLabelText('名前でグループ化'));
        await user.click(cell('B1', 'name'));
        await user.keyboard('B9{Shift>}{Tab}{/Shift}');
        await advance(0);
        expect(active().closest('[data-ss-row]')?.getAttribute('data-row-id')).toBe('GROUP:COL:B9');
        expect(active().value).toBe('B9');
    });

    it('絞り込みから外れる名称を Tab で確定: 隣の部材へ移らず、知らせて、続けて打った値は保存しない', async () => {
        setMembers([makeMember(1, { name: 'R01' }), makeMember(2, { name: 'R02' })]);
        render(<SpreadsheetPanel />);
        fireEvent.change(screen.getByLabelText('部材名称で検索'), { target: { value: 'R0' } });
        await user.click(cell('R01', 'name'));
        await user.keyboard('ZZZ{Tab}');
        await advance(0);
        expect(document.activeElement).toBe(grid());
        expect(vi.mocked(toast.warning).mock.calls.map(c => String(c[0])).join('\n')).toContain('移動していません');
        await advance(10);
        expect(saveCalls().map(c => [c[0], (c[1] as Member).name])).toEqual([['m1', 'ZZZ']]);
        clearSaves();
        vi.mocked(toast.warning).mockClear();

        await user.keyboard('7.5{Enter}');
        await advance(10);
        expect(saveCalls()).toEqual([]);
        expect(vi.mocked(toast.warning).mock.calls.map(c => String(c[0])).join('\n')).toContain('保存していません');
        expect(useProjectStore.getState().currentProject!.floors[0].members.map(m => m.width)).toEqual([0.8, 0.8]);
    });

    it('選択しているだけの行が消えても BODY に落ちず、打てば保存していないと知らせる', async () => {
        setMembers([makeMember(1), makeMember(2)]);
        render(<SpreadsheetPanel />);
        await user.click(cell('C02', 'width'));
        act(() => { setMembers([makeMember(1)]); });
        await advance(0);
        expect(document.activeElement).toBe(grid());
        expect(toast.warning).not.toHaveBeenCalled();
        await user.keyboard('5');
        expect(saveCalls()).toEqual([]);
        expect(vi.mocked(toast.warning).mock.calls.map(c => String(c[0])).join('\n')).toContain('保存していません');
    });

    it('Enter で別の行へ移る時は引き直さない（移動先の行は残っている）', async () => {
        groups();
        render(<SpreadsheetPanel />);
        fireEvent.click(screen.getByLabelText('名前でグループ化'));
        await user.click(cell('B1', 'name'));
        await user.keyboard('B9{Enter}');
        await advance(0);
        expect(active().closest('[data-ss-row]')?.getAttribute('data-row-id')).toBe('GROUP:COL:C1');
        expect(toast.warning).not.toHaveBeenCalled();
    });
});

describe('表を広げている間のプロパティ欄の置き場所', () => {
    it('操作の帯と集計の欄の外（表の横）に置く。帯の幅を変えないので表が上下に動かない', () => {
        setMembers([makeMember(1)]);
        render(<SpreadsheetPanel sidePanel={<aside data-testid="side" />} />);
        const side = screen.getByTestId('side');
        const toolbar = document.querySelector('.spreadsheet-header') as HTMLElement;
        const summary = screen.getByTestId('summary');
        const body = document.querySelector('.spreadsheet-body') as HTMLElement;
        const box = side.parentElement as HTMLElement;
        expect(box.contains(body)).toBe(true);
        expect(box.contains(toolbar)).toBe(false);
        expect(box.contains(summary)).toBe(false);
    });
});

describe('打った文字列の検証（手書きの独立期待値）', () => {
    const accepted: Array<[string, string, unknown]> = [
        ['width', '３．５', 3.5],
        ['width', '３。５', 3.5],
        ['width', '１２', 12],
        ['width', '3.', 3],
        ['width', '.5', 0.5],
        ['width', '0.8', 0.8],
        ['height', '3.5', 3.5],
        ['depth', '1.2345678', 1.2345678],
        ['pos_x', '－３', -3],
        ['pos_x', 'ー3', -3],
        ['pos_x', '-3', -3],
        ['name', 'G12', 'G12'],
    ];
    for (const [col, raw, expected] of accepted) {
        it(`${col} の「${raw}」は ${String(expected)} として受ける`, () => {
            const r = coerceCellValue(col, raw);
            expect(r.ok).toBe(true);
            expect(r.value).toBe(expected);
        });
    }

    const rejected: Array<[string, string]> = [
        ['width', '1,000'], ['width', '１，０００'], ['width', '1e3'], ['width', '0x10'],
        ['width', 'Infinity'], ['width', ''], ['width', 'あ'], ['width', '-1'], ['width', '900'],
        ['height', '600'], ['height', '101'], ['name', '   '], ['name', '　'],
        // Number() が Infinity になる桁数。保存本文では null に化ける
        ['pos_x', '9'.repeat(400)], ['pos_y', `-${'9'.repeat(400)}`], ['width', '9'.repeat(400)],
    ];
    for (const [col, raw] of rejected) {
        it(`${col} の「${raw.length > 20 ? `${raw.slice(0, 5)}…${raw.length} 文字` : raw}」は拒否する`, () => {
            const r = coerceCellValue(col, raw);
            expect(r.ok).toBe(false);
            expect(r.reason).toBeTruthy();
        });
    }

    it('900 の拒否は mm の助言を添える', () => {
        expect(coerceCellValue('width', '900').reason).toContain('mm で入力していませんか');
    });

    it('高さに 600 と打って Enter すると保存せず編集を続け、Esc で元の値へ戻る', async () => {
        setMembers([makeMember(1), makeMember(2)]);
        render(<SpreadsheetPanel />);
        await user.click(cell('C01', 'height'));
        await user.keyboard('600{Enter}');
        await advance(0);
        expect(saveCalls()).toEqual([]);
        const input = active();
        expect(input.value).toBe('600');
        expect(input.getAttribute('data-mode')).toBe('edit');
        expect(input.getAttribute('aria-invalid')).toBe('true');
        expect(toast.error).toHaveBeenCalledTimes(1);
        await user.keyboard('{Escape}');
        expect(active().value).toBe('3');
        expect(saveCalls()).toEqual([]);
    });
});

describe('空の階への貼り付け', () => {
    it('空の階どうしを切り替えると貼り付けた本文を捨てる（前の階の内容を切替先へ追加しない）', () => {
        useProjectStore.setState({
            currentProject: { id: 'p1', name: 'P', floors: [{ id: 'f1', name: '1F', members: [] }, { id: 'f2', name: '2F', members: [] }] } as never,
            currentFloorId: 'f1',
            selectedMemberIds: [],
        } as never);
        render(<SpreadsheetPanel />);
        fireEvent.change(screen.getByLabelText('貼り付ける表'), { target: { value: 'C1\t0.9\t1.0\t3.3' } });
        fireEvent.change(screen.getByLabelText('貼り付ける部材の種別'), { target: { value: 'COL' } });
        expect((screen.getByLabelText('貼り付ける表') as HTMLTextAreaElement).value).toContain('C1');
        act(() => { useProjectStore.setState({ currentFloorId: 'f2' } as never); });
        expect((screen.getByLabelText('貼り付ける表') as HTMLTextAreaElement).value).toBe('');
        expect((screen.getByLabelText('貼り付ける部材の種別') as HTMLSelectElement).value).toBe('');
    });
});

describe('未入力の寸法と位置', () => {
    it('寸法が null の行は 0 と出さず「未入力」を出し、空のまま確定しても保存しない', async () => {
        setMembers([makeMember(1, { width: null as never, depth: undefined, pos_x: null as never })]);
        render(<SpreadsheetPanel />);
        expect(cell('C01', 'width').textContent).toBe('未入力');
        expect(cell('C01', 'depth').textContent).toBe('未入力');
        expect(cell('C01', 'pos_x').textContent).toBe('未入力');
        await user.click(cell('C01', 'width'));
        await user.keyboard('{F2}{Tab}');
        await advance(0);
        expect(saveCalls()).toEqual([]);
    });

    it('本当の 0 は 0 と出す', () => {
        setMembers([makeMember(1, { pos_x: 0 })]);
        render(<SpreadsheetPanel />);
        expect(cell('C01', 'pos_x').textContent).toBe('0');
    });

    // 寸法なしで作った部材は 0 で保存される。0 が正当な部材型もあるので、判定はサーバーに任せる
    const inputStatus = (missing: string[]) => ({
        input_status: { required_fields: ['width', 'depth', 'height'], missing_fields: missing, issues: [], confirmation_required: false, can_confirm: missing.length === 0, is_confirmed: false },
    }) as Partial<Member>;

    it('サーバーが未入力と判定した寸法は、保存値が 0 でも「未入力」と出し、空のまま確定しても保存しない', async () => {
        setMembers([makeMember(1, { width: 0, depth: 0, height: 3, ...inputStatus(['width', 'depth']) })]);
        render(<SpreadsheetPanel />);
        expect(cell('C01', 'width').textContent).toBe('未入力');
        expect(cell('C01', 'depth').textContent).toBe('未入力');
        expect(cell('C01', 'height').textContent).toBe('3');
        await user.click(cell('C01', 'width'));
        await user.keyboard('{Tab}');
        await advance(0);
        expect(saveCalls()).toEqual([]);
    });

    it('サーバーが未入力としていない寸法の 0 は 0 と出す（0 が正当な部材型）', () => {
        setMembers([makeMember(1, { width: 0, ...inputStatus([]) })]);
        render(<SpreadsheetPanel />);
        expect(cell('C01', 'width').textContent).toBe('0');
    });

    it('表示の丸めで実値を潰さない（0.12345 を表示のまま確定しても保存しない）', async () => {
        setMembers([makeMember(1, { width: 0.12345 })]);
        render(<SpreadsheetPanel />);
        expect(cell('C01', 'width').textContent).toBe('0.123');
        await user.click(cell('C01', 'width'));
        await user.keyboard('{F2}{Enter}');
        await advance(0);
        expect(saveCalls()).toEqual([]);
    });

    it('ロック行と削除済みの行は寸法も位置も編集に入らない', () => {
        setMembers([
            makeMember(1, { is_locked: true }),
            makeMember(2, { is_deleted: true }),
            makeMember(3),
        ]);
        render(<SpreadsheetPanel />);
        const rows = document.querySelectorAll('[data-ss-row]');
        expect(rows[0].querySelectorAll('[data-editable-cell]')).toHaveLength(0);
        expect(rows[1].querySelectorAll('[data-editable-cell]')).toHaveLength(0);
        expect(rows[2].querySelectorAll('[data-editable-cell]')).toHaveLength(7);
    });
});

describe('貼り付けとの共存', () => {
    const paste = async (el: Element, text: string) => {
        await act(async () => {
            fireEvent.paste(el, { clipboardData: { getData: () => text } });
            await vi.advanceTimersByTimeAsync(0);
        });
    };

    it('選択中のセルへ TSV を貼ると複数行が更新され、起点のセルの選択が残る', async () => {
        setMembers([makeMember(1), makeMember(2), makeMember(3)]);
        render(<SpreadsheetPanel />);
        await user.click(cell('C01', 'width'));
        const input = active();
        await paste(input, '0.5\t0.6\n0.7\t0.8');
        expect(saveCalls().map(c => [c[0], (c[1] as Member).width, (c[1] as Member).depth])).toEqual([
            ['m1', 0.5, 0.6],
            ['m2', 0.7, undefined],   // 奥行は今の 0.8 と同じなので送らない
        ]);
        expect(active()).toBe(input);
        expect(input.getAttribute('data-mode')).toBe('select');
    });

    it('並べ替えの逆順でも、貼り付けは見ていた行から下へ当たる', async () => {
        setMembers([makeMember(1), makeMember(2), makeMember(3)]);
        render(<SpreadsheetPanel />);
        fireEvent.click(screen.getByText(/^名称/));
        expect(rowNames()).toEqual(['C03', 'C02', 'C01']);
        await user.click(cell('C02', 'width'));
        await paste(active(), '0.5\n0.7');
        expect(saveCalls().map(c => c[0]).sort()).toEqual(['m1', 'm2'].sort());
        const byId = Object.fromEntries(saveCalls().map(c => [c[0], (c[1] as Member).width]));
        // 逆順の並びは C03, C02, C01。C02 を起点に C02=0.5, C01=0.7
        expect(byId).toEqual({ m2: 0.5, m1: 0.7 });
    });

    it('編集中に 1 値を貼っても部材は更新しない（入力欄への挿入）', async () => {
        setMembers([makeMember(1)]);
        render(<SpreadsheetPanel />);
        await user.click(cell('C01', 'width'));
        await user.keyboard('{F2}');
        await paste(active(), '0.5');
        expect(saveCalls()).toEqual([]);
    });

    it('編集中に TSV を貼ると行列の経路へ行く', async () => {
        setMembers([makeMember(1), makeMember(2)]);
        render(<SpreadsheetPanel />);
        await user.click(cell('C01', 'width'));
        await user.keyboard('{F2}');
        await paste(active(), '0.5\n0.7');
        expect(saveCalls().map(c => c[0])).toEqual(['m1', 'm2']);
    });
});

describe('セルのクリックと行の選択', () => {
    it('セルをクリックすると、その行が選択される（入力欄への差し替えで選択を失わない）', async () => {
        setMembers([makeMember(1), makeMember(2)]);
        render(<SpreadsheetPanel />);
        await user.click(cell('C02', 'width'));
        expect(useProjectStore.getState().selectedMemberIds).toEqual(['m2']);
        expect(active().getAttribute('data-mode')).toBe('select');
    });

    it('矢印キーの移動では選択を変えない', async () => {
        setMembers([makeMember(1), makeMember(2)]);
        render(<SpreadsheetPanel />);
        await user.click(cell('C01', 'width'));
        await user.keyboard('{ArrowDown}');
        expect(rowOf('C02').contains(document.activeElement)).toBe(true);
        expect(useProjectStore.getState().selectedMemberIds).toEqual(['m1']);
    });
});

describe('選択でツールバーの段数を変えない', () => {
    it('未選択でも一括操作の 3 ボタンは描かれていて、押せない。件数の表示は隠れている', () => {
        setMembers([makeMember(1)]);
        render(<SpreadsheetPanel />);
        for (const label of ['選択中の0件を一括編集', '選択中の0件の入力を確認', '選択中の0件を削除']) {
            expect(screen.getByLabelText(label)).toBeDisabled();
        }
        expect(screen.getByText('0 件選択中').className).toContain('invisible');
    });

    it('選択すると同じボタンが押せるようになる', () => {
        setMembers([makeMember(1)]);
        act(() => { useProjectStore.setState({ selectedMemberIds: ['m1'] } as never); });
        render(<SpreadsheetPanel />);
        expect(screen.getByLabelText('選択中の1件を一括編集')).toBeEnabled();
        expect(screen.getByText('1 件選択中').className).not.toContain('invisible');
    });
});

describe('includeActiveRow（編集中の行を仮想化から外さない）', () => {
    it('範囲外なら足して昇順に並べる', () => {
        expect(includeActiveRow([3, 4, 5], 20)).toEqual([3, 4, 5, 20]);
        expect(includeActiveRow([3, 4, 5], 1)).toEqual([1, 3, 4, 5]);
    });
    it('範囲内・null・行が無い時はそのまま', () => {
        expect(includeActiveRow([3, 4, 5], 4)).toEqual([3, 4, 5]);
        expect(includeActiveRow([3, 4, 5], null)).toEqual([3, 4, 5]);
        expect(includeActiveRow([3, 4, 5], -1)).toEqual([3, 4, 5]);
    });
});
