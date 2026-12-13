import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TakeoffReview } from './TakeoffReview';

const get = vi.hoisted(() => vi.fn());
vi.mock('@/services/api', () => ({ api: { get } }));

const numbers = {
    member_count: 1, counted: 1, excluded: 0, outside: 0, provisional: 0, unconfirmed: 0, overlapping: 0, area: 0, volume: 0,
};
const data = {
    stale: true, zone_issues: false,
    totals: { ...numbers, member_count: 3, counted: 2, area: 5.42, volume: 1.12, overlapping: 2, excluded: 1, provisional: 1 },
    sources: [
        { ...numbers, floor_id: 'f1', floor_name: '1階', filename: '柱伏図.pdf', page: 2, source_id: 'abcdef', region_count: 0 },
        { ...numbers, member_count: 2, excluded: 1, area: 5.42, volume: 1.12, provisional: 1,
            floor_id: 'f2', floor_name: '2階', filename: '詳細.jww', page: 1, source_id: 'other', region_count: 2, overlapping: 2 },
        { ...numbers, area: null, volume: null, outside: 1, counted: 0, floor_id: 'f2', floor_name: '2階', source_id: null },
    ],
    coverage_issues: [], page_count: 3, unresolved_page_count: 2,
    empty_pages: [{ drawing_id: 'd3', filename: '未取込.pdf', page: 3, status: 'failed' }],
};
const button = (name: string | RegExp) => screen.getByRole('button', { name });
const open = () => fireEvent.click(button('全階の拾い確認'));
const props = { projectId: 'project', disabled: false, onSelect: vi.fn() };
beforeEach(() => {
    vi.clearAllMocks();
    get.mockResolvedValue({ data });
    HTMLDialogElement.prototype.showModal = function () { this.open = true; };
    HTMLDialogElement.prototype.close = function () { this.open = false; };
});
afterEach(cleanup);

describe('全階の拾い確認', () => {
    it('重複候補の部材数と取込元の行数を分け、指定の階と取込元を比較で開く', async () => {
        const onCompare = vi.fn();
        render(<TakeoffReview {...props} onCompare={onCompare} />);
        open();
        await screen.findByRole('table');
        expect(screen.getByText('重複候補 2 部材')).toBeInTheDocument();
        fireEvent.click(button(/重複の疑い 1行/));
        fireEvent.click(button(/2階 詳細.*比較を開く/));
        expect(onCompare).toHaveBeenCalledWith('f2', 'other');
        expect(props.onSelect).not.toHaveBeenCalled();
    });

    it('開いた時だけ読み込み、保存済みのゼロと工区外を区別して、重複候補の階・原図へ移る', async () => {
        render(<TakeoffReview {...props} />);
        expect(get).not.toHaveBeenCalled();
        open();
        const table = await screen.findByRole('table');
        expect(get).toHaveBeenCalledWith('/api/projects/project/takeoff-review', expect.objectContaining({ signal: expect.anything() }));
        expect(within(table).getByText('0.00')).toBeInTheDocument();
        expect(within(table).getAllByText('—')).toHaveLength(2);
        expect(screen.getByRole('alert')).toHaveTextContent('要再計算');
        fireEvent.click(button(/重複の疑い/));
        expect(screen.getAllByRole('row')).toHaveLength(2);
        expect(screen.getByText('型枠 5.42 ㎡')).toBeInTheDocument();
        expect(screen.getByText(/重複候補 2 ・ 未算入 1 ・ 仮 1/)).toBeInTheDocument();
        fireEvent.click(button(/2階 詳細/));
        expect(props.onSelect).toHaveBeenCalledWith('f2', 'other');
        expect(screen.queryByRole('dialog')).toBeNull();
    });

    it('1件もない頁を確認し、検索後も案件小計を変えない', async () => {
        render(<TakeoffReview {...props} />);
        open();
        await screen.findByRole('table');
        fireEvent.click(button(/部材のない頁/));
        expect(screen.getByRole('link')).toHaveAttribute('href', '/api/projects/project/drawings/d3/pages/3/image');
        expect(screen.getByText('確認不能')).toBeInTheDocument();
        fireEvent.change(screen.getByRole('searchbox'), { target: { value: '２階' } });
        expect(screen.queryByRole('link')).toBeNull();
        fireEvent.click(button(/数量の要確認/));
        expect(screen.getAllByRole('row')).toHaveLength(2);
        expect(screen.getByText('コンクリート 1.120 m³')).toBeInTheDocument();
    });

    it('失敗を空の結果にせず再試行する', async () => {
        get.mockRejectedValueOnce(new Error('failed'));
        render(<TakeoffReview {...props} />);
        open();
        fireEvent.click(await screen.findByText('再試行'));
        expect(await screen.findByRole('table')).toBeInTheDocument();
        expect(get).toHaveBeenCalledTimes(2);
    });

    it('別案件に切替後、前案件の応答が届いても表示しない', async () => {
        let resolve!: (value: unknown) => void;
        get.mockReturnValueOnce(new Promise(r => { resolve = r; }));
        get.mockResolvedValueOnce({ data: { ...data, sources: [] } });
        const { rerender } = render(<TakeoffReview {...props} />);
        open();
        rerender(<TakeoffReview {...props} projectId="another" />);
        expect(await screen.findByText(/該当する取込元/)).toBeInTheDocument();
        await act(async () => resolve({ data }));
        expect(screen.queryByText(/柱伏図/)).toBeNull();
        expect(get.mock.calls[0][1].signal.aborted).toBe(true);
    });
});
