'use client';

import React, { useState } from 'react';
import { useProjectStore, Grid } from '@/store/useProjectStore';
import { gridsApi, apiErrorMessage } from '@/services/api';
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
            toast.error(apiErrorMessage(e, '通り芯の追加に失敗しました'));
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
            toast.error(apiErrorMessage(e, '通り芯の更新に失敗しました'));
        }
    };

    const handleDelete = async (gridId: string) => {
        if (!currentProject) return;

        try {
            await gridsApi.delete(gridId);
            await fetchProject(currentProject.id);
            toast.success('通り芯を削除しました');
        } catch {
            toast.error('通り芯の削除に失敗しました（参照中の部材がある可能性があります）');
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
        <div className="px-3 py-2 border-t border-border">
            <div className="flex items-center justify-between mb-2">
                <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider">
                    Grid Lines ({grids.length})
                </h4>
                <button
                    className="text-xs text-blue-400 hover:text-blue-300"
                    onClick={() => setIsAdding(!isAdding)}
                >
                    {isAdding ? 'Cancel' : '+ Add'}
                </button>
            </div>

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
                <p className="text-xs text-gray-500">No grid lines</p>
            )}
        </div>
    );
}
