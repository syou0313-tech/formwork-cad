import { formatApiError } from '@/constants/errorMessages';
import { useState, useEffect, useRef } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { isMissingDimension } from '@/utils/memberInputStatus';
import { toast } from 'sonner';

interface MemberEditorProps {
    memberId: string;
}

type AnchorX = 'left' | 'center' | 'right';
type AnchorY = 'top' | 'center' | 'bottom';
type AnchorZ = 'bottom' | 'center' | 'top';
type DimensionField = 'width' | 'depth' | 'height';
const DIMENSION_FIELDS: DimensionField[] = ['width', 'depth', 'height'];

export function MemberEditor({ memberId }: MemberEditorProps) {
    const { currentProject, currentFloorId, submitMemberReview } = useProjectStore();
    const currentFloor = currentProject?.floors.find(f => f.id === currentFloorId);
    const member = currentFloor?.members.find(m => m.id === memberId);

    const [formData, setFormData] = useState({
        name: '',
        // null は未入力（欄は空欄）。保存値の 0 と区別する
        width: null as number | null,
        depth: null as number | null,
        height: null as number | null,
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

    // フォームを開いた時の値。これと違う項目だけを保存する。全部を渡すと、開いた後に
    // 他の人が変えた項目を「自分の変更」として黙って送り返してしまう（見ていた値では検知できない）
    // raw はその時の保存値で、見ていた値として送る（打っている間に届いた他の人の値を確認なしで上書きしない）
    const seededRef = useRef<{ memberId: string; values: typeof formData; raw: Record<string, unknown> } | null>(null);
    // 基準点で位置をずらす元の寸法。途中で空欄を挟んでも差分がずれないように控える。未入力の寸法は null のまま
    const anchorBase = useRef<Record<DimensionField, number | null>>({ width: null, depth: null, height: null });

    useEffect(() => {
        if (!member) return;
        const seeded = seededRef.current;
        // 打っている間は保存の応答や再取得で入力を崩さない
        const isDirty = seeded?.memberId === member.id
            && JSON.stringify(seeded.values) !== JSON.stringify(formData);
        if (isDirty) return;
        const dimensionOf = (field: DimensionField) =>
            isMissingDimension(member, field) ? null : (member[field] ?? null);
        const values = {
            name: member.name,
            width: dimensionOf('width'),
            depth: dimensionOf('depth'),
            height: dimensionOf('height'),
            pos_x: member.pos_x,
            pos_y: member.pos_y,
            pos_z: member.pos_z || 0,
            type: member.type as string,
            geometry: member.geometry,
        };
        seededRef.current = {
            memberId: member.id,
            values,
            raw: {
                name: member.name, type: member.type, geometry: member.geometry ?? null,
                width: member.width ?? null, depth: member.depth ?? null, height: member.height ?? null,
                pos_x: member.pos_x, pos_y: member.pos_y, pos_z: member.pos_z ?? null,
            },
        };
        anchorBase.current = { width: values.width, depth: values.depth, height: values.height };
        setFormData(values);
        // formData は打鍵のたびに変わる。読み直しの契機は部材の変化だけ
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [member]);

    if (!member) return null;

    const handleTextChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        setFormData(prev => ({ ...prev, [e.target.name]: e.target.value }));
    };

    // Smart Dimension Change Logic
    // When Dimension changes, Pos shifts based on Anchor
    // 空欄は「この寸法を変えない」（プロパティ欄の寸法と同じ）。未入力の寸法には端の位置がないので、位置はずらさない
    const handleDimChange = (dim: DimensionField, newValueStr: string) => {
        const blank = newValueStr.trim() === '';
        const parsed = parseFloat(newValueStr);
        if (!blank && isNaN(parsed)) return;
        const newVal = blank ? null : parsed;

        const base = anchorBase.current[dim];
        const target = blank ? (seededRef.current?.values[dim] ?? null) : parsed;
        const diff = base !== null && target !== null ? target - base : 0;
        if (base !== null && target !== null) anchorBase.current[dim] = target;

        setFormData(prev => {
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

            // 空欄へ戻したら位置も保存値へ戻す（差分の足し引きだと端数が残り、変えていない位置を送ってしまう）
            const seeded = seededRef.current?.values;
            if (blank && seeded) {
                const axis = ({ width: 'pos_x', depth: 'pos_y', height: 'pos_z' } as const)[dim];
                updates[axis] = seeded[axis];
            }

            return { ...prev, ...updates };
        });
    };

    const handleSave = async () => {
        setIsSaving(true);
        setSaveError(null);
        try {
            const seeded = seededRef.current?.values;
            // 空欄のままの寸法は送らない（0 にも未入力にもしない。保存値のまま）
            const submitted = { ...formData };
            for (const dim of DIMENSION_FIELDS) {
                if (submitted[dim] === null) submitted[dim] = seeded?.[dim] ?? null;
            }
            const changed = Object.fromEntries(Object.entries(submitted).filter(([key, value]) =>
                seeded?.[key as keyof typeof formData] !== value));
            const raw = seededRef.current?.raw ?? {};
            const saved = await submitMemberReview(memberId, changed, { confirm: false, seen: { values: raw } });
            if (saved) {
                // 保存した値を次の比較の元にする（同じ値へ戻す編集も保存できるように）
                seededRef.current = { memberId, values: submitted, raw: { ...raw, ...changed } };
                setFormData(submitted);
                toast.success('入力を保存しました。原図照合から明示確認してください。');
            }
            else setSaveError('保存できませんでした。表示された理由を確認してください。');
        } catch (error) {
            console.error('Update failed:', error);
            setSaveError(formatApiError(error, '更新に失敗しました'));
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
            role="group"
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
                        <div className="flex gap-0.5" title="幅を変更したときに動かさない端">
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
                        value={formData.width ?? ''}
                        placeholder="未入力"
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
                        value={formData.depth ?? ''}
                        placeholder="未入力"
                        onChange={(e) => handleDimChange('depth', e.target.value)}
                        className="w-full bg-slate-900 border border-slate-700 rounded px-2 py-1 text-sm text-white focus:border-blue-500 outline-none font-mono"
                    />
                </div>

                {/* Height Control */}
                <div>
                    <div className="flex justify-between items-center mb-1">
                        <label htmlFor="member-height" className="text-xs text-gray-500">高さ (Height) [m]</label>
                        <div className="flex gap-0.5" title="高さを変更したときに動かさない端。原図の標高基準の指定は原図照合で行います">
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
                        value={formData.height ?? ''}
                        placeholder="未入力"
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
