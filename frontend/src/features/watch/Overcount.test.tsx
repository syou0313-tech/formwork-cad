/**
 * 数えすぎの恐れの側（2026-11-14・壁打ちの決め 2）。不足の見込みと別の欄に、答えるまで多く数えている恐れのある量を出す。
 * 項目が無い時・量が 0 の時は何も出さない。要再計算の時は「最後の計算の値」を添える。
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { WatchOvercount } from '@/services/api';
import { OvercountSummary, overcountText } from './WatchDialog';

const base: WatchOvercount = {
    items: [{
        kind: 'base_slab_candidates', title: '底盤の可能性がある床板（底面の扱いが未回答）', count: 29,
        over_low_m2: 0, over_high_m2: 1345.5, unknown_count: 1, over_note: '床板の底', concrete_under_m3: null,
        detail: '底盤の可能性がある床板 29 枚の底面 約1,346㎡ を型枠に数えています（ほか 1 枚は量が分かりません）。'
            + '底盤なら底面は型枠ではありません（基準 第4編第2章第2節 2(1)4)②）',
    }, {
        kind: 'floor_fill', key: 'floor_fill:relation:0.000', title: '基礎梁と床板の間', count: 1,
        over_low_m2: 85.8, over_high_m2: 652.3, unknown_count: 0, over_note: '基礎梁の上の床板の底', concrete_under_m3: 190.5,
        detail: '基礎梁の上の床板の底 約86〜652㎡ を、答えるまで型枠に数えています（同じ答えでコンクリートが 約190m³ 足りない恐れ）',
    }],
    stale: false,
    stale_note: null,
    totals: { count: 2, over_low_m2: 85.8, over_high_m2: 1997.8, unknown: 1, concrete_under_m3: 190.5 },
};

describe('数えすぎの恐れの側', () => {
    it('合計と項目ごとの文を、不足の見込みと別の欄に出す', () => {
        render(<OvercountSummary overcount={base} />);
        const box = screen.getByTestId('watch-overcount');
        expect(box.textContent).toContain('数えすぎの恐れの側（未回答）: 約 86〜1,998㎡・量の分からない底盤の候補 1 枚');
        expect(box.textContent).toContain('コンクリート 約 191m³ 足りない恐れ');
        expect(box.textContent).toContain('不足の見込みとは足し引きしません');
        expect(box.textContent).toContain('底盤の可能性がある床板 29 枚の底面 約1,346㎡');
        expect(box.textContent).not.toContain('最後の計算の値');
    });

    it('量の分かる項目が無い時は、区切りから始めずに量の分からない枚数だけを出す', () => {
        const unknownOnly: WatchOvercount = {
            ...base,
            items: [{ ...base.items[0], over_low_m2: null, over_high_m2: null, unknown_count: 2 }],
            totals: { count: 1, over_low_m2: 0, over_high_m2: 0, unknown: 2, concrete_under_m3: 0 },
        };
        render(<OvercountSummary overcount={unknownOnly} />);
        const text = screen.getByTestId('watch-overcount').textContent ?? '';
        expect(text).toContain('数えすぎの恐れの側（未回答）: 量の分からない底盤の候補 2 枚（不足の見込みとは足し引きしません）');
        expect(text).not.toContain(':・');
        expect(text).not.toContain('約 0〜0㎡');
    });

    it('項目が無い時・古いサーバーの応答（欄が無い）では何も出さない', () => {
        const { container, rerender } = render(<OvercountSummary overcount={{ ...base, items: [] }} />);
        expect(container.innerHTML).toBe('');
        rerender(<OvercountSummary overcount={undefined} />);
        expect(container.innerHTML).toBe('');
    });

    it('要再計算の時は最後の計算の値であることを添える', () => {
        render(<OvercountSummary overcount={{ ...base, stale: true, stale_note: '最後の計算の値（その後に部材や設定が変わったので、再計算すると変わり得る）' }} />);
        expect(screen.getByTestId('watch-overcount').textContent).toContain('最後の計算の値');
    });

    it('疑いのカードの 1 行: 量が無い・0 の時は出さない', () => {
        expect(overcountText({ over_low_m2: 85.8, over_high_m2: 652.3, over_note: '基礎梁の上の床板の底', concrete_under_m3: 190.5 }))
            .toBe('答えるまで多く数えている恐れ 約 86〜652㎡（基礎梁の上の床板の底）・同じ答えでコンクリート 約 191m³ 足りない恐れ');
        expect(overcountText({ over_low_m2: null, over_high_m2: null })).toBeNull();
        expect(overcountText({})).toBeNull();
        expect(overcountText({ over_low_m2: 0, over_high_m2: 0 })).toBeNull();
    });
});
