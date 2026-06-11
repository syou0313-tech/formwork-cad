/**
 * 計算表示の共有定数
 *
 * HYBRID_B_TYPES: 標準モードで幾何計算(書込B: formwork_area_sfcgal)を採用する部材型。
 * バックエンドの backend/src/services/calculation_constants.py の HYBRID_B_TYPES と
 * 必ず一致させること（画面の行の数字＝合計・内訳書の数字、の整合性の根幹）。
 * これ以外の型（特殊型枠7種・STR/PIT/RWL/EVE 等の形状特異型）は積算式(書込A: formwork_area)を表示する。
 */
export const HYBRID_B_TYPES = new Set([
    'COL', 'GIR', 'BEM', 'WAL', 'SLB', 'SLA', 'FND', 'FGB', 'PAR', 'HRW', 'DOM',
]);

/** 特殊型枠7種（檀社長社内フォーマットの特殊型枠セクション） */
export const SPECIAL_FORMWORK_TYPES = new Set([
    'MIZ', 'KMB', 'JTK', 'YDS', 'LAS', 'UCH', 'SUC',
]);
