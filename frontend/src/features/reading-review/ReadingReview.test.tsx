import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ state: {} as Record<string, unknown>, review: vi.fn(), quantity: vi.fn(), notify: vi.fn(), calculating: false, list: vi.fn(), tasks: vi.fn(), user: { id: 'u1', organization_id: 'o1' }, ready: true }));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: (selector: (state: Record<string, unknown>) => unknown) => selector(mocks.state) }));
vi.mock('@/store/useAuthStore', () => ({ useAuthStore: (selector: (state: { user: typeof mocks.user }) => unknown) => selector({ user: mocks.user }) }));
vi.mock('@/hooks/useProjectLoading', () => ({ useProjectLoading: () => ({ isProjectReady: mocks.ready }) }));
vi.mock('@/hooks/useUndoRedo', () => ({ useUndoRedo: vi.fn() }));
vi.mock('@/hooks/useCalculation', () => ({ useCalculation: () => ({ isCalculating: mocks.calculating, handleCalculate: vi.fn() }) }));
vi.mock('@/constants/errorMessages', () => ({ notifyApiError: mocks.notify }));
vi.mock('@/services/api', () => ({ readingReviewApi: { get: mocks.review }, calculationApi: { get: mocks.quantity, listActiveTasks: mocks.tasks }, membersApi: { list: mocks.list } }));
vi.mock('@/components/MemberConflictDialog', () => ({ MemberConflictDialog: () => null }));
vi.mock('@/components/EditableCell', () => ({ EditableCell: () => null }));
vi.mock('./ReadingDrawing', () => ({ ReadingDrawing: ({ imageUrl }: { imageUrl: string | null }) => <div data-testid="image">{imageUrl}</div> }));
import { ReadingReview } from './ReadingReview';
const member = { id: 'm1', name: 'C1', type: 'COL', width: 1, depth: 1, height: 3, pos_x: 1, pos_y: 1, pos_z: 2, properties: {} };
const review = (name: string) => ({ drawing: { image_url: name }, flags: {}, overlay: null, page_member_ids: [], missing_symbols: [] });
const quantity = (area: number) => ({ data: { details: [{ id: 'm1', calculation_status: 'calculated', formwork_area: area, concrete_volume: 3 }] } });
function deferred<T>() { let resolve!: (value: T) => void; let reject!: (error: Error) => void; const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; }); return { promise, resolve, reject }; }
function state(projectId = 'p1', floorId = 'f1', members: object[] = [member]) { mocks.state = { currentProject: { id: projectId, name: projectId, floors: [{ id: floorId, name: floorId, members }] }, currentFloorId: floorId, setFloorMembers: vi.fn() }; }
async function tick(ms = 400) { await act(async () => { await vi.advanceTimersByTimeAsync(ms); }); }
beforeEach(() => { vi.resetAllMocks(); mocks.ready = true; mocks.user = { id: 'u1', organization_id: 'o1' }; vi.useFakeTimers(); mocks.calculating = false; state(); mocks.review.mockResolvedValue(review('current')); mocks.quantity.mockResolvedValue(quantity(12)); mocks.list.mockResolvedValue({ data: { members: [member] } }); mocks.tasks.mockResolvedValue({ total: 0 }); });
afterEach(() => { cleanup(); vi.useRealTimers(); });
describe('ReadingReview response scope', () => {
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


describe('ReadingReview local trial size boundary', () => {
    function chooseLarge() {
        fireEvent.click(screen.getByRole('radio', { name: /^大 / }));
        expect(screen.getByLabelText('選択内容の確認')).toHaveTextContent('選択：大');
    }
    function expectUnset() {
        expect(screen.getByLabelText('選択内容の確認')).toHaveTextContent('選択：未選択');
        screen.getAllByRole('radio').forEach(radio => expect(radio).not.toBeChecked());
    }
    it.each(['organization_id', 'id'] as const)('drops the choice on %s changes, including A-B-A', async field => {
        const ui = render(<ReadingReview projectId="p1" />); await tick(); chooseLarge();
        const original = mocks.user;
        mocks.user = { ...mocks.user, [field]: 'new-identity' };
        ui.rerender(<ReadingReview projectId="p1" />); expectUnset(); await tick();
        mocks.user = original;
        ui.rerender(<ReadingReview projectId="p1" />); expectUnset(); await tick();
    });
    it('drops the choice on project, floor and input-only changes', async () => {
        const ui = render(<ReadingReview projectId="p1" />); await tick(); chooseLarge();
        state('p2'); ui.rerender(<ReadingReview projectId="p2" />); expectUnset(); await tick(); chooseLarge();
        state('p2', 'f2'); ui.rerender(<ReadingReview projectId="p2" />); expectUnset(); await tick(); chooseLarge();
        state('p2', 'f2', [{ ...member, properties: { source_drawing_id: 'new' } }]);
        ui.rerender(<ReadingReview projectId="p2" />); expectUnset(); await tick();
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
