'use client';

import React, { useMemo } from 'react';
import { useProjectStore, Member } from '@/store/useProjectStore';

/**
 * Phase 9: 裁判官 (警告リストUI)
 * 
 * 重大な整合性エラーのみを表示し、人間による裁定を可能にする。
 * 軽微な矛盾（30mm未満のズレ等）は自動スナップで解決されるため表示しない。
 */
export const WarningList = () => {
    const { currentProject, currentFloorId, selectMember, clearSelection } = useProjectStore();

    // 重大な警告を持つ部材をフィルタリング
    const warningMembers = useMemo(() => {
        if (!currentProject || !currentFloorId) return [];
        const floor = currentProject.floors.find(f => f.id === currentFloorId);
        if (!floor) return [];

        return floor.members.filter(m =>
            m.integrity_status === 'WARNING' ||
            m.integrity_status === 'INVALID' ||
            (m.needs_review === true)
        );
    }, [currentProject, currentFloorId]);

    const handleNavigate = (member: Member) => {
        clearSelection();
        selectMember(member.id);
        // キャンバスへのズームはFabricCanvas側のselectedMemberIdsで連動
    };

    const getSeverityIcon = (status?: string) => {
        switch (status) {
            case 'INVALID': return '🔴';
            case 'WARNING': return '🟡';
            default: return '⚪';
        }
    };

    const getSeverityLabel = (status?: string) => {
        switch (status) {
            case 'INVALID': return '致命的';
            case 'WARNING': return '警告';
            default: return '不明';
        }
    };

    if (warningMembers.length === 0) {
        return (
            <div className="p-4 text-center text-gray-500 text-sm">
                <span className="text-2xl block mb-2">✅</span>
                重大な警告はありません
            </div>
        );
    }

    return (
        <div className="warning-list">
            <div className="p-3 border-b border-zinc-700 bg-zinc-800 flex items-center justify-between">
                <h3 className="font-bold text-orange-400 flex items-center gap-2">
                    ⚠️ 要確認 ({warningMembers.length}件)
                </h3>
                <span className="text-xs text-gray-500">
                    軽微なズレは自動修正済み
                </span>
            </div>
            <div className="max-h-64 overflow-auto">
                {warningMembers.map(member => (
                    <div
                        key={member.id}
                        className="p-3 border-b border-zinc-700 hover:bg-zinc-800 cursor-pointer flex items-start gap-3"
                        onClick={() => handleNavigate(member)}
                    >
                        <span className="text-lg">{getSeverityIcon(member.integrity_status)}</span>
                        <div className="flex-1 min-w-0">
                            <div className="flex items-center gap-2">
                                <span className="font-medium text-white truncate">{member.name}</span>
                                <span className="text-xs bg-zinc-700 px-1.5 rounded">{member.type}</span>
                                <span className={`text-xs ${member.integrity_status === 'INVALID' ? 'text-red-400' : 'text-yellow-400'}`}>
                                    {getSeverityLabel(member.integrity_status)}
                                </span>
                            </div>
                            <p className="text-xs text-gray-400 mt-1 truncate">
                                {member.integrity_message || member.review_reason || '詳細不明'}
                            </p>
                        </div>
                        <button
                            className="text-xs bg-zinc-700 hover:bg-zinc-600 px-2 py-1 rounded"
                            title="場所へ移動"
                        >
                            📍
                        </button>
                    </div>
                ))}
            </div>
        </div>
    );
};
