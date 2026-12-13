'use client';

import { useEffect, useRef, useState } from 'react';
import { formatApiError } from '@/constants/errorMessages';
import { apiErrorStatus } from '@/services/api';
import { readingV2ViewApi, type AnswerFields, type ReadingVersion, type RerunState } from './readingV2ViewApi';
import { stageLabel } from './QuestionList';

const MAX_FAILURES = 3;
type Note = { 番号: string; 答え?: string | AnswerFields; 理由: string | null };

// 一欄の文字はそのまま、欄の答え（選んだ・理由・文字）は「・」でつなぐ
const answerText = (answer: string | AnswerFields) => typeof answer === 'string' ? answer
    : Object.values(answer).filter(Boolean).join('・');
type Refusal = { 理由?: unknown; 直せなかった答え?: unknown; 流し直し?: unknown };

// 流し直しを断った時の本文（{理由, 直せなかった答え, 流し直し}）を読む。形が違えば共通の文言にする
function refusalOf(e: unknown): { message: string; notes: Note[]; state?: RerunState } {
    const data = (e as { response?: { data?: { error?: { details?: unknown }; detail?: unknown } } } | null)?.response?.data;
    const detail = data?.error?.details ?? data?.detail;
    if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
        const body = detail as Refusal;
        return {
            message: typeof body.理由 === 'string' ? body.理由 : formatApiError(e, '流し直しを始められませんでした'),
            notes: Array.isArray(body.直せなかった答え) ? body.直せなかった答え as Note[] : [],
            state: body.流し直し && typeof body.流し直し === 'object' ? body.流し直し as RerunState : undefined,
        };
    }
    return { message: formatApiError(e, '流し直しを始められませんでした'), notes: [] };
}

function NoteList({ title, notes }: { title: string; notes?: Note[] }) {
    if (!notes?.length) return null;
    return <details open>
        <summary>{title} {notes.length.toLocaleString('ja-JP')} 件</summary>
        <ul>{notes.map(n => <li key={n.番号}>{n.番号}{n.答え != null && `（答え: ${answerText(n.答え)}）`}{n.理由 && ` — ${n.理由}`}</li>)}</ul>
    </details>;
}

function Outcome({ state }: { state: RerunState }) {
    const result = state.結果;
    if (state.状態 === '失敗') return <div role="alert">
        <p>流し直しに失敗しました: {state.理由 ?? '理由が記録されていません'}。表示しているのは前のまとめのままです。</p>
        {!!state['AI の答えが無い問い']?.length && <p>AI の答えが無い問い: {state['AI の答えが無い問い'].join('、')}</p>}
        <NoteList title="通しの形に直せなかった答え" notes={state.直せなかった答え} />
    </div>;
    if (state.状態 !== '済' || !result) return null;
    const fresh = result.前の一覧に無かった問い;
    return <div role="status" aria-label="流し直しの結果">
        <p>流し直しが終わりました（版 {result.前の版} → {result.新しい版}）。
            回答待ち {result.開いている問い.前 ?? '不明'} → {result.開いている問い.後 ?? '不明'} 件{result.管理者宛ての問い && `（うち一覧の管理者宛て ${result.管理者宛ての問い.前} → ${result.管理者宛ての問い.後} 件）`}、
            閉じた問い {result.閉じた問い.length} 件、
            前の一覧に無かった問い {fresh.件数} 件{!!fresh.うち管理者宛て && `（うち管理者宛て ${fresh.うち管理者宛て} 件）`}{fresh.前の一覧が上限で切れていた && '（前の一覧は上限で切れていたため、前からあった問いを含みます）'}。</p>
        <NoteList title="受けられず開いたままの答え" notes={result.開いたままの答え} />
        <NoteList title="直した内容の確認待ち" notes={result.確認待ちの答え} />
        <NoteList title="閉じたか確かめられない答え" notes={result.確かめられない答え} />
    </div>;
}

/** 保存済みの答えで流し直す。流し直し中は状態を読み直し、終わったら onDone で新しいまとめを読み直させる */
export function RerunPanel({ projectId, onDone, onRunning, onStale, version, disabled, pollMs = 5000 }: {
    projectId: string; onDone: () => void; onRunning?: (running: boolean) => void; onStale?: () => void;
    version?: ReadingVersion; disabled?: boolean; pollMs?: number;
}) {
    const [state, setState] = useState<RerunState | null>(null);
    const [error, setError] = useState('');
    const [notes, setNotes] = useState<Note[]>([]);
    const [starting, setStarting] = useState(false);
    const done = useRef(onDone);
    useEffect(() => { done.current = onDone; }, [onDone]);
    const running = state?.状態 === '流し直し中';
    const source = state?.流し直しの元;
    const unusable = source != null && !source.使える;

    useEffect(() => {
        let active = true;
        readingV2ViewApi.getRerun(projectId).then(value => { if (active) setState(value); })
            .catch(e => { if (active) setError(formatApiError(e, '流し直しの状態を読めませんでした')); });
        return () => { active = false; };
    }, [projectId]);

    useEffect(() => { onRunning?.(starting || running); }, [starting, running, onRunning]);

    // 流し直し中だけ状態を読み直す（前の読み直しが返ってから次を待つ）。「済」に変わった時に新しいまとめを読み直させる
    useEffect(() => {
        if (!running) return;
        let active = true;
        let timer: ReturnType<typeof setTimeout>;
        let failures = 0;
        const wait = () => {
            timer = setTimeout(async () => {
                try {
                    const value = await readingV2ViewApi.getRerun(projectId);
                    if (!active) return;
                    failures = 0;
                    setError('');
                    setState(value);
                    if (value.状態 === '済') done.current();
                    else if (value.状態 === '流し直し中') wait();
                } catch (e) {
                    if (!active) return;
                    failures += 1;
                    const reason = formatApiError(e, '流し直しの状態を読めませんでした');
                    if (failures < MAX_FAILURES) { setError(reason); wait(); return; }
                    setError(`${reason}　状態を ${MAX_FAILURES} 回続けて読めなかったため、読み直しを止めました。画面を開き直して確かめてください`);
                }
            }, pollMs);
        };
        wait();
        return () => { active = false; clearTimeout(timer); };
    }, [running, projectId, pollMs]);

    const start = async () => {
        setStarting(true);
        setError('');
        setNotes([]);
        try {
            const value = await (version ? readingV2ViewApi.startRerun(projectId, version) : readingV2ViewApi.startRerun(projectId));
            setState(value);
            if (value.状態 === '済') done.current();
        } catch (e) {
            const refusal = refusalOf(e);
            setError(refusal.message);
            setNotes(refusal.notes);
            if (refusal.state) setState(refusal.state);
            else if (version && apiErrorStatus(e) === 409) onStale?.();
        } finally { setStarting(false); }
    };

    return <section aria-label="流し直し">
        <button onClick={start} disabled={disabled || running || starting || unusable}>答えで流し直す</button>
        {unusable && !running && <p role="note">流し直せません: {source.理由 ?? '流し直しの元が見つかりません'}</p>}
        {running && <p role="status">流し直し中です{state?.流す段 && `（${stageLabel(state.流す段)}から）`}。終わると新しいまとめを読み直します。この間は答えを保存できません。</p>}
        {error && <div role="alert"><p>{error}</p><NoteList title="通しの形に直せなかった答え" notes={notes} /></div>}
        {state && <Outcome state={state} />}
    </section>;
}
