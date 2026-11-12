/**
 * 見落としの疑い（2026-11-12・計画の追記 9）
 *
 * ソフトが正解を見ずに見つけた、読めていない・足りない所（見張り）を 1 画面で見せ、人が答える。
 * - 左: 答えが要る疑い（不足の見込みの大きい順）→ 推奨で進めたもの・知らせ → 答えたもの。選択肢を押すと保存する
 * - 右: 確かめた項目の一覧（見張りごとに「問題なし／疑い／対象外」）と、見込みの合計
 * - 答えは面積を変えない（要再計算の印は立たない）。「別途」「除外」の答えは帳票の見積条件に刷られる
 * - 部材や図面が変わって疑いの中身が変わっていたら、サーバーが 409 で断る。読み直して答え直す
 * - 承認（確定）済みの案件は見るだけ
 *
 * 開くのは積算準備のチップと次の一手（見落としの疑いの項目）。開閉はストアが持つ。
 */
'use client';

import React, { useCallback, useEffect, useId, useRef, useState } from 'react';
import { toast } from 'sonner';
import { formatApiError } from '@/constants/errorMessages';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';
import { spatialCalcApi, watchApi, type WatchCheck, type WatchResult, type WatchSuspicion } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';

export const ANSWER_SAVED = '答えを保存しました（面積は変わりません）';
export const WORDS_READ = '図面の文字を読みました（見落としの疑いを読み直しました）';
export const WORDS_STILL_READING = 'まだ図面の文字を読んでいます。しばらくしてから見落としの疑いを開き直してください';
const POLL_MS = 2000;
const POLL_LIMIT = 300; // 10 分（大きな図面一式でも数分で終わる）

const STATE_LABELS: Record<WatchSuspicion['state'], string> = {
    unanswered: '未回答', stale: '答え直し（部材や図面が変わりました）', auto: '推奨で進めた', notified: '知らせ',
    answered: '答えた',
};
const RESULT_LABELS: Record<WatchCheck['result'], string> = { ok: '問題なし', suspect: '疑い', skipped: '対象外' };

function amountText(row: { low_m2: number | null; high_m2: number | null }): string {
    if (row.high_m2 === null) return '量は不明';
    const format = (value: number) => Math.round(value).toLocaleString('ja-JP');
    return `見込み 約 ${format(row.low_m2 ?? 0)}〜${format(row.high_m2)}㎡`;
}

function statusOf(error: unknown): number | undefined {
    return (error as { response?: { status?: number } } | null | undefined)?.response?.status;
}

function codeOf(error: unknown): string | undefined {
    return (error as { response?: { data?: { error?: { code?: string } } } } | null | undefined)?.response?.data?.error?.code;
}

export const WatchDialog: React.FC = () => {
    const open = useProjectStore(s => s.watchOpen);
    const projectId = useProjectStore(s => s.currentProject?.id);
    if (!open || !projectId) return null;
    // 案件が変わったら作り直す（前の案件の読み込みや入力を持ち越さない）
    return <WatchDialogBody key={projectId} projectId={projectId} />;
};

