'use client';

import { useEffect, useRef, useState, type PointerEvent } from 'react';
import { drawingsApi, type JwwPreview, type JwwRegion, type JwwSelection } from '@/services/api';
import { formatApiError } from '@/constants/errorMessages';

type Source = string | File;
type Choice = { selection: JwwSelection; image: string };
type State = { source: Source | null; projectId?: string; editing: boolean; choice?: Choice };

export function isStoredJww(drawing: { mime?: string; filename: string }): boolean {
    return drawing.mime ? drawing.mime === 'application/x-jww' : /\.jww$/i.test(drawing.filename);
}

// File はファイル名や更新時刻ではなくオブジェクト自体で区別する。原本とプレビューは永続化しない。
export function useJwwRegions(projectId: string | undefined, source: Source | null) {
    const [state, set] = useState<State>({ projectId, source, editing: false });
    const current = state.source === source && state.projectId === projectId;
    if (!current) set({ source, projectId, editing: false });
    const choice = current ? state.choice : undefined;
    const editing = current && state.editing;
    return {
        editing, selection: choice?.selection, image: choice?.image,
        editor: projectId && source ? (
            <section aria-label="JWWの読取範囲" className="w-full space-y-2 rounded-lg border border-slate-600 bg-slate-900 p-3 text-left text-xs text-slate-200">
                <div className="flex flex-wrap items-center justify-between gap-2">
                    <b className="text-sm">読取範囲　{choice ? choice.selection.regions.length + 'か所' : '図面全体'}</b>
                    {!editing && <div className="flex gap-2">
                        {choice && <button type="button" className={button} onClick={() => set({ source, projectId, editing: false })}>指定を解除</button>}
                        <button type="button" className={primary} onClick={() => set({ source, projectId, editing: true, choice })}>
                            {choice ? '範囲を変更' : '範囲を選ぶ'}
                        </button>
                    </div>}
                </div>
                {editing ? <Editor projectId={projectId} source={source} initial={choice}
                    close={result => set({ projectId, source, editing: false, choice: result })} /> :
                    choice ? <>
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img alt="読み取る部分" className="mx-auto max-h-40 rounded bg-white" src={choice.image} />
                        <p className="text-amber-200">選択の外側と、離れた枠の間は読みません。寸法線・通り芯も枠内に含めてください。</p>
                    </> : <p>図面が小さく見えるときや、同じ図面に複数の図があるときに指定できます。</p>}
            </section>
        ) : null,
    };
}

const button = 'rounded border border-slate-500 px-2.5 py-1.5 hover:bg-slate-700 disabled:opacity-40';
const primary = 'rounded bg-indigo-600 px-3 py-2 text-white font-semibold hover:bg-indigo-500 disabled:opacity-40';
type Point = { x: number; y: number };
const imageUrl = (view: JwwPreview) => 'data:image/png;base64,' + view.image;
const rect = (a: Point, b: Point): JwwRegion => ({
    x1: Math.min(a.x, b.x), y1: Math.min(a.y, b.y), x2: Math.max(a.x, b.x), y2: Math.max(a.y, b.y),
});

function pointer(e: PointerEvent<HTMLDivElement>, v: JwwPreview): Point {
    const box = e.currentTarget.getBoundingClientRect();
    const px = (e.clientX - box.left) / box.width * v.image_width;
    const py = (e.clientY - box.top) / box.height * v.image_height;
    const { min_x, max_x, min_y, max_y } = v.bbox;
    return {
        x: Math.max(min_x, Math.min(max_x, min_x + (px - v.margin_pixels) / v.scale_pixels_per_unit)),
        y: Math.max(min_y, Math.min(max_y, max_y - (py - v.margin_pixels) / v.scale_pixels_per_unit)),
    };
}

function frame(r: JwwRegion, v: JwwPreview) {
    const scale = v.scale_pixels_per_unit;
    return {
        left: ((r.x1 - v.bbox.min_x) * scale + v.margin_pixels) * 100 / v.image_width + '%',
        top: ((v.bbox.max_y - r.y2) * scale + v.margin_pixels) * 100 / v.image_height + '%',
        width: (r.x2 - r.x1) * scale * 100 / v.image_width + '%',
        height: (r.y2 - r.y1) * scale * 100 / v.image_height + '%',
    };
}

