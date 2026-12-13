'use client';

import React, { useEffect, useRef, useState } from 'react';
import { DrawingImage } from '@/components/DrawingImage';
import type { MissingSymbol, ReadingOverlay } from '@/services/api';
import type { Member } from '@/store/useProjectStore';
import { positionKey, type UnplacedView } from './unplacedSymbols';

export interface DrawingMark {
    id: string;
    name: string;
    member: Member;
    severity: number;
    selected: boolean;
}

export type ReadingImageState = 'loading' | 'loaded' | 'failed' | 'unavailable';

interface Props {
    imageUrl: string | null;
    referenceOnly?: boolean;
    unavailableText?: string;
    regions?: number[][];
    overlay: ReadingOverlay | null;
    marks: DrawingMark[];
    /** 部材になっていない符号の印。表で今選んでいる表示（決めるもの・鉄骨・対象外にしたもの）の項目だけを渡す */
    missing: MissingSymbol[];
    /** 印の種類（色と、印に出す説明）。省くと「決めるもの」 */
    missingKind?: UnplacedView;
    /** 表で選んだ符号の位置（positionKey）。その印を目立たせて、そこへ寄せる */
    focusedMissing?: string[];
    onSelectMember: (id: string) => void;
    onImageStateChange?: (state: ReadingImageState) => void;
}

const STROKE = ['#f87171', '#fbbf24', '#38bdf8', '#34d399'];
const MIN_ZOOM = 1;
const MAX_ZOOM = 12;
// 部材になっていない符号の印。決めるものは赤、鉄骨と対象外にしたものは目立たない色（対象外にしたものは破線）
const LABEL_MARK: Record<UnplacedView, { fill: string; stroke: string; dash?: string; title: string }> = {
    decide: { fill: 'rgba(239,68,68,0.35)', stroke: '#dc2626', title: '部材になっていない符号' },
    steel: { fill: 'rgba(100,116,139,0.3)', stroke: '#475569', title: '鉄骨の符号（型枠の対象外）' },
    dismissed: { fill: 'rgba(148,163,184,0.2)', stroke: '#64748b', dash: '4 3', title: '対象外にした符号' },
};
// 表で選んだ符号の印（白い図面の上で、赤・灰色のどの印とも見分けがつく色）
const FOCUSED_LABEL_MARK = { fill: 'rgba(250,204,21,0.5)', stroke: '#b45309' };

interface PageRect { x: number; y: number; w: number; h: number }

function rectOf(member: Member, overlay: ReadingOverlay): PageRect {
    const width = member.width ?? 0;
    const depth = member.depth ?? 0;
    const xs = [member.pos_x - width / 2, member.pos_x + width / 2].map(x => overlay.x_scale * x + overlay.x_offset);
    const ys = [member.pos_y - depth / 2, member.pos_y + depth / 2].map(y => overlay.y_scale * y + overlay.y_offset);
    return { x: Math.min(...xs), y: Math.min(...ys), w: Math.abs(xs[1] - xs[0]), h: Math.abs(ys[1] - ys[0]) };
}

/** 頁の上の範囲（頁に対する割合）が、まわりに余裕をもって枠に収まる表示（拡大と位置） */
function viewToShow(box: HTMLElement, natural: { w: number; h: number }, rects: PageRect[]) {
    const x0 = Math.min(...rects.map(r => r.x));
    const y0 = Math.min(...rects.map(r => r.y));
    const x1 = Math.max(...rects.map(r => r.x + r.w));
    const y1 = Math.max(...rects.map(r => r.y + r.h));
    const fit = Math.min(box.clientWidth / natural.w, box.clientHeight / natural.h);
    const zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Math.min(
        box.clientWidth / (Math.max(x1 - x0, 0.02) * natural.w * fit * 1.6),
        box.clientHeight / (Math.max(y1 - y0, 0.02) * natural.h * fit * 1.6))));
    const scale = fit * zoom;
    return {
        zoom,
        x: box.clientWidth / 2 - ((x0 + x1) / 2) * natural.w * scale,
        y: box.clientHeight / 2 - ((y0 + y1) / 2) * natural.h * scale,
    };
}

/** 原図の上に、登録された部材を枠で重ねる。枠が図面の部材とずれていれば、読取か入力が違う */
export function ReadingDrawing(props: Props) {
    return <ReadingDrawingSource key={props.imageUrl} {...props} />;
}

