'use client';

import React from 'react';
import { Member, useProjectStore } from '@/store/useProjectStore';
import { CommitField, type CommitValue } from './CommitField';

interface StairSectionProps {
    member: Member;
    readOnly?: boolean;
}

export const StairSection: React.FC<StairSectionProps> = ({ member, readOnly = false }) => {
    const { updateMember } = useProjectStore();
    const isDisabled = readOnly || member.is_locked || member.is_deleted;

    // Use member.properties to store stair details
    // Default to empty object if undefined
    const props = member.properties || {};

    // Extract values with defaults
    const stepCount = props.step_count as number | undefined;
    const riser = props.riser as number | undefined;
    const tread = props.tread as number | undefined;
    // 側板（ささら）のせい＝見付け高さ（mm）。蹴上とは別の寸法なので別入力にする。
    // 未入力なら積算側は側板を計上しない（蹴上から推測すると根拠のない金額になる）
    const sideDepth = props.side_depth as number | undefined;
    // 踊り場（m）。計算式は前からあったが入力欄が無く、誰も入れられなかった
    const landingWidth = props.landing_width as number | undefined;
    const landingDepth = props.landing_depth as number | undefined;

    // 空欄は未入力（キーの削除）。0 で保存しない（段数の 0 はサーバーが拒否する）
    const handlePropChange = (key: string, value: CommitValue) => {
        updateMember(member.id, { properties: { ...props, [key]: value } });
    };

    if (member.type !== 'STR') return null;

    return (
        <div className="p-4 border-b border-border bg-yellow-900/10">
            <h4 className="text-xs text-yellow-500 mb-2 font-bold flex items-center gap-2">
                階段詳細 (Stair Details)
            </h4>

            {/*
              * 単位の明示（2026-08-03 段階4 是正）
              * このパネルは mm 欄（蹴上・踏面・側板のせい）と m 欄（踊り場）が
              * 隣り合っている。旧実装は単位を placeholder だけで示していたため、
              * 値を入れた瞬間に単位表示が消え、label にも単位が無かった。
              * 踊り場に mm 感覚で 1200 と打つと 1200×1200＝1,440,000 m² が
              * 数量に乗る（バックエンド側でも上限検査を追加済み）。
              */}
            <div className="mb-2 text-[10px] rounded border border-amber-500/40 bg-amber-500/10 px-2 py-1 text-amber-200">
                単位が混在します: <span className="font-bold">蹴上・踏面・側板のせいは mm</span> ／
                <span className="font-bold"> 踊り場は m</span>
            </div>

            {member.input_status?.missing_fields?.some(field => ['step_count', 'riser', 'tread'].includes(field)) && (
                <div role="alert" className="mb-2 text-[11px] rounded border border-red-500/50 bg-red-500/10 px-2 py-1 text-red-300 font-bold">
                    入力不足: {member.input_status.missing_fields
                        .filter(field => ['step_count', 'riser', 'tread'].includes(field))
                        .map(field => ({ step_count: '段数', riser: '蹴上', tread: '踏面' } as Record<string, string>)[field])
                        .join('、')}が未入力のため、この階段は計算対象外です
                </div>
            )}

            <div className="grid grid-cols-3 gap-2">
                <div>
                    <label className="text-[10px] text-gray-500 block mb-1">段数 (Steps)</label>
                    <CommitField
                        key={member.id}
                        kind="integer"
                        emptyAs="remove"
                        min={1}
                        label="段数"
                        aria-label="段数"
                        placeholder="-"
                        value={stepCount}
                        onCommit={(value) => handlePropChange('step_count', value)}
                        readOnly={isDisabled}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm focus:border-yellow-500 focus:outline-none"
                    />
                </div>
                <div>
                    <label className="text-[10px] text-gray-500 block mb-1">蹴上 <span className="text-amber-400 font-bold">[mm]</span></label>
                    <CommitField
                        key={member.id}
                        kind="number"
                        emptyAs="remove"
                        min={0}
                        label="蹴上"
                        aria-label="蹴上"
                        placeholder="mm"
                        value={riser}
                        onCommit={(value) => handlePropChange('riser', value)}
                        readOnly={isDisabled}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm focus:border-yellow-500 focus:outline-none"
                    />
                </div>
                <div>
                    <label className="text-[10px] text-gray-500 block mb-1">踏面 <span className="text-amber-400 font-bold">[mm]</span></label>
                    <CommitField
                        key={member.id}
                        kind="number"
                        emptyAs="remove"
                        min={0}
                        label="踏面"
                        aria-label="踏面"
                        placeholder="mm"
                        value={tread}
                        onCommit={(value) => handlePropChange('tread', value)}
                        readOnly={isDisabled}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm focus:border-yellow-500 focus:outline-none"
                    />
                </div>
            </div>

            <div className="grid grid-cols-3 gap-2 mt-2">
                <div>
                    <label className="text-[10px] text-gray-500 block mb-1">側板のせい <span className="text-amber-400 font-bold">[mm]</span></label>
                    <CommitField
                        key={member.id}
                        kind="number"
                        emptyAs="remove"
                        min={0}
                        label="側板のせい"
                        aria-label="側板のせい"
                        placeholder="mm"
                        value={sideDepth}
                        onCommit={(value) => handlePropChange('side_depth', value)}
                        readOnly={isDisabled}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm focus:border-yellow-500 focus:outline-none"
                    />
                </div>
                <div>
                    <label className="text-[10px] text-gray-500 block mb-1">踊り場 幅 <span className="text-sky-400 font-bold">[m]</span></label>
                    <CommitField
                        key={member.id}
                        kind="number"
                        emptyAs="remove"
                        min={0}
                        label="踊り場 幅"
                        aria-label="踊り場 幅"
                        placeholder="m"
                        value={landingWidth}
                        onCommit={(value) => handlePropChange('landing_width', value)}
                        readOnly={isDisabled}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm focus:border-yellow-500 focus:outline-none"
                    />
                </div>
                <div>
                    <label className="text-[10px] text-gray-500 block mb-1">踊り場 奥行 <span className="text-sky-400 font-bold">[m]</span></label>
                    <CommitField
                        key={member.id}
                        kind="number"
                        emptyAs="remove"
                        min={0}
                        label="踊り場 奥行"
                        aria-label="踊り場 奥行"
                        placeholder="m"
                        value={landingDepth}
                        onCommit={(value) => handlePropChange('landing_depth', value)}
                        readOnly={isDisabled}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm focus:border-yellow-500 focus:outline-none"
                    />
                </div>
            </div>

            {/* Validation / Helper Info */}
            <div className="mt-2 text-[10px] text-gray-400 space-y-0.5">
                <div>
                    {stepCount && riser ? (
                        <span>全高: {(stepCount * riser / 1000).toFixed(3)} m (計算値)</span>
                    ) : (
                        <span>※ 全高 = 段数 × 蹴上</span>
                    )}
                </div>
                {/* 未入力の面は積算で計上されない。画面でも同じことを言っておかないと
                    「入力欄があるから拾えている」と誤認したまま提出される */}
                <div className="text-yellow-600">
                    {!sideDepth && <span>※ 側板のせい未入力＝側板（ささら）は計上されません　</span>}
                    {!(landingWidth && landingDepth) && <span>※ 踊り場の幅・奥行未入力＝踊り場は計上されません</span>}
                </div>
            </div>
        </div>
    );
};
