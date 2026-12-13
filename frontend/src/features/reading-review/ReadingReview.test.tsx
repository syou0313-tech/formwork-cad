import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ state: {} as Record<string, unknown>, takeoff: vi.fn(), image: vi.fn(), reasons: vi.fn(), review: vi.fn(), quantity: vi.fn(), notify: vi.fn(), calculating: false, list: vi.fn(), tasks: vi.fn(), readiness: vi.fn(), user: { id: 'u1', organization_id: 'o1' }, ready: true }));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: (selector: (state: Record<string, unknown>) => unknown) => selector(mocks.state) }));
vi.mock('@/store/useAuthStore', () => ({ useAuthStore: (selector: (state: { user: typeof mocks.user }) => unknown) => selector({ user: mocks.user }) }));
vi.mock('@/hooks/useProjectLoading', () => ({ useProjectLoading: () => ({ isProjectReady: mocks.ready }) }));
vi.mock('@/hooks/useUndoRedo', () => ({ useUndoRedo: vi.fn() }));
vi.mock('@/hooks/useCalculation', () => ({ useCalculation: () => ({ isCalculating: mocks.calculating, handleCalculate: vi.fn() }) }));
vi.mock('@/constants/errorMessages', () => ({ notifyApiError: mocks.notify }));
vi.mock('@/services/api', () => ({ api: { get: mocks.takeoff }, calculationDetailApi: { memberReasons: mocks.reasons }, readingReviewApi: { get: mocks.review }, calculationApi: { get: mocks.quantity, listActiveTasks: mocks.tasks }, membersApi: { list: mocks.list }, readinessApi: { get: mocks.readiness } }));
vi.mock('@/components/MemberConflictDialog', () => ({ MemberConflictDialog: () => null }));
vi.mock('./ReadingDrawing', () => ({ ReadingDrawing: ({ imageUrl, onImageStateChange }: { imageUrl: string | null; onImageStateChange: (state: string) => void }) => {
    mocks.image(onImageStateChange);
    return <div data-testid="image">{imageUrl}</div>;
} }));
import { CHECKS_FAILED, CHECKS_LOADING, ReadingReview } from './ReadingReview';
import { reviewTarget } from './reviewTarget';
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

