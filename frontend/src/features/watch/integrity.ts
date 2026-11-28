/**
 * 整合性検証のボタンの結果の文（2026-11-28・優先表 順 0 の ④・決定 15）。
 *
 * 旧版は API の {"validated": 件数} を isolated_count として読み、常に「全ての部材が正常です」と出していた。
 * 今は見張り「つながり」「大梁・基礎梁の架かり方」の結果を読む。流せなかった見張りがあれば「正常」と言わない。
 */
import type { IntegrityCheckResult } from '@/services/api';

export type IntegrityLevel = 'success' | 'warning' | 'error';

export interface IntegrityMessage {
    level: IntegrityLevel;
    message: string;
    /** 疑いがある・確かめられなかった時は、見張りの画面で中身を見る */
    showWatch: boolean;
}

export function integrityMessage(res: IntegrityCheckResult | null | undefined): IntegrityMessage {
    if (!res || !Array.isArray(res.items) || typeof res.open !== 'number') {
        return { level: 'error', message: '検証の結果を読めませんでした。もう一度押してください', showWatch: false };
    }
    const notChecked = res.not_checked ?? [];
    if (notChecked.length > 0) {
        const labels = notChecked.map(n => n.label || n.watch).join('・');
        return {
            level: 'error',
            message: `検証できなかった見張りがあります（${labels}）。正常かどうかは分かりません`,
            showWatch: true,
        };
    }
    if (res.open > 0) {
        const titles = res.items.filter(i => !i.resolved).slice(0, 2).map(i => i.title).join('／');
        const more = res.open > 2 ? ` ほか ${res.open - 2} 件` : '';
        return {
            level: 'warning',
            message: `梁・柱のつながりに疑いが ${res.open} 件あります: ${titles}${more}`,
            showWatch: true,
        };
    }
    const answered = res.total > 0 ? `（答えた疑い ${res.total} 件）` : '';
    return { level: 'success', message: `検証完了: 梁の支えと架かり方に、片付いていない疑いはありません${answered}`, showWatch: false };
}