function Editor({ projectId, source, initial, close }: {
    projectId: string; source: Source; initial?: Choice; close: (choice?: Choice) => void;
}) {
    const [full, setFull] = useState<JwwPreview>();
    const [detail, setDetail] = useState<JwwPreview>();
    const [focus, setFocus] = useState<JwwPreview>();
    const [regions, setRegions] = useState<JwwRegion[]>(initial?.selection.regions ?? []);
    const [start, setStart] = useState<Point>();
    const [cursor, setCursor] = useState<Point>();
    const [zoom, setZoom] = useState(1);
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);
    const request = useRef<AbortController | null>(null);
    const down = useRef<{ point: Point; x: number; y: number; id: number } | null>(null);
    const [retry, setRetry] = useState(0);
    const view = detail ?? focus ?? full;
    useEffect(() => {
        const controller = new AbortController();
        request.current = controller;
        setLoading(true);
        setError('');
        // Strict Mode の再マウントや即時キャンセルで、同じ大容量原図を二重に展開しない。
        Promise.resolve().then(() => controller.signal.aborted ? undefined :
            drawingsApi.jwwPreview(projectId, source, null, controller.signal)).then(data => {
            if (!data || controller.signal.aborted) return;
            if (initial && initial.selection.source_sha256 !== data.source_sha256) {
                setRegions([]);
                setError('原図が変更されました。範囲を選び直してください。');
            }
            setFull(data);
        }).catch(e => {
            if (!controller.signal.aborted) setError(formatApiError(e, '原図を表示できません。もう一度お試しください。'));
        }).finally(() => { if (!controller.signal.aborted) setLoading(false); });
        return () => request.current?.abort();
    }, [projectId, source, initial, retry]);

    const clearPointer = () => { down.current = null; setStart(undefined); setCursor(undefined); };
    const update = (next: JwwRegion[]) => {
        setRegions(next);
        setDetail(undefined);
        setError('');
        clearPointer();
    };
    const check = async (selected: JwwRegion[]) => {
        if (!full || loading || !selected.length) return;
        clearPointer();
        const controller = new AbortController();
        request.current = controller;
        setLoading(true);
        setError('');
        try {
            const result = await drawingsApi.jwwPreview(projectId, source, {
                source_sha256: full.source_sha256, regions: selected,
            }, controller.signal);
            if (!controller.signal.aborted) {
                if (result.source_sha256 !== full.source_sha256 || !result.jww_regions.length) {
                    setError('範囲を照合できません。原図から選び直してください。');
                    return;
                }
                setDetail(result);
                setRegions(result.jww_regions);
                setZoom(1);
            }
        } catch (e) {
            if (!controller.signal.aborted) setError(formatApiError(e, '指定した範囲を表示できません。範囲を見直してください。'));
        } finally { if (!controller.signal.aborted) setLoading(false); }
    };
    const add = (r: JwwRegion) => {
        clearPointer();
        if (![r.x1, r.x2, r.y1, r.y2].every(Number.isFinite) || r.x1 >= r.x2 || r.y1 >= r.y2) {
            setError('左下と右上が異なる範囲を選んでください。');
            return;
        }
        if (regions.length >= 16) { setError('一度に選べるのは16か所までです。'); return; }
        if (regions.some(t => t.x1 === r.x1 && t.x2 === r.x2 && t.y1 === r.y1 && t.y2 === r.y2)) {
            setError('同じ範囲がすでに選ばれています。');
            return;
        }
        update([...regions, r]);
    };

    return <>
        <p>同じ種類・同じ階の図を選んでください。表示の拡大は図面の縮尺に影響しません。</p>
        {full?.jww_region_warning && !detail && !focus && <p className="text-amber-200">{full.jww_region_warning}</p>}
        {full?.suggested_region && !detail && !focus && !regions.length &&
            <button type="button" className={button} disabled={loading} onClick={() => void check([full.suggested_region!])}>本体の候補を拡大して確認</button>}
        {focus && !detail && <p className="text-sky-200">拡大した図の中で、必要な部分を選び直してください。</p>}
        {view && <>
            <div className="flex flex-wrap items-center justify-between gap-1">
                <span aria-live="polite">{detail ? '読取イメージ' : start ? '対角の点を選択' : 'ドラッグ、または対角の2点をクリック'}</span>
                <div className="flex gap-1">{[1, 2, 4].map(z =>
                    <button key={z} type="button" aria-pressed={zoom === z} className={button + ' aria-pressed:bg-indigo-700'}
                        onClick={() => setZoom(z)}>{z}倍</button>)}</div>
            </div>
            <div className="max-h-[44vh] overflow-auto rounded bg-slate-700">
                <div className="mx-auto" style={{ width: zoom * 100 + '%', maxWidth: (view.image_width / view.image_height * 44 * zoom) + 'vh' }}>
                    <div data-testid="jww-canvas" className={'relative select-none overflow-hidden bg-white ' +
                        (detail || loading ? '' : 'touch-none cursor-crosshair')}
                        onPointerDown={e => {
                            if (detail || loading || e.button !== 0 || down.current) return;
                            e.currentTarget.setPointerCapture?.(e.pointerId);
                            const point = pointer(e, view);
                            down.current = { point, x: e.clientX, y: e.clientY, id: e.pointerId };
                            if (!start) setStart(point);
                            setCursor(point);
                        }}
                        onPointerMove={e => { if (start && (!down.current || down.current.id === e.pointerId)) setCursor(pointer(e, view)); }}
                        onPointerCancel={clearPointer}
                        onPointerUp={e => {
                            const origin = down.current;
                            if (!origin || origin.id !== e.pointerId) return;
                            down.current = null;
                            const end = pointer(e, view);
                            if (start && start !== origin.point) add(rect(start, end));
                            else if (Math.hypot(origin.x - e.clientX, origin.y - e.clientY) >= 4) add(rect(origin.point, end));
                        }}>
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img alt={detail ? '選択した範囲の確認図' : '範囲指定用の原図'} src={imageUrl(view)}
                            width={view.image_width} height={view.image_height} draggable={false} className="pointer-events-none block w-full" />
                        {!detail && regions.map((r, i) => <div key={i} style={frame(r, view)}
                            className="pointer-events-none absolute border-2 border-indigo-600 bg-indigo-500/15">
                            <span className="absolute left-0 top-0 bg-indigo-700 px-1 font-bold text-white">{i + 1}</span>
                        </div>)}
                        {start && cursor && <div style={frame(rect(start, cursor), view)}
                            className="pointer-events-none absolute min-h-1 min-w-1 border-2 border-dashed border-sky-600 bg-sky-400/20" />}
                    </div>
                </div>
            </div>
            {!detail && <details>
                <summary className="cursor-pointer py-1 text-indigo-200">座標で追加（原図の座標）</summary>
                <p className="break-all py-1">X {view.bbox.min_x} 〜 {view.bbox.max_x}　Y {view.bbox.min_y} 〜 {view.bbox.max_y}</p>
                <form className="flex flex-wrap items-end gap-1" onSubmit={e => {
                    e.preventDefault();
                    const data = new FormData(e.currentTarget);
                    const num = (key: string) => Number(data.get(key));
                    add({ x1: num('x1'), y1: num('y1'), x2: num('x2'), y2: num('y2') });
                }}>
                    {(['x1', 'y1', 'x2', 'y2'] as const).map((key, i) => <label key={key} className="flex min-w-20 flex-1 flex-col gap-1">
                        {['左 X', '下 Y', '右 X', '上 Y'][i]}
                        <input name={key} required type="number" step="any" disabled={loading}
                            min={key[0] === 'x' ? view.bbox.min_x : view.bbox.min_y} max={key[0] === 'x' ? view.bbox.max_x : view.bbox.max_y}
                            className="w-full rounded border border-slate-500 bg-slate-950 p-1.5" />
                    </label>)}
                    <button type="submit" disabled={loading} className={button}>範囲を追加</button>
                </form>
            </details>}
            {!detail && <div className="flex min-h-8 flex-wrap items-center gap-1">
                <span>{regions.length} / 16か所</span>
                {regions.map((r, i) => <button type="button" key={i} disabled={loading}
                    className={button} onClick={() => update(regions.filter(t => t !== r))}>範囲{i + 1}を外す</button>)}
                {start && <button type="button" className={button} onClick={clearPointer}>始点を取り消す</button>}
            </div>}
            {detail && <p className="text-amber-200">{detail.jww_regions.length}か所の枠内だけを読みます。寸法線や部材が途中で切れていないか確認してください。</p>}
        </>}
        {loading && <p role="status">原図から描画しています…</p>}
        {error && <p role="alert" className="text-amber-200">{error}</p>}
        <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className={button} onClick={() => close(initial)}>キャンセル</button>
            {!full && !loading && <button type="button" className={button} onClick={() => setRetry(n => n + 1)}>再表示</button>}
            {(detail || focus) && <button type="button" disabled={loading} className={button}
                onClick={() => { setFocus(undefined); setZoom(1); update(regions); }}>全体へ戻る</button>}
            {detail ? <>
                {detail.jww_regions.length === 1 && <button type="button" className={button}
                    onClick={() => { setFocus(detail); setZoom(1); update([]); }}>拡大図の中で選び直す</button>}
                <button type="button" className={primary} onClick={() => close({
                    selection: { source_sha256: detail.source_sha256, regions: detail.jww_regions }, image: imageUrl(detail),
                })}>この範囲を使用</button>
            </> : full && <button type="button" className={primary} disabled={loading || !regions.length || !!start}
                onClick={() => void check(regions)}>選択範囲を確認</button>}
        </div>
    </>;
}
