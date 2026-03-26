/**
 * 減算エリア取得カスタムフック
 * バックエンドから減算（控除）エリアを取得して2D表示用に変換
 */

import { useState, useEffect, useCallback } from 'react';
import { spatialApi, DeductionResult, DeductionSummary } from '../api/spatial';

interface UseDeductionAreasProps {
    projectId: string | undefined;
    enabled?: boolean;
}

export function useDeductionAreas({ projectId, enabled = true }: UseDeductionAreasProps) {
    const [deductions, setDeductions] = useState<DeductionResult[]>([]);
    const [summary, setSummary] = useState<DeductionSummary | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<Error | null>(null);

    const fetchDeductions = useCallback(async () => {
        if (!projectId || !enabled) return;

        setLoading(true);
        setError(null);

        try {
            const data = await spatialApi.getDeductions(projectId);

            // APIレスポンスのgeometryは文字列(GeoJSON)なのでパースして格納
            const parsedDeductions = data.deductions.map((d) => ({
                ...d,
                geometry: typeof d.geometry === 'string' ? JSON.parse(d.geometry) : d.geometry
            }));

            // @ts-ignore - 呼び出し元との互換性のため
            setDeductions(parsedDeductions);
            setSummary(data.summary);

            console.log(`✂️ 減算エリア取得完了: ${parsedDeductions.length}件, 合計${data.summary.total_area_sqm.toFixed(4)}m²`);

        } catch (err) {
            console.error('❌ 減算エリア取得エラー:', err);
            setError(err as Error);
        } finally {
            setLoading(false);
        }
    }, [projectId, enabled]);

    useEffect(() => {
        fetchDeductions();
    }, [fetchDeductions]);

    return {
        deductions,
        summary,
        loading,
        error,
        refresh: fetchDeductions
    };
}
