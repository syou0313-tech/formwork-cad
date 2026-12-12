import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ state: {} as Record<string, unknown>, review: vi.fn(), quantity: vi.fn(), notify: vi.fn(), calculating: false, list: vi.fn(), tasks: vi.fn(), readiness: vi.fn(), user: { id: 'u1', organization_id: 'o1' }, ready: true }));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: (selector: (state: Record<string, unknown>) => unknown) => selector(mocks.state) }));
vi.mock('@/store/useAuthStore', () => ({ useAuthStore: (selector: (state: { user: typeof mocks.user }) => unknown) => selector({ user: mocks.user }) }));
vi.mock('@/hooks/useProjectLoading', () => ({ useProjectLoading: () => ({ isProjectReady: mocks.ready }) }));
vi.mock('@/hooks/useUndoRedo', () => ({ useUndoRedo: vi.fn() }));
vi.mock('@/hooks/useCalculation', () => ({ useCalculation: () => ({ isCalculating: mocks.calculating, handleCalculate: vi.fn() }) }));
vi.mock('@/constants/errorMessages', () => ({ notifyApiError: mocks.notify }));
vi.mock('@/services/api', () => ({ readingReviewApi: { get: mocks.review }, calculationApi: { get: mocks.quantity, listActiveTasks: mocks.tasks }, membersApi: { list: mocks.list }, readinessApi: { get: mocks.readiness } }));
vi.mock('@/components/MemberConflictDialog', () => ({ MemberConflictDialog: () => null }));
vi.mock('@/components/EditableCell', () => ({ EditableCell: () => null }));
vi.mock('./ReadingDrawing', () => ({ ReadingDrawing: ({ imageUrl }: { imageUrl: string | null }) => <div data-testid="image">{imageUrl}</div> }));
import { CHECKS_FAILED, CHECKS_LOADING, ReadingReview } from './ReadingReview';
const member = { id: 'm1', name: 'C1', type: 'COL', width: 1, depth: 1, height: 3, pos_x: 1, pos_y: 1, pos_z: 2, properties: {} };
const review = (name: string) => ({ drawing: { image_url: name }, flags: {}, overlay: null, page_member_ids: [], missing_symbols: [] });
const quantity = (area: number) => ({ data: { details: [{ id: 'm1', calculation_status: 'calculated', formwork_area: area, concrete_volume: 3 }] } });
function deferred<T>() { let resolve!: (value: T) => void; let reject!: (error: Error) => void; const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; }
function state(projectId = 'p1', floorId = 'f1', members: object[] = [member]) { mocks.state = { currentProject: { id: projectId, name: projectId, floors: [{ id: floorId, name: floorId, members }] }, currentFloorId: floorId, setFloorMembers: vi.fn() }; }
async function tick(ms = 400) { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); }
beforeEach(() => { vi.resetAllMocks(); mocks.ready = true; mocks.user = { id: 'u1', organization_id: 'o1' }; vi.useFakeTimers(); mocks.calculating = false; state(); mocks.review.mockResolvedValue(review('current')); mocks.quantity.mockResolvedValue(quantity(12)); mocks.list.mockResolvedValue({ data: { members: [member] } }); mocks.tasks.mockResolvedValue({ total: 0 }); mocks.readiness.mockResolvedValue({ items: [], summary: { errors: 0, warnings: 0, ok: 0, can_calculate: true } }); });
afterEach(() => { cleanup(); vi.useRealTimers(); });
describe('ReadingReview response scope', () => {
    it('全階の不足を階・種類・符号・不足欄で分け、対象階の同じ符号のうち不足した部材だけを選ぶ', async () => {
        const missing = (id: string, ...missing_fields: string[]) =>
            ({ ...member, id, input_status: { missing_fields, is_confirmed: false } });
        const lower = { id: 'f1', name: '1階', members: [
            missing('a', 'height'), missing('b', 'height'), missing('c', 'width', 'height'),
            { ...missing('d', 'height'), type: 'WAL' }, { ...missing('e', 'height'), is_deleted: true },
        ] };
        const upper = { id: 'f2', name: '2階', members: [member, missing('f', 'height')] };
        mocks.state.currentProject = { id: 'p1', name: '合成', floors: [lower, upper] };
        mocks.state.setCurrentFloor = vi.fn();
        const ui = render(<ReadingReview projectId="p1" />);
        await tick();
        fireEvent.click(screen.getByText('5部材'));
        const table = screen.getByRole('table', { name: '全階の不足寸法' });
        const groups = Array.from(table.querySelectorAll('tbody tr'));
        expect(groups.map(row => Array.from(row.querySelectorAll('td')).slice(0, 5).map(cell => cell.textContent))).toEqual([
            ['1階', '柱', 'C1', '高さ', '2'], ['1階', '柱', 'C1', '幅、高さ', '1'],
            ['1階', '壁', 'C1', '高さ', '1'], ['2階', '柱', 'C1', '高さ', '1'],
        ]);
        fireEvent.click(groups[3].querySelector('button')!);
        expect(mocks.state.setCurrentFloor).toHaveBeenCalledWith('f2');
        mocks.state.currentFloorId = 'f2';
        ui.rerender(<ReadingReview projectId="p1" />);
        await tick();
        expect(document.querySelector('[data-review-row="m:f"]')).toHaveAttribute('aria-selected', 'true');
        expect(document.querySelector('[data-review-row="m:m1"]')).toHaveAttribute('aria-selected', 'false');
        mocks.state.currentProject = { id: 'p1', name: '合成', floors: [{ ...upper, members: [member] }] };
        ui.rerender(<ReadingReview projectId="p1" />);
        expect(screen.queryByText(/全階の寸法不足/)).toBeNull();
    });

    it('rejects late old-floor responses after a newer success', async () => {
        const old = deferred<ReturnType<typeof review>>(); mocks.review.mockReturnValueOnce(old.promise);
        const ui = render(<ReadingReview projectId="p1" />); await tick();
        state('p1', 'f2'); ui.rerender(<ReadingReview projectId="p1" />); await tick();
        await act(async () => old.resolve(review('old')));
        expect(screen.getByTestId('image')).toHaveTextContent('current');
    });
    it('clears results and rejects pending results when the same floor becomes empty', async () => {
        const old = deferred<ReturnType<typeof review>>();
        const ui = render(<ReadingReview projectId="p1" />); await tick(); expect(screen.getByTestId('image')).toHaveTextContent('current');
        state('p1', 'f1', [{ ...member, width: 2 }]); mocks.review.mockReturnValueOnce(old.promise); ui.rerender(<ReadingReview projectId="p1" />); await tick();
        state('p1', 'f1', []); ui.rerender(<ReadingReview projectId="p1" />);
        await act(async () => old.resolve(review('old'))); expect(screen.getByTestId('image')).toBeEmptyDOMElement(); expect(screen.getByText('数量は未取得・未確定です')).toBeVisible();
    });
    it('invalidates source-only edits before the debounce and clears failed refresh', async () => {
        const ui = render(<ReadingReview projectId="p1" />); await tick();
        mocks.review.mockRejectedValueOnce(new Error('failed')); mocks.quantity.mockRejectedValueOnce(new Error('failed'));
        state('p1', 'f1', [{ ...member, properties: { source_drawing_id: 'new' } }]); ui.rerender(<ReadingReview projectId="p1" />);
        expect(screen.getByTestId('image')).toBeEmptyDOMElement(); await tick(); expect(screen.getByTestId('image')).toBeEmptyDOMElement(); expect(screen.getByText('数量は未取得・未確定です')).toBeVisible(); expect(mocks.notify).toHaveBeenCalledTimes(2);
    });
    it('rejects old-project quantities even with reused member and floor IDs', async () => {
        const old = deferred<ReturnType<typeof quantity>>(); mocks.quantity.mockReturnValueOnce(old.promise);
        const ui = render(<ReadingReview projectId="p1" />); await tick(); state('p2'); ui.rerender(<ReadingReview projectId="p2" />); await tick();
        await act(async () => old.resolve(quantity(999))); expect(screen.queryByText(/999/)).toBeNull(); expect(screen.getByText('型枠 12.00㎡ ／ コンクリート 3.000m³')).toBeVisible();
    });
    it('hides the previous project while the store is still loading', async () => {
        const ui = render(<ReadingReview projectId="p1" />); await tick(); ui.rerender(<ReadingReview projectId="p2" />); await tick(); expect(screen.queryByTestId('image')).toBeNull(); expect(mocks.review).toHaveBeenCalledTimes(1);
    });
    it('suppresses stale failures after switch and after unmount', async () => {
        const old = deferred<ReturnType<typeof review>>(); mocks.review.mockReturnValueOnce(old.promise);
        const ui = render(<ReadingReview projectId="p1" />); await tick(); state('p1', 'f2'); ui.rerender(<ReadingReview projectId="p1" />); await tick();
        await act(async () => old.reject(new Error('stale'))); expect(mocks.notify).not.toHaveBeenCalled();
        const pending = deferred<ReturnType<typeof review>>(); mocks.review.mockReturnValueOnce(pending.promise); state('p1', 'f3'); ui.rerender(<ReadingReview projectId="p1" />); await tick(); ui.unmount(); await act(async () => pending.reject(new Error('unmounted'))); expect(mocks.notify).not.toHaveBeenCalled();
    });
    it('rejects late quantities after repeated input edits', async () => {
        const old = deferred<ReturnType<typeof quantity>>(); mocks.quantity.mockReturnValueOnce(old.promise);
        const ui = render(<ReadingReview projectId="p1" />); await tick(); state('p1', 'f1', [{ ...member, width: 2 }]); ui.rerender(<ReadingReview projectId="p1" />); await tick(); state('p1', 'f1', [{ ...member, width: 3 }]); ui.rerender(<ReadingReview projectId="p1" />); await tick(); await act(async () => old.resolve(quantity(999))); expect(screen.queryByText(/999/)).toBeNull(); expect(mocks.quantity).toHaveBeenCalledTimes(3);
    });
    it('does not apply a previous A member reload after A-B-A navigation', async () => {
        const old = deferred<{ data: { members: object[] } }>(); mocks.list.mockReturnValueOnce(old.promise); mocks.calculating = true;
        const ui = render(<ReadingReview projectId="p1" />); await tick(); mocks.calculating = false; ui.rerender(<ReadingReview projectId="p1" />); await tick(0);
        const setter = mocks.state.setFloorMembers;
        state('p1', 'f2'); ui.rerender(<ReadingReview projectId="p1" />); await tick(0); state(); ui.rerender(<ReadingReview projectId="p1" />); await tick(0);
        await act(async () => old.resolve({ data: { members: [{ ...member, name: 'obsolete' }] } })); await tick(1000);
        expect(setter).not.toHaveBeenCalled(); expect(mocks.tasks).not.toHaveBeenCalled();
    });
    it('does not treat a task polling failure as completion or display zero totals', async () => {
        mocks.calculating = true; const ui = render(<ReadingReview projectId="p1" />); await tick(); mocks.calculating = false; mocks.tasks.mockRejectedValueOnce(new Error('offline'));
        ui.rerender(<ReadingReview projectId="p1" />); await tick(1000);
        expect(mocks.quantity).toHaveBeenCalledTimes(1); expect(screen.getByText('数量は未取得・未確定です')).toBeVisible(); expect(mocks.notify).toHaveBeenCalledTimes(1);
    });
    it('rejects old success after a new floor fails', async () => {
        const old = deferred<ReturnType<typeof review>>(); mocks.review.mockReturnValueOnce(old.promise); const ui = render(<ReadingReview projectId="p1" />); await tick();
        state('p1', 'f2'); mocks.review.mockRejectedValueOnce(new Error('new failed')); ui.rerender(<ReadingReview projectId="p1" />); await tick(); await act(async () => old.resolve(review('obsolete')));
        expect(screen.getByTestId('image')).toBeEmptyDOMElement(); expect(mocks.notify).toHaveBeenCalledTimes(1);
    });
    it('hides source results immediately on input-status-only changes', async () => {
        const ui = render(<ReadingReview projectId="p1" />); await tick(); state('p1', 'f1', [{ ...member, input_status: { is_confirmed: false, issues: [] } }]); ui.rerender(<ReadingReview projectId="p1" />);
        expect(screen.getByTestId('image')).toBeEmptyDOMElement(); await tick(0);
    });

});

