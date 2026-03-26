import React, { useState, useEffect } from 'react';

/**
 * 部材の種類
 */
type ElementType = 'column' | 'beam' | 'wall' | 'slab';

/**
 * 選択された部材の情報
 */
interface SelectedElement {
    id: string;
    type: ElementType;
    symbol?: string;        // C1, G1など
    width_mm: number;
    depth_mm?: number;      // 柱のみ
    height_mm: number;
    thickness_mm?: number;  // 壁、スラブのみ
    length_mm?: number;     // 梁のみ
    position?: { x: number; y: number; z: number };
    floor?: string;
    formwork_area_sqm?: number; // 自動計算（読み取り専用）
    net_volume_m3?: number;     // 自動計算（読み取り専用）
}

/**
 * プロパティパネルのProps
 */
interface PropertyPanelProps {
    selectedElement: SelectedElement | null;
    onSave: (updatedElement: SelectedElement) => Promise<void>;
    onCancel: () => void;
}

/**
 * 部材種別の日本語名
 */
const ELEMENT_TYPE_LABELS: Record<ElementType, string> = {
    column: '柱',
    beam: '梁',
    wall: '壁',
    slab: 'スラブ'
};

/**
 * 部材種別のアイコン
 */
const ELEMENT_TYPE_ICONS: Record<ElementType, string> = {
    column: '🏛️',
    beam: '🏗️',
    wall: '🧱',
    slab: '⬜'
};

/**
 * プロパティパネルコンポーネント
 * 
 * 選択された部材の情報を表示し、寸法を編集できるパネル
 */
