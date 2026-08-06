/**
 * S8 貼り付けパーサのテスト（2026-08-06）
 *
 * 固定する仕様:
 * - 通り芯: 「ラベル 座標」2列。mm 指定で m へ変換。全角数字・桁区切りカンマ対応
 * - 符号表: 「符号 種別 [幅mm] [せいmm] [高さmm]」。種別は日本語名/コード両対応
 * - 解釈できない行は黙って捨てず行番号つきで errors に入る
 */
import { describe, expect, it } from 'vitest';
import { parseGridPaste, parseSchedulePaste } from '@/utils/bulkPaste';

describe('parseGridPaste', () => {
    it('タブ区切り（Excel標準）の mm 座標を m へ変換する', () => {
        const r = parseGridPaste('X1\t0\nX2\t3,400\nX3\t8,000', 'mm');
        expect(r.errors).toEqual([]);
        expect(r.rows).toEqual([
            { label: 'X1', coordinate: 0 },
            { label: 'X2', coordinate: 3.4 },
            { label: 'X3', coordinate: 8.0 },
        ]);
    });

    it('空白区切り・m 単位・全角数字も読める', () => {
        const r = parseGridPaste('Y1 ０\nY2 ９．８', 'm');
        expect(r.errors).toEqual([]);
        expect(r.rows[1]).toEqual({ label: 'Y2', coordinate: 9.8 });
    });

    it('空行は無視し、行番号は元テキスト基準で報告する', () => {
        const r = parseGridPaste('X1\t0\n\nX2\tabc', 'mm');
        expect(r.rows).toHaveLength(1);
        expect(r.errors).toHaveLength(1);
        expect(r.errors[0]).toContain('3行目');
        expect(r.errors[0]).toContain('abc');
    });

    it('列数の過不足は理由つきで弾く', () => {
        const r = parseGridPaste('X1\nX2\t1\t2\t3', 'mm');
        expect(r.rows).toEqual([]);
        expect(r.errors).toHaveLength(2);
        expect(r.errors[0]).toContain('1行目');
        expect(r.errors[1]).toContain('2行目');
    });
});

describe('parseSchedulePaste', () => {
    it('符号+種別（日本語）+寸法mm を読める', () => {
        const r = parseSchedulePaste('C1\t柱\t900\t1,000\nb8\t小梁\t450\t900');
        expect(r.errors).toEqual([]);
        expect(r.rows).toEqual([
            { symbol: 'C1', member_type: 'COL', width_mm: 900, depth_mm: 1000, height_mm: undefined },
            { symbol: 'b8', member_type: 'BEM', width_mm: 450, depth_mm: 900, height_mm: undefined },
        ]);
    });

    it('コード種別（小文字も）と寸法省略を受ける', () => {
        const r = parseSchedulePaste('W15\twal\nS1\tスラブ\t\t\t180');
        expect(r.errors).toEqual([]);
        expect(r.rows[0]).toEqual({
            symbol: 'W15', member_type: 'WAL',
            width_mm: undefined, depth_mm: undefined, height_mm: undefined,
        });
        expect(r.rows[1].member_type).toBe('SLB');
        expect(r.rows[1].height_mm).toBe(180);
    });

    it('解釈できない種別は行番号つきで弾く', () => {
        const r = parseSchedulePaste('C1\t謎種別\t900');
        expect(r.rows).toEqual([]);
        expect(r.errors[0]).toContain('1行目');
        expect(r.errors[0]).toContain('謎種別');
    });
});
