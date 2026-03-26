/**
 * 検証フック
 * 
 * 幾何学的矛盾の検証とAI自動修正
 */

import { useState, useCallback } from 'react';

interface Contradiction {
    type: string;
    element_id: string;
    message: string;
    severity: 'low' | 'medium' | 'high';
    geometry?: string;
    suggestion?: string;
}

interface ValidationResult {
    project_id: string;
    contradictions: Contradiction[];
    is_valid: boolean;
    total_members: number;
}

interface UseValidationProps {
    projectId: string;
}

export const useValidation = ({ projectId }: UseValidationProps) => {
    const [validationResult, setValidationResult] = useState<ValidationResult | null>(null);
    const [loading, setLoading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    /**
     * 検証を実行
     */
    const runValidation = useCallback(async () => {
        if (!projectId) return;

        setLoading(true);
        setError(null);

        try {
            const response = await fetch(`/api/validation/check/${projectId}`, {
                method: 'POST'
            });

            if (!response.ok) {
                throw new Error('検証に失敗しました');
            }

            const data = await response.json();
            setValidationResult(data);

            console.log('✅ 検証完了:', data);
        } catch (err) {
            console.error('❌ 検証エラー:', err);
            setError(err instanceof Error ? err.message : '検証に失敗しました');
        } finally {
            setLoading(false);
        }
    }, [projectId]);

    /**
     * AI自動修正を実行
     */
    const runAutoFix = useCallback(async () => {
        if (!projectId) return;

        setLoading(true);
        setError(null);

        try {
            const response = await fetch(`/api/validation/auto-fix/${projectId}`, {
                method: 'POST'
            });

            if (!response.ok) {
                throw new Error('自動修正に失敗しました');
            }

            const data = await response.json();
            console.log('🔧 自動修正結果:', data);

            // 修正後、再度検証
            await runValidation();

            return data;
        } catch (err) {
            console.error('❌ 自動修正エラー:', err);
            setError(err instanceof Error ? err.message : '自動修正に失敗しました');
        } finally {
            setLoading(false);
        }
    }, [projectId, runValidation]);

    /**
     * サマリーを取得
     */
    const getSummary = useCallback(async () => {
        if (!projectId) return null;

        try {
            const response = await fetch(`/api/validation/summary/${projectId}`);

            if (!response.ok) {
                throw new Error('サマリー取得に失敗しました');
            }

            const data = await response.json();
            return data;
        } catch (err) {
            console.error('❌ サマリー取得エラー:', err);
            return null;
        }
    }, [projectId]);

    return {
        validationResult,
        loading,
        error,
        runValidation,
        runAutoFix,
        getSummary
    };
};