describe('ReadingReview identity boundary', () => {
    it.each(['organization_id', 'id'] as const)('invalidates earlier source and quantities after %s changes', async field => {
        const old = deferred<ReturnType<typeof review>>();
        const oldQuantity = deferred<ReturnType<typeof quantity>>();
        mocks.review.mockReturnValueOnce(old.promise);
        mocks.quantity.mockReturnValueOnce(oldQuantity.promise);
        const ui = render(<ReadingReview projectId="p1" />); await tick();
        mocks.user = { ...mocks.user, [field]: 'new-identity' };
        ui.rerender(<ReadingReview projectId="p1" />);
        expect(screen.getByTestId('image')).toBeEmptyDOMElement();
        await tick();
        await act(async () => { old.resolve(review('old-identity')); oldQuantity.resolve(quantity(999)); });
        expect(screen.getByTestId('image')).toHaveTextContent('current');
        expect(screen.queryByText(/999/)).toBeNull();
    });
    it('does not resurrect the first identity response after A-B-A', async () => {
        const old = deferred<ReturnType<typeof review>>();
        mocks.review.mockReturnValueOnce(old.promise);
        const ui = render(<ReadingReview projectId="p1" />); await tick();
        mocks.user = { id: 'u2', organization_id: 'o2' }; ui.rerender(<ReadingReview projectId="p1" />); await tick();
        mocks.user = { id: 'u1', organization_id: 'o1' }; ui.rerender(<ReadingReview projectId="p1" />); await tick();
        await act(async () => old.resolve(review('old-A')));
        expect(screen.getByTestId('image')).toHaveTextContent('current');
    });
});

