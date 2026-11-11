/**
 * 内訳書プレビューの、型枠の区分（面ごと・2026-11-11）
 *
 * 固定する仕様:
 *   - 「別の行にする」区分を使っている案件だけ、型枠合計のすぐ下に「在来型枠の合計」と区分ごとの合計を出す
 *   - 見出しの帯（説明・件数の知らせ・型枠合計）は今までと同じ。使っていない案件で足すのは
 *     「型枠の区分と範囲」のボタンの帯だけ
 *   - 底面の面積が分からず、底面の区分へ分けられなかった部材は、件数を出す（推測で分けない）
 *   - 通り芯の範囲を判定できず、決まりを当てられなかった部材も、同じ形で件数を出す
 *   - 特殊型枠（溝・釜場など）がある案件は、型枠合計の内訳の最後に特殊型枠の合計を出す
 *     （在来型枠の合計 ＋ 別の行にする区分 ＋ 特殊型枠 ＝ 型枠合計）
 *   - 「型枠の区分と範囲」から画面を開け、保存できたら行を読み直す
 *
 * 行の読み直しの回数を数えるので、案件は同じ参照を返す（BreakdownPanel.test.tsx のモックは
 * 呼ぶたびに新しい案件を返すため、描画のたびに読み直しが起きて回数を数えられない）。
 */
import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';

const mocks = vi.hoisted(() => ({
    rows: vi.fn(),
    faceClassesGet: vi.fn(),
    faceClassesPut: vi.fn(),
    store: {
        currentProject: { id: 'p1', floors: [{ id: 'f1', members: [] }] } as Record<string, unknown>,
        currentFloorId: 'f1',
        selectedMemberIds: [] as string[],
        setSelection: () => undefined,
        setProject: () => undefined,
        refreshProjectStatus: async () => undefined,
    },
}));

vi.mock('sonner', () => ({
    toast: { info: vi.fn(), success: vi.fn(), error: vi.fn(), warning: vi.fn() },
}));
vi.mock('@/services/api', () => ({
    breakdownApi: { rows: mocks.rows },
    auxiliaryItemsApi: { setOverride: vi.fn(), clearOverride: vi.fn() },
    faceClassesApi: { get: mocks.faceClassesGet, put: mocks.faceClassesPut },
}));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => mocks.store }));

import { BreakdownPanel } from '@/components/spreadsheet/BreakdownPanel';
import { useFaceClassesStore } from '@/features/face-classes/useFaceClasses';

const coreRow = (over: Record<string, unknown>) => ({
    name: '柱', spec: '普通型枠 地上部', quantity: 0, unit: 'm²',
    unit_price: 6800, unit_price_missing: false, unit_price_note: null,
    count: 1, member_ids: ['m1'], traceable: true,
    floor_id: 'f1', floor_name: '1F', elevation: 0,
    part_group: 'COLUMN', part_group_label: '柱',
    unit_price_key: 'CORE:NORMAL:ABOVE_GROUND', unit_price_key_expected: 'CORE:NORMAL:ABOVE_GROUND',
    unit_price_is_fallback: false,
    class_code: 'NORMAL', class_name: '普通型枠', class_total: 'conventional',
    ...over,
});

const NO_SPLIT = { split_members: 0, unsplit_members: 0, unsplit_member_ids: [], undecided_rule_members: 0, notes: [] };

/** 別の行にする区分を使っていない案件（今までの案件）。合計 440.00 */
const PLAIN = {
    sections: [{
        key: 'core', title: '型枠工事',
        rows: [
            coreRow({ quantity: 150 }),
            coreRow({ name: '床板', part_group: 'SLAB', part_group_label: '床板', quantity: 290 }),
        ],
        subtotal: 440, subtotal_unit: 'm²', unit_price_missing_count: 0,
    }],
    total_formwork: 440,
    unit_price_missing_count: 0,
};

