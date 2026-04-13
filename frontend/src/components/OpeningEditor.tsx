'use client';

import React, { useState, useEffect } from 'react';
import { useProjectStore, Opening } from '@/store/useProjectStore';
import { openingsApi } from '@/services/api';
import { toast } from 'sonner';

interface OpeningEditorProps {
    memberId: string;
}

const OPENING_TYPES = [
    { value: 'WINDOW', label: '窓' },
    { value: 'DOOR', label: 'ドア' },
    { value: 'OTHER', label: 'その他' },
];

export function OpeningEditor({ memberId }: OpeningEditorProps) {
    const { currentProject, fetchProject } = useProjectStore();
    const [openings, setOpenings] = useState<Opening[]>([]);
    const [isLoading, setIsLoading] = useState(false);
    const [isAdding, setIsAdding] = useState(false);
    const [newType, setNewType] = useState('WINDOW');
    const [newName, setNewName] = useState('');
    const [newWidth, setNewWidth] = useState('1.0');
    const [newHeight, setNewHeight] = useState('1.0');
    const [newOffsetX, setNewOffsetX] = useState('0');
    const [newOffsetZ, setNewOffsetZ] = useState('0');

    // Fetch openings when memberId changes
    useEffect(() => {
        let cancelled = false;
        const fetchOpenings = async () => {
            setIsLoading(true);
            try {
                const data = await openingsApi.list(memberId);
                if (!cancelled) {
                    setOpenings(data.openings || []);
                }
            } catch {
                if (!cancelled) {
                    setOpenings([]);
                }
            } finally {
                if (!cancelled) {
                    setIsLoading(false);
                }
            }
        };
        fetchOpenings();
        return () => { cancelled = true; };
    }, [memberId]);

    const handleAdd = async () => {
        if (!currentProject) return;

        try {
            await openingsApi.create(memberId, {
                type: newType,
                name: newName.trim() || undefined,
                width: parseFloat(newWidth) || 1.0,
                height: parseFloat(newHeight) || 1.0,
                offset_x: parseFloat(newOffsetX) || 0,
                offset_z: parseFloat(newOffsetZ) || 0,
            });
            // Refresh openings list
            const data = await openingsApi.list(memberId);
            setOpenings(data.openings || []);
            // Refresh project to update calculations
            await fetchProject(currentProject.id);
            setIsAdding(false);
            resetForm();
            toast.success('開口部を追加しました');
        } catch {
            toast.error('開口部の追加に失敗しました');
        }
    };

    const handleDelete = async (openingId: string) => {
        if (!currentProject) return;

        try {
            await openingsApi.delete(openingId);
            setOpenings(prev => prev.filter(o => o.id !== openingId));
            await fetchProject(currentProject.id);
            toast.success('開口部を削除しました');
        } catch {
            toast.error('開口部の削除に失敗しました');
        }
    };

    const resetForm = () => {
        setNewType('WINDOW');
        setNewName('');
        setNewWidth('1.0');
        setNewHeight('1.0');
        setNewOffsetX('0');
        setNewOffsetZ('0');
    };

    if (isLoading) {
        return (
            <div className="px-4 py-2">
                <p className="text-xs text-gray-500">Loading openings...</p>
            </div>
        );
    }

    return (
        <div className="border-t border-border">
            <div className="px-4 py-2 flex items-center justify-between">
                <h4 className="text-xs font-semibold text-gray-400 uppercase tracking-wider">
                    Openings ({openings.length})
                </h4>
                <button
                    className="text-xs text-blue-400 hover:text-blue-300"
                    onClick={() => setIsAdding(!isAdding)}
                >
                    {isAdding ? 'Cancel' : '+ Add'}
                </button>
            </div>

            {isAdding && (
                <div className="mx-4 mb-2 p-2 bg-secondary/50 rounded border border-border">
                    <div className="grid grid-cols-2 gap-1 mb-1">
                        <div>
                            <label className="text-[10px] text-gray-500">Type</label>
                            <select
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                value={newType}
                                onChange={e => setNewType(e.target.value)}
                            >
                                {OPENING_TYPES.map(t => (
                                    <option key={t.value} value={t.value}>{t.label}</option>
                                ))}
                            </select>
                        </div>
                        <div>
                            <label className="text-[10px] text-gray-500">Name</label>
                            <input
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                placeholder="W1, D1..."
                                value={newName}
                                onChange={e => setNewName(e.target.value)}
                            />
                        </div>
                        <div>
                            <label className="text-[10px] text-gray-500">Width (m)</label>
                            <input
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                type="number"
                                step="0.01"
                                value={newWidth}
                                onChange={e => setNewWidth(e.target.value)}
                            />
                        </div>
                        <div>
                            <label className="text-[10px] text-gray-500">Height (m)</label>
                            <input
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                type="number"
                                step="0.01"
                                value={newHeight}
                                onChange={e => setNewHeight(e.target.value)}
                            />
                        </div>
                        <div>
                            <label className="text-[10px] text-gray-500">Offset X (m)</label>
                            <input
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                type="number"
                                step="0.01"
                                value={newOffsetX}
                                onChange={e => setNewOffsetX(e.target.value)}
                            />
                        </div>
                        <div>
                            <label className="text-[10px] text-gray-500">Offset Z (m)</label>
                            <input
                                className="w-full bg-secondary border border-border rounded px-1 py-0.5 text-xs"
                                type="number"
                                step="0.01"
                                value={newOffsetZ}
                                onChange={e => setNewOffsetZ(e.target.value)}
                            />
                        </div>
                    </div>
                    <button
                        className="w-full text-xs bg-blue-600 hover:bg-blue-500 text-white rounded py-1 mt-1"
                        onClick={handleAdd}
                    >
                        Add Opening
                    </button>
                </div>
            )}

            <div className="px-4 pb-2 space-y-1">
                {openings.map(opening => {
                    const area = opening.area ?? (opening.width * opening.height);
                    const isDeducted = opening.is_deducted ?? area > 0.5;
                    const typeLabel = OPENING_TYPES.find(t => t.value === opening.type)?.label || opening.type;

                    return (
                        <div
                            key={opening.id}
                            className="flex items-center justify-between py-1 px-2 rounded text-xs bg-secondary/30 group"
                        >
                            <div className="flex items-center gap-2">
                                <span className={`inline-block w-2 h-2 rounded-full ${isDeducted ? 'bg-red-400' : 'bg-green-400'}`} />
                                <span className="text-gray-300 font-mono">
                                    {opening.name || typeLabel}
                                </span>
                                <span className="text-gray-500">
                                    {opening.width}x{opening.height}m
                                </span>
                                <span className={`text-[10px] ${isDeducted ? 'text-red-400' : 'text-green-400'}`}>
                                    {area.toFixed(2)}m2 {isDeducted ? '(deduct)' : ''}
                                </span>
                            </div>
                            <button
                                className="text-gray-500 hover:text-red-400 opacity-0 group-hover:opacity-100 transition-opacity"
                                onClick={() => handleDelete(opening.id)}
                                title="Delete"
                            >
                                x
                            </button>
                        </div>
                    );
                })}

                {openings.length === 0 && !isAdding && (
                    <p className="text-xs text-gray-500">No openings</p>
                )}
            </div>
        </div>
    );
}
