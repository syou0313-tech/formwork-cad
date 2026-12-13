'use client';

import React, { useEffect, useId, useRef, useState } from 'react';
import { api } from '@/services/api';

const pageLabels = { pending: '未確認', reviewed: '原図確認済み', failed: '確認不能', excluded: '対象外' };
type PageState = keyof typeof pageLabels;
type Summary = {
    member_count: number; counted: number; excluded: number; outside: number;
    provisional: number; unconfirmed: number; overlapping: number;
    area: number | null; volume: number | null;
};
type Source = Summary & {
    floor_id: string; floor_name: string; source_id: string | null;
    filename: string | null; page: number | null; page_status: PageState | null;
    region_count: number; moved: boolean; note: string | null;
};
type Review = {
    stale: boolean; zone_issues: boolean; totals: Summary; sources: Source[];
    page_count: number; unresolved_page_count: number; coverage_issues: string[];
    empty_pages: { drawing_id: string; filename: string; page: number; status: PageState }[];
};
type Props = {
    projectId: string;
    disabled: boolean;
    onSelect: (floorId: string, sourceId: string | null) => void;
    onCompare?: (floorId: string, sourceId: string | null) => void;
};

const tabs = { all: '階と原図', overlaps: '重複の疑い', quantities: '数量の要確認', empty: '部材のない頁' };
type Tab = keyof typeof tabs;
const number = (value: number | null, digits: number) => value === null ? '—'
    : value.toLocaleString('ja-JP', { minimumFractionDigits: digits, maximumFractionDigits: digits });
const needsCheck = (row: Source) => !row.member_count || row.excluded || row.provisional || row.unconfirmed;
const labels = (row: Source) => [
    !row.member_count && '部材なし', row.overlapping > 0 && `重複候補 ${row.overlapping}`,
    row.excluded > 0 && `未算入 ${row.excluded}`, row.provisional > 0 && `仮 ${row.provisional}`,
    row.unconfirmed > 0 && `入力未確認 ${row.unconfirmed}`,
].filter(Boolean).join(' ・ ');

function SourceTable({ rows, select, compare, disabled }: {
    rows: Source[]; select: Props['onSelect']; compare?: Props['onCompare']; disabled: boolean;
}) {
    if (!rows.length) return <p className="p-6 text-sm text-zinc-300">この条件に該当する取込元はありません。</p>;
    return <table className="w-full min-w-[810px] border-collapse text-left text-sm tabular-nums">
        <thead className="sticky top-0 bg-zinc-800 text-xs text-zinc-300">
            <tr>{['階', '原図と範囲', '算入 / 部材', '型枠 ㎡', 'コンクリート m³', '確認する点（部材数）', '移動'].map((label, i) =>
                <th key={label} scope="col" className={`p-3 font-medium ${i >= 2 && i <= 4 ? 'text-right' : ''}`}>{label}</th>)}</tr>
        </thead>
        <tbody>{rows.map(row => {
            const page = row.page === null ? '頁不明' : `${row.page}頁`;
            const title = row.filename ? `${row.filename}　${page}` : row.source_id ? '原図不明'
                : row.member_count ? '原図の指定なし' : '未登録';
            const range = row.region_count ? `範囲 ${row.region_count}か所` : '';
            return <tr key={row.floor_id + ':' + row.source_id} className="border-b border-zinc-800 hover:bg-zinc-800/60">
                <th scope="row" className="max-w-28 break-all p-3">{row.floor_name}</th>
                <td className="max-w-60 break-all p-3">{title}
                    <div className="mt-0.5 text-xs text-zinc-400">
                        {[range, row.source_id && `取込元 ${row.source_id.slice(0, 6)}`, row.page_status && pageLabels[row.page_status],
                            row.moved && '別階の伏図'].filter(Boolean).join(' ・ ')}
                    </div>
                </td>
                <td className="p-3 text-right">{row.counted} / {row.member_count}
                    {row.outside > 0 && <div className="text-xs text-zinc-400">工区外 {row.outside}</div>}</td>
                <td className="p-3 text-right">{number(row.area, 2)}</td>
                <td className="p-3 text-right">{number(row.volume, 3)}</td>
                <td className="max-w-56 p-3 text-xs text-amber-200">{labels(row)}
                    {row.note && <div className="text-zinc-300">{row.note}</div>}</td>
                <td className="p-3"><button type="button" disabled={disabled}
                    aria-label={`${row.floor_name} ${title} ${range} ${row.source_id?.slice(0, 6) ?? ''} ${compare ? 'の比較を開く' : 'を開く'}`}
                    className="whitespace-nowrap rounded border border-sky-700 px-3 py-2 text-sky-200 hover:bg-sky-900 disabled:opacity-40"
                    onClick={() => (compare ?? select)(row.floor_id, row.source_id)}>{compare ? '比較を開く' : '開く'}</button></td>
            </tr>;
        })}</tbody>
    </table>;
}

