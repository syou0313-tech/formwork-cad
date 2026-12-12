'use client';

import { useMemo } from 'react';
import { memberTypeLabel } from '@/constants/memberTypes';
import type { Floor } from '@/store/useProjectStore';

const LABELS: Record<string, string> = {
    width: '幅', depth: '奥行', height: '高さ', step_count: '段数', riser: '蹴上', tread: '踏面',
};

export interface DimensionTarget { floorId: string; memberId: string }

interface Group extends DimensionTarget {
    floorName: string; type: string; name: string; fields: string[]; count: number; properties: boolean;
}

/** 案件の取得時に全階に付いている積算と共通の判定を使う。複数の欄が空でも部材は一度だけ数える。 */
function missingGroups(floors: Floor[]) {
    const groups = new Map<string, Group>();
    for (const floor of floors) {
        for (const member of floor.members) {
            const fields = member.input_status?.missing_fields;
            if (member.is_deleted || !fields?.length) continue;
            const properties = !!member.is_locked || member.type === 'STR';
            const key = JSON.stringify([floor.id, member.type, member.name, fields, properties]);
            const previous = groups.get(key);
            if (previous) previous.count++;
            else groups.set(key, {
                floorId: floor.id, floorName: floor.name, type: member.type, name: member.name,
                memberId: member.id, fields, count: 1, properties,
            });
        }
    }
    return [...groups.values()];
}

export function MissingDimensionsBand({ floors, onChoose, busy }: {
    floors: Floor[]; onChoose: (target: DimensionTarget) => void; busy: boolean;
}) {
    const groups = useMemo(() => missingGroups(floors), [floors]);
    if (!groups.length) return null;
    const count = groups.reduce((total, group) => total + group.count, 0);
    return <details className="shrink-0 border-b border-amber-900 bg-amber-950/30 text-xs text-amber-100">
        <summary className="cursor-pointer px-3 py-1.5 hover:bg-amber-900/30">
            全階の寸法不足　<strong>{count}部材</strong>
            <span className="ml-3 text-zinc-300">階・符号・不足項目を確認</span>
        </summary>
        <div className="max-h-[25vh] overflow-y-auto px-3 pb-2">
            <table className="w-full text-left" aria-label="全階の不足寸法">
                <thead className="sticky top-0 bg-zinc-900 text-zinc-300">
                    <tr>{['階', '種類', '符号', '不足項目', '部材数', '確認先'].map(label =>
                        <th key={label} scope="col" className="px-2 py-1 font-medium">{label}</th>)}</tr>
                </thead>
                <tbody>{groups.map(group => <tr key={group.memberId} className="border-b border-zinc-800">
                    <td className="px-2">{group.floorName}</td>
                    <td className="px-2">{memberTypeLabel(group.type)}</td>
                    <td className="px-2">{group.name || '符号なし'}</td>
                    <td className="px-2">{group.fields.map(field => LABELS[field] ?? field).join('、')}</td>
                    <td className="px-2 tabular-nums">{group.count}</td>
                    <td className="px-2 py-1">
                        <button type="button" disabled={busy}
                            className="rounded border border-sky-700 px-2 py-1 text-sky-200 hover:bg-sky-950 disabled:opacity-40"
                            onClick={event => {
                                event.currentTarget.closest('details')?.removeAttribute('open');
                                onChoose({ floorId: group.floorId, memberId: group.memberId });
                            }}>
                            {group.count > 1 ? '先頭の部材を表示' : '部材を表示'}
                        </button>
                        {group.properties && <span className="ml-2">修正は部材のプロパティから</span>}
                    </td>
                </tr>)}</tbody>
            </table>
        </div>
    </details>;
}
