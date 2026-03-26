import React from 'react';
import { MousePointer, Layers, ZoomIn, Save, Undo, Redo } from 'lucide-react';

export interface StatusBarProps {
    tool: string;
    activeLayerName: string;
    activeLayerColor: string;
    zoom: number;
    cursorX?: number;
    cursorY?: number;
    selectedObjectArea?: number;
    isSaved: boolean;
    lastSaved?: Date;
    onUndo?: () => void;
    onRedo?: () => void;
    canUndo?: boolean;
    canRedo?: boolean;
}

export default function StatusBar({
    tool,
    activeLayerName,
    activeLayerColor,
    zoom,
    cursorX,
    cursorY,
    selectedObjectArea,
    isSaved,
    lastSaved,
    onUndo,
    onRedo,
    canUndo,
    canRedo
}: StatusBarProps) {
    const toolNames: Record<string, string> = {
        select: '選択',
        pan: 'パン',
        rectangle: '矩形',
        polygon: 'ポリゴン',
        measure: '計測'
    };

    return (
        <div className="fixed bottom-0 left-0 right-0 h-7 bg-gray-800 text-white flex items-center px-4 text-xs z-20 border-t border-gray-700">
            <div className="flex items-center gap-6">
                {/* 現在のツール */}
                <div className="flex items-center gap-1.5">
                    <MousePointer className="w-3 h-3 text-gray-400" />
                    <span className="font-medium">{toolNames[tool] || tool}</span>
                </div>

                {/* 現在のレイヤー */}
                <div className="flex items-center gap-1.5">
                    <Layers className="w-3 h-3 text-gray-400" />
                    <div
                        className="w-3 h-3 rounded border border-gray-500"
                        style={{ backgroundColor: activeLayerColor }}
                    />
                    <span>{activeLayerName}</span>
                </div>

                {/* ズーム率 */}
                <div className="flex items-center gap-1.5">
                    <ZoomIn className="w-3 h-3 text-gray-400" />
                    <span>{(zoom * 100).toFixed(0)}%</span>
                </div>

                {/* カーソル座標 */}
                {cursorX !== undefined && cursorY !== undefined && (
                    <div className="flex items-center gap-1.5">
                        <span className="text-gray-400">📍</span>
                        <span>X: {cursorX.toFixed(0)}, Y: {cursorY.toFixed(0)}</span>
                    </div>
                )}

                {/* 選択オブジェクト情報 */}
                {selectedObjectArea !== undefined && selectedObjectArea > 0 && (
                    <div className="flex items-center gap-1.5">
                        <span className="text-gray-400">📐</span>
                        <span>{selectedObjectArea.toFixed(2)} m²</span>
                    </div>
                )}
            </div>

            <div className="ml-auto flex items-center gap-4">
                {/* Undo/Redo */}
                <div className="flex items-center gap-1 mr-4 border-r border-gray-600 pr-4">
                    <button
                        onClick={onUndo}
                        disabled={!canUndo}
                        className={`p-1 rounded hover:bg-gray-700 ${!canUndo ? 'opacity-30 cursor-not-allowed' : ''}`}
                        title="元に戻す (Ctrl+Z)"
                    >
                        <Undo className="w-3.5 h-3.5" />
                    </button>
                    <button
                        onClick={onRedo}
                        disabled={!canRedo}
                        className={`p-1 rounded hover:bg-gray-700 ${!canRedo ? 'opacity-30 cursor-not-allowed' : ''}`}
                        title="やり直し (Ctrl+Y)"
                    >
                        <Redo className="w-3.5 h-3.5" />
                    </button>
                </div>

                {/* 保存状態 */}
                <div className={`flex items-center gap-1.5 ${isSaved ? 'text-green-400' : 'text-yellow-400'
                    }`}>
                    <Save className="w-3 h-3" />
                    <span>{isSaved ? '保存済み' : '未保存'}</span>
                </div>

                {/* 最終保存時刻 */}
                {lastSaved && (
                    <span className="text-gray-400">
                        {lastSaved.toLocaleTimeString('ja-JP', {
                            hour: '2-digit',
                            minute: '2-digit'
                        })}
                    </span>
                )}
            </div>
        </div>
    );
}
