import React, { useState, useEffect } from 'react';
import { MemberMaster, MemberMasterCreate, MemberMasterUpdate, MemberType } from '@/types/master';
import { X, Save } from 'lucide-react';

interface MemberMasterEditorProps {
    project_id: string; // 新規作成時に必要
    initialData?: MemberMaster | null; // 編集時はデータあり、新規時はnull
    isOpen: boolean;
    onClose: () => void;
    onSave: (data: MemberMasterCreate | MemberMasterUpdate) => Promise<void>;
}

const DEFAULT_DATA: Partial<MemberMasterCreate> = {
    member_code: '',
    type: 'column',
    width_mm: 0,
    depth_mm: 0,
    height_mm: 0,
    thickness_mm: 0,
    specifications: {}
};

export default function MemberMasterEditor({
    project_id,
    initialData,
    isOpen,
    onClose,
    onSave
}: MemberMasterEditorProps) {
    const [formData, setFormData] = useState<Partial<MemberMasterCreate>>({ ...DEFAULT_DATA, project_id });
    const [isSubmitting, setIsSubmitting] = useState(false);
    const [jsonSpecs, setJsonSpecs] = useState<string>('{}');

    useEffect(() => {
        if (isOpen) {
            if (initialData) {
                setFormData(initialData);
                setJsonSpecs(JSON.stringify(initialData.specifications || {}, null, 2));
            } else {
                setFormData({ ...DEFAULT_DATA, project_id });
                setJsonSpecs('{}');
            }
        }
    }, [isOpen, initialData, project_id]);

    const handleChange = (field: keyof MemberMasterCreate, value: any) => {
        setFormData(prev => ({ ...prev, [field]: value }));
    };

    const handleSubmit = async (e: React.FormEvent) => {
        e.preventDefault();
        setIsSubmitting(true);
        try {
            // 仕様JSONのパース
            let specs = {};
            try {
                specs = JSON.parse(jsonSpecs);
            } catch (err) {
                alert('仕様JSONの形式が正しくありません');
                setIsSubmitting(false);
                return;
            }

            const dataToSave = {
                ...formData,
                specifications: specs
            };

            await onSave(dataToSave as MemberMasterCreate);
            onClose();
        } catch (error) {
            console.error(error);
            alert('保存に失敗しました');
        } finally {
            setIsSubmitting(false);
        }
    };

    if (!isOpen) return null;

    const isEdit = !!initialData;

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
            <div className="bg-gray-900 border border-gray-700 rounded-lg shadow-xl w-full max-w-2xl max-h-[90vh] flex flex-col">
                <div className="flex items-center justify-between p-4 border-b border-gray-700">
                    <h2 className="text-xl font-bold text-white">
                        {isEdit ? '部材マスター編集' : '部材マスター新規登録'}
                    </h2>
                    <button onClick={onClose} className="text-gray-400 hover:text-white">
                        <X className="w-5 h-5" />
                    </button>
                </div>

                <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-6 space-y-6">
                    {/* 基本情報 */}
                    <div className="grid grid-cols-2 gap-4">
                        <div>
                            <label className="block text-sm font-medium text-gray-400 mb-1">符号 *</label>
                            <input
                                required
                                type="text"
                                value={formData.member_code}
                                onChange={e => handleChange('member_code', e.target.value)}
                                className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white focus:border-cyan-500 outline-none"
                                placeholder="C1, G1 etc."
                            />
                        </div>
                        <div>
                            <label className="block text-sm font-medium text-gray-400 mb-1">種別 *</label>
                            <select
                                value={formData.type}
                                onChange={e => handleChange('type', e.target.value)}
                                className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white focus:border-cyan-500 outline-none"
                            >
                                <option value="column">柱 (Column)</option>
                                <option value="beam">梁 (Beam)</option>
                                <option value="wall">壁 (Wall)</option>
                                <option value="slab">スラブ (Slab)</option>
                                <option value="other">その他 (Other)</option>
                            </select>
                        </div>
                    </div>

                    <div className="grid grid-cols-2 gap-4">
                        <div>
                            <label className="block text-sm font-medium text-gray-400 mb-1">フロアなど(表示用)</label>
                            <input // floor_name は MemberMasterCreate に無いかも？ -> あ、MemberMasterにはある
                                type="text"
                                value={(formData as any).floor_name || ''}
                                onChange={e => handleChange('floor_id', e.target.value)} // floor_idにstringを入れているが、Mock的にはOKとする
                                className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white focus:border-cyan-500 outline-none"
                                placeholder="1F etc."
                            />
                            <p className="text-xs text-gray-500 mt-1">※本来はFloor IDを選択</p>
                        </div>
                    </div>

                    {/* 寸法情報 */}
                    <div className="border-t border-gray-700 pt-4">
                        <h3 className="text-sm font-bold text-gray-300 mb-3">基本寸法 (mm)</h3>
                        <div className="grid grid-cols-3 gap-4">
                            <div>
                                <label className="block text-xs text-gray-500 mb-1">幅 (Width)</label>
                                <input
                                    type="number"
                                    value={formData.width_mm}
                                    onChange={e => handleChange('width_mm', parseFloat(e.target.value))}
                                    className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white text-right focus:border-cyan-500 outline-none"
                                />
                            </div>
                            <div>
                                <label className="block text-xs text-gray-500 mb-1">奥行 (Depth)</label>
                                <input
                                    type="number"
                                    value={formData.depth_mm}
                                    onChange={e => handleChange('depth_mm', parseFloat(e.target.value))}
                                    className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white text-right focus:border-cyan-500 outline-none"
                                />
                            </div>
                            <div>
                                <label className="block text-xs text-gray-500 mb-1">高さ (Height)</label>
                                <input
                                    type="number"
                                    value={formData.height_mm}
                                    onChange={e => handleChange('height_mm', parseFloat(e.target.value))}
                                    className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white text-right focus:border-cyan-500 outline-none"
                                />
                            </div>
                            <div>
                                <label className="block text-xs text-gray-500 mb-1">厚さ (Thickness)</label>
                                <input
                                    type="number"
                                    value={formData.thickness_mm}
                                    onChange={e => handleChange('thickness_mm', parseFloat(e.target.value))}
                                    className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white text-right focus:border-cyan-500 outline-none"
                                />
                            </div>
                        </div>
                    </div>

                    {/* 詳細仕様 (JSON) */}
                    <div className="border-t border-gray-700 pt-4">
                        <h3 className="text-sm font-bold text-gray-300 mb-3">詳細仕様 (JSON)</h3>
                        <textarea
                            value={jsonSpecs}
                            onChange={e => setJsonSpecs(e.target.value)}
                            className="w-full h-32 bg-gray-800 border border-gray-600 rounded p-3 text-sm font-mono text-gray-300 focus:border-cyan-500 outline-none"
                            placeholder="{ 'concrete_fc': 21, 'main_rebar': 'D22' }"
                        />
                        <p className="text-xs text-gray-500 mt-1">
                            コンクリート強度(concrete_fc)、主筋(main_rebar)などをJSON形式で入力
                        </p>
                    </div>

                </form>

                <div className="flex items-center justify-end gap-3 p-4 border-t border-gray-700 bg-gray-800/50 rounded-b-lg">
                    <button
                        onClick={onClose}
                        className="px-4 py-2 text-sm font-medium text-gray-300 hover:text-white transition-colors"
                        disabled={isSubmitting}
                    >
                        キャンセル
                    </button>
                    <button
                        onClick={handleSubmit}
                        disabled={isSubmitting}
                        className="flex items-center gap-2 px-4 py-2 bg-cyan-600 hover:bg-cyan-700 text-white text-sm font-bold rounded shadow transition-colors disabled:opacity-50"
                    >
                        <Save className="w-4 h-4" />
                        {isSavingText(isSubmitting)}
                    </button>
                </div>
            </div>
        </div>
    );
}

function isSavingText(loading: boolean) {
    return loading ? '保存中...' : '保存する';
}
