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
import { notifyApiError, taskFailureMessage } from '@/constants/errorMessages';
import { toast } from 'sonner';
import { spatialCalcApi } from '@/services/api';
import { useProjectStore, type ActiveImportTask } from '@/store/useProjectStore';

const SESSION_KEY = 'formwork.activeImportTask';
const POLL_MS = 2000;
const STALL_MS = 5 * 60 * 1000;
const CLEAR_AFTER_DONE_MS = 8000;

let timer: ReturnType<typeof setInterval> | null = null;
let watcherGeneration = 0;

interface StartCtx {
    readingV2Pilot?: boolean;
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
    const resultStatus = String(r.status ?? '').toLowerCase();
    const savedWithWarning = (
        task.status === 'COMPLETED'
        && (resultStatus === 'partial' || resultStatus === 'warning')
    );

    if (task.status === 'COMPLETED' && ctx.readingV2Pilot) {
        toast.success(r.message ?? '候補を保存しました。「確認事項」で柱を確かめてください', { id: ctx.toastId });
    } else if (task.status === 'COMPLETED') {
        // 取込結果を画面へ反映（現在同じプロジェクトを開いている場合のみ）
        let refreshSucceeded = true;
        if (store.currentProject?.id === ctx.projectId) {
            try {
                refreshSucceeded = await store.fetchProject(
                    ctx.projectId,
                    { onlyIfCurrent: true },
                );
            } catch {
                refreshSucceeded = false;
            }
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

        if (savedWithWarning) {
            const detail = r.warning || r.message;
            const pages = (r.pages ?? []) as Array<{ status?: string; stop_reason?: string }>;
            const stoppedPages = pages.filter(entry => entry.stop_reason === 'cost_limit').length;
            const failedPages = pages.filter(entry => entry.status === 'failed').length - stoppedPages;
            // 保存の後の計算まで済んでいる時の警告（一部の部材が要確認など）で、復元や再計算を求めない
            toast.warning(
                resultStatus === 'partial' || r.calculation_completed !== true
                    ? '取込データは保存済みです。' + (detail ? `${detail} ` : '')
                        + '同じ図面を再取込せず、案件を再読み込みして再計算または取込前スナップショットから復元してください。'
                    : `図面を取り込みました（部材 ${extracted} 件）。`
                        + (failedPages ? `読めなかった頁が ${failedPages} 頁あります（入った部材はそのままです）。` : '')
                        + (stoppedPages ? `${stoppedPages} 頁は、AI の費用の上限で止めました（続きから読み取れます）。` : '')
                        + (r.warning ? `${String(r.warning).replace(/。$/, '')}。` : '')
                        + '次に行うことは、画面左の「次にすること」に出ています。',
                { id: ctx.toastId, duration: 15000 },
            );
        } else if (!refreshSucceeded) {
            // バックエンドの取込自体は完了済み。失敗扱いで再送を促すと二重登録に
            // なるため、保存済みであることと再読込だけが必要なことを明示する。
            toast.warning(
                '取込データの保存は完了しましたが、画面を更新できませんでした。'
                + '同じ図面を再取込せず、ページを再読み込みしてください。',
                { id: ctx.toastId, duration: 12000 },
            );
        } else if (lowConfidenceCount > 0) {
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
        if (!savedWithWarning && warnings.length > 0) {
            toast.warning(
                `確認が必要な点が ${warnings.length} 件あります: ${warnings[0].message}`,
                { duration: 15000 },
            );
        } else if (!savedWithWarning && r.warning) {
            toast.warning(`寸法検証の注意: ${r.warning}`, { duration: 10000 });
        }
    } else {
        // FAILED 系: rejected（受け入れゲート却下）/ cancelled / failed
        const msg = taskFailureMessage(task, 'AI解析に失敗しました');
        if (r.status === 'cancelled' && r.data_may_be_partial) {
            if (store.currentProject?.id === ctx.projectId) {
                try {
                    await store.fetchProject(ctx.projectId, { onlyIfCurrent: true });
                } catch { /* 保存済み警告を優先し、再取得失敗を再取込誘導にしない */ }
            }
            toast.warning(
                '取込を中止しましたが、取込データが保存済みの可能性があります。'
                + '同じ図面を再取込せず、案件を再読み込みして再計算または取込前スナップショットから復元してください。',
                { id: ctx.toastId, duration: 15000 },
            );
        } else if (r.status === 'cancelled') {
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
        const generation = ++watcherGeneration;
        const startedAt = ctx.startedAt ?? Date.now();
        sessionStorage.setItem(SESSION_KEY, JSON.stringify({
            taskId: ctx.taskId, projectId: ctx.projectId,
            floorId: ctx.floorId, startedAt, readingV2Pilot: ctx.readingV2Pilot,
        }));
        let lastObservedTask: ActiveImportTask = {
            taskId: ctx.taskId, projectId: ctx.projectId, floorId: ctx.floorId, readingV2Pilot: ctx.readingV2Pilot,
            startedAt, status: 'PENDING', lastResult: null, stalledSince: null,
        };
        useProjectStore.getState().setActiveImportTask(lastObservedTask);

        let lastChangeAt = Date.now();
        let lastSig = '';
        let polling = false;

        timer = setInterval(async () => {
            if (generation !== watcherGeneration) return;
            if (polling) {
                // 応答そのものが返らない場合も、無期限に正常進行中と表示しない。
                if (Date.now() - lastChangeAt > STALL_MS) {
                    useProjectStore.getState().setActiveImportTask({
                        ...lastObservedTask, statusUnavailable: true, stalledSince: lastChangeAt,
                    });
                }
                return;
            }
            polling = true;
            try {
                let task;
                try {
                    task = await spatialCalcApi.getTaskStatus(ctx.taskId);
                } catch {
                    if (generation !== watcherGeneration) return;
                    // 通信断でも最後の進捗は保つ。失敗表示で再取込を誘導しない。
                    useProjectStore.getState().setActiveImportTask({
                        ...lastObservedTask,
                        statusUnavailable: true,
                        stalledSince: Date.now() - lastChangeAt > STALL_MS ? lastChangeAt : null,
                    });
                    return;
                }
                // 別タスクへ切り替えた後の遅延応答で新しい監視を止めない。
                if (generation !== watcherGeneration) return;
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
                lastObservedTask = {
                    taskId: ctx.taskId, projectId: ctx.projectId, floorId: ctx.floorId, readingV2Pilot: ctx.readingV2Pilot,
                    startedAt, status: task.status, lastResult: task.result ?? null,
                    stalledSince: stalled ? lastChangeAt : null,
                };
                useProjectStore.getState().setActiveImportTask(lastObservedTask);

                if (task.status === 'COMPLETED' || task.status === 'FAILED') {
                    stopTimer();
                    sessionStorage.removeItem(SESSION_KEY);
                    await finish(task, ctx);
                }
            } finally {
                polling = false;
            }
        }, POLL_MS);
    },

    /** 実行中タスクの中止（ベストエフォート） */
    async cancel(taskId: string) {
        try {
            await spatialCalcApi.cancelTask(taskId);
            // 終了検知はポーリング側が拾う（status=FAILED + cancelled）
        } catch (e: any) {
            notifyApiError(e, { fallback: '中止リクエストに失敗しました' });
        }
    },

    /** リロード後の追跡復帰（プロジェクトページの mount で呼ぶ）

    S10（2026-08-07）: sessionStorage は「同じタブ」の速い経路にすぎない。
    別タブ・別ブラウザ・別PCでは空になり、走行中の取込が見えず中止にも
    到達できなかった。projectId があればサーバの走行中タスク一覧
    （background_tasks の事実）へフォールバックして進捗カードを復帰する。 */
    async resume(projectId?: string) {
        if (timer) return; // 既に追跡中
        try {
            const raw = sessionStorage.getItem(SESSION_KEY);
            if (raw) {
                const saved = JSON.parse(raw);
                if (saved?.taskId && saved?.projectId) {
                    this.start({
                        taskId: saved.taskId, projectId: saved.projectId,
                        floorId: saved.floorId ?? null, startedAt: saved.startedAt, readingV2Pilot: saved.readingV2Pilot === true,
                    });
                    return;
                }
            }
        } catch { /* 壊れた保存値は無視（サーバ照会へ進む） */ }

        if (!projectId) return;
        try {
            const { calculationApi } = await import('@/services/api');
            const data = await calculationApi.listActiveTasks(projectId);
            // この watcher が扱うのは取込系のみ（積算は Sidebar の実行UIが追跡する）
            const target = (data.tasks ?? []).find(t =>
                t.kind === 'import' || t.kind === 'import_batch' || t.kind === 'classify');
            if (target) {
                this.start({
                    taskId: target.id, projectId,
                    floorId: null,
                    startedAt: Date.parse(target.created_at) || Date.now(),
                });
            }
        } catch { /* 照会失敗は致命的でない（従来どおり手動で再実行できる） */ }
    },
};
