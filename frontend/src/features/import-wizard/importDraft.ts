/**
 * 図面一括取込の「途中の直し」の控えと、読み取りの時間と AI の費用の目安（2026-11-24）。
 *
 * 頁の判定の結果はサーバに残る（Drawing.page_roles）。人が直した役割と階は画面の中だけにあったので、
 * 窓を閉じると消えていた。同じブラウザで続きを開いた時に戻せるよう、図面ごとに控える。
 */
import { type FloorRef, type Role } from './pagePlan';

export interface PageEdit {
    role: Role;
    floorId: string | null;
    scheduleFloorId: string | null;
}

const PREFIX = 'formwork.importWizard.';
const ROLES: readonly Role[] = ['FLOOR_PLAN', 'SCHEDULE', 'COLUMN_KEY', 'SECTION', 'DETAIL', 'SKIP'];

/** 控えを読む。壊れた控え・案件に無くなった階は使わない */
export function loadPageEdits(drawingId: string, floors: readonly FloorRef[]): Map<number, PageEdit> {
    const edits = new Map<number, PageEdit>();
    try {
        const saved = JSON.parse(localStorage.getItem(PREFIX + drawingId) ?? '{}') as Record<string, Partial<PageEdit>>;
        const known = (id: unknown) => typeof id === 'string' && floors.some(floor => floor.id === id) ? id : null;
        for (const [page, edit] of Object.entries(saved ?? {})) {
            if (!edit || !ROLES.includes(edit.role as Role)) continue;
            edits.set(Number(page), {
                role: edit.role as Role, floorId: known(edit.floorId), scheduleFloorId: known(edit.scheduleFloorId),
            });
        }
    } catch { /* 控えが無い・読めない時は、判定の結果から始める */ }
    return edits;
}

export function savePageEdits(
    drawingId: string, pages: readonly (PageEdit & { page: number; touched: boolean })[],
): void {
    const edited = pages.filter(page => page.touched);
    if (edited.length === 0) return;
    try {
        localStorage.setItem(PREFIX + drawingId, JSON.stringify(Object.fromEntries(edited.map(page => [
            page.page, { role: page.role, floorId: page.floorId, scheduleFloorId: page.scheduleFloorId },
        ]))));
    } catch { /* 控えられなくても取込は続けられる */ }
}

export function clearPageEdits(drawingId: string): void {
    try { localStorage.removeItem(PREFIX + drawingId); } catch { /* 無視 */ }
}

// 実測（2026-11-24・docs/verification/2026-11-24-reading-harness/README.md）: 伏図 1 頁の取込 5.5〜9 分、
// 伏図 6 頁＋柱の符号の図 1 頁＋断面リスト 7 頁で 82 分
const PLAN_MINUTES = [6, 10] as const;
const OTHER_MINUTES = [1, 3] as const;

// 断面図・詳細図の頁（図ごとに読む・2026-11-28）: 実際の頁では未測定。上は 1 頁の読みの時間の上限（420 秒）
const FIGURE_MINUTES = [1, 7] as const;

export function readingMinutes(planPages: number, schedulePages: number, columnKeyPages: number,
                               figurePages = 0): [number, number] {
    return [0, 1].map(i => (planPages + columnKeyPages) * PLAN_MINUTES[i] + schedulePages * OTHER_MINUTES[i]
        + figurePages * FIGURE_MINUTES[i]) as [number, number];
}

// 実測（同じ README）: 伏図 1 頁 2.2〜3.4 米ドル、断面リスト 1 頁 0.25 米ドル（記録の使用量 × 定価）
const PLAN_DOLLARS = [2, 4] as const;
const SCHEDULE_DOLLARS = [0.2, 0.5] as const;
// 断面図・詳細図の頁: 段 0 の測りで通り 9 か所 0.15 米ドル。上は 1 頁で送る切り出しの上限（24 か所）から
const FIGURE_DOLLARS = [0.1, 0.5] as const;

/** AI の費用の目安（米ドル・1 ドル単位に外側へ丸める） */
export function readingDollars(planPages: number, schedulePages: number, columnKeyPages: number,
                               figurePages = 0): [number, number] {
    const [low, high] = [0, 1].map(i => (planPages + columnKeyPages) * PLAN_DOLLARS[i] + schedulePages * SCHEDULE_DOLLARS[i]
        + figurePages * FIGURE_DOLLARS[i]);
    return [Math.floor(low), Math.ceil(high)];
}
