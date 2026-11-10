'use client';

import { useRef, useState } from 'react';
import type { TrialRegion } from '@/services/api';

export function validTrialRegion(region: TrialRegion) {
    return region.every(value => Number.isFinite(value) && value >= 0 && value <= 1)
        && region[0] < region[2] && region[1] < region[3];
}

/** Coordinates describe the displayed page, not a rendered provider image. */
export function TrialRegionSelector({ imageUrl, regions, maxRegions, onChange, onUnavailable }: {
    imageUrl: string; regions: TrialRegion[]; maxRegions: number;
    onChange: (regions: TrialRegion[]) => void; onUnavailable: () => void;
}) {
    const [loaded, setLoaded] = useState(false);
    const [failed, setFailed] = useState(false);
    const [start, setStart] = useState<[number, number] | null>(null);
    const [draft, setDraft] = useState<TrialRegion | null>(null);
    const [values, setValues] = useState(['', '', '', '']);
    const [error, setError] = useState('');
    const frame = useRef<HTMLDivElement>(null);
    const add = (region: TrialRegion) => {
        if (!loaded || failed || !validTrialRegion(region) || regions.length >= maxRegions
            || regions.some(existing => existing.every((value, index) => value === region[index]))) {
            setError('範囲が空、重複、図面の外、または箇所数の上限です。指定し直してください。');
            return;
        }
        onChange([...regions, region]);
        setError('');
        setValues(['', '', '', '']);
    };
    const point = (clientX: number, clientY: number): [number, number] | null => {
        const box = frame.current?.getBoundingClientRect();
        if (!box || box.width <= 0 || box.height <= 0) return null;
        const clamp = (value: number) => Math.round(Math.max(0, Math.min(1, value)) * 1000000) / 1000000;
        return [clamp((clientX - box.left) / box.width), clamp((clientY - box.top) / box.height)];
    };
    const rect = (a: [number, number], b: [number, number]): TrialRegion =>
        [Math.min(a[0], b[0]), Math.min(a[1], b[1]), Math.max(a[0], b[0]), Math.max(a[1], b[1])];
    return <div className="mt-2 rounded border border-zinc-700 p-2" aria-label="局所試験の対象指定">
        <p>原図をドラッグして枠を追加します（{regions.length} / 最大{maxRegions}箇所）。表示中の1頁だけが対象です。</p>
        <div className="mt-2 flex flex-wrap items-start gap-3">
            <div ref={frame} className="relative inline-block touch-none select-none bg-white"
                aria-label="試験範囲を指定する原図"
                style={{ cursor: loaded && regions.length < maxRegions ? 'crosshair' : 'default' }}
                onPointerDown={event => {
                    if (event.button !== 0 || !loaded || failed || regions.length >= maxRegions) return;
                    const p = point(event.clientX, event.clientY);
                    if (!p) return;
                    event.currentTarget.setPointerCapture(event.pointerId);
                    setStart(p); setDraft(null);
                }}
                onPointerMove={event => {
                    const p = point(event.clientX, event.clientY);
                    if (start && p) setDraft(rect(start, p));
                }}
                onPointerUp={event => {
                    const p = point(event.clientX, event.clientY);
                    if (start && p) add(rect(start, p));
                    setStart(null); setDraft(null);
                    if (event.currentTarget.hasPointerCapture(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
                }}
                onPointerCancel={() => { setStart(null); setDraft(null); }}>
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={imageUrl} alt="試験対象の原図" draggable={false} className="block max-h-64 max-w-full"
                    onLoad={() => { setLoaded(true); setFailed(false); }}
                    onError={() => { setLoaded(false); setFailed(true); setStart(null); setDraft(null); onUnavailable(); }} />
                {loaded && <svg className="pointer-events-none absolute inset-0 h-full w-full" viewBox="0 0 1 1" preserveAspectRatio="none" aria-label="指定した試験範囲">
                    {[...regions, ...(draft ? [draft] : [])].map((r, index) => <rect key={index}
                        x={r[0]} y={r[1]} width={r[2] - r[0]} height={r[3] - r[1]}
                        fill="rgba(14,165,233,0.2)" stroke="#0284c7" strokeWidth={2} vectorEffect="non-scaling-stroke" />)}
                </svg>}
            </div>
            <div className="min-w-0 flex-1 space-y-2">
                {failed && <p role="alert">対象画像を読み込めません。範囲と検査結果を解除しました。</p>}
                <details>
                    <summary className="cursor-pointer">キーボードで範囲を指定</summary>
                    <p className="mt-1">左上を0%、右下を100%として入力します。</p>
                    <div className="mt-1 flex flex-wrap gap-2">
                        {['左', '上', '右', '下'].map((label, i) => <label key={label}>{label}（%）
                            <input type="number" min="0" max="100" step="any" aria-label={`範囲の${label}（%）`}
                                value={values[i]} onChange={event => setValues(current => current.map((value, index) => index === i ? event.target.value : value))}
                                className="ml-1 w-16 rounded bg-zinc-800 p-1" />
                        </label>)}
                        <button type="button" disabled={!loaded || failed || regions.length >= maxRegions}
                            className="rounded bg-zinc-700 px-2 py-1 disabled:opacity-40"
                            onClick={() => {
                                if (values.some(value => value.trim() === '')) { setError('4つの位置を入力してください。'); return; }
                                add(values.map(value => Number(value) / 100) as TrialRegion);
                            }}>範囲を追加</button>
                    </div>
                </details>
                {error && <p role="alert" className="text-amber-200">{error}</p>}
                <ol className="space-y-1">
                    {regions.map((region, index) => <li key={index}>
                        範囲{index + 1}：左{(region[0] * 100).toFixed(1)}%・上{(region[1] * 100).toFixed(1)}% ～ 右{(region[2] * 100).toFixed(1)}%・下{(region[3] * 100).toFixed(1)}%
                        <button type="button" aria-label={`範囲${index + 1}を外す`} className="ml-2 underline"
                            onClick={() => onChange(regions.filter((_, i) => i !== index))}>外す</button>
                    </li>)}
                </ol>
                <p>この指定だけでは外部送信しません。保存した画像と送信条件を確認してから承認します。</p>
            </div>
        </div>
    </div>;
}
