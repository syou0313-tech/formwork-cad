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

/**
 * 開口（窓・ドア・床の抜き）を型枠数量へ反映する部材型。
 * バックエンドの calculation_constants.py の OPENING_AWARE_TYPES と必ず一致させること。
 * ここに無い型で開口編集を出すと「入力できたのに数量が動かない」画面になる
 * （2026-08-01 段階1-4。それまで SLB は数量側が対応済みなのに入力導線が無かった）。
 */
export const OPENING_AWARE_TYPES = new Set(['WAL', 'SLB']);

/**
 * 床板として底面型枠を数える部材型（スラブ・旧表記のスラブ）。
 * 地面に直接打つもの（土間など）は、部材ごとに「底面型枠：計上しない」を選べる
 * （bottom_face_policy='exclude'。基準 第4編第2章第2節 (1)4)② 底盤は傾斜部分だけ）。
 * 底盤（耐圧盤・基礎スラブ）は「底盤」（'base'）を選ぶと、底面を計上せず、区分の順序で基礎として先に計る（2026-11-12）。
 * 床板として数えると決めたものは「計上する」（'include'）で底盤の候補から外せる。
 * 土間（DOM）は入れない: 計算（幾何 B・積算式 A）が土間の底面をもともと数えないので、
 * 選んでも数量が変わらない（サーバーの底盤の候補も床板だけ・2026-11-11）。
 */
export const SLAB_BOTTOM_TYPES = new Set(['SLB', 'SLA']);

/** 特殊型枠7種（檀社長社内フォーマットの特殊型枠セクション） */
export const SPECIAL_FORMWORK_TYPES = new Set([
    'MIZ', 'KMB', 'JTK', 'YDS', 'LAS', 'UCH', 'SUC',
]);
