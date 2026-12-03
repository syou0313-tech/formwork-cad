/**
 * AI取込の進捗カード（WS-C・2026-07-30）
 *
 * background_tasks.result の中間更新（phase/progress/message）を横並びステップバーで表示。
 * - タイムアウトなし。5分間更新なしは stall 警告（中止するかは人間が決める）
 * - パネルを閉じても右下に浮かせて追跡が続く（store 駆動・importTaskWatcher が書く）
 * - 一括取込（WS-E）の頁チップ（3/8頁目）にも対応
 */
'use client';

import React, { useEffect, useState } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { importTaskWatcher } from '@/services/importTaskWatcher';

// phase → ステップ位置（バックエンド task_progress の段階マップと対応）
const STEPS: Array<{ key: string; label: string; phases: string[] }> = [
    { key: 'prep', label: '準備', phases: ['START', 'PREPROCESS'] },
    { key: 'ai', label: 'AI読み取り', phases: ['AI_EXTRACT', 'CLASSIFY'] },
    { key: 'check', label: '検証', phases: ['VALIDATE', 'SCHEDULE_MATCH'] },
    { key: 'place', label: '配置', phases: ['REGISTER', 'RESOLVE', 'PAGE_IMPORT'] },
    { key: 'calc', label: '立体計算', phases: ['CALC'] },
    { key: 'done', label: '完了', phases: ['DONE'] },
];

function stepIndexOf(phase: string | undefined, progress: number): number {
    if (!phase) return progress >= 100 ? STEPS.length - 1 : 0;
    const idx = STEPS.findIndex(s => s.phases.includes(phase));
    if (idx >= 0) return idx;
    return progress >= 100 ? STEPS.length - 1 : 0;
}

function formatElapsed(startedAt: number, now: number): string {
    const sec = Math.max(0, Math.floor((now - startedAt) / 1000));
    const mm = String(Math.floor(sec / 60)).padStart(2, '0');
    const ss = String(sec % 60).padStart(2, '0');
    return `${mm}:${ss}`;
}

