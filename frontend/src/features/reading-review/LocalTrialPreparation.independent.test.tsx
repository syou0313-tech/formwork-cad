import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { ReadingReviewData } from '@/services/api';
import type { ReadingImageState } from './ReadingDrawing';
import { LocalTrialPreparation } from './LocalTrialPreparation';

const source = ({ id = 'd1', page = 2, hash = 'a'.repeat(64) } = {}): ReadingReviewData => ({
    drawing: { id, page, image_url: `/api/projects/p1/drawings/${id}/pages/${page}/image?source_sha256=${hash}` },
    flags: {}, overlay: null, quantity_basis: 'design', page_member_ids: [], missing_symbols: [],
});
const props = { projectId: 'p1', scopeKey: 'org1:actor1:project1:floor1:input1', imageState: 'loaded' as const };
const radio = (label: string) => screen.getByRole('radio', { name: new RegExp(`^${label} `) });
const summary = () => screen.getByLabelText('選択内容の確認');
function expectNoChoice() {
    expect(screen.getAllByRole('radio')).toHaveLength(3);
    for (const option of screen.getAllByRole('radio')) expect(option).not.toBeChecked();
    expect(summary()).toHaveTextContent('選択：未選択');
}
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('independent local trial selection safety', () => {
    it('changes small to large to small without turning choice into approval or actual ROI', () => {
        render(<LocalTrialPreparation {...props} data={source()} />);
        expectNoChoice();
        for (const [label, count] of [['小', 3], ['大', 12], ['中', 6], ['小', 3]] as const) {
            fireEvent.click(radio(label));
            expect(radio(label)).toBeChecked();
            expect(screen.getAllByRole('radio').filter(input => (input as HTMLInputElement).checked)).toHaveLength(1);
            expect(summary()).toHaveTextContent(`最大呼び出し：${count}回`);
            expect(summary()).toHaveTextContent('実際の対象：未指定');
            expect(summary()).toHaveTextContent('費用：未確定');
            expect(summary()).toHaveTextContent('送信：不可');
            expect(summary()).toHaveTextContent('精度の保証ではありません');
            expect(summary()).toHaveTextContent('大も全図面の完了ではありません');
            expect(summary()).toHaveTextContent('外部送信や課金の承認にはなりません');
        }
    });

    it.each<ReadingImageState>(['loading', 'failed', 'unavailable'])('discards selection through %s and a return to the identical image', state => {
        const data = source();
        const ui = render(<LocalTrialPreparation {...props} data={data} />);
        fireEvent.click(radio('大'));
        ui.rerender(<LocalTrialPreparation {...props} data={data} imageState={state} />);
        expectNoChoice();
        expect(screen.queryByLabelText('現在の図面参照')).toBeNull();
        fireEvent.click(radio('中'));
        ui.rerender(<LocalTrialPreparation {...props} data={data} />);
        expectNoChoice();
        expect(screen.getByLabelText('現在の図面参照')).toHaveTextContent('a'.repeat(64));
    });

    it.each([
        ['drawing', source({ id: 'd2' })],
        ['page', source({ page: 3 })],
        ['hash', source({ hash: 'b'.repeat(64) })],
        ['missing response', null],
    ])('discards selection through changed %s and does not resurrect it on A-B-A', (_, changed) => {
        const original = source();
        const ui = render(<LocalTrialPreparation {...props} data={original} />);
        fireEvent.click(radio('中'));
        ui.rerender(<LocalTrialPreparation {...props} data={changed} />);
        expectNoChoice();
        fireEvent.click(radio('大'));
        ui.rerender(<LocalTrialPreparation {...props} data={original} />);
        expectNoChoice();
    });

    it('discards selection on scope A-B-A even when source metadata is byte-identical', () => {
        const data = source();
        const ui = render(<LocalTrialPreparation {...props} data={data} />);
        fireEvent.click(radio('大'));
        ui.rerender(<LocalTrialPreparation {...props} data={data} scopeKey="org2:actor2:project1:floor1:input1" />);
        expectNoChoice();
        fireEvent.click(radio('小'));
        ui.rerender(<LocalTrialPreparation {...props} data={data} />);
        expectNoChoice();
    });

    it('keeps an unversioned source and any chosen size unapproved and untargeted', () => {
        const data = source();
        data.drawing!.image_url = '/api/projects/p1/drawings/d1/pages/2/image';
        render(<LocalTrialPreparation {...props} data={data} />);
        fireEvent.click(radio('大'));
        expect(screen.queryByLabelText('現在の図面参照')).toBeNull();
        expect(screen.getByRole('status', { hidden: true })).toHaveTextContent('準備根拠に使いません');
        expect(summary()).toHaveTextContent('実際の対象：未指定');
        expect(summary()).toHaveTextContent('送信：不可');
    });

    it('does not send, persist, adopt or request a contract during repeated selections and remount', () => {
        const fetch = vi.fn(() => { throw new Error('unexpected network'); });
        vi.stubGlobal('fetch', fetch);
        const xhr = vi.spyOn(XMLHttpRequest.prototype, 'send').mockImplementation(() => { throw new Error('unexpected XHR'); });
        const storage = vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new Error('unexpected persistence'); });
        const data = source();
        const ui = render(<LocalTrialPreparation {...props} data={data} />);
        for (let i = 0; i < 3; i += 1) for (const label of ['大', '中', '小']) fireEvent.click(radio(label));
        const panel = screen.getByLabelText('AI局所試験の準備情報');
        expect(within(panel).queryAllByRole('button')).toHaveLength(0);
        expect(panel.querySelectorAll('form, a')).toHaveLength(0);
        expect(fetch).not.toHaveBeenCalled();
        expect(xhr).not.toHaveBeenCalled();
        expect(storage).not.toHaveBeenCalled();
        ui.unmount();
        render(<LocalTrialPreparation {...props} data={data} />);
        expectNoChoice();
        expect(fetch).not.toHaveBeenCalled();
        expect(xhr).not.toHaveBeenCalled();
        expect(storage).not.toHaveBeenCalled();
    });
});
