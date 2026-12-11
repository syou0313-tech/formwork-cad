/**
 * useCalculation
 * 積算実行・SSE進捗監視・フォールバックポーリングを担うカスタムフック
 * useFabricCanvas と同じ設計パターン（引数オブジェクト）
 */
import { notifyApiError, taskFailureMessage } from '@/constants/errorMessages';
import { useState, useCallback } from 'react';
import { toast } from 'sonner';
import { CalculationService, CalculationMode } from '@/services/CalculationService';
import { calculationApi, spatialCalcApi } from '@/services/api';
import { CalculationResult } from '@/types';

interface CalculationProgress {
    current?: number;
    total?: number;
    percent: number;
    message?: string;
    memberName?: string;
    memberType?: string;
    elapsedSeconds?: number;
    remainingSeconds?: number | null;
}

interface UseCalculationOptions {
    projectId: string | undefined;
}

function warningMessage(result: unknown): string | null {
    if (!result || typeof result !== 'object') return null;

    const taskResult = result as { status?: unknown; message?: unknown };
    if (taskResult.status !== 'warning') return null;

    return typeof taskResult.message === 'string' && taskResult.message.trim()
        ? taskResult.message
        : '積算は警告付きで完了しました。結果を確認して再計算してください。';
}

function notifyCalculationComplete(result: unknown) {
    const message = warningMessage(result);
    if (message) {
        toast.warning(message);
        return;
    }
    toast.success('積算が完了しました。');
}

async function refreshProject(projectId: string) {
    try {
        const { useProjectStore } = await import('@/store/useProjectStore');
        await useProjectStore.getState().fetchProject(projectId);
    } catch { /* 再取得失敗は次の操作で整合する */ }
}

export function useCalculation({ projectId }: UseCalculationOptions) {
    const [isCalculating, setIsCalculating] = useState(false);
    const [calculationResult, setCalculationResult] = useState<CalculationResult | null>(null);
    const [calculationProgress, setCalculationProgress] = useState<CalculationProgress | null>(null);
    const [calculationMode, setCalculationMode] = useState<CalculationMode>('standard');

    const finishCompletedCalculation = useCallback(async (taskResult: unknown) => {
        if (!projectId) return;

        setCalculationProgress(null);
        setIsCalculating(false);
        // BackgroundTask.resultはwarning判定用metadataであり、modalが読む
        // CalculationResult（合計・階別・部材明細）とは別schema。
        notifyCalculationComplete(taskResult);
        try {
            const displayResult = await CalculationService.getCalculation(
                projectId,
                calculationMode,
            );
            setCalculationResult(displayResult);
        } catch {
            toast.error('積算は完了しましたが、結果を読み込めませんでした');
        }
        await refreshProject(projectId);
    }, [calculationMode, projectId]);

    const pollCalculationTask = useCallback(async (taskId: string) => {
        if (!projectId) return;

        try {
            let completed = false;
            let pollErrors = 0;
            while (!completed) {
                await new Promise(resolve => setTimeout(resolve, 2000));

                // 共有クライアントは非2xxで throw するため、監視を一時的な通信エラーで
                // 打ち切らないよう連続失敗3回までは再試行する（積算自体はサーバ側で継続中）
                let statusData;
                try {
                    statusData = await spatialCalcApi.getTaskStatus(taskId);
                    pollErrors = 0;
                } catch (err) {
                    if (++pollErrors >= 3) throw err;
                    continue;
                }

                if (statusData.status === 'COMPLETED') {
                    completed = true;
                    await finishCompletedCalculation(statusData.result);
                } else if (statusData.status === 'FAILED') {
                    completed = true;
                    setIsCalculating(false);
                    toast.error(`計算失敗: ${taskFailureMessage(statusData, '原因を確認できませんでした')}`);
                } else {
                    const progress = statusData.result?.progress || 0;
                    setCalculationProgress({ percent: progress, message: statusData.result?.message });
                }
            }
        } catch (e) {
            setIsCalculating(false);
            notifyApiError(e, { fallback: '計算に失敗しました' });
        }
    }, [finishCompletedCalculation, projectId]);

    const handleCalculate = useCallback(async () => {
        if (!projectId) return;

        setIsCalculating(true);
        setCalculationResult(null);
        setCalculationProgress(null);

        try {
            const startData = await calculationApi.calculate(projectId);
            const taskId = startData.task_id;
            if (!taskId) throw new Error('タスクIDが取得できませんでした');

            const eventSource = new EventSource(
                `/api/projects/${projectId}/calculation/stream`,
                { withCredentials: true }
            );

            let fallbackStarted = false;
            let terminalHandled = false;

            const startFallbackPolling = (trigger: 'watchdog' | 'error') => {
                // watchdogがcloseした直後にerror eventが届く実装でも、同じtaskを
                // 監視するpollerは1本だけにする。ここで新しい積算taskは作らない。
                if (fallbackStarted || terminalHandled) return;
                fallbackStarted = true;
                clearTimeout(watchdog);
                eventSource.close();
                if (trigger === 'watchdog') {
                    toast.info('進捗の受信が滞っています。従来方式で確認します...');
                } else {
                    toast.error('SSE接続エラー。従来方式で再試行中...');
                }
                void pollCalculationTask(taskId);
            };

            // 監視タイムアウト: complete/error が一定時間届かなければ
            // SSE を見限ってポーリング方式へ切り替える（無限スピナー防止）
            const watchdog = setTimeout(
                () => startFallbackPolling('watchdog'),
                120_000
            );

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
                    message: data.message,
                    memberName: data.member_name,
                    memberType: data.member_type,
                    elapsedSeconds: data.elapsed_seconds,
                    remainingSeconds: data.remaining_seconds,
                });
            });

            eventSource.addEventListener('complete', async (event) => {
                if (fallbackStarted || terminalHandled) return;
                terminalHandled = true;
                clearTimeout(watchdog);
                const data = JSON.parse((event as MessageEvent).data);
                eventSource.close();
                await finishCompletedCalculation(data.result);
            });

            eventSource.addEventListener('error', () => {
                startFallbackPolling('error');
            });
        } catch (err) {
            setIsCalculating(false);
            notifyApiError(err, { fallback: '計算を開始できませんでした' });
        }
    }, [finishCompletedCalculation, projectId, pollCalculationTask]);

    const handleModeChange = useCallback(async (newMode: CalculationMode) => {
        if (!projectId || isCalculating) return;

        setIsCalculating(true);
        try {
            const result = await CalculationService.getCalculation(projectId, newMode);
            setCalculationResult(result);
            setCalculationMode(newMode);
        } catch (err) {
            notifyApiError(err, { fallback: '計算モードの結果を読み込めませんでした' });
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
