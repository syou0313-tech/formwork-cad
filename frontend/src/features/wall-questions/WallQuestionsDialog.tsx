/**
 * 壁の質問（C4・2026-11-21・優先表「壁の答えを画面から答えられるようにする」）
 *
 * 壁の区間（階・壁の通り・両端の通り）ごとに、壁の種類（全高・腰壁・垂壁・腰壁と垂壁）と高さを人が答える。
 * - 表は `GET /api/projects/{id}/wall-questions`（読むだけ）。答えは `PUT /api/projects/{id}/wall-answers` で送る
 * - 推奨の答えは軸組図の下書き（読取の候補・未確認）。人が「推奨を受ける」と押すまで答えにも計算にも入れない
 * - 答えが変わると要再計算になる（数量は再計算の後に変わる）。保存の後は表・積算準備・要再計算の印を読み直す
 * - 承認（確定）済みの案件は見るだけ
 *
 * 開くのはヘッダーの「その他」と、見落としの疑いの壁の答えの項目。開閉はストアが持つ。
 */
'use client';

import React, { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { toast } from 'sonner';
import { formatApiError } from '@/constants/errorMessages';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';
import { wallAnswersApi, type WallAnswerItem, type WallQuestionRow, type WallQuestions } from '@/services/api';
import { useProjectEditRestriction } from '@/hooks/useProjectEditRestriction';
import { useProjectStore } from '@/store/useProjectStore';
import {
    FILTER_LABELS, KIND_LABELS, KIND_ORDER, KOSHI_FROM_LABELS, NEEDS, NEEDS_LOOK, NOTHING_CHANGED, REMOVED_STALE, SAVED_STALE,
    SOURCE_LABELS, STATE_LABELS, acceptItem, acceptable, chunks, draftItem, filtered, floorsOf, initialDraft,
    removeItem, sectionText, shapeText, unmappedText, type WallAnswerDraft, type WallFilter,
} from './wallQuestionsModel';

function statusOf(error: unknown): number | undefined {
    return (error as { response?: { status?: number } } | null | undefined)?.response?.status;
}

export const WallQuestionsDialog: React.FC = () => {
    const open = useProjectStore(s => s.wallQuestionsOpen);
    const projectId = useProjectStore(s => s.currentProject?.id);
    if (!open || !projectId) return null;
    // 案件が変わったら作り直す（前の案件の読み込みや入力を持ち越さない）
    return <WallQuestionsBody key={projectId} projectId={projectId} />;
};

function WallQuestionsBody({ projectId }: { projectId: string }) {
    const raw = useProjectStore(s => s.currentProject?.settings) as Record<string, unknown> | undefined;
    const setOpen = useProjectStore(s => s.setWallQuestionsOpen);
    const bumpReadiness = useProjectStore(s => s.bumpReadiness);
    const refreshProjectStatus = useProjectStore(s => s.refreshProjectStatus);
    const [data, setData] = useState<WallQuestions | null>(null);
    const [loading, setLoading] = useState(true);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [refused, setRefused] = useState(false);
    const [filter, setFilter] = useState<WallFilter>('look');
    const [floorId, setFloorId] = useState<string | null>(null);
    const [editing, setEditing] = useState<string | null>(null);
    const mounted = useRef(true);
    useEffect(() => () => { mounted.current = false; }, []);
    const close = useCallback(() => setOpen(false), [setOpen]);
    useEscapeToClose(close, !busy);
    const dialogRef = useRef<HTMLDivElement | null>(null);
    useEffect(() => { dialogRef.current?.focus(); }, []);
    const titleId = useId();

    const load = useCallback(async () => {
        try {
            const result = await wallAnswersApi.questions(projectId);
            if (mounted.current) { setData(result); setError(null); }
        } catch (e) {
            if (mounted.current) setError(formatApiError(e, '壁の質問を読めませんでした'));
        } finally {
            if (mounted.current) setLoading(false);
        }
    }, [projectId]);
    useEffect(() => { void load(); }, [load]);

    const approved = raw?.status === 'approved' || refused;
    const { restriction, denyEdit } = useProjectEditRestriction();
    const readOnly = approved || !!restriction;
    const rows = useMemo(() => data?.rows ?? [], [data]);
    const floors = useMemo(() => floorsOf(rows), [rows]);
    const shown = useMemo(() => filtered(rows, filter, floorId), [rows, filter, floorId]);
    const bulk = useMemo(() => acceptable(shown), [shown]);

    /** 答えを送る（200 件ごと）。終わったら表・積算準備・要再計算の印を読み直す */
    const save = async (items: WallAnswerItem[], removing = false) => {
        if (readOnly || busy || items.length === 0) return false;
        setBusy(true);
        setError(null);
        let changed = 0;
        let sent = 0;
        let failure: string | null = null;
        try {
            for (const part of chunks(items)) {
                const result = await wallAnswersApi.put(projectId, part);
                changed += result.changed.length;
                sent += part.length;
            }
        } catch (e) {
            const message = formatApiError(e, '答えを保存できませんでした');
            if (statusOf(e) === 403) denyEdit();
            if (statusOf(e) === 409) setRefused(true);
            // 途中まで送れた分は保存されている（黙って無かったことにしない）
            failure = sent > 0 ? `${message}（先に送った ${sent} 区間は保存しました）` : message;
        }
        const ok = failure === null;
        if (!mounted.current) return ok;
        await load();
        // 読み直し（成功すると知らせを消す）の後に出す
        if (failure !== null && mounted.current) setError(failure);
        if (changed > 0) {
            bumpReadiness();
            void refreshProjectStatus();
        }
        if (ok) {
            if (changed === 0) toast.info(NOTHING_CHANGED);
            else toast.success(removing ? REMOVED_STALE : SAVED_STALE(changed));
            setEditing(null);
        }
        if (mounted.current) setBusy(false);
        return ok;
    };

    const acceptAll = () => {
        if (bulk.length === 0) return;
        const message = `推奨の答え ${bulk.length} 区間を受けます。軸組図の下書きをそのまま人の答えにします（要再計算になります）。`
            + '\n下書きは読取の候補です。気になる区間は、先に「直して答える」で直してください。よろしいですか？';
        if (!window.confirm(message)) return;
        void save(bulk.map(row => acceptItem(row)).filter((item): item is WallAnswerItem => item !== null));
    };

    const summary = data?.summary;
    const stateCounts = summary
        ? Object.entries(summary.by_state).filter(([, count]) => count > 0)
            .map(([state, count]) => `${STATE_LABELS[state as keyof typeof STATE_LABELS] ?? state} ${count}`)
        : [];

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-4">
            <div
                ref={dialogRef}
                role="dialog"
                aria-modal="true"
                aria-labelledby={titleId}
                tabIndex={-1}
                data-testid="wall-questions-dialog"
                className="flex h-[90vh] w-full max-w-7xl flex-col rounded-lg border border-gray-700 bg-gray-900 text-[13px] text-gray-100 shadow-2xl outline-none"
            >
                <header className="flex items-start gap-3 border-b border-gray-700 px-5 py-3">
                    <div className="min-w-0 flex-1">
                        <h2 id={titleId} className="text-base font-bold">壁の質問（区間ごと）</h2>
                        <p className="mt-0.5 leading-relaxed text-gray-300">
                            伏図の壁の帯と軸組図から、壁の区間ごとに「壁の種類」と「腰壁・垂壁の高さ」を聞きます。
                            推奨の答えは軸組図の下書き（図面の読取の候補・未確認）で、「推奨を受ける」を押すまで数量に入りません。
                            答えを変えると要再計算になり、再計算の後に壁の数量が変わります。
                        </p>
                    </div>
                    <button type="button" onClick={close} disabled={busy} aria-label="壁の質問を閉じる"
                        className="px-1 text-gray-400 hover:text-gray-100 disabled:opacity-40">✕</button>
                </header>
                {restriction && <p role="note" className="border-b border-gray-700 bg-amber-950/40 px-5 py-2 text-amber-200">{restriction}</p>}
                {approved && (
                    <p role="note" className="border-b border-gray-700 bg-amber-950/40 px-5 py-2 text-amber-200">
                        この案件は承認（確定）済みのため、答えは変えられません。
                        {!restriction && '変えるには先に承認を取り消してください。'}
                    </p>
                )}
                {summary && (
                    <div className="border-b border-gray-800 px-5 py-2 leading-relaxed" data-testid="wall-questions-summary">
                        <p>
                            区間 {summary.rows}・答えた {summary.answered}・推奨のある区間 {summary.recommended}
                            {summary.differs ? `・推奨と違う答え ${summary.differs}` : ''}
                            {stateCounts.length > 0 && <span className="text-gray-400">（{stateCounts.join('・')}）</span>}
                        </p>
                        {summary.pending_drawings > 0 && (
                            <p className="text-amber-200" data-testid="wall-questions-pending">
                                壁の帯の読み直しが要る図面 {summary.pending_drawings} 件。その図面から作った壁は前の読みのまま据え置いています
                                （見落としの疑いの「図面の文字を読む」で読み直せます）。
                            </p>
                        )}
                        {summary.elevation_pages === 0 && (
                            <p className="text-gray-400">軸組図の読みがありません（推奨の答えは付きません。区間ごとに答えてください）。</p>
                        )}
                        {(data?.unmapped_floors ?? []).length > 0 && (
                            <p className="text-amber-200" data-testid="wall-questions-unmapped">
                                軸組図の階が案件の階に当たらず、表に出していない区間:{' '}
                                {(data?.unmapped_floors ?? []).map(f => `${f.name} ${f.sections} 区間（${unmappedText(f.why)}）`).join('・')}
                                。階の名前をそろえると表に出ます。
                            </p>
                        )}
                    </div>
                )}
                <div className="flex flex-wrap items-center gap-2 border-b border-gray-800 px-5 py-2">
                    <div role="group" aria-label="絞り込み" className="flex gap-1">
                        {(Object.keys(FILTER_LABELS) as WallFilter[]).map(key => (
                            <button key={key} type="button" aria-pressed={filter === key} onClick={() => setFilter(key)}
                                className={`rounded border px-2 py-1 ${filter === key
                                    ? 'border-sky-500 bg-sky-900/60 text-white' : 'border-gray-600 text-gray-200 hover:bg-gray-800'}`}>
                                {FILTER_LABELS[key]}（{filtered(rows, key, floorId).length}）
                            </button>
                        ))}
                    </div>
                    <label className="flex items-center gap-1 text-gray-300">
                        階
                        <select value={floorId ?? ''} onChange={e => setFloorId(e.target.value || null)}
                            className="rounded border border-gray-600 bg-gray-800 px-1 py-1 text-gray-100" aria-label="階で絞る">
                            <option value="">全部の階</option>
                            {floors.map(f => <option key={f.id} value={f.id}>{f.name}（{f.count}）</option>)}
                        </select>
                    </label>
                    <div className="flex-1" />
                    <button type="button" onClick={acceptAll} disabled={readOnly || busy || bulk.length === 0}
                        data-testid="wall-accept-all"
                        className="rounded border border-emerald-700 bg-emerald-950/50 px-2 py-1 text-emerald-100 hover:bg-emerald-900 disabled:opacity-40">
                        表の推奨をまとめて受ける（{bulk.length} 区間）
                    </button>
                </div>
                {error && <p role="alert" className="border-b border-gray-800 px-5 py-2 text-red-300">{error}</p>}
                <section aria-label="壁の区間の一覧" className="min-h-0 flex-1 overflow-y-auto px-5 py-2">
                    {loading && <p className="text-gray-300">読み込んでいます…</p>}
                    {!loading && rows.length === 0 && !error && (
                        <p className="text-gray-300">聞く壁の区間はありません（伏図の壁の帯・軸組図の読み・答えのどれにも区間がありません）。</p>
                    )}
                    {!loading && rows.length > 0 && shown.length === 0 && (
                        <p className="text-emerald-300">この絞り込みに当たる区間はありません。</p>
                    )}
                    {shown.length > 0 && (
                        <table className="w-full border-collapse text-left" data-testid="wall-questions-table">
                            <thead className="sticky top-0 bg-gray-900 text-gray-400">
                                <tr>
                                    <th className="py-1 pr-2 font-normal">区間</th>
                                    <th className="py-1 pr-2 font-normal">出どころ</th>
                                    <th className="py-1 pr-2 font-normal">推奨の答え（軸組図の下書き）</th>
                                    <th className="py-1 pr-2 font-normal">人の答え</th>
                                    <th className="py-1 pr-2 font-normal">今の状態</th>
                                    <th className="py-1 font-normal">操作</th>
                                </tr>
                            </thead>
                            <tbody>
                                {shown.map(row => (
                                    <QuestionRow key={row.key} row={row} readOnly={readOnly} busy={busy}
                                        editing={editing === row.key}
                                        onEdit={() => setEditing(editing === row.key ? null : row.key)}
                                        onAccept={() => { const item = acceptItem(row); if (item) void save([item]); }}
                                        onRemove={() => void save([removeItem(row)], true)}
                                        onSave={item => save([item])} />
                                ))}
                            </tbody>
                        </table>
                    )}
                </section>
            </div>
        </div>
    );
}

