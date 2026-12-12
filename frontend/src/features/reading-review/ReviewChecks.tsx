import { useId, useMemo, useState } from 'react';
import { memberTypeLabel } from '@/constants/memberTypes';
import type { ReadingReviewData, ReviewSource } from '@/services/api';
import type { Member } from '@/store/useProjectStore';
import { displayNumber } from './readingReviewModel';

function sourceTitle(source: ReviewSource, index: number) {
    const regions = source.region_count > 0 ? `・指定範囲 ${source.region_count}か所` : '';
    const page = source.page === null ? '頁不明' : `${source.page}ページ`;
    return `${index + 1}　${source.filename || '図面名の記録なし'}・${page}${regions}・${source.member_ids.length}部材`;
}

export function SourcePicker({ sources, sourceId, manualCount, onChange, busy }: {
    sources: ReviewSource[]; sourceId: string | null; manualCount: number;
    onChange: (id: string | null) => void; busy: boolean;
}) {
    const index = sources.findIndex(source => source.id === sourceId);
    const source = sources[index];
    const manualTitle = `原図の指定なし・${manualCount}部材`;
    const title = source ? sourceTitle(source, index) : manualTitle;
    return <div className="shrink-0 space-y-1 border-b border-zinc-700 bg-zinc-900 px-3 py-2 text-xs">
        <label className="flex items-center gap-2">
            <span className="shrink-0 font-semibold text-zinc-200">照合する原図</span>
            {sources.length > 1 || manualCount > 0 || !source
                ? <select className="min-w-0 flex-1 truncate rounded border border-zinc-600 bg-zinc-800 px-2 py-1"
                    aria-label="照合する原図と読取範囲" title={title} value={sourceId ?? ''} disabled={busy}
                    onChange={event => onChange(event.target.value || null)}>
                    {sources.map((item, i) => <option value={item.id} key={item.id}>{sourceTitle(item, i)}</option>)}
                    {(manualCount > 0 || !source) && <option value="">{manualTitle}</option>}
                </select>
                : <span className="truncate" title={title}>{title}</span>}
        </label>
        {source && sources.length > 1 && <p className="text-zinc-300">
            取込元 {index + 1} / {sources.length}　拾い漏れは取込元ごとに切り替えて確認してください。
        </p>}
        {source?.moved_count > 0 && <p className="text-zinc-300">この取込元から別の階にある部材も {source.moved_count} 件あります。</p>}
    </div>;
}

const PAGE_SIZE = 10;
const button = 'rounded border border-zinc-600 bg-zinc-800 px-2 py-1 text-zinc-100 hover:bg-zinc-700 disabled:opacity-40';
const normalize = (text: string) => text.normalize('NFKC').toLowerCase().trim();