/** 床板の底面 40.50 をフェローデッキ（別の行にする）へ分けた案件。合計は 440.00 のまま */
const withDeck = (over: Record<string, unknown> = {}) => ({
    sections: [{
        key: 'core', title: '型枠工事',
        rows: [
            coreRow({ quantity: 150 }),
            coreRow({ name: '床板', part_group: 'SLAB', part_group_label: '床板', quantity: 249.5 }),
            coreRow({ name: '床板', part_group: 'SLAB', part_group_label: '床板', quantity: 40.5,
                      spec: 'フェローデッキ 地上部', class_code: 'FERRO_DECK', class_name: 'フェローデッキ',
                      class_total: 'separate', unit_price: null, unit_price_missing: true, unit_price_note: '単価未設定' }),
        ],
        subtotal: 440, subtotal_unit: 'm²', unit_price_missing_count: 1,
    }],
    total_formwork: 440,
    unit_price_missing_count: 1,
    by_class: [
        { code: 'NORMAL', name: '普通型枠', total: 'conventional', formwork_area: 399.5, count: 2 },
        { code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate', formwork_area: 40.5, count: 1 },
    ],
    separate_classes: [
        { code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate', formwork_area: 40.5, count: 1 },
    ],
    conventional_total: 399.5,
    face_classes: { ...NO_SPLIT, split_members: 1 },
    ...over,
});

const builtin = (code: string, name: string) => ({
    code, name, total: 'conventional', builtin: true, members: { side: 0, bottom: 0, trashed: 0 }, rules: 0,
});
const FERRO_DECK = { code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate' };
const FACE_CLASSES = {
    revision: 'rev-1',
    classes: [builtin('NORMAL', '普通型枠'), builtin('EXPOSED', '打放型枠')],
    presets: [FERRO_DECK],
    rules: [],
    rule_effects: {},
    floors: [{ id: 'f1', name: '1F', elevation: 0 }],
    grid_labels: { X: [], Y: [] },
    member_types: ['SLB'],
    suggestions: [],
    preset_by_code: { FERRO_DECK },
};

/** 見出しの帯（説明・折りたたみ・件数の知らせ・合計）。今までと同じ中身のまま */
const headerBar = () => screen.getByText(/出力する内訳書と同じ行です/).parentElement!;
/** 帯の文字。空白の数の違いは見ない */
const textOf = (element: Element) => element.textContent!.replace(/\s+/g, ' ').trim();
const totalText = () => within(headerBar()).getByText(/型枠合計/);
/** 型枠の区分の帯（見出しの帯のすぐ下）。入口のボタンと、型枠合計の内訳 */
const classBar = () => headerBar().nextElementSibling as HTMLElement;

async function renderPanel() {
    render(<BreakdownPanel onInspectMembers={vi.fn()} />);
    await waitFor(() => expect(screen.getByText(/▾ 1F/)).toBeTruthy());
}

beforeEach(() => {
    vi.clearAllMocks();
    useFaceClassesStore.setState({ projectId: null, status: 'idle', classes: [] });
    mocks.store.currentProject = { id: 'p1', floors: [{ id: 'f1', members: [] }] };
    mocks.rows.mockResolvedValue(PLAIN);
    mocks.faceClassesGet.mockResolvedValue(FACE_CLASSES);
});

describe('BreakdownPanel の型枠の区分（面ごと）', () => {
    it('「別の行にする」区分がある案件は、型枠合計のすぐ下に在来型枠の合計と区分ごとの合計を出す', async () => {
        mocks.rows.mockResolvedValue(withDeck());
        await renderPanel();

        const split = screen.getByRole('group', { name: '型枠合計の内訳' });
        expect(within(split).getByText(/在来型枠の合計/)).toHaveTextContent('在来型枠の合計 399.50 m²');
        expect(within(split).getByText(/フェローデッキ/)).toHaveTextContent('フェローデッキ 40.50 m²');
        expect(textOf(split)).toBe('うち在来型枠の合計 399.50 m²フェローデッキ 40.50 m²');
        // 内訳が出ている間は、帯はボタンと内訳だけ
        expect(textOf(classBar())).toBe('型枠の区分と範囲うち在来型枠の合計 399.50 m²フェローデッキ 40.50 m²');
        // 型枠合計は今までどおり全部の合計（内訳はその内数）。内訳は、見出しの帯のすぐ下の帯に出す
        expect(totalText()).toHaveTextContent('型枠合計 440.00 m²');
        expect(classBar()).toContainElement(split);
        expect(headerBar()).not.toContainElement(split);
        // 分けられなかった部材が無ければ、知らせは出さない
        expect(screen.queryByText(/底面の区分へ分けていない部材/)).toBeNull();
    });

    it('「別の行にする」区分が複数あれば、区分ごとに 1 つずつ出す', async () => {
        mocks.rows.mockResolvedValue(withDeck({
            separate_classes: [
                { code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate', formwork_area: 30, count: 1 },
                { code: 'INSULATION_FORM', name: '断熱兼用型枠', total: 'separate', formwork_area: 10.5, count: 1 },
            ],
        }));
        await renderPanel();
        const split = screen.getByRole('group', { name: '型枠合計の内訳' });
        expect(Array.from(split.children).map(child => child.textContent)).toEqual([
            'うち', '在来型枠の合計 399.50 m²', 'フェローデッキ 30.00 m²', '断熱兼用型枠 10.50 m²',
        ]);
    });

    it.each([
        ['使っていない案件（区分の集計が空）', {
            by_class: [{ code: 'NORMAL', name: '普通型枠', total: 'conventional', formwork_area: 440, count: 2 }],
            separate_classes: [], conventional_total: 440, face_classes: NO_SPLIT,
        }],
        ['区分の集計が応答に無い時（今までの応答）', {}],
        ['在来型枠の合計に入れる区分だけを足した案件', {
            by_class: [
                { code: 'NORMAL', name: '普通型枠', total: 'conventional', formwork_area: 400, count: 2 },
                { code: 'DECORATIVE', name: '化粧打放型枠', total: 'conventional', formwork_area: 40, count: 1 },
            ],
            separate_classes: [], conventional_total: 440, face_classes: { ...NO_SPLIT, split_members: 1 },
        }],
    ])('%s は、今までと同じ表示のまま（足すのはボタンの帯だけ）', async (_label, extra) => {
        mocks.rows.mockResolvedValue({ ...PLAIN, ...extra });
        await renderPanel();

        // 見出しの帯は、今までと同じ中身
        expect(textOf(headerBar())).toBe(
            '出力する内訳書と同じ行です。行をクリックすると、その数量を作った部材が図面上で光ります。 '
            + '「仮」の付いた補助項目は ✎ から理由付きで上書きできます。'
            + '▸ 全て折りたたむ▾ 全て展開型枠合計 440.00 m²🔄');
        // その下の帯は、入口のボタンと、何の画面かの説明だけ（合計の内訳は出さない）
        expect(textOf(classBar())).toBe(
            '型枠の区分と範囲普通・打放・デッキなどの区分を、面（側面・底面）と範囲ごとに指定します。面積は変わりません');
        expect(screen.queryByRole('group', { name: '型枠合計の内訳' })).toBeNull();
        expect(screen.queryByText(/在来型枠の合計/)).toBeNull();
        expect(screen.queryByRole('note')).toBeNull();
        // 合計の数字が出る場所は、型枠合計・階の小計（この案件は 1F だけ）・セクション小計の 3 か所のまま
        expect(screen.getAllByText('440.00')).toHaveLength(3);
        // 画面を開いていない間は、区分の一覧を読みに行かない
        expect(mocks.faceClassesGet).not.toHaveBeenCalled();
        expect(screen.queryByRole('dialog')).toBeNull();
    });

    it('底面の面積が分からず分けられなかった部材は、件数を出す', async () => {
        mocks.rows.mockResolvedValue(withDeck({
            face_classes: { ...NO_SPLIT, split_members: 4, unsplit_members: 3, unsplit_member_ids: ['m1', 'm2', 'm3'] },
        }));
        await renderPanel();
        expect(screen.getByRole('note')).toHaveTextContent(
            '底面の面積が分からず、底面の区分へ分けていない部材 3 件（側面の区分に入れています）');
    });

    it('別の行にする区分が無くても、分けられなかった部材があれば件数を出す', async () => {
        mocks.rows.mockResolvedValue({
            ...PLAIN, separate_classes: [], conventional_total: 440,
            face_classes: { ...NO_SPLIT, unsplit_members: 1, unsplit_member_ids: ['m1'] },
        });
        await renderPanel();
        expect(screen.getByRole('note')).toHaveTextContent('底面の区分へ分けていない部材 1 件');
        expect(screen.queryByRole('group', { name: '型枠合計の内訳' })).toBeNull();
    });

    it('通り芯の範囲を判定できず決まりを当てられなかった部材は、同じ形で件数を出す', async () => {
        mocks.rows.mockResolvedValue(withDeck({
            face_classes: { ...NO_SPLIT, split_members: 4, undecided_rule_members: 7 },
        }));
        await renderPanel();
        const note = screen.getByRole('note');
        expect(note).toHaveTextContent('通り芯の範囲を判定できず、決まりを当てていない部材 7 件（既定の区分に入れています）');
        expect(textOf(note)).toBe('通り芯の範囲を判定できず、決まりを当てていない部材 7 件（既定の区分に入れています）');
        // 分けられなかった部材が無ければ、そちらの知らせは出さない
        expect(screen.queryByText(/底面の区分へ分けていない部材/)).toBeNull();
    });

    it('分けられなかった部材と、決まりを当てられなかった部材の両方があれば、知らせを 2 つ出す（同じ見た目）', async () => {
        mocks.rows.mockResolvedValue({
            ...PLAIN, separate_classes: [], conventional_total: 440,
            face_classes: { ...NO_SPLIT, unsplit_members: 3, unsplit_member_ids: ['m1', 'm2', 'm3'], undecided_rule_members: 2 },
        });
        await renderPanel();
        const notes = screen.getAllByRole('note');
        expect(notes.map(textOf)).toEqual([
            '底面の面積が分からず、底面の区分へ分けていない部材 3 件（側面の区分に入れています）',
            '通り芯の範囲を判定できず、決まりを当てていない部材 2 件（既定の区分に入れています）',
        ]);
        expect(notes[1].className).toBe(notes[0].className);
        // 別の行にする区分が無くても出す
        expect(screen.queryByRole('group', { name: '型枠合計の内訳' })).toBeNull();
    });

    it('決まりを当てられなかった部材が 0（または応答に無い時）は、知らせを出さない', async () => {
        mocks.rows.mockResolvedValue(withDeck({ face_classes: { split_members: 1, unsplit_members: 0, unsplit_member_ids: [], notes: [] } }));
        await renderPanel();
        expect(screen.queryByRole('note')).toBeNull();
    });

    it('特殊型枠がある案件は、型枠合計の内訳の最後に特殊型枠の合計を出す（足すと型枠合計になる）', async () => {
        // 在来 399.50 ＋ フェローデッキ 40.50 ＋ 特殊型枠 12.34 ＝ 型枠合計 452.34
        mocks.rows.mockResolvedValue(withDeck({ total_formwork: 452.34, special_total: 12.34 }));
        await renderPanel();
        const split = screen.getByRole('group', { name: '型枠合計の内訳' });
        expect(Array.from(split.children).map(child => child.textContent)).toEqual([
            'うち', '在来型枠の合計 399.50 m²', 'フェローデッキ 40.50 m²', '特殊型枠 12.34 m²',
        ]);
        expect(textOf(split)).toBe('うち在来型枠の合計 399.50 m²フェローデッキ 40.50 m²特殊型枠 12.34 m²');
        expect(totalText()).toHaveTextContent('型枠合計 452.34 m²');
        // 内訳に出した数字を足すと、型枠合計になる
        const parts = Array.from(split.children).slice(1).map(child => Number(/([\d.]+) m²/.exec(child.textContent!)![1]));
        expect(parts.reduce((sum, value) => sum + value, 0)).toBeCloseTo(452.34, 2);
        expect(split).toHaveAttribute('title', expect.stringContaining('特殊型枠（溝・釜場など）も、在来型枠の合計に入れていません'));
    });

    it('別の行にする区分が複数あっても、特殊型枠は内訳の最後に出す', async () => {
        mocks.rows.mockResolvedValue(withDeck({
            total_formwork: 445.5,
            special_total: 5.5,
            separate_classes: [
                { code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate', formwork_area: 30, count: 1 },
                { code: 'INSULATION_FORM', name: '断熱兼用型枠', total: 'separate', formwork_area: 10.5, count: 1 },
            ],
        }));
        await renderPanel();
        const split = screen.getByRole('group', { name: '型枠合計の内訳' });
        expect(Array.from(split.children).map(child => child.textContent)).toEqual([
            'うち', '在来型枠の合計 399.50 m²', 'フェローデッキ 30.00 m²', '断熱兼用型枠 10.50 m²', '特殊型枠 5.50 m²',
        ]);
    });

    it.each([
        ['特殊型枠が 0 の案件', { special_total: 0 }],
        ['特殊型枠の合計が応答に無い時（今までの応答）', {}],
    ])('%s は、内訳に特殊型枠を出さない', async (_label, extra) => {
        mocks.rows.mockResolvedValue(withDeck(extra));
        await renderPanel();
        const split = screen.getByRole('group', { name: '型枠合計の内訳' });
        expect(textOf(split)).toBe('うち在来型枠の合計 399.50 m²フェローデッキ 40.50 m²');
        expect(screen.queryByText(/特殊型枠/)).toBeNull();
        expect(split).toHaveAttribute('title', '型枠合計の内数です。「別の行にする」区分は、在来型枠の合計に入れていません');
    });

    it('特殊型枠があっても、別の行にする区分を使っていない案件では内訳を出さない（今までと同じ表示）', async () => {
        mocks.rows.mockResolvedValue({ ...PLAIN, total_formwork: 452.34, separate_classes: [], conventional_total: 440, special_total: 12.34 });
        await renderPanel();
        expect(screen.queryByRole('group', { name: '型枠合計の内訳' })).toBeNull();
        expect(textOf(classBar())).toBe(
            '型枠の区分と範囲普通・打放・デッキなどの区分を、面（側面・底面）と範囲ごとに指定します。面積は変わりません');
        expect(totalText()).toHaveTextContent('型枠合計 452.34 m²');
    });

    it('「型枠の区分と範囲」から画面を開け、保存できたら行を読み直す', async () => {
        await renderPanel();
        expect(mocks.rows).toHaveBeenCalledTimes(1);

        fireEvent.click(screen.getByRole('button', { name: '型枠の区分と範囲' }));
        const dialog = within(await screen.findByRole('dialog', { name: '型枠の区分と範囲' }));
        expect(mocks.faceClassesGet).toHaveBeenCalledWith('p1');
        fireEvent.click(await dialog.findByRole('button', { name: 'フェローデッキ を足す' }));
        // 画面の中で変えただけでは、行を読み直さない
        expect(mocks.rows).toHaveBeenCalledTimes(1);

        // 保存した後の行は、フェローデッキが別の行に分かれている
        mocks.faceClassesPut.mockResolvedValue({
            ...FACE_CLASSES,
            revision: 'rev-2',
            classes: [...FACE_CLASSES.classes, { ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 0, trashed: 0 }, rules: 0 }],
            presets: [],
        });
        mocks.rows.mockResolvedValue(withDeck());
        fireEvent.click(dialog.getByRole('button', { name: '保存' }));

        await waitFor(() => expect(mocks.rows).toHaveBeenCalledTimes(2));
        // 読んだ時点の版（revision）を添えて送る
        expect(mocks.faceClassesPut).toHaveBeenCalledWith('p1', { classes: [FERRO_DECK], rules: [], expected_revision: 'rev-1' });
        expect(await screen.findByRole('group', { name: '型枠合計の内訳' })).toHaveTextContent('在来型枠の合計 399.50 m²');
        await waitFor(() => expect(dialog.getByRole('status')).toHaveTextContent('保存しました'));

        // 閉じると画面が消える（行はそのまま・読み直しもしない）
        fireEvent.click(dialog.getByRole('button', { name: '閉じる' }));
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        expect(screen.getByRole('group', { name: '型枠合計の内訳' })).toBeInTheDocument();
        expect(mocks.rows).toHaveBeenCalledTimes(2);
    });

    it('保存を断られた時は、行を読み直さない', async () => {
        await renderPanel();
        fireEvent.click(screen.getByRole('button', { name: '型枠の区分と範囲' }));
        const dialog = within(await screen.findByRole('dialog', { name: '型枠の区分と範囲' }));
        fireEvent.click(await dialog.findByRole('button', { name: 'フェローデッキ を足す' }));
        mocks.faceClassesPut.mockRejectedValue({ response: { status: 422, data: { detail: '型枠の区分は 30 件までにしてください' } } });
        fireEvent.click(dialog.getByRole('button', { name: '保存' }));
        expect(await dialog.findByRole('alert')).toHaveTextContent('型枠の区分は 30 件までにしてください');
        expect(mocks.rows).toHaveBeenCalledTimes(1);
    });

    it('行が無い案件（積算の前）でも「型枠の区分と範囲」は開ける', async () => {
        mocks.rows.mockResolvedValue({ sections: [], total_formwork: 0, unit_price_missing_count: 0 });
        render(<BreakdownPanel onInspectMembers={vi.fn()} />);
        await screen.findByText(/内訳書の行がありません/);
        fireEvent.click(screen.getByRole('button', { name: '型枠の区分と範囲' }));
        expect(await screen.findByRole('dialog', { name: '型枠の区分と範囲' })).toBeInTheDocument();
    });

    it('承認済みの案件では、画面は開けるが変えられない', async () => {
        mocks.store.currentProject = { id: 'p1', floors: [{ id: 'f1', members: [] }], settings: { status: 'approved' } };
        await renderPanel();
        fireEvent.click(screen.getByRole('button', { name: '型枠の区分と範囲' }));
        const dialog = within(await screen.findByRole('dialog', { name: '型枠の区分と範囲' }));
        expect(await dialog.findByRole('note')).toHaveTextContent('承認（確定）済みのため、型枠の区分と決まりは変えられません');
        await waitFor(() => expect(dialog.getByRole('status')).toHaveTextContent('変更はありません'));
        expect(dialog.getByRole('button', { name: '区分を足す' })).toBeDisabled();
    });
});
