/**
 * Confidence Score可視化ユーティリティ
 * AI認識の信頼度に基づいて色分けとアイコンを表示
 */

export interface ConfidenceLevel {
    level: 'high' | 'medium' | 'low';
    color: string;
    fillColor: string;
    strokeColor: string;
    strokeWidth: number;
    showWarning: boolean;
}

/**
 * Confidence Scoreに基づいて表示スタイルを決定
 * @param confidence 信頼度 (0.0-1.0)
 * @returns 表示スタイル情報
 */
export function getConfidenceStyle(confidence: number | null | undefined): ConfidenceLevel {
    const score = confidence ?? 1.0; // デフォルトは高信頼度

    if (score >= 0.8) {
        // 高信頼度: 緑
        return {
            level: 'high',
            color: 'green',
            fillColor: 'rgba(0, 255, 0, 0.2)',
            strokeColor: 'green',
            strokeWidth: 2,
            showWarning: false
        };
    } else if (score >= 0.5) {
        // 中信頼度: 黄色
        return {
            level: 'medium',
            color: 'orange',
            fillColor: 'rgba(255, 165, 0, 0.2)',
            strokeColor: 'orange',
            strokeWidth: 2,
            showWarning: false
        };
    } else {
        // 低信頼度: 赤（警告）
        return {
            level: 'low',
            color: 'red',
            fillColor: 'rgba(255, 0, 0, 0.2)',
            strokeColor: 'red',
            strokeWidth: 3, // 太線で強調
            showWarning: true
        };
    }
}

/**
 * Confidence Scoreのパーセンテージ表示
 * @param confidence 信頼度 (0.0-1.0)
 * @returns パーセンテージ文字列
 */
export function formatConfidence(confidence: number | null | undefined): string {
    const score = confidence ?? 1.0;
    return `${(score * 100).toFixed(0)}%`;
}

/**
 * Confidence Levelに基づくCSSクラス名
 * @param confidence 信頼度 (0.0-1.0)
 * @returns CSSクラス名
 */
export function getConfidenceClass(confidence: number | null | undefined): string {
    const style = getConfidenceStyle(confidence);
    return `confidence-${style.level}`;
}

/**
 * Confidence Scoreレジェンドのデータ
 */
export const CONFIDENCE_LEGEND = [
    {
        level: 'high',
        label: '高信頼度',
        range: '80%以上',
        color: 'green',
        description: 'AI認識の精度が高く、そのまま使用可能'
    },
    {
        level: 'medium',
        label: '中信頼度',
        range: '50-79%',
        color: 'orange',
        description: '確認推奨。必要に応じて修正'
    },
    {
        level: 'low',
        label: '低信頼度',
        range: '50%未満',
        color: 'red',
        description: '要確認。手動で修正が必要'
    }
];
