/**
 * 質問の一覧の表示の決まり（C4・2026-11-22）。DOM に触れない関数だけ（試験で固定する）。
 *
 * 段と並びはサーバー（services/question_list.py）が決める。ここは状態の名前・移る先の案内・段ごとの束ね方だけ。
 */
import type { QuestionRow, QuestionState, QuestionTarget } from '@/services/api';

export const STATE_LABELS: Record<QuestionState, string> = {
    open: '要確認',
    default: '既定のまま',
    done: '済',
    info: '数えていない',
};

/** この一覧から直接開ける画面（ストアが開閉を持つ物と、読取の確認の頁） */
export type DirectTarget =
    'work_zone' | 'calculation_settings' | 'watch' | 'wall_questions' | 'reading_review' | 'calculate';
export const DIRECT_TARGETS: ReadonlySet<QuestionTarget> = new Set<QuestionTarget>(
    ['work_zone', 'calculation_settings', 'watch', 'wall_questions', 'reading_review', 'calculate']);

export const OPEN_LABELS: Record<DirectTarget, string> = {
    work_zone: '拾う工区を選ぶ',
    calculation_settings: '積算の設定を開く',
    watch: '見落としの疑いを開く',
    wall_questions: '壁の質問を開く',
    reading_review: '読取の確認へ',
    calculate: '積算を実行する',
};

/** 直接開けない画面の場所（左の欄・ヘッダーのボタンの名前で案内する） */
export const WHERE_LABELS: Record<Exclude<QuestionTarget, DirectTarget>, string> = {
    readiness: 'ヘッダーの積算準備のチップから開けます',
    import_wizard: '左の欄の「図面ファイル取込」から開けます',
    approval: '左の欄の「承認して確定」から開けます',
    drawing_coverage: '左の欄の「承認して確定」の中の頁ごとの確かめで答えます',
    floor_settings: '左の欄で階を選び「階高」から入れます',
};

export function isDirect(target: QuestionTarget | null): target is DirectTarget {
    return target != null && DIRECT_TARGETS.has(target);
}

export function isOpen(row: QuestionRow): boolean {
    return row.state === 'open' || row.state === 'default';
}

/** 既定の絞り込みは「済」以外（数えていない行は、答えが要るかどうか分からないので隠さない） */
export type QuestionFilter = 'open' | 'all';
export const FILTER_LABELS: Record<QuestionFilter, string> = { open: '済の問いを隠す', all: 'すべて' };

export interface StageGroup {
    stage: number;
    title: string;
    open: number;
    rows: QuestionRow[];
}

/** 段ごとに束ねる（行の並びはサーバーのまま）。絞り込みで行が 0 の段も、段の見出しは残す（どこまで済んだかを見せる） */
export function groupByStage(
    stages: Array<{ stage: number; title: string; open: number }>, rows: QuestionRow[], filter: QuestionFilter,
): StageGroup[] {
    return stages.map(s => ({
        stage: s.stage, title: s.title, open: s.open,
        rows: rows.filter(r => r.stage === s.stage && (filter === 'all' || r.state !== 'done')),
    }));
}

/** 量の欄（見張りの不足の見込み）。量の分からない行は null（0 にしない） */
export function amountText(row: QuestionRow): string | null {
    if (row.high_m2 == null) return null;
    const fmt = (v: number) => v.toLocaleString('ja-JP', { maximumFractionDigits: 1 });
    if (row.low_m2 != null && row.low_m2 !== row.high_m2) return `約 ${fmt(row.low_m2)}〜${fmt(row.high_m2)}㎡`;
    return `約 ${fmt(row.high_m2)}㎡`;
}
