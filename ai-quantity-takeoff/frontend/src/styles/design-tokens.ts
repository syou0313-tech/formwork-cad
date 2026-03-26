/**
 * デザイントークン - UIデザインシステムの基盤
 * 
 * このファイルは、アプリケーション全体で使用する
 * 配色、スペーシング、タイポグラフィなどのデザイントークンを定義します。
 */

// 配色システム (3色構成)
export const colors = {
    // プライマリカラー (青系 - アクション、強調)
    primary: {
        50: '#eff6ff',
        100: '#dbeafe',
        200: '#bfdbfe',
        300: '#93c5fd',
        400: '#60a5fa',
        500: '#3b82f6',  // メイン
        600: '#2563eb',
        700: '#1d4ed8',
        800: '#1e40af',
        900: '#1e3a8a',
    },

    // セカンダリカラー (緑系 - 成功、承認)
    secondary: {
        50: '#f0fdf4',
        100: '#dcfce7',
        200: '#bbf7d0',
        300: '#86efac',
        400: '#4ade80',
        500: '#22c55e',  // メイン
        600: '#16a34a',
        700: '#15803d',
        800: '#166534',
        900: '#14532d',
    },

    // アクセントカラー (黄系 - 警告、注意)
    accent: {
        50: '#fefce8',
        100: '#fef9c3',
        200: '#fef08a',
        300: '#fde047',
        400: '#facc15',
        500: '#eab308',  // メイン
        600: '#ca8a04',
        700: '#a16207',
        800: '#854d0e',
        900: '#713f12',
    },

    // グレースケール
    gray: {
        50: '#f9fafb',
        100: '#f3f4f6',
        200: '#e5e7eb',
        300: '#d1d5db',
        400: '#9ca3af',
        500: '#6b7280',
        600: '#4b5563',
        700: '#374151',
        800: '#1f2937',
        900: '#111827',
    },

    // セマンティックカラー
    success: '#22c55e',
    warning: '#eab308',
    error: '#ef4444',
    info: '#3b82f6',
};

// スペーシングシステム
export const spacing = {
    0: '0',
    1: '0.25rem',  // 4px
    2: '0.5rem',   // 8px
    3: '0.75rem',  // 12px
    4: '1rem',     // 16px
    5: '1.25rem',  // 20px
    6: '1.5rem',   // 24px
    8: '2rem',     // 32px
    10: '2.5rem',  // 40px
    12: '3rem',    // 48px
    16: '4rem',    // 64px
    20: '5rem',    // 80px
    24: '6rem',    // 96px
};

// タイポグラフィ
export const typography = {
    fontFamily: {
        sans: ['Inter', 'Noto Sans JP', 'sans-serif'].join(', '),
        mono: ['JetBrains Mono', 'Consolas', 'monospace'].join(', '),
    },

    fontSize: {
        xs: '0.75rem',    // 12px
        sm: '0.875rem',   // 14px
        base: '1rem',     // 16px
        lg: '1.125rem',   // 18px
        xl: '1.25rem',    // 20px
        '2xl': '1.5rem',  // 24px
        '3xl': '1.875rem', // 30px
        '4xl': '2.25rem',  // 36px
    },

    lineHeight: {
        tight: '1.25',
        normal: '1.5',
        relaxed: '1.75',
    },

    fontWeight: {
        normal: 400,
        medium: 500,
        semibold: 600,
        bold: 700,
    },
};

// ボーダー
export const borders = {
    radius: {
        none: '0',
        sm: '0.125rem',  // 2px
        base: '0.25rem', // 4px
        md: '0.375rem',  // 6px
        lg: '0.5rem',    // 8px
        xl: '0.75rem',   // 12px
        '2xl': '1rem',   // 16px
        full: '9999px',
    },

    width: {
        0: '0',
        1: '1px',
        2: '2px',
        4: '4px',
        8: '8px',
    },
};

// シャドウ
export const shadows = {
    sm: '0 1px 2px 0 rgb(0 0 0 / 0.05)',
    base: '0 1px 3px 0 rgb(0 0 0 / 0.1), 0 1px 2px -1px rgb(0 0 0 / 0.1)',
    md: '0 4px 6px -1px rgb(0 0 0 / 0.1), 0 2px 4px -2px rgb(0 0 0 / 0.1)',
    lg: '0 10px 15px -3px rgb(0 0 0 / 0.1), 0 4px 6px -4px rgb(0 0 0 / 0.1)',
    xl: '0 20px 25px -5px rgb(0 0 0 / 0.1), 0 8px 10px -6px rgb(0 0 0 / 0.1)',
    '2xl': '0 25px 50px -12px rgb(0 0 0 / 0.25)',
};

// トランジション
export const transitions = {
    duration: {
        fast: '150ms',
        base: '200ms',
        slow: '300ms',
    },

    timing: {
        ease: 'ease',
        easeIn: 'ease-in',
        easeOut: 'ease-out',
        easeInOut: 'ease-in-out',
    },
};

// Z-Index
export const zIndex = {
    base: 0,
    dropdown: 10,
    sticky: 20,
    modal: 30,
    popover: 40,
    tooltip: 50,
};

// デザイン原則
export const designPrinciples = {
    // 配色の使い分け
    colorUsage: {
        primary: 'アクションボタン、リンク、選択状態',
        secondary: '成功メッセージ、承認ボタン、高信頼度',
        accent: '警告メッセージ、注意喚起、中信頼度',
        gray: '背景、ボーダー、無効状態',
    },

    // スペーシングの使い分け
    spacingUsage: {
        2: 'コンポーネント内の小さな余白',
        4: 'コンポーネント内の標準余白',
        6: 'コンポーネント間の余白',
        8: 'セクション間の余白',
    },

    // タイポグラフィの使い分け
    typographyUsage: {
        xs: '補助テキスト、ラベル',
        sm: '本文、説明文',
        base: '標準テキスト',
        lg: '小見出し',
        xl: '見出し',
        '2xl': '大見出し',
    },
};

// デフォルトエクスポート
export default {
    colors,
    spacing,
    typography,
    borders,
    shadows,
    transitions,
    zIndex,
    designPrinciples,
};
