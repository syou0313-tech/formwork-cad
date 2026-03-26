/**
 * 図面選択コンポーネント
 * 複数の図面ページを切り替える機能を提供
 */

'use client';

import React from 'react';
import { FileText, ChevronDown, Image as ImageIcon } from 'lucide-react';
import { useDrawings, Drawing } from '@/hooks/useDrawings';

interface DrawingSelectorProps {
    projectId: string;
    onDrawingChange?: (drawing: Drawing) => void;
}

export default function DrawingSelector({
    projectId,
    onDrawingChange,
}: DrawingSelectorProps) {
    const { drawings, selectedDrawing, isLoading, selectDrawing } = useDrawings(projectId);
    const [isOpen, setIsOpen] = React.useState(false);

    const handleSelect = (drawing: Drawing) => {
        selectDrawing(drawing.id);
        onDrawingChange?.(drawing);
        setIsOpen(false);
    };

    if (isLoading) {
        return (
            <div className="flex items-center gap-2 px-3 py-2 bg-gray-100 rounded-lg">
                <FileText className="w-4 h-4 text-gray-400" />
                <span className="text-sm text-gray-500">読み込み中...</span>
            </div>
        );
    }

    if (drawings.length === 0) {
        return (
            <div className="flex items-center gap-2 px-3 py-2 bg-gray-100 rounded-lg">
                <FileText className="w-4 h-4 text-gray-400" />
                <span className="text-sm text-gray-500">図面なし</span>
            </div>
        );
    }

    return (
        <div className="relative">
            {/* Selected Drawing Display */}
            <button
                onClick={() => setIsOpen(!isOpen)}
                className="flex items-center gap-2 px-3 py-2 bg-white border border-gray-300 rounded-lg hover:bg-gray-50 transition-colors min-w-[200px]"
            >
                <ImageIcon className="w-4 h-4 text-blue-600" />
                <div className="flex-1 text-left">
                    <div className="text-sm font-medium text-gray-900 truncate">
                        {selectedDrawing?.filename || '図面を選択'}
                    </div>
                    {drawings.length > 1 && (
                        <div className="text-xs text-gray-500">
                            {drawings.findIndex((d) => d.id === selectedDrawing?.id) + 1} / {drawings.length}
                        </div>
                    )}
                </div>
                <ChevronDown className={`w-4 h-4 text-gray-400 transition-transform ${isOpen ? 'rotate-180' : ''}`} />
            </button>

            {/* Dropdown Menu */}
            {isOpen && (
                <>
                    {/* Backdrop */}
                    <div
                        className="fixed inset-0 z-10"
                        onClick={() => setIsOpen(false)}
                    />

                    {/* Menu */}
                    <div className="absolute top-full left-0 mt-2 w-full bg-white border border-gray-200 rounded-lg shadow-lg z-20 max-h-[400px] overflow-y-auto">
                        <div className="p-2">
                            <div className="text-xs font-medium text-gray-500 px-2 py-1 mb-1">
                                図面一覧 ({drawings.length}件)
                            </div>
                            {drawings.map((drawing, index) => (
                                <button
                                    key={drawing.id}
                                    onClick={() => handleSelect(drawing)}
                                    className={`w-full flex items-center gap-3 px-3 py-2 rounded-lg text-left transition-colors ${selectedDrawing?.id === drawing.id
                                            ? 'bg-blue-50 text-blue-700'
                                            : 'hover:bg-gray-50 text-gray-700'
                                        }`}
                                >
                                    <div className="flex-shrink-0 w-6 h-6 flex items-center justify-center bg-gray-100 rounded text-xs font-medium text-gray-600">
                                        {index + 1}
                                    </div>
                                    <div className="flex-1 min-w-0">
                                        <div className="text-sm font-medium truncate">
                                            {drawing.filename}
                                        </div>
                                        {drawing.created_at && (
                                            <div className="text-xs text-gray-500">
                                                {new Date(drawing.created_at).toLocaleDateString('ja-JP')}
                                            </div>
                                        )}
                                    </div>
                                    {selectedDrawing?.id === drawing.id && (
                                        <div className="flex-shrink-0 w-2 h-2 bg-blue-600 rounded-full" />
                                    )}
                                </button>
                            ))}
                        </div>
                    </div>
                </>
            )}
        </div>
    );
}
