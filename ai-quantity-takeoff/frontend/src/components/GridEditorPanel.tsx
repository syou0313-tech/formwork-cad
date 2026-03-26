/**
 * 通り芯編集パネル
 * 
 * 図面上の通り芯（グリッドライン）を登録・管理するパネル
 * クリック入力と座標直接入力の両方に対応
 */

'use client';

import React, { useState, useEffect, useCallback } from 'react';

interface GridLine {
    id?: number;
    grid_name: string;
    direction: 'horizontal' | 'vertical';
    position_mm: number;
    pixel_position?: number;
    detected_by_ai: boolean;
    ai_confidence?: number;
    verified_by_user: boolean;
}

interface GridEditorPanelProps {
    drawingId: string;
    onClose?: () => void;
    onGridsChange?: (grids: GridLine[]) => void;
    /** クリックモード有効時のコールバック */
    onClickModeChange?: (enabled: boolean) => void;
    /** キャンバスからのクリック位置を受け取る */
    clickedPosition?: { x: number; y: number } | null;
}

type EditMode = 'view' | 'add-click' | 'add-manual';

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

export default function GridEditorPanel({
    drawingId,
    onClose,
    onGridsChange,
    onClickModeChange,
    clickedPosition
}: GridEditorPanelProps) {
    const [grids, setGrids] = useState<GridLine[]>([]);
    const [loading, setLoading] = useState(true);
    const [editMode, setEditMode] = useState<EditMode>('view');
    const [newGrid, setNewGrid] = useState<Partial<GridLine>>({
        grid_name: '',
        direction: 'vertical',
        position_mm: 0
    });
    const [error, setError] = useState<string | null>(null);

    // 通り芯を取得
    const fetchGrids = useCallback(async () => {
        try {
            setLoading(true);
            const res = await fetch(`${API_BASE}/api/drawings/${drawingId}/grids`);
            if (res.ok) {
                const data = await res.json();
                setGrids(data);
                onGridsChange?.(data);
            }
        } catch (err) {
            console.error('Failed to fetch grids:', err);
        } finally {
            setLoading(false);
        }
    }, [drawingId, onGridsChange]);

    useEffect(() => {
        if (drawingId) {
            fetchGrids();
        }
    }, [drawingId, fetchGrids]);

    // クリックモード変更時にコールバック
    useEffect(() => {
        onClickModeChange?.(editMode === 'add-click');
    }, [editMode, onClickModeChange]);

    // キャンバスからのクリック位置を処理
    useEffect(() => {
        if (clickedPosition && editMode === 'add-click') {
            // ピクセル位置を保存
            setNewGrid(prev => ({
                ...prev,
                pixel_position: prev.direction === 'vertical'
                    ? clickedPosition.x
                    : clickedPosition.y
            }));
        }
    }, [clickedPosition, editMode]);

    // 通り芯を追加
    const handleAddGrid = async () => {
        if (!newGrid.grid_name) {
            setError('通り芯名を入力してください');
            return;
        }

        try {
            const res = await fetch(`${API_BASE}/api/drawings/${drawingId}/grids`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    grid_name: newGrid.grid_name,
                    direction: newGrid.direction,
                    position_mm: newGrid.position_mm || 0,
                    pixel_position: newGrid.pixel_position,
                    detected_by_ai: false
                })
            });

            if (res.ok) {
                await fetchGrids();
                setNewGrid({
                    grid_name: '',
                    direction: 'vertical',
                    position_mm: 0
                });
                setEditMode('view');
                setError(null);
            } else {
                const errData = await res.json();
                setError(errData.detail || '追加に失敗しました');
            }
        } catch (err) {
            setError('通信エラーが発生しました');
        }
    };

    // 通り芯を削除
    const handleDeleteGrid = async (gridId: number) => {
        if (!confirm('この通り芯を削除しますか？')) return;

        try {
            const res = await fetch(`${API_BASE}/api/drawings/${drawingId}/grids/${gridId}`, {
                method: 'DELETE'
            });

            if (res.ok) {
                await fetchGrids();
            }
        } catch (err) {
            console.error('Failed to delete grid:', err);
        }
    };

    // 通り芯を検証済みにマーク
    const handleVerifyGrid = async (gridId: number) => {
        try {
            const res = await fetch(`${API_BASE}/api/drawings/${drawingId}/grids/${gridId}/verify`, {
                method: 'PUT'
            });

            if (res.ok) {
                await fetchGrids();
            }
        } catch (err) {
            console.error('Failed to verify grid:', err);
        }
    };

    // X方向とY方向に分類
    const verticalGrids = grids.filter(g => g.direction === 'vertical');
    const horizontalGrids = grids.filter(g => g.direction === 'horizontal');

    return (
        <div className="bg-gray-800 rounded-lg shadow-lg p-4 w-80 max-h-[80vh] overflow-hidden flex flex-col">
            {/* ヘッダー */}
            <div className="flex items-center justify-between mb-3">
                <h3 className="text-white font-semibold flex items-center gap-2">
                    <span>📐</span>
                    通り芯マスタ
                </h3>
                {onClose && (
                    <button
                        onClick={onClose}
                        className="text-gray-400 hover:text-red-400 text-lg"
                    >
                        ×
                    </button>
                )}
            </div>

            {/* エラー表示 */}
            {error && (
                <div className="bg-red-900/30 border border-red-500 text-red-300 rounded p-2 mb-3 text-sm">
                    {error}
                </div>
            )}

            {/* 追加ボタン群 */}
            {editMode === 'view' && (
                <div className="flex gap-2 mb-3">
                    <button
                        onClick={() => setEditMode('add-click')}
                        className="flex-1 py-2 bg-blue-600 text-white rounded text-sm hover:bg-blue-500"
                    >
                        📍 クリックで追加
                    </button>
                    <button
                        onClick={() => setEditMode('add-manual')}
                        className="flex-1 py-2 bg-gray-600 text-white rounded text-sm hover:bg-gray-500"
                    >
                        ✏️ 手動入力
                    </button>
                </div>
            )}

            {/* クリック追加モード */}
            {editMode === 'add-click' && (
                <div className="bg-blue-900/30 border border-blue-500 rounded p-3 mb-3">
                    <p className="text-blue-300 text-sm mb-2">
                        📍 図面上の通り芯をクリックしてください
                    </p>
                    <div className="space-y-2">
                        <div className="flex gap-2">
                            <input
                                type="text"
                                value={newGrid.grid_name || ''}
                                onChange={(e) => setNewGrid(prev => ({ ...prev, grid_name: e.target.value }))}
                                placeholder="通り芯名（X1, Y1等）"
                                className="flex-1 bg-gray-700 text-white rounded px-2 py-1 text-sm"
                            />
                            <select
                                value={newGrid.direction}
                                onChange={(e) => setNewGrid(prev => ({
                                    ...prev,
                                    direction: e.target.value as 'horizontal' | 'vertical'
                                }))}
                                className="bg-gray-700 text-white rounded px-2 py-1 text-sm"
                                title="方向選択"
                            >
                                <option value="vertical">縦(X)</option>
                                <option value="horizontal">横(Y)</option>
                            </select>
                        </div>
                        <div className="flex gap-2">
                            <input
                                type="number"
                                value={newGrid.position_mm || 0}
                                onChange={(e) => setNewGrid(prev => ({
                                    ...prev,
                                    position_mm: parseFloat(e.target.value) || 0
                                }))}
                                placeholder="位置(mm)"
                                className="flex-1 bg-gray-700 text-white rounded px-2 py-1 text-sm"
                            />
                            <span className="text-gray-400 text-sm self-center">mm</span>
                        </div>
                        {newGrid.pixel_position && (
                            <p className="text-gray-400 text-xs">
                                ピクセル位置: {newGrid.pixel_position.toFixed(0)}px
                            </p>
                        )}
                    </div>
                    <div className="flex gap-2 mt-3">
                        <button
                            onClick={() => setEditMode('view')}
                            className="flex-1 py-1 bg-gray-600 text-white rounded text-sm"
                        >
                            キャンセル
                        </button>
                        <button
                            onClick={handleAddGrid}
                            className="flex-1 py-1 bg-green-600 text-white rounded text-sm"
                        >
                            追加
                        </button>
                    </div>
                </div>
            )}

            {/* 手動入力モード */}
            {editMode === 'add-manual' && (
                <div className="bg-gray-700 rounded p-3 mb-3">
                    <div className="space-y-2">
                        <div className="flex gap-2">
                            <input
                                type="text"
                                value={newGrid.grid_name || ''}
                                onChange={(e) => setNewGrid(prev => ({ ...prev, grid_name: e.target.value }))}
                                placeholder="通り芯名"
                                className="flex-1 bg-gray-600 text-white rounded px-2 py-1 text-sm"
                            />
                            <select
                                value={newGrid.direction}
                                onChange={(e) => setNewGrid(prev => ({
                                    ...prev,
                                    direction: e.target.value as 'horizontal' | 'vertical'
                                }))}
                                className="bg-gray-600 text-white rounded px-2 py-1 text-sm"
                                title="方向選択"
                            >
                                <option value="vertical">縦(X)</option>
                                <option value="horizontal">横(Y)</option>
                            </select>
                        </div>
                        <div className="flex gap-2">
                            <input
                                type="number"
                                value={newGrid.position_mm || 0}
                                onChange={(e) => setNewGrid(prev => ({
                                    ...prev,
                                    position_mm: parseFloat(e.target.value) || 0
                                }))}
                                placeholder="基準点からの距離"
                                className="flex-1 bg-gray-600 text-white rounded px-2 py-1 text-sm"
                            />
                            <span className="text-gray-400 text-sm self-center">mm</span>
                        </div>
                    </div>
                    <div className="flex gap-2 mt-3">
                        <button
                            onClick={() => setEditMode('view')}
                            className="flex-1 py-1 bg-gray-500 text-white rounded text-sm"
                        >
                            キャンセル
                        </button>
                        <button
                            onClick={handleAddGrid}
                            className="flex-1 py-1 bg-green-600 text-white rounded text-sm"
                        >
                            追加
                        </button>
                    </div>
                </div>
            )}

            {/* 通り芯一覧 */}
            <div className="flex-1 overflow-y-auto space-y-4">
                {loading ? (
                    <div className="text-center text-gray-400 py-4">読み込み中...</div>
                ) : (
                    <>
                        {/* X方向（縦線） */}
                        <div>
                            <p className="text-gray-400 text-xs mb-2">
                                X方向（縦線）: {verticalGrids.length}本
                            </p>
                            <div className="space-y-1">
                                {verticalGrids.map((grid) => (
                                    <div
                                        key={grid.id}
                                        className="flex items-center gap-2 bg-gray-700 rounded px-2 py-1"
                                    >
                                        <span className={`text-sm font-mono ${grid.verified_by_user ? 'text-green-400' : 'text-yellow-400'
                                            }`}>
                                            {grid.grid_name}
                                        </span>
                                        <span className="text-gray-400 text-xs flex-1">
                                            {grid.position_mm}mm
                                        </span>
                                        {grid.detected_by_ai && !grid.verified_by_user && (
                                            <button
                                                onClick={() => grid.id && handleVerifyGrid(grid.id)}
                                                className="text-yellow-400 hover:text-green-400 text-xs"
                                                title="検証済みにする"
                                            >
                                                ✓
                                            </button>
                                        )}
                                        <button
                                            onClick={() => grid.id && handleDeleteGrid(grid.id)}
                                            className="text-gray-500 hover:text-red-400 text-xs"
                                            title="削除"
                                        >
                                            ×
                                        </button>
                                    </div>
                                ))}
                                {verticalGrids.length === 0 && (
                                    <p className="text-gray-500 text-xs">未登録</p>
                                )}
                            </div>
                        </div>

                        {/* Y方向（横線） */}
                        <div>
                            <p className="text-gray-400 text-xs mb-2">
                                Y方向（横線）: {horizontalGrids.length}本
                            </p>
                            <div className="space-y-1">
                                {horizontalGrids.map((grid) => (
                                    <div
                                        key={grid.id}
                                        className="flex items-center gap-2 bg-gray-700 rounded px-2 py-1"
                                    >
                                        <span className={`text-sm font-mono ${grid.verified_by_user ? 'text-green-400' : 'text-yellow-400'
                                            }`}>
                                            {grid.grid_name}
                                        </span>
                                        <span className="text-gray-400 text-xs flex-1">
                                            {grid.position_mm}mm
                                        </span>
                                        {grid.detected_by_ai && !grid.verified_by_user && (
                                            <button
                                                onClick={() => grid.id && handleVerifyGrid(grid.id)}
                                                className="text-yellow-400 hover:text-green-400 text-xs"
                                                title="検証済みにする"
                                            >
                                                ✓
                                            </button>
                                        )}
                                        <button
                                            onClick={() => grid.id && handleDeleteGrid(grid.id)}
                                            className="text-gray-500 hover:text-red-400 text-xs"
                                            title="削除"
                                        >
                                            ×
                                        </button>
                                    </div>
                                ))}
                                {horizontalGrids.length === 0 && (
                                    <p className="text-gray-500 text-xs">未登録</p>
                                )}
                            </div>
                        </div>
                    </>
                )}
            </div>

            {/* フッター */}
            <div className="mt-3 pt-3 border-t border-gray-700">
                <div className="text-gray-400 text-xs">
                    <span className="text-green-400">●</span> 検証済み
                    <span className="text-yellow-400 ml-2">●</span> AI検出（未検証）
                </div>
            </div>
        </div>
    );
}
