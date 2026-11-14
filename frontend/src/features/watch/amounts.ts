/**
 * 見張りの量の書き方（2026-11-14 壁打ち: 「約 0〜0㎡」を出さない）。サーバーの watches/core.py の
 * amount_number・amount_range・suspicion_amount と同じ決まり（帳票の別紙・別頁と画面で同じ数になる）。
 * - 0 は「0」、10 未満は小数 1 桁（0.3㎡ を 0 に、1.6㎡ を 2 に丸めない）、10 以上は整数（3 桁区切り・今までの書き方のまま）
 * - 下限と上限が同じ書き方なら 1 つの数（「約 1.6〜1.6㎡」と出さない）
 * - 範囲の上限が分からない（null）か 0 の時は、範囲を作らない（呼ぶ側が「量は不明」「量の分かる不足は無し」などの文にする）
 */

export function amountNumber(value: number): string {
    if (Math.abs(value) < 0.05) return '0';
    if (Math.abs(value) < 10) return value.toFixed(1);
    return Math.round(value).toLocaleString('ja-JP');
}

/** 「a〜b」（単位は呼ぶ側）。下限と上限が同じ書き方なら 1 つの数。上限が null か 0 なら null */
export function amountRange(low: number | null | undefined, high: number | null | undefined): string | null {
    if (high === null || high === undefined || Math.abs(high) < 0.05) return null;
    const lowText = amountNumber(low ?? 0), highText = amountNumber(high);
    return lowText === highText ? highText : `${lowText}〜${highText}`;
}

/** 疑いの見込みの欄（見出しの横）。文（amount_note）があれば文、上限が不明なら「量は不明」、0 なら「量の分かる不足は無し」 */
export function amountText(row: { low_m2: number | null; high_m2: number | null; amount_note?: string | null }): string {
    if (row.amount_note) return row.amount_note;
    if (row.high_m2 === null) return '量は不明';
    const range = amountRange(row.low_m2, row.high_m2);
    return range ? `見込み 約 ${range}㎡` : '量の分かる不足は無し';
}

/** 見張りの合計の 1 行目（ソフトが自分で見つけた不足）。量の分かる不足が 0 なら文にする */
export function flaggedText(totals: { count: number; unknown: number; flagged_low_m2: number; flagged_high_m2: number }): string {
    const range = amountRange(totals.flagged_low_m2, totals.flagged_high_m2);
    const unknown = totals.unknown ? `量の分からない疑い ${totals.unknown} 件` : '';
    if (!range) {
        return `ソフトが自分で見つけた疑い ${totals.count} 件: 量の分かる不足はありません${unknown ? `（${unknown}）` : ''}`;
    }
    return `ソフトが自分で見つけた不足の見込み: 約 ${range}㎡（${totals.count} 件${unknown ? `・${unknown}` : ''}）`;
}

/** 見張りの合計の 2 行目（片付いていない分）。量の分かる不足が 0 なら範囲を出さない */
export function unresolvedText(totals: {
    unresolved: number; unresolved_low_m2: number; unresolved_high_m2: number; unresolved_unknown?: number;
}): string {
    if (!totals.unresolved) return '片付いていない分: 0 件';
    const range = amountRange(totals.unresolved_low_m2, totals.unresolved_high_m2);
    // 量の分からない疑いの件数は、範囲がある時も出す（帳票の未確定の文・積算準備と同じ・2026-11-14 レビュー）
    const unknown = totals.unresolved_unknown ? `・量の分からない疑い ${totals.unresolved_unknown} 件` : '';
    if (range) return `片付いていない分: ${totals.unresolved} 件・約 ${range}㎡${unknown}`;
    return `片付いていない分: ${totals.unresolved} 件（量の分かる不足は無し${unknown}）`;
}