function WatchDialogBody({ projectId }: { projectId: string }) {
    const raw = useProjectStore(s => s.currentProject?.settings) as Record<string, unknown> | undefined;
    const setOpen = useProjectStore(s => s.setWatchOpen);
    const bumpReadiness = useProjectStore(s => s.bumpReadiness);
    const [data, setData] = useState<WatchResult | null>(null);
    const [loading, setLoading] = useState(true);
    const [busyKey, setBusyKey] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [refused, setRefused] = useState(false);
    const [reasons, setReasons] = useState<Record<string, string>>({});
    const mounted = useRef(true);
    useEffect(() => () => { mounted.current = false; }, []);
    const close = useCallback(() => setOpen(false), [setOpen]);
    useEscapeToClose(close, busyKey === null);
    const dialogRef = useRef<HTMLDivElement | null>(null);
    useEffect(() => { dialogRef.current?.focus(); }, []);

    const load = useCallback(async () => {
        try {
            const result = await watchApi.get(projectId);
            if (mounted.current) { setData(result); setError(null); }
        } catch (e) {
            if (mounted.current) setError(formatApiError(e, '見落としの疑いを読めませんでした'));
        } finally {
            if (mounted.current) setLoading(false);
        }
    }, [projectId]);
    useEffect(() => { void load(); }, [load]);

    const approved = raw?.status === 'approved';
    const readOnly = approved || refused;
    const [reading, setReading] = useState(false);

    // 図面の文字を読む（AI を使わない・費用 0）。処理担当が読み終えたら、見張りを読み直す
    const readWords = async () => {
        if (readOnly || reading) return;
        setReading(true);
        setError(null);
        try {
            const { task_id: taskId } = await watchApi.readWords(projectId);
            let finished = false;
            for (let i = 0; i < POLL_LIMIT && mounted.current; i += 1) {
                await new Promise(resolve => setTimeout(resolve, POLL_MS));
                const task = await spatialCalcApi.getTaskStatus(taskId);
                if (task.status === 'COMPLETED' || task.status === 'FAILED') {
                    if (task.status === 'FAILED') throw new Error(task.error || '図面の文字を読めませんでした');
                    finished = true;
                    break;
                }
            }
            if (!mounted.current) return;
            await load();
            if (!finished) {
                // 待つ時間を過ぎてもまだ読んでいる（大きな図面・処理担当の混み具合）。終わったとは言わない
                setError(WORDS_STILL_READING);
                return;
            }
            bumpReadiness();
            toast.success(WORDS_READ);
        } catch (e) {
            if (mounted.current) setError(formatApiError(e, '図面の文字を読めませんでした'));
        } finally {
            if (mounted.current) setReading(false);
        }
    };

    const answer = async (row: WatchSuspicion, value: string | null) => {
        if (readOnly || busyKey) return;
        setBusyKey(row.key);
        setError(null);
        try {
            const result = await watchApi.answer(projectId, [{
                key: row.key, answer: value, reason: (reasons[row.key] ?? '').trim(), fingerprint: row.fingerprint,
            }]);
            if (!mounted.current) return;
            setData(result);
            bumpReadiness();
            toast.success(value === null ? '答えを外しました' : ANSWER_SAVED);
        } catch (e) {
            if (!mounted.current) return;
            const message = formatApiError(e, '答えを保存できませんでした');
            if (statusOf(e) === 409) {
                // 部材や図面が変わって疑いの中身が変わった（WATCH_CHANGED）か、承認済み。どちらも読み直して見せる
                if (codeOf(e) !== 'WATCH_CHANGED') setRefused(true);
                await load();
            }
            // 読み直しの後に出す（読み直しが知らせを消さないように）
            if (mounted.current) setError(message);
        } finally {
            if (mounted.current) setBusyKey(null);
        }
    };

    const titleId = useId();
    const rows = data?.suspicions ?? [];
    const asking = rows.filter(r => r.state === 'unanswered' || r.state === 'stale');
    const proceeded = rows.filter(r => r.state === 'auto' || r.state === 'notified');
    const answered = rows.filter(r => r.state === 'answered');
    const totals = data?.totals;

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
            <div
                ref={dialogRef}
                role="dialog"
                aria-modal="true"
                aria-labelledby={titleId}
                tabIndex={-1}
                data-testid="watch-dialog"
                className="flex h-[90vh] w-full max-w-7xl flex-col rounded-lg border border-gray-700 bg-gray-900 text-gray-100 shadow-2xl outline-none"
            >
                <header className="flex items-start gap-3 border-b border-gray-700 px-5 py-3">
                    <div className="min-w-0 flex-1">
                        <h2 id={titleId} className="text-base font-bold">見落としの疑い</h2>
                        <p className="mt-0.5 text-xs leading-relaxed text-gray-300">
                            ソフトが正解を見ずに、読めていない・足りない所を探した結果です（AI は使っていません）。
                            部材を足すか、答えてください。答えは面積を変えません。「別途」「除外」は帳票の見積条件に刷られます。
                        </p>
                    </div>
                    <button type="button" onClick={close} disabled={busyKey !== null} aria-label="見落としの疑いを閉じる"
                        className="px-1 text-gray-400 hover:text-gray-100 disabled:opacity-40">✕</button>
                </header>
                {readOnly && (
                    <p role="note" className="border-b border-gray-700 bg-amber-950/40 px-5 py-2 text-xs text-amber-200">
                        この案件は承認（確定）済みのため、答えは変えられません。変えるには先に承認を取り消してください。
                    </p>
                )}
                <div className="grid min-h-0 flex-1 grid-cols-[minmax(0,3fr)_minmax(0,2fr)] divide-x divide-gray-800">
                    <section aria-label="疑いの一覧" className="min-h-0 overflow-y-auto px-5 py-3" data-testid="watch-suspicions">
                        {loading && <p className="text-sm text-gray-300">読み込んでいます…</p>}
                        {!loading && rows.length === 0 && !error && (
                            <p className="text-sm text-emerald-300">見落としの疑いはありません。</p>
                        )}
                        {asking.length > 0 && <h3 className="mb-2 text-sm font-bold">答えが要る疑い（不足の見込みの大きい順）</h3>}
                        {asking.map(row => (
                            <SuspicionCard key={row.key} row={row} reason={reasons[row.key] ?? ''} readOnly={readOnly}
                                busy={busyKey !== null} onReason={text => setReasons(cur => ({ ...cur, [row.key]: text }))}
                                onAnswer={value => void answer(row, value)} />
                        ))}
                        {proceeded.length > 0 && <h3 className="mb-2 mt-4 text-sm font-bold">推奨で進めたもの・知らせ（あとで直せます）</h3>}
                        {proceeded.map(row => (
                            <SuspicionCard key={row.key} row={row} reason={reasons[row.key] ?? ''} readOnly={readOnly}
                                busy={busyKey !== null} onReason={text => setReasons(cur => ({ ...cur, [row.key]: text }))}
                                onAnswer={value => void answer(row, value)} />
                        ))}
                        {answered.length > 0 && <h3 className="mb-2 mt-4 text-sm font-bold">答えたもの</h3>}
                        {answered.map(row => (
                            <SuspicionCard key={row.key} row={row} reason={reasons[row.key] ?? ''} readOnly={readOnly}
                                busy={busyKey !== null} onReason={text => setReasons(cur => ({ ...cur, [row.key]: text }))}
                                onAnswer={value => void answer(row, value)} />
                        ))}
                    </section>
                    <section aria-label="確かめた項目" className="min-h-0 overflow-y-auto px-5 py-3" data-testid="watch-checks">
                        {totals && (
                            <div className="mb-3 rounded border border-gray-700 bg-black/20 p-2 text-xs leading-relaxed">
                                <p>ソフトが自分で見つけた不足の見込み: 約 {Math.round(totals.flagged_low_m2).toLocaleString('ja-JP')}〜
                                    {Math.round(totals.flagged_high_m2).toLocaleString('ja-JP')}㎡（{totals.count} 件
                                    {totals.unknown ? `・量の分からない疑い ${totals.unknown} 件` : ''}）</p>
                                <p className={totals.unresolved ? 'text-amber-200' : 'text-emerald-300'}>
                                    片付いていない分: {totals.unresolved} 件
                                    {totals.unresolved ? `・約 ${Math.round(totals.unresolved_low_m2).toLocaleString('ja-JP')}〜${Math.round(totals.unresolved_high_m2).toLocaleString('ja-JP')}㎡` : ''}
                                    （帳票は {totals.unresolved ? '未確定' : '見張りの分は確定'}）
                                </p>
                            </div>
                        )}
                        {data?.words && data.words.drawings > 0 && (
                            <div className="mb-3 flex items-center gap-2 rounded border border-gray-700 bg-black/20 p-2 text-xs"
                                data-testid="watch-words">
                                <p className="min-w-0 flex-1 leading-snug">
                                    図面の文字の手がかり: 読んだ図面 {data.words.read} 件
                                    {data.words.unread ? `・未読 ${data.words.unread} 件` : ''}
                                    {data.words.failed ? `・読めなかった図面 ${data.words.failed} 件` : ''}
                                    {data.words.unreadable_pages ? `・文字の無い頁 ${data.words.unreadable_pages} 頁` : ''}
                                </p>
                                {(data.words.unread > 0 || data.words.failed > 0) && (
                                    <button type="button" onClick={() => void readWords()} disabled={readOnly || reading || busyKey !== null}
                                        className="shrink-0 rounded border border-sky-700 bg-sky-950/50 px-2 py-1 text-sky-100 hover:bg-sky-900 disabled:opacity-50">
                                        {reading ? '読んでいます…' : '図面の文字を読む（AI は使いません）'}
                                    </button>
                                )}
                            </div>
                        )}
                        <h3 className="mb-2 text-sm font-bold">確かめた項目</h3>
                        <ul className="space-y-1.5">
                            {(data?.checks ?? []).map((check, index) => (
                                <li key={`${check.watch}-${check.target}-${index}`}
                                    className={`rounded border p-2 text-xs ${check.result === 'suspect' ? 'border-amber-800/60 bg-amber-950/30'
                                        : 'border-gray-800'}`}>
                                    <div className="flex flex-wrap items-baseline gap-x-2">
                                        <span className="font-bold">{check.label}</span>
                                        <span className="text-gray-300">{check.target}</span>
                                        <span className={check.result === 'suspect' ? 'text-amber-300' : check.result === 'ok'
                                            ? 'text-emerald-300' : 'text-gray-400'}>{RESULT_LABELS[check.result]}</span>
                                    </div>
                                    <p className="mt-0.5 leading-snug text-gray-300">{check.detail}</p>
                                </li>
                            ))}
                        </ul>
                    </section>
                </div>
                <footer className="flex items-center gap-3 border-t border-gray-700 px-5 py-3">
                    <div className="min-w-0 flex-1 text-xs">
                        {error && <p role="alert" className="text-red-300">{error}</p>}
                    </div>
                    <button type="button" onClick={close} disabled={busyKey !== null}
                        className="rounded bg-gray-800 px-3 py-1.5 text-xs text-gray-200 hover:bg-gray-700 disabled:opacity-40">
                        閉じる
                    </button>
                </footer>
            </div>
        </div>
    );
}

