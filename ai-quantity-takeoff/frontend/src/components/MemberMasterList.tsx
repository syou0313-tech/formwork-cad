import React from 'react';
import { MemberMaster, MemberType } from '@/types/master';
import { Edit2, Trash2, Search, Filter } from 'lucide-react';

interface MemberMasterListProps {
    members: MemberMaster[];
    onEdit: (member: MemberMaster) => void;
    onDelete: (id: string) => void;
    isLoading?: boolean;
}

const TYPE_LABELS: Record<MemberType, string> = {
    column: '柱',
    beam: '梁',
    wall: '壁',
    slab: 'スラブ',
    other: 'その他'
};

const TYPE_COLORS: Record<MemberType, string> = {
    column: 'text-yellow-400',
    beam: 'text-green-400',
    wall: 'text-blue-400',
    slab: 'text-purple-400',
    other: 'text-gray-400'
};

export default function MemberMasterList({
    members,
    onEdit,
    onDelete,
    isLoading = false
}: MemberMasterListProps) {
    const [searchTerm, setSearchTerm] = React.useState('');
    const [filterType, setFilterType] = React.useState<MemberType | 'all'>('all');

    const filteredMembers = React.useMemo(() => {
        return members.filter(m => {
            const matchesSearch =
                m.member_code.toLowerCase().includes(searchTerm.toLowerCase()) ||
                (m.floor_name && m.floor_name.toLowerCase().includes(searchTerm.toLowerCase()));
            const matchesType = filterType === 'all' || m.type === filterType;
            return matchesSearch && matchesType;
        });
    }, [members, searchTerm, filterType]);

    if (isLoading) {
        return <div className="p-8 text-center text-gray-400">読み込み中...</div>;
    }

    return (
        <div className="bg-gray-900 rounded-lg border border-gray-800 flex flex-col h-full">
            {/* ツールバー */}
            <div className="p-4 border-b border-gray-800 flex items-center justify-between gap-4">
                <div className="relative flex-1 max-w-sm">
                    <Search className="absolute left-3 top-1/2 transform -translate-y-1/2 text-gray-500 w-4 h-4" />
                    <input
                        type="text"
                        placeholder="符号や階で検索..."
                        value={searchTerm}
                        onChange={(e) => setSearchTerm(e.target.value)}
                        className="w-full bg-gray-800 border border-gray-700 rounded pl-9 pr-3 py-2 text-sm text-gray-200 focus:outline-none focus:border-cyan-500"
                    />
                </div>
                <div className="flex items-center gap-2">
                    <Filter className="text-gray-500 w-4 h-4" />
                    <select
                        value={filterType}
                        onChange={(e) => setFilterType(e.target.value as any)}
                        className="bg-gray-800 border border-gray-700 rounded px-3 py-2 text-sm text-gray-200 focus:outline-none focus:border-cyan-500"
                    >
                        <option value="all">全ての種別</option>
                        {Object.entries(TYPE_LABELS).map(([key, label]) => (
                            <option key={key} value={key}>{label}</option>
                        ))}
                    </select>
                </div>
            </div>

            {/* 一覧テーブル */}
            <div className="flex-1 overflow-auto">
                <table className="w-full text-left border-collapse">
                    <thead className="bg-gray-800 sticky top-0 z-10">
                        <tr>
                            <th className="p-3 text-xs font-medium text-gray-400 uppercase tracking-wider">符号</th>
                            <th className="p-3 text-xs font-medium text-gray-400 uppercase tracking-wider">種別</th>
                            <th className="p-3 text-xs font-medium text-gray-400 uppercase tracking-wider">階</th>
                            <th className="p-3 text-xs font-medium text-gray-400 uppercase tracking-wider">寸法 (mm)</th>
                            <th className="p-3 text-xs font-medium text-gray-400 uppercase tracking-wider">配筋/仕様</th>
                            <th className="p-3 text-xs font-medium text-gray-400 uppercase tracking-wider text-right">操作</th>
                        </tr>
                    </thead>
                    <tbody className="divide-y divide-gray-800">
                        {filteredMembers.length === 0 ? (
                            <tr>
                                <td colSpan={6} className="p-8 text-center text-gray-500">
                                    データが見つかりません
                                </td>
                            </tr>
                        ) : (
                            filteredMembers.map((member) => (
                                <tr key={member.id} className="hover:bg-gray-800/50 transition-colors">
                                    <td className="p-3 font-mono font-bold text-white">
                                        {member.member_code}
                                    </td>
                                    <td className={`p-3 text-sm font-medium ${TYPE_COLORS[member.type]}`}>
                                        {TYPE_LABELS[member.type]}
                                    </td>
                                    <td className="p-3 text-sm text-gray-300">
                                        {member.floor_name || '-'}
                                    </td>
                                    <td className="p-3 text-sm text-gray-300 font-mono">
                                        {formatDimensions(member)}
                                    </td>
                                    <td className="p-3 text-xs text-gray-400 max-w-xs truncate">
                                        {formatSpecs(member)}
                                    </td>
                                    <td className="p-3 text-right space-x-2">
                                        <button
                                            onClick={() => onEdit(member)}
                                            className="p-1 hover:bg-gray-700 rounded text-cyan-400 transition-colors"
                                            title="編集"
                                        >
                                            <Edit2 className="w-4 h-4" />
                                        </button>
                                        <button
                                            onClick={() => onDelete(member.id)}
                                            className="p-1 hover:bg-gray-700 rounded text-red-400 transition-colors"
                                            title="削除"
                                        >
                                            <Trash2 className="w-4 h-4" />
                                        </button>
                                    </td>
                                </tr>
                            ))
                        )}
                    </tbody>
                </table>
            </div>

            <div className="p-3 border-t border-gray-800 text-xs text-gray-500 text-right">
                合計: {filteredMembers.length} 件
            </div>
        </div>
    );
}

function formatDimensions(m: MemberMaster): string {
    const parts = [];
    if (m.width_mm) parts.push(`W:${m.width_mm}`);
    if (m.depth_mm) parts.push(`D:${m.depth_mm}`);
    if (m.height_mm) parts.push(`H:${m.height_mm}`);
    if (m.thickness_mm) parts.push(`T:${m.thickness_mm}`);
    return parts.join(' ');
}

function formatSpecs(m: MemberMaster): string {
    const specs = [];

    // Concrete Strength
    if (m.concrete_fc) specs.push(`Fc${m.concrete_fc}`);

    // Rebar Spec (Check structure)
    if (m.rebar_spec) {
        if (m.rebar_spec.main) specs.push(`主:${m.rebar_spec.main}`);
        if (m.rebar_spec.hoop) specs.push(`H:${m.rebar_spec.hoop}`);
        if (m.rebar_spec.top) specs.push(`上:${m.rebar_spec.top}`);
        if (m.rebar_spec.bottom) specs.push(`下:${m.rebar_spec.bottom}`);
        if (m.rebar_spec.stirrup) specs.push(`S:${m.rebar_spec.stirrup}`);
    } else if (m.specifications) {
        // Fallback for old data structure
        if (m.specifications.concrete_fc) specs.push(`Fc${m.specifications.concrete_fc}`);
        if (m.specifications.main_rebar) specs.push(m.specifications.main_rebar);
    }

    if (specs.length === 0) return '-';
    return specs.join(', ');
}
