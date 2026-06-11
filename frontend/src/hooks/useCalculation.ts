/**
 * useCalculation
 * 積算実行・SSE進捗監視・フォールバックポーリングを担うカスタムフック
 * useFabricCanvas と同じ設計パターン（引数オブジェクト）
 */
import { useState, useCallback } from 'react';
import { toast } from 'sonner';
import { CalculationService, CalculationMode } from '@/services/CalculationService';
import { CalculationResult } from '@/types';

interface CalculationProgress {
    current: number;
    total: number;
    percent: number;
    memberName?: string;
    memberType?: string;
    elapsedSeconds?: number;
    remainingSeconds?: number | null;
}

interface UseCalculationOptions {
    projectId: string | undefined;
}

export function useCalculation({ projectId }: UseCalculationOptions) {
    const [isCalculating, setIsCalculating] = useState(false);
    const [calculationResult, setCalculationResult] = useState<CalculationResult | null>(null);
    const [calculationProgress, setCalculationProgress] = useState<CalculationProgress | null>(null);
    const [calculationMode, setCalculationMode] = useState<CalculationMode>('standard');

    const fallbackCalculation = useCallback(async () => {
        if (!projectId) return;

        try {
            const startRes = await fetch(`/api/projects/${projectId}/calculation/recalc`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include',
            });
            const startData = await startRes.json();
            const taskId = startData.task_id;

            if (!taskId) throw new Error('タスクIDが取得できませんでした');

            let completed = false;
            while (!completed) {
                await new Promise(resolve => setTimeout(resolve, 2000));

                const statusRes = await fetch(`/api/spatial-calc/tasks/${taskId}`, {
                    credentials: 'include',
                });
                const statusData = await statusRes.json();

                if (statusData.status === 'COMPLETED') {
                    completed = true;
                    setCalculationResult(statusData.result);
                    setCalculationProgress(null);
                    setIsCalculating(false);
                    toast.success('積算が完了しました。');
                } else if (statusData.status === 'FAILED') {
                    completed = true;
                    setIsCalculating(false);
                    toast.error(`計算失敗: ${statusData.error}`);
                } else {
                    const progress = statusData.result?.progress || 0;
                    setCalculationProgress({ current: progress, total: 100, percent: progress });
                }
            }
        } catch {
            setIsCalculating(false);
            toast.error('計算に失敗しました');
        }
    }, [projectId]);

    const handleCalculate = useCallback(async () => {
        if (!projectId) return;

        setIsCalculating(true);
        setCalculationResult(null);
        setCalculationProgress(null);

        try {
            const startRes = await fetch(`/api/projects/${projectId}/calculation/recalc`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                credentials: 'include',
            });

            if (!startRes.ok) {
                const errData = await startRes.json();
                throw new Error(errData.detail || 'Failed to start calculation');
            }

            const eventSource = new EventSource(
                `/api/projects/${projectId}/calculation/stream`,
                { withCredentials: true }
            );

            // 監視タイムアウト: complete/error が一定時間届かなければ
            // SSE を見限ってポーリング方式へ切り替える（無限スピナー防止）
            const watchdog = setTimeout(() => {
                eventSource.close();
                toast.info('進捗の受信が滞っています。従来方式で確認します...');
                fallbackCalculation();
            }, 120_000);

            eventSource.addEventListener('start', (event) => {
                const data = JSON.parse((event as MessageEvent).data);
                setCalculationProgress({ current: 0, total: data.total_members, percent: 0 });
            });

            eventSource.addEventListener('progress', (event) => {
                const data = JSON.parse((event as MessageEvent).data);
                setCalculationProgress({
                    current: data.current,
                    total: data.total,
                    percent: data.percent,
                    memberName: data.member_name,
                    memberType: data.member_type,
                    elapsedSeconds: data.elapsed_seconds,
                    remainingSeconds: data.remaining_seconds,
                });
            });

            eventSource.addEventListener('complete', async (event) => {
                clearTimeout(watchdog);
                const data = JSON.parse((event as MessageEvent).data);
                setCalculationResult(data.result);
                setCalculationProgress(null);
                setIsCalculating(false);
                toast.success('積算が完了しました。');
                eventSource.close();
                // 部材データを再取得して各行の面積・needs_review を最新化する
                // （旧実装は合計のみ更新で、部材行が古いまま残る stale 状態だった）
                try {
                    const { useProjectStore } = await import('@/store/useProjectStore');
                    if (projectId) {
                        await useProjectStore.getState().fetchProject(projectId);
                    }
                } catch { /* 再取得失敗は次の操作で整合する */ }
            });

            eventSource.addEventListener('error', () => {
                clearTimeout(watchdog);
                eventSource.close();
                toast.error('SSE接続エラー。従来方式で再試行中...');
                fallbackCalculation();
            });
        } catch {
            setIsCalculating(false);
            toast.error('計算を開始できませんでした');
        }
    }, [projectId, fallbackCalculation]);

    const handleModeChange = useCallback(async (newMode: CalculationMode) => {
        setCalculationMode(newMode);
        if (!projectId || isCalculating) return;

        setIsCalculating(true);
        try {
            const result = await CalculationService.getCalculation(projectId, newMode);
            setCalculationResult(result);
        } finally {
            setIsCalculating(false);
        }
    }, [projectId, isCalculating]);

    return {
        isCalculating,
        calculationResult,
        calculationProgress,
        calculationMode,
        handleCalculate,
        handleModeChange,
    };
}