it('does not show old shared store data or request review/quantities before the new identity loads', async () => {
    mocks.ready = false;
    const ui = render(<ReadingReview projectId="p1" />); await tick();
    expect(screen.queryByLabelText('読取確認画面')).toBeNull();
    expect(mocks.review).not.toHaveBeenCalled();
    expect(mocks.quantity).not.toHaveBeenCalled();
    mocks.ready = true; ui.rerender(<ReadingReview projectId="p1" />); await tick();
    expect(screen.getByTestId('image')).toHaveTextContent('current');
});


describe('ReadingReview 底盤の可能性（2026-11-11）', () => {
    const slab = (id: string, name: string, extra: object = {}) => ({ id, name, type: 'SLB', width: 5, depth: 5, height: 0.2, pos_x: 2.5, pos_y: 2.5, pos_z: -0.1, properties: {}, bottom_face_policy: null, ...extra });
    const candidates = [
        { id: 'fs1', floor_id: 'f1', floor_name: 'f1', name: 'FS1', reasons: ['名前に「FS」を含みます'] },
        { id: 'fs2', floor_id: 'f1', floor_name: 'f1', name: 'FS2', reasons: ['上に壁が立っています（W1）', '案件の床板で最も低い位置にあります（下端 -0.200m）'] },
        { id: 'fs9', floor_id: 'f0', floor_name: '基礎', name: 'FS9', reasons: ['名前に「FS」を含みます'] },
    ];
    const readinessWith = (members: typeof candidates) => ({ items: [{ key: 'base_slab_candidates', level: 'warning', label_ja: '底盤の可能性', count: members.length, hint_ja: null, members }], summary: { errors: 0, warnings: 1, ok: 0, can_calculate: true } });
    function withApply() {
        const apply = vi.fn().mockResolvedValue({ updated: 2, skipped: 0, failed: 0 });
        mocks.state = { ...mocks.state, applyBottomFacePolicy: apply };
        return apply;
    }

    it('この階の候補を名指しし、まとめて底盤として扱える（ほかの階の件数も知らせる）', async () => {
        state('p1', 'f1', [member, slab('fs1', 'FS1'), slab('fs2', 'FS2')]);
        const apply = withApply();
        mocks.readiness.mockResolvedValue(readinessWith(candidates));
        render(<ReadingReview projectId="p1" />); await tick();

        expect(mocks.readiness).toHaveBeenCalledWith('p1');
        const region = screen.getByRole('region', { name: '底盤の可能性がある床板' });
        expect(region).toHaveTextContent('底盤（地面に直接打つ床板）の可能性があります：FS1・FS2');
        expect(region).toHaveTextContent('ほかの階にも 1 件あります');
        // 行にも理由と同じ操作を出す
        expect(screen.getAllByTestId('base-slab-row-action')).toHaveLength(2);
        expect(screen.getAllByTestId('base-slab-row-action')[1]).toHaveTextContent('底盤の可能性：上に壁が立っています（W1）。案件の床板で最も低い位置にあります（下端 -0.200m）');

        fireEvent.click(screen.getByRole('button', { name: '2 件とも底盤として扱う（基礎として先に計る・底面型枠を計上しない）' }));
        expect(apply).toHaveBeenCalledWith([{ floorId: 'f1', memberId: 'fs1' }, { floorId: 'f1', memberId: 'fs2' }], 'base');
        await tick();
        fireEvent.click(screen.getByRole('button', { name: '2 件とも床板として扱う（底面型枠を計上する）' }));
        expect(apply).toHaveBeenLastCalledWith([{ floorId: 'f1', memberId: 'fs1' }, { floorId: 'f1', memberId: 'fs2' }], 'include');
        await tick();
        // 土間（底盤ではない地面の上の床）は「計上しない」。順序は床板のまま（2026-11-12）
        fireEvent.click(screen.getByRole('button', { name: '2 件とも土間として扱う（底面型枠を計上しない）' }));
        expect(apply).toHaveBeenLastCalledWith([{ floorId: 'f1', memberId: 'fs1' }, { floorId: 'f1', memberId: 'fs2' }], 'exclude');
    });

    it('床板と確かめた行は「床板として扱う」で include を送る。人が選んだ部材には操作を出さない', async () => {
        state('p1', 'f1', [member, slab('fs1', 'FS1'), slab('fs2', 'FS2', { bottom_face_policy: 'include' })]);
        const apply = withApply();
        mocks.readiness.mockResolvedValue(readinessWith(candidates));
        render(<ReadingReview projectId="p1" />); await tick();

        // FS2 は人が「計上する」を選んだ（積算準備の取り直しの前でも操作を出さない）
        expect(screen.queryByRole('button', { name: 'FS2 を床板として扱う（底面型枠を計上する）' })).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: 'FS1 を床板として扱う（底面型枠を計上する）' }));
        expect(apply).toHaveBeenCalledWith([{ floorId: 'f1', memberId: 'fs1' }], 'include');
    });

    it('「土間の底面を型枠に数える設定です」の行にも同じ操作を出す（候補に無くても）。土間は「土間として扱う」で exclude', async () => {
        const doma = slab('dm1', '土間1');
        const done = slab('dm2', '土間2', { bottom_face_policy: 'exclude' });
        state('p1', 'f1', [doma, done]);
        const apply = withApply();
        mocks.review.mockResolvedValue({ ...review('current'), flags: {
            dm1: [{ code: 'ON_GROUND', severity: 'warn', message: '土間の底面を型枠に数える設定です', field: null }],
            dm2: [{ code: 'ON_GROUND', severity: 'warn', message: '土間の底面を型枠に数える設定です', field: null }],
        } });
        render(<ReadingReview projectId="p1" />); await tick();

        expect(screen.queryByRole('region', { name: '底盤の可能性がある床板' })).toBeNull();
        expect(screen.getAllByText('土間の底面を型枠に数える設定です').length).toBeGreaterThan(0);
        // すでに「計上しない」の部材には出さない
        expect(screen.queryByRole('button', { name: '土間2 を底盤として扱う（基礎として先に計る・底面型枠を計上しない）' })).toBeNull();
        expect(screen.queryByRole('button', { name: '土間2 を土間として扱う（底面型枠を計上しない）' })).toBeNull();
        // 土間は底盤ではない: 「土間として扱う」で exclude（順序は床板のまま。壁式構造の壁が貫く）
        fireEvent.click(screen.getByRole('button', { name: '土間1 を土間として扱う（底面型枠を計上しない）' }));
        expect(apply).toHaveBeenCalledWith([{ floorId: 'f1', memberId: 'dm1' }], 'exclude');
        // 底盤（耐圧盤）と確かめた時は「底盤として扱う」で base
        await tick();
        fireEvent.click(screen.getByRole('button', { name: '土間1 を底盤として扱う（基礎として先に計る・底面型枠を計上しない）' }));
        expect(apply).toHaveBeenLastCalledWith([{ floorId: 'f1', memberId: 'dm1' }], 'base');
    });

    it('ロック中・柱には出さない', async () => {
        state('p1', 'f1', [member, slab('fs1', 'FS1', { is_locked: true })]);
        mocks.readiness.mockResolvedValue(readinessWith([candidates[0]]));
        render(<ReadingReview projectId="p1" />); await tick();
        expect(screen.queryByTestId('base-slab-row-action')).toBeNull();
    });

    it('案件を読み込むまで積算準備を読まない', async () => {
        mocks.ready = false;
        const ui = render(<ReadingReview projectId="p1" />); await tick();
        expect(mocks.readiness).not.toHaveBeenCalled();
        mocks.ready = true; ui.rerender(<ReadingReview projectId="p1" />); await tick();
        expect(mocks.readiness).toHaveBeenCalledTimes(1);
    });
});

