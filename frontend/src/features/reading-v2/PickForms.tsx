'use client';

import { useEffect, useState, type MouseEvent, type ReactNode } from 'react';
import {
    paperOf, pixelOf,
    type AnswerFields, type CropFrame, type GapMaterial, type OutlineMaterial, type PaperPoint, type PointMaterial,
} from './readingV2ViewApi';
import type { SaveAnswer } from './QuestionDetails';

/** 切り出しと、画素を紙の pt に直す材料を読み込む（問いの切り出し API）。 */
export type LoadCrop = () => Promise<{ blob: Blob; frame: CropFrame | null }>;

/** 指した点を、近くの指す先（交点・開いた端・外形の頂点）に合わせる画面上の距離。 */
const SNAP_PX = 12;
const MARK = { target: '#146451', picked: '#c2410c' };
const distance = (a: number[], b: number[]) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const mm = (value: number) => `${Math.round(value).toLocaleString('ja-JP')} mm`;

type Overlay = { targets: PaperPoint[]; shapes?: PaperPoint[][]; picked: PaperPoint[]; closed?: boolean };

/**
 * 切り出しの上を押して紙の pt を返す。画素の換算は API が返した X-Crop-Frame（q8_view.crop_frame）だけを使う。
 * 指す先が画面上で SNAP_PX 以内なら、その位置（段が問いに残した紙の pt）に合わせる。
 */
function PickImage({ loadCrop, overlay, onPick, label, onFrame }: {
    loadCrop: LoadCrop; overlay: Overlay; label: string;
    /** snapped は指す先（印）に合わせた時 true。 */
    onPick: (point: PaperPoint, snapped: boolean) => void;
    /** 読み込んだ切り出しの範囲を知らせる（ボタンの並べ替えに使う）。 */
    onFrame?: (frame: CropFrame) => void;
}) {
    const [state, setState] = useState<{ url: string; frame: CropFrame } | 'failed' | 'no-frame' | null>(null);
    const [attempt, setAttempt] = useState(0);
    useEffect(() => {
        let active = true;
        let objectUrl = '';
        setState(null);
        loadCrop().then(({ blob, frame }) => {
            if (!active) return;
            if (!frame) { setState('no-frame'); return; }
            objectUrl = URL.createObjectURL(blob);
            setState({ url: objectUrl, frame });
            onFrame?.(frame);
        }).catch(() => { if (active) setState('failed'); });
        return () => { active = false; if (objectUrl) URL.revokeObjectURL(objectUrl); };
    }, [loadCrop, attempt]);
    if (state === null) return <p role="status">図を読み込み中</p>;
    if (state === 'failed') return <p role="alert">図を表示できません。 <button type="button" onClick={() => setAttempt(n => n + 1)}>再試行</button></p>;
    if (state === 'no-frame') return <p role="alert">図の位置の対応を受け取れませんでした。画面を読み込み直してください</p>;
    const { url, frame } = state;
    const [width, height] = frame.size_px;
    const px = (point: PaperPoint) => pixelOf(frame, point);
    const pick = (event: MouseEvent<HTMLImageElement>) => {
        const box = event.currentTarget.getBoundingClientRect();
        if (!box.width || !box.height) return;
        const ratio = width / box.width;
        const pixel = [(event.clientX - box.left) * ratio, (event.clientY - box.top) * (height / box.height)];
        const near = overlay.targets.map(point => ({ point, gap: distance(px(point), pixel) / ratio }))
            .filter(item => item.gap <= SNAP_PX).sort((a, b) => a.gap - b.gap)[0];
        onPick(near ? near.point : paperOf(frame, pixel), Boolean(near));
    };
    return <div style={{ position: 'relative' }}>
        <img src={url} alt={label} onClick={pick} style={{ width: '100%', display: 'block', cursor: 'crosshair' }} />
        <svg viewBox={`0 0 ${width} ${height}`} aria-hidden="true"
            style={{ position: 'absolute', inset: 0, width: '100%', height: '100%', pointerEvents: 'none' }}>
            {overlay.shapes?.map((shape, i) => <polygon key={i} points={shape.map(p => px(p).join(',')).join(' ')}
                fill="none" stroke={MARK.target} strokeWidth={3} strokeDasharray="8 4" />)}
            {overlay.targets.map((p, i) => <circle key={i} cx={px(p)[0]} cy={px(p)[1]} r={9} fill="none" stroke={MARK.target} strokeWidth={3} />)}
            {overlay.picked.length > 1 && <polyline fill="none" stroke={MARK.picked} strokeWidth={4}
                points={[...overlay.picked, ...(overlay.closed ? [overlay.picked[0]] : [])].map(p => px(p).join(',')).join(' ')} />}
            {overlay.picked.map((p, i) => <circle key={i} cx={px(p)[0]} cy={px(p)[1]} r={6} fill={MARK.picked} />)}
        </svg>
    </div>;
}

