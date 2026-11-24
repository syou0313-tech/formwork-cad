/**
 * FabricCanvas 定数定義
 */

// 部材タイプ別の色
export const MEMBER_COLORS: Record<string, string> = {
    COL: '#f59e0b',  // 柱 - オレンジ
    GIR: '#3b82f6',  // 大梁 - 青
    BEM: '#6366f1',  // 小梁 - インディゴ
    WAL: '#10b981',  // 壁 - 緑
    SLB: '#8b5cf6',  // スラブ - 紫
    STR: '#ec4899',  // 階段 - ピンク
    FND: '#78716c',  // 基礎 - グレー
    FGB: '#0ea5e9',  // 地中梁 - 水色
    RWL: '#84cc16',  // 擁壁 - ライム
    PAR: '#f43f5e',  // パラペット - ローズ
    DOM: '#7dd3fc',  // 土間 - スカイブルー
    PIT: '#a855f7',  // ピット - フューシャ
    OTH: '#737373',  // その他 - グレー
};

// グリッド線の色
export const GRID_LINE_COLOR = '#24272f';
export const GRID_MAJOR_LINE_COLOR = '#3a3f4c';
export const GRID_AXIS_COLOR_X = '#ef4444'; // Red (X軸)
export const GRID_AXIS_COLOR_Y = '#3b82f6'; // Blue (Y軸)

// キャンバス背景色
export const CANVAS_BACKGROUND_COLOR = '#0a0a0f';

// ズーム制限
export const ZOOM_MIN = 0.01;
export const ZOOM_MAX = 20;

// 選択時のスタイル
export const SELECTION_STROKE_COLOR = '#ef4444';
export const SELECTION_STROKE_WIDTH = 3;