export const ImportProgressCard: React.FC<{ floating?: boolean }> = ({ floating = false }) => {
    const task = useProjectStore(s => s.activeImportTask);
    const [now, setNow] = useState(() => Date.now());
    useEffect(() => {
        const t = setInterval(() => setNow(Date.now()), 1000);
        return () => clearInterval(t);
    }, []);

    if (!task) return null;

    const r = task.lastResult ?? {};
    const progress = r.progress ?? 0;
    const finished = task.status === 'COMPLETED' || task.status === 'FAILED';
    const failed = task.status === 'FAILED';
    const steps = task.readingV2Pilot
        ? [{ key: 'read', label: '図面を確認' }, { key: 'saved', label: '候補を保存' }]
        : STEPS;
    const currentStep = task.readingV2Pilot
        ? (task.status === 'COMPLETED' ? 1 : 0)
        : finished ? STEPS.length - 1 : stepIndexOf(r.phase, progress);
    const stalled = !finished && !task.statusUnavailable && task.stalledSince !== null;

    return (
        <div className={
            floating
                ? 'fixed bottom-4 right-4 w-[520px] max-w-[90vw] bg-gray-900/95 border border-gray-700 shadow-2xl rounded-lg p-4 text-white z-50'
                : 'w-full bg-gray-800/70 border border-gray-700 rounded-lg p-4 text-white'
        }>
            {/* ステップバー（横並び） */}
            <div className="flex items-center gap-1 mb-2">
                {steps.map((s, i) => {
                    const state = failed && i >= currentStep ? 'failed'
                        : i < currentStep ? 'done'
                        : i === currentStep ? (finished ? 'done' : 'active')
                        : 'todo';
                    return (
                        <React.Fragment key={s.key}>
                            {i > 0 && <div className={`h-px flex-1 ${i <= currentStep ? 'bg-indigo-400' : 'bg-gray-600'}`} />}
                            <div className="flex items-center gap-1 shrink-0" title={s.label}>
                                <span className={`inline-flex items-center justify-center w-4 h-4 rounded-full text-[10px]
                                    ${state === 'done' ? 'bg-emerald-500 text-black'
                                    : state === 'active' ? 'bg-indigo-500 animate-pulse'
                                    : state === 'failed' ? 'bg-red-600'
                                    : 'bg-gray-600'}`}>
                                    {state === 'done' ? '✓' : state === 'failed' ? '✕' : ''}
                                </span>
                                <span className={`text-[11px] ${state === 'active' ? 'text-indigo-300 font-bold' : 'text-gray-400'}`}>
                                    {s.label}
                                </span>
                            </div>
                        </React.Fragment>
                    );
                })}
            </div>

            {/* 進捗と経過時間 */}
            <div className="flex items-center gap-3 text-xs">
                <div className="flex-1 h-1.5 bg-gray-700 rounded overflow-hidden">
                    <div
                        className={`h-full transition-all ${failed ? 'bg-red-500' : 'bg-indigo-500'}`}
                        style={{ width: `${Math.min(100, Math.max(2, progress))}%` }}
                    />
                </div>
                <span className="text-gray-400 tabular-nums shrink-0">経過 {formatElapsed(task.startedAt, now)}</span>
                {r.total_pages ? (
                    <span className="text-gray-400 shrink-0">{r.current_page ?? '-'} / {r.total_pages} 頁</span>
                ) : null}
            </div>

            {/* メッセージ */}
            <div className={`mt-1.5 text-xs ${failed ? 'text-red-300' : 'text-gray-300'}`}>
                {r.message ?? '待機中…'}
            </div>

            {/* 頁チップ（一括取込・WS-E） */}
            {r.pages && r.pages.length > 0 && (
                <div className="mt-2 flex flex-wrap gap-1">
                    {r.pages.map(p => (
                        <span key={p.page}
                            title={p.stop_reason === 'cost_limit' ? `p${p.page}：AIの費用の上限で止めました` : `p${p.page} ${p.role}`}
                            className={`px-1.5 py-0.5 rounded text-[10px] border
                                ${p.status === 'done' ? 'border-emerald-600 text-emerald-300'
                                : p.stop_reason === 'cost_limit' ? 'border-amber-500 text-amber-200'
                                : p.status === 'rejected' || p.status === 'failed' ? 'border-red-600 text-red-300'
                                : p.status === 'running' ? 'border-indigo-500 text-indigo-300 animate-pulse'
                                : 'border-gray-600 text-gray-400'}`}>
                            p{p.page} {p.status === 'done' ? `✓${p.members_created ?? p.saved ?? ''}` :
                                p.stop_reason === 'cost_limit' ? '費用の上限で停止'
                                : p.status === 'rejected' || p.status === 'failed' ? '✕' : ''}
                        </span>
                    ))}
                </div>
            )}

            {/* AI状況メモ（429待機・モデル切替の実況・2026-08-06 S5）。
                stall警告とは別枠＝「止まっている」でなく「なぜ待っているか」の行 */}
            {r.ai_note && !finished && (
                <div className="mt-2 p-2 rounded border border-amber-600/40 bg-amber-900/10 text-xs text-amber-200">
                    ⏳ {r.ai_note}
                </div>
            )}

            {/* 終わった取込の「確認が必要な点」（2026-11-11）。それまでは件数と先頭の 1 件が通知に出るだけで、
                伏図の柱・壁を下の階へ登録した・立体計算できなかった部材がある、などを後から読めなかった */}
            {finished && r.warnings && r.warnings.length > 0 && (
                <div role="region" aria-label="確認が必要な点"
                    className="mt-2 max-h-32 overflow-auto rounded border border-amber-600/40 bg-amber-900/10 p-2 text-xs text-amber-100">
                    <div className="font-semibold text-amber-300">確認が必要な点（{r.warnings.length} 件）</div>
                    <ul className="mt-1 space-y-1">
                        {r.warnings.map((w, i) => (
                            <li key={`${w.code}-${w.page ?? 'all'}-${i}`}>
                                {w.page ? <span className="text-amber-300">p{w.page}: </span> : null}{w.message}
                            </li>
                        ))}
                    </ul>
                </div>
            )}

            {task.statusUnavailable && !finished && (
                <div role="status" className="mt-2 p-2 rounded border border-amber-600/60 bg-amber-900/20 text-xs text-amber-300">
                    進捗を確認できません。接続が戻ると自動で確認します。
                    処理が続いている可能性があるため、同じ図面を再取込しないでください。
                    接続が戻らない場合はログイン状態と通信環境を確認してください。
                </div>
            )}

            {/* stall 警告（タイムアウトの代替。失敗扱いにせず人間が判断する） */}
            {stalled && (
                <div className="mt-2 p-2 rounded border border-amber-600/60 bg-amber-900/20 text-xs text-amber-300">
                    ⚠ 進捗が5分間更新されていません。処理が詰まっている可能性があります。
                </div>
            )}

            {/* 操作 */}
            {!finished && (
                <div className="mt-2 flex justify-end">
                    <button
                        onClick={() => importTaskWatcher.cancel(task.taskId)}
                        className="px-2.5 py-1 text-xs rounded border border-red-700 text-red-300 hover:bg-red-900/30"
                    >
                        中止する
                    </button>
                </div>
            )}
        </div>
    );
};
