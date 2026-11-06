'use client';

import React, { useMemo, useState } from 'react';
import { toast } from 'sonner';
import { membersApi } from '@/services/api';
import { notifyApiError } from '@/constants/errorMessages';
import { parseMemberPaste } from '@/utils/bulkPaste';

export const MEMBER_TYPE_OPTIONS: { value: string; label: string }[] = [
    { value: 'COL', label: '柱' },
    { value: 'GIR', label: '大梁' },
    { value: 'BEM', label: '小梁' },
    { value: 'WAL', label: '壁' },
    { value: 'SLB', label: 'スラブ' },
    { value: 'FND', label: '基礎' },
    { value: 'FGB', label: '地中梁' },
    { value: 'STR', label: '階段' },
    { value: 'PIT', label: 'ピット' },
    { value: 'RWL', label: '擁壁' },
    { value: 'PAR', label: 'パラペット' },
    { value: 'DOM', label: '土間' },
    { value: 'EVE', label: '庇' },
    { value: 'HRW', label: '腰壁' },
];

interface EmptyFloorPasteProps {
    floorId: string;
    floorName?: string;
    columns: readonly string[];
    coerce: (columnId: string, raw: unknown) => { ok: boolean; value?: unknown; reason?: string };
    /** 追加の後に案件を読み直す。部材が入れば親が表へ切り替える */
    onCreated: () => Promise<unknown>;
}

const showDim = (value: number | undefined) =>
    value === undefined
        ? <span className="text-amber-400">未入力</span>
        : <span>{value}</span>;