function Picker({ legend, payload, onSave, busy, children }: {
    legend: string; payload: AnswerFields | null; onSave: SaveAnswer; busy: boolean; children: ReactNode;
}) {
    const [refused, setRefused] = useState('');
    const submit = async () => {
        if (!payload || busy) return;
        setRefused('');
        const reason = await onSave({ fields: payload });
        if (reason) setRefused(reason);
    };
    return <form onSubmit={e => { e.preventDefault(); void submit(); }}>
        <fieldset disabled={busy}><legend>{legend}</legend>
            {children}
            {refused && <p role="alert">保存できませんでした。{refused}</p>}
            <button type="submit" disabled={!payload || busy}>回答を保存</button>
        </fieldset>
    </form>;
}

/**
 * 交点のボタン。名前は通り（X2-Y3 など）。切り出しの中の交点を先に、切り出しの中心から近い順に並べる。
 * 切り出しの外の交点は印が見えないので、その旨を添える。
 */
function crossingButtons(material: PointMaterial, frame: CropFrame | null) {
    const box = frame?.box_pt;
    const center = box ? [(box[0] + box[2]) / 2, (box[1] + box[3]) / 2] : null;
    return material.交点_紙pt.map((point, i) => ({
        point, name: material.交点の名前?.[i] || `${i + 1}`,
        inside: !box || (box[0] <= point[0] && point[0] <= box[2] && box[1] <= point[1] && point[1] <= box[3]),
        gap: center ? distance(center, point) : i,
    })).sort((a, b) => Number(b.inside) - Number(a.inside) || a.gap - b.gap);
}

const pt = (point: PaperPoint) => `(${point.map(v => v.toFixed(1)).join(', ')}) pt`;

/** 第5段の支えの位置。交点を指す問いは交点に合わせ、交点から遠い点は確かめてから送る。 */
export function PointPick({ material, loadCrop, onSave, busy }: {
    material: PointMaterial; loadCrop: LoadCrop; onSave: SaveAnswer; busy: boolean;
}) {
    const [point, setPoint] = useState<PaperPoint | null>(null);
    const [confirmed, setConfirmed] = useState(false);
    const [frame, setFrame] = useState<CropFrame | null>(null);
    const scale = material.縮尺_mm_per_紙pt;
    const shapes = material.四角_紙pt ?? [];
    const nearest = point && material.交点_紙pt.length
        ? Math.min(...material.交点_紙pt.map(c => distance(c, point) * scale)) : null;
    const onCrossing = nearest != null && nearest <= material.交点の許容_mm;
    const far = !shapes.length && material.交点の外 && !onCrossing && (nearest == null || nearest > material.交点の確認_mm);
    const needsCrossing = !shapes.length && !material.交点の外 && point != null && !onCrossing;
    const payload = point && !needsCrossing && (!far || confirmed)
        ? { 点_紙pt: point, ...(far ? { 確かめた: 'はい' } : {}) } : null;
    const choose = (next: PaperPoint) => { setPoint(next); setConfirmed(false); };
    return <Picker legend={shapes.length ? '候補の四角の中を指す' : material.交点の外 ? '支えの位置を指す' : '通り芯の交点を指す'}
        payload={payload} onSave={onSave} busy={busy}>
        <PickImage loadCrop={loadCrop} label="図の上で位置を指す" onPick={choose} onFrame={setFrame}
            overlay={{ targets: shapes.length ? [] : material.交点_紙pt, shapes, picked: point ? [point] : [] }} />
        {!shapes.length && material.交点_紙pt.length > 0 && <div>{crossingButtons(material, frame).map(({ point, name, inside }) =>
            <button key={name} type="button" onClick={() => choose(point)}>
                交点 {name} を指す{inside ? '' : '（切り出しの外）'}</button>)}</div>}
        <p role="status">{point ? `指した位置 ${pt(point)}` : 'まだ指していません'}
            {nearest != null && point && `　いちばん近い交点から ${mm(nearest)}`}</p>
        {needsCrossing && <p role="alert">通り芯の交点を指してください（交点の印を押すと合わせます）</p>}
        {far && <label><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} />
            通り芯の交点から {nearest == null ? '離れた' : `${mm(nearest)} 離れた`}位置です。この位置で正しい</label>}
    </Picker>;
}