describe('選んだ取込元と表の操作範囲', () => {
    const columns = ['C1', 'C2', 'C3', 'C3', 'C5', 'C6'].map((name, i) => ({ ...member, name, id: 'm' + (i + 1) }));
    const sources = [['m1', 'm3'], ['m2', 'm4', 'm5']].map((member_ids, i) => ({
        id: i ? 'b' : 'a', drawing_id: 'd', page: 1, filename: '伏図.pdf', region_count: 1, member_ids,
    }));
    const report = (id: string) => ({
        ...review(id), drawing: { id: 'd', page: 1, image_url: 'drawing-' + id }, source_id: id, sources,
        page_member_ids: sources.find(item => item.id === id)!.member_ids, overlaps: [],
        flags: { [id === 'a' ? 'm1' : 'm5']: [{ severity: 'warn', message: '幅が図面の文字にありません', code: 'NOT_IN_TEXT' }] },
    });
    const picker = () => screen.getByRole('combobox', { name: '照合する原図と読取範囲' });
    const row = (id: string) => document.querySelector<HTMLElement>(`[data-review-row="${id}"]`)!;
    const button = (name: string | RegExp) => screen.getByRole('button', { name });
    beforeEach(() => {
        state('p1', 'f1', columns);
        mocks.review.mockImplementation(async (_floor, id = 'a') => report(id));
        mocks.state.confirmReadings = vi.fn().mockResolvedValue({ confirmed: 1 });
        mocks.state.updateMembersBatch = vi.fn();
        mocks.quantity.mockResolvedValue({ data: { details: columns.map(({ id }) => ({
            id, calculation_status: 'calculated', formwork_area: 2, concrete_volume: 1,
        })) } });
    });

    it('範囲の切替で消えた警告を確認済みにしない。別の取込元、混在符号、手入力は一括操作の対象外', async () => {
        render(<ReadingReview projectId="p1" />); await tick();
        expect(row('g:COL|C1')).toHaveTextContent('幅が図面の文字にありません');
        fireEvent.change(picker(), { target: { value: 'b' } }); await tick(0);
        expect(row('g:COL|C1')).not.toHaveTextContent('幅が図面の文字にありません');
        fireEvent.click(button('問題のない 1 符号を確認')); await tick(0);
        expect(mocks.state.confirmReadings).toHaveBeenLastCalledWith(['m2']);
        fireEvent.click(button('注意の 1 符号も確認')); await tick(0);
        expect(mocks.state.confirmReadings).toHaveBeenLastCalledWith(['m5']);
        for (const name of ['C1', 'C3', 'C6']) {
            const target = row('g:COL|' + name);
            expect(within(target).queryByRole('button', { name: '確認' })).toBeNull();
            expect(target.querySelector('[data-editable-cell]')).toBeNull();
        }
        // 注意の C5 から C1, C2, C3, C6 まで一度に貼り付ける。
        fireEvent.paste(row('g:COL|C5').querySelector('[data-editable-cell]')!, {
            clipboardData: { getData: () => '2\n3\n4\n5\n6' },
        });
        expect(mocks.state.updateMembersBatch).toHaveBeenCalledWith([
            expect.objectContaining({ memberId: 'm5' }), expect.objectContaining({ memberId: 'm2' }),
        ], { label: '読取の貼り付け' });
        fireEvent.click(button('取込元別に確認'));
        expect(row('m:m3').querySelector('[data-editable-cell]')).toBeNull();
        expect(row('m:m4').querySelector('[data-editable-cell]')).toBeVisible();
        fireEvent.click(within(row('m:m4')).getByRole('button', { name: '確認' })); await tick(0);
        expect(mocks.state.confirmReadings).toHaveBeenLastCalledWith(['m4']);
        fireEvent.click(within(row('m:m3')).getByRole('button', { name: '取込元 1 を開く' })); await tick(0);
        expect(picker()).toHaveValue('a');
        expect(row('m:m3')).toHaveAttribute('aria-selected', 'true');
        expect(row('m:m4').querySelector('[data-editable-cell]')).toBeNull();
    });

    it('全階の拾い確認から原図の指定なしを開くと、手入力だけを表示し、この階全体の数量を保つ', async () => {
        HTMLDialogElement.prototype.showModal = function () { this.open = true; };
        HTMLDialogElement.prototype.close = function () { this.open = false; };
        const totals = { member_count: 1, counted: 1, excluded: 0, outside: 0, provisional: 0,
            unconfirmed: 0, overlapping: 0, area: 2, volume: 1 };
        mocks.takeoff.mockResolvedValue({ data: { totals, coverage_issues: [], page_count: 1, unresolved_page_count: 0,
            sources: [{ ...totals, floor_id: 'f1', floor_name: '1階', source_id: null }], empty_pages: [] } });
        render(<ReadingReview projectId="p1" />); await tick();
        expect(screen.getByTestId('image')).toHaveTextContent('drawing-a');
        fireEvent.click(button('全階の拾い確認')); await tick(0);
        fireEvent.click(button(/1階 原図の指定なし を開く/)); await tick(0);
        expect(picker()).toHaveValue('');
        expect(screen.getByTestId('image')).toBeEmptyDOMElement();
        expect(document.querySelectorAll('[data-review-row]')).toHaveLength(1);
        expect(row('g:COL|C6')).toBeVisible();
        expect(screen.getByText(/この階全体/)).toHaveTextContent('型枠 12.00㎡ ／ コンクリート 6.000m³');
        expect(button('問題のない 0 符号を確認')).toBeDisabled();
        fireEvent.click(button('C6 の原図と数量の根拠を表示'));
        expect(screen.getByRole('region', { name: '選んだ部材の根拠' })).toHaveTextContent('この部材には原図の指定がありません。');
        fireEvent.click(button('確認')); await tick(0);
        expect(mocks.state.confirmReadings).toHaveBeenCalledWith(['m6']);
        fireEvent.change(picker(), { target: { value: 'b' } }); await tick(0);
        expect(screen.getByTestId('image')).toHaveTextContent('drawing-b');
        expect(row('g:COL|C1')).toBeVisible();
        expect(mocks.quantity).toHaveBeenCalledTimes(1);
    });

    it('原図が1枚だけでも手入力との切替を残し、未照合の取込元を一括確認させない', async () => {
        state('p1', 'f1', [columns[0], columns[5]]);
        mocks.review.mockResolvedValue({ ...report('a'), flags: {}, sources: [{ ...sources[0], member_ids: ['m1'] }],
            page_member_ids: ['m1'], check_note: '原図を照合できません。', missing_summary: { checked: false } });
        render(<ReadingReview projectId="p1" />); await tick();
        expect(button('問題のない 0 符号を確認')).toBeDisabled();
        fireEvent.click(button('原図の指定なしを開く'));
        expect(picker()).toHaveValue('');
        expect(screen.getByTestId('image')).toBeEmptyDOMElement();
        expect(row('g:COL|C1')).toBeNull();
        expect(row('g:COL|C6')).toHaveAttribute('aria-selected', 'true');
    });

    it('腰壁へのリンクは仮配置した1枚だけを選び、質問の図面は部材と紐付けず照合値付きで表示する', async () => {
        const walls = ['w1', 'w2'].map(id => ({ ...member, type: 'HRW', name: '腰壁', width: 10, depth: 0.12, height: 0.3, id }));
        state('p1', 'f1', [...columns, ...walls]);
        mocks.quantity.mockResolvedValue({ data: { details: [
            { id: 'w2', calculation_status: 'calculated', formwork_area: 6.07, concrete_volume: 0.36, area_source: 'geometry_b' },
        ] } });
        mocks.state.confirmReadings = vi.fn();
        mocks.state.updateMembersBatch = vi.fn();
        const target = reviewTarget(new URLSearchParams(`floor=f1&member=w2&drawing=dw&page=2&source_sha256=${'a'.repeat(64)}`));
        render(<ReadingReview projectId="p1" initialTarget={target} />);
        await tick();
        expect(row('m:w1')).toHaveAttribute('aria-selected', 'false');
        expect(row('m:w2')).toHaveAttribute('aria-selected', 'true');
        expect(row('m:w2').querySelector('[data-editable-cell]')).toBeVisible();
        expect(picker()).toHaveValue('');
        expect(screen.getByText(/質問の参照図/)).toHaveTextContent('2頁');
        expect(screen.getByTestId('image')).toHaveTextContent(`/api/projects/p1/drawings/dw/pages/2/image?source_sha256=${'a'.repeat(64)}`);
        expect(screen.getByText(/部材に原図は未登録/)).toBeVisible();
        expect(screen.getByText(/長さの向きは東西方向/)).toBeVisible();
        expect(screen.getByRole('region', { name: '選んだ部材の根拠' })).toHaveTextContent('採用数量型枠 6.07㎡');
        expect(screen.getByText(/入力時の両面の面積は参考値/)).toBeVisible();
        fireEvent.click(button('選択を解除'));
        expect(screen.getByTestId('image')).toBeEmptyDOMElement();
        fireEvent.change(picker(), { target: { value: 'b' } }); await tick(0);
        expect(screen.getByTestId('image')).toHaveTextContent('drawing-b');
        expect(mocks.state.updateMembersBatch).not.toHaveBeenCalled();
        expect(mocks.state.confirmReadings).not.toHaveBeenCalled();
    });

    it('参照図の取得前は確認を止め、表示後に選択した1枚だけの向きと中心位置を直せる', async () => {
        const wall = { ...member, type: 'HRW', name: '腰壁', width: 0.12, depth: 10, height: 0.3, id: 'w1' };
        state('p1', 'f1', [...columns, wall]);
        mocks.state.confirmReadings = vi.fn().mockResolvedValue({ confirmed: 1 });
        mocks.state.updateMembersBatch = vi.fn();
        const target = reviewTarget(new URLSearchParams('floor=f1&member=w1&drawing=d&page=1'));
        render(<ReadingReview projectId="p1" initialTarget={target} />); await tick();
        expect(screen.getByText(/長さの向きは南北方向/)).toBeVisible();
        const selected = row('g:HRW|腰壁');
        const confirm = within(selected).getByRole('button', { name: '確認' });
        expect(confirm).toBeDisabled();
        act(() => mocks.image.mock.lastCall![0]('loaded'));
        expect(confirm).toBeEnabled();
        fireEvent.click(button('腰壁 の向きを変える'));
        expect(mocks.state.updateMembersBatch).toHaveBeenLastCalledWith([
            { memberId: 'w1', updates: { width: 10, depth: 0.12 } },
        ], { label: '向きの修正' });
        fireEvent.paste(selected.querySelectorAll('[data-editable-cell]')[4], {
            clipboardData: { getData: () => '5\t-0.25' },
        });
        expect(mocks.state.updateMembersBatch).toHaveBeenLastCalledWith([
            { memberId: 'w1', updates: { pos_x: 5, pos_y: -0.25 } },
        ], { label: '読取の貼り付け' });
        expect(mocks.state.confirmReadings).not.toHaveBeenCalled();
        fireEvent.click(confirm); await tick(0);
        expect(mocks.state.confirmReadings).toHaveBeenCalledWith(['w1']);
    });

    it.each(['drawing=d&page=1', 'drawing=d&page=0'])('参照図の未取得・失敗・不正指定は選択解除や別行の操作で確認できない（%s）', async query => {
        const wall = { ...member, type: 'HRW', name: '腰壁', width: 10, depth: 0.12, height: 0.3, id: 'w1' };
        state('p1', 'f1', [...columns, wall]);
        mocks.state.confirmReadings = vi.fn().mockResolvedValue({ confirmed: 1 });
        const target = reviewTarget(new URLSearchParams('floor=f1&member=w1&' + query));
        render(<ReadingReview projectId="p1" initialTarget={target} />); await tick();
        const confirm = () => within(row('g:HRW|腰壁')).getByRole('button', { name: '確認' });
        expect(confirm()).toBeDisabled();
        const first = mocks.image.mock.lastCall![0];
        act(() => first('failed'));
        fireEvent.click(button('選択を解除'));
        expect(confirm()).toBeDisabled();
        fireEvent.click(confirm());
        expect(mocks.state.confirmReadings).not.toHaveBeenCalled();
        fireEvent.click(button('C6 の原図と数量の根拠を表示'));
        expect(confirm()).toBeDisabled();
        fireEvent.click(within(row('g:COL|C6')).getByRole('button', { name: '確認' })); await tick(0);
        expect(mocks.state.confirmReadings).toHaveBeenCalledWith(['m6']);
        fireEvent.click(button('参照図を開く')); await tick(0);
        // 選択解除の前に発行した画像の応答を今回の照合に流用しない。
        act(() => first('loaded'));
        expect(confirm()).toBeDisabled();
        act(() => mocks.image.mock.lastCall![0]('loaded'));
        if (target.invalidReference) {
            expect(confirm()).toBeDisabled();
            expect(screen.getByText(/参照する原図を特定できません/)).toBeVisible();
        } else {
            expect(confirm()).toBeEnabled();
            fireEvent.click(confirm()); await tick(0);
            expect(mocks.state.confirmReadings).toHaveBeenLastCalledWith(['w1']);
        }
    });

    it('同じ符号は親行や一括で参照図付きの壁を確認せず、照合した1枚と他の壁を別々に確認する', async () => {
        const walls = ['w1', 'w2'].map(id => ({ ...member, type: 'HRW', name: '腰壁', width: 10, depth: 0.12, height: 0.3, id }));
        state('p1', 'f1', [...columns, ...walls]);
        mocks.state.confirmReadings = vi.fn().mockResolvedValue({ confirmed: 1 });
        const target = reviewTarget(new URLSearchParams('floor=f1&member=w2&drawing=d&page=1'));
        render(<ReadingReview projectId="p1" initialTarget={target} />); await tick();
        const confirm = (id: string) => within(row(id)).getByRole('button', { name: '確認' });
        fireEvent.click(button('選択を解除'));
        expect(confirm('g:HRW|腰壁')).toBeDisabled();
        expect(confirm('m:w2')).toBeDisabled();
        expect(button('問題のない 0 符号を確認')).toBeDisabled();
        expect(button('注意の 0 符号も確認')).toBeDisabled();
        fireEvent.click(confirm('m:w1')); await tick(0);
        expect(mocks.state.confirmReadings).toHaveBeenCalledWith(['w1']);
        fireEvent.click(within(row('m:w2')).getByRole('button', { name: '参照図を開く' })); await tick(0);
        act(() => mocks.image.mock.lastCall![0]('loaded'));
        expect(confirm('g:HRW|腰壁')).toBeDisabled();
        fireEvent.click(confirm('m:w2')); await tick(0);
        expect(mocks.state.confirmReadings).toHaveBeenLastCalledWith(['w2']);
        fireEvent.change(picker(), { target: { value: 'b' } }); await tick(0);
        fireEvent.click(button('問題のない 1 符号を確認')); await tick(0);
        expect(mocks.state.confirmReadings).toHaveBeenLastCalledWith(['m2']);
        expect(mocks.state.confirmReadings).toHaveBeenCalledTimes(3);
    });

    it('取込元がない階に戻った時も一括確認から参照する壁だけを外す', async () => {
        const wall = { ...member, type: 'HRW', name: '腰壁', width: 10, depth: 0.12, height: 0.3, id: 'w1' };
        mocks.review.mockResolvedValue({ ...review(''), drawing: null, sources: [], source_id: null });
        const target = reviewTarget(new URLSearchParams('floor=f1&member=w1&drawing=d&page=1'));
        const confirm = vi.fn().mockResolvedValue({ confirmed: 1 });
        state('p1', 'f1', [columns[0], wall]);
        const ui = render(<ReadingReview projectId="p1" initialTarget={target} />); await tick();
        state('p1', 'f2', [columns[0]]);
        ui.rerender(<ReadingReview projectId="p1" initialTarget={target} />); await tick();
        state('p1', 'f1', [columns[0], wall]);
        mocks.state.confirmReadings = confirm;
        ui.rerender(<ReadingReview projectId="p1" initialTarget={target} />); await tick();
        expect(within(row('g:HRW|腰壁')).getByRole('button', { name: '確認' })).toBeDisabled();
        fireEvent.click(button('問題のない 1 符号を確認')); await tick(0);
        expect(confirm).toHaveBeenCalledWith(['m1']);
        fireEvent.click(button('参照図を開く')); await tick(0);
        expect(screen.getByTestId('image')).toHaveTextContent('/drawings/d/pages/1/image');
    });

    it('全階から該当する組だけを開き、両方の原図・根拠を表示後に判断し、数量を変更しない', async () => {
        HTMLDialogElement.prototype.showModal = function () { this.open = true; };
        HTMLDialogElement.prototype.close = function () { this.open = false; };
        const totals = { member_count: 1, counted: 1, excluded: 0, outside: 0, provisional: 0, unconfirmed: 0, overlapping: 1, area: 2, volume: 1 };
        mocks.takeoff.mockResolvedValue({ data: { totals, coverage_issues: [], page_count: 1, unresolved_page_count: 0,
            sources: [{ ...totals, floor_id: 'f1', floor_name: '1階', source_id: 'b', filename: '伏図.pdf', page: 1 }], empty_pages: [] } });
        mocks.review.mockImplementation(async (_floor, id = 'a') => ({ ...report(id),
            overlay: { x_scale: 1, y_scale: 1, x_offset: 0, y_offset: 0, source: 'members' },
            overlaps: [{ member_ids: ['m1', 'm2'], basis: 'model', reason: '原点を照合' },
                { member_ids: ['m1', 'm3', 'm6'], basis: 'model', reason: '別組です' }],
        }));
        mocks.reasons.mockImplementation(async (_project, id) => ({
            total: 1, reasons: [{ id: 'r' + id, member_id: id, type_label: '型枠', reasoning: '計算過程' }],
        }));
        mocks.state.softDeleteMember = vi.fn();
        render(<ReadingReview projectId="p1" />); await tick();
        const findButton = (label: string | RegExp) => screen.getByText(label, { selector: 'button' });
        fireEvent.click(findButton('全階の拾い確認')); await tick(0);
        fireEvent.click(findButton(/重複の疑い/)); fireEvent.click(within(screen.getByRole('dialog')).getByRole('button', { name: /1階 伏図.*比較を開く/ })); await tick(0);
        const compare = within(screen.getByRole('region', { name: '二重計上の確認' }));
        expect(compare.getByText(/この階で 2 組・4 部材/)).toBeVisible();
        expect(compare.getByText('取込元 2を含む組')).toBeVisible();
        expect(compare.queryByText(/別組です/)).toBeNull();
        expect(findButton('同じ部材')).toBeDisabled();
        fireEvent.click(findButton('保留'));
        expect(compare.getByText(/保留します/)).toBeVisible();
        for (const number of [1, 2]) {
            fireEvent.click(compare.getByRole('button', { name: new RegExp('取込元 ' + number) })); await tick(0);
            expect(picker()).toHaveValue(number === 1 ? 'a' : 'b');
            act(() => mocks.image.mock.lastCall![0]('loaded'));
            if (number === 2) mocks.reasons.mockRejectedValueOnce(new Error('offline'));
            fireEvent.click(findButton('計算根拠を見る')); await tick(0);
            expect(findButton('同じ部材')).toBeDisabled();
            if (number === 2) { fireEvent.click(findButton('読み直す')); await tick(0); }
        }
        expect(compare.getAllByText('根拠を表示済み')).toHaveLength(2);
        fireEvent.click(findButton('別の部材'));
        expect(compare.getByText(/両方を残します/)).toBeVisible();
        fireEvent.click(findButton('同じ部材'));
        fireEvent.click(findButton('2を残す場合は1の行を見る')); await tick(0);
        expect(row('g:COL|C1')).toHaveAttribute('aria-selected', 'true');
        fireEvent.click(findButton('絞り込みを解除'));
        expect(compare.getByText(/連鎖した組/)).toBeVisible();
        expect(compare.getAllByRole('button', { name: '同じ部材' })).toHaveLength(1);
        expect(screen.getByText(/^この階全体/)).toHaveTextContent('型枠 12.00㎡ ／ コンクリート 6.000m³');
        expect(mocks.state.updateMembersBatch).not.toHaveBeenCalled();
        expect(mocks.state.confirmReadings).not.toHaveBeenCalled();
        expect(mocks.state.softDeleteMember).not.toHaveBeenCalled();
    });

    it('原図の出所がある部材は指定された参照図より取込元を優先し、該当行を開く', async () => {
        const target = reviewTarget(new URLSearchParams('floor=f1&member=m4&drawing=other&page=9'));
        render(<ReadingReview projectId="p1" initialTarget={target} />); await tick(); await tick(0);
        expect(row('m:m4')).toHaveAttribute('aria-selected', 'true');
        expect(picker()).toHaveValue('b');
        expect(screen.getByTestId('image')).toHaveTextContent('drawing-b');
        expect(screen.queryByText(/質問の参照図/)).toBeNull();
    });

    it('階が一致しない時はリンクの参照図や選択を持ち込まない', async () => {
        const target = reviewTarget(new URLSearchParams('floor=elsewhere&member=m6&drawing=other&page=9'));
        render(<ReadingReview projectId="p1" initialTarget={target} />); await tick();
        expect(screen.getByRole('alert')).toHaveTextContent('指定された階・部材が見つかりません');
        expect(screen.queryByText(/質問の参照図/)).toBeNull();
        expect(document.querySelector('[data-review-row][aria-selected=true]')).toBeNull();
    });

    it.each(['drawing=../wrong&page=1', 'drawing=d&page=0', 'drawing=d&page=1&source_sha256=x'])(
        '不正な参照指定 %s は別の原図で代用しない', async params => {
            const target = reviewTarget(new URLSearchParams('floor=f1&member=m6&' + params));
            render(<ReadingReview projectId="p1" initialTarget={target} />); await tick();
            expect(screen.getByRole('alert')).toHaveTextContent('参照する原図を特定できません');
            expect(screen.getByTestId('image')).toBeEmptyDOMElement();
            expect(row('g:COL|C6')).toHaveAttribute('aria-selected', 'true');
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
