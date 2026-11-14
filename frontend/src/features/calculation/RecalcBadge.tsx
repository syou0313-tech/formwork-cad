/**
 * 「⚠ 要再計算」バッジ（2026-08-03 段階4-6）
 *
 * 何を出すのか:
 *   現在の入力（部材・開口・通り芯・案件設定）での計算が完了していないと
 *   サーバが判定している状態を、常時見える形で出す。
 *   途中失敗でも印は残るので、保存値がすべて古いとは限らない。
 *
 * なぜ要るのか:
 *   段階4-2 で帳票が出力時に再計算しなくなった。つまり古い保存値は
 *   そのまま元請へ出る数字になる。着手時の実測では「要再計算」を表す列自体が
 *   存在せず（is_dirty の参照は1箇所・常に false）、入力を変えても
 *   一覧は「✓ 計算済み」と表示し続けていた。
 *
 * どこに置くか:
 *   **数量が表示されている場所の隣**（型枠総面積の右・CalculationSummaryPanel）。
 *   ヘッダーに置くと 1440px で右側の操作ボタン群と重なって読めなくなることを
 *   視覚検証で実測した。古いのは合計値そのものなので、数字と離さない。
 *
 * 判定は持たない:
 *   古いかどうかは projects.calculation_stale_at（サーバの1列）だけで決まる。
 *   画面側で合計を比べて判断すると物差しが2本になり、どちらが正しいか
 *   誰にも分からなくなる。ここは表示だけを担当する。
 */
'use client';

import { TERMS } from '@/constants/terms';
import React from 'react';
import { useProjectStore } from '@/store/useProjectStore';

const BASE_CLASS =
    'shrink-0 whitespace-nowrap inline-flex items-center gap-1.5 px-2 py-1 rounded '
    + 'border border-amber-500/60 bg-amber-600/20 text-amber-300 text-xs font-bold';

export const RecalcBadge: React.FC<{ onRecalculate?: () => void }> = ({ onRecalculate }) => {
    const currentProject = useProjectStore(s => s.currentProject);
    const staleAt = currentProject?.calculation_stale_at;
    if (!currentProject || !staleAt) return null;

    const reason = currentProject.calculation_stale_reason ?? '計算の未完了';
    const since = new Date(staleAt).toLocaleString('ja-JP');
    const title = `${reason}（${since}）。${TERMS.staleDescription}`;

    const body = (
        <>
            <span>⚠ {TERMS.stale}</span>
            {/* 理由を必ず併記する。理由の無い警告は読み飛ばされ、
                結局そのまま出力される＝バッジがあっても沈黙と同じになる */}
            <span className="font-normal text-amber-200/80">{reason}</span>
        </>
    );

    // 再計算の起動手段を渡されていない場所では**押せない見た目**にする
    // （押しても何も起きないボタンは、警告そのものへの信頼を削る）
    if (!onRecalculate) {
        return (
            <span data-testid="recalc-badge" title={title} className={BASE_CLASS}>
                {body}
            </span>
        );
    }

    return (
        <button
            type="button"
            onClick={onRecalculate}
            data-testid="recalc-badge"
            title={`${title}押すと再計算を開始します`}
            className={`${BASE_CLASS} hover:bg-amber-600/30 transition-colors`}
        >
            {body}
        </button>
    );
};
