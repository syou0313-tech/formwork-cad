/**
 * AI取込タスクの追跡（WS-C・2026-07-30）
 *
 * 旧実装は AIVisionImportPanel の handleImport 内 for(;;) ループで、
 * - パネルを閉じると追跡が切れる（cancelledRef）
 * - 10分固定でタイムアウト例外（バックエンドは正常でもUIだけ失敗表示）
 * の2つの構造問題があった。
 *
 * 本モジュールはコンポーネント外のシングルトンとして 2秒ポーリングし、
 * 状態を useProjectStore.activeImportTask に書く。UI はそれを描画するだけ。
 * - タイムアウトなし。代わりに「5分間更新なし」を stall として可視化（判定は量）
 * - sessionStorage に taskId を残し、リロード後も resume() で追跡復帰
 */
import { toast } from 'sonner';
import { spatialCalcApi } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';

const SESSION_KEY = 'formwork.activeImportTask';
const POLL_MS = 2000;
const STALL_MS = 5 * 60 * 1000;
const CLEAR_AFTER_DONE_MS = 8000;

let timer: ReturnType<typeof setInterval> | null = null;

interface StartCtx {
    taskId: string;
    projectId: string;
    floorId: string | null;
    toastId?: string | number;
    startedAt?: number;
}

function stopTimer() {
    if (timer) clearInterval(timer);
    timer = null;
}

async function finish(task: any, ctx: StartCtx) {
    const r = task.result ?? {};
    const store = useProjectStore.getState();

    if (task.status === 'COMPLETED') {
        // 取込結果を画面へ反映（現在同じプロジェクトを開いている場合のみ）
        if (store.currentProject?.id === ctx.projectId) {
            try { await store.fetchProject(ctx.projectId); } catch { /* 表示更新失敗は致命的でない */ }
        }
        const extracted = r.members_created ?? 0;
        const matched = r.schedule_matched ?? 0;

        // S1-1: 低確信度部材の CTA（旧パネル実装から移設）
        const after = useProjectStore.getState();
        const threshold = after.confidenceThreshold;
        const floor = after.currentProject?.floors.find(f => f.id === ctx.floorId);
        const lowConfidenceCount = floor?.members.filter(m => {
            if (m.is_deleted) return false;
            const conf = m.confidence_score ?? m.confidence ?? 1.0;
            return conf < threshold;
        }).length ?? 0;

        if (lowConfidenceCount > 0) {
            toast.success(
                `インポート完了: ${extracted} 部材（確信度 < ${threshold.toFixed(1)} が ${lowConfidenceCount} 件）`,
                {
                    id: ctx.toastId, duration: 10000,
                    action: {
                        label: 'AI検査官モードで確認',
                        onClick: () => { useProjectStore.getState().setAiReviewMode(true); },
                    },
                },
            );
        } else {
            const matchedNote = matched > 0 ? `（寸法表から ${matched} 件引当）` : '';
            toast.success(`インポート完了: ${extracted} 部材${matchedNote}`, { id: ctx.toastId });
        }

        // 検証ゲートの警告（WS-B）: 完了と同じ顔をさせない
        const warnings: Array<{ code: string; message: string }> = r.warnings ?? [];
        if (warnings.length > 0) {
            toast.warning(
                `確認が必要な点が ${warnings.length} 件あります: ${warnings[0].message}`,
                { duration: 15000 },
            );
        } else if (r.warning) {
            toast.warning(`寸法検証の注意: ${r.warning}`, { duration: 10000 });
        }
    } else {
        // FAILED 系: rejected（受け入れゲート却下）/ cancelled / failed
        const msg = r.message || task.error || 'AI解析に失敗しました';
        if (r.status === 'cancelled') {
            toast.info('取込を中止しました', { id: ctx.toastId });
        } else {
            toast.error(msg, { id: ctx.toastId, duration: 15000 });
        }
    }

    // 完了カードをしばらく見せてから消す
    setTimeout(() => {
        const cur = useProjectStore.getState().activeImportTask;
        if (cur?.taskId === ctx.taskId) {
            useProjectStore.getState().setActiveImportTask(null);
        }
    }, CLEAR_AFTER_DONE_MS);
}

export const importTaskWatcher = {
    /** 202 応答の task_id を渡して追跡を開始する */
    start(ctx: StartCtx) {
        stopTimer();
        const startedAt = ctx.startedAt ?? Date.now();
        sessionStorage.setItem(SESSION_KEY, JSON.stringify({
            taskId: ctx.taskId, projectId: ctx.projectId,
            floorId: ctx.floorId, startedAt,
        }));
        useProjectStore.getState().setActiveImportTask({
            taskId: ctx.taskId, projectId: ctx.projectId, floorId: ctx.floorId,
            startedAt, status: 'PENDING', lastResult: null, stalledSince: null,
        });

        let lastChangeAt = Date.now();
        let lastSig = '';

        timer = setInterval(async () => {
            let task: any;
            try {
                task = await spatialCalcApi.getTaskStatus(ctx.taskId);
            } catch {
                return; // 一時的な通信断は次周回でリトライ（タイムアウトさせない）
            }
            const sig = JSON.stringify([
                task.status, task.result?.progress, task.result?.phase, task.result?.message,
                // ai_note（429待機の実況）も変化として数える: 待機中を stall 誤検知にしない
                task.result?.ai_note,
            ]);
            if (sig !== lastSig) {
                lastSig = sig;
                lastChangeAt = Date.now();
            }
            const stalled = Date.now() - lastChangeAt > STALL_MS;
            useProjectStore.getState().setActiveImportTask({
                taskId: ctx.taskId, projectId: ctx.projectId, floorId: ctx.floorId,
                startedAt, status: task.status, lastResult: task.result ?? null,
                stalledSince: stalled ? lastChangeAt : null,
            });

            if (task.status === 'COMPLETED' || task.status === 'FAILED') {
                stopTimer();
                sessionStorage.removeItem(SESSION_KEY);
                await finish(task, ctx);
            }
        }, POLL_MS);
    },

    /** 実行中タスクの中止（ベストエフォート） */
    async cancel(taskId: string) {
        try {
            await spatialCalcApi.cancelTask(taskId);
            // 終了検知はポーリング側が拾う（status=FAILED + cancelled）
        } catch (e: any) {
            toast.error(e.response?.data?.detail || '中止リクエストに失敗しました');
        }
    },

    /** リロード後の追跡復帰（プロジェクトページの mount で呼ぶ） */
    resume() {
        if (timer) return; // 既に追跡中
        try {
            const raw = sessionStorage.getItem(SESSION_KEY);
            if (!raw) return;
            const saved = JSON.parse(raw);
            if (saved?.taskId && saved?.projectId) {
                this.start({
                    taskId: saved.taskId, projectId: saved.projectId,
                    floorId: saved.floorId ?? null, startedAt: saved.startedAt,
                });
            }
        } catch { /* 壊れた保存値は無視 */ }
    },
};