export default function PropertyPanel({
    selectedElement,
    onSave,
    onCancel
}: PropertyPanelProps) {
    const [editedElement, setEditedElement] = useState<SelectedElement | null>(null);
    const [isSaving, setIsSaving] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [hasChanges, setHasChanges] = useState(false);

    // 選択された部材が変更されたら編集用の状態を更新
    useEffect(() => {
        setEditedElement(selectedElement);
        setError(null);
        setHasChanges(false);
    }, [selectedElement]);

    // ショートカットキー (Enter: 保存, Esc: キャンセル)
    useEffect(() => {
        const handleKeyDown = (e: KeyboardEvent) => {
            if (e.key === 'Enter' && !isSaving && hasChanges) {
                e.preventDefault();
                handleSave();
            } else if (e.key === 'Escape') {
                e.preventDefault();
                handleCancel();
            }
        };

        window.addEventListener('keydown', handleKeyDown);
        return () => window.removeEventListener('keydown', handleKeyDown);
    }, [isSaving, hasChanges]);

    if (!selectedElement || !editedElement) {
        return null;
    }

    /**
     * 入力値の変更ハンドラー
     */
    const handleChange = (field: keyof SelectedElement, value: number) => {
        setEditedElement({
            ...editedElement,
            [field]: value
        });
        setHasChanges(true);
    };

    /**
     * 保存ボタンのハンドラー
     */
    const handleSave = async () => {
        if (!editedElement) return;

        // バリデーション
        if (editedElement.width_mm <= 0 || editedElement.height_mm <= 0) {
            setError('寸法は0より大きい値を入力してください');
            return;
        }

        if (editedElement.type === 'column' && (!editedElement.depth_mm || editedElement.depth_mm <= 0)) {
            setError('柱の奥行は0より大きい値を入力してください');
            return;
        }

        setIsSaving(true);
        setError(null);

        try {
            await onSave(editedElement);
        } catch (err) {
            setError(err instanceof Error ? err.message : '保存に失敗しました');
        } finally {
            setIsSaving(false);
        }
    };

    /**
     * キャンセルボタンのハンドラー
     */
    const handleCancel = () => {
        setEditedElement(null);
        setError(null);
        onCancel();
    };

    return (
        <div className="w-80 bg-gray-900 border-l border-gray-700 flex flex-col h-full">
            {/* ヘッダー */}
            <div className="p-4 border-b border-gray-700 bg-gray-800/50">
                <div className="flex items-center justify-between">
                    <h2 className="text-lg font-bold text-white flex items-center gap-2">
                        <span>{ELEMENT_TYPE_ICONS[selectedElement.type]}</span>
                        <span>プロパティ</span>
                    </h2>
                    <button
                        onClick={handleCancel}
                        className="text-gray-400 hover:text-white transition-colors"
                        title="閉じる"
                    >
                        ✕
                    </button>
                </div>
                <div className="mt-2 text-sm text-gray-400">
                    {ELEMENT_TYPE_LABELS[selectedElement.type]}
                    {selectedElement.symbol && ` (${selectedElement.symbol})`}
                </div>
            </div>

            {/* コンテンツ */}
            <div className="flex-1 overflow-y-auto p-4 space-y-4 custom-scrollbar">
                {/* 部材ID */}
                <div>
                    <label className="block text-sm font-medium text-gray-400 mb-1">
                        部材ID
                    </label>
                    <div className="text-sm text-gray-300 font-mono bg-gray-800 px-3 py-2 rounded">
                        {selectedElement.id.substring(0, 8)}...
                    </div>
                </div>

                {/* 部材符号 */}
                {selectedElement.symbol && (
                    <div>
                        <label className="block text-sm font-medium text-gray-400 mb-1">
                            部材符号
                        </label>
                        <div className="text-sm text-gray-300 bg-gray-800 px-3 py-2 rounded">
                            {selectedElement.symbol}
                        </div>
                    </div>
                )}

                {/* フロア */}
                {selectedElement.floor && (
                    <div>
                        <label className="block text-sm font-medium text-gray-400 mb-1">
                            フロア
                        </label>
                        <div className="text-sm text-gray-300 bg-gray-800 px-3 py-2 rounded">
                            {selectedElement.floor}
                        </div>
                    </div>
                )}

                {/* 寸法入力 */}
                <div className="border-t border-gray-700 pt-4">
                    <h3 className="text-sm font-bold text-white mb-3">寸法（mm）</h3>

                    {/* 幅 */}
                    <div className="mb-3">
                        <label className="block text-sm font-medium text-gray-400 mb-1">
                            幅
                        </label>
                        <input
                            type="number"
                            value={editedElement.width_mm}
                            onChange={(e) => handleChange('width_mm', parseFloat(e.target.value))}
                            className={`w-full bg-gray-800 border rounded px-3 py-2 text-white focus:outline-none focus:border-cyan-500 ${editedElement.width_mm !== selectedElement.width_mm
                                    ? 'border-yellow-500 bg-yellow-900/20'
                                    : 'border-gray-600'
                                }`}
                            min="0"
                            step="10"
                        />
                    </div>

                    {/* 奥行（柱のみ） */}
                    {editedElement.type === 'column' && (
                        <div className="mb-3">
                            <label className="block text-sm font-medium text-gray-400 mb-1">
                                奥行
                            </label>
                            <input
                                type="number"
                                value={editedElement.depth_mm || 0}
                                onChange={(e) => handleChange('depth_mm', parseFloat(e.target.value))}
                                className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white focus:outline-none focus:border-cyan-500"
                                min="0"
                                step="10"
                            />
                        </div>
                    )}

                    {/* 高さ */}
                    <div className="mb-3">
                        <label className="block text-sm font-medium text-gray-400 mb-1">
                            高さ
                        </label>
                        <input
                            type="number"
                            value={editedElement.height_mm}
                            onChange={(e) => handleChange('height_mm', parseFloat(e.target.value))}
                            className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white focus:outline-none focus:border-cyan-500"
                            min="0"
                            step="10"
                        />
                    </div>

                    {/* 厚さ（壁、スラブのみ） */}
                    {(editedElement.type === 'wall' || editedElement.type === 'slab') && (
                        <div className="mb-3">
                            <label className="block text-sm font-medium text-gray-400 mb-1">
                                厚さ
                            </label>
                            <input
                                type="number"
                                value={editedElement.thickness_mm || 0}
                                onChange={(e) => handleChange('thickness_mm', parseFloat(e.target.value))}
                                className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white focus:outline-none focus:border-cyan-500"
                                min="0"
                                step="10"
                            />
                        </div>
                    )}

                    {/* 長さ（梁のみ） */}
                    {editedElement.type === 'beam' && (
                        <div className="mb-3">
                            <label className="block text-sm font-medium text-gray-400 mb-1">
                                長さ
                            </label>
                            <input
                                type="number"
                                value={editedElement.length_mm || 0}
                                onChange={(e) => handleChange('length_mm', parseFloat(e.target.value))}
                                className="w-full bg-gray-800 border border-gray-600 rounded px-3 py-2 text-white focus:outline-none focus:border-cyan-500"
                                min="0"
                                step="10"
                            />
                        </div>
                    )}
                </div>

                {/* 計算結果（読み取り専用） */}
                {(selectedElement.formwork_area_sqm !== undefined || selectedElement.net_volume_m3 !== undefined) && (
                    <div className="border-t border-gray-700 pt-4">
                        <h3 className="text-sm font-bold text-white mb-3">計算結果</h3>

                        {selectedElement.formwork_area_sqm !== undefined && (
                            <div className="mb-2">
                                <label className="block text-sm font-medium text-gray-400 mb-1">
                                    型枠面積
                                </label>
                                <div className="text-sm text-cyan-400 font-mono bg-gray-800 px-3 py-2 rounded">
                                    {selectedElement.formwork_area_sqm.toFixed(2)} ㎡
                                </div>
                            </div>
                        )}

                        {selectedElement.net_volume_m3 !== undefined && (
                            <div className="mb-2">
                                <label className="block text-sm font-medium text-gray-400 mb-1">
                                    体積
                                </label>
                                <div className="text-sm text-white font-mono bg-gray-800 px-3 py-2 rounded">
                                    {selectedElement.net_volume_m3.toFixed(4)} m³
                                </div>
                            </div>
                        )}

                        <div className="mt-2 text-xs text-gray-500">
                            ※ 保存後に再計算されます
                        </div>
                    </div>
                )}

                {/* エラーメッセージ */}
                {error && (
                    <div className="bg-red-900/30 border border-red-500 rounded p-3 text-sm text-red-300">
                        {error}
                    </div>
                )}
            </div>

            {/* フッター（ボタン） */}
            <div className="p-4 border-t border-gray-700 bg-gray-800/30 space-y-2">
                <button
                    onClick={handleSave}
                    disabled={isSaving || !hasChanges}
                    className="w-full bg-cyan-600 hover:bg-cyan-700 disabled:bg-gray-600 text-white font-medium py-2 px-4 rounded transition-colors disabled:cursor-not-allowed"
                    title={hasChanges ? 'Enterキーでも保存できます' : '変更がありません'}
                >
                    {isSaving ? '保存中...' : hasChanges ? '保存して再計算 (Enter)' : '変更なし'}
                </button>
                <button
                    onClick={handleCancel}
                    disabled={isSaving}
                    className="w-full bg-gray-700 hover:bg-gray-600 disabled:bg-gray-800 text-white font-medium py-2 px-4 rounded transition-colors disabled:cursor-not-allowed"
                    title="Escキーでもキャンセルできます"
                >
                    キャンセル (Esc)
                </button>
            </div>
        </div>
    );
}
