'use client';

import { useState } from 'react';
import { toast } from 'sonner';
import { formatApiError } from '@/constants/errorMessages';
import { memberTypeLabel } from '@/constants/memberTypes';
import { schedulesApi } from '@/services/api';

export interface ScheduleRow {
    id: string;
    symbol: string;
    floor_scope: string;
    member_type: string;
    width: number | null;
    depth: number | null;
    updated_at?: string;
}

const types = ['COL', 'GIR', 'BEM', 'WAL', 'SLB', 'FGB', 'FND', 'OTH', 'STL'];
const control = 'mt-1 block w-full rounded border border-gray-500 bg-gray-800 px-1 py-1';
const mm = (m: number | null) => m == null ? '' : String(Number((m * 1000).toFixed(3)));

export function ScheduleRowEditor({ projectId, row, onClose }: {
    projectId: string;
    row: ScheduleRow;
    onClose: (reload: boolean) => void;
}) {
    const [scope, setScope] = useState(row.floor_scope);
    const [type, setType] = useState(row.member_type);
    const [width, setWidth] = useState(mm(row.width));
    const [depth, setDepth] = useState(mm(row.depth));
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');
    const thickness = type === 'WAL' || type === 'SLB';
    const update: Parameters<typeof schedulesApi.update>[2] = {};
    if (scope.trim() !== row.floor_scope) update.floor_scope = scope.trim();
    if (type !== row.member_type) update.member_type = type;
    if (type !== 'STL' && width !== mm(row.width)) update.width_mm = Number(width);
    if (type !== 'STL' && !thickness && depth !== mm(row.depth)) update.depth_mm = Number(depth);

    async function save() {
        if (busy || !Object.keys(update).length) return;
        setBusy(true);
        setError('');
        try {
            await schedulesApi.update(projectId, row.id, { ...update, expected_updated_at: row.updated_at });
            toast.success('断面リストを保存しました。伏図への反映は下の照合欄で選べます。');
            onClose(true);
        } catch (e) {
            setError(formatApiError(e, '断面リストを保存できませんでした。'));
        } finally {
            setBusy(false);
        }
    }

    return (
        <form className="space-y-2 rounded bg-gray-900 p-2 text-xs" onSubmit={e => { e.preventDefault(); void save(); }}>
            <strong>断面を編集　{row.symbol}</strong>
            <fieldset disabled={busy} className="grid grid-cols-2 gap-2">
                <label>適用階（空欄は共通）<input className={control} value={scope} maxLength={16}
                    onChange={e => setScope(e.target.value)} /></label>
                <label>種別<select className={control} value={type} onChange={e => setType(e.target.value)}>
                    {types.map(code => <option key={code} value={code}>{memberTypeLabel(code)}</option>)}
                </select></label>
                {type !== 'STL' && <label>{thickness ? '厚さ' : '幅'}（mm）
                    <input className={control} type="number" value={width} min={0} max={10000} step="any"
                        required={row.width != null} onChange={e => setWidth(e.target.value)} /></label>}
                {type !== 'STL' && !thickness && <label>せい（mm）
                    <input className={control} type="number" value={depth} min={0} max={10000} step="any"
                        required={row.depth != null} onChange={e => setDepth(e.target.value)} /></label>}
            </fieldset>
            <p>保存した行は次回の自動読取から保護されます。</p>
            {error && <p role="alert" className="text-red-300">{error}</p>}
            <div className="flex justify-end gap-2">
                <button type="button" disabled={busy} onClick={() => onClose(!!error)}>キャンセル</button>
                <button type="submit" disabled={busy || !Object.keys(update).length}
                    className="rounded bg-sky-700 px-2 py-1 disabled:opacity-40">断面を保存</button>
            </div>
        </form>
    );
}
