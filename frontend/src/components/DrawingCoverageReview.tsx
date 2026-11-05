'use client';

import { useCallback, useEffect, useState } from 'react';
import { projectsApi, type DrawingCoverage } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import { formatApiError } from '@/constants/errorMessages';

export function DrawingCoverageReview({ projectId, onSaved }: { projectId: string; onSaved: () => void }) {
    const { currentProject } = useProjectStore();
    const [coverage, setCoverage] = useState<DrawingCoverage | null>(null);
    const [note, setNote] = useState('');
    const [checked, setChecked] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const load = useCallback(async () => {
        setCoverage(null); setChecked(false); setError('');
        try {
            const result = await projectsApi.drawingCoverage(projectId);
            setCoverage(result); setNote(result.review?.note ?? '');
        } catch (cause) { setError(formatApiError(cause)); }
    }, [projectId]);
    useEffect(() => { void load(); }, [load]);
    const save = async () => {
        if (!coverage || !checked || !note.trim()) return;
        setBusy(true); setError('');
        try {
            await projectsApi.confirmDrawingCoverage(projectId, { fingerprint: coverage.fingerprint, checked: true, note: note.trim() });
            await load(); onSaved();
        } catch (cause) { setError(formatApiError(cause)); setChecked(false); }
        finally { setBusy(false); }
    };
    const memberName = (id: string) => currentProject?.floors.flatMap(floor => floor.members).find(member => member.id === id)?.name ?? id;
    return <section className="space-y-2 rounded border border-zinc-600 p-3 text-xs" aria-label="図面全体の照合">
        <h3 className="font-semibold text-sm">図面全体の照合</h3>
        {error && <div role="alert">{error}<button type="button" onClick={() => void load()} className="ml-2 underline">図面照合を再取得</button></div>}
        {!coverage && !error && <p>図面一覧を確認中…</p>}
        {coverage && (!coverage.required ? <p>保存された照合対象の図面はありません。</p> : <>
            <p>部材の個別確認だけでは拾い漏れを検出できません。全頁と対象範囲を原図で照合し、土間など未抽出の部材は追加してください。同じ部材の別図面への再掲を単純合算しないでください。</p>
            <ul className="space-y-1">{coverage.pages.map(page => <li key={`${page.drawing_id}:${page.page}`}>
                <a className="text-sky-300 underline" target="_blank" rel="noreferrer" href={`/api/projects/${projectId}/drawings/${page.drawing_id}/pages/${page.page}/image`}>{page.filename} — {page.page}頁</a>: 紐付いた部材 {page.member_count}件
            </li>)}</ul>
            <p>図面への紐付けなし: {coverage.unassigned_count}件</p>
            {coverage.possible_duplicates.length > 0 && <div className="text-amber-300"><p>重複候補（自動では除外しません）:</p><ul>{coverage.possible_duplicates.map((ids, index) => <li key={index}>{ids.map(memberName).join(' / ')}</li>)}</ul></div>}
            {coverage.is_confirmed ? <p role="status" className="text-green-300">図面全体を照合済み。部材・図面を変更した場合は再照合が必要です。</p> : <p className="text-amber-300">図面全体の照合が未完了です。</p>}
            <label className="block">全頁の拾い漏れ・再掲・対象外範囲を確認した根拠<textarea aria-label="図面全体の照合根拠" rows={3} value={note} disabled={busy} onChange={event => { setNote(event.target.value); setChecked(false); }} className="mt-1 w-full rounded border border-zinc-600 bg-zinc-900 p-2" placeholder="図面名・頁・確認範囲、追加した部材、重複を除いた理由、計上対象外の頁や範囲を記録" /></label>
            <label className="flex items-start gap-2"><input type="checkbox" disabled={busy} checked={checked} onChange={event => setChecked(event.target.checked)} />全図面について拾い漏れ・二重計上・対象外範囲を照合した</label>
            <button type="button" disabled={busy || !checked || !note.trim()} onClick={() => void save()} className="rounded bg-blue-700 px-3 py-2 disabled:opacity-50">{busy ? '保存中…' : '図面全体の照合を保存'}</button>
        </>)}
    </section>;
}
