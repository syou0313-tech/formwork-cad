/**
 * 読取確認の画面の「部材になっていない符号」（2026-11-11）
 *
 * 固定する仕様:
 *   - 帯は閉じた 1 行が既定（決めるもの・鉄骨・対象外にしたものの数）。3 つとも 0 なら出さない
 *   - 開くと 3 つの表示を切り替えられ、行は符号ごとにまとめる（符号と数／理由／位置／操作）
 *   - 「足す」は、種類と面ごとの区分を選んでから、その符号の位置すべてに部材を足す。1 回の通信でまとめて送る
 *     （membersApi.bulkCreateMembers。全部できるか、1 つもできないか）。足せたかどうかが分からない失敗の時は、
 *     階の部材と読取確認を読み直してから知らせる
 *   - 「対象外にする」は、理由つきで POST する（まとめて／1 か所）。「戻す」は DELETE する。終わったら読み直す。
 *     欄を開いている間に一覧が変わって、選んでいた位置が無くなった時は、欄を閉じて知らせる（別の位置を対象外にしない）
 *   - 原図の印は、今選んでいる表示の項目だけ（閉じている間は「決めるもの」）。行を押すと、その位置を原図へ渡す
 *   - 処理中・読み直しの間・承認済みの案件では、操作を止める。処理中の印は階ごとに画面が持つ（帯が作り直されても、
 *     前の処理が終わるまで処理中のまま）
 *   - 「区分を足す…」の画面は帯の外で出す（帯が外れても、開いている画面と保存していない編集を残す）
 * API とストアだけをモックする（原図は、渡された印を確かめるための代役）。
 */
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { DismissedSymbol, MissingSymbol, ReadingReviewData } from '@/services/api';

const mocks = vi.hoisted(() => ({
    state: {} as Record<string, unknown>,
    review: vi.fn(), dismiss: vi.fn(), restore: vi.fn(), reasons: vi.fn(),
    quantity: vi.fn(), tasks: vi.fn(), list: vi.fn(), create: vi.fn(), bulk: vi.fn(), readiness: vi.fn(),
    classesGet: vi.fn(), classesPut: vi.fn(),
    notify: vi.fn(), toastSuccess: vi.fn(), toastWarning: vi.fn(),
    user: { id: 'u1', organization_id: 'o1' },
}));
vi.mock('sonner', () => ({
    toast: Object.assign(vi.fn(), { success: mocks.toastSuccess, error: vi.fn(), warning: mocks.toastWarning, info: vi.fn() }),
}));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: (selector: (state: Record<string, unknown>) => unknown) => selector(mocks.state) }));
vi.mock('@/store/useAuthStore', () => ({ useAuthStore: (selector: (state: { user: typeof mocks.user }) => unknown) => selector({ user: mocks.user }) }));
vi.mock('@/hooks/useProjectLoading', () => ({ useProjectLoading: () => ({ isProjectReady: true }) }));
vi.mock('@/hooks/useUndoRedo', () => ({ useUndoRedo: vi.fn() }));
vi.mock('@/hooks/useCalculation', () => ({ useCalculation: () => ({ isCalculating: false, handleCalculate: vi.fn() }) }));
vi.mock('@/constants/errorMessages', () => ({
    notifyApiError: mocks.notify,
    formatApiError: (_error: unknown, fallback?: string) => fallback ?? '失敗しました',
}));
vi.mock('@/services/api', () => ({
    readingReviewApi: { get: mocks.review, dismissSymbol: mocks.dismiss, restoreSymbol: mocks.restore },
    calculationApi: { get: mocks.quantity, listActiveTasks: mocks.tasks },
    calculationDetailApi: { memberReasons: mocks.reasons },
    // 「足す」は bulkCreateMembers（まとめて 1 回）。create（1 件ずつ）は使わないことを確かめるために置く
    membersApi: { list: mocks.list, create: mocks.create, bulkCreateMembers: mocks.bulk },
    readinessApi: { get: mocks.readiness },
    faceClassesApi: { get: mocks.classesGet, put: mocks.classesPut },
}));
vi.mock('@/components/MemberConflictDialog', () => ({ MemberConflictDialog: () => null }));
vi.mock('@/components/EditableCell', () => ({ EditableCell: () => null }));
vi.mock('./LocalTrialPreparation', () => ({ LocalTrialPreparation: () => null }));
// 原図の代役。渡された印（項目・種類・目立たせる位置）を属性に出す
vi.mock('./ReadingDrawing', () => ({
    ReadingDrawing: (props: { imageUrl: string | null; missing: MissingSymbol[]; missingKind?: string; focusedMissing?: string[] }) => (
        <div data-testid="drawing" data-image={props.imageUrl ?? ''} data-kind={props.missingKind}
            data-missing={props.missing.map(item => `${item.symbol}@${item.page_x}`).join(' ')}
            data-focus={(props.focusedMissing ?? []).join(' ')} />
    ),
}));

import { useFaceClassesStore } from '@/features/face-classes/useFaceClasses';
import { ReadingReview } from './ReadingReview';

const NOT_READ_TEXT = '近くに同じ符号の部材がありません';
const NOT_IN_SCHEDULE_TEXT = '符号表（断面リスト）に無い符号です';
const STEEL_TEXT = '符号表では鉄骨の部材です（型枠の対象外）';

const column = { id: 'm1', name: 'C1', type: 'COL', width: 1, depth: 1, height: 3, pos_x: 1, pos_y: 1, pos_z: 2, properties: {} };
// 同じ符号の部材（足す時の寸法の見本）
const girder = { id: 'm2', name: 'G1A', type: 'GIR', width: 6, depth: 0.4, height: 0.7, pos_x: 30, pos_y: 9, pos_z: 2.65, properties: {} };

function label(symbol: string, over: Partial<MissingSymbol> = {}): MissingSymbol {
    return {
        symbol, type: 'GIR', type_source: 'schedule', x: 1, y: 2, bbox_2d: [0.1, 0.2, 0.12, 0.22], page_x: 0.11, page_y: 0.21,
        sample_member_id: null, reason: 'NOT_READ', reason_text: NOT_READ_TEXT, schedule_types: ['GIR'], ...over,
    };
}
const G1A = [
    label('G1A', { x: 1, y: 2, page_x: 0.11, page_y: 0.21, bbox_2d: [0.1, 0.2, 0.12, 0.22], sample_member_id: 'm2' }),
    label('G1A', { x: 7, y: 2, page_x: 0.31, page_y: 0.21, bbox_2d: [0.3, 0.2, 0.32, 0.22], sample_member_id: 'm2' }),
    label('G1A', { x: 13, y: 2, page_x: 0.51, page_y: 0.21, bbox_2d: [0.5, 0.2, 0.52, 0.22], sample_member_id: 'm2' }),
];
const CS20 = label('CS20', {
    reason: 'NOT_IN_SCHEDULE', reason_text: NOT_IN_SCHEDULE_TEXT, type: 'SLB', type_source: 'prefix', schedule_types: [],
    x: 4, y: 5.5, page_x: 0.4, page_y: 0.6, bbox_2d: [0.39, 0.59, 0.41, 0.61],
});
const SG1 = [0.7, 0.8].map(page_x => label('SG1', {
    reason: 'STEEL', reason_text: STEEL_TEXT, type: 'GIR', type_source: 'prefix', schedule_types: ['STL'],
    x: page_x * 20, y: 9, page_x, page_y: 0.9, bbox_2d: [page_x - 0.01, 0.89, page_x + 0.01, 0.91],
}));
function dismissed(symbol: string, over: Partial<DismissedSymbol>): DismissedSymbol {
    return {
        ...label(symbol), dismissed_id: 'd1', dismissed_scope: 'symbol', dismissed_reason: '部材の符号ではない（注記・凡例）',
        dismissed_at: '2026-11-11T10:00:00+00:00', ...over,
    };
}
const DISMISSED = [
    dismissed('B5', { dismissed_id: 'd1', x: 2, y: 8, page_x: 0.21, page_y: 0.81 }),
    dismissed('B5', { dismissed_id: 'd1', x: 3, y: 8, page_x: 0.22, page_y: 0.81 }),
    dismissed('C9', { dismissed_id: 'd2', dismissed_scope: 'label', dismissed_reason: 'この位置には部材を作らない', x: 5, y: 7, page_x: 0.25, page_y: 0.71 }),
];
const DISMISS_REASONS = {
    NOT_READ: 'この位置には部材を作らない', NOT_IN_SCHEDULE: '部材の符号ではない（注記・凡例）', STEEL: '鉄骨の部材（型枠の対象外）',
};

/** 読取確認の応答。部材になっていない符号は、サーバーの並び（理由 → 符号）のまま入れる */
function review(over: Partial<ReadingReviewData> = {}): ReadingReviewData {
    return {
        drawing: { id: 'd', page: 1, image_url: 'drawing-1' }, overlay: null, quantity_basis: 'design', flags: {},
        page_member_ids: [],
        missing_symbols: [CS20, ...G1A, ...SG1],
        dismissed_symbols: DISMISSED,
        missing_summary: { by_reason: { NOT_READ: 3, NOT_IN_SCHEDULE: 1, STEEL: 2 }, needs_decision: 4, dismissed: 3, checked: true },
        dismiss_reasons: DISMISS_REASONS,
        ...over,
    };
}

const builtin = (code: string, name: string) => ({
    code, name, total: 'conventional', builtin: true, members: { side: 0, bottom: 0, trashed: 0 }, rules: 0,
});
const FERRO_DECK = { code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate', builtin: false, members: { side: 0, bottom: 0, trashed: 0 }, rules: 0 };
function faceClasses(extra: object[] = []) {
    return {
        revision: 'rev-1', classes: [builtin('NORMAL', '普通型枠'), builtin('EXPOSED', '打放型枠'), FERRO_DECK, ...extra],
        presets: [], rules: [], rule_effects: {}, floors: [{ id: 'f1', name: '1F', elevation: 0 }],
        grid_labels: { X: [], Y: [] }, member_types: ['GIR'], suggestions: [], preset_by_code: {},
    };
}

function deferred<T>() {
    let resolve!: (value: T) => void;
    let reject!: (error: unknown) => void;
    const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
    return { promise, resolve, reject };
}
function state(members: object[] = [column, girder], settings: object = {}) {
    mocks.state = {
        currentProject: { id: 'p1', name: 'p1', floors: [{ id: 'f1', name: '1F', members }], settings },
        currentFloorId: 'f1', setFloorMembers: vi.fn(), setCurrentFloor: vi.fn(), refreshProjectStatus: vi.fn(),
    };
}
/** 階が 2 つある案件。current は今見ている階（1F は柱と大梁、2F は柱だけ） */
function twoFloors(current: 'f1' | 'f2') {
    mocks.state = {
        ...mocks.state,
        currentProject: {
            id: 'p1', name: 'p1', settings: {},
            floors: [{ id: 'f1', name: '1F', members: [column, girder] }, { id: 'f2', name: '2F', members: [{ ...column, id: 'm9' }] }],
        },
        currentFloorId: current,
    };
}
/** 時間を進めて、待っている読み込みと応答を片付ける（読取確認は 400ms 待ってから読む） */
async function tick(ms = 400) { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); }
async function settle() { await tick(0); await tick(0); }
async function show() {
    const ui = render(<ReadingReview projectId="p1" />);
    await tick();
    return ui;
}

