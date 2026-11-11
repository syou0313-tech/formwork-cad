'use client';

import React, { useMemo } from 'react';
import { useProjectStore, Member } from '@/store/useProjectStore';

/**
 * Phase 9: 裁判官 (警告リストUI)
 * 
 * 重大な整合性エラーのみを表示し、人間による裁定を可能にする。
 * 軽微な矛盾（30mm未満のズレ等）は自動スナップで解決されるため表示しない。
 */
// 削除の印が付いた部材（人が外した部材・取込が「下の階で終わる柱」として外した部材）は数えない。
// 表には取り消し線つきで残るが（復元できる）、直すものではない。2026-11-11: それまでは要確認に並び続け、
// 外した 57 本の柱が「RF ⚠57」と出ていた（実務の構造図で実測）
const isIssueMember = (m: Member) =>
    !m.is_deleted && (
        m.integrity_status === 'WARNING' ||
        m.integrity_status === 'INVALID' ||
        m.needs_review === true);

export const WarningList = () => {
    const { currentProject, currentFloorId, selectMember, clearSelection, setCurrentFloor } = useProjectStore();

    // 他階の要確認件数（「現在階ゼロ＝全館OK」の誤認を防ぐ）
    const otherFloorIssues = useMemo(() => {
        if (!currentProject) return [] as { floorId: string; floorName: string; count: number }[];
        return currentProject.floors
            .filter(f => f.id !== currentFloorId)
            .map(f => ({
                floorId: f.id,
                floorName: f.name,
                count: f.members.filter(isIssueMember).length,
            }))
            .filter(x => x.count > 0);
    }, [currentProject, currentFloorId]);

    // 重大な警告を持つ部材をフィルタリング
    const warningMembers = useMemo(() => {
        if (!currentProject || !currentFloorId) return [];
        const floor = currentProject.floors.find(f => f.id === currentFloorId);
        if (!floor) return [];

        return floor.members.filter(isIssueMember);
    }, [currentProject, currentFloorId]);

    const handleNavigate = (member: Member) => {
        clearSelection();
        selectMember(member.id);
        // キャンバスへのズームはFabricCanvas側のselectedMemberIdsで連動
    };

    // S1-3: 計算エラー（寸法不足で面積=0）の部材
    const errorMembers = useMemo(() => {
        if (!currentProject || !currentFloorId) return [];
        const floor = currentProject.floors.find(f => f.id === currentFloorId);
        if (!floor) return [];

        return floor.members.filter(m =>
            !m.is_deleted && m.needs_review === true && (m.formwork_area === 0 || m.formwork_area === null)
        );
    }, [currentProject, currentFloorId]);

    const getSeverityIcon = (member: Member) => {
        if (member.needs_review && (member.formwork_area === 0 || member.formwork_area === null)) return '🔴';
        switch (member.integrity_status) {
            case 'INVALID': return '🔴';
            case 'WARNING': return '🟡';
            default: return '⚪';
        }
    };

    const getSeverityLabel = (member: Member) => {
        // 寸法の不足は計算の失敗ではない。人が入力すれば済むことをそのまま伝える
        if (member.needs_review && member.input_status?.missing_fields?.length) return '入力不足';
        if (member.needs_review && (member.formwork_area === 0 || member.formwork_area === null)) return '計算エラー';
        switch (member.integrity_status) {
            case 'INVALID': return '致命的';
            case 'WARNING': return '警告';
            default: return '不明';
        }
    };

    // 警告 + エラーを統合表示
    const allIssueMembers = useMemo(() => {
        const ids = new Set(warningMembers.map(m => m.id));
        const combined = [...warningMembers];
        for (const m of errorMembers) {
            if (!ids.has(m.id)) combined.push(m);
        }
        return combined;
    }, [warningMembers, errorMembers]);

    // 他階バッジ（クリックでその階へ移動）
    const otherFloorBadges = otherFloorIssues.length > 0 && (
        <div className="px-3 py-2 border-t border-zinc-700 bg-zinc-900/60 text-xs text-gray-400 flex flex-wrap items-center gap-1.5">
            <span>他の階:</span>
            {otherFloorIssues.map(x => (
                <button
                    key={x.floorId}
                    onClick={() => setCurrentFloor(x.floorId)}
                    className="bg-amber-900/50 hover:bg-amber-800 text-amber-200 px-1.5 py-0.5 rounded"
                    title={`${x.floorName} の要確認部材へ移動`}
                >
                    {x.floorName} ⚠{x.count}
                </button>
            ))}
        </div>
    );

    if (allIssueMembers.length === 0) {
        return (
            <div>
                <div className="p-4 text-center text-gray-500 text-sm">
                    <span className="text-2xl block mb-2">✅</span>
                    この階に重大な警告はありません
                </div>
                {otherFloorBadges}
            </div>
        );
    }

    return (
        <div className="warning-list">
            <div className="p-3 border-b border-zinc-700 bg-zinc-800 flex items-center justify-between">
                <h3 className="font-bold text-orange-400 flex items-center gap-2">
                    ⚠️ 要確認 ({allIssueMembers.length}件)
                </h3>
                <span className="text-xs text-gray-500">
                    軽微なズレは自動修正済み
                </span>
            </div>
            <div className="max-h-64 overflow-auto">
                {allIssueMembers.map(member => (
                    <div
                        key={member.id}
                        className="p-3 border-b border-zinc-700 hover:bg-zinc-800 cursor-pointer flex items-start gap-3"
                        onClick={() => handleNavigate(member)}
                    >
                        <span className="text-lg">{getSeverityIcon(member)}</span>
                        <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2">
                                <span className="font-medium text-white truncate">{member.name}</span>
                                <span className="text-xs bg-zinc-700 px-1.5 rounded">{member.type}</span>
                                <span className={`text-xs ${
                                    getSeverityLabel(member) === '計算エラー' || getSeverityLabel(member) === '入力不足' ? 'text-red-400' :
                                    member.integrity_status === 'INVALID' ? 'text-red-400' : 'text-yellow-400'
                                }`}>
                                    {getSeverityLabel(member)}
                                </span>
                            </div>
                            <p className="text-xs text-gray-400 mt-1 truncate">
                                {member.review_reason || member.integrity_message || '詳細不明'}
                            </p>
                        </div>
                        <button
                            className="text-xs bg-zinc-700 hover:bg-zinc-600 px-2 py-1 rounded"
                            title="修正する"
                        >
                            📍
                        </button>
                    </div>
                ))}
            </div>
            {otherFloorBadges}
        </div>
    );
};
