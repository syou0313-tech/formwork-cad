'use client';

import React from 'react';
import { Member, useProjectStore } from '@/store/useProjectStore';

interface PositionSectionProps {
    member: Member;
    readOnly?: boolean;
}

export const PositionSection: React.FC<PositionSectionProps> = ({ member, readOnly = false }) => {
    const { updateMember, currentProject, currentFloorId } = useProjectStore();
    const isDisabled = readOnly || member.is_locked || member.is_deleted;

    // Fetch Grids for Current Floor
    const currentFloor = currentProject?.floors.find(f => f.id === currentFloorId);
    const grids = currentFloor?.grids || [];
    const xGrids = grids.filter(g => g.axis_type === 'X').sort((a, b) => a.coordinate - b.coordinate);
    const yGrids = grids.filter(g => g.axis_type === 'Y').sort((a, b) => a.coordinate - b.coordinate);

    // Handler for Anchor toggle
    const handleAnchorChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        updateMember(member.id, { is_anchor: e.target.checked });
    };

    return (
        <div className="p-4 border-b border-border">
            <div className="flex items-center justify-between mb-2">
                <h4 className="text-xs text-gray-400">位置 (m) — アンカー基準</h4>
                {!readOnly && !member.is_deleted && (
                    <label className="flex items-center gap-2 cursor-pointer">
                        <input
                            type="checkbox"
                            checked={!!member.is_anchor}
                            onChange={handleAnchorChange}
                            disabled={member.is_locked}
                            className="rounded border-gray-300 text-primary focus:ring-primary h-3 w-3"
                        />
                        <span className={`text-xs ${member.is_anchor ? 'font-bold text-yellow-500' : 'text-gray-500'}`}>
                            {member.is_anchor ? '★ ANCHOR' : 'Set Anchor'}
                        </span>
                    </label>
                )}
            </div>

            {/* Parametric Grid Selection */}
            <div className="grid grid-cols-2 gap-2 mb-2">
                <div>
                    <label className="text-xs text-gray-500">Grid X (Vertical)</label>
                    <select
                        value={member.grid_id_x || ""}
                        onChange={(e) => updateMember(member.id, { grid_id_x: e.target.value || null })}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-xs"
                    >
                        <option value="">(None - Absolute)</option>
                        {xGrids.map(g => (
                            <option key={g.id} value={g.id}>{g.label}</option>
                        ))}
                    </select>
                </div>
                <div>
                    <label className="text-xs text-gray-500">Grid Y (Horizontal)</label>
                    <select
                        value={member.grid_id_y || ""}
                        onChange={(e) => updateMember(member.id, { grid_id_y: e.target.value || null })}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-xs"
                    >
                        <option value="">(None - Absolute)</option>
                        {yGrids.map(g => (
                            <option key={g.id} value={g.id}>{g.label}</option>
                        ))}
                    </select>
                </div>
            </div>

            {/* Offsets (Visible if Grid Selected, or always for consistency? Always is better for "Parametric" feel) */}
            <div className="grid grid-cols-3 gap-2 mb-2">
                <div>
                    <label className="text-xs text-gray-500">Offset X</label>
                    <input
                        type="number"
                        step="0.001"
                        value={member.offset_x || 0}
                        onChange={(e) => updateMember(member.id, { offset_x: parseFloat(e.target.value) })}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm"
                    />
                </div>
                <div>
                    <label className="text-xs text-gray-500">Offset Y</label>
                    <input
                        type="number"
                        step="0.001"
                        value={member.offset_y || 0}
                        onChange={(e) => updateMember(member.id, { offset_y: parseFloat(e.target.value) })}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm"
                    />
                </div>
                <div>
                    <label className="text-xs text-gray-500">Offset Z</label>
                    <input
                        type="number"
                        step="0.001"
                        value={member.offset_z || 0}
                        onChange={(e) => updateMember(member.id, { offset_z: parseFloat(e.target.value) })}
                        disabled={isDisabled}
                        className="w-full bg-secondary border border-border rounded px-2 py-1 text-sm"
                    />
                </div>
            </div>


            <div className={`grid grid-cols-3 gap-2 transition-opacity ${isDisabled ? 'opacity-50' : 'opacity-100'}`}>
                {/* 表示用座標 (アンカーからの距離) */}
                <div>
                    <label className="text-xs text-gray-500">X (参照)</label>
                    <input
                        type="number"
                        value={member.pos_x.toFixed(3)}
                        readOnly={true} // Always ReadOnly if driven by backend/grid
                        // If we allow Absolute editing when NO grid is selected, we can condition this.
                        // For now, let's allow editing if NO grid is selected.
                        disabled={isDisabled || !!member.grid_id_x}
                        onChange={(e) => !member.grid_id_x && updateMember(member.id, { pos_x: parseFloat(e.target.value) })}
                        className={`w-full bg-secondary border border-border rounded px-2 py-1 text-sm ${member.grid_id_x ? 'cursor-not-allowed bg-gray-100 text-gray-400' : ''}`}
                    />
                </div>
                <div>
                    <label className="text-xs text-gray-500">Y (参照)</label>
                    <input
                        type="number"
                        value={member.pos_y.toFixed(3)}
                        readOnly={true}
                        disabled={isDisabled || !!member.grid_id_y}
                        onChange={(e) => !member.grid_id_y && updateMember(member.id, { pos_y: parseFloat(e.target.value) })}
                        className={`w-full bg-secondary border border-border rounded px-2 py-1 text-sm ${member.grid_id_y ? 'cursor-not-allowed bg-gray-100 text-gray-400' : ''}`}
                    />
                </div>
                <div>
                    <label className="text-xs text-gray-500">Z (参照)</label>
                    <input
                        type="number"
                        step="0.001"
                        value={member.pos_z}
                        // Z is typically independent of X/Y grid, but could be Level-based (Phase 4).
                        // For now, treat Z as editable absolute unless offset_z is strictly used logic (which we just added).
                        // If we use offset_z, pos_z should be FloorLevel + offset_z? 
                        // Backend logic: pos_z = offset_z (if no parent Z).
                        // Let's bind pos_z for direct editing for now.
                        onChange={(e) => updateMember(member.id, { pos_z: parseFloat(e.target.value) })}
                        readOnly={isDisabled}
                        disabled={isDisabled}
                        className={`w-full bg-secondary border rounded px-2 py-1 text-sm transition-colors ${isDisabled ? 'cursor-not-allowed opacity-50' : 'hover:border-primary focus:border-primary focus:outline-none'
                            } border-border`}
                    />
                </div>
            </div>

            {/* アンカーからの相対距離 */}
            {(member.relative_x !== undefined || member.relative_y !== undefined) && (
                <div className="mt-2 pt-2 border-t border-dashed border-border">
                    <h5 className="text-[10px] text-gray-400 mb-1">
                        {member.is_anchor ? '★ アンカー原点 (0, 0)' : 'アンカーからの距離 (m)'}
                    </h5>
                    <div className="grid grid-cols-2 gap-2">
                        <div>
                            <label className="text-[10px] text-gray-500">Ref X</label>
                            <div className="text-xs font-mono text-gray-700 bg-gray-50/50 px-2 py-1 rounded">
                                {member.relative_x?.toFixed(3) ?? '-'}
                            </div>
                        </div>
                        <div>
                            <label className="text-[10px] text-gray-500">Ref Y</label>
                            <div className="text-xs font-mono text-gray-700 bg-gray-50/50 px-2 py-1 rounded">
                                {member.relative_y?.toFixed(3) ?? '-'}
                            </div>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
};
