/**
 * 積算準備の項目のうち、一覧や操作を持つものの中身（2026-11-11）
 *
 *   base_slab_candidates   … 底盤とみられる床板。1 件ずつ／まとめて「底面型枠：計上しない」を付ける。
 *                            床板と確かめたものは 1 件ずつ「計上する」を付けて候補から外す
 *   base_slab_defaults     … 記号 FS・耐圧スラブで既定で底盤として扱う床板（2026-11-30・決定 27）。同じ一覧と操作で変えられる
 *   floors_share_elevation … 高さが同じ階。階をまたぐ判定から外したことを、階の名前で示す
 *   calculation_settings   … 積算の設定の今の扱い。既定と違うものを目立たせ、設定の画面を開く
 *   watch_suspicions       … 見落としの疑いの見込みの合計。疑いの画面を開く（2026-11-12）
 *
 * ヘッダーのチップの詳細と、サイドバーの「次にすること」の警告一覧が同じ部品を使う
 * （同じ項目を場所ごとに違う言葉で出さない）。
 */
'use client';

import React from 'react';
import type { BaseSlabCandidate, ReadinessItem, SharedElevationFloor } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import { amountNumber, flaggedText } from '@/features/watch/amounts';
import {
    CALCULATION_SETTINGS, choiceText, resolveCalculationSettings,
} from '@/features/calculation-settings/calculationSettings';
import { BASE_SLAB_ACTION_LABEL, GROUND_SLAB_ACTION_LABEL, SLAB_ACTION_LABEL, useBaseSlabActions } from './useBaseSlabActions';

const APPROVED_TITLE = '承認（確定）済みの案件は変更できません';

export function BaseSlabCandidateList({ candidates, overcount }: { candidates: BaseSlabCandidate[]; overcount?: string }) {
    const { markAsBaseSlab, markAsSlab, markAsGroundSlab, busy, approved } = useBaseSlabActions();
    if (candidates.length === 0) return null;
    const disabled = busy || approved;
    const title = approved ? APPROVED_TITLE : undefined;
    return (
        <div className="mt-1.5 space-y-1.5" data-testid="base-slab-candidates">
            {/* 数えすぎの恐れの側（2026-11-14 決め 2）: 答えるまで型枠に数えている底面の量（サーバーの文） */}
            {overcount && <p className="leading-snug text-sky-200" data-testid="base-slab-overcount">{overcount}</p>}
            <ul className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
                {candidates.map(candidate => (
                    <li key={candidate.id} className="rounded border border-amber-800/50 bg-black/20 p-1.5">
                        <div className="flex flex-wrap items-baseline gap-x-2">
                            <span className="text-gray-400">{candidate.floor_name}</span>
                            <span className="font-bold text-gray-100">{candidate.name}</span>
                            {candidate.bottom_m2 !== undefined && (
                                <span className="text-sky-200">
                                    {candidate.bottom_m2 === null ? '底面の量は分かりません'
                                        : `底面 約 ${amountNumber(candidate.bottom_m2)}㎡ を型枠に数えています`}
                                </span>
                            )}
                        </div>
                        {/* 理由はサーバーの文（「名前に「FS」を含みます」など）。1 つずつ行を分ける */}
                        {candidate.reasons.map(reason => (
                            <p key={reason} className="leading-snug text-gray-300">{reason}</p>
                        ))}
                        <div className="mt-1 flex flex-wrap gap-1">
                            <button
                                type="button"
                                disabled={disabled}
                                title={title}
                                aria-label={`${candidate.floor_name} の ${candidate.name} を${BASE_SLAB_ACTION_LABEL}`}
                                onClick={() => void markAsBaseSlab([{ floorId: candidate.floor_id, memberId: candidate.id }])}
                                className="rounded bg-amber-700 px-2 py-0.5 text-left text-white hover:bg-amber-600 disabled:cursor-not-allowed disabled:opacity-40"
                            >
                                {BASE_SLAB_ACTION_LABEL}
                            </button>
                            <button
                                type="button"
                                disabled={disabled}
                                title={title}
                                aria-label={`${candidate.floor_name} の ${candidate.name} を${SLAB_ACTION_LABEL}`}
                                onClick={() => void markAsSlab([{ floorId: candidate.floor_id, memberId: candidate.id }])}
                                className="rounded border border-gray-600 px-2 py-0.5 text-left text-gray-100 hover:bg-gray-700 disabled:cursor-not-allowed disabled:opacity-40"
                            >
                                {SLAB_ACTION_LABEL}
                            </button>
                            <button
                                type="button"
                                disabled={disabled}
                                title={title}
                                aria-label={`${candidate.floor_name} の ${candidate.name} を${GROUND_SLAB_ACTION_LABEL}`}
                                onClick={() => void markAsGroundSlab([{ floorId: candidate.floor_id, memberId: candidate.id }])}
                                className="rounded border border-gray-600 px-2 py-0.5 text-left text-gray-100 hover:bg-gray-700 disabled:cursor-not-allowed disabled:opacity-40"
                            >
                                {GROUND_SLAB_ACTION_LABEL}
                            </button>
                        </div>
                    </li>
                ))}
            </ul>
            {candidates.length > 1 && (
                <div className="flex flex-wrap gap-1">
                    <button
                        type="button"
                        disabled={disabled}
                        title={title}
                        onClick={() => void markAsBaseSlab(candidates.map(candidate => ({
                            floorId: candidate.floor_id, memberId: candidate.id,
                        })))}
                        className="rounded bg-amber-800 px-2 py-1 text-left font-bold text-white hover:bg-amber-700 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                        {candidates.length} 件とも{BASE_SLAB_ACTION_LABEL}
                    </button>
                    <button
                        type="button"
                        disabled={disabled}
                        title={title}
                        onClick={() => void markAsSlab(candidates.map(candidate => ({
                            floorId: candidate.floor_id, memberId: candidate.id,
                        })))}
                        className="rounded border border-gray-600 px-2 py-1 text-left font-bold text-gray-100 hover:bg-gray-700 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                        {candidates.length} 件とも{SLAB_ACTION_LABEL}
                    </button>
                    <button
                        type="button"
                        disabled={disabled}
                        title={title}
                        onClick={() => void markAsGroundSlab(candidates.map(candidate => ({
                            floorId: candidate.floor_id, memberId: candidate.id,
                        })))}
                        className="rounded border border-gray-600 px-2 py-1 text-left font-bold text-gray-100 hover:bg-gray-700 disabled:cursor-not-allowed disabled:opacity-40"
                    >
                        {candidates.length} 件とも{GROUND_SLAB_ACTION_LABEL}
                    </button>
                </div>
            )}
            <p className="leading-snug text-gray-400">図面で地面に直接打つ床板か確かめてから選んでください。自動では変えません。耐圧盤・基礎スラブは「底盤」、土間は「土間」、床板として数えるものは「床板」を選ぶと一覧から外れます。</p>
        </div>
    );
}

