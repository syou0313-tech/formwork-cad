import React, { useState, useCallback } from 'react';
// import { api } from '../services/api';
import { useProjectStore } from '../store/useProjectStore';

interface GridItem {
    label: string;
    coordinate: number;
}

interface AnalysisModalProps {
    isOpen: boolean;
    onClose: () => void;
    projectId: string; // 本来はstoreから取れるが、明示的に渡す
}

// projectIdは現在使用していないが、将来拡張のためにinterfaceには残すが、分割代入では無視する
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export default function AnalysisModal({ isOpen, onClose }: AnalysisModalProps) {
    const [isDragging, setIsDragging] = useState(false);
    const [isUploading, setIsUploading] = useState(false);
    const [error, setError] = useState<string | null>(null);

    const setAiPreviewMode = useProjectStore((state) => state.setAiPreviewMode);

    // State for Debug View - using 'any' is intentional as AI response structure is dynamic
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    const [analysisResult, setAnalysisResult] = useState<any>(null);
    const [activeTab, setActiveTab] = useState<'summary' | 'grids' | 'legend' | 'raw'>('summary');

    const processFile = async (file: File) => {
        setIsUploading(true);
        try {
            const { analysisApi } = await import('@/services/api');
            const result = await analysisApi.upload(file);
            setAnalysisResult(result); // Switch to Debug View
        } catch (err: unknown) {
            console.error(err);
            const errorMessage = err instanceof Error ? err.message : '解析に失敗しました';
            setError(errorMessage);
        } finally {
            setIsUploading(false);
        }
    };

    const handleDragOver = useCallback((e: React.DragEvent) => {
        e.preventDefault();
        setIsDragging(true);
    }, []);

    const handleDragLeave = useCallback((e: React.DragEvent) => {
        e.preventDefault();
        setIsDragging(false);
    }, []);

    const handleDrop = useCallback((e: React.DragEvent) => {
        e.preventDefault();
        setIsDragging(false);
        const files = e.dataTransfer.files;
        if (files && files[0] && files[0].type === "application/pdf") {
            processFile(files[0]);
        } else {
            setError("PDFファイルのみアップロード可能です");
        }
    }, []);

    const handleFileSelect = useCallback((e: React.ChangeEvent<HTMLInputElement>) => {
        const files = e.target.files;
        if (files && files[0]) {
            processFile(files[0]);
        }
    }, []);

    const handleConfirm = () => {
        if (analysisResult) {
            // Load to Store
            setAiPreviewMode(true, analysisResult.image_url, analysisResult.ai_analysis);
            onClose();
        }
    };

    if (!isOpen) return null;

    // --- Debug View Render ---
    if (analysisResult) {
        const aiData = analysisResult.ai_analysis?.final_output_json || analysisResult.ai_analysis || {};

        return (
            <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-md">
                <div className="w-[900px] h-[80vh] bg-[#1e1e1e] border border-[#333] rounded-lg shadow-2xl flex flex-col">
                    {/* Header */}
                    <div className="p-4 border-b border-[#333] flex justify-between items-center bg-[#252525]">
                        <h2 className="text-xl font-bold text-white flex items-center gap-2">
                            🧠 AI Brain Exposure (Debug View)
                        </h2>
                        <div className="flex gap-2">
                            <button onClick={() => setActiveTab('summary')} className={`px-3 py-1 text-sm rounded ${activeTab === 'summary' ? 'bg-blue-600' : 'bg-[#333]'}`}>Summary</button>
                            <button onClick={() => setActiveTab('grids')} className={`px-3 py-1 text-sm rounded ${activeTab === 'grids' ? 'bg-blue-600' : 'bg-[#333]'}`}>Grids</button>
                            <button onClick={() => setActiveTab('legend')} className={`px-3 py-1 text-sm rounded ${activeTab === 'legend' ? 'bg-blue-600' : 'bg-[#333]'}`}>Legend</button>
                            <button onClick={() => setActiveTab('raw')} className={`px-3 py-1 text-sm rounded ${activeTab === 'raw' ? 'bg-blue-600' : 'bg-[#333]'}`}>Raw JSON</button>
                        </div>
                    </div>

                    {/* Content */}
                    <div className="flex-1 overflow-auto p-4 bg-[#111] text-xs font-mono text-green-400">
                        {activeTab === 'raw' && (
                            <pre>{JSON.stringify(aiData, null, 2)}</pre>
                        )}
                        {activeTab === 'summary' && (
                            <div className="space-y-4">
                                <div className="p-4 border border-green-800 bg-green-900/10 rounded">
                                    <h3 className="text-lg font-bold mb-2">Analysis Summary</h3>
                                    <p>Members Detected: {aiData.members?.length || 0}</p>
                                    <p>Grids Detected: X={aiData.grids?.X?.length || 0}, Y={aiData.grids?.Y?.length || 0}</p>
                                    <p>Legend Items: {Object.keys(aiData.legend || {}).length}</p>
                                </div>
                                <div className="grid grid-cols-2 gap-4">
                                    <div className="p-3 border border-[#444] rounded">
                                        <h4 className="font-bold text-white mb-2">Classified Members</h4>
                                        <ul className="space-y-1 text-gray-400">
                                            <li>Columns: {aiData.columns?.length || 0}</li>
                                            <li>Girders: {aiData.girders?.length || 0}</li>
                                            <li>Beams: {aiData.beams?.length || 0}</li>
                                            <li>Walls: {aiData.walls?.length || 0}</li>
                                            <li>Slabs: {aiData.slabs?.length || 0}</li>
                                            <li>Parapets: {aiData.parapets?.length || 0}</li>
                                            <li>Others: {aiData.others?.length || 0}</li>
                                        </ul>
                                    </div>
                                </div>
                            </div>
                        )}
                        {activeTab === 'grids' && (
                            <div className="grid grid-cols-2 gap-4">
                                <div>
                                    <h3 className="font-bold text-white mb-2 underline">X Axis (Vertical)</h3>
                                    {aiData.grids?.X?.map((g: GridItem, i: number) => (
                                        <div key={i} className="mb-1">{g.label} : x={Math.round(g.coordinate)}</div>
                                    ))}
                                </div>
                                <div>
                                    <h3 className="font-bold text-white mb-2 underline">Y Axis (Horizontal)</h3>
                                    {aiData.grids?.Y?.map((g: GridItem, i: number) => (
                                        <div key={i} className="mb-1">{g.label} : y={Math.round(g.coordinate)}</div>
                                    ))}
                                </div>
                            </div>
                        )}
                        {activeTab === 'legend' && (
                            <div>
                                <h3 className="font-bold text-white mb-4">Legend Data</h3>
                                <div className="grid grid-cols-2 gap-4">
                                    {Object.entries(aiData.legend || {}).map(([key, val]) => (
                                        <div key={key} className="p-2 border border-[#333] rounded">
                                            <div className="font-bold text-blue-400">{key}</div>
                                            <div className="text-white">{typeof val === 'object' ? JSON.stringify(val) : String(val)}</div>
                                        </div>
                                    ))}
                                </div>
                            </div>
                        )}
                    </div>

                    {/* Footer */}
                    <div className="p-4 border-t border-[#333] bg-[#252525] flex justify-end gap-3">
                        <button onClick={onClose} className="px-4 py-2 text-gray-400 hover:text-white">Discard</button>
                        <button onClick={handleConfirm} className="px-6 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded font-medium">
                            Confirm & Load to Canvas
                        </button>
                    </div>
                </div>
            </div>
        );
    }

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
            <div className="w-[500px] bg-[#1e1e1e] border border-[#333] rounded-lg shadow-2xl p-6">
                <h2 className="text-xl font-bold text-white mb-4 flex items-center gap-2">
                    <span>🤖</span> AI図面解析
                </h2>

                <p className="text-gray-400 text-sm mb-6">
                    PDF図面をアップロードすると、AIが自動的に柱・梁・壁を検出します。<br />
                    解析結果はキャンバス上で確認・修正できます。
                </p>

                {isUploading ? (
                    <div className="h-64 flex flex-col items-center justify-center border-2 border-dashed border-[#444] rounded-lg bg-[#252525]">
                        <div className="animate-spin rounded-full h-12 w-12 border-b-2 border-blue-500 mb-4"></div>
                        <p className="text-blue-400 font-medium">AIが図面を解析中...</p>
                        <p className="text-gray-500 text-xs mt-2">Gemini 1.5 Proが部材を探しています</p>
                    </div>
                ) : (
                    <div
                        onDragOver={handleDragOver}
                        onDragLeave={handleDragLeave}
                        onDrop={handleDrop}
                        className={`
              h-64 flex flex-col items-center justify-center 
              border-2 border-dashed rounded-lg transition-colors cursor-pointer
              ${isDragging ? 'border-blue-500 bg-blue-500/10' : 'border-[#444] bg-[#252525] hover:border-[#666]'}
            `}
                    >
                        <input
                            type="file"
                            accept="application/pdf"
                            className="hidden"
                            id="pdf-upload"
                            onChange={handleFileSelect}
                        />
                        <label htmlFor="pdf-upload" className="flex flex-col items-center cursor-pointer w-full h-full justify-center">
                            <span className="text-4xl mb-4">📄</span>
                            <p className="text-gray-300 font-medium">PDFをドラッグ＆ドロップ</p>
                            <p className="text-gray-500 text-sm mt-1">またはクリックしてファイル選択</p>
                        </label>
                    </div>
                )}

                {error && (
                    <div className="mt-4 p-3 bg-red-500/10 border border-red-500/50 rounded text-red-400 text-sm">
                        {error}
                    </div>
                )}

                <div className="mt-6 flex justify-end">
                    <button
                        onClick={onClose}
                        disabled={isUploading}
                        className="px-4 py-2 text-sm text-gray-400 hover:text-white transition-colors disabled:opacity-50"
                    >
                        キャンセル
                    </button>
                </div>
            </div>
        </div>
    );
}
