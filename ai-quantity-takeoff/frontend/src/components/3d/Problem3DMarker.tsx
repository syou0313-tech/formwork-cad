/**
 * 3D問題マーカーコンポーネント
 * 
 * 3Dビューで問題のある部材をハイライト表示するためのマーカー
 * ValidationAPIと連携して、浮遊部材、貫通エラー、寸法異常を可視化
 */

import React, { useMemo } from 'react';

// Three.js React用の型定義（@react-three/fiberを使用する場合）
// 注: 実際のインポートはプロジェクトの構成に応じて調整が必要

export type ProblemSeverity = 'error' | 'warning' | 'info';

export type ProblemType =
    | 'floating'         // 浮遊部材
    | 'penetration'      // 貫通エラー
    | 'dimension_error'  // 寸法異常
    | 'overlap'          // 重複部材
    | 'missing_support'; // 支持不足

export interface Problem3DMarkerProps {
    /** 3D位置 [x, y, z] */
    position: [number, number, number];
    /** 問題タイプ */
    problemType: ProblemType;
    /** 深刻度 */
    severity: ProblemSeverity;
    /** 問題の説明メッセージ */
    message: string;
    /** 関連する部材ID */
    memberId?: string;
    /** マーカーサイズ */
    size?: number;
    /** クリック時のコールバック */
    onClick?: () => void;
}

/**
 * 深刻度に応じた色を取得
 */
export function getSeverityColor(severity: ProblemSeverity): number {
    switch (severity) {
        case 'error':
            return 0xff0000;    // 赤
        case 'warning':
            return 0xff8c00;    // オレンジ
        case 'info':
            return 0x3b82f6;    // 青
        default:
            return 0xffffff;    // 白
    }
}

/**
 * 問題タイプに応じたアイコン種別を取得
 */
export function getProblemIcon(problemType: ProblemType): string {
    switch (problemType) {
        case 'floating':
            return '⬆️';  // 浮いている
        case 'penetration':
            return '⚠️';  // 貫通警告
        case 'dimension_error':
            return '📐';  // 寸法エラー
        case 'overlap':
            return '🔄';  // 重複
        case 'missing_support':
            return '🔽';  // 支持不足
        default:
            return '❓';
    }
}

/**
 * 問題タイプの日本語ラベルを取得
 */
export function getProblemLabel(problemType: ProblemType): string {
    switch (problemType) {
        case 'floating':
            return '浮遊部材';
        case 'penetration':
            return '貫通エラー';
        case 'dimension_error':
            return '寸法異常';
        case 'overlap':
            return '重複部材';
        case 'missing_support':
            return '支持不足';
        default:
            return '不明な問題';
    }
}

/**
 * ValidationAPIの結果を3Dマーカーデータに変換
 */
export interface ValidationContradiction {
    id: string;
    type: string;
    severity: string;
    member_id?: string;
    description: string;
    position?: {
        x: number;
        y: number;
        z?: number;
    };
}

export function convertValidationToMarkers(
    contradictions: ValidationContradiction[]
): Problem3DMarkerProps[] {
    return contradictions.map((c) => {
        // 問題タイプのマッピング
        let problemType: ProblemType = 'floating';
        if (c.type.includes('float') || c.type.includes('hover')) {
            problemType = 'floating';
        } else if (c.type.includes('penetra') || c.type.includes('intersect')) {
            problemType = 'penetration';
        } else if (c.type.includes('dimension') || c.type.includes('size')) {
            problemType = 'dimension_error';
        } else if (c.type.includes('duplicate') || c.type.includes('overlap')) {
            problemType = 'overlap';
        }

        // 深刻度のマッピング
        let severity: ProblemSeverity = 'warning';
        if (c.severity === 'error' || c.severity === 'critical') {
            severity = 'error';
        } else if (c.severity === 'info' || c.severity === 'low') {
            severity = 'info';
        }

        // 位置（デフォルトは原点）
        const position: [number, number, number] = [
            c.position?.x ?? 0,
            c.position?.y ?? 0,
            c.position?.z ?? 0
        ];

        return {
            position,
            problemType,
            severity,
            message: c.description,
            memberId: c.member_id
        };
    });
}

