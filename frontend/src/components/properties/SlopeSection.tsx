'use client';

/**
 * 傾斜上面の型枠（勾配 n/10 超・ハンチ）— 2026-08-12
 *
 * ## なぜ要るか
 *   grep 実測でコード全体に「勾配」「ハンチ」が 0 件だった。
 *   基礎法面・梁ハンチ・勾配屋根のある現場では型枠面積が実態より不足する。
 *   競合（J-BIM施工図CAD）は部材ごとに実装済みで、この軸では負けていた。
 *
 * ## 規定（建築数量積算基準）
 *   傾斜（ハンチ）の勾配が n/10 を **超える** 場合に上面型枠を計測する。n＝3。
 *   等号では計測しない。閾値は案件設定（slope_top_n）で上書きできる。
 *
 * ## なぜ人が入力するのか
 *   本製品の部材は直方体（幅・高さ・奥行）で持っており、ハンチや勾配は
 *   その直方体に入っていない＝図面の幾何からは原理的に復元できない。
 *   推測で勾配を作らない。入力が無ければ計上せず、その事実を根拠文に残す。
 *
 * ## 単位
 *   階段の蹴上・踏面と揃えて **mm**。
 */

import React from 'react';
import { Member, useProjectStore } from '@/store/useProjectStore';
import { CommitField, type CommitValue } from './CommitField';

interface SlopeSectionProps {
    member: Member;
    readOnly?: boolean;
}

// backend の slope_formwork.SLOPE_AWARE_TYPES と対になる。
// 独立基礎(FND)は四角錐台の上部寸法（取り付く柱の幅・せい）が要るため対象外
const SLOPE_AWARE_TYPES = ['GIR', 'BEM', 'FGB', 'SLB', 'SLA'];

const BEAM_TYPES = ['GIR', 'BEM', 'FGB'];

export const SlopeSection: React.FC<SlopeSectionProps> = ({ member, readOnly = false }) => {
    const { updateMember } = useProjectStore();
    const isDisabled = readOnly || member.is_locked || member.is_deleted;

    const props = member.properties || {};
    const rise = props.slope_rise as number | undefined;
    const run = props.slope_run as number | undefined;
    const faces = props.slope_faces as number | undefined;

    const isBeam = BEAM_TYPES.includes(member.type);

    const handleChange = (key: string, value: CommitValue) => {
        const next = { ...props };
        if (value === null) {
            delete next[key];
        } else {
            next[key] = value;
        }
        updateMember(member.id, { properties: next });
    };

    if (!SLOPE_AWARE_TYPES.includes(member.type)) return null;

    // 判定は backend（slope_formwork）が唯一の情報源。ここは同じ式で
    // 「いま計上されるか」を先に見せるだけ（数量そのものは backend が出す）
    const ratio = rise && run && run > 0 ? rise / run : null;
    const willMeasure = ratio !== null && ratio > 0.3;

    return (
        <div className="p-4 border-b border-border bg-sky-900/10">
            <h4 className="text-xs text-sky-400 mb-2 font-bold">
                {isBeam ? 'ハンチ（傾斜上面）' : '勾配（傾斜上面）'}
            </h4>

            <p className="text-[11px] text-gray-400 mb-3 leading-snug">
                勾配が <span className="font-bold">3/10 を超える</span>と上面型枠を計測します
                （建築数量積算基準）。単位は mm。
                入れないと計上されません。
            </p>

            <div className="space-y-2">
                <div className="flex items-center justify-between gap-2">
                    <span className="text-sm text-gray-300 flex-1">立ち上がり</span>
                    <CommitField
                        key={member.id}
                        kind="number"
                        emptyAs="remove"
                        min={0}
                        label="立ち上がり"
                        aria-label="立ち上がり"
                        disabled={isDisabled}
                        value={rise}
                        placeholder="未入力"
                        onCommit={(value) => handleChange('slope_rise', value)}
                        className="w-24 px-2 py-1 text-right text-sm bg-zinc-800 border border-zinc-600 rounded
                                   focus:border-sky-500 focus:outline-none disabled:opacity-50"
                    />
                    <span className="text-xs text-gray-500 w-8">mm</span>
                </div>

                <div className="flex items-center justify-between gap-2">
                    <span className="text-sm text-gray-300 flex-1">水平長さ</span>
                    <CommitField
                        key={member.id}
                        kind="number"
                        emptyAs="remove"
                        min={0}
                        label="水平長さ"
                        aria-label="水平長さ"
                        disabled={isDisabled}
                        value={run}
                        placeholder="未入力"
                        onCommit={(value) => handleChange('slope_run', value)}
                        className="w-24 px-2 py-1 text-right text-sm bg-zinc-800 border border-zinc-600 rounded
                                   focus:border-sky-500 focus:outline-none disabled:opacity-50"
                    />
                    <span className="text-xs text-gray-500 w-8">mm</span>
                </div>

                {isBeam && (
                    <div className="flex items-center justify-between gap-2">
                        <span className="text-sm text-gray-300 flex-1">面数</span>
                        <CommitField
                            key={member.id}
                            kind="integer"
                            emptyAs="remove"
                            min={1}
                            label="面数"
                            aria-label="面数"
                            disabled={isDisabled}
                            value={faces}
                            placeholder="2（両側）"
                            onCommit={(value) => handleChange('slope_faces', value)}
                            className="w-24 px-2 py-1 text-right text-sm bg-zinc-800 border border-zinc-600 rounded
                                       focus:border-sky-500 focus:outline-none disabled:opacity-50"
                        />
                        <span className="text-xs text-gray-500 w-8">面</span>
                    </div>
                )}
            </div>

            {/* いまの入力で計上されるのかを、積算を回す前に見せる。
                「入れたのに数量が変わらない」で悩ませない */}
            {ratio !== null && (
                <p className={`text-[11px] mt-2 ${willMeasure ? 'text-sky-300' : 'text-gray-400'}`}>
                    勾配 {ratio.toFixed(3)}（{rise}/{run}）
                    {willMeasure
                        ? ' → 3/10 を超えるので上面型枠を計上します'
                        : ' → 3/10 以下なので計上しません（基準どおり）'}
                </p>
            )}
            {ratio === null && (rise || run) && (
                <p className="text-[11px] mt-2 text-amber-400">
                    立ち上がりと水平長さの両方を入れてください（片方だけでは判定できません）
                </p>
            )}
        </div>
    );
};