/** 部材の表は階全体。原図を切り替えても比較中の組と絞り込みを残す。 */
export function OverlapChecks({ review, members, selectedId, onSelect, busy }: {
    review: ReadingReviewData; members: Member[]; selectedId?: string; onSelect: (id: string) => void; busy: boolean;
}) {
    const [open, setOpen] = useState(false);
    const [query, setQuery] = useState('');
    const [page, setPage] = useState(0);
    const panelId = useId();
    const memberMap = useMemo(() => new Map(members.filter(m => !m.is_deleted).map(m => [m.id, m])), [members]);
    const sourceNumbers = useMemo(() => {
        const numbers = new Map<string, number>();
        review.sources?.forEach((source, i) => source.member_ids.forEach(id => numbers.set(id, i + 1)));
        return numbers;
    }, [review.sources]);
    const overlaps = review.overlaps;
    const term = normalize(query);
    const filtered = useMemo(() => {
        if (!term) return overlaps;
        return overlaps?.filter(group => group.member_ids.some(id => {
            const m = memberMap.get(id);
            return m && normalize(`${m.name} ${memberTypeLabel(m.type)}`).includes(term);
        }));
    }, [overlaps, term, memberMap]);
    if (!overlaps) return <p className="border-b border-zinc-800 px-3 py-1 text-xs text-zinc-300">二重計上の照合結果を取得できませんでした。</p>;
    if (!overlaps.length) return <p className="border-b border-zinc-800 px-3 py-1.5 text-xs text-zinc-300">
        この階の二重計上候補は 0 組です。位置を比較できた部材が対象です。
    </p>;
    const start = Math.max(0, Math.min(page, Math.ceil(filtered.length / PAGE_SIZE) - 1)) * PAGE_SIZE;
    return <section aria-label="二重計上の確認" className="flex max-h-[36%] shrink-0 flex-col border-b border-amber-800/70 bg-amber-950/25 text-xs">
        <div className="flex flex-wrap items-center gap-2 px-2 py-1.5">
            <strong className="text-amber-200">二重計上の疑い　この階で {overlaps.length} 組</strong>
            <span className="text-zinc-300">部材を選び、位置と数量の根拠を比べてください。</span>
            <button type="button" className={`ml-auto ${button}`} aria-expanded={open} aria-controls={panelId}
                onClick={() => setOpen(!open)}>{open ? '比較を閉じる' : '候補を比較'}</button>
        </div>
        <div hidden={!open} id={panelId} className="min-h-0 overflow-auto border-t border-zinc-800 bg-zinc-950/60">
            <div className="sticky top-0 flex flex-wrap items-center gap-2 bg-zinc-900 px-2 py-1.5">
                <input type="search" value={query} placeholder="符号・種類で絞り込み" aria-label="二重計上候補の符号・種類で絞り込み"
                    className="w-44 rounded border border-zinc-600 bg-zinc-950 px-2 py-1"
                    onChange={event => { setQuery(event.target.value); setPage(0); }} />
                <span aria-live="polite" className="tabular-nums">{filtered.length
                    ? `${start + 1}–${Math.min(start + PAGE_SIZE, filtered.length)} / ${filtered.length} 組` : '該当する組はありません'}</span>
                {filtered.length > PAGE_SIZE && <>
                    <button type="button" className={button} disabled={!start} onClick={() => setPage(start / PAGE_SIZE - 1)}>前の10組</button>
                    <button type="button" className={button} disabled={start + PAGE_SIZE >= filtered.length}
                        onClick={() => setPage(start / PAGE_SIZE + 1)}>次の10組</button>
                </>}
                <span className="text-zinc-300">候補を含む符号は一括確認から外しています。</span>
            </div>
            {open && filtered.slice(start, start + PAGE_SIZE).map((group, i) =>
                <div className="flex flex-wrap items-center gap-2 border-t border-zinc-800 px-2 py-2" key={group.member_ids.join('|')}>
                    <p className="min-w-44 flex-1 text-zinc-300">
                        <span className="mr-2 text-amber-200">{start + i + 1}　{group.basis === 'drawing' ? '原図上の位置' : '部材の位置'}</span>
                        {group.reason}
                    </p>
                    {group.member_ids.map((id, j) => {
                        const m = memberMap.get(id);
                        const source = sourceNumbers.get(id);
                        if (!m) return <span key={id} className="text-amber-200">部材を再読込してください</span>;
                        return <button type="button" disabled={busy} key={id} aria-pressed={selectedId === id} onClick={() => onSelect(id)}
                            className={`${button} max-w-full break-all text-left aria-pressed:border-sky-400 aria-pressed:bg-sky-950`}>
                            <span className="font-semibold text-sky-200">{j + 1}　{m.name || '符号なし'}　{memberTypeLabel(m.type)}</span>
                            <span className="ml-2">{source ? `取込元 ${source}` : '取込元不明'}</span>
                            <span className="block text-zinc-300">東西 {displayNumber(m.pos_x)}m ／ 南北 {displayNumber(m.pos_y)}m</span>
                        </button>;
                    })}
                </div>)}
        </div>
    </section>;
}