/**
 * React Threeコンポーネント用のマーカーリストWrapper
 * 
 * 使用例:
 * ```tsx
 * <Canvas>
 *   <ProblemMarkersGroup markers={markers} onMarkerClick={handleClick} />
 * </Canvas>
 * ```
 */
export interface ProblemMarkersGroupProps {
    markers: Problem3DMarkerProps[];
    onMarkerClick?: (marker: Problem3DMarkerProps) => void;
    visible?: boolean;
}

/**
 * マーカーを描画するためのメッシュデータを生成
 * 
 * 実際のThree.jsレンダリングは呼び出し元で行う
 */
export interface MarkerMeshData {
    id: string;
    position: [number, number, number];
    color: number;
    size: number;
    label: string;
    tooltip: string;
}

export function generateMarkerMeshData(
    markers: Problem3DMarkerProps[],
    baseSize: number = 0.5
): MarkerMeshData[] {
    return markers.map((marker, index) => {
        const color = getSeverityColor(marker.severity);
        const icon = getProblemIcon(marker.problemType);
        const label = getProblemLabel(marker.problemType);

        // 深刻度に応じてサイズを調整
        let size = marker.size ?? baseSize;
        if (marker.severity === 'error') {
            size *= 1.5;  // エラーは大きく表示
        }

        return {
            id: `marker-${index}-${marker.memberId ?? 'unknown'}`,
            position: marker.position,
            color,
            size,
            label: `${icon} ${label}`,
            tooltip: marker.message
        };
    });
}

/**
 * 問題サマリーを計算
 */
export interface ProblemSummary {
    totalCount: number;
    errorCount: number;
    warningCount: number;
    infoCount: number;
    byType: Record<ProblemType, number>;
}

export function calculateProblemSummary(
    markers: Problem3DMarkerProps[]
): ProblemSummary {
    const summary: ProblemSummary = {
        totalCount: markers.length,
        errorCount: 0,
        warningCount: 0,
        infoCount: 0,
        byType: {
            floating: 0,
            penetration: 0,
            dimension_error: 0,
            overlap: 0,
            missing_support: 0
        }
    };

    markers.forEach((marker) => {
        switch (marker.severity) {
            case 'error':
                summary.errorCount++;
                break;
            case 'warning':
                summary.warningCount++;
                break;
            case 'info':
                summary.infoCount++;
                break;
        }

        summary.byType[marker.problemType]++;
    });

    return summary;
}

/**
 * カスタムフック: Validation APIから問題マーカーを取得
 */
export function useProblemMarkers(projectId: string | undefined, enabled: boolean = true) {
    const [markers, setMarkers] = React.useState<Problem3DMarkerProps[]>([]);
    const [loading, setLoading] = React.useState(false);
    const [error, setError] = React.useState<Error | null>(null);

    React.useEffect(() => {
        if (!projectId || !enabled) return;

        const fetchProblems = async () => {
            setLoading(true);
            setError(null);

            try {
                const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';
                const response = await fetch(
                    `${apiBase}/api/validation/contradictions/${projectId}`
                );

                if (!response.ok) {
                    throw new Error(`HTTP ${response.status}`);
                }

                const contradictions: ValidationContradiction[] = await response.json();
                const converted = convertValidationToMarkers(contradictions);
                setMarkers(converted);

                console.log(`🔍 問題マーカー取得: ${converted.length}件`);

            } catch (err) {
                console.error('❌ 問題マーカー取得エラー:', err);
                setError(err as Error);
            } finally {
                setLoading(false);
            }
        };

        fetchProblems();
    }, [projectId, enabled]);

    const summary = useMemo(() => calculateProblemSummary(markers), [markers]);

    return {
        markers,
        summary,
        loading,
        error,
        hasProblems: markers.length > 0,
        hasErrors: summary.errorCount > 0
    };
}