function ReviewBody({ data, projectId, onSelect, onCompare, disabled }: Props & { data: Review }) {
    const [tab, setTab] = useState<Tab>('all');
    const [query, setQuery] = useState('');
    const search = query.trim().normalize('NFKC').toLowerCase();
    const match = (text: string) => text.normalize('NFKC').toLowerCase().includes(search);
    const rows = data.sources.filter(row => match([row.floor_name, row.filename, row.page && row.page + '頁',
        row.source_id?.slice(0, 6)].join(' ')));
    const groups = {
        all: rows,
        overlaps: rows.filter(row => row.overlapping),
        quantities: rows.filter(needsCheck),
        empty: data.empty_pages.filter(p => match(p.filename + ' ' + p.page + '頁')),
    };
    const t = data.totals;
    return <>
        <div className="space-y-2 px-5 py-3">
            {(data.stale || disabled || data.zone_issues) && <p role="alert" className="rounded bg-amber-950 p-2 text-sm text-amber-200">
                {data.stale && '要再計算です。数量は変更前の参考値です。'}
                {disabled && '更新中です。処理後に開き直してください。'}
                {data.zone_issues && '工区設定を確認してください。'}
            </p>}
            <div className="flex flex-wrap items-baseline gap-x-6 gap-y-1 tabular-nums">
                <span className="text-sm text-zinc-300">案件の算入小計　{t.counted} / {t.member_count} 部材</span>
                <strong>型枠 {number(t.area, 2)} ㎡</strong><strong>コンクリート {number(t.volume, 3)} m³</strong>
            </div>
            <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm tabular-nums">
                <span className="text-amber-200">重複候補 {t.overlapping} 部材</span>
                <span>未算入 {t.excluded}</span><span>仮 {t.provisional}</span><span>入力未確認 {t.unconfirmed}</span>
                <span>工区外 {t.outside}</span><span>未確認・確認不能 {data.unresolved_page_count} / {data.page_count} 頁</span>
            </div>
            <p className="text-xs text-zinc-300">仮の数量は小計に含みます。重複候補は自動で引きません。未算入・工区外だけの行は「—」です。</p>
            {data.coverage_issues.map(issue => <p className="text-xs text-amber-200" key={issue}>{issue}</p>)}
        </div>
        <div className="flex flex-wrap items-center gap-2 px-5 pb-3">
            {(Object.keys(tabs) as Tab[]).map(key => <button key={key} type="button"
                className={`rounded px-3 py-1.5 text-sm ${tab === key ? 'bg-sky-800 text-white' : 'bg-zinc-800 text-zinc-300 hover:bg-zinc-700'}`}
                aria-pressed={tab === key} onClick={() => setTab(key)}>{tabs[key]} {groups[key].length}{key === 'empty' ? '頁' : '行'}</button>)}
            <input type="search" aria-label="階・原図を検索" className="ml-auto w-52 rounded border border-zinc-600 bg-zinc-950 px-3 py-1.5 text-sm"
                placeholder={tab === 'empty' ? '原図名・頁で検索' : '階・原図名・頁で検索'} value={query} onChange={e => setQuery(e.target.value)} />
        </div>
        {tab === 'overlaps' && <p className="px-5 pb-3 text-sm text-amber-100">
            取込元別の一覧です。別の図にある部材同士は複数行になります。階ごとの比較で組数と相手を確認できます。
        </p>}
        <div key={tab} className="min-h-28 grow overflow-auto border-y border-zinc-700">
            {tab !== 'empty' ? <SourceTable rows={groups[tab]} select={onSelect} disabled={disabled}
                compare={tab === 'overlaps' ? onCompare : undefined} /> :
                <div className="px-5 py-3 text-sm">
                    <p className="mb-2 text-zinc-300">表紙なども含みます。原図を開き、拾う対象があれば取込・追加してください。頁の判定と根拠は承認画面で記録できます。</p>
                    {!groups.empty.length && <p className="py-3">該当する頁はありません。</p>}
                    <ul>{groups.empty.map(p => <li key={p.drawing_id + ':' + p.page} className="flex items-center justify-between gap-4 border-b border-zinc-800 py-2">
                        <a href={`/api/projects/${projectId}/drawings/${p.drawing_id}/pages/${p.page}/image`}
                            target="_blank" rel="noreferrer" className="break-all text-sky-300 underline">{p.filename}　{p.page}頁 ↗</a>
                        <span className={`shrink-0 ${p.status === 'pending' || p.status === 'failed' ? 'text-amber-200' : 'text-zinc-400'}`}>{pageLabels[p.status]}</span>
                    </li>)}</ul>
                </div>}
        </div>
        <p className="px-5 py-3 text-xs text-zinc-400">絞り込みは一覧にだけ適用します。上部は案件全体の保存値です。部材は現在の所属階で一度だけ数えます。</p>
    </>;
}