function QuestionRow({ row, readOnly, busy, editing, onEdit, onAccept, onRemove, onSave }: {
    row: WallQuestionRow; readOnly: boolean; busy: boolean; editing: boolean;
    onEdit: () => void; onAccept: () => void; onRemove: () => void; onSave: (item: WallAnswerItem) => Promise<boolean>;
}) {
    const disabled = readOnly || busy;
    const look = NEEDS_LOOK.has(row.state);
    return (
        <>
            <tr className="border-t border-gray-800 align-top" data-testid="wall-question-row" data-key={row.key}>
                <td className="py-1.5 pr-2 font-bold whitespace-nowrap">{sectionText(row)}</td>
                <td className="py-1.5 pr-2 text-gray-300 whitespace-nowrap">{row.sources.map(s => SOURCE_LABELS[s]).join('・')}</td>
                <td className="py-1.5 pr-2" data-testid="wall-recommended">
                    {row.recommended ? (
                        <>
                            <span>{shapeText(row.recommended)}</span>
                            {row.recommended_from && (
                                <span className="ml-1 text-gray-400">（{row.recommended_from.pages.map(p => `${p} 頁`).join('・')}）</span>
                            )}
                        </>
                    ) : (
                        <span className="text-gray-400">{row.recommended_ask?.reason ?? '推奨なし'}</span>
                    )}
                </td>
                <td className="py-1.5 pr-2" data-testid="wall-answer">
                    {row.answer ? (
                        <>
                            <span>{shapeText(row.answer)}</span>
                            {row.differs && <span className="ml-1 rounded bg-amber-900/60 px-1 text-amber-100">推奨と違う</span>}
                            {row.answer.reason && <span className="block text-gray-400">理由: {row.answer.reason}</span>}
                        </>
                    ) : <span className="text-gray-500">—</span>}
                </td>
                <td className={`py-1.5 pr-2 ${look ? 'text-amber-200' : 'text-gray-300'}`} data-testid="wall-state">
                    {STATE_LABELS[row.state] ?? row.state}
                    {row.state_reason && <span className="block text-gray-400">{row.state_reason}</span>}
                </td>
                <td className="py-1.5">
                    <div className="flex flex-wrap gap-1">
                        {row.recommended && (row.answer === null || row.differs) && (
                            <button type="button" onClick={onAccept} disabled={disabled}
                                className="rounded border border-emerald-700 px-2 py-0.5 text-emerald-100 hover:bg-emerald-900 disabled:opacity-40">
                                推奨を受ける
                            </button>
                        )}
                        <button type="button" onClick={onEdit} disabled={disabled} aria-expanded={editing}
                            className="rounded border border-gray-600 px-2 py-0.5 text-gray-100 hover:bg-gray-800 disabled:opacity-40">
                            {editing ? '直すのをやめる' : (row.answer ? '答えを直す' : '直して答える')}
                        </button>
                        {row.answer && (
                            <button type="button" onClick={onRemove} disabled={disabled}
                                className="rounded border border-gray-600 px-2 py-0.5 text-gray-300 hover:bg-gray-800 disabled:opacity-40">
                                答えを外す
                            </button>
                        )}
                    </div>
                </td>
            </tr>
            {editing && (
                <tr className="bg-black/20">
                    <td colSpan={6} className="px-2 py-2">
                        <AnswerEditor row={row} disabled={disabled} onSave={onSave} onCancel={onEdit} />
                    </td>
                </tr>
            )}
        </>
    );
}

