'use client';

/**
 * 図面照合モーダル（2026-07-30 フェーズ3-3 視覚トレーサビリティ）
 *
 * 左に図面ページ（AIが読んだ箇所を枠で表示）、右に「AIが読んだ値」と「現在の値」を並置する。
 * 職人が数量を信じるには、数字の裏にある図面をその場で見比べられることが要る。
 *
 * 数値は縦積みにせず左右に並べる（横並びで同時に見える＝比較が成立する）。
 */
import { notifyApiError } from '@/constants/errorMessages';
import { TERMS } from '@/constants/terms';
import { HYBRID_B_TYPES } from '@/constants/calculation';
import React, { useEffect, useMemo, useState } from 'react';
import { Member, useProjectStore } from '@/store/useProjectStore';
import { drawingsApi } from '@/services/api';
import { DrawingImage } from './DrawingImage';
import { MemberInputReviewForm } from './MemberInputReviewForm';
import { MemberInputEvidence } from './MemberInputEvidence';

interface Props {
    member: Member;
    onClose: () => void;
}

interface DrawingRow {
    id: string;
    filename: string;
    page_count: number;
}

/**
 * 寸法の表示（単位は m）。保存された読取値を丸めず表示し、未設定は「—」。
 *
 * 2026-08-03 段階4-7: ここは図面慣行に合わせて mm で出していたが、
 * 部材表・プロパティパネルが m なので、同じ「幅」が画面によって
 * m と mm の2系統で同時に見える状態になっていた。m に統一する。
 */
const toMeters = (v: number | null | undefined): string =>
    v === null || v === undefined || !Number.isFinite(v) ? '—' : String(v);

