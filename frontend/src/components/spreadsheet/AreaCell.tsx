'use client';

import React from 'react';
import { TERMS } from '@/constants/terms';
import { useProjectStore, type Member } from '@/store/useProjectStore';

/**
 * 型枠面積の列の表示（2026-11-06）
 *
 * 面積の数字は積算の実行でだけ更新される。寸法を変えてから積算するまでの間、
 * 表は保存値を出す。計算の途中失敗では更新済みの値も含み得る。未計算を 0 や「-」にしない。
 * 列定義は固定なので、案件の状態はセルと見出しがそれぞれ購読する。
 * ここは表示の整形だけで、値そのもの・合計・帳票は変えない。
 */

export const STALE_AREA_TITLE = TERMS.staleDescription;

export type AreaTone = 'normal' | 'stale' | 'uncalculated';

export interface AreaDisplay {
    text: string;
    tone: AreaTone;
    title?: string;
}

export function areaCellDisplay(input: {
    value: unknown;
    projectStale: boolean;
    isLocked: boolean;
    needsReview: boolean;
    reviewReason: string | null | undefined;
}): AreaDisplay {
    const { value, projectStale, isLocked, needsReview, reviewReason } = input;
    if (typeof value !== 'number' || !Number.isFinite(value)) {
        return { text: '未計算', tone: 'uncalculated' };
    }
    // 人の確定値は状態に左右されない
    if (isLocked) return { text: value.toFixed(2), tone: 'normal' };
    // 計算をスキップすると 0 が保存される経路がある。要確認の 0 は計算結果ではない
    if (value === 0 && needsReview) {
        return reviewReason
            ? { text: '未計算', tone: 'uncalculated', title: reviewReason }
            : { text: '未計算', tone: 'uncalculated' };
    }
    if (projectStale) return { text: value.toFixed(2), tone: 'stale', title: STALE_AREA_TITLE };
    return { text: value.toFixed(2), tone: 'normal' };
}

const TONE_CLASS: Record<AreaTone, string> = {
    normal: 'font-semibold text-accent',
    stale: 'font-normal text-accent opacity-50',
    uncalculated: 'font-normal text-zinc-500 text-xs',
};

const useProjectStale = () => useProjectStore(s => !!s.currentProject?.calculation_stale_at);

export const AreaCell = ({ value, member }: { value: unknown; member: Pick<Member, 'is_locked' | 'needs_review' | 'review_reason'> }) => {
    const projectStale = useProjectStale();
    const display = areaCellDisplay({
        value,
        projectStale,
        isLocked: !!member.is_locked,
        needsReview: !!member.needs_review,
        reviewReason: member.review_reason,
    });
    return (
        <div
            className={`text-right pr-4 ${TONE_CLASS[display.tone]}`}
            title={display.title}
            data-area-tone={display.tone}
        >
            {display.text}
        </div>
    );
};

export const AreaHeader = () => {
    const projectStale = useProjectStale();
    return (
        <span className="flex items-center gap-1">
            <span>型枠面積 (m²)</span>
            {projectStale && (
                <span className="text-[10px] font-normal text-amber-400" title={STALE_AREA_TITLE}>要再計算</span>
            )}
        </span>
    );
};