describe('ReadingReview local trial size boundary', () => {
    // 試す範囲の欄は、使えるようにした環境（サーバの設定）だけに出る（2026-11-24）
    beforeEach(() => { mocks.review.mockResolvedValue({ ...review('current'), local_trial_available: true }); });
    it.each([false, undefined])('使えない環境（%s）では欄も開発中の文言も出さない', async available => {
        mocks.review.mockResolvedValue({ ...review('current'), local_trial_available: available });
        render(<ReadingReview projectId="p1" />); await tick();
        expect(screen.queryByLabelText('AI局所試験の準備情報')).toBeNull();
        expect(document.body.textContent).not.toMatch(/実送信不可|実承認未取得|費用上限未検証|局所試験/);
    });
    function chooseLarge() {
        fireEvent.click(screen.getByRole('radio', { name: /^大 / }));
        expect(screen.getByLabelText('選択内容の確認')).toHaveTextContent('選択：大');
    }
    // 欄は読取の答えが届くまで出ない。切り替えた直後に前の選択が見えず、届いた後も未選択のままであること
    async function expectUnset() {
        expect(screen.queryByText(/選択：大/)).toBeNull();
        await tick();
        expect(screen.getByLabelText('選択内容の確認')).toHaveTextContent('選択：未選択');
        screen.getAllByRole('radio').forEach(radio => expect(radio).not.toBeChecked());
    }
    it.each(['organization_id', 'id'] as const)('drops the choice on %s changes, including A-B-A', async field => {
        const ui = render(<ReadingReview projectId="p1" />); await tick(); chooseLarge();
        const original = mocks.user;
        mocks.user = { ...mocks.user, [field]: 'new-identity' };
        ui.rerender(<ReadingReview projectId="p1" />); await expectUnset();
        mocks.user = original;
        ui.rerender(<ReadingReview projectId="p1" />); await expectUnset();
    });
    it('drops the choice on project, floor and input-only changes', async () => {
        const ui = render(<ReadingReview projectId="p1" />); await tick(); chooseLarge();
        state('p2'); ui.rerender(<ReadingReview projectId="p2" />); await expectUnset(); chooseLarge();
        state('p2', 'f2'); ui.rerender(<ReadingReview projectId="p2" />); await expectUnset(); chooseLarge();
        state('p2', 'f2', [{ ...member, properties: { source_drawing_id: 'new' } }]);
        ui.rerender(<ReadingReview projectId="p2" />); await expectUnset();
    });
    it('does not issue reads, writes or quantity actions when switching size', async () => {
        const ui = render(<ReadingReview projectId="p1" />); await tick();
        const reads = mocks.review.mock.calls.length;
        const quantities = mocks.quantity.mock.calls.length;
        for (const label of ['小', '中', '大', '小']) {
            fireEvent.click(screen.getByRole('radio', { name: new RegExp('^' + label + ' ') }));
        }
        await tick(1000);
        expect(mocks.review).toHaveBeenCalledTimes(reads);
        expect(mocks.quantity).toHaveBeenCalledTimes(quantities);
        expect(mocks.list).not.toHaveBeenCalled();
        expect(mocks.tasks).not.toHaveBeenCalled();
        expect(mocks.state.setFloorMembers).not.toHaveBeenCalled();
        expect(screen.getByLabelText('選択内容の確認')).toHaveTextContent('実際の対象：未指定');
        ui.unmount();
    });
});

