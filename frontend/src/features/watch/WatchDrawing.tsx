'use client';

import { useId, useLayoutEffect, useRef, useState } from 'react';
import { DrawingImage } from '@/components/DrawingImage';
import type { WatchSectionView, WatchSuspicion } from '@/services/api';

const button = 'rounded border border-sky-700 bg-sky-950/40 px-2 py-1 text-sky-100 hover:bg-sky-900 disabled:opacity-50';

function validHeading(item: WatchSectionView): boolean {
    const box = item?.bbox_2d;
    return typeof item?.view === 'string' && !!item.view.trim() && Array.isArray(box) && box.length === 4
        && box.every(value => Number.isFinite(value) && value >= 0 && value <= 1)
        && box[0] < box[2] && box[1] < box[3];
}

/** 図面名や符号から原図を推測しない。照合値がある場合は画像取得時にも同じ版を要求する。 */
export function canOpenDrawing(location: WatchSuspicion['location']): boolean {
    const { drawing_id: drawing, page, source_sha256: digest } = location;
    return Boolean(drawing && /^[a-zA-Z0-9_-]+$/.test(drawing) && Number.isSafeInteger(page) && page >= 1
        && (digest == null || /^[a-f0-9]{64}$/.test(digest)));
}

export function WatchDrawing({ projectId, location, open, onToggle, wide }: {
    projectId: string; location: WatchSuspicion['location']; open: boolean; onToggle: () => void; wide?: boolean;
}) {
    const id = useId();
    const { drawing_id: drawing, page, source_sha256: digest, section_view_boxes: boxes } = location;
    if (!canOpenDrawing(location)) return null;
    const src = `/api/projects/${encodeURIComponent(projectId)}/drawings/${drawing}/pages/${page}/image`
        + (digest ? `?source_sha256=${digest}` : '');
    const label = location.drawing ? `${location.drawing}　${page}頁` : `${page}頁`;
    const headings = digest && Array.isArray(boxes) ? boxes.slice(0, 24).filter(validHeading) : [];
    return <div className="mt-2">
        <button type="button" className={`${button} max-w-full break-all text-left`}
            aria-expanded={open} aria-controls={open ? id : undefined} onClick={onToggle}>
            {open ? '原図を閉じる' : '原図を見る'}　{label}
        </button>
        {open && <PagePreview key={src} id={id} src={src} label={label} headings={headings} wide={wide} />}
    </div>;
}

function PagePreview({ id, src, label, headings, wide }: {
    id: string; src: string; label: string; headings: WatchSectionView[]; wide?: boolean;
}) {
    const frame = useRef<HTMLDivElement>(null);
    const [state, setState] = useState<'loading' | 'loaded' | 'failed'>('loading');
    const [zoom, setZoom] = useState(1);
    const [focus, setFocus] = useState<number | null>(null);
    const box = focus == null ? null : headings[focus]?.bbox_2d;
    const x = box ? (box[0] + box[2]) / 2 : null;
    const y = box ? (box[1] + box[3]) / 2 : null;
    useLayoutEffect(() => {
        const view = frame.current;
        if (!view) return;
        if (x != null && y != null) {
            view.scrollLeft = x * view.scrollWidth - view.clientWidth / 2;
            view.scrollTop = y * view.scrollHeight - view.clientHeight / 2;
        } else if (zoom === 1) {
            view.scrollLeft = view.scrollTop = 0;
        }
    }, [x, y, zoom]);

    if (state === 'failed') return <p id={id} role="alert" className="mt-1 text-red-300">
        原図を開けませんでした。図面の版と権限を確認し、この画面を開き直してください。
    </p>;
    return <div id={id} className="mt-1 rounded bg-gray-950 p-2">
        {state === 'loading' && <p role="status">原図を読み込んでいます…</p>}
        {state === 'loaded' && <div className="mb-2 flex flex-wrap items-center gap-1.5">
            <button type="button" className={button} onClick={() => { setFocus(null); setZoom(1); }}>初期表示</button>
            <button type="button" className={button} disabled={zoom === 1} onClick={() => setZoom(zoom / 2)}>縮小</button>
            <span className="w-10 text-center tabular-nums">{zoom * 100}%</span>
            <button type="button" className={button} disabled={zoom === 8} onClick={() => setZoom(zoom * 2)}>拡大</button>
            {headings.length > 0 && <div role="group" aria-label="断面の見出しへ移動" className="flex w-full flex-wrap items-center gap-1.5">
                <span>断面の見出し</span>
                {headings.map((item, i) => (
                    <button key={i} type="button" aria-pressed={focus === i}
                        className={focus === i ? 'rounded bg-amber-300 px-2 py-1 text-gray-950' : button}
                        onClick={() => { setFocus(i); setZoom(4); }}>
                        {i + 1}　{item.view}
                    </button>
                ))}
            </div>}
        </div>}
        <div ref={frame} tabIndex={0} role="region" aria-label={label} className={wide ? 'max-h-[30vh] overflow-auto lg:max-h-[60vh]' : 'max-h-[44vh] overflow-auto'}>
            <div className="relative" style={{ width: `${zoom * 100}%` }}>
                <DrawingImage src={src} alt={label} className="block h-auto w-full bg-white"
                    viewKey={zoom} onLoad={() => setState('loaded')} onError={() => setState('failed')} />
                {state === 'loaded' && headings.map(({ bbox_2d: [left, top, right, bottom] }, i) => (
                    <span key={i} aria-hidden="true" data-testid="watch-heading-mark"
                        className={`pointer-events-none absolute outline outline-2 outline-offset-2 ${focus === i
                            ? 'bg-amber-300/30 outline-orange-700' : 'outline-sky-700'}`}
                        style={{ left: `${left * 100}%`, top: `${top * 100}%`,
                            width: `${(right - left) * 100}%`, height: `${(bottom - top) * 100}%` }} />
                ))}
            </div>
        </div>
    </div>;
}