/** 第5段の輪郭の足りない線。両端（開いた端）を図の上で指し、原線と種類を候補から選ぶ。 */
export function GapPick({ material, loadCrop, onSave, busy }: {
    material: GapMaterial; loadCrop: LoadCrop; onSave: SaveAnswer; busy: boolean;
}) {
    const [ends, setEnds] = useState<PaperPoint[]>([]);
    const [kind, setKind] = useState('');
    const [line, setLine] = useState(material.原線の候補.length === 1 ? String(material.原線の候補[0]) : '');
    const add = (point: PaperPoint) => setEnds(prev => (prev.length >= 2 ? [point] : [...prev, point]));
    const payload = ends.length === 2 && kind && line ? { 選んだ: kind, 原線: line, 辺_紙pt: ends } : null;
    return <Picker legend="足りない線の両端と種類を指す" payload={payload} onSave={onSave} busy={busy}>
        <PickImage loadCrop={loadCrop} label="図の上で足りない線の両端を指す" onPick={add}
            overlay={{ targets: material.足りない辺_紙pt, picked: ends }} />
        <div>{material.足りない辺_紙pt.map((end, i) =>
            <button key={i} type="button" onClick={() => add(end)}>開いた端 {i + 1} を指す</button>)}
            {ends.length > 0 && <button type="button" onClick={() => setEnds([])}>両端を指し直す</button>}</div>
        <p role="status">指した端 {ends.length} / 2{ends.map(end => `　${pt(end)}`).join('')}</p>
        <div>{material.種類の候補.map(name => <button key={name} type="button" aria-pressed={kind === name}
            onClick={() => setKind(name)}>{name}</button>)}</div>
        {material.原線の候補.length > 1 && <label>両端を通る原線
            <select value={line} onChange={e => setLine(e.target.value)}>
                <option value="">選んでください</option>
                {material.原線の候補.map(n => <option key={n} value={String(n)}>原線 {n}</option>)}
            </select></label>}
    </Picker>;
}

/** 第6段の外周。曲がり角を順に指し、通り芯の寸法の和（mm）を入れる。 */
export function OutlinePick({ material, loadCrop, onSave, busy }: {
    material: OutlineMaterial; loadCrop: LoadCrop; onSave: SaveAnswer; busy: boolean;
}) {
    const [points, setPoints] = useState<PaperPoint[]>([]);
    const [total, setTotal] = useState('');
    const [missed, setMissed] = useState(false);
    // 段は角を通り芯の寸法の端と突き合わせるので、印の付いた頂点だけを外周に足す。
    const add = (point: PaperPoint, snapped: boolean) => {
        setMissed(!snapped);
        if (snapped) setPoints(prev => [...prev, point]);
    };
    const length = points.length >= 3
        ? points.reduce((sum, p, i) => sum + distance(p, points[(i + 1) % points.length]), 0) * material.縮尺_mm_per_紙pt : null;
    const payload = points.length >= 3 && total.trim() ? { 外周_紙pt: points, 周長_mm: total.trim() } : null;
    return <Picker legend="外周の曲がり角を順に指す" payload={payload} onSave={onSave} busy={busy}>
        <PickImage loadCrop={loadCrop} label="図の上で外周の曲がり角を順に指す" onPick={add}
            overlay={{ targets: material.頂点.map(v => v.紙pt), picked: points, closed: points.length >= 3 }} />
        <p role="status">指した角 {points.length} 点{length != null && `　指した外周の長さ 約 ${mm(length)}`}
            {material.周長の目安_mm != null && `　今の外形の通り芯の寸法の和 ${mm(material.周長の目安_mm)}`}</p>
        {missed && <p role="alert">外周の角は印の付いた頂点を押してください（印から外れた点は足していません）</p>}
        <details><summary>頂点の一覧から足す（{material.頂点.length} 点）</summary>
            {material.頂点.map((vertex, i) => <button key={i} type="button" onClick={() => add(vertex.紙pt, true)}>
                頂点 {i + 1}（{vertex.mm.map(v => Math.round(v).toLocaleString('ja-JP')).join(', ')} mm）を足す</button>)}
        </details>
        <div>{points.length > 0 && <button type="button" onClick={() => setPoints(prev => prev.slice(0, -1))}>一つ戻す</button>}
            {points.length > 0 && <button type="button" onClick={() => setPoints([])}>指し直す</button>}</div>
        <label>通り芯の寸法の和（mm）
            <input inputMode="decimal" value={total} onChange={e => setTotal(e.target.value)} /></label>
    </Picker>;
}