const band = () => screen.getByRole('region', { name: '部材になっていない符号' });
const inBand = () => within(band());
const drawing = () => screen.getByTestId('drawing');
const openBand = () => fireEvent.click(inBand().getByRole('button', { name: '部材になっていない符号を開く' }));
const tab = (name: RegExp) => inBand().getByRole('tab', { name });
/** 表の行（見出しの行を除く）の、欄ごとの文字 */
const tableRows = () => inBand().getAllByRole('row').slice(1)
    .map(row => Array.from((row as HTMLTableRowElement).cells).map(cell => cell.textContent));
const button = (name: string) => inBand().getByRole('button', { name });

beforeEach(() => {
    vi.resetAllMocks();
    vi.useFakeTimers();
    useFaceClassesStore.setState({ projectId: null, status: 'idle', classes: [] });
    mocks.user = { id: 'u1', organization_id: 'o1' };
    state();
    mocks.review.mockResolvedValue(review());
    mocks.quantity.mockResolvedValue({ data: { details: [] } });
    mocks.tasks.mockResolvedValue({ total: 0 });
    mocks.readiness.mockResolvedValue({ items: [], summary: { errors: 0, warnings: 0, ok: 0, can_calculate: true } });
    mocks.list.mockResolvedValue({ data: { members: [column, girder] } });
    mocks.bulk.mockImplementation(async (_floorId: string, bodies: Record<string, unknown>[]) =>
        bodies.map((body, index) => ({ id: `new${index}`, ...body })));
    mocks.dismiss.mockResolvedValue({ dismissed: { id: 'd9' } });
    mocks.restore.mockResolvedValue({ restored: 'd1' });
    mocks.classesGet.mockResolvedValue(faceClasses());
});
afterEach(() => { cleanup(); vi.useRealTimers(); });

describe('複数の取込元と、階全体の二重計上候補', () => {
    const sources = ['a', 'b'].map((id, i) => ({
        id, drawing_id: 'd', filename: '伏図.jww', page: 1, regions: [[0.5 * i, 0, 0.5 * (i + 1), 1]],
        region_count: 1, member_ids: [`m${i + 1}`], moved_count: 0,
    }));
    const report = (id: string) => review({
        source_id: id, source_sha256: id.repeat(64), candidates_sha256: 'c'.repeat(64),
        sources, drawing: { id: 'd', page: 1, image_url: `drawing-${id}` },
        page_member_ids: sources.find(s => s.id === id).member_ids, dismissed_symbols: [],
        missing_symbols: id === 'a' ? G1A.map(item => ({ ...item, other_source_member_ids: ['m2'] })) : [CS20],
        overlaps: [{ member_ids: ['m1', 'm2'], basis: 'drawing', reason: '同じ位置です' }],
        flags: { m1: [{ code: 'POSSIBLE_DUPLICATE', message: '原図の位置を確認', severity: 'warn', field: null }] },
    });
    const picker = () => screen.getByRole('combobox', { name: '照合する原図と読取範囲' });
    beforeEach(() => {
        mocks.review.mockImplementation(async (_floorId, id = 'a') => report(id));
    });

    it('同符号を一括確認から外し、組内で選んだ1部材の原図・仮の数量・保存済み根拠だけを示す', async () => {
        state([column, { ...column, id: 'm2' }]);
        mocks.quantity.mockResolvedValue({ data: { details: [
            { id: 'm1', calculation_status: 'calculated', formwork_area: 9, concrete_volume: 2 },
            { id: 'm2', calculation_status: 'provisional', formwork_area: 8, concrete_volume: 3, provisional_reasons: ['位置が未確認'] },
        ] } });
        const old = deferred<unknown>();
        mocks.reasons.mockReturnValueOnce(old.promise).mockResolvedValue({
            total: 4, truncated: true, reasons: [{ id: 'r2', member_id: 'm2', type_label: '型枠', reasoning: '2本目の根拠' }],
        });
        await show();
        expect(screen.getByText('数量は未取得・未確定です')).toBeVisible();
        expect(screen.getByRole('button', { name: '注意の 0 符号も確認' })).toBeDisabled();
        const compare = within(screen.getByRole('region', { name: '二重計上の確認' }));
        fireEvent.click(compare.getByRole('button', { name: '候補を比較' }));
        fireEvent.click(compare.getByRole('button', { name: /取込元 1/ }));
        const reasonsButton = () => screen.getByRole('button', { name: '計算根拠を見る' });
        fireEvent.click(reasonsButton());
        expect(mocks.reasons).toHaveBeenCalledWith('p1', 'm1');
        fireEvent.click(compare.getByRole('button', { name: /取込元 2/ }));
        await settle();
        expect(picker()).toHaveValue('b');
        expect(drawing()).toHaveAttribute('data-image', 'drawing-b');
        expect(mocks.quantity).toHaveBeenCalledTimes(1);
        expect(document.querySelector('[data-review-row="m:m2"]')).toHaveAttribute('aria-selected', 'true');
        expect(document.querySelector('[data-review-row="m:m1"]')).toHaveAttribute('aria-selected', 'false');
        fireEvent.click(reasonsButton());
        await settle();
        expect(mocks.reasons).toHaveBeenCalledWith('p1', 'm2');
        await act(async () => old.resolve({ reasons: [{ id: 'r1', member_id: 'm1', reasoning: '1本目の根拠' }] }));
        const evidence = screen.getByRole('region', { name: '選んだ部材の根拠' });
        expect(evidence).toHaveTextContent('2本目の根拠');
        expect(evidence).not.toHaveTextContent('1本目の根拠');
        expect(evidence).toHaveTextContent('仮の数量型枠 8.00㎡');
        expect(evidence).toHaveTextContent('位置が未確認');
        expect(evidence).toHaveTextContent('全4件のうち新しい1件');
    });

    it('切替直後に旧図の候補を外し、遅れて届いた応答で別の範囲を対象外にしない', async () => {
        await show();
        const pending = deferred<ReadingReviewData>();
        mocks.review.mockReturnValueOnce(pending.promise);
        fireEvent.change(picker(), { target: { value: 'b' } });
        expect(screen.queryByRole('region', { name: '部材になっていない符号' })).toBeNull();
        expect(drawing()).toHaveAttribute('data-image', '');
        await settle();
        expect(mocks.review).toHaveBeenLastCalledWith('f1', 'b');
        fireEvent.change(picker(), { target: { value: 'a' } });
        await settle();
        await act(async () => pending.resolve(report('b')));
        expect(drawing()).toHaveAttribute('data-image', 'drawing-a');
        openBand();
        fireEvent.click(button('G1A を対象外にする'));
        expect(inBand().getByText('この取込元の同じ符号すべて（3 か所）')).toBeVisible();
        fireEvent.click(button('3 か所とも対象外にする'));
        await settle();
        expect(mocks.dismiss).toHaveBeenCalledWith('f1', {
            source_id: 'a', source_sha256: 'a'.repeat(64), candidates_sha256: 'c'.repeat(64),
            symbol: 'G1A', reason: 'この位置には部材を作らない', all_same_symbol: true,
        });
    });

    it('原図と候補の版を添えて追加し、先に追加されていたら部材と候補を読み直す', async () => {
        mocks.bulk.mockRejectedValueOnce({ response: { status: 409 } });
        await show();
        openBand();
        fireEvent.click(button('G1A を足す'));
        await settle();
        fireEvent.click(button('3 か所とも足す'));
        await settle();
        expect(mocks.bulk.mock.calls[0][2]).toEqual({
            source_id: 'a', source_sha256: 'a'.repeat(64), candidates_sha256: 'c'.repeat(64),
        });
        expect(mocks.list).toHaveBeenCalledTimes(1);
        expect(mocks.review).toHaveBeenCalledTimes(2);
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
    });

    it('別の取込元にある近くの同符号を追加前に見比べられる', async () => {
        await show();
        openBand();
        fireEvent.click(button('G1A を足す'));
        await settle();
        fireEvent.click(button('G1A の原図を見る（1）'));
        await settle();
        expect(picker()).toHaveValue('b');
        expect(mocks.bulk).not.toHaveBeenCalled();
        expect(inBand().queryByRole('group', { name: 'G1A を部材として足す' })).toBeNull();
    });

    it('部材が別階に移っている階も表示し、未照合を拾い漏れなしと扱わない', async () => {
        state([]);
        mocks.review.mockResolvedValue(review({
            sources: [{ ...sources[0], member_ids: [], moved_count: 2 }], source_id: 'a',
            missing_symbols: [], dismissed_symbols: [], check_note: 'この階に対応する部材がありません',
            missing_summary: { by_reason: { NOT_READ: 0, NOT_IN_SCHEDULE: 0, STEEL: 0 }, checked: false, needs_decision: 0, dismissed: 0 },
        }));
        await show();
        expect(band()).toHaveTextContent('この階に対応する部材がありません');
        expect(screen.getByText(/別の階にある部材も 2 件/)).toBeVisible();
        expect(screen.queryByText(/拾い漏れの候補はありません/)).toBeNull();
    });

    it('件数が多い場合も符号の絞り込みと次の組で候補を探せる', async () => {
        const members = Array.from({ length: 12 }, (_, i) => ({ ...column, id: `m${i + 1}`, name: `C${i + 1}` }));
        state(members);
        mocks.review.mockResolvedValue({
            ...report('a'), missing_symbols: Array.from({ length: 35 }, (_, i) => label(`B${i + 1}`)),
            overlaps: members.slice(1).map(m => ({ member_ids: ['m1', m.id], basis: 'model', reason: `${m.name} と照合` })),
        });
        await show();
        openBand();
        expect(tableRows()).toHaveLength(30);
        fireEvent.click(button('続きを表示（残り 5 行）'));
        expect(tableRows()).toHaveLength(35);
        fireEvent.change(inBand().getByRole('searchbox'), { target: { value: 'Ｂ３５' } });
        expect(tableRows()).toHaveLength(1);
        expect(button('B35 の位置を原図で示す')).toBeVisible();
        const compare = within(screen.getByRole('region', { name: '二重計上の確認' }));
        fireEvent.click(compare.getByRole('button', { name: '候補を比較' }));
        expect(compare.queryByText(/C12 と照合/)).toBeNull();
        fireEvent.click(compare.getByRole('button', { name: '次の10組' }));
        expect(compare.getByText(/C12 と照合/)).toBeVisible();
        fireEvent.change(compare.getByRole('searchbox'), { target: { value: 'Ｃ５' } });
        expect(compare.getByText(/C5 と照合/)).toBeVisible();
        expect(compare.queryByText(/C12 と照合/)).toBeNull();
    });

    it('指定した取込元と応答が違う場合は、照合や対象外の操作を止めてやり直せる', async () => {
        await show();
        mocks.review.mockResolvedValueOnce(report('a'));
        fireEvent.change(picker(), { target: { value: 'b' } });
        await settle();
        expect(screen.queryByRole('region', { name: '部材になっていない符号' })).toBeNull();
        expect(drawing()).toHaveAttribute('data-image', '');
        fireEvent.click(screen.getByRole('button', { name: '最初の取込元で読み直す' }));
        await tick();
        expect(picker()).toHaveValue('a');
    });
});

