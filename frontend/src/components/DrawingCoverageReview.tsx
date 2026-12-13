'use client';

import { useCallback, useEffect, useRef, useState } from 'react';
import { projectsApi, type DrawingCoverage, type DrawingCoveragePageReview } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import { formatApiError } from '@/constants/errorMessages';

export function DrawingCoverageReview({ projectId, onSaved, onEditState }: {
    projectId: string; onSaved: () => void; onEditState?: (state: { dirty: boolean; busy: boolean }) => void;
}) {
    const { currentProject } = useProjectStore();
    const approved = currentProject?.settings?.status === 'approved';
    const [coverage, setCoverage] = useState<DrawingCoverage | null>(null);
    const [pages, setPages] = useState<DrawingCoveragePageReview[]>([]);
    const [note, setNote] = useState('');
    const [checked, setChecked] = useState(false);
    const [dirty, setDirty] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const [message, setMessage] = useState('');
    useEffect(() => { onEditState?.({ dirty: dirty || checked, busy }); }, [dirty, checked, busy, onEditState]);
    const requestId = useRef(0);
    const saving = useRef(false);
    const applyCoverage = useCallback((result: DrawingCoverage) => {
        setCoverage(result);
        // Never infer human review from AI classification or a legacy global checkbox.
        setPages(result.pages.map(({ drawing_id, page, status, note }) => ({ drawing_id, page, status, note })));
        setNote(result.review?.note ?? '');
        setChecked(false);
        setDirty(false);
    }, []);
    const load = useCallback(async () => {
        const request = ++requestId.current;
        setCoverage(null); setPages([]); setChecked(false); setError(''); setMessage('');
        setBusy(false); saving.current = false;
        try {
            const result = await projectsApi.drawingCoverage(projectId);
            if (request === requestId.current) applyCoverage(result);
        } catch (cause) {
            if (request === requestId.current) setError(formatApiError(cause));
        }
    }, [projectId, applyCoverage]);
    const invalidateRequests = useCallback(() => { ++requestId.current; }, []);
    useEffect(() => {
        void load();
        return invalidateRequests;
    }, [load, invalidateRequests]);
    const updatePage = (index: number, changes: Partial<Pick<DrawingCoveragePageReview, 'status' | 'note'>>) => {
        if (approved || busy) return;
        setPages(previous => previous.map((page, i) => i === index ? { ...page, ...changes } : page));
        setChecked(false); setDirty(true); setMessage('');
    };
    const missingReasons = pages.some(page => page.status !== 'pending' && !page.note.trim());
    const invalidExclusion = pages.some((page, index) => page.status === 'excluded' && (coverage?.pages[index].member_count ?? 0) > 0);
    const unresolvedCount = pages.filter(page => page.status === 'pending' || page.status === 'failed').length;
    const canSave = !!coverage?.required && pages.length === coverage.pages.length && !missingReasons && !invalidExclusion;
    const canConfirm = canSave && pages.length > 0 && unresolvedCount === 0 && !!note.trim();
    const save = async (confirm: boolean) => {
        if (!coverage || approved || saving.current || !canSave || (confirm && (!canConfirm || !checked))) return;
        const request = requestId.current;
        saving.current = true;
        setBusy(true); setError(''); setMessage('');
        try {
            const result = await projectsApi.confirmDrawingCoverage(projectId, {
                fingerprint: coverage.fingerprint,
                checked: confirm,
                note: note.trim(),
                pages: pages.map(page => ({ ...page, note: page.note.trim() })),
            });
            if (request !== requestId.current) return;
            applyCoverage(result);
            setMessage(confirm ? '図面全体の照合を保存しました。' : '途中保存しました。図面全体の照合完了にはしていません。');
            onSaved();
        } catch (cause) {
            if (request === requestId.current) { setError(formatApiError(cause)); setChecked(false); }
        } finally {
            if (request === requestId.current) { setBusy(false); saving.current = false; }
        }
    };
    const memberName = (id: string) => currentProject?.floors.flatMap(floor => floor.members).find(member => member.id === id)?.name ?? id;
    return <section className="min-w-0 space-y-3 rounded border border-zinc-600 p-3 text-xs" aria-label="図面全体の照合">
        <h3 className="text-sm font-semibold">図面全体の照合</h3>
        {error && <div role="alert" className="text-amber-300">{error}<button type="button" disabled={busy} onClick={() => void load()} className="ml-2 underline">未保存の編集を破棄して再取得</button></div>}
        {message && <p role="status">{message}</p>}
        {!coverage && !error && <p>図面一覧を確認中…</p>}
        {coverage && (!coverage.required ? <p>保存された照合対象の図面はありません。</p> : <>
            <p>部材の個別確認だけでは拾い漏れを検出できません。全頁と対象範囲を原図で照合し、土間など未抽出の部材は追加してください。同じ部材の別図面への再掲を単純合算しないでください。</p>
            {approved && <p className="rounded border border-amber-500 p-2 text-amber-300">承認済みのため編集できません。図面照合を変更するには、先に承認を解除してください。</p>}
            {coverage.review_state === 'legacy' && <p className="text-amber-300">旧方式の一括確認は参考記録です。各頁の状態と根拠を確認し直してください。</p>}
            {coverage.review_state === 'stale' && <p className="text-amber-300">図面・部材または照合記録が変わり、以前の確認は失効しています。各頁を再照合してください。</p>}
            {coverage.issues.length > 0 && <div className="text-amber-300"><p>要再確認の理由:</p><ul className="list-disc pl-4">{coverage.issues.map((issue, index) => <li key={index}>{issue}</li>)}</ul></div>}
            <p>保存済み: 全{coverage.summary.total_page_count}頁 / 確認済み {coverage.summary.reviewed_page_count}頁 / 対象外 {coverage.summary.excluded_page_count}頁 / 未確認 {coverage.summary.pending_page_count}頁 / 確認不能 {coverage.summary.failed_page_count}頁</p>
            <p>AIの頁分類は参考情報です。「原図確認済み」とは別です。対象外・確認不能も頁ごとに理由を残してください。</p>
            <ul aria-label="頁ごとの照合" className="max-h-[28rem] space-y-3 overflow-y-auto pr-1">{coverage.pages.map((page, index) => {
                const draft = pages[index];
                if (!draft) return null;
                const label = `${page.filename} ${page.page}頁`;
                return <li key={`${page.drawing_id}:${page.page}`} className="min-w-0 space-y-2 rounded border border-zinc-700 p-2">
                    <a className="break-all text-sky-300 underline" target="_blank" rel="noreferrer" href={`/api/projects/${projectId}/drawings/${page.drawing_id}/pages/${page.page}/image`}>{page.filename} — {page.page}頁</a>
                    <p>紐付いた部材 {page.member_count}件 / AI分類: {page.classification_failed ? <span className="text-amber-300">分類失敗（人の原図確認とは別）</span> : (page.classification_role ?? '未分類')}</p>
                    <label className="block">人による頁の確認状態
                        <select aria-label={`${label}の確認状態`} value={draft.status} disabled={busy || approved} onChange={event => updatePage(index, { status: event.target.value as DrawingCoveragePageReview['status'] })} className="mt-1 block w-full rounded border border-zinc-600 bg-zinc-900 p-2">
                            <option value="pending">未確認</option>
                            <option value="reviewed">原図確認済み</option>
                            <option value="excluded" disabled={page.member_count > 0}>対象外</option>
                            <option value="failed">確認不能・要対応</option>
                        </select>
                    </label>
                    {page.member_count > 0 && <p className="text-zinc-400">部材が紐付いている頁は対象外にできません。</p>}
                    <label className="block">この頁の確認根拠・対象外または確認不能の理由{draft.status !== 'pending' && '（必須）'}
                        <textarea aria-label={`${label}の確認根拠`} rows={2} value={draft.note} disabled={busy || approved} onChange={event => updatePage(index, { note: event.target.value })} className="mt-1 w-full rounded border border-zinc-600 bg-zinc-900 p-2" placeholder="確認範囲、拾い漏れへの対応、再掲の扱い、対象外・確認不能の理由" />
                    </label>
                </li>;
            })}</ul>
            <p>図面への紐付けなし: {coverage.unassigned_count}件</p>
            {coverage.possible_duplicates.length > 0 && <div className="text-amber-300"><p>重複候補（自動では除外しません）:</p><ul>{coverage.possible_duplicates.map((ids, index) => <li key={index}>{ids.map(memberName).join(' / ')}</li>)}</ul></div>}
            {coverage.is_confirmed && !dirty ? <p role="status" className="text-green-300">図面全体を照合済み。部材・図面を変更した場合は再照合が必要です。</p> : <p className="text-amber-300">{dirty ? '編集内容は未保存です。' : '図面全体の照合が未完了です。'}</p>}
            <label className="block">全頁の拾い漏れ・再掲・対象外範囲を確認した根拠（全体確認時に必須）<textarea aria-label="図面全体の照合根拠" rows={3} value={note} disabled={busy || approved} onChange={event => { setNote(event.target.value); setChecked(false); setDirty(true); setMessage(''); }} className="mt-1 w-full rounded border border-zinc-600 bg-zinc-900 p-2" placeholder="全体の確認範囲、追加した部材、重複や対象外範囲の扱いを記録" /></label>
            {missingReasons && <p className="text-amber-300">未確認以外の頁には、頁ごとの根拠・理由が必要です。</p>}
            {invalidExclusion && <p className="text-amber-300">部材が紐付いている頁を対象外にはできません。</p>}
            <p>未確認・確認不能はあと{unresolvedCount}頁です。途中保存では全体確認は完了しません。</p>
            <label className="flex items-start gap-2"><input type="checkbox" disabled={busy || approved || !canConfirm} checked={checked} onChange={event => setChecked(event.target.checked)} />全頁の状態と根拠を記録し、拾い漏れ・二重計上・対象外範囲を原図で照合した</label>
            <div className="flex flex-wrap gap-2">
                <button type="button" disabled={busy || approved || !canSave} onClick={() => void save(false)} className="rounded border border-zinc-500 px-3 py-2 disabled:opacity-50">{busy ? '保存中…' : '途中保存（未完了）'}</button>
                <button type="button" disabled={busy || approved || !canConfirm || !checked} onClick={() => void save(true)} className="rounded bg-blue-700 px-3 py-2 disabled:opacity-50">{busy ? '保存中…' : '全頁を確認して照合完了'}</button>
            </div>
        </>)}
    </section>;
}
