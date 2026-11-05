'use client';

import { notifyApiError } from '@/constants/errorMessages';
import React, { useState } from 'react';
import { useProjectStore, Grid } from '@/store/useProjectStore';
import { gridsApi } from '@/services/api';
import { parseGridPaste } from '@/utils/bulkPaste';
import { toast } from 'sonner';

export function GridEditor() {
    const { currentProject, currentFloorId, fetchProject } = useProjectStore();
    const [isAdding, setIsAdding] = useState(false);
    const [newAxisType, setNewAxisType] = useState<'X' | 'Y'>('X');
    const [newLabel, setNewLabel] = useState('');
    const [newCoordinate, setNewCoordinate] = useState('');
    const [editingId, setEditingId] = useState<string | null>(null);
    const [editLabel, setEditLabel] = useState('');
    const [editCoordinate, setEditCoordinate] = useState('');
    // S8: Excel/表からの一括貼り付け（実案件で通り芯30本が1本ずつ入力不能だった教訓）
    const [isBulkOpen, setIsBulkOpen] = useState(false);
    const [bulkAxis, setBulkAxis] = useState<'X' | 'Y'>('X');
    const [bulkUnit, setBulkUnit] = useState<'mm' | 'm'>('mm');
    const [bulkText, setBulkText] = useState('');
    const [bulkBusy, setBulkBusy] = useState(false);

    const currentFloor = currentProject?.floors.find(f => f.id === currentFloorId);
    const grids = currentFloor?.grids || [];

    const xGrids = grids.filter(g => g.axis_type === 'X').sort((a, b) => a.coordinate - b.coordinate);
    const yGrids = grids.filter(g => g.axis_type === 'Y').sort((a, b) => a.coordinate - b.coordinate);

    const handleAdd = async () => {
        if (!currentFloorId || !currentProject || !newLabel.trim()) return;

        try {
            await gridsApi.create(currentFloorId, {
                axis_type: newAxisType,
                label: newLabel.trim(),
                coordinate: parseFloat(newCoordinate) || 0,
            });
            await fetchProject(currentProject.id);
            setIsAdding(false);
            setNewLabel('');
            setNewCoordinate('');
            toast.success('通り芯を追加しました');
        } catch (e) {
            // 重複拒否など、サーバが返した理由をそのまま見せる
            // （「失敗しました」だけでは人が直せない）
            notifyApiError(e, { fallback: '通り芯の追加に失敗しました' });
        }
    };

    const handleUpdate = async (grid: Grid) => {
        if (!currentProject) return;

        try {
            await gridsApi.update(grid.id, {
                axis_type: grid.axis_type,
                label: editLabel.trim() || grid.label,
                coordinate: parseFloat(editCoordinate) || grid.coordinate,
            });
            await fetchProject(currentProject.id);
            setEditingId(null);
            toast.success('通り芯を更新しました');
        } catch (e) {
            notifyApiError(e, { fallback: '通り芯の更新に失敗しました' });
        }
    };

    const handleBulkAdd = async () => {
        if (!currentFloorId || !currentProject) return;
        const parsed = parseGridPaste(bulkText, bulkUnit);
        if (parsed.errors.length > 0) {
            toast.error(parsed.errors.slice(0, 4).join('\n')
                + (parsed.errors.length > 4 ? `\nほか ${parsed.errors.length - 4} 件` : ''));
            return;
        }
        if (parsed.rows.length === 0) {
            toast.info('貼り付ける行がありません');
            return;
        }
        setBulkBusy(true);
        try {
            const res = await gridsApi.bulkCreate(
                currentFloorId,
                parsed.rows.map(r => ({
                    axis_type: bulkAxis, label: r.label, coordinate: r.coordinate,
                })));
            await fetchProject(currentProject.id);
            // パネルは閉じない: X軸→Y軸と連続で貼るのが通常の使い方
            setBulkText('');
            toast.success(res.message);
        } catch (e) {
            // 全件拒否＝サーバが何行目が悪いかを名指しで返す。そのまま見せる
            notifyApiError(e, { fallback: '通り芯の一括追加に失敗しました' });
        } finally {
            setBulkBusy(false);
        }
    };

    const handleDelete = async (gridId: string) => {
        if (!currentProject) return;

        try {
            await gridsApi.delete(gridId);
            await fetchProject(currentProject.id);
            toast.success('通り芯を削除しました');
        } catch (e) {
            notifyApiError(e, { fallback: '通り芯の削除に失敗しました（参照中の部材がある可能性があります）' });
        }
    };

    const startEdit = (grid: Grid) => {
        setEditingId(grid.id);
        setEditLabel(grid.label);
        setEditCoordinate(String(grid.coordinate));
    };

    if (!currentFloorId) {
        return null;
    }

    const renderGridRow = (grid: Grid) => {
        const isEditing = editingId === grid.id;

        return (
            <div key={grid.id} className="flex items-center gap-1 py-1 text-xs group">
                {isEditing ? (
                    <>
                        <input
                            className="w-12 bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                            value={editLabel}
                            onChange={e => setEditLabel(e.target.value)}
                            onKeyDown={e => e.key === 'Enter' && handleUpdate(grid)}
                        />
                        <input
                            className="w-16 bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                            type="number"
                            step="0.01"
                            value={editCoordinate}
                            onChange={e => setEditCoordinate(e.target.value)}
                            onKeyDown={e => e.key === 'Enter' && handleUpdate(grid)}
                        />
                        <button
                            className="text-green-400 hover:text-green-300 px-1"
                            onClick={() => handleUpdate(grid)}
                            title="保存"
                        >
                            OK
                        </button>
                        <button
                            className="text-gray-400 hover:text-gray-300 px-1"
                            onClick={() => setEditingId(null)}
                            title="キャンセル"
                        >
                            x
                        </button>
                    </>
                ) : (
                    <>
                        <span className="w-12 text-gray-300 font-mono">{grid.label}</span>
                        <span className="w-16 text-gray-400">{grid.coordinate.toFixed(2)}m</span>
                        <button
                            className="text-gray-500 hover:text-blue-400 px-1 opacity-0 group-hover:opacity-100 transition-opacity"
                            onClick={() => startEdit(grid)}
                            title="編集"
                        >
                            E
                        </button>
                        <button
                            className="text-gray-500 hover:text-red-400 px-1 opacity-0 group-hover:opacity-100 transition-opacity"
                            onClick={() => handleDelete(grid.id)}
                            title="削除"
                        >
                            D
                        </button>
                    </>
                )}
            </div>
        );
    };

    return (
        // U3（2026-08-10）: 既定は畳む。通り芯は取込後に触ることが稀な一方、
        // 実案件では行数がサイドバー下部の主要ボタンを viewport 外へ押し出す主因だった
        // （視覚検証 2026-08-10 指摘#1）。<details> は admin 🤖AIタブと同じ流儀
        <details className="border-t border-border group">
            <summary className="px-3 py-2 cursor-pointer list-none flex items-center justify-between hover:bg-accent/50 transition-colors">
                <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider">
                    通り芯 ({grids.length})
                </h4>
                <span aria-hidden="true"
                      className="text-xs text-gray-500 inline-block transition-transform group-open:rotate-90">▸</span>
            </summary>
            <div className="px-3 pb-2">
            <div className="flex items-center justify-end mb-2 gap-2">
                    <button
                        className="text-xs text-emerald-400 hover:text-emerald-300"
                        onClick={() => setIsBulkOpen(!isBulkOpen)}
                        title="Excelや表からコピーした「ラベル 座標」を一括で貼り付けて追加"
                    >
                        {isBulkOpen ? 'やめる' : '📋 一括貼付'}
                    </button>
                    <button
                        className="text-xs text-blue-400 hover:text-blue-300"
                        onClick={() => setIsAdding(!isAdding)}
                    >
                        {isAdding ? 'やめる' : '＋ 追加'}
                    </button>
            </div>

            {isBulkOpen && (
                <div className="mb-2 p-2 bg-secondary/50 rounded border border-border">
                    <div className="flex gap-1 mb-1">
                        <select
                            className="bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                            value={bulkAxis}
                            onChange={e => setBulkAxis(e.target.value as 'X' | 'Y')}
                            title="貼り付ける通り芯の軸"
                        >
                            <option value="X">X (Vertical)</option>
                            <option value="Y">Y (Horizontal)</option>
                        </select>
                        <select
                            className="bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                            value={bulkUnit}
                            onChange={e => setBulkUnit(e.target.value as 'mm' | 'm')}
                            title="座標の単位（図面の寸法表記は mm が普通）"
                        >
                            <option value="mm">mm</option>
                            <option value="m">m</option>
                        </select>
                    </div>
                    <textarea
                        className="w-full h-24 bg-secondary border border-border rounded px-1.5 py-1 text-xs font-mono"
                        placeholder={'ラベルと座標を1行1本で貼り付け\n例:\nX1\t0\nX2\t3,400\nX3\t8,000'}
                        value={bulkText}
                        onChange={e => setBulkText(e.target.value)}
                    />
                    <button
                        className="w-full text-xs bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white rounded py-1 mt-1"
                        onClick={handleBulkAdd}
                        disabled={bulkBusy || bulkText.trim() === ''}
                    >
                        {bulkBusy ? '追加中…' : `${bulkAxis}軸へ一括追加（1件でも不正なら全件中止）`}
                    </button>
                </div>
            )}

            {isAdding && (
                <div className="mb-2 p-2 bg-secondary/50 rounded border border-border">
                    <div className="flex gap-1 mb-1">
                        <select
                            className="bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                            value={newAxisType}
                            onChange={e => setNewAxisType(e.target.value as 'X' | 'Y')}
                        >
                            <option value="X">X (Vertical)</option>
                            <option value="Y">Y (Horizontal)</option>
                        </select>
                        <input
                            className="w-14 bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                            placeholder="Label"
                            value={newLabel}
                            onChange={e => setNewLabel(e.target.value)}
                        />
                        <input
                            className="w-16 bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                            type="number"
                            step="0.01"
                            placeholder="m"
                            value={newCoordinate}
                            onChange={e => setNewCoordinate(e.target.value)}
                        />
                    </div>
                    <button
                        className="w-full text-xs bg-blue-600 hover:bg-blue-500 text-white rounded py-1"
                        onClick={handleAdd}
                        disabled={!newLabel.trim()}
                    >
                        Add Grid
                    </button>
                </div>
            )}

            {/* リストは最大高つき＝通り芯が多い案件でも下の日常操作を押し出さない
                （スクロールはパネル内のみ・視覚検証 2026-08-10 指摘#3） */}
            <div className="max-h-56 overflow-y-auto">
            {xGrids.length > 0 && (
                <div className="mb-1">
                    <span className="text-[10px] text-gray-500 uppercase">X (Vertical)</span>
                    {xGrids.map(renderGridRow)}
                </div>
            )}

            {yGrids.length > 0 && (
                <div>
                    <span className="text-[10px] text-gray-500 uppercase">Y (Horizontal)</span>
                    {yGrids.map(renderGridRow)}
                </div>
            )}

            {grids.length === 0 && !isAdding && (
                <p className="text-xs text-gray-500">通り芯はまだありません</p>
            )}
            </div>
            </div>
        </details>
    );
}
