import { useState } from 'react';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LocalTrialPreviewRequest, ReadingReviewData, TrialRegion } from '@/services/api';
import { LocalTrialPreparation } from './LocalTrialPreparation';
import { TrialRegionSelector } from './TrialRegionSelector';

const previewTrial = vi.hoisted(() => vi.fn());
vi.mock('@/services/api', () => ({ readingReviewApi: { previewTrial } }));
const data: ReadingReviewData = {
    drawing: { id: 'd1', page: 1, image_url: `/api/projects/p1/drawings/d1/pages/1/image?source_sha256=${'a'.repeat(64)}` },
    flags: {}, overlay: null, quantity_basis: 'design', page_member_ids: [], missing_symbols: [],
};
const props = { projectId: 'p1', floorId: 'f1', scopeKey: 'org1:user1:input1', data, imageState: 'loaded' as const };
function response(request: LocalTrialPreviewRequest) {
    return { ...request, profile: 'local_trial_preview_only', project_id: 'p1', floor_id: 'f1',
        planned_call_count: request.regions.length * 3, preview_digest: 'b'.repeat(64),
        cost_status: 'unconfirmed', live_attempts_authorized: 0, approval_status: 'missing',
        snapshot_retained: false, render_geometry_verified: false };
}
function enterRegion(values = ['10', '10', '30', '30']) {
    for (const [index, label] of ['左', '上', '右', '下'].entries()) {
        fireEvent.change(screen.getByLabelText(`範囲の${label}（%）`), { target: { value: values[index] } });
    }
    fireEvent.click(screen.getByRole('button', { name: '範囲を追加' }));
}
function choose(label = '小') {
    fireEvent.click(screen.getByRole('radio', { name: new RegExp(`^${label} `) }));
    fireEvent.load(screen.getByAltText('試験対象の原図'));
}
function check() { fireEvent.click(screen.getByRole('button', { name: '対象と原図の版を検査' })); }
function noAcceptedPreview() { expect(screen.queryByText(/検査時点の原図と対象候補は一致しました/)).toBeNull(); }
beforeEach(() => { previewTrial.mockReset(); });
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('independent target preview boundaries', () => {
    it.each([['小', 1], ['中', 2], ['大', 4]] as const)('enforces the %s capacity without making a request', (label, count) => {
        render(<LocalTrialPreparation {...props} />);
        choose(label);
        for (let index = 0; index < count; index += 1) enterRegion([String(index * 10), '10', String(index * 10 + 5), '20']);
        expect(screen.getAllByRole('button', { name: /範囲\d+を外す/ })).toHaveLength(count);
        expect(screen.getByRole('button', { name: '範囲を追加' })).toBeDisabled();
        expect(previewTrial).not.toHaveBeenCalled();
    });
    it.each([
        ['outside page', ['-1', '0', '10', '10']],
        ['zero width', ['10', '10', '10', '20']],
        ['backwards', ['30', '10', '10', '20']],
        ['empty coordinate', ['', '0', '10', '10']],
    ])('rejects %s before any request', (_, values) => {
        render(<LocalTrialPreparation {...props} />); choose(); enterRegion(values);
        expect(screen.queryByRole('button', { name: '範囲1を外す' })).toBeNull();
        expect(screen.getByRole('button', { name: '対象と原図の版を検査' })).toBeDisabled();
        expect(previewTrial).not.toHaveBeenCalled();
    });
    it('rejects a duplicate while allowing distinct regions', () => {
        render(<LocalTrialPreparation {...props} />); choose('中'); enterRegion(); enterRegion();
        expect(screen.getAllByRole('button', { name: /範囲\d+を外す/ })).toHaveLength(1);
        expect(screen.getByRole('alert')).toHaveTextContent('重複');
    });
    it('discards a pending response through size A-B-A even after the same coordinates are reselected', async () => {
        let resolve!: (value: unknown) => void;
        previewTrial.mockImplementation(() => new Promise(done => { resolve = done; }));
        render(<LocalTrialPreparation {...props} />); choose(); enterRegion(); check();
        const old = previewTrial.mock.calls[0][1];
        choose('大'); choose('小'); enterRegion();
        await act(async () => resolve(response(old)));
        noAcceptedPreview();
        expect(screen.getByRole('button', { name: '対象と原図の版を検査' })).toBeEnabled();
    });
    it('discards an earlier identity response even after returning to the identical identity', async () => {
        let resolve!: (value: unknown) => void;
        previewTrial.mockImplementation(() => new Promise(done => { resolve = done; }));
        const ui = render(<LocalTrialPreparation {...props} />); choose(); enterRegion(); check();
        const old = previewTrial.mock.calls[0][1];
        ui.rerender(<LocalTrialPreparation {...props} scopeKey="org2:user2:input1" />);
        ui.rerender(<LocalTrialPreparation {...props} />); choose(); enterRegion();
        await act(async () => resolve(response(old)));
        noAcceptedPreview();
    });
    it('invalidates a successful check on image failure and cannot reuse that check after load', async () => {
        previewTrial.mockImplementation((_floor, request) => Promise.resolve(response(request)));
        render(<LocalTrialPreparation {...props} />); choose(); enterRegion(); check();
        await screen.findByText(/検査時点の原図と対象候補は一致しました/);
        fireEvent.error(screen.getByAltText('試験対象の原図'));
        noAcceptedPreview();
        expect(screen.queryByRole('button', { name: '範囲1を外す' })).toBeNull();
        fireEvent.load(screen.getByAltText('試験対象の原図'));
        expect(screen.getByRole('button', { name: '対象と原図の版を検査' })).toBeDisabled();
        expect(previewTrial).toHaveBeenCalledTimes(1);
    });
    it('removes a prior successful result when a new check is denied', async () => {
        previewTrial.mockImplementationOnce((_floor, request) => Promise.resolve(response(request)))
            .mockRejectedValueOnce({ response: { status: 403 } });
        render(<LocalTrialPreparation {...props} />); choose(); enterRegion(); check();
        await screen.findByText(/検査時点の原図と対象候補は一致しました/);
        check();
        await screen.findByRole('alert'); noAcceptedPreview();
    });
    it.each([
        ['live execution claim', { live_attempts_authorized: 3 }],
        ['approval claim', { approval_status: 'approved' }],
        ['old selection', { selection_id: 'old-selection' }],
        ['different project', { project_id: 'other-project' }],
        ['different source', { source_sha256: 'c'.repeat(64) }],
        ['different geometry', { regions: [[0, 0, 1, 1]] }],
        ['wrong call count', { planned_call_count: 12 }],
        ['retained snapshot claim', { snapshot_retained: true }],
    ])('refuses a server envelope with %s', async (_, patch) => {
        previewTrial.mockImplementation((_floor, request) => Promise.resolve({ ...response(request), ...patch }));
        render(<LocalTrialPreparation {...props} />); choose(); enterRegion(); check();
        await screen.findByRole('alert'); noAcceptedPreview();
        expect(screen.getByLabelText('選択内容の確認')).toHaveTextContent('送信：不可');
    });
});