function AnswerEditor({ row, disabled, onSave, onCancel }: {
    row: WallQuestionRow; disabled: boolean; onSave: (item: WallAnswerItem) => Promise<boolean>; onCancel: () => void;
}) {
    const [draft, setDraft] = useState<WallAnswerDraft>(() => initialDraft(row));
    const [problem, setProblem] = useState<string | null>(null);
    const needs = NEEDS[draft.kind];
    const update = (patch: Partial<WallAnswerDraft>) => { setDraft(cur => ({ ...cur, ...patch })); setProblem(null); };
    const submit = async () => {
        const result = draftItem(row, draft);
        if ('error' in result) { setProblem(result.error); return; }
        await onSave(result.item);
    };
    return (
        <form className="flex flex-wrap items-end gap-3" data-testid="wall-answer-editor"
            onSubmit={e => { e.preventDefault(); void submit(); }}>
            <label className="flex flex-col gap-0.5">
                <span className="text-gray-400">壁の種類</span>
                <select value={draft.kind} disabled={disabled} aria-label="壁の種類"
                    onChange={e => update({ kind: e.target.value as WallAnswerDraft['kind'] })}
                    className="rounded border border-gray-600 bg-gray-800 px-1 py-1">
                    {KIND_ORDER.map(kind => <option key={kind} value={kind}>{KIND_LABELS[kind]}</option>)}
                </select>
            </label>
            {needs.includes('koshi_mm') && (
                <>
                    <label className="flex flex-col gap-0.5">
                        <span className="text-gray-400">腰壁の高さ（mm）</span>
                        <input type="number" inputMode="numeric" value={draft.koshiMm} disabled={disabled} aria-label="腰壁の高さ（mm）"
                            onChange={e => update({ koshiMm: e.target.value })}
                            className="w-28 rounded border border-gray-600 bg-gray-800 px-1 py-1" />
                    </label>
                    <label className="flex flex-col gap-0.5">
                        <span className="text-gray-400">腰壁の測り始め</span>
                        <select value={draft.koshiFrom} disabled={disabled} aria-label="腰壁の測り始め"
                            onChange={e => update({ koshiFrom: e.target.value as WallAnswerDraft['koshiFrom'] })}
                            className="rounded border border-gray-600 bg-gray-800 px-1 py-1">
                            {(Object.keys(KOSHI_FROM_LABELS) as WallAnswerDraft['koshiFrom'][]).map(key => (
                                <option key={key} value={key}>{KOSHI_FROM_LABELS[key]}</option>
                            ))}
                        </select>
                    </label>
                </>
            )}
            {needs.includes('tare_mm') && (
                <label className="flex flex-col gap-0.5">
                    <span className="text-gray-400">垂壁の高さ（mm・壁の上端から下へ）</span>
                    <input type="number" inputMode="numeric" value={draft.tareMm} disabled={disabled} aria-label="垂壁の高さ（mm）"
                        onChange={e => update({ tareMm: e.target.value })}
                        className="w-28 rounded border border-gray-600 bg-gray-800 px-1 py-1" />
                </label>
            )}
            <label className="flex flex-col gap-0.5"
                title="伏図に壁の帯が無い区間（軸組図にだけ描かれた垂壁など）は、厚さを入れると通り芯の上に作ります。入れると帯・壁リストの厚さより優先します">
                <span className="text-gray-400">壁の厚さ（mm・任意）</span>
                <input type="number" inputMode="numeric" value={draft.thicknessMm} disabled={disabled} aria-label="壁の厚さ（mm）"
                    onChange={e => update({ thicknessMm: e.target.value })}
                    className="w-24 rounded border border-gray-600 bg-gray-800 px-1 py-1" />
            </label>
            <fieldset className="flex items-end gap-2 rounded border border-gray-700 px-2 pb-1"
                title="区間の一部だけにある壁は、長さを入れるとその範囲だけに作ります。長さは端の柱の面から（柱が無い端は通り芯から）測ります。空のままなら区間いっぱいの壁です">
                <legend className="px-1 text-gray-400">一部だけの壁（任意）</legend>
                <label className="flex flex-col gap-0.5">
                    <span className="text-gray-400">壁の長さ（mm）</span>
                    <input type="number" inputMode="numeric" value={draft.lengthMm} disabled={disabled} aria-label="壁の長さ（mm）"
                        onChange={e => update({ lengthMm: e.target.value })}
                        className="w-24 rounded border border-gray-600 bg-gray-800 px-1 py-1" />
                </label>
                <label className="flex flex-col gap-0.5">
                    <span className="text-gray-400">長さを測る端</span>
                    <select value={draft.rangeFrom} disabled={disabled} aria-label="長さを測る端"
                        onChange={e => update({ rangeFrom: e.target.value })}
                        className="rounded border border-gray-600 bg-gray-800 px-1 py-1">
                        <option value="">指定しない（柱の面のある端）</option>
                        <option value={row.start}>{row.start} の端から</option>
                        <option value={row.end}>{row.end} の端から</option>
                    </select>
                </label>
                <label className="flex flex-col gap-0.5">
                    <span className="text-gray-400">端からの空き（mm）</span>
                    <input type="number" inputMode="numeric" value={draft.offsetMm} disabled={disabled} aria-label="端からの空き（mm）"
                        onChange={e => update({ offsetMm: e.target.value })}
                        className="w-20 rounded border border-gray-600 bg-gray-800 px-1 py-1" />
                </label>
            </fieldset>
            <label className="flex min-w-[16rem] flex-1 flex-col gap-0.5">
                <span className="text-gray-400">理由（任意・操作の記録に残ります）</span>
                <input type="text" value={draft.reason} disabled={disabled} aria-label="理由" maxLength={500}
                    onChange={e => update({ reason: e.target.value })}
                    className="rounded border border-gray-600 bg-gray-800 px-1 py-1" />
            </label>
            <button type="submit" disabled={disabled}
                className="rounded border border-sky-600 bg-sky-900/60 px-3 py-1 text-white hover:bg-sky-800 disabled:opacity-40">
                この答えを保存
            </button>
            <button type="button" onClick={onCancel} disabled={disabled}
                className="rounded border border-gray-600 px-3 py-1 text-gray-200 hover:bg-gray-800 disabled:opacity-40">
                やめる
            </button>
            {problem && <p role="alert" className="basis-full text-red-300">{problem}</p>}
        </form>
    );
}