describe('部材になっていない符号の帯', () => {
    it('既定は閉じた 1 行で、決めるもの・鉄骨・対象外にしたものの数を出す。原図には「決めるもの」の印を渡す', async () => {
        await show();
        // 帯の文字は、この 1 行と「開く」だけ
        expect(band().textContent).toBe('部材になっていない符号: 決めるもの 4 か所・鉄骨 2 か所（型枠の対象外）・対象外にしたもの 3 か所開く');
        const toggle = button('部材になっていない符号を開く');
        expect(toggle).toHaveTextContent('開く');
        expect(toggle).toHaveAttribute('aria-expanded', 'false');
        // 閉じている間は、表も表示の切り替えも出さない
        expect(inBand().queryByRole('table')).toBeNull();
        expect(inBand().queryByRole('tab')).toBeNull();
        // 決めるものがあれば、目立つ色（赤系）
        expect(band().className).toContain('bg-red-950/30');
        expect(inBand().getByText('決めるもの 4 か所')).toHaveClass('text-red-300');
        // 原図の印は「決めるもの」だけ（鉄骨・対象外にしたものは渡さない）
        expect(drawing()).toHaveAttribute('data-kind', 'decide');
        expect(drawing()).toHaveAttribute('data-missing', 'CS20@0.4 G1A@0.11 G1A@0.31 G1A@0.51');
        expect(drawing()).toHaveAttribute('data-focus', '');
        // 開くまで、区分の一覧は読みに行かない
        expect(mocks.classesGet).not.toHaveBeenCalled();
        // 今までの帯（読み落としの候補）は無い
        expect(screen.queryByRole('region', { name: '読み落としの候補' })).toBeNull();
    });

    it('決めるものが 0 なら「決める必要がある符号はありません」と言い、目立つ色にしない', async () => {
        mocks.review.mockResolvedValue(review({ missing_symbols: SG1 }));
        await show();
        expect(band()).toHaveTextContent('決める必要がある符号はありません・鉄骨 2 か所（型枠の対象外）・対象外にしたもの 3 か所');
        expect(band().className).not.toContain('bg-red-950/30');
        expect(drawing()).toHaveAttribute('data-missing', '');
    });

    it('3 つとも 0 なら、帯そのものを出さない（応答に新しい項目が無い時も）', async () => {
        mocks.review.mockResolvedValue(review({ missing_symbols: [], dismissed_symbols: [] }));
        const ui = await show();
        expect(screen.queryByRole('region', { name: '部材になっていない符号' })).toBeNull();
        ui.unmount();

        mocks.review.mockResolvedValue({ drawing: { id: 'd', page: 1, image_url: 'drawing-1' }, overlay: null, flags: {}, page_member_ids: [], missing_symbols: [] });
        await show();
        expect(screen.queryByRole('region', { name: '部材になっていない符号' })).toBeNull();
    });

    it('調べられなかった時（図面の文字が無い・位置を対応付けられない）は、0 件と見せずに、調べられなかったと言う', async () => {
        const unchecked = { by_reason: { NOT_READ: 0, NOT_IN_SCHEDULE: 0, STEEL: 0 }, needs_decision: 0, dismissed: 0, checked: false };
        const overlay = { x_scale: 1, x_offset: 0, y_scale: 1, y_offset: 0, source: 'members' as const };
        mocks.review.mockResolvedValue(review({ missing_symbols: [], dismissed_symbols: [], missing_summary: unchecked, overlay }));
        const ui = await show();
        expect(band().textContent).toBe('部材になっていない符号: 図面から文字を取り出せないので、調べられませんでした（文字の情報が無い図面です）');
        // 決めるものがある時の目立つ色にはしない。開く操作も出さない
        expect(band().className).not.toContain('bg-red-950/30');
        expect(inBand().queryByRole('button')).toBeNull();
        ui.unmount();

        mocks.review.mockResolvedValue(review({ missing_symbols: [], dismissed_symbols: [], missing_summary: unchecked, overlay: null }));
        const second = await show();
        expect(inBand().getByRole('note')).toHaveTextContent('図面と部材の位置を対応付けられないので、調べられませんでした');
        second.unmount();

        mocks.review.mockResolvedValue(review({ missing_symbols: [], dismissed_symbols: [], missing_summary: unchecked, overlay: null, drawing: null }));
        const third = await show();
        expect(inBand().getByRole('note')).toHaveTextContent('この階の部材に原図の記録が無いので、調べていません');
        third.unmount();

        // 調べて 0 件だった時は、帯を出さない
        mocks.review.mockResolvedValue(review({ missing_symbols: [], dismissed_symbols: [], missing_summary: { ...unchecked, checked: true }, overlay }));
        await show();
        expect(screen.queryByRole('region', { name: '部材になっていない符号' })).toBeNull();
    });

    it('開くと、3 つの表示を切り替えられる。既定は「決めるもの」で、行は符号ごとにまとめる', async () => {
        await show();
        openBand();
        const toggle = button('部材になっていない符号を閉じる');
        expect(toggle).toHaveTextContent('閉じる');
        expect(toggle).toHaveAttribute('aria-expanded', 'true');
        const tabs = inBand().getAllByRole('tab');
        expect(tabs.map(item => item.textContent)).toEqual(['決めるもの 4 か所', '鉄骨 2 か所', '対象外にしたもの 3 か所']);
        expect(tabs.map(item => item.getAttribute('aria-selected'))).toEqual(['true', 'false', 'false']);
        // 高さは右の欄の 4 割までで、中で送る
        expect(band().className).toContain('max-h-[40%]');
        expect(inBand().getByRole('tabpanel').className).toContain('overflow-auto');

        // 符号と数／理由／位置／操作。符号表にあるのに部材が無い符号（G1A）を先に出す
        expect(inBand().getAllByRole('columnheader').map(cell => cell.textContent)).toEqual(['符号', '理由', '位置', '']);
        expect(tableRows()).toEqual([
            ['▸G1A ×3', NOT_READ_TEXT, '3 か所', '足す対象外にする'],
            ['CS20', NOT_IN_SCHEDULE_TEXT, '東西 4 m・南北 5.5 m', '足す対象外にする'],
        ]);

        // 閉じると 1 行に戻る
        fireEvent.click(toggle);
        expect(inBand().queryByRole('table')).toBeNull();
        expect(band()).toHaveTextContent('決めるもの 4 か所・鉄骨 2 か所（型枠の対象外）・対象外にしたもの 3 か所');
    });

    it('「鉄骨」の表示は、型枠の対象外であることを言い、行の操作は「足す」だけ', async () => {
        await show();
        openBand();
        fireEvent.click(tab(/^鉄骨/));
        expect(tab(/^鉄骨/)).toHaveAttribute('aria-selected', 'true');
        expect(inBand().getByRole('tabpanel')).toHaveTextContent(
            '符号表で鉄骨の部材になっている符号です。型枠の対象外として、部材にしていません。型枠が要る部材なら「足す」で部材にできます');
        expect(tableRows()).toEqual([['▸SG1 ×2', STEEL_TEXT, '2 か所', '足す']]);
        expect(inBand().queryByRole('button', { name: /対象外にする/ })).toBeNull();
        // 位置ごとの一覧を開いても、1 か所だけ対象外にする操作は出さない
        fireEvent.click(button('SG1 の位置ごとの一覧'));
        expect(inBand().queryByRole('button', { name: /対象外にする/ })).toBeNull();
        // 原図の印は、鉄骨の符号だけ
        expect(drawing()).toHaveAttribute('data-kind', 'steel');
        expect(drawing()).toHaveAttribute('data-missing', 'SG1@0.7 SG1@0.8');

        // 鉄骨の符号も、種類を選んで部材として足せる
        fireEvent.click(button('SG1 を足す'));
        expect(inBand().getByRole('combobox', { name: 'SG1 の種類' })).toHaveValue('GIR');
        fireEvent.click(button('2 か所とも足す'));
        await settle();
        expect(mocks.bulk.mock.calls).toEqual([['f1', [
            { type: 'GIR', name: 'SG1', width: null, depth: null, height: null, pos_x: 14, pos_y: 9, pos_z: 0 },
            { type: 'GIR', name: 'SG1', width: null, depth: null, height: null, pos_x: 16, pos_y: 9, pos_z: 0 },
        ]]]);
    });

    it('表示を切り替えると、原図の印はその表示の項目だけになる。閉じると「決めるもの」へ戻る', async () => {
        await show();
        openBand();
        fireEvent.click(tab(/^対象外にしたもの/));
        expect(drawing()).toHaveAttribute('data-kind', 'dismissed');
        expect(drawing()).toHaveAttribute('data-missing', 'B5@0.21 B5@0.22 C9@0.25');
        fireEvent.click(tab(/^決めるもの/));
        expect(drawing()).toHaveAttribute('data-kind', 'decide');
        expect(drawing()).toHaveAttribute('data-missing', 'CS20@0.4 G1A@0.11 G1A@0.31 G1A@0.51');
        fireEvent.click(tab(/^鉄骨/));
        fireEvent.click(button('部材になっていない符号を閉じる'));
        expect(drawing()).toHaveAttribute('data-kind', 'decide');
        expect(drawing()).toHaveAttribute('data-missing', 'CS20@0.4 G1A@0.11 G1A@0.31 G1A@0.51');
        // 開き直すと、選んでいた表示のまま
        openBand();
        expect(tab(/^鉄骨/)).toHaveAttribute('aria-selected', 'true');
        expect(drawing()).toHaveAttribute('data-kind', 'steel');
    });

    it('矢印キーでも表示を切り替えられる', async () => {
        await show();
        openBand();
        fireEvent.keyDown(tab(/^決めるもの/), { key: 'ArrowRight' });
        expect(tab(/^鉄骨/)).toHaveAttribute('aria-selected', 'true');
        fireEvent.keyDown(tab(/^鉄骨/), { key: 'ArrowLeft' });
        fireEvent.keyDown(tab(/^決めるもの/), { key: 'ArrowLeft' });
        expect(tab(/^対象外にしたもの/)).toHaveAttribute('aria-selected', 'true');
    });
});

