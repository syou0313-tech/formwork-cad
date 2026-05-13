
import { useState } from 'react';
import { useProjectStore, Member } from '@/store/useProjectStore';

const MEMBER_TYPE_LABELS: Record<string, string> = {
    COL: '柱',
    GIR: '大梁',
    BEM: '小梁',
    WAL: '壁',
    SLB: 'スラブ',
    STR: '階段',
    FND: '基礎',
    FGB: '地中梁',
    RWL: '擁壁',
    PAR: 'パラペット',
    PIT: 'ピット',
    DOM: '庇',
    EVE: '土間',
    HRW: '手摺壁',
    OTH: 'その他',
};

interface MemberGroupProps {
    type: string;
    members: Member[];
    selectedMemberIds: string[];
}

export function MemberGroup({ type, members, selectedMemberIds }: MemberGroupProps) {
    const [isOpen, setIsOpen] = useState(true);
    const { hiddenTypes, toggleMemberTypeVisibility, selectMember } = useProjectStore();
    const isVisible = !hiddenTypes.includes(type);

    // Group members by name (Mark)
    const groupedMembers = members.reduce((acc, member) => {
        const name = member.name || '(No Name)';
        if (!acc[name]) acc[name] = [];
        acc[name].push(member);
        return acc;
    }, {} as Record<string, Member[]>);

    // Sort by name
    const sortedGroupNames = Object.keys(groupedMembers).sort();

    return (
        <div className="mb-1">
            <div className="flex items-center w-full bg-secondary/30 hover:bg-secondary/50 rounded transition-colors pr-1">
                <button
                    onClick={() => setIsOpen(!isOpen)}
                    className="flex-1 px-2 py-1 text-xs font-semibold text-gray-400 flex items-center justify-between"
                >
                    <div className="flex items-center gap-2">
                        <span className={`w-2 h-2 rounded-full member-${type.toLowerCase()}`}></span>
                        <span>{MEMBER_TYPE_LABELS[type] || type} ({members.length})</span>
                    </div>
                </button>

                <button
                    onClick={(e) => {
                        e.stopPropagation();
                        toggleMemberTypeVisibility(type);
                    }}
                    className={`p-1 rounded hover:bg-zinc-700 transition-colors ${!isVisible ? 'text-gray-600' : 'text-gray-400'}`}
                    title={isVisible ? `${MEMBER_TYPE_LABELS[type] || type} を非表示` : `${MEMBER_TYPE_LABELS[type] || type} を表示`}
                >
                    {isVisible ? '👁️' : '🚫'}
                </button>

                <button
                    onClick={() => setIsOpen(!isOpen)}
                    className={`transform transition-transform px-2 text-gray-500 ${isOpen ? 'rotate-180' : ''}`}
                >
                    ▼
                </button>
            </div>

            {isOpen && (
                <ul className={`mt-1 space-y-0.5 ml-2 border-l border-border pl-1 ${!isVisible ? 'opacity-50 grayscale' : ''}`}>
                    {sortedGroupNames.map((name) => {
                        const groupMembers = groupedMembers[name];
                        const isAllSelected = groupMembers.every(m => selectedMemberIds.includes(m.id));
                        const isPartialSelected = !isAllSelected && groupMembers.some(m => selectedMemberIds.includes(m.id));

                        return (
                            <li
                                key={name}
                                onClick={() => {
                                    // Select all members in this group
                                    groupMembers.forEach(m => selectMember(m.id));
                                }}
                                className={`px-2 py-1 rounded cursor-pointer flex items-center justify-between gap-2 transition-colors ${isAllSelected
                                    ? 'bg-primary/20 border border-primary text-primary-foreground'
                                    : isPartialSelected
                                        ? 'bg-secondary/50 border border-secondary text-secondary-foreground'
                                        : 'hover:bg-secondary text-muted-foreground'
                                    }`}
                            >
                                <span className="text-sm truncate">{name}</span>
                                <span className="text-xs bg-black/20 px-1.5 rounded-full">{groupMembers.length}</span>
                            </li>
                        );
                    })}
                </ul>
            )}
        </div>
    );
}