function formatElevation(elevation: number): string {
    return String(Number(elevation.toFixed(3)));
}

export function SharedElevationFloorList({ floors }: { floors: SharedElevationFloor[] }) {
    if (floors.length === 0) return null;
    // 同じ高さの階を 1 行にまとめる（どの階どうしが判定から外れたかを読めるように）
    const groups = new Map<string, { elevation: number; names: string[] }>();
    for (const floor of floors) {
        const key = formatElevation(floor.elevation);
        const group = groups.get(key) ?? { elevation: floor.elevation, names: [] };
        group.names.push(floor.name);
        groups.set(key, group);
    }
    const rows = Array.from(groups.entries()).sort(([, a], [, b]) => a.elevation - b.elevation);
    return (
        <ul className="mt-1.5 space-y-0.5 text-gray-200" data-testid="shared-elevation-floors">
            {rows.map(([key, group]) => (
                <li key={key}>高さ {key} m：{group.names.join('・')}</li>
            ))}
        </ul>
    );
}

export function CalculationSettingsSummary({ item, onOpen }: { item?: ReadinessItem; onOpen?: () => void }) {
    const raw = useProjectStore(s => s.currentProject?.settings) as Record<string, unknown> | undefined;
    const setCalculationSettingsOpen = useProjectStore(s => s.setCalculationSettingsOpen);
    const state = resolveCalculationSettings(item?.settings, raw);
    return (
        <div className="mt-1.5" data-testid="calculation-settings-summary">
            <ul className="space-y-0.5">
                {CALCULATION_SETTINGS.map(definition => {
                    const { value, default: fallback } = state[definition.key];
                    const differs = value !== fallback;
                    return (
                        <li key={definition.key} className={differs ? 'text-amber-200' : 'text-gray-300'}>
                            {definition.title}：{choiceText(definition, value, 'short')}{differs ? '（既定と違う）' : ''}
                        </li>
                    );
                })}
            </ul>
            <button
                type="button"
                onClick={() => { onOpen?.(); setCalculationSettingsOpen(true); }}
                className="mt-1.5 rounded border border-gray-600 px-2 py-0.5 text-gray-100 hover:bg-gray-800"
            >
                積算の設定を開く
            </button>
        </div>
    );
}

/** 見落としの疑い（2026-11-12）。見込みの合計を出し、疑いの画面を開く */
export function WatchSuspicionsSummary({ item, onClose }: { item: ReadinessItem; onClose?: () => void }) {
    const setWatchOpen = useProjectStore(s => s.setWatchOpen);
    const totals = item.totals;
    if (!totals || totals.count === 0) return null;
    return (
        <div className="mt-1.5" data-testid="watch-suspicions-summary">
            {/* 見込みが 0 の時に「約 0〜0㎡」と出さない（見張りの画面と同じ書き方・2026-11-14） */}
            <p className="text-gray-300">{flaggedText(totals)}</p>
            <button
                type="button"
                onClick={() => { onClose?.(); setWatchOpen(true); }}
                className="mt-1.5 rounded border border-gray-600 px-2 py-0.5 text-gray-100 hover:bg-gray-800"
            >
                見落としの疑いを開く
            </button>
        </div>
    );
}

/**
 * 一覧や操作を持つ項目だけ中身を出す。それ以外は何も出さない。
 * onOpenSettings は「積算の設定を開く」を押した時、onClose は別の画面（見落としの疑い）を開く前に、
 * 置き場（チップの詳細）を閉じる時に呼ぶ。次の一手は閉じる物が無いので onClose を渡さない
 */
export function ReadinessItemDetails({ item, onOpenSettings, onClose }: {
    item: ReadinessItem; onOpenSettings?: () => void; onClose?: () => void;
}) {
    switch (item.key) {
        case 'watch_suspicions':
            return <WatchSuspicionsSummary item={item} onClose={onClose} />;
        case 'base_slab_candidates':
            return <BaseSlabCandidateList candidates={item.members ?? []} overcount={item.overcount_ja} />;
        case 'base_slab_defaults':
            return <BaseSlabCandidateList candidates={item.members ?? []} />;
        case 'floors_share_elevation':
            return <SharedElevationFloorList floors={item.floors ?? []} />;
        case 'calculation_settings':
            return <CalculationSettingsSummary item={item} onOpen={onOpenSettings} />;
        default:
            return null;
    }
}
