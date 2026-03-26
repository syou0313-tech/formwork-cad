import { useState } from 'react';
import { Plus, X, Minus } from 'lucide-react';

interface ContextMenuProps {
    x: number;
    y: number;
    onAddToEstimation: () => void;
    onToggleDeduction: () => void;
    isDeduction?: boolean;
    onClose: () => void;
}

export default function ContextMenu({ x, y, onAddToEstimation, onToggleDeduction, isDeduction, onClose }: ContextMenuProps) {
    return (
        <>
            {/* Backdrop to close menu */}
            <div
                className="fixed inset-0 z-40"
                onClick={onClose}
            />

            {/* Context Menu */}
            <div
                className="fixed z-50 bg-white rounded-lg shadow-xl border border-gray-200 py-1 min-w-[200px]"
                style={{ left: `${x}px`, top: `${y}px` }}
            >
                <button
                    onClick={() => {
                        onAddToEstimation();
                        onClose();
                    }}
                    className="w-full px-4 py-2 text-left hover:bg-blue-50 flex items-center gap-2 text-sm text-gray-700 hover:text-blue-600 transition-colors"
                >
                    <Plus className="w-4 h-4" />
                    積算項目に追加
                </button>
                <button
                    onClick={() => {
                        onToggleDeduction();
                        onClose();
                    }}
                    className="w-full px-4 py-2 text-left hover:bg-red-50 flex items-center gap-2 text-sm text-gray-700 hover:text-red-600 transition-colors"
                >
                    <Minus className="w-4 h-4" />
                    {isDeduction ? '控除を解除' : '控除として設定'}
                </button>
            </div>
        </>
    );
}

interface EstimationDialogProps {
    area: number;
    shapeType: 'rectangle' | 'polygon';
    onConfirm: (data: { name: string; unit: string; unitPrice: number }) => void;
    onCancel: () => void;
}

export function EstimationDialog({ area, shapeType, onConfirm, onCancel }: EstimationDialogProps) {
    const [name, setName] = useState('');
    const [unit, setUnit] = useState('m²');
    const [unitPrice, setUnitPrice] = useState<number>(0);

    const handleSubmit = (e: React.FormEvent) => {
        e.preventDefault();
        if (!name.trim()) {
            alert('項目名を入力してください');
            return;
        }
        onConfirm({ name: name.trim(), unit, unitPrice });
    };

    return (
        <>
            {/* Backdrop */}
            <div className="fixed inset-0 bg-black bg-opacity-50 z-50 flex items-center justify-center">
                {/* Dialog */}
                <div className="bg-white rounded-lg shadow-2xl w-full max-w-md mx-4">
                    {/* Header */}
                    <div className="flex items-center justify-between px-6 py-4 border-b border-gray-200">
                        <h2 className="text-lg font-semibold text-gray-800">積算項目に追加</h2>
                        <button
                            onClick={onCancel}
                            className="text-gray-400 hover:text-gray-600 transition-colors"
                        >
                            <X className="w-5 h-5" />
                        </button>
                    </div>

                    {/* Body */}
                    <form onSubmit={handleSubmit} className="p-6 space-y-4">
                        {/* Shape Info */}
                        <div className="p-3 bg-blue-50 rounded border border-blue-200">
                            <div className="text-sm text-blue-700 font-medium">
                                {shapeType === 'rectangle' ? '矩形' : 'ポリゴン'}
                            </div>
                            <div className="text-lg font-bold text-blue-800 mt-1">
                                面積: {area.toFixed(2)} m²
                            </div>
                        </div>

                        {/* Item Name */}
                        <div className="space-y-2">
                            <label className="block text-sm font-medium text-gray-700">
                                項目名 <span className="text-red-500">*</span>
                            </label>
                            <input
                                type="text"
                                value={name}
                                onChange={(e) => setName(e.target.value)}
                                placeholder="例: 型枠"
                                className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none"
                                required
                            />
                        </div>

                        {/* Unit */}
                        <div className="space-y-2">
                            <label className="block text-sm font-medium text-gray-700">
                                単位
                            </label>
                            <select
                                value={unit}
                                onChange={(e) => setUnit(e.target.value)}
                                className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none"
                            >
                                <option value="m²">m²</option>
                                <option value="m">m</option>
                                <option value="個">個</option>
                                <option value="式">式</option>
                            </select>
                        </div>

                        {/* Unit Price */}
                        <div className="space-y-2">
                            <label className="block text-sm font-medium text-gray-700">
                                単価（円）
                            </label>
                            <input
                                type="number"
                                value={unitPrice}
                                onChange={(e) => setUnitPrice(parseFloat(e.target.value) || 0)}
                                placeholder="0"
                                min="0"
                                step="1"
                                className="w-full px-3 py-2 border border-gray-300 rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none"
                            />
                        </div>

                        {/* Total Price Preview */}
                        {unitPrice > 0 && (
                            <div className="p-3 bg-green-50 rounded border border-green-200">
                                <div className="text-sm text-green-700">合計金額（概算）</div>
                                <div className="text-xl font-bold text-green-800 mt-1">
                                    ¥{(area * unitPrice).toLocaleString()}
                                </div>
                            </div>
                        )}

                        {/* Actions */}
                        <div className="flex gap-3 pt-4">
                            <button
                                type="button"
                                onClick={onCancel}
                                className="flex-1 px-4 py-2 border border-gray-300 rounded-lg text-gray-700 hover:bg-gray-50 transition-colors font-medium"
                            >
                                キャンセル
                            </button>
                            <button
                                type="submit"
                                className="flex-1 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 transition-colors font-medium"
                            >
                                追加
                            </button>
                        </div>
                    </form>
                </div>
            </div>
        </>
    );
}