describe('independent pointer cancellation', () => {
    it('does not turn a cancelled drag into a selected region on a later pointerup', () => {
        function Host() {
            const [regions, setRegions] = useState<TrialRegion[]>([]);
            return <TrialRegionSelector imageUrl="/synthetic.png" regions={regions} maxRegions={1}
                onChange={setRegions} onUnavailable={() => setRegions([])} />;
        }
        render(<Host />);
        fireEvent.load(screen.getByAltText('試験対象の原図'));
        const frame = screen.getByLabelText('試験範囲を指定する原図');
        vi.spyOn(frame, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, width: 100, height: 100 } as DOMRect);
        Object.assign(frame, { setPointerCapture: vi.fn(), hasPointerCapture: () => false });
        const pointer = (type: string, x: number, y: number) => {
            const event = new MouseEvent(type, { bubbles: true, clientX: x, clientY: y, button: 0 });
            Object.defineProperty(event, 'pointerId', { value: 1 });
            fireEvent(frame, event);
        };
        pointer('pointerdown', 10, 10); pointer('pointermove', 40, 40);
        expect(screen.getByLabelText('指定した試験範囲').querySelectorAll('rect')).toHaveLength(1);
        pointer('pointercancel', 40, 40); pointer('pointerup', 60, 60);
        expect(screen.queryByRole('button', { name: '範囲1を外す' })).toBeNull();
        expect(screen.getByLabelText('指定した試験範囲').querySelectorAll('rect')).toHaveLength(0);
    });
});
