import { describe, expect, it } from 'vitest';
import { drawingLevel, drawingLevelUrl } from './drawingImageLevel';

// サーバーの段の長い辺（backend/tests/test_drawing_view_resolution.py と同じ値）
const PAGES: [string, number[]][] = [['A4', [1800, 3077, 5261]], ['A3', [1800, 3507, 6833]]];

describe('図面の画像の段', () => {
    it.each(PAGES)('%s: 全体から細かい段まで、引き伸ばしは 1.2 倍まで・縮めは 0.52 倍まで', (_name, sides) => {
        for (let shown = 1800; shown <= sides[2] * 1.1; shown += 7) {
            const ratio = shown / sides[drawingLevel(shown, sides[0]) - 1];
            expect(ratio).toBeLessThanOrEqual(1.2);
            expect(ratio).toBeGreaterThanOrEqual(0.52);
        }
    });

    it('全体の表示は 1 段目、一番寄ったら 3 段目', () => {
        expect(drawingLevel(767, 1800)).toBe(1);
        expect(drawingLevel(2359, 1800)).toBe(2);
        expect(drawingLevel(9204, 1800)).toBe(3);
    });

    it('画面の画素の比を掛けて選ぶ', () => {
        expect(drawingLevel(1200, 1800, 1)).toBe(1);
        expect(drawingLevel(1200, 1800, 2)).toBe(2);
    });

    it.each([[1200], [0], [Number.NaN]])('元の図面が小さい・大きさが分からない時は 1 段目だけ %s', base => {
        expect(drawingLevel(9000, base)).toBe(1);
    });

    it('頁の URL に段を足す（原図の版の指定を消さない）', () => {
        expect(drawingLevelUrl('/a/image', 1)).toBe('/a/image');
        expect(drawingLevelUrl('/a/image', 3)).toBe('/a/image?level=3');
        expect(drawingLevelUrl('/a/image?source_sha256=x', 2)).toBe('/a/image?source_sha256=x&level=2');
    });
});
