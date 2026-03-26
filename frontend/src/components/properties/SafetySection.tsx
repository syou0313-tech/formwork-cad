'use client';

import React from 'react';
import { useProjectStore, Member } from '@/store/useProjectStore';

interface SafetySectionProps {
    member: Member;
}

export const SafetySection: React.FC<SafetySectionProps> = ({ member }) => {
    const { toggleLock, softDeleteMember, restoreMember } = useProjectStore();

    const handleLockToggle = () => {
        toggleLock(member.id);
    };

    const handleDeleteToggle = () => {
        if (member.is_deleted) {
            restoreMember(member.id);
        } else {
            // Confirm before delete might be annoying for soft delete, but maybe good for safety?
            // User asked for robustness. Let's just do soft delete immediately, it's reversible.
            softDeleteMember(member.id);
        }
    };

    return (
        <div className="p-4 border-b border-border bg-card/50">
            <h4 className="text-xs text-gray-400 mb-2 font-bold flex items-center gap-2">
                安全管理 (Safety Control)
            </h4>

            <div className="flex items-center gap-3">
                {/* Verified Lock Button */}
                <button
                    onClick={handleLockToggle}
                    className={`flex-1 flex items-center justify-center gap-2 px-3 py-2 rounded border transition-all ${member.is_locked
                            ? 'bg-amber-900/20 border-amber-600/50 text-amber-500 hover:bg-amber-900/30'
                            : 'bg-secondary border-border text-gray-400 hover:text-gray-200 hover:bg-accent'
                        }`}
                    title={member.is_locked ? 'ロック解除' : '編集をロック'}
                >
                    <span className="text-xl">
                        {member.is_locked ? '🔒' : '🔓'}
                    </span>
                    <span className="text-sm font-medium">
                        {member.is_locked ? 'Locked' : 'Unlocked'}
                    </span>
                </button>

                {/* Soft Delete Button */}
                <button
                    onClick={handleDeleteToggle}
                    className={`p-2 rounded border transition-all ${member.is_deleted
                            ? 'bg-green-900/20 border-green-600/50 text-green-500 hover:bg-green-900/30'
                            : 'bg-secondary border-border text-gray-400 hover:text-red-400 hover:bg-red-900/10 hover:border-red-900/30'
                        }`}
                    title={member.is_deleted ? '復元する' : 'ゴミ箱へ移動'}
                >
                    <span className="text-xl">
                        {member.is_deleted ? '♻️' : '🗑️'}
                    </span>
                </button>
            </div>

            {member.is_locked && (
                <div className="mt-2 text-[10px] text-amber-500/80 px-1">
                    ※ ロック中は編集・削除が保護されます
                </div>
            )}
            {member.is_deleted && (
                <div className="mt-2 text-[10px] text-red-400 px-1">
                    ※ この部材はゴミ箱にあります
                </div>
            )}
        </div>
    );
};