describe('行を押すと、その符号の位置が原図で分かる', () => {
    it('行を押すと、その符号の位置すべてを原図へ渡す。位置ごとの一覧では 1 か所ずつ渡す', async () => {
        await show();
        openBand();
        const select = button('G1A の位置を原図で示す');
        expect(select).toHaveAttribute('aria-pressed', 'false');
        fireEvent.click(select);
        expect(drawing()).toHaveAttribute('data-focus', 'G1A@0.11,0.21 G1A@0.31,0.21 G1A@0.51,0.21');
        expect(select).toHaveAttribute('aria-pressed', 'true');
        expect(select.closest('tr')).toHaveAttribute('aria-selected', 'true');
        // 印は、選んでいる表示の項目のまま（絞り込まない）
        expect(drawing()).toHaveAttribute('data-missing', 'CS20@0.4 G1A@0.11 G1A@0.31 G1A@0.51');

        // 行を開くと、位置ごとの一覧が出る
        const expand = button('G1A の位置ごとの一覧');
        expect(expand).toHaveAttribute('aria-expanded', 'false');
        fireEvent.click(expand);
        expect(expand).toHaveAttribute('aria-expanded', 'true');
        expect(tableRows().slice(1, 4)).toEqual([
            ['1 か所目', '', '東西 1 m・南北 2 m', 'この 1 か所だけ対象外にする'],
            ['2 か所目', '', '東西 7 m・南北 2 m', 'この 1 か所だけ対象外にする'],
            ['3 か所目', '', '東西 13 m・南北 2 m', 'この 1 か所だけ対象外にする'],
        ]);
        fireEvent.click(button('G1A の 2 か所目（東西 7 m・南北 2 m）を原図で示す'));
        expect(drawing()).toHaveAttribute('data-focus', 'G1A@0.31,0.21');
        expect(select).toHaveAttribute('aria-pressed', 'false');

        // 別の行を押すと、そちらへ移る。同じ行をもう一度押すと外れる
        fireEvent.click(button('CS20 の位置を原図で示す'));
        expect(drawing()).toHaveAttribute('data-focus', 'CS20@0.4,0.6');
        fireEvent.click(button('CS20 の位置を原図で示す'));
        expect(drawing()).toHaveAttribute('data-focus', '');
    });

    it('符号を選ぶと部材の表の選択を外し、部材を選ぶと符号の選択を外す（原図が寄せる先は 1 つ）', async () => {
        await show();
        openBand();
        const memberRow = document.querySelector('tr[data-review-row="g:COL|C1"]') as HTMLElement;
        fireEvent.click(memberRow);
        expect(memberRow).toHaveAttribute('aria-selected', 'true');

        fireEvent.click(button('CS20 の位置を原図で示す'));
        expect(drawing()).toHaveAttribute('data-focus', 'CS20@0.4,0.6');
        expect(memberRow).toHaveAttribute('aria-selected', 'false');

        fireEvent.click(memberRow);
        expect(memberRow).toHaveAttribute('aria-selected', 'true');
        expect(drawing()).toHaveAttribute('data-focus', '');
    });

    it('表示を切り替える・閉じると、選んだ位置は外れる', async () => {
        await show();
        openBand();
        fireEvent.click(button('G1A の位置を原図で示す'));
        fireEvent.click(tab(/^鉄骨/));
        expect(drawing()).toHaveAttribute('data-focus', '');
        fireEvent.click(button('SG1 の位置を原図で示す'));
        expect(drawing()).toHaveAttribute('data-focus', 'SG1@0.7,0.9 SG1@0.8,0.9');
        fireEvent.click(button('部材になっていない符号を閉じる'));
        expect(drawing()).toHaveAttribute('data-focus', '');
    });
});