function SuspicionCard({ row, reason, readOnly, busy, onReason, onAnswer }: {
    row: WatchSuspicion; reason: string; readOnly: boolean; busy: boolean;
    onReason: (text: string) => void; onAnswer: (value: string | null) => void;
}) {
    const disabled = readOnly || busy;
    return (
        <article className={`mb-3 rounded border p-3 text-xs ${row.resolved ? 'border-gray-700' : 'border-amber-800/60 bg-amber-950/20'}`}
            data-testid="watch-suspicion" data-key={row.key}>
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <h4 className="text-sm font-bold">{row.title}</h4>
                <span className="font-bold text-amber-200">{amountText(row)}</span>
                <span className="text-gray-300">{STATE_LABELS[row.state]}</span>
                {row.convention !== null && <span className="text-gray-400">描き方 {row.convention}</span>}
            </div>
            <p className="mt-1 leading-snug text-gray-300">{row.evidence}</p>
            {row.question && <p className="mt-1 leading-snug text-gray-100">{row.question}</p>}
            <div className="mt-2 flex flex-wrap items-center gap-1.5">
                {row.options.map(option => {
                    const chosen = row.chosen === option.value;
                    return (
                        <button key={option.value} type="button" disabled={disabled} onClick={() => onAnswer(option.value)}
                            aria-pressed={chosen}
                            className={`rounded border px-2 py-1 text-left disabled:cursor-not-allowed disabled:opacity-50
                                ${chosen ? 'border-amber-400 bg-amber-400/15 text-gray-50' : 'border-gray-600 text-gray-100 hover:bg-gray-800'}`}>
                            {option.label}
                            {option.value === row.recommended && (
                                <span className="ml-1 rounded border border-emerald-700 bg-emerald-950/60 px-1 text-[10px] text-emerald-200">推奨</span>
                            )}
                        </button>
                    );
                })}
                {row.state === 'answered' && (
                    <button type="button" disabled={disabled} onClick={() => onAnswer(null)}
                        className="rounded px-2 py-1 text-gray-400 underline hover:text-gray-100 disabled:opacity-50">答えを外す</button>
                )}
            </div>
            <label className="mt-2 flex items-center gap-2 text-gray-300">
                <span className="shrink-0">理由（任意）</span>
                <input type="text" value={reason} maxLength={500} disabled={disabled}
                    placeholder={row.answer?.reason || '例: 意匠図は別工事'}
                    onChange={event => onReason(event.target.value)}
                    className="min-w-0 flex-1 rounded border border-gray-700 bg-black/30 px-2 py-1 text-gray-100" />
            </label>
        </article>
    );
}
