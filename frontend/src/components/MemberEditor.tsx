import { useState, useEffect } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { membersApi } from '@/services/api';
import { toast } from 'sonner';

interface MemberEditorProps {
    memberId: string;
}

type AnchorX = 'left' | 'center' | 'right';
type AnchorY = 'top' | 'center' | 'bottom';
type AnchorZ = 'bottom' | 'center' | 'top';

export function MemberEditor({ memberId }: MemberEditorProps) {
    const { currentProject, currentFloorId, updateMember } = useProjectStore();
    const currentFloor = currentProject?.floors.find(f => f.id === currentFloorId);
    const member = currentFloor?.members.find(m => m.id === memberId);

    const [formData, setFormData] = useState({
        name: '',
        width: 0,
        depth: 0,
        height: 0,
        pos_x: 0,
        pos_y: 0,
        pos_z: 0,
        type: 'COL',
        geometry: undefined as string | undefined
    });

    // Anchors
    const [anchorX, setAnchorX] = useState<AnchorX>('center');
    const [anchorY, setAnchorY] = useState<AnchorY>('center');
    const [anchorZ, setAnchorZ] = useState<AnchorZ>('bottom');

    const [isSaving, setIsSaving] = useState(false);
    const [saveError, setSaveError] = useState<string | null>(null);

    useEffect(() => {
        if (member) {
            setFormData({
                name: member.name,
                width: member.width || 0,
                depth: member.depth || 0,
                height: member.height || 0,
                pos_x: member.pos_x,
                pos_y: member.pos_y,
                pos_z: member.pos_z || 0,
                type: member.type as string,
                geometry: member.geometry // Initialize geometry from member
            });
        }
    }, [member]);

    if (!member) return null;

    const handleTextChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        setFormData(prev => ({ ...prev, [e.target.name]: e.target.value }));
    };

    // Smart Dimension Change Logic
    // When Dimension changes, Pos shifts based on Anchor
    const handleDimChange = (dim: 'width' | 'depth' | 'height', newValueStr: string) => {
        const newVal = parseFloat(newValueStr);
        if (isNaN(newVal)) return;

        setFormData(prev => {
            const oldVal = prev[dim];
            const diff = newVal - oldVal;

            const updates: Partial<typeof prev> = { [dim]: newVal };

            if (dim === 'width') {
                // X Axis
                if (anchorX === 'left') updates.pos_x = prev.pos_x + diff / 2;
                else if (anchorX === 'right') updates.pos_x = prev.pos_x - diff / 2;
                // Center: No pos change
            } else if (dim === 'depth') {
                // Y Axis (Note: Y Axis in standard math is Up, but usually screen is Top-Left?)
                // Assuming standard Cartesian for now (Center based).
                // Actually, in our World coords:
                // Grid: Y is Up? No, usually Y is Up in Math/PostGIS.
                // If "Top" (Max Y) is fixed, and Depth increases (Y Size), then Min Y decreases (Center moves Down).
                // "Top Fixed" (North Fixed) -> Extend South -> Center moves South (-Y).
                // "Bottom Fixed" (South Fixed) -> Extend North -> Center moves North (+Y).

                // Let's rely on UI icons to be clear.
                // Assuming anchors: 'top' (Max Y), 'bottom' (Min Y).

                if (anchorY === 'top') updates.pos_y = prev.pos_y - diff / 2;
                else if (anchorY === 'bottom') updates.pos_y = prev.pos_y + diff / 2;
            } else if (dim === 'height') {
                // Z Axis
                if (anchorZ === 'bottom') updates.pos_z = prev.pos_z + diff / 2;
                else if (anchorZ === 'top') updates.pos_z = prev.pos_z - diff / 2;
            }

            return { ...prev, ...updates };
        });
    };

    const handleSave = async () => {
        setIsSaving(true);
        setSaveError(null);
        try {
            const apiPayload = {
                ...formData,
                is_confirmed: true,
                geometry: formData.geometry || undefined
            };

            await membersApi.update(memberId, apiPayload);

            const storeUpdatePayload = {
                ...formData,
                is_confirmed: true,
                geometry: formData.geometry
            };
            updateMember(memberId, storeUpdatePayload);
            toast.success('部材情報を更新しました');
        } catch (error) {
            console.error('Update failed:', error);
            const msg = error instanceof Error ? error.message : '更新に失敗しました';
            setSaveError(msg);
        } finally {
            setIsSaving(false);
        }
    };

    // Helper for Anchor Buttons
    const LocalAnchorButton = ({ active, label, onClick }: { active: boolean, label: string, onClick: () => void }) => (
        <button
            onClick={onClick}
            className={`px-2 py-0.5 text-[10px] rounded border ${active
                ? 'bg-blue-600 text-white border-blue-500'
                : 'bg-slate-800 text-gray-400 border-slate-600 hover:bg-slate-700'}`}
        >
            {label}
        </button>
    );

    return (
        <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="member-editor-title"
            className="p-4 border-b border-gray-700 bg-slate-800/50"
        >
            <h3 id="member-editor-title" className="text-sm font-bold text-gray-300 mb-3 flex items-center gap-2">
                <span>📐</span> 寸法・ツラ調整 (Dimensions)
            </h3>

            <div className="space-y-4 mb-4">
                {/* Name */}
                <div>
                    <label htmlFor="member-name" className="text-xs text-gray-500 block mb-1">名称 (Name)</label>
                    <input
                        id="member-name"
                        type="text"
                        name="name"
                        title="部材名称"
                        value={formData.name}
                        onChange={handleTextChange}
                        className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1 text-sm text-white focus:border-blue-500 outline-none"
                    />
                </div>

                {/* Width Control */}
                <div>
                    <div className="flex justify-between items-center mb-1">
                        <label htmlFor="member-width" className="text-xs text-gray-500">幅 (Width) [m]</label>
                        <div className="flex gap-0.5">
                            <LocalAnchorButton active={anchorX === 'left'} label="◀ 左" onClick={() => setAnchorX('left')} />
                            <LocalAnchorButton active={anchorX === 'center'} label="●" onClick={() => setAnchorX('center')} />
                            <LocalAnchorButton active={anchorX === 'right'} label="右 ▶" onClick={() => setAnchorX('right')} />
                        </div>
                    </div>
                    <input
                        id="member-width"
                        type="number"
                        step="0.001"
                        title="部材幅(m)"
                        value={formData.width}
                        onChange={(e) => handleDimChange('width', e.target.value)}
                        className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1 text-sm text-white focus:border-blue-500 outline-none font-mono"
                    />
                </div>

                {/* Depth Control */}
                <div>
                    <div className="flex justify-between items-center mb-1">
                        <label htmlFor="member-depth" className="text-xs text-gray-500">奥行 (Depth) [m]</label>
                        <div className="flex gap-0.5">
                            <LocalAnchorButton active={anchorY === 'top'} label="▲ 上" onClick={() => setAnchorY('top')} />
                            <LocalAnchorButton active={anchorY === 'center'} label="●" onClick={() => setAnchorY('center')} />
                            <LocalAnchorButton active={anchorY === 'bottom'} label="下 ▼" onClick={() => setAnchorY('bottom')} />
                        </div>
                    </div>
                    <input
                        id="member-depth"
                        type="number"
                        step="0.001"
                        title="部材奥行(m)"
                        value={formData.depth}
                        onChange={(e) => handleDimChange('depth', e.target.value)}
                        className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1 text-sm text-white focus:border-blue-500 outline-none font-mono"
                    />
                </div>

                {/* Height Control */}
                <div>
                    <div className="flex justify-between items-center mb-1">
                        <label htmlFor="member-height" className="text-xs text-gray-500">高さ (Height) [m]</label>
                        <div className="flex gap-0.5">
                            <LocalAnchorButton active={anchorZ === 'top'} label="▲ 天" onClick={() => setAnchorZ('top')} />
                            <LocalAnchorButton active={anchorZ === 'center'} label="●" onClick={() => setAnchorZ('center')} />
                            <LocalAnchorButton active={anchorZ === 'bottom'} label="地 ▼" onClick={() => setAnchorZ('bottom')} />
                        </div>
                    </div>
                    <input
                        id="member-height"
                        type="number"
                        step="0.001"
                        title="部材高さ(m)"
                        value={formData.height}
                        onChange={(e) => handleDimChange('height', e.target.value)}
                        className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1 text-sm text-white focus:border-blue-500 outline-none font-mono"
                    />
                </div>
            </div>

            {saveError && (
                <div className="text-sm text-red-400 bg-red-500/10 rounded p-2 flex items-center justify-between border border-red-500/20 mb-2">
                    <span>{saveError}</span>
                    <button
                        onClick={handleSave}
                        className="text-xs underline ml-2 hover:text-red-300"
                    >
                        再試行
                    </button>
                </div>
            )}
            <button
                onClick={handleSave}
                disabled={isSaving}
                aria-label="部材情報を更新する"
                className="w-full py-2 bg-blue-600 hover:bg-blue-500 disabled:opacity-50 disabled:cursor-not-allowed text-white rounded text-xs font-bold shadow transition-colors flex items-center justify-center gap-2"
            >
                {isSaving ? (
                    <span className="animate-spin h-3 w-3 border-2 border-white border-t-transparent rounded-full"></span>
                ) : (
                    <>
                        <span>💾</span> 更新 (Apply)
                    </>
                )}
            </button>
        </div>
    );
}