describe('足す（部材にする）', () => {
    it('種類と面ごとの区分を選んで、その符号の位置すべてに部材を足す', async () => {
        const created = [1, 7, 13].map((x, index) => ({ ...girder, id: `n${index}`, pos_x: x, pos_y: 2 }));
        mocks.list.mockResolvedValue({ data: { members: [column, girder, ...created] } });
        await show();
        openBand();
        fireEvent.click(button('G1A を足す'));

        // 区分の一覧は、ここで初めて読む（既存の読み出しを使う）
        expect(mocks.classesGet).toHaveBeenCalledTimes(1);
        expect(mocks.classesGet).toHaveBeenCalledWith('p1');
        await settle();
        const form = within(inBand().getByRole('group', { name: 'G1A を部材として足す' }));
        // 種類の既定は項目の種類。選択肢は製品の部材の種類
        const type = form.getByRole('combobox', { name: 'G1A の種類' }) as HTMLSelectElement;
        expect(type).toHaveValue('GIR');
        expect(Array.from(type.options).map(option => option.textContent)).toEqual([
            '柱', '大梁', '小梁', '壁', 'スラブ', '階段', '基礎', '地中梁', '擁壁', 'パラペット', 'ピット', '土間', '庇', '手摺壁',
            '溝型枠', '釜場型枠', '人通孔型枠', '床段差型枠', 'ラス型枠', '打継止め型枠', 'スラブ打継型枠', 'その他',
        ]);
        // 区分の既定は「指定なし」。選択肢は案件の区分
        const side = form.getByRole('combobox', { name: 'G1A の側面の区分' }) as HTMLSelectElement;
        const bottom = form.getByRole('combobox', { name: 'G1A の底面の区分' }) as HTMLSelectElement;
        expect(side).toHaveValue('');
        expect(bottom).toHaveValue('');
        expect(Array.from(bottom.options).map(option => option.textContent))
            .toEqual(['指定なし（決まり・既定に従う）', '普通型枠', '打放型枠', 'フェローデッキ']);
        expect(form.getByText(/種類は符号表から入れています/)).toBeInTheDocument();
        expect(form.getByText(/寸法は同じ符号の部材と同じにします/)).toBeInTheDocument();

        fireEvent.change(type, { target: { value: 'BEM' } });
        fireEvent.change(side, { target: { value: 'EXPOSED' } });
        fireEvent.change(bottom, { target: { value: 'FERRO_DECK' } });
        mocks.review.mockResolvedValue(review({ missing_symbols: [CS20, ...SG1] }));
        fireEvent.click(form.getByRole('button', { name: '3 か所とも足す' }));
        await settle();

        // 1 回の通信で、3 か所分をまとめて送る（位置ごとに分けて送らない）。
        // 名前＝符号、寸法は同じ符号の部材から、位置は符号のある所。選んだ種類と区分を付ける
        const dimensions = { width: 6, depth: 0.4, height: 0.7, pos_z: 2.65 };
        expect(mocks.bulk).toHaveBeenCalledTimes(1);
        expect(mocks.bulk.mock.calls[0]).toEqual(['f1', [
            { type: 'BEM', name: 'G1A', ...dimensions, pos_x: 1, pos_y: 2, side_class: 'EXPOSED', bottom_class: 'FERRO_DECK' },
            { type: 'BEM', name: 'G1A', ...dimensions, pos_x: 7, pos_y: 2, side_class: 'EXPOSED', bottom_class: 'FERRO_DECK' },
            { type: 'BEM', name: 'G1A', ...dimensions, pos_x: 13, pos_y: 2, side_class: 'EXPOSED', bottom_class: 'FERRO_DECK' },
        ]]);
        expect(mocks.create).not.toHaveBeenCalled();
        // 足した部材を表に出す（サーバーの一覧を読み直して、ストアへ渡す）
        expect(mocks.list).toHaveBeenCalledWith('f1');
        const setFloorMembers = mocks.state.setFloorMembers as ReturnType<typeof vi.fn>;
        expect(setFloorMembers).toHaveBeenCalledTimes(1);
        expect(setFloorMembers).toHaveBeenCalledWith('f1', [column, girder, ...created]);
        expect(mocks.toastSuccess).toHaveBeenCalledWith('G1A を 3 か所足しました。位置と寸法を確かめてください', { position: 'bottom-left' });
        expect(mocks.notify).not.toHaveBeenCalled();
        // 終わったら読取確認を読み直す（足した符号は一覧から消える）。帯は開いたまま
        expect(mocks.review).toHaveBeenCalledTimes(2);
        expect(tableRows()).toEqual([['CS20', NOT_IN_SCHEDULE_TEXT, '東西 4 m・南北 5.5 m', '足す対象外にする']]);
        expect(inBand().queryByRole('group', { name: 'G1A を部材として足す' })).toBeNull();
    });

    it('区分が「指定なし」のままなら、区分は送らない。1 か所だけの符号は「1 か所を足す」', async () => {
        await show();
        openBand();
        fireEvent.click(button('CS20 を足す'));
        await settle();
        const form = within(inBand().getByRole('group', { name: 'CS20 を部材として足す' }));
        expect(form.getByRole('combobox', { name: 'CS20 の種類' })).toHaveValue('SLB');
        expect(form.getByText(/種類は符号の頭文字から入れています。確かめてください/)).toBeInTheDocument();
        expect(form.getByText(/寸法は空のまま足します/)).toBeInTheDocument();
        fireEvent.click(form.getByRole('button', { name: '1 か所を足す' }));
        await settle();
        // 1 か所だけでも、同じ入口（まとめて作る）へ 1 件の一覧で送る
        expect(mocks.bulk.mock.calls).toEqual([
            ['f1', [{ type: 'SLB', name: 'CS20', width: null, depth: null, height: null, pos_x: 4, pos_y: 5.5, pos_z: 0 }]],
        ]);
        expect(mocks.create).not.toHaveBeenCalled();
        expect(mocks.toastSuccess).toHaveBeenCalledWith('CS20 を 1 か所足しました。位置と寸法を確かめてください', { position: 'bottom-left' });
    });

    it('種類を決められなかった符号は、選び直しを求める（注意の色）', async () => {
        mocks.review.mockResolvedValue(review({ missing_symbols: [label('TC', { type: 'BEM', type_source: null })] }));
        await show();
        openBand();
        fireEvent.click(button('TC を足す'));
        const note = inBand().getByText('種類を決められませんでした。選び直してください');
        expect(note).toHaveClass('text-amber-300');
    });

    it('「やめる」で入力を閉じる（何も送らない）。入力は 1 度に 1 行だけ', async () => {
        await show();
        openBand();
        fireEvent.click(button('G1A を足す'));
        expect(inBand().getByRole('group', { name: 'G1A を部材として足す' })).toBeInTheDocument();
        fireEvent.click(button('CS20 を対象外にする'));
        expect(inBand().queryByRole('group', { name: 'G1A を部材として足す' })).toBeNull();
        expect(inBand().getByRole('group', { name: 'CS20 を対象外にする理由と範囲' })).toBeInTheDocument();
        fireEvent.click(button('やめる'));
        expect(inBand().queryByRole('group')).toBeNull();
        expect(mocks.bulk).not.toHaveBeenCalled();
        expect(mocks.create).not.toHaveBeenCalled();
        expect(mocks.dismiss).not.toHaveBeenCalled();
    });

    it.each([
        ['承認済みの案件（409）', { status: 409, data: { error: { code: 'CONFLICT', message: '承認済みのため変更できません' } } }],
        ['内容の誤り（422）', { status: 422, data: { error: { code: 'VALIDATION_ERROR', message: '型枠の区分は、この案件の区分の一覧から選んでください' } } }],
        ['権限が無い（403）', { status: 403, data: { error: { code: 'FORBIDDEN', message: '部材を追加する権限がありません' } } }],
    ])('サーバーが断った時（%s）は 1 つも足されていない。知らせるだけで、読み直さない', async (_label, response) => {
        const refused = { response };
        mocks.bulk.mockRejectedValueOnce(refused);
        await show();
        openBand();
        fireEvent.click(button('G1A を足す'));
        await settle();
        fireEvent.click(button('3 か所とも足す'));
        await settle();

        // 送るのは 1 回だけ（途中まで足して止まる、という状態が無い）
        expect(mocks.bulk).toHaveBeenCalledTimes(1);
        expect(mocks.notify).toHaveBeenCalledTimes(1);
        expect(mocks.notify).toHaveBeenCalledWith(refused, { fallback: '部材を追加できませんでした' });
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.list).not.toHaveBeenCalled();
        expect(mocks.state.setFloorMembers).not.toHaveBeenCalled();
        expect(mocks.review).toHaveBeenCalledTimes(1);
        // 一覧も入力もそのまま（直してやり直せる）
        expect(tableRows()[0]).toEqual(['▸G1A ×3', NOT_READ_TEXT, '3 か所', '足す対象外にする']);
        expect(inBand().getByRole('group', { name: 'G1A を部材として足す' })).toBeInTheDocument();
        expect(button('3 か所とも足す')).toBeEnabled();
    });

    it.each([
        ['応答が無い', new Error('Network Error')],
        ['サーバーの中の誤り（502）', { response: { status: 502, data: {} } }],
        ['サーバーの中の誤り（500）', { response: { status: 500, data: { error: { code: 'INTERNAL_ERROR', message: '内部エラーが発生しました' } } } }],
    ])('足せたかどうかが分からない失敗（%s）は、階の部材と読取確認を読み直してから知らせる（二重に足させない）', async (_label, failure) => {
        mocks.bulk.mockRejectedValueOnce(failure);
        // サーバーでは足せていた: 読み直すと部材が増えていて、CS20 は一覧から無くなる
        const listed = [column, girder, { ...column, id: 'n0', name: 'CS20', type: 'SLB', pos_x: 4, pos_y: 5.5 }];
        mocks.list.mockResolvedValue({ data: { members: listed } });
        mocks.review.mockResolvedValueOnce(review()).mockResolvedValue(review({ missing_symbols: [...G1A, ...SG1] }));
        await show();
        openBand();
        fireEvent.click(button('CS20 を足す'));
        await settle();
        fireEvent.click(button('1 か所を足す'));
        await settle();

        expect(mocks.bulk).toHaveBeenCalledTimes(1);
        // 階の部材を読み直して表に出し、読取確認も読み直す
        expect(mocks.list).toHaveBeenCalledTimes(1);
        expect(mocks.list).toHaveBeenCalledWith('f1');
        expect(mocks.state.setFloorMembers).toHaveBeenCalledWith('f1', listed);
        expect(mocks.review).toHaveBeenCalledTimes(2);
        // 足せたとは言わない。確かめられなかったことと、読み直したことを知らせる
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.notify).toHaveBeenCalledTimes(1);
        expect(mocks.notify).toHaveBeenCalledWith(failure, {
            fallback: '部材を追加できませんでした',
            prefix: 'CS20 を足せたかどうかを確かめられませんでした。一覧を読み直しました: ',
        });
        // 足されていたので、一覧から無くなっている（もう一度足せない）。行が無くなった入力は閉じる
        expect(inBand().queryByRole('button', { name: 'CS20 を足す' })).toBeNull();
        expect(inBand().queryByRole('group')).toBeNull();
        expect(mocks.toastWarning).not.toHaveBeenCalled();
    });

    it('足せたかどうかが分からず、足されていなかった時は、読み直した一覧に残る（入力もそのまま。もう一度足せる）', async () => {
        const offline = new Error('Network Error');
        mocks.bulk.mockRejectedValueOnce(offline);
        await show();
        openBand();
        fireEvent.click(button('CS20 を足す'));
        await settle();
        fireEvent.click(button('1 か所を足す'));
        await settle();
        expect(mocks.list).toHaveBeenCalledTimes(1);
        expect(mocks.review).toHaveBeenCalledTimes(2);
        expect(inBand().getByRole('group', { name: 'CS20 を部材として足す' })).toBeInTheDocument();

        fireEvent.click(button('1 か所を足す'));
        await settle();
        expect(mocks.bulk).toHaveBeenCalledTimes(2);
        expect(mocks.toastSuccess).toHaveBeenCalledWith('CS20 を 1 か所足しました。位置と寸法を確かめてください', { position: 'bottom-left' });
    });

    it('足せたかどうかが分からず、階の部材も読み直せなかった時は、読み直せなかったと知らせる', async () => {
        const offline = new Error('Network Error');
        mocks.bulk.mockRejectedValueOnce(offline);
        mocks.list.mockRejectedValueOnce(new Error('Network Error'));
        await show();
        openBand();
        fireEvent.click(button('CS20 を足す'));
        await settle();
        fireEvent.click(button('1 か所を足す'));
        await settle();
        expect(mocks.state.setFloorMembers).not.toHaveBeenCalled();
        expect(mocks.notify).toHaveBeenCalledWith(offline, {
            fallback: '部材を追加できませんでした',
            prefix: 'CS20 を足せたかどうかを確かめられませんでした。一覧も読み直せませんでした。画面を読み込み直して確かめてください: ',
        });
        // 読取確認は読み直しに行く
        expect(mocks.review).toHaveBeenCalledTimes(2);
    });

    it('足した部材の一覧を読み直せなかった時も、読取確認は読み直す（同じ符号を二度足させない）', async () => {
        mocks.list.mockRejectedValue(new Error('offline'));
        mocks.review.mockResolvedValueOnce(review()).mockResolvedValue(review({ missing_symbols: [...G1A, ...SG1] }));
        await show();
        openBand();
        fireEvent.click(button('CS20 を足す'));
        await settle();
        fireEvent.click(button('1 か所を足す'));
        await settle();
        expect(mocks.notify).toHaveBeenCalledWith(expect.any(Error), {
            message: '部材は足しましたが、表を読み直せませんでした。画面を読み込み直してください',
        });
        expect(mocks.state.setFloorMembers).not.toHaveBeenCalled();
        expect(mocks.review).toHaveBeenCalledTimes(2);
        expect(inBand().queryByRole('button', { name: 'CS20 を足す' })).toBeNull();
    });

    it('「区分を足す…」で型枠の区分と範囲の画面を開き、閉じたら区分の選択肢を読み直す', async () => {
        await show();
        openBand();
        fireEvent.click(button('G1A を足す'));
        await settle();
        expect(mocks.classesGet).toHaveBeenCalledTimes(1);

        fireEvent.click(button('区分を足す…'));
        const dialog = within(screen.getByRole('dialog', { name: '型枠の区分と範囲' }));
        await settle();
        expect(mocks.classesGet).toHaveBeenCalledTimes(2);

        // 画面で区分を足した後（保存済み）に閉じる → 選択肢に出る
        mocks.classesGet.mockResolvedValue(faceClasses([{ ...FERRO_DECK, code: 'FLAT_DECK', name: 'フラットデッキ' }]));
        fireEvent.click(dialog.getByRole('button', { name: '閉じる' }));
        expect(screen.queryByRole('dialog')).toBeNull();
        await settle();
        expect(mocks.classesGet).toHaveBeenCalledTimes(3);
        const bottom = inBand().getByRole('combobox', { name: 'G1A の底面の区分' }) as HTMLSelectElement;
        expect(Array.from(bottom.options).map(option => option.textContent))
            .toEqual(['指定なし（決まり・既定に従う）', '普通型枠', '打放型枠', 'フェローデッキ', 'フラットデッキ']);
        // 入力は開いたまま、続けて足せる
        fireEvent.change(bottom, { target: { value: 'FLAT_DECK' } });
        fireEvent.click(button('3 か所とも足す'));
        await settle();
        expect(mocks.bulk).toHaveBeenCalledTimes(1);
        const sent = mocks.bulk.mock.calls[0][1] as Record<string, unknown>[];
        expect(sent).toHaveLength(3);
        for (const body of sent) {
            expect(body).toMatchObject({ bottom_class: 'FLAT_DECK' });
            expect(body).not.toHaveProperty('side_class');
        }
    });

    it('「区分を足す…」の画面は、帯が外れても開いたまま（保存していない編集を消さない）', async () => {
        const ui = await show();
        openBand();
        fireEvent.click(button('G1A を足す'));
        await settle();
        fireEvent.click(button('区分を足す…'));
        const dialog = within(screen.getByRole('dialog', { name: '型枠の区分と範囲' }));
        await settle();
        // 画面の中で編集する（まだ保存していない）
        fireEvent.change(dialog.getByRole('textbox', { name: 'フェローデッキ の名前' }), { target: { value: 'ニューデッキ' } });
        expect(dialog.getByRole('status')).toHaveTextContent('まだ保存していない変更があります');

        // 裏で部材が変わって読取確認を読み直し、読めなかった → 帯が外れる
        mocks.review.mockRejectedValueOnce(new Error('offline'));
        state([column, { ...girder, width: 7 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(screen.queryByRole('region', { name: '部材になっていない符号' })).toBeNull();
        // 画面も、打った内容も残っている
        expect(screen.getByRole('dialog', { name: '型枠の区分と範囲' })).toBeInTheDocument();
        expect(dialog.getByRole('textbox', { name: 'ニューデッキ の名前' })).toHaveValue('ニューデッキ');
        expect(dialog.getByRole('status')).toHaveTextContent('まだ保存していない変更があります');

        // 読み直した結果が 3 つとも 0 になって、帯が出ない時も同じ
        mocks.review.mockResolvedValue(review({ missing_symbols: [], dismissed_symbols: [] }));
        state([column, { ...girder, width: 8 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(screen.queryByRole('region', { name: '部材になっていない符号' })).toBeNull();
        expect(dialog.getByRole('textbox', { name: 'ニューデッキ の名前' })).toHaveValue('ニューデッキ');

        // 保存して閉じられる（閉じた時に、区分の選択肢を読み直す）
        mocks.classesPut.mockResolvedValue(faceClasses());
        fireEvent.click(dialog.getByRole('button', { name: '保存' }));
        await settle();
        expect(mocks.classesPut).toHaveBeenCalledWith('p1', {
            classes: [{ code: 'FERRO_DECK', name: 'ニューデッキ', total: 'separate' }], rules: [], expected_revision: 'rev-1',
        });
        const before = mocks.classesGet.mock.calls.length;
        fireEvent.click(dialog.getByRole('button', { name: '閉じる' }));
        expect(screen.queryByRole('dialog')).toBeNull();
        await settle();
        expect(mocks.classesGet).toHaveBeenCalledTimes(before + 1);
    });

    it('区分の一覧を読めなかった時は知らせ、読み込み直せる（区分なしでは足せる）', async () => {
        mocks.classesGet.mockRejectedValueOnce(new Error('offline'));
        await show();
        openBand();
        fireEvent.click(button('G1A を足す'));
        await settle();
        const form = within(inBand().getByRole('group', { name: 'G1A を部材として足す' }));
        expect(form.getByRole('alert')).toHaveTextContent('型枠の区分の一覧を読み込めませんでした');
        expect(form.getByRole('button', { name: '3 か所とも足す' })).toBeEnabled();
        fireEvent.click(form.getByRole('button', { name: '読み込み直す' }));
        await settle();
        expect(form.queryByRole('alert')).toBeNull();
        expect(Array.from((form.getByRole('combobox', { name: 'G1A の側面の区分' }) as HTMLSelectElement).options)).toHaveLength(4);
    });
});

describe('対象外にする・戻す', () => {
    it('複数ある符号は、理由を付けて、この階の同じ符号をまとめて対象外にする（既定）', async () => {
        await show();
        openBand();
        fireEvent.click(button('G1A を対象外にする'));
        const form = within(inBand().getByRole('group', { name: 'G1A を対象外にする理由と範囲' }));
        // 理由の既定は、理由の種類ごとの文
        const reason = form.getByRole('textbox', { name: 'G1A を対象外にする理由' });
        expect(reason).toHaveValue('この位置には部材を作らない');
        const scope = form.getByRole('combobox', { name: 'G1A を対象外にする範囲' }) as HTMLSelectElement;
        expect(scope).toHaveValue('all');
        expect(Array.from(scope.options).map(option => option.textContent)).toEqual([
            'この階の同じ符号すべて（3 か所）',
            '1 か所目だけ（東西 1 m・南北 2 m）', '2 か所目だけ（東西 7 m・南北 2 m）', '3 か所目だけ（東西 13 m・南北 2 m）',
        ]);
        const confirm = form.getByRole('button', { name: '3 か所とも対象外にする' });
        expect(confirm).toBeEnabled();
        // 理由が空では確定できない
        fireEvent.change(reason, { target: { value: '  ' } });
        expect(confirm).toBeDisabled();
        expect(confirm).toHaveAttribute('title', '理由を入れると対象外にできます');
        fireEvent.click(confirm);
        expect(mocks.dismiss).not.toHaveBeenCalled();

        fireEvent.change(reason, { target: { value: ' 断面図の符号 ' } });
        mocks.review.mockResolvedValue(review({
            missing_symbols: [CS20, ...SG1],
            dismissed_symbols: [...DISMISSED, ...G1A.map(item => dismissed('G1A', { ...item, dismissed_id: 'd9', dismissed_reason: '断面図の符号' }))],
        }));
        fireEvent.click(confirm);
        await settle();

        expect(mocks.dismiss).toHaveBeenCalledTimes(1);
        expect(mocks.dismiss).toHaveBeenCalledWith('f1', { symbol: 'G1A', reason: '断面図の符号', all_same_symbol: true });
        expect(mocks.toastSuccess).toHaveBeenCalledWith('G1A を 3 か所とも対象外にしました', { position: 'bottom-left' });
        // 待たずに読み直す。部材は変えていないので、原図は出したまま
        expect(mocks.review).toHaveBeenCalledTimes(2);
        expect(drawing()).toHaveAttribute('data-image', 'drawing-1');
        expect(tableRows()).toEqual([['CS20', NOT_IN_SCHEDULE_TEXT, '東西 4 m・南北 5.5 m', '足す対象外にする']]);
        expect(inBand().getAllByRole('tab').map(item => item.textContent)).toEqual(['決めるもの 1 か所', '鉄骨 2 か所', '対象外にしたもの 6 か所']);
        expect(inBand().queryByRole('group')).toBeNull();
    });

    it('複数ある符号のうち 1 か所だけを対象外にできる（位置ごとの一覧から）', async () => {
        await show();
        openBand();
        fireEvent.click(button('G1A の位置ごとの一覧'));
        fireEvent.click(button('G1A の 2 か所目（東西 7 m・南北 2 m）のこの 1 か所だけ対象外にする'));
        const form = within(inBand().getByRole('group', { name: 'G1A を対象外にする理由と範囲' }));
        expect(form.getByRole('combobox', { name: 'G1A を対象外にする範囲' })).toHaveValue('G1A@0.31,0.21');
        expect(form.getByRole('textbox', { name: 'G1A を対象外にする理由' })).toHaveValue('この位置には部材を作らない');
        fireEvent.click(form.getByRole('button', { name: 'この 1 か所を対象外にする' }));
        await settle();
        // 1 か所だけの時は、その項目の page_x・page_y を送る
        expect(mocks.dismiss).toHaveBeenCalledWith('f1', {
            symbol: 'G1A', reason: 'この位置には部材を作らない', all_same_symbol: false, page_x: 0.31, page_y: 0.21,
        });
        expect(mocks.toastSuccess).toHaveBeenCalledWith('G1A の 1 か所を対象外にしました', { position: 'bottom-left' });
        expect(mocks.review).toHaveBeenCalledTimes(2);
    });

    it('打った理由を残したまま、範囲だけを選び直せる', async () => {
        await show();
        openBand();
        fireEvent.click(button('G1A を対象外にする'));
        fireEvent.change(inBand().getByRole('textbox', { name: 'G1A を対象外にする理由' }), { target: { value: '凡例の符号' } });
        fireEvent.click(button('G1A の位置ごとの一覧'));
        fireEvent.click(button('G1A の 3 か所目（東西 13 m・南北 2 m）のこの 1 か所だけ対象外にする'));
        expect(inBand().getByRole('textbox', { name: 'G1A を対象外にする理由' })).toHaveValue('凡例の符号');
        fireEvent.click(button('この 1 か所を対象外にする'));
        await settle();
        expect(mocks.dismiss).toHaveBeenCalledWith('f1', {
            symbol: 'G1A', reason: '凡例の符号', all_same_symbol: false, page_x: 0.51, page_y: 0.21,
        });
        // 範囲の選択で「すべて」に戻すこともできる
        fireEvent.click(button('G1A を対象外にする'));
        fireEvent.change(inBand().getByRole('combobox', { name: 'G1A を対象外にする範囲' }), { target: { value: 'G1A@0.11,0.21' } });
        expect(button('この 1 か所を対象外にする')).toBeEnabled();
        fireEvent.change(inBand().getByRole('combobox', { name: 'G1A を対象外にする範囲' }), { target: { value: 'all' } });
        expect(button('3 か所とも対象外にする')).toBeEnabled();
    });

    it('1 か所だけの行は、範囲の選択を出さず、その 1 か所を対象外にする', async () => {
        await show();
        openBand();
        fireEvent.click(button('CS20 を対象外にする'));
        const form = within(inBand().getByRole('group', { name: 'CS20 を対象外にする理由と範囲' }));
        expect(form.queryByRole('combobox')).toBeNull();
        expect(form.getByRole('textbox', { name: 'CS20 を対象外にする理由' })).toHaveValue('部材の符号ではない（注記・凡例）');
        fireEvent.click(form.getByRole('button', { name: 'この 1 か所を対象外にする' }));
        await settle();
        expect(mocks.dismiss).toHaveBeenCalledWith('f1', {
            symbol: 'CS20', reason: '部材の符号ではない（注記・凡例）', all_same_symbol: false, page_x: 0.4, page_y: 0.6,
        });
    });

    it('「対象外にしたもの」の表示は、符号・数・理由を出し、「戻す」で戻せる', async () => {
        await show();
        openBand();
        fireEvent.click(tab(/^対象外にしたもの/));
        expect(inBand().getAllByRole('columnheader').map(cell => cell.textContent)).toEqual(['符号', '対象外にした理由', '位置', '']);
        expect(tableRows()).toEqual([
            ['▸B5 ×2', '部材の符号ではない（注記・凡例）', '2 か所（まとめて対象外）', '戻す'],
            ['C9', 'この位置には部材を作らない', '東西 5 m・南北 7 m', '戻す'],
        ]);
        expect(inBand().queryByRole('button', { name: /を足す$/ })).toBeNull();

        mocks.review.mockResolvedValue(review({
            missing_symbols: [CS20, ...G1A, ...SG1, label('B5', { x: 2, y: 8, page_x: 0.21, page_y: 0.81 }), label('B5', { x: 3, y: 8, page_x: 0.22, page_y: 0.81 })],
            dismissed_symbols: [DISMISSED[2]],
        }));
        fireEvent.click(button('B5 を戻す'));
        await settle();
        expect(mocks.restore).toHaveBeenCalledTimes(1);
        expect(mocks.restore).toHaveBeenCalledWith('f1', 'd1');
        expect(mocks.toastSuccess).toHaveBeenCalledWith('B5 を戻しました', { position: 'bottom-left' });
        expect(mocks.review).toHaveBeenCalledTimes(2);
        expect(tableRows()).toEqual([['C9', 'この位置には部材を作らない', '東西 5 m・南北 7 m', '戻す']]);
        expect(inBand().getAllByRole('tab').map(item => item.textContent)).toEqual(['決めるもの 6 か所', '鉄骨 2 か所', '対象外にしたもの 1 か所']);

        // 1 か所だけ対象外にした行は、位置つきの名前で戻せる
        fireEvent.click(button('C9（東西 5 m・南北 7 m）を戻す'));
        await settle();
        expect(mocks.restore).toHaveBeenLastCalledWith('f1', 'd2');
    });

    it('一覧が古くて断られた時（その符号・その印がもう無い）は、知らせて読み直す', async () => {
        const stale = { response: { status: 422, data: { error: { code: 'VALIDATION_ERROR', message: 'この符号は、部材になっていない符号の一覧にありません（画面を読み直してください）' } } } };
        mocks.dismiss.mockRejectedValueOnce(stale);
        await show();
        openBand();
        fireEvent.click(button('CS20 を対象外にする'));
        fireEvent.click(button('この 1 か所を対象外にする'));
        await settle();
        expect(mocks.notify).toHaveBeenCalledWith(stale, { fallback: '対象外にできませんでした' });
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.review).toHaveBeenCalledTimes(2);

        const gone = { response: { status: 404, data: { error: { code: 'NOT_FOUND', message: '対象外の印が見つかりません（画面を読み直してください）' } } } };
        mocks.restore.mockRejectedValueOnce(gone);
        fireEvent.click(tab(/^対象外にしたもの/));
        fireEvent.click(button('B5 を戻す'));
        await settle();
        expect(mocks.notify).toHaveBeenLastCalledWith(gone, { fallback: '対象外を戻せませんでした' });
        expect(mocks.review).toHaveBeenCalledTimes(3);
    });

    it('通信の失敗は知らせるだけ（一覧も入力も残す）', async () => {
        const offline = new Error('Network Error');
        mocks.dismiss.mockRejectedValueOnce(offline);
        await show();
        openBand();
        fireEvent.click(button('CS20 を対象外にする'));
        fireEvent.click(button('この 1 か所を対象外にする'));
        await settle();
        expect(mocks.notify).toHaveBeenCalledWith(offline, { fallback: '対象外にできませんでした' });
        expect(mocks.review).toHaveBeenCalledTimes(1);
        expect(inBand().getByRole('group', { name: 'CS20 を対象外にする理由と範囲' })).toBeInTheDocument();
        expect(button('この 1 か所を対象外にする')).toBeEnabled();
    });
});

describe('対象外の欄を開いている間に、一覧が変わった時（位置の取り違えを起こさない）', () => {
    const GONE = '選んでいた位置は一覧から無くなりました。もう一度選んでください';

    it('「2 か所目だけ」が断られ、読み直すとその位置が無くなって行が 1 か所になった時は、欄を閉じて知らせる（残った 1 か所を対象外にしない）', async () => {
        const stale = { response: { status: 422, data: { error: { code: 'VALIDATION_ERROR', message: 'この位置の符号は、部材になっていない符号の一覧にありません（画面を読み直してください）' } } } };
        mocks.dismiss.mockRejectedValueOnce(stale);
        await show();
        openBand();
        fireEvent.click(button('G1A の位置ごとの一覧'));
        fireEvent.click(button('G1A の 2 か所目（東西 7 m・南北 2 m）のこの 1 か所だけ対象外にする'));
        // 2 か所目・3 か所目は、もう一覧に無い（別の画面で対象外にした・近くに同じ符号の部材ができた）。残るのは 1 か所目だけ
        mocks.review.mockResolvedValue(review({ missing_symbols: [CS20, G1A[0], ...SG1] }));
        fireEvent.click(button('この 1 か所を対象外にする'));
        await settle();

        expect(mocks.dismiss).toHaveBeenCalledTimes(1);
        expect(mocks.dismiss).toHaveBeenCalledWith('f1', {
            symbol: 'G1A', reason: 'この位置には部材を作らない', all_same_symbol: false, page_x: 0.31, page_y: 0.21,
        });
        expect(mocks.notify).toHaveBeenCalledWith(stale, { fallback: '対象外にできませんでした' });
        expect(mocks.review).toHaveBeenCalledTimes(2);
        // 行は G1A の 1 か所（1 か所目）になった。欄は閉じて、選び直しを求める
        expect(tableRows()[0]).toEqual(['G1A', NOT_READ_TEXT, '東西 1 m・南北 2 m', '足す対象外にする']);
        expect(inBand().queryByRole('group')).toBeNull();
        expect(inBand().queryByRole('button', { name: 'この 1 か所を対象外にする' })).toBeNull();
        expect(mocks.toastWarning).toHaveBeenCalledTimes(1);
        expect(mocks.toastWarning).toHaveBeenCalledWith(GONE, { position: 'bottom-left' });
        // 残った 1 か所目は、対象外にしていない（もう一度選んで、初めて送る）
        expect(mocks.dismiss).toHaveBeenCalledTimes(1);
        fireEvent.click(button('G1A を対象外にする'));
        fireEvent.click(button('この 1 か所を対象外にする'));
        await settle();
        expect(mocks.dismiss).toHaveBeenCalledTimes(2);
        expect(mocks.dismiss).toHaveBeenLastCalledWith('f1', {
            symbol: 'G1A', reason: 'この位置には部材を作らない', all_same_symbol: false, page_x: 0.11, page_y: 0.21,
        });
    });

    it('下の表で部材が変わって一覧が読み直され、選んでいた位置が無くなった時も、欄を閉じて知らせる（行に位置が残っていても）', async () => {
        const ui = await show();
        openBand();
        fireEvent.click(button('G1A の位置ごとの一覧'));
        fireEvent.click(button('G1A の 3 か所目（東西 13 m・南北 2 m）のこの 1 か所だけ対象外にする'));
        fireEvent.change(inBand().getByRole('textbox', { name: 'G1A を対象外にする理由' }), { target: { value: '断面図の符号' } });

        // 3 か所目の近くに同じ符号の部材ができた → 読み直すと、G1A は 1・2 か所目だけになる
        const next = deferred<ReadingReviewData>();
        mocks.review.mockReturnValueOnce(next.promise);
        state([column, girder, { ...girder, id: 'n0', pos_x: 13, pos_y: 2 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        // 読み直しの応答を待つ間は、直前の一覧のまま（欄も残る。操作は止まっている）
        expect(inBand().getByRole('group', { name: 'G1A を対象外にする理由と範囲' })).toBeInTheDocument();
        expect(button('この 1 か所を対象外にする')).toBeDisabled();
        expect(mocks.toastWarning).not.toHaveBeenCalled();

        await act(async () => { next.resolve(review({ missing_symbols: [CS20, G1A[0], G1A[1], ...SG1] })); });
        expect(tableRows()[0]).toEqual(['▾G1A ×2', NOT_READ_TEXT, '2 か所', '足す対象外にする']);
        expect(inBand().queryByRole('group')).toBeNull();
        expect(mocks.toastWarning).toHaveBeenCalledTimes(1);
        expect(mocks.toastWarning).toHaveBeenCalledWith(GONE, { position: 'bottom-left' });
        expect(mocks.dismiss).not.toHaveBeenCalled();
    });

    it('「すべて」を選んでいた欄は、位置が減っても閉じない（残っている同じ符号をまとめて対象外にする）', async () => {
        const ui = await show();
        openBand();
        fireEvent.click(button('G1A を対象外にする'));
        expect(button('3 か所とも対象外にする')).toBeEnabled();

        mocks.review.mockResolvedValue(review({ missing_symbols: [CS20, G1A[0], G1A[1], ...SG1] }));
        state([column, girder, { ...girder, id: 'n0', pos_x: 13, pos_y: 2 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(inBand().getByRole('group', { name: 'G1A を対象外にする理由と範囲' })).toBeInTheDocument();
        expect(mocks.toastWarning).not.toHaveBeenCalled();
        // 数は今の一覧の数に変わる
        fireEvent.click(button('2 か所とも対象外にする'));
        await settle();
        expect(mocks.dismiss).toHaveBeenCalledWith('f1', { symbol: 'G1A', reason: 'この位置には部材を作らない', all_same_symbol: true });
    });

    it('行そのものが一覧から無くなった時は、開いていた欄を閉じる（同じ符号が後で出直しても、前の入力を持ち越さない）', async () => {
        const ui = await show();
        openBand();
        // 「足す」の欄を開いている間に、CS20 が一覧から無くなる（知らせは出さない。行ごと消えるので分かる）
        fireEvent.click(button('CS20 を足す'));
        await settle();
        fireEvent.change(inBand().getByRole('combobox', { name: 'CS20 の種類' }), { target: { value: 'WAL' } });
        mocks.review.mockResolvedValue(review({ missing_symbols: [...G1A, ...SG1] }));
        state([column, girder, { ...column, id: 'n0', name: 'CS20', type: 'SLB', pos_x: 4, pos_y: 5.5 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(inBand().queryByRole('group')).toBeNull();
        expect(mocks.toastWarning).not.toHaveBeenCalled();

        // CS20 が一覧に出直しても（足した部材を外した）、前の入力は開かない。開き直すと、種類は既定に戻っている
        mocks.review.mockResolvedValue(review());
        state([column, girder]);
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(inBand().queryByRole('group')).toBeNull();
        fireEvent.click(button('CS20 を足す'));
        expect(inBand().getByRole('combobox', { name: 'CS20 の種類' })).toHaveValue('SLB');
        expect(mocks.bulk).not.toHaveBeenCalled();
    });

    it('1 か所だけの行で、その位置を選んでいた欄は、行が無くなった時に閉じて知らせる', async () => {
        const ui = await show();
        openBand();
        fireEvent.click(button('CS20 を対象外にする'));
        mocks.review.mockResolvedValue(review({ missing_symbols: [...G1A, ...SG1] }));
        state([column, girder, { ...column, id: 'n0', name: 'CS20', type: 'SLB', pos_x: 4, pos_y: 5.5 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(inBand().queryByRole('group')).toBeNull();
        expect(mocks.toastWarning).toHaveBeenCalledWith(GONE, { position: 'bottom-left' });
        expect(mocks.dismiss).not.toHaveBeenCalled();
    });
});

describe('処理中・読み直しの間・承認済みの案件', () => {
    it('処理中は操作を止める（同じ符号を二度送らない）', async () => {
        const pending = deferred<{ dismissed: object }>();
        mocks.dismiss.mockReturnValueOnce(pending.promise);
        await show();
        openBand();
        fireEvent.click(button('CS20 を対象外にする'));
        const confirm = button('この 1 か所を対象外にする');
        fireEvent.click(confirm);
        await settle();

        expect(band()).toHaveTextContent('処理しています…');
        expect(confirm).toBeDisabled();
        fireEvent.click(confirm);
        for (const name of ['G1A を足す', 'G1A を対象外にする', 'CS20 を足す', 'CS20 を対象外にする', 'やめる']) {
            expect(button(name)).toBeDisabled();
        }
        expect(inBand().getByRole('textbox', { name: 'CS20 を対象外にする理由' })).toBeDisabled();

        await act(async () => { pending.resolve({ dismissed: { id: 'd9' } }); });
        await settle();
        expect(mocks.dismiss).toHaveBeenCalledTimes(1);
        expect(band()).not.toHaveTextContent('処理しています…');
        expect(button('G1A を足す')).toBeEnabled();
    });

    it('足している間に階を変えて戻っても、前の処理が終わるまで、その階の帯は処理中のまま（同じ符号を二重に送れない）', async () => {
        const pending = deferred<object[]>();
        mocks.bulk.mockReturnValueOnce(pending.promise);
        mocks.review.mockImplementation(async (floorId: string) => (
            floorId === 'f1' ? review() : review({ missing_symbols: [CS20], dismissed_symbols: [] })));
        twoFloors('f1');
        const ui = await show();
        openBand();
        fireEvent.click(tab(/^鉄骨/));
        fireEvent.click(button('SG1 を足す'));
        await settle();
        fireEvent.click(button('2 か所とも足す'));
        await settle();
        expect(mocks.bulk).toHaveBeenCalledTimes(1);
        expect(band()).toHaveTextContent('処理しています…');

        // 送っている間に、別の階へ変える。その階の帯は、処理中ではない
        twoFloors('f2');
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(mocks.review).toHaveBeenLastCalledWith('f2');
        expect(band()).not.toHaveTextContent('処理しています…');
        openBand();
        expect(button('CS20 を足す')).toBeEnabled();

        // 元の階へ戻る。帯は作り直されるが、前の処理が終わっていないので、処理中のまま
        twoFloors('f1');
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(mocks.review).toHaveBeenLastCalledWith('f1');
        expect(band()).toHaveTextContent('処理しています…');
        openBand();
        fireEvent.click(tab(/^鉄骨/));
        // 一覧には、まだ足し終わっていない符号が残って見える。押せない（もう一度は送れない）
        expect(tableRows()).toEqual([['▸SG1 ×2', STEEL_TEXT, '2 か所', '足す']]);
        expect(button('SG1 を足す')).toBeDisabled();
        fireEvent.click(button('SG1 を足す'));
        expect(inBand().queryByRole('group')).toBeNull();
        expect(mocks.bulk).toHaveBeenCalledTimes(1);

        // 前の処理が終わると、処理中が外れる
        await act(async () => { pending.resolve([]); });
        await settle();
        expect(band()).not.toHaveTextContent('処理しています…');
        expect(button('SG1 を足す')).toBeEnabled();
        expect(mocks.bulk).toHaveBeenCalledTimes(1);
        expect(mocks.list).toHaveBeenCalledWith('f1');
        expect(mocks.toastSuccess).toHaveBeenCalledWith('SG1 を 2 か所足しました。位置と寸法を確かめてください', { position: 'bottom-left' });
    });

    it('処理中に読取確認を読めなくなって帯が外れても、出直した帯は、前の処理が終わるまで処理中のまま', async () => {
        const pending = deferred<object[]>();
        mocks.bulk.mockReturnValueOnce(pending.promise);
        const ui = await show();
        openBand();
        fireEvent.click(button('CS20 を足す'));
        await settle();
        fireEvent.click(button('1 か所を足す'));
        await settle();
        expect(band()).toHaveTextContent('処理しています…');

        // 裏で部材が変わって読取確認を読み直し、読めなかった → 帯が外れる
        mocks.review.mockRejectedValueOnce(new Error('offline'));
        state([column, { ...girder, width: 7 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(screen.queryByRole('region', { name: '部材になっていない符号' })).toBeNull();

        // もう一度読み直して読めた → 帯が出直す（作り直し）。前の処理は終わっていないので、処理中のまま
        state([column, { ...girder, width: 8 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(band()).toHaveTextContent('処理しています…');
        expect(button('CS20 を足す')).toBeDisabled();
        expect(button('G1A を対象外にする')).toBeDisabled();
        expect(mocks.bulk).toHaveBeenCalledTimes(1);

        await act(async () => { pending.resolve([]); });
        await settle();
        expect(band()).not.toHaveTextContent('処理しています…');
        expect(mocks.bulk).toHaveBeenCalledTimes(1);
    });

    it('部材の内容が変わってすぐ元へ戻っても（保存を断られて表示が戻った時など）、読み直しの間は帯を外さない', async () => {
        const ui = await show();
        openBand();
        fireEvent.click(button('CS20 を対象外にする'));
        fireEvent.change(inBand().getByRole('textbox', { name: 'CS20 を対象外にする理由' }), { target: { value: 'あとで確かめる' } });
        const next = deferred<ReadingReviewData>();
        mocks.review.mockReturnValueOnce(next.promise);

        // 表で入れた値が断られて、ストアが表示を元の値へ戻した（内容は、前に読み終えた時と 1 文字も違わない）
        state([column, { ...girder, width: 7 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        state([column, girder]);
        ui.rerender(<ReadingReview projectId="p1" />);

        // 結果は消してあって、読み直しの最中。帯は直前の一覧のまま（打った理由も残る）。操作は止める
        expect(drawing()).toHaveAttribute('data-image', '');
        expect(band()).toHaveTextContent('読み直しています…');
        expect(inBand().getByRole('textbox', { name: 'CS20 を対象外にする理由' })).toHaveValue('あとで確かめる');
        expect(button('G1A を足す')).toBeDisabled();

        await tick();
        // 読み直しの応答を待っている間も同じ
        expect(band()).toHaveTextContent('読み直しています…');
        expect(mocks.review).toHaveBeenCalledTimes(2);
        await act(async () => { next.resolve(review()); });
        expect(band()).not.toHaveTextContent('読み直しています…');
        expect(drawing()).toHaveAttribute('data-image', 'drawing-1');
        expect(inBand().getByRole('textbox', { name: 'CS20 を対象外にする理由' })).toHaveValue('あとで確かめる');
        expect(button('G1A を足す')).toBeEnabled();
    });

    it('読み直しの間は、直前の一覧を出したまま操作を止める（帯を畳まない・消さない）', async () => {
        const reloading = deferred<ReadingReviewData>();
        await show();
        openBand();
        fireEvent.click(tab(/^対象外にしたもの/));
        mocks.review.mockReturnValueOnce(reloading.promise);
        fireEvent.click(button('B5 を戻す'));
        await settle();

        // 読み直しの応答を待っている間
        expect(band()).toHaveTextContent('読み直しています…');
        expect(tableRows()).toHaveLength(2);
        expect(button('B5 を戻す')).toBeDisabled();
        expect(button('C9（東西 5 m・南北 7 m）を戻す')).toBeDisabled();

        await act(async () => { reloading.resolve(review({ dismissed_symbols: [DISMISSED[2]] })); });
        expect(band()).not.toHaveTextContent('読み直しています…');
        expect(tableRows()).toHaveLength(1);
        expect(button('C9（東西 5 m・南北 7 m）を戻す')).toBeEnabled();
        expect(tab(/^対象外にしたもの/)).toHaveAttribute('aria-selected', 'true');
    });

    it('部材が変わって検査を読み直している間も、帯は直前の一覧のまま開いている', async () => {
        const ui = await show();
        openBand();
        const next = deferred<ReadingReviewData>();
        mocks.review.mockReturnValueOnce(next.promise);
        // 部材が変わる（足した・直した）→ 検査の結果はいったん消える
        state([column, girder, { ...girder, id: 'n0', pos_x: 1, pos_y: 2 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        expect(drawing()).toHaveAttribute('data-image', '');
        expect(band()).toHaveTextContent('読み直しています…');
        expect(tableRows()).toHaveLength(2);
        expect(button('G1A を足す')).toBeDisabled();

        await tick();
        await act(async () => { next.resolve(review({ missing_symbols: [CS20, G1A[1], G1A[2], ...SG1] })); });
        expect(band()).not.toHaveTextContent('読み直しています…');
        expect(tableRows()[0]).toEqual(['▸G1A ×2', NOT_READ_TEXT, '2 か所', '足す対象外にする']);
        expect(button('G1A を足す')).toBeEnabled();
    });

    it('検査の結果を読めなかった時は、帯を出さない（古い一覧を出し続けない）', async () => {
        const ui = await show();
        openBand();
        mocks.review.mockRejectedValueOnce(new Error('offline'));
        state([column, { ...girder, width: 7 }]);
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(screen.queryByRole('region', { name: '部材になっていない符号' })).toBeNull();
        expect(mocks.notify).toHaveBeenCalledWith(expect.any(Error), { fallback: '検査の結果を読めませんでした' });
    });

    it('階を変えると、帯は閉じた状態に戻る（前の階の一覧は出さない）', async () => {
        const ui = await show();
        openBand();
        fireEvent.click(tab(/^鉄骨/));
        mocks.state = {
            ...mocks.state,
            currentProject: { id: 'p1', name: 'p1', floors: [{ id: 'f1', name: '1F', members: [column, girder] }, { id: 'f2', name: '2F', members: [column] }] },
            currentFloorId: 'f2',
        };
        mocks.review.mockResolvedValue(review({ missing_symbols: [CS20], dismissed_symbols: [] }));
        ui.rerender(<ReadingReview projectId="p1" />);
        expect(screen.queryByRole('region', { name: '部材になっていない符号' })).toBeNull();
        await tick();
        expect(mocks.review).toHaveBeenLastCalledWith('f2');
        expect(band()).toHaveTextContent('決めるもの 1 か所・鉄骨 0 か所（型枠の対象外）・対象外にしたもの 0 か所');
        expect(button('部材になっていない符号を開く')).toHaveAttribute('aria-expanded', 'false');
        expect(drawing()).toHaveAttribute('data-kind', 'decide');
    });

    it('承認（確定）済みの案件では、一覧は見られるが操作できない', async () => {
        state([column, girder], { status: 'approved' });
        await show();
        openBand();
        for (const name of ['G1A を足す', 'G1A を対象外にする', 'CS20 を足す', 'CS20 を対象外にする']) {
            expect(button(name)).toBeDisabled();
            expect(button(name)).toHaveAttribute('title', '承認（確定）済みの案件は変更できません');
        }
        fireEvent.click(tab(/^対象外にしたもの/));
        expect(button('B5 を戻す')).toBeDisabled();
        // 位置は見られる
        fireEvent.click(button('B5 の位置を原図で示す'));
        expect(drawing()).toHaveAttribute('data-focus', 'B5@0.21,0.81 B5@0.22,0.81');
    });
});