/** 部材が 0 件の階に、Excel などの表を貼り付けて追加する入口。起点のセルが無くても使える */
export const EmptyFloorPaste: React.FC<EmptyFloorPasteProps> = ({ floorId, floorName, columns, coerce, onCreated }) => {
    const [memberType, setMemberType] = useState('');
    const [text, setText] = useState('');
    const [creating, setCreating] = useState(false);
    const parsed = useMemo(() => parseMemberPaste(text, columns, coerce), [text, columns, coerce]);
    const hasText = text.trim() !== '';
    const canCreate = !creating && memberType !== '' && parsed.rows.length > 0 && parsed.errors.length === 0;
    const blankPosition = parsed.rows.some(row => row.pos_x === undefined || row.pos_y === undefined);

    const create = async () => {
        if (!canCreate) return;
        setCreating(true);
        const count = parsed.rows.length;
        try {
            // 1 回の要求で全件。失敗したら 1 件も入らない
            await membersApi.bulkCreateMembers(floorId, parsed.rows.map(({ lineNo: _lineNo, pos_x, pos_y, pos_z, ...row }) => ({
                ...row, type: memberType, pos_x: pos_x ?? 0, pos_y: pos_y ?? 0, pos_z: pos_z ?? 0,
            })));
        } catch (e) {
            notifyApiError(e, { fallback: '部材の追加に失敗しました。1 件も追加していません' });
            setCreating(false);
            return;
        }
        // ここから先は保存済み。本文を残すともう一度押せて、同じ部材が重複して数量が二重になる
        setText('');
        toast.success(`${count} 件を部材として追加しました`);
        const showStale = () => toast.warning('追加は完了しましたが、表示を更新できません。画面を再読み込みしてください');
        try {
            if ((await onCreated()) === false) showStale();
        } catch {
            showStale();
        } finally {
            setCreating(false);
        }
    };

    return (
        <section aria-label="空の階への貼り付け" className="flex-1 min-h-0 flex gap-4 px-3 py-1.5 text-xs text-gray-200 overflow-y-auto">
            <div className="w-[28rem] shrink-0 flex flex-col gap-1 min-h-[8rem]">
                <div className="flex items-center justify-between gap-2">
                    <span className="font-bold">
                        {floorName ? `${floorName} ` : 'この階'}に部材がありません。表を貼り付けて追加
                    </span>
                    <label className="flex items-center gap-1 shrink-0">
                        種別
                        <select aria-label="貼り付ける部材の種別" value={memberType} onChange={e => setMemberType(e.target.value)}
                            className="bg-zinc-800 border border-zinc-600 rounded px-1 py-0.5">
                            <option value="">選んでください</option>
                            {MEMBER_TYPE_OPTIONS.map(option => (
                                <option key={option.value} value={option.value}>{option.label}</option>
                            ))}
                        </select>
                    </label>
                </div>
                <div className="text-gray-400 leading-tight">
                    1 回に 1 種別。列の順: 名称、幅、奥行、高さ、X、Y、Z（単位は m。X 以降は省略可）。
                    空欄の寸法は未入力のまま追加し、0 を入れません。1 行目が見出しなら読み飛ばします。
                </div>
                <textarea aria-label="貼り付ける表" value={text} onChange={e => setText(e.target.value)}
                    placeholder={'Excel の表をここへ貼り付けます\nC1\t0.9\t1.0\t3.3'}
                    className="flex-1 min-h-[3rem] bg-zinc-900 border border-zinc-600 rounded px-2 py-1 font-mono focus:border-blue-500 focus:outline-none" />
            </div>
            <div className="flex-1 min-w-0 flex flex-col gap-1 min-h-[8rem]">
                <div className="flex items-center gap-3 flex-wrap">
                    <button type="button" onClick={create} disabled={!canCreate}
                        className="px-3 py-1 bg-amber-600 hover:bg-amber-500 disabled:opacity-40 disabled:cursor-not-allowed text-white rounded font-bold">
                        {creating ? '追加中…' : `${parsed.rows.length} 件を追加する`}
                    </button>
                    {hasText && memberType === '' && <span className="text-amber-300">種別を選んでください</span>}
                    {parsed.errors.length > 0 && (
                        <span className="text-red-300">直すまで追加しません（1 件も保存していません）</span>
                    )}
                    {blankPosition && parsed.errors.length === 0 && (
                        <span className="text-amber-300">X・Y が空の行は原点（0, 0）に置きます。追加の後に表で直せます</span>
                    )}
                </div>
                {parsed.errors.length > 0 && (
                    <ul role="alert" aria-label="貼り付けの問題" className="max-h-12 overflow-auto text-red-200 list-disc pl-4">
                        {parsed.errors.map(error => <li key={error}>{error}</li>)}
                    </ul>
                )}
                <div className="flex-1 min-h-0 overflow-auto border border-zinc-700 rounded">
                    <table aria-label="貼り付けた内容の確認" className="w-full text-left whitespace-nowrap">
                        <thead className="sticky top-0 bg-zinc-800 text-gray-400">
                            <tr>
                                <th className="px-2 py-1">行</th><th className="px-2 py-1">名称</th>
                                <th className="px-2 py-1">幅</th><th className="px-2 py-1">奥行</th><th className="px-2 py-1">高さ</th>
                                <th className="px-2 py-1">X</th><th className="px-2 py-1">Y</th><th className="px-2 py-1">Z</th>
                            </tr>
                        </thead>
                        <tbody>
                            {parsed.rows.map(row => (
                                <tr key={row.lineNo} className="border-t border-zinc-800">
                                    <td className="px-2 py-0.5 text-gray-500">{row.lineNo}</td>
                                    <td className="px-2 py-0.5">{row.name}</td>
                                    <td className="px-2 py-0.5">{showDim(row.width)}</td>
                                    <td className="px-2 py-0.5">{showDim(row.depth)}</td>
                                    <td className="px-2 py-0.5">{showDim(row.height)}</td>
                                    <td className="px-2 py-0.5">{row.pos_x ?? '—'}</td>
                                    <td className="px-2 py-0.5">{row.pos_y ?? '—'}</td>
                                    <td className="px-2 py-0.5">{row.pos_z ?? '—'}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </div>
        </section>
    );
};
