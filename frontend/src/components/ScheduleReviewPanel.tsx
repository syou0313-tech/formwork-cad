'use client';

import { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { formatApiError } from '@/constants/errorMessages';
import { memberTypeLabel } from '@/constants/memberTypes';
import { schedulesApi, type ScheduleReview, type ScheduleReviewItem } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';

const labels = { type: '種別', width: 'X方向', depth: 'Y方向', height: '高さ' };

function display(value: number | string | null) {
    if (typeof value === 'string') return memberTypeLabel(value);
    return value && value > 0 ? `${Number((value * 1000).toFixed(3))} mm` : '未入力';
}

function summary(item: ScheduleReviewItem) {
    const fields = Object.keys(item.changes) as (keyof typeof labels)[];
    if (fields.length === 0) {
        return (['width', 'depth', 'height'] as const)
            .map(field => `${labels[field]} ${display(item.current[field])}`).join('、');
    }
    return fields.map(field =>
        `${labels[field]} ${display(item.current[field])} → ${display(item.changes[field] ?? null)}`
    ).join('、');
}

interface Props {
    projectId: string;
    disabled?: boolean;
}

export function ScheduleReviewPanel({ projectId, disabled = false }: Props) {
    const fetchProject = useProjectStore(s => s.fetchProject);
    const [review, setReview] = useState<ScheduleReview | null>(null);
    const [revision, setRevision] = useState(0);
    const [selected, setSelected] = useState<Record<string, string>>({});
    const [applying, setApplying] = useState(false);
    const [failure, setFailure] = useState('');
    const [notice, setNotice] = useState('');

    useEffect(() => {
        let active = true;
        setReview(null);
        setSelected({});
        setFailure('');
        if (disabled) return;
        schedulesApi.review(projectId)
            .then(data => { if (active) setReview(data); })
            .catch(error => { if (active) setFailure(formatApiError(error, '断面の照合に失敗しました。')); });
        return () => { active = false; };
    }, [projectId, revision, disabled]);

    async function apply() {
        if (disabled || applying || !review?.can_apply || !Object.keys(selected).length) return;
        setApplying(true);
        setNotice('');
        try {
            const result = await schedulesApi.applyReview(projectId, selected);
            setNotice(`${result.applied}件に反映しました。原図と照合し、再計算してください。`);
            const refreshed = await fetchProject(projectId, { onlyIfCurrent: true }).catch(() => false);
            if (!refreshed) toast.warning('反映済みです。最新の部材を表示するには案件を開き直してください。');
        } catch (error) {
            setNotice(formatApiError(error, '断面を反映できませんでした。差分を確認してください。'));
        } finally {
            setSelected({});
            setApplying(false);
            setRevision(n => n + 1);
        }
    }

    if (disabled) return null;
    const candidates = review?.items.filter((item): item is ScheduleReviewItem & { token: string } => !!item.token) ?? [];
    const count = Object.keys(selected).length;
    const writable = review?.can_apply && candidates.length > 0;
    return (
        <section aria-label="伏図と断面リストの照合" className="space-y-2 rounded border border-gray-600 bg-gray-900 p-3 text-xs text-gray-200">
            <div className="flex items-center justify-between gap-2">
                <h3 className="font-semibold">伏図と断面リストの照合</h3>
                <button type="button" disabled={applying} className="text-sky-300 hover:underline"
                    onClick={() => { setNotice(''); setRevision(n => n + 1); }}>再照合</button>
            </div>
            {notice && <p role="status" className="text-amber-200">{notice}</p>}
            {failure && <p role="alert" className="text-red-300">{failure}</p>}
            {!failure && !review && <p>照合中…</p>}
            {review && (review.items.length === 0
                ? <p>伏図の部材に反映する差分や不足はありません。</p>
                : <>
                    <p>反映候補 {candidates.length}件　要確認 {review.items.length - candidates.length}件</p>
                    {!review.can_apply && <p>この案件は閲覧のみです。</p>}
                    {writable && <label className="flex items-center gap-2">
                        <input type="checkbox" checked={count === candidates.length} disabled={applying}
                            onChange={e => setSelected(e.target.checked
                                ? Object.fromEntries(candidates.map(item => [item.id, item.token])) : {})} />
                        反映候補をすべて選択
                    </label>}
                    <ul className="max-h-56 divide-y divide-gray-700 overflow-y-auto overscroll-contain">
                        {review.items.map((item, index) => (
                            <li key={item.id}>
                                <label className="flex items-start gap-2 py-2 pr-1">
                                    {review.can_apply && item.token && <input type="checkbox"
                                        className="mt-1 shrink-0" aria-label={`${item.floor} ${item.name} の候補 ${index + 1}`}
                                        checked={!!selected[item.id]} disabled={applying}
                                        onChange={e => {
                                            const next = { ...selected };
                                            if (e.target.checked && item.token) next[item.id] = item.token;
                                            else delete next[item.id];
                                            setSelected(next);
                                        }} />}
                                    <span className="min-w-0 space-y-1 break-words">
                                        <span className="block font-medium text-white">
                                            {item.floor}　{item.name}（{display(item.current.type)}）
                                            {item.page && ` 伏図${item.page}頁`}
                                        </span>
                                        {item.scope && <span className="block text-gray-300">
                                            断面リスト　{item.scope}　{item.symbol}
                                            {item.schedule_page && `　${item.schedule_page}頁`}
                                        </span>}
                                        <span className="block tabular-nums">{summary(item)}</span>
                                        <span className={item.token ? 'block text-sky-200' : 'block text-amber-200'}>{item.message}</span>
                                    </span>
                                </label>
                            </li>
                        ))}
                    </ul>
                    {writable && <button type="button" disabled={count === 0 || applying}
                        onClick={apply} className="w-full rounded bg-sky-700 px-3 py-2 font-medium text-white disabled:opacity-50">
                        {applying ? '反映中…' : `選択した${count}件を反映`}
                    </button>}
                </>)}
        </section>
    );
}