function ReadingDrawingSource({
    imageUrl, referenceOnly, unavailableText, regions, overlay, marks, missing, missingKind = 'decide', focusedMissing, onSelectMember, onImageStateChange,
}: Props) {
    const frame = useRef<HTMLDivElement | null>(null);
    const [view, setView] = useState({ zoom: 1, x: 0, y: 0 });
    const [natural, setNatural] = useState<{ w: number; h: number } | null>(null);
    const [failed, setFailed] = useState(false);
    const [showMarks, setShowMarks] = useState(true);
    const [size, setSize] = useState('');
    const drag = useRef<{ x: number; y: number; vx: number; vy: number } | null>(null);

    useEffect(() => {
        onImageStateChange?.(!imageUrl ? 'unavailable' : failed ? 'failed' : natural ? 'loaded' : 'loading');
    }, [imageUrl, failed, natural, onImageStateChange]);

    // 根拠欄を開いた時や表示幅の切替後も、選んだ部材を表示枠の中心に収める。
    useEffect(() => {
        const box = frame.current;
        if (!box || typeof ResizeObserver === 'undefined') return;
        const observer = new ResizeObserver(() => setSize(`${box.clientWidth}x${box.clientHeight}`));
        observer.observe(box);
        return () => observer.disconnect();
    }, []);

    const regionRects = (regions ?? [])
        .filter(r => r.length === 4 && r.every(x => x >= 0 && x <= 1) && r[2] > r[0] && r[3] > r[1])
        .map(([x, y, right, bottom]) => ({ x, y, w: right - x, h: bottom - y }));
    const showRegions = () => {
        const box = frame.current;
        if (!box || !natural || !regionRects.length || !box.clientWidth || !box.clientHeight) return;
        setView(viewToShow(box, natural, regionRects));
    };
    useEffect(() => {
        showRegions();
        // 取込元は親の key で分かれる。初回表示時だけ範囲に寄せ、手動の拡大を保つ。
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [natural]);

    // 表で選んだ部材へ寄せる
    const selected = marks.filter(mark => mark.selected);
    const selectionKey = selected.map(mark => mark.id).join(',');
    useEffect(() => {
        const box = frame.current;
        if (!box || !overlay || !natural || !box.clientWidth || !box.clientHeight || selected.length === 0) return;
        setView(viewToShow(box, natural, selected.map(mark => rectOf(mark.member, overlay))));
        // 選択が変わった時だけ動かす（寸法の保存で画面が動かないように）
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [selectionKey, natural, overlay === null, size]);

    // 表で選んだ「部材になっていない符号」へ寄せる（符号の印は、頁の上の範囲をそのまま持っている）
    const focusedKeys = new Set(focusedMissing ?? []);
    const isFocused = (symbol: MissingSymbol) => focusedKeys.has(positionKey(symbol));
    const focusKey = missing.filter(isFocused).map(positionKey).join('|');
    useEffect(() => {
        const box = frame.current;
        const rects = missing.filter(isFocused).filter(symbol => symbol.bbox_2d?.length === 4).map(symbol => ({
            x: symbol.bbox_2d[0], y: symbol.bbox_2d[1],
            w: symbol.bbox_2d[2] - symbol.bbox_2d[0], h: symbol.bbox_2d[3] - symbol.bbox_2d[1],
        }));
        if (!box || !overlay || !natural || !box.clientWidth || !box.clientHeight || rects.length === 0) return;
        setView(viewToShow(box, natural, rects));
        // 選んだ符号が変わった時だけ動かす
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [focusKey, natural, overlay === null, size]);

    if (!imageUrl) {
        return <div className="flex h-full items-center justify-center p-4 text-sm text-zinc-400">
            {unavailableText ?? 'この階の部材に原図の記録がありません'}
        </div>;
    }
    if (failed) return <p role="alert" className="p-4 text-sm text-red-300">原図を読み込めませんでした</p>;
    const box = frame.current;
    const fit = natural && box ? Math.min(box.clientWidth / natural.w, box.clientHeight / natural.h) : 1;
    const scale = fit * view.zoom;
    const width = natural ? natural.w * scale : undefined;
    const height = natural ? natural.h * scale : undefined;

    return <div ref={frame} className="relative h-full w-full cursor-grab select-none overflow-hidden bg-white"
        onWheel={event => {
            const rect = event.currentTarget.getBoundingClientRect();
            const px = event.clientX - rect.left;
            const py = event.clientY - rect.top;
            setView(current => {
                const zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, current.zoom * (event.deltaY < 0 ? 1.2 : 1 / 1.2)));
                const ratio = zoom / current.zoom;
                return { zoom, x: px - (px - current.x) * ratio, y: py - (py - current.y) * ratio };
            });
        }}
        onPointerDown={event => { drag.current = { x: event.clientX, y: event.clientY, vx: view.x, vy: view.y }; }}
        onPointerMove={event => {
            if (!drag.current) return;
            const start = drag.current;
            setView(current => ({ ...current, x: start.vx + event.clientX - start.x, y: start.vy + event.clientY - start.y }));
        }}
        onPointerUp={() => { drag.current = null; }}
        onPointerLeave={() => { drag.current = null; }}>
        <div className="absolute left-0 top-0" style={{ transform: `translate(${view.x}px, ${view.y}px)`, width, height }}>
            <DrawingImage src={imageUrl} alt="原図" draggable={false} className="block h-full w-full" viewKey={`${view.zoom}/${size}`}
                onError={() => { setNatural(null); setFailed(true); }}
                onLoad={image => setNatural({ w: image.naturalWidth, h: image.naturalHeight })} />
            {natural && !!regionRects.length && showMarks && <svg className="pointer-events-none absolute inset-0 h-full w-full"
                viewBox="0 0 1 1" preserveAspectRatio="none" aria-label="選択した取込元の読取範囲">
                {regionRects.map((rect, i) => <rect key={i} x={rect.x} y={rect.y} width={rect.w} height={rect.h}
                    stroke="#6d28d9" strokeWidth={2} strokeDasharray="7 4" vectorEffect="non-scaling-stroke" fill="none" />)}
            </svg>}
            {natural && overlay && showMarks && <svg className="absolute inset-0 h-full w-full" viewBox="0 0 1 1" preserveAspectRatio="none" aria-label="部材の枠">
                {[...marks.filter(mark => !mark.selected), ...selected].filter(mark => (mark.member.width ?? 0) > 0 && (mark.member.depth ?? 0) > 0).map(mark => {
                    const rect = rectOf(mark.member, overlay);
                    return <rect key={mark.id} x={rect.x} y={rect.y} width={rect.w} height={rect.h}
                        fill={mark.selected ? 'rgba(14,165,233,0.25)' : 'transparent'} stroke={mark.selected ? '#0284c7' : STROKE[mark.severity]}
                        strokeWidth={mark.selected ? 2.5 : 1.2} vectorEffect="non-scaling-stroke" style={{ cursor: 'pointer' }}
                        onClick={event => { event.stopPropagation(); onSelectMember(mark.id); }}>
                        <title>{mark.name}</title>
                    </rect>;
                })}
                {/* 選んだ符号の印は後に描く（重なった時に上に出る） */}
                {[...missing.filter(symbol => !isFocused(symbol)), ...missing.filter(isFocused)].map((symbol, index) => {
                    const focused = isFocused(symbol);
                    const style = LABEL_MARK[missingKind];
                    return <rect key={`${positionKey(symbol)}:${index}`} data-label-mark={focused ? 'focused' : missingKind}
                        x={symbol.bbox_2d[0] - 0.004} y={symbol.bbox_2d[1] - 0.003}
                        width={symbol.bbox_2d[2] - symbol.bbox_2d[0] + 0.008} height={symbol.bbox_2d[3] - symbol.bbox_2d[1] + 0.006}
                        fill={focused ? FOCUSED_LABEL_MARK.fill : style.fill} stroke={focused ? FOCUSED_LABEL_MARK.stroke : style.stroke}
                        strokeWidth={focused ? 3.5 : 2} strokeDasharray={focused ? undefined : style.dash} vectorEffect="non-scaling-stroke">
                        <title>{style.title}: {symbol.symbol}</title>
                    </rect>;
                })}
            </svg>}
        </div>
        <div className="absolute right-2 top-2 flex gap-1 text-xs">
            {!!regionRects.length && <button type="button" className="rounded bg-violet-900 px-2 py-1 text-white"
                onClick={() => { setShowMarks(true); showRegions(); }}>読取範囲</button>}
            <button type="button" className="rounded bg-zinc-800 px-2 py-1 text-zinc-100" onClick={() => setView({ zoom: 1, x: 0, y: 0 })}>全体</button>
            {!referenceOnly && <button type="button" className="rounded bg-zinc-800 px-2 py-1 text-zinc-100" aria-pressed={showMarks}
                onClick={() => setShowMarks(value => !value)}>{showMarks ? '枠を隠す' : '枠を出す'}</button>}
        </div>
        {!natural && <p role="status" className="pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-zinc-600">図面を読み込んでいます…</p>}
        {!overlay && !referenceOnly && <p className="absolute bottom-2 left-2 rounded bg-zinc-900/90 px-2 py-1 text-xs text-zinc-200">
            図面と部材の位置を対応付けられないので、部材の枠は出ていません</p>}
    </div>;
}
