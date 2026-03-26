import { useEffect, useState } from 'react';
import { Trash2, X, Palette, Type, Layers } from 'lucide-react';
import { FabricObject } from 'fabric'; // Correct import for v6 types if available, otherwise use any or specific types

// If FabricObject is not exported directly as a type, we might need to rely on 'Object'
// But to avoid conflicts and errors, let's use a simpler approach for now:
// import { Object as FabricObject } from 'fabric';

interface InspectorPanelProps {
    selectedObject: any; // Relaxed type to avoid 'fabric' module resolution issues in this isolated file
    onUpdate: (updates: any) => void;
    onDelete: () => void;
    area?: number; // Area in m² (optional)
}

export default function InspectorPanel({ selectedObject, onUpdate, onDelete, area }: InspectorPanelProps) {
    const [fill, setFill] = useState<string>('#cccccc');
    const [stroke, setStroke] = useState<string>('#000000');
    const [strokeWidth, setStrokeWidth] = useState<number>(1);
    const [opacity, setOpacity] = useState<number>(1);
    const [label, setLabel] = useState<string>('');

    // Update local state when selected object changes
    useEffect(() => {
        if (!selectedObject) return;

        // Extract properties safely
        const obj = selectedObject;
        setFill(obj.fill as string || '#cccccc');
        setStroke(obj.stroke as string || '#000000');
        setStrokeWidth(obj.strokeWidth || 1);
        setOpacity(obj.opacity || 1);
        setLabel(obj.label || ''); // Custom property

    }, [selectedObject]);

    if (!selectedObject) {
        return null; // Or return a placeholder: <div className="absolute ...">No Selection</div>
    }

    const handleUpdate = (key: string, value: any) => {
        // Update local state
        if (key === 'fill') setFill(value);
        if (key === 'stroke') setStroke(value);
        if (key === 'strokeWidth') setStrokeWidth(value);
        if (key === 'opacity') setOpacity(value);
        if (key === 'label') setLabel(value);

        // Notify parent
        onUpdate({ [key]: value });
    };

    const objectType = selectedObject.type;
    const isDimension = (selectedObject as any).isDimension;

    return (
        <div className="absolute top-4 right-4 z-20 w-64 bg-white rounded-lg shadow-xl border border-gray-200 overflow-hidden">
            <div className="bg-gray-50 px-4 py-3 border-b border-gray-200 flex justify-between items-center">
                <div className="flex items-center gap-2">
                    <SettingsIcon type={objectType} isDimension={isDimension} />
                    <span className="font-medium text-sm text-gray-700 capitalize">
                        {isDimension ? 'Dimension' : objectType}
                    </span>
                </div>
                <button
                    onClick={() => onUpdate({})} // Close? No handler passed for close.
                    className="text-gray-400 hover:text-gray-600"
                    title="パネルを閉じる"
                    aria-label="インスペクタパネルを閉じる"
                >
                    <X className="w-4 h-4" />
                </button>
            </div>

            <div className="p-4 space-y-4">
                {/* ID/Label Section */}
                <div className="space-y-1">
                    <label className="text-xs font-medium text-gray-500">ラベル / ID</label>
                    <input
                        type="text"
                        value={label}
                        onChange={(e) => handleUpdate('label', e.target.value)}
                        className="w-full px-2 py-1 text-sm border border-gray-300 rounded focus:border-blue-500 outline-none"
                        placeholder="ラベルを入力"
                    />
                </div>

                {/* Appearance Section */}
                {!isDimension && (
                    <>
                        <div className="space-y-1">
                            <label className="text-xs font-medium text-gray-500">塗りつぶし色</label>
                            <div className="flex gap-2 items-center">
                                <input
                                    type="color"
                                    value={fill}
                                    onChange={(e) => handleUpdate('fill', e.target.value)}
                                    className="h-8 w-16 cursor-pointer"
                                />
                                <span className="text-xs text-gray-600 font-mono">{fill}</span>
                            </div>
                        </div>

                        <div className="space-y-1">
                            <label className="text-xs font-medium text-gray-500">境界線</label>
                            <div className="flex gap-2 items-center">
                                <input
                                    type="color"
                                    value={stroke}
                                    onChange={(e) => handleUpdate('stroke', e.target.value)}
                                    className="h-8 w-8 cursor-pointer"
                                />
                                <input
                                    type="number"
                                    min="0"
                                    max="20"
                                    value={strokeWidth}
                                    onChange={(e) => handleUpdate('strokeWidth', parseFloat(e.target.value))}
                                    className="w-16 px-2 py-1 text-sm border border-gray-300 rounded"
                                />
                                <span className="text-xs text-gray-500">px</span>
                            </div>
                        </div>

                        <div className="space-y-1">
                            <label className="text-xs font-medium text-gray-500">不透明度: {Math.round(opacity * 100)}%</label>
                            <input
                                type="range"
                                min="0"
                                max="1"
                                step="0.1"
                                value={opacity}
                                onChange={(e) => handleUpdate('opacity', parseFloat(e.target.value))}
                                className="w-full"
                            />
                        </div>
                    </>
                )}

                {/* Area Display Section */}
                {(objectType === 'rect' || objectType === 'polygon') && area !== undefined && area > 0 && (
                    <div className="space-y-1 p-3 bg-green-50 rounded border border-green-200">
                        <label className="text-xs font-medium text-green-700">面積</label>
                        <div className="text-lg font-bold text-green-800">
                            {area.toFixed(2)} m²
                        </div>
                        <div className="text-xs text-green-600">
                            {objectType === 'rect' ? '矩形' : 'ポリゴン'}の面積
                        </div>
                    </div>
                )}

                {isDimension && (
                    <div className="p-2 bg-blue-50 rounded text-xs text-blue-800">
                        端点を選択して計測値を調整してください。
                    </div>
                )}

                <div className="pt-2 border-t border-gray-100">
                    <button
                        onClick={onDelete}
                        className="w-full flex items-center justify-center gap-2 px-3 py-2 bg-red-50 text-red-600 rounded hover:bg-red-100 transition-colors text-sm font-medium"
                    >
                        <Trash2 className="w-4 h-4" />
                        オブジェクト削除
                    </button>
                </div>
            </div>
        </div>
    );
}

function SettingsIcon({ type, isDimension }: { type: string, isDimension?: boolean }) {
    if (isDimension) return <UsersIcon className="w-4 h-4 text-blue-500" />;
    if (type === 'rect' || type === 'polygon') return <Layers className="w-4 h-4 text-orange-500" />;
    if (type === 'i-text' || type === 'text') return <Type className="w-4 h-4 text-gray-500" />;
    return <Palette className="w-4 h-4 text-gray-500" />;
}

// Temporary icon for Dimension (Ruler was better but using generic for now to avoid import issues if not available)
import { Ruler as UsersIcon } from 'lucide-react';
