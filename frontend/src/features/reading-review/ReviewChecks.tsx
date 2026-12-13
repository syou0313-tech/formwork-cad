import { useEffect, useId, useMemo, useState } from 'react';
import { memberTypeLabel } from '@/constants/memberTypes';
import type { ReadingReviewData, ReviewSource } from '@/services/api';
import type { Grid, Member } from '@/store/useProjectStore';
import { displayNumber, valuesOf } from './readingReviewModel';
import type { ReviewDetail } from './MemberEvidence';

function sourceTitle(source: ReviewSource, index: number) {
    const regions = source.region_count > 0 ? `・指定範囲 ${source.region_count}か所` : '';
    const page = source.page === null ? '頁不明' : `${source.page}ページ`;
    return `${index + 1}　${source.filename || '図面名の記録なし'}・${page}${regions}・${source.member_ids.length}部材`;
}

export function SourcePicker({ sources, sourceId, manualCount, onChange, busy, referenceOnly }: {
    sources: ReviewSource[]; sourceId: string | null; manualCount: number;
    onChange: (id: string | null) => void; busy: boolean; referenceOnly?: boolean;
}) {
    const index = sources.findIndex(source => source.id === sourceId);
    const source = sources[index];
    const manualTitle = `${referenceOnly ? '手入力・仮配置' : '原図の指定なし'}・${manualCount}部材`;
    const title = source ? sourceTitle(source, index) : manualTitle;
    return <div className="shrink-0 space-y-1 border-b border-zinc-700 bg-zinc-900 px-3 py-2 text-xs">
        <label className="flex items-center gap-2">
            <span className="shrink-0 font-semibold text-zinc-200">{referenceOnly ? '部材の取込元' : '照合する原図'}</span>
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

type Origin = { sourceId: string | null };
type CompareProps = {
    review: ReadingReviewData; members: Member[]; selectedId?: string;
    onSelect: (id: string) => void; busy: boolean; sourceFilter: Origin | null;
    details?: Map<string, ReviewDetail>; grids?: Grid[]; viewed: Map<ReviewDetail, string>;
    stale: boolean; updating: boolean;
};

function quantity(detail: ReviewDetail | undefined, updating: boolean, stale: boolean) {
    if (updating) return '数量を更新中';
    if (detail?.calculation_status === 'excluded') return '積算に含めていません';
    if ((detail?.calculation_status !== 'calculated' && detail?.calculation_status !== 'provisional')
        || !Number.isFinite(detail.formwork_area) || !Number.isFinite(detail.concrete_volume)) return '数量は未取得・未確定';
    const note = [stale && '変更前', detail.calculation_status === 'provisional' && '仮'].filter(Boolean).join('・');
    return `${note ? note + '　' : ''}型枠 ${detail.formwork_area.toFixed(2)}㎡ ／ 体積 ${detail.concrete_volume.toFixed(3)}m³`;
}

function metres(n: number | null, kind: 'position' | 'dimension' = 'dimension') {
    return Number.isFinite(n) ? `${displayNumber(n, kind)}m` : '不明';
}

const decisions = { same: '同じ部材', separate: '別の部材', later: '保留' };

/** 比較画面の案内だけ。選択では数量も確認状態も変えず、閉じた後も候補に残す。 */
function PairDecision({ ids, ready, busy, onSelect }: {
    ids: string[]; ready: boolean; busy: boolean; onSelect: CompareProps['onSelect'];
}) {
    const [decision, setDecision] = useState<keyof typeof decisions | null>(null);
    useEffect(() => { if (!ready) setDecision(value => value === 'later' ? value : null); }, [ready]);
    return <div className="mt-2 space-y-1 text-sm">
        <div className="flex flex-wrap items-center gap-2">
            <span>この2部材は同じですか？</span>
            {(Object.keys(decisions) as (keyof typeof decisions)[]).map(key =>
                <button key={key} type="button" className={`${button} aria-pressed:border-amber-400 aria-pressed:bg-amber-950`}
                    disabled={busy || (key !== 'later' && !ready)} aria-pressed={decision === key}
                    onClick={() => setDecision(key)}>{decisions[key]}</button>)}
            <span className="text-xs text-zinc-300">この比較中の案内のみ。数量は変わりません。</span>
        </div>
        <div role="status" className="text-amber-100">
            {decision === 'later' ? '保留します。次に開いた時も候補一覧から照合できます。'
                : !ready ? '両方の部材を選び、それぞれの原図と「計算根拠を見る」を開いてください。照合できない場合は保留してください。'
                    : decision === 'same' ? <>
                        <p>残す部材を決め、相手の行と影響範囲を確かめてください。ここでは行を選ぶだけです。</p>
                        <div className="mt-1 flex flex-wrap gap-2">{ids.map((id, i) =>
                            <button type="button" key={id} disabled={busy} onClick={() => onSelect(id)}
                                className={button}>{2 - i}を残す場合は{i + 1}の行を見る</button>)}</div>
                    </> : decision === 'separate' ? '両方を残します。原点・位置にずれがある場合はそれぞれの行で修正してください。'
                        : '図番、改訂、原点と通り芯を照合してから判断してください。'}
        </div>
    </div>;
}

/** 部材の表は階全体。原図を切り替えても比較中の組と絞り込みを残す。 */
export function OverlapChecks({ review, members, selectedId, onSelect, busy, sourceFilter, details, grids, viewed, stale, updating }: CompareProps) {
    const [open, setOpen] = useState(!!sourceFilter);
    const [origin, setOrigin] = useState(sourceFilter);
    const [query, setQuery] = useState('');
    const [page, setPage] = useState(0);
    const panelId = useId();
    useEffect(() => {
        setOrigin(sourceFilter);
        if (sourceFilter) { setOpen(true); setQuery(''); setPage(0); }
    }, [sourceFilter]);
    const memberMap = useMemo(() => new Map(members.filter(m => !m.is_deleted).map(m => [m.id, m])), [members]);
    const gridLabels = useMemo(() => new Map(grids?.map(g => [g.id, g.label])), [grids]);
    const sources = useMemo(() => {
        const map = new Map<string, { source: ReviewSource; index: number }>();
        review.sources?.forEach((source, i) => source.member_ids.forEach(id => map.set(id, { source, index: i + 1 })));
        return map;
    }, [review.sources]);
    const overlaps = review.overlaps;
    const count = useMemo(() => new Set(overlaps?.flatMap(g => g.member_ids)).size, [overlaps]);
    const term = normalize(query);
    const filtered = useMemo(() => {
        if (!term && !origin) return overlaps;
        return overlaps?.filter(group => (!origin || group.member_ids.some(id =>
            (sources.get(id)?.source.id ?? null) === origin.sourceId)) && (!term || group.member_ids.some(id => {
            const m = memberMap.get(id);
            return m && normalize(`${m.name} ${memberTypeLabel(m.type)}`).includes(term);
        })));
    }, [overlaps, term, memberMap, origin, sources]);
    if (!overlaps) return <p className="border-b border-zinc-800 px-3 py-1 text-xs text-zinc-300">二重計上の照合結果を取得できませんでした。</p>;
    if (!overlaps.length) return <p className="border-b border-zinc-800 px-3 py-1.5 text-xs text-zinc-300">
        この階の二重計上候補は 0 組です。位置を比較できた部材が対象です。
    </p>;
    const start = Math.max(0, Math.min(page, Math.ceil(filtered.length / PAGE_SIZE) - 1)) * PAGE_SIZE;
    const originIndex = review.sources?.findIndex(source => source.id === origin?.sourceId) ?? -1;
    return <section aria-label="二重計上の確認" className="flex max-h-[48%] shrink-0 flex-col border-b border-amber-800/70 bg-amber-950/25 text-xs">
        <div className="flex flex-wrap items-center gap-2 px-2 py-1.5">
            <strong className="text-sm text-amber-200">二重計上の疑い　この階で {overlaps.length} 組・{count} 部材</strong>
            <span className="text-zinc-300">候補を含む符号は一括確認から外しています。</span>
            <button type="button" className={`ml-auto ${button}`} aria-expanded={open} aria-controls={panelId}
                onClick={() => setOpen(!open)}>{open ? '比較を閉じる' : '候補を比較'}</button>
        </div>
        <div hidden={!open} id={panelId} className="min-h-0 overflow-auto border-t border-zinc-800 bg-zinc-950/60">
            <div className="sticky top-0 flex flex-wrap items-center gap-2 bg-zinc-900 px-2 py-1.5">
                <input type="search" value={query} placeholder="符号・種類で絞り込み" aria-label="二重計上候補の符号・種類で絞り込み"
                    className="w-40 rounded border border-zinc-600 bg-zinc-950 px-2 py-1"
                    onChange={event => { setQuery(event.target.value); setPage(0); }} />
                {origin && <span className="text-sky-200">
                    {originIndex >= 0 ? `取込元 ${originIndex + 1}` : '原図の指定なし'}を含む組
                    <button type="button" className="ml-2 underline" onClick={() => { setOrigin(null); setPage(0); }}>絞り込みを解除</button>
                </span>}
                <span aria-live="polite" className="tabular-nums">{filtered.length
                    ? `${start + 1}–${Math.min(start + PAGE_SIZE, filtered.length)} / ${filtered.length} 組` : '該当する組はありません'}</span>
                {filtered.length > PAGE_SIZE && <>
                    <button type="button" className={button} disabled={!start} onClick={() => setPage(start / PAGE_SIZE - 1)}>前の10組</button>
                    <button type="button" className={button} disabled={start + PAGE_SIZE >= filtered.length}
                        onClick={() => setPage(start / PAGE_SIZE + 1)}>次の10組</button>
                </>}
            </div>
            {open && filtered.slice(start, start + PAGE_SIZE).map((group, i) => {
                const ids = group.member_ids;
                const hasProof = (id: string) => {
                    const source = sources.get(id)?.source;
                    const detail = details?.get(id);
                    return !!source && !!memberMap.get(id) && !!detail && viewed.get(detail) === source.id
                        && !stale && !updating && detail.calculation_status === 'calculated'
                        && Number.isFinite(detail.formwork_area) && Number.isFinite(detail.concrete_volume);
                };
                return <div className="border-t border-zinc-800 px-2 py-2" key={group.basis + ids.join('|')}>
                    <p className="mb-1 text-zinc-300">
                        <span className="mr-2 text-amber-200">{start + i + 1}　{group.basis === 'drawing' ? '原図上の位置' : '部材の位置'}</span>
                        {group.reason}
                    </p>
                    <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,16rem),1fr))] gap-2">
                        {ids.map((id, j) => {
                            const m = memberMap.get(id);
                            const item = sources.get(id);
                            const source = item?.source;
                            if (!m) return <span key={id} className="text-amber-200">部材を再読込してください</span>;
                            const v = valuesOf(m);
                            const grid = [gridLabels.get(m.grid_id_x), gridLabels.get(m.grid_id_y)].filter(Boolean).join('・');
                            return <button type="button" disabled={busy} key={id} aria-pressed={selectedId === id} onClick={() => onSelect(id)}
                                className={`${button} break-all text-left leading-relaxed tabular-nums aria-pressed:border-sky-400 aria-pressed:bg-sky-950`}>
                                <span className="font-semibold text-sky-200">{j + 1}　{m.name || '符号なし'}　{memberTypeLabel(m.type)}</span>
                                <span className="ml-2">{item ? `取込元 ${item.index}` : '取込元不明'}</span>
                                {hasProof(id) && <span className="ml-2 text-emerald-300">根拠を表示済み</span>}
                                <span className="block">{source?.filename || '図面名不明'}　{source?.page ? `${source.page}頁` : '頁不明'}　通り芯 {grid || '未指定'}</span>
                                <span className="block">東西 {metres(v.x, 'position')} ／ 南北 {metres(v.y, 'position')} ／ 天端 {metres(v.top)}</span>
                                <span className="block">幅 {metres(v.a)} ／ 長さ {metres(v.b)} ／ 高さ {metres(v.h)}</span>
                                <span className="block text-sm">{quantity(details?.get(id), updating, stale)}</span>
                            </button>;
                        })}
                    </div>
                    {ids.length === 2 ? <PairDecision ids={ids} ready={ids.every(hasProof)} busy={busy} onSelect={onSelect} />
                        : <p className="mt-2 text-amber-200">重なりが連鎖した組です。全員が同じ部材とは限りません。原図と計算根拠を1部材ずつ照合してください。</p>}
                </div>;
            })}
        </div>
    </section>;
}