export const DrawingTraceModal: React.FC<Props> = ({ member: initialMember, onClose }) => {
    const { currentProject } = useProjectStore();
    const member = currentProject?.floors?.flatMap(floor => floor.members).find(item => item.id === initialMember.id) ?? initialMember;
    const [drawings, setDrawings] = useState<DrawingRow[]>([]);
    const [zoomToBox, setZoomToBox] = useState(true);
    // 図面の画像の状態。高い解像度の初回は数秒かかるので、待っていることを画面に出す
    const [image, setImage] = useState<{ url: string; state: 'loaded' | 'failed' } | null>(null);

    useEffect(() => {
        if (!currentProject) return;
        drawingsApi.list(currentProject.id)
            .then(d => setDrawings(d.drawings ?? []))
            .catch(e => {
                // 図面台帳が引けなくても数値の並置は成立させる。図面が無いのか取れなかったのかは伝える
                setDrawings([]);
                notifyApiError(e, { fallback: '図面の一覧を取得できませんでした' });
            });
    }, [currentProject]);

    // Esc で閉じる（モーダルの基本作法）
    useEffect(() => {
        const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
        window.addEventListener('keydown', onKey);
        return () => window.removeEventListener('keydown', onKey);
    }, [onClose]);

    const drawing = drawings.find(d => d.id === member.source_drawing_id);
    const bbox = member.source_bbox;
    const ai = member.ai_extracted;
    const planRead = ai?.plan_read as Record<string, unknown> | null | undefined;
    const readValues = planRead ?? ai;
    const schedule = ai?.schedule_evidence as {
        symbol?: string; floor_scope?: string; source_page?: number;
        confidence?: number; dimensions_m?: { width?: number; depth?: number; height?: number };
    } | null | undefined;
    const adoptedArea = member.is_locked || !HYBRID_B_TYPES.has(member.type)
        ? member.formwork_area : member.formwork_area_sfcgal ?? member.formwork_area;

    const imageUrl = currentProject && member.source_drawing_id && member.source_page
        ? `/api/projects/${currentProject.id}/drawings/${member.source_drawing_id}/pages/${member.source_page}/image`
        : null;

    const imageState = image && image.url === imageUrl ? image.state : 'loading';

    /** bbox 周辺だけを拡大表示するためのスタイル（周囲の文脈が要るので余白を付ける） */
    const zoomStyle = useMemo(() => {
        if (!bbox || !zoomToBox) return undefined;
        const [x0, y0, x1, y1] = bbox;
        const padX = Math.max((x1 - x0) * 1.5, 0.06);
        const padY = Math.max((y1 - y0) * 1.5, 0.06);
        const vx0 = Math.max(0, x0 - padX);
        const vy0 = Math.max(0, y0 - padY);
        const vx1 = Math.min(1, x1 + padX);
        const vy1 = Math.min(1, y1 + padY);
        const w = vx1 - vx0;
        const h = vy1 - vy0;
        if (w <= 0 || h <= 0) return undefined;
        return {
            transform: `scale(${1 / Math.max(w, h)})`,
            transformOrigin: `${((vx0 + vx1) / 2) * 100}% ${((vy0 + vy1) / 2) * 100}%`,
        } as React.CSSProperties;
    }, [bbox, zoomToBox]);

    // ai_extracted は JSONB 由来で型が緩いため、表示前に文字列/数値へ寄せる
    const aiText = (key: string): string => {
        const v = readValues?.[key];
        return v === null || v === undefined || v === '' ? '—' : String(v);
    };
    const aiNum = (key: string): number | undefined => {
        const v = readValues?.[key];
        return typeof v === 'number' ? v : undefined;
    };

    // 役割の分離（2026-07-31）: 「AIが読んだ値」と「幾何処理が確定した値」は別物。
    // 梁は通り芯からスパンを導くため、AIの読取(幅b)と確定値(スパン)が違って当然で、
    // これを同じ列で比べると「人が直した」と誤表示される。3列に分けて出す。
    // 旧レコード（derived が無い）は従来どおり ai_extracted 自体を確定値として扱う。
    const derived = (ai?.derived as { width?: number; depth?: number; height?: number } | undefined)
        ?? { width: aiNum('width'), depth: aiNum('depth'), height: aiNum('height') };
    const hasDerived = ai?.derived != null;

    const rows: { label: string; aiValue: string; calcValue: string; nowValue: string }[] = [
        { label: '符号', aiValue: aiText('name'), calcValue: aiText('name'), nowValue: member.name },
        { label: '部材種別', aiValue: aiText('type'), calcValue: aiText('type'), nowValue: member.type },
        { label: '幅 (m)', aiValue: toMeters(aiNum('width')), calcValue: toMeters(derived.width), nowValue: toMeters(member.width) },
        { label: '奥行 (m)', aiValue: toMeters(aiNum('depth')), calcValue: toMeters(derived.depth), nowValue: toMeters(member.depth) },
        { label: '高さ (m)', aiValue: toMeters(aiNum('height')), calcValue: toMeters(derived.height), nowValue: toMeters(member.height) },
    ];

    return (
        <div className="fixed inset-0 bg-black/70 z-50 flex items-center justify-center p-4"
            onClick={onClose} role="dialog" aria-modal="true" aria-label="図面と照合">
            <div className="bg-zinc-900 border border-zinc-700 rounded-lg w-full max-w-[1400px] h-[88vh] flex flex-col"
                onClick={(e) => e.stopPropagation()}>

                <div className="flex items-center justify-between px-4 py-2 border-b border-zinc-700 shrink-0">
                    <div className="flex items-baseline gap-3">
                        <h2 className="font-bold">図面と照合: {member.name}</h2>
                        <span className="text-xs text-zinc-400">
                            {drawing
                                ? `${drawing.filename} / ${member.source_page} 頁`
                                : member.source_page
                                    ? `${member.source_page} 頁（図面は削除済み）`
                                    : '図面の出所なし'}
                        </span>
                    </div>
                    <div className="flex items-center gap-3">
                        {bbox && (
                            <label className="text-xs flex items-center gap-1.5 cursor-pointer select-none">
                                <input type="checkbox" checked={zoomToBox}
                                    onChange={(e) => setZoomToBox(e.target.checked)} />
                                読取箇所を拡大
                            </label>
                        )}
                        <button onClick={onClose} aria-label="閉じる"
                            className="px-2 py-1 text-sm bg-zinc-800 hover:bg-zinc-700 rounded">✕</button>
                    </div>
                </div>

                {/* 図面と数値を左右に並べる（縦積みだと見比べられない） */}
                <div className="flex-1 flex min-h-0">
                    <div className="relative flex-1 bg-zinc-950 overflow-auto flex items-center justify-center p-2">
                        {imageUrl && imageState !== 'loaded' && (
                            <div role={imageState === 'failed' ? 'alert' : 'status'}
                                className="absolute inset-0 z-10 flex items-center justify-center text-sm text-zinc-300 pointer-events-none">
                                <span className="rounded bg-zinc-900/90 px-3 py-1.5">
                                    {imageState === 'failed' ? '図面を読み込めませんでした' : '図面を読み込んでいます…'}
                                </span>
                            </div>
                        )}
                        {imageUrl ? (
                            <div className="relative overflow-hidden max-h-full">
                                {/* 拡大は画像と枠をまとめた入れ物に掛ける。
                                    別々に transform を掛けると transform-origin の % が
                                    各要素の大きさに対して解決され、枠だけ位置がずれる */}
                                <div className="relative inline-block" style={zoomStyle}>
                                    <DrawingImage src={imageUrl} alt={`${member.name} の読み取り元図面`}
                                        className="max-w-full max-h-[76vh] object-contain block"
                                        viewKey={zoomStyle ? String(zoomStyle.transform) : 'fit'}
                                        onLoad={() => setImage({ url: imageUrl, state: 'loaded' })}
                                        onError={() => setImage({ url: imageUrl, state: 'failed' })} />
                                    {bbox && (
                                        <div
                                            className="absolute border-2 border-red-500 bg-red-500/10 pointer-events-none"
                                            style={{
                                                left: `${bbox[0] * 100}%`,
                                                top: `${bbox[1] * 100}%`,
                                                width: `${(bbox[2] - bbox[0]) * 100}%`,
                                                height: `${(bbox[3] - bbox[1]) * 100}%`,
                                            }}
                                        />
                                    )}
                                </div>
                            </div>
                        ) : (
                            <div className="text-sm text-zinc-500 text-center px-6">
                                この部材には読み取り元の図面がありません。<br />
                                手入力・DXF取込の部材、または図面を保管せずに取り込んだ部材です。
                            </div>
                        )}
                    </div>

                    <div className="w-[420px] max-w-[50vw] border-l border-zinc-700 overflow-auto shrink-0">
                        <div className="px-4 py-2 border-b border-zinc-800">
                            <h3 className="text-xs text-zinc-400 uppercase tracking-wider">{planRead ? '伏図の読取' : '取込時記録'} → 計算用寸法 → 現在値</h3>
                        </div>
                        <table className="w-full text-sm">
                            <thead>
                                <tr className="text-xs text-zinc-500 border-b border-zinc-800">
                                    <th className="text-left font-normal px-3 py-1.5">項目</th>
                                    <th className="text-right font-normal px-3 py-1.5">{planRead ? '伏図の読取' : '取込時記録'}</th>
                                    {hasDerived && (
                                        <th className="text-right font-normal px-3 py-1.5">計算用寸法</th>
                                    )}
                                    <th className="text-right font-normal px-3 py-1.5">現在</th>
                                </tr>
                            </thead>
                            <tbody>
                                {rows.map(r => {
                                    // 「人が直した」は確定値との差で判定する（AIの読取との差は
                                    // 通り芯からのスパン導出でも生じるため、修正の印にならない）
                                    const changed = r.calcValue !== '—' && r.calcValue !== r.nowValue;
                                    const derivedFromRead = hasDerived
                                        && r.aiValue !== '—' && r.aiValue !== r.calcValue;
                                    return (
                                        <tr key={r.label} className="border-b border-zinc-800/60">
                                            <td className="px-3 py-1.5 text-zinc-400">{r.label}</td>
                                            <td className="px-3 py-1.5 text-right font-mono text-zinc-400">{r.aiValue}</td>
                                            {hasDerived && (
                                                <td className={`px-3 py-1.5 text-right font-mono ${derivedFromRead ? 'text-sky-300' : 'text-zinc-400'}`}>
                                                    {r.calcValue}
                                                </td>
                                            )}
                                            <td className={`px-3 py-1.5 text-right font-mono ${changed ? 'text-amber-300 font-bold' : ''}`}>
                                                {r.nowValue}
                                            </td>
                                        </tr>
                                    );
                                })}
                            </tbody>
                        </table>

                        {rows.some(r => r.calcValue !== '—' && r.calcValue !== r.nowValue) && (
                            <div className="px-3 py-2 text-xs text-amber-300/90">
                                橙色の行は、確定値から人が修正した項目です。
                            </div>
                        )}
                        {hasDerived && rows.some(r => r.aiValue !== '—' && r.aiValue !== r.calcValue) && (
                            <div className="px-3 py-2 text-xs text-sky-300/90">
                                青色の行は、断面表・通り芯・階高の適用で変わった値です。適用元と現在値を照合してください。
                            </div>
                        )}

                        <div className="px-3 py-3 border-t border-zinc-800 space-y-2 text-xs">
                            {schedule && <div className="rounded border border-sky-800 p-2 space-y-1" aria-label="適用した断面表">
                                <p>断面表: {schedule.symbol ?? '符号未記録'} / {schedule.floor_scope ?? '階未記録'} / {schedule.source_page ?? '頁未記録'}{schedule.source_page != null ? '頁' : ''}</p>
                                <p>表の寸法 (m): 幅 {toMeters(schedule.dimensions_m?.width)} / せい {toMeters(schedule.dimensions_m?.depth)} / 高さ {toMeters(schedule.dimensions_m?.height)}</p>
                                <p>表の読取確信度: {schedule.confidence == null ? '未記録' : `${(schedule.confidence * 100).toFixed(0)}%`}</p>
                                <p className="text-zinc-400">断面表の頁は伏図の頁と別の出典です。確信度は正解率を示しません。</p>
                            </div>}
                            {ai?.confidence != null && (
                                <div className="flex justify-between">
                                    <span className="text-zinc-500">取込時のAI確信度</span>
                                    <span className="font-mono">{(Number(ai.confidence) * 100).toFixed(0)}%</span>
                                </div>
                            )}
                            {ai?.schedule_symbol ? (
                                <div className="flex justify-between">
                                    <span className="text-zinc-500">寸法の出所</span>
                                    <span>断面リストの符号 {String(ai.schedule_symbol)}</span>
                                </div>
                            ) : ai ? (
                                <div className="flex justify-between">
                                    <span className="text-zinc-500">寸法の出所</span>
                                    <span>この図面から直接読取</span>
                                </div>
                            ) : null}
                            <div className="flex justify-between">
                                <span className="text-zinc-500">{TERMS.adopted}</span>
                                <span className="font-mono text-green-400">
                                    {adoptedArea != null
                                        ? `${adoptedArea.toFixed(2)} m²`
                                        : '未計算'}
                                </span>
                            </div>
                            {!bbox && imageUrl && (
                                <div className="text-zinc-500 pt-1">
                                    AIが図面上の位置を特定できなかったため、枠は表示していません。
                                </div>
                            )}
                        </div>
                        <MemberInputEvidence member={member} />
                        <MemberInputReviewForm key={member.id} member={member} drawings={drawings} />
                    </div>
                </div>
            </div>
        </div>
    );
};
