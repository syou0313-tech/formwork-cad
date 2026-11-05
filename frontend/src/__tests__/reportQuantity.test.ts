import { describe, expect, it } from 'vitest';
import { reportQuantityLabel } from '@/features/calculation/reportQuantity';

describe('reportQuantityLabel', () => {
    it('未計算の行は 0.00 ではなく未計算と出す', () => {
        expect(reportQuantityLabel({ calculation_status: 'excluded' }, 0, 2)).toBe('未計算');
    });
    it('計算済みの行は計算結果の 0 もそのまま出す', () => {
        expect(reportQuantityLabel({ calculation_status: 'calculated' }, 0, 2)).toBe('0.00');
        expect(reportQuantityLabel({ calculation_status: 'calculated' }, 9.18, 2)).toBe('9.18');
    });
    it('状態の無い古い応答は従来どおり数値を出す', () => {
        expect(reportQuantityLabel({}, 1.5, 2)).toBe('1.50');
    });
});