function ReviewDialog({ projectId, onSelect, onCompare, disabled, onClose }: Props & { onClose: () => void }) {
    const ref = useRef<HTMLDialogElement>(null);
    const titleId = useId();
    const [data, setData] = useState<Review | null>(null);
    const [retry, setRetry] = useState(0);
    const [failed, setFailed] = useState(false);
    useEffect(() => {
        const dialog = ref.current!;
        dialog.showModal();
        return () => dialog.close();
    }, []);
    useEffect(() => {
        const controller = new AbortController();
        api.get<Review>(`/api/projects/${projectId}/takeoff-review`, { signal: controller.signal })
            .then(({ data }) => { if (!controller.signal.aborted) setData(data); })
            .catch(() => { if (!controller.signal.aborted) setFailed(true); });
        return () => controller.abort();
    }, [projectId, retry]);
    return <dialog ref={ref} aria-labelledby={titleId} onCancel={onClose}
        className="m-auto w-[min(1160px,96vw)] max-w-none rounded-xl border border-zinc-700 bg-zinc-900 p-0 text-zinc-100 shadow-2xl backdrop:bg-black/70">
        <div className="flex max-h-[91vh] flex-col">
            <header className="flex items-center justify-between border-b border-zinc-700 px-5 py-3">
                <h2 id={titleId} className="font-semibold">全階の拾い確認</h2>
                <button type="button" className="rounded border border-zinc-600 px-3 py-1 text-sm hover:bg-zinc-700" onClick={onClose}>閉じる</button>
            </header>
            {failed ? <div className="p-6 text-sm" role="alert">一覧を読み込めませんでした。
                <button type="button" className="ml-2 text-sky-300 underline" onClick={() => { setFailed(false); setRetry(n => n + 1); }}>再試行</button>
            </div> : !data ? <p role="status" className="p-6 text-sm">保存した数量と取込元を照合しています…</p>
                : <ReviewBody projectId={projectId} data={data} disabled={disabled}
                    onCompare={onCompare && ((floorId, sourceId) => { onClose(); onCompare(floorId, sourceId); })}
                    onSelect={(floorId, sourceId) => { onClose(); onSelect(floorId, sourceId); }} />}
        </div>
    </dialog>;
}

export function TakeoffReview(props: Props) {
    const [open, setOpen] = useState(false);
    return <>
        <button type="button" disabled={props.disabled} onClick={() => setOpen(true)}
            className="rounded border border-sky-700 px-2 py-1 text-xs text-sky-200 hover:bg-sky-900 disabled:opacity-40">
            全階の拾い確認
        </button>
        {open && <ReviewDialog key={props.projectId} {...props} onClose={() => setOpen(false)} />}
    </>;
}