describe('検査を読めるまで確認させない（2026-11-12）', () => {
    const bulk = () => screen.getByRole('button', { name: '問題のない 1 符号を確認' });
    const rowConfirm = () => screen.getByRole('button', { name: '確認' });

    it('検査を読み込んでいる間は、まとめての確認も行の確認も押せない。読めたら押せる', async () => {
        const pending = deferred<ReturnType<typeof review>>(); mocks.review.mockReturnValueOnce(pending.promise);
        render(<ReadingReview projectId="p1" />); await tick();
        // 知らせの無い行は「確認待ち」に見えるが、検査の結果がまだ無い
        expect(bulk()).toBeDisabled(); expect(rowConfirm()).toBeDisabled();
        expect(screen.getByText(CHECKS_LOADING)).toBeVisible();
        expect(bulk()).toHaveAttribute('title', CHECKS_LOADING);
        await act(async () => pending.resolve(review('current')));
        expect(bulk()).toBeEnabled(); expect(rowConfirm()).toBeEnabled();
        expect(screen.queryByText(CHECKS_LOADING)).toBeNull();
    });

    it('検査を読めなかった時は、確認を止めたまま、読めなかったと知らせる', async () => {
        mocks.review.mockRejectedValueOnce(new Error('timeout'));
        render(<ReadingReview projectId="p1" />); await tick();
        expect(bulk()).toBeDisabled(); expect(rowConfirm()).toBeDisabled();
        expect(screen.getByText(CHECKS_FAILED)).toBeVisible();
        expect(rowConfirm()).toHaveAttribute('title', CHECKS_FAILED);
    });

    it('部材を直して検査を読み直している間も、確認は止まる', async () => {
        const ui = render(<ReadingReview projectId="p1" />); await tick();
        expect(bulk()).toBeEnabled();
        const pending = deferred<ReturnType<typeof review>>(); mocks.review.mockReturnValueOnce(pending.promise);
        state('p1', 'f1', [{ ...member, width: 2 }]); ui.rerender(<ReadingReview projectId="p1" />);
        expect(bulk()).toBeDisabled();
        await tick(); expect(bulk()).toBeDisabled();
        await act(async () => pending.resolve(review('current'))); expect(bulk()).toBeEnabled();
    });
});

