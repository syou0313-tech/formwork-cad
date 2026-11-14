/**
 * 見張りの量の書き方（2026-11-14 壁打ち: 「約 0〜0㎡」を出さない）。サーバーの watches/core.py と同じ決まり。
 */
import { describe, expect, it } from 'vitest';
import { amountNumber, amountRange, amountText, flaggedText, unresolvedText } from './amounts';

describe('見張りの量の書き方', () => {
    it('0 は 0、10 未満は小数 1 桁、10 以上は整数（3 桁区切り）', () => {
        expect(amountNumber(0)).toBe('0');
        expect(amountNumber(0.3)).toBe('0.3');
        expect(amountNumber(7.0)).toBe('7.0');
        expect(amountNumber(1.6)).toBe('1.6');
        expect(amountNumber(17.6)).toBe('18');
        expect(amountNumber(12.5)).toBe('13');   // サーバーと同じ四捨五入（.5 は上へ）
        expect(amountNumber(1346.2)).toBe('1,346');
    });

    it('範囲は上限が不明か 0 の時に作らない。下限と上限が同じなら 1 つの数', () => {
        expect(amountRange(0, 0)).toBeNull();
        expect(amountRange(null, null)).toBeNull();
        expect(amountRange(0, 0.3)).toBe('0〜0.3');
        expect(amountRange(1.6, 1.6)).toBe('1.6');
        expect(amountRange(2392, 3257)).toBe('2,392〜3,257');
    });

    it('疑いの見込みの欄: 文があれば文、不明は「量は不明」、0 は「量の分かる不足は無し」', () => {
        expect(amountText({ low_m2: 0, high_m2: 0, amount_note: 'どの天端を選んでも型枠の合計は変わりません' }))
            .toBe('どの天端を選んでも型枠の合計は変わりません');
        expect(amountText({ low_m2: null, high_m2: null })).toBe('量は不明');
        expect(amountText({ low_m2: 0, high_m2: 0 })).toBe('量の分かる不足は無し');
        expect(amountText({ low_m2: 0, high_m2: 0.4 })).toBe('見込み 約 0〜0.4㎡');
    });

    it('合計の行: 量の分かる不足が 0 なら文にする', () => {
        expect(flaggedText({ count: 3, unknown: 2, flagged_low_m2: 0, flagged_high_m2: 0 }))
            .toBe('ソフトが自分で見つけた疑い 3 件: 量の分かる不足はありません（量の分からない疑い 2 件）');
        expect(flaggedText({ count: 2, unknown: 0, flagged_low_m2: 2419, flagged_high_m2: 3847 }))
            .toBe('ソフトが自分で見つけた不足の見込み: 約 2,419〜3,847㎡（2 件）');
        expect(unresolvedText({ unresolved: 2, unresolved_low_m2: 0, unresolved_high_m2: 0, unresolved_unknown: 2 }))
            .toBe('片付いていない分: 2 件（量の分かる不足は無し・量の分からない疑い 2 件）');
        expect(unresolvedText({ unresolved: 1, unresolved_low_m2: 2392, unresolved_high_m2: 3257 }))
            .toBe('片付いていない分: 1 件・約 2,392〜3,257㎡');
        // 範囲がある時も、量の分からない疑いの件数を落とさない（帳票の未確定の文と同じ）
        expect(unresolvedText({ unresolved: 3, unresolved_low_m2: 3, unresolved_high_m2: 8, unresolved_unknown: 2 }))
            .toBe('片付いていない分: 3 件・約 3.0〜8.0㎡・量の分からない疑い 2 件');
        expect(unresolvedText({ unresolved: 0, unresolved_low_m2: 0, unresolved_high_m2: 0 })).toBe('片付いていない分: 0 件');
    });
});
