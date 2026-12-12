import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, it, expect, vi } from 'vitest';
import { useJwwRegions } from './JwwRegionEditor';

const preview = vi.hoisted(() => vi.fn());
vi.mock('@/services/api', () => ({ drawingsApi: { jwwPreview: preview } }));
const view = {
    source_sha256: 'a'.repeat(64), image: 'AA==', jww_regions: [], suggested_region: null,
    bbox: { min_x: -50, max_x: 50, min_y: 0, max_y: 50 }, margin_pixels: 10,
    scale_pixels_per_unit: 2, image_width: 220, image_height: 120,
};

function TestEditor({ file }: { file: File | string }) {
    const roi = useJwwRegions('p', file);
    return <>{roi.editor}<output data-testid="choice">{JSON.stringify(roi.selection)}</output></>;
}
afterEach(() => { vi.restoreAllMocks(); preview.mockReset(); });

it('上下反転・余白・縮小表示を補正し、クリック2点と逆方向のドラッグを併用できる', async () => {
    preview.mockResolvedValueOnce(view).mockImplementationOnce(async (_, __, choice) => ({ ...view, jww_regions: choice.regions }));
    render(<TestEditor file="drawing" />);
    fireEvent.click(screen.getByText('範囲を選ぶ'));
    const canvas = await screen.findByTestId('jww-canvas');
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(new DOMRect(20, 20, 110, 60));
    const point = (clientX: number, clientY: number) => ({ pointerId: 1, button: 0, clientX, clientY });
    fireEvent.pointerDown(canvas, point(20, 20));
    fireEvent.pointerUp(canvas, point(20, 20));
    expect(screen.getByText('選択範囲を確認')).toBeDisabled();
    fireEvent.pointerDown(canvas, point(55, 55));
    fireEvent.pointerUp(canvas, point(55, 55));
    fireEvent.pointerDown(canvas, point(125, 75));
    fireEvent.pointerUp(canvas, point(95, 45));
    fireEvent.click(screen.getByText('選択範囲を確認'));
    fireEvent.click(await screen.findByText('この範囲を使用'));
    expect(JSON.parse(screen.getByTestId('choice').textContent!)).toEqual({ source_sha256: view.source_sha256,
        regions: [{ x1: -50, y1: 20, x2: -20, y2: 50 }, { x1: 20, y1: 0, x2: 50, y2: 30 }] });
});

it('同名・同容量の別ファイルへ切り替えると応答待ちの選択が破棄される', async () => {
    preview.mockReturnValueOnce(new Promise(() => {}));
    const upload = () => new File(['a'], 'same.jww');
    const { rerender } = render(<TestEditor file={upload()} />);
    fireEvent.click(screen.getByText('範囲を選ぶ'));
    await waitFor(() => expect(preview).toHaveBeenCalledTimes(1));
    const signal = preview.mock.calls[0][3];
    rerender(<TestEditor file={upload()} />);
    expect(signal.aborted).toBe(true);
    expect(screen.getByText('範囲を選ぶ')).toBeEnabled();
    expect(screen.getByTestId('choice')).toBeEmptyDOMElement();
});

it('離れた線で原図が極端に広くても本体候補を拡大し、原図の座標で選び直せる', async () => {
    const main = { x1: -50, y1: 0, x2: 50, y2: 50 };
    preview.mockResolvedValueOnce({ ...view, suggested_region: main, bbox: { ...view.bbox, max_x: 1e8 } })
        .mockResolvedValueOnce({ ...view, jww_regions: [main] })
        .mockImplementationOnce(async (_, __, selection) => ({ ...view, jww_regions: selection.regions }));
    render(<TestEditor file="drawing" />);
    fireEvent.click(screen.getByText('範囲を選ぶ'));
    fireEvent.click(await screen.findByText('本体の候補を拡大して確認'));
    fireEvent.click(await screen.findByText('拡大図の中で選び直す'));
    const canvas = screen.getByTestId('jww-canvas');
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(new DOMRect(20, 20, 110, 60));
    fireEvent.pointerDown(canvas, { pointerId: 1, button: 0, clientX: 25, clientY: 25 });
    fireEvent.pointerUp(canvas, { pointerId: 1, button: 0, clientX: 55, clientY: 55 });
    fireEvent.click(screen.getByText('選択範囲を確認'));
    fireEvent.click(await screen.findByText('この範囲を使用'));
    expect(JSON.parse(screen.getByTestId('choice').textContent!).regions).toEqual([{ x1: -50, y1: 20, x2: -20, y2: 50 }]);
});

it('再表示、座標指定、誤った枠の取消、キャンセルができる', async () => {
    preview.mockRejectedValueOnce(new Error('busy')).mockResolvedValueOnce(view);
    render(<TestEditor file="drawing" />);
    fireEvent.click(screen.getByText('範囲を選ぶ'));
    fireEvent.click(await screen.findByText('再表示'));
    fireEvent.click(await screen.findByText(/座標で追加/));
    screen.getAllByRole('spinbutton').forEach((element, i) => fireEvent.change(element, { target: { value: [-1, 0, 2, 3][i] } }));
    fireEvent.click(screen.getByText('範囲を追加'));
    fireEvent.click(screen.getByText('範囲1を外す'));
    expect(screen.getByText('選択範囲を確認')).toBeDisabled();
    fireEvent.click(screen.getByText('キャンセル'));
    expect(screen.getByTestId('choice')).toBeEmptyDOMElement();
});
