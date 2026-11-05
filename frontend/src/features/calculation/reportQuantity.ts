import { CalculationDetail } from '@/types';

/** 帳票の行の数量表示。API は未計算の行にも 0 を返すので、0 と読ませない。 */
export function reportQuantityLabel(
    item: Pick<CalculationDetail, 'calculation_status'>,
    value: number,
    digits: number,
): string {
    return item.calculation_status === 'excluded' ? '未計算' : value.toFixed(digits);
}