describe('寸法の候補が食い違う部材の行（2026-11-24 W1-e）', () => {
    const conflict = { id: 'c', code: 'dimensions.same_basis_conflict', message: '同じ採用区分に異なる寸法候補があります（高さ 0.75 ／ 高さ 0.8）',
        resolved: false, state: 'pending', resolution_kind: 'drawing_evidence' };
    const split = { ...member, source_drawing_id: 'd1', source_page: 1, input_status: { is_confirmed: false, missing_fields: [], evidence_review: { issues: [conflict] } } };
    it('まとめての確認に数えず、行で 1 つずつ確かめる', async () => {
        state('p1', 'f1', [split]);
        const settle = vi.fn().mockResolvedValue(true); mocks.state.settleReading = settle;
        render(<ReadingReview projectId="p1" />); await tick();
        expect(screen.getByRole('button', { name: '注意の 0 符号も確認' })).toBeDisabled();
        expect(screen.queryByRole('button', { name: '確認' })).toBeNull();
        expect(screen.getByText(/高さ 0.75 ／ 高さ 0.8/)).toBeVisible();
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'C1 を今の値で確かめた' })); });
        expect(settle).toHaveBeenCalledWith('m1');
    });
    it('群の行では、開いて 1 つずつ確かめる。同じ群の確認できる部材は今までどおり確認できる', async () => {
        state('p1', 'f1', [split, { ...member, id: 'm2', input_status: { is_confirmed: false, missing_fields: [] } }]);
        render(<ReadingReview projectId="p1" />); await tick();
        expect(screen.getByRole('button', { name: '注意の 1 符号も確認' })).toBeEnabled();
        expect(screen.queryByRole('button', { name: 'C1 を今の値で確かめた' })).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: 'C1 を開いて確かめる' }));
        expect(screen.getAllByRole('button', { name: 'C1 を今の値で確かめた' })).toHaveLength(1);
        expect(screen.queryByRole('button', { name: 'C1 を開いて確かめる' })).toBeNull();
    });
});
