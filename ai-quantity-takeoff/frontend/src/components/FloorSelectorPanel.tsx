/**
 * フロアセレクターパネル
 * 3D表示で階ごとの表示/非表示を制御
 */

'use client';

import React, { useState, useEffect } from 'react';
import { Building2, Eye, EyeOff, Layers } from 'lucide-react';

export interface FloorInfo {
    floor_name: string;
    floor_level_mm: number;
    floor_height_mm: number;
    visible: boolean;
}

export interface FloorSelectorPanelProps {
    projectId: string;
    selectedFloors: Set<string>;
    onFloorsChange: (floors: Set<string>) => void;
    className?: string;
}

export default function FloorSelectorPanel({
    projectId,
    selectedFloors,
    onFloorsChange,
    className = ''
}: FloorSelectorPanelProps) {
    const [floors, setFloors] = useState<FloorInfo[]>([]);
    const [loading, setLoading] = useState(true);
    const [showAll, setShowAll] = useState(true);

    // FloorMasterデータを取得
    useEffect(() => {
        const fetchFloors = async () => {
            try {
                const apiBase = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';
                const res = await fetch(`${apiBase}/api/projects/${projectId}/floors`);

                if (res.ok) {
                    const data = await res.json();
                    const floorInfos: FloorInfo[] = data.map((f: any) => ({
                        floor_name: f.floor_name,
                        floor_level_mm: f.floor_level_mm,
                        floor_height_mm: f.floor_height_mm,
                        visible: true
                    }));
                    setFloors(floorInfos);

                    // 初期状態は全階表示
                    const allFloorNames = new Set(floorInfos.map(f => f.floor_name));
                    onFloorsChange(allFloorNames);
                }
            } catch (err) {
                console.error('FloorMaster取得エラー:', err);
            } finally {
                setLoading(false);
            }
        };

        if (projectId) {
            fetchFloors();
        }
    }, [projectId]);

    // 階の表示/非表示を切り替え
    const toggleFloor = (floorName: string) => {
        const newSelected = new Set(selectedFloors);
        if (newSelected.has(floorName)) {
            newSelected.delete(floorName);
        } else {
            newSelected.add(floorName);
        }
        onFloorsChange(newSelected);
        setShowAll(newSelected.size === floors.length);
    };

    // 全階表示/非表示を切り替え
    const toggleAll = () => {
        if (showAll) {
            // 全て非表示
            onFloorsChange(new Set());
            setShowAll(false);
        } else {
            // 全て表示
            const allFloorNames = new Set(floors.map(f => f.floor_name));
            onFloorsChange(allFloorNames);
            setShowAll(true);
        }
    };

    if (loading) {
        return (
            <div className={`bg-slate-800 rounded-lg p-4 ${className}`}>
                <div className="flex items-center gap-2 text-slate-400">
                    <Layers className="w-5 h-5 animate-spin" />
                    <span>読み込み中...</span>
                </div>
            </div>
        );
    }

    if (floors.length === 0) {
        return (
            <div className={`bg-slate-800 rounded-lg p-4 ${className}`}>
                <div className="flex items-center gap-2 text-slate-500">
                    <Building2 className="w-5 h-5" />
                    <span>階データなし</span>
                </div>
            </div>
        );
    }

    return (
        <div className={`bg-slate-800 rounded-lg shadow-lg ${className}`}>
            {/* ヘッダー */}
            <div className="px-4 py-3 border-b border-slate-700">
                <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                        <Building2 className="w-5 h-5 text-blue-400" />
                        <h3 className="font-semibold text-white">階選択</h3>
                    </div>
                    <button
                        onClick={toggleAll}
                        className="flex items-center gap-1 px-3 py-1 text-sm bg-slate-700 hover:bg-slate-600 text-white rounded transition-colors"
                    >
                        {showAll ? (
                            <>
                                <EyeOff className="w-4 h-4" />
                                <span>全て非表示</span>
                            </>
                        ) : (
                            <>
                                <Eye className="w-4 h-4" />
                                <span>全て表示</span>
                            </>
                        )}
                    </button>
                </div>
            </div>

            {/* 階リスト */}
            <div className="p-2 space-y-1 max-h-64 overflow-y-auto">
                {floors.map((floor) => {
                    const isVisible = selectedFloors.has(floor.floor_name);
                    const floorHeightM = (floor.floor_height_mm / 1000).toFixed(2);
                    const floorLevelM = (floor.floor_level_mm / 1000).toFixed(2);

                    return (
                        <button
                            key={floor.floor_name}
                            onClick={() => toggleFloor(floor.floor_name)}
                            className={`w-full px-3 py-2 rounded-lg flex items-center justify-between transition-all ${isVisible
                                    ? 'bg-blue-600 hover:bg-blue-700 text-white'
                                    : 'bg-slate-700 hover:bg-slate-600 text-slate-300'
                                }`}
                        >
                            <div className="flex items-center gap-3">
                                {isVisible ? (
                                    <Eye className="w-4 h-4" />
                                ) : (
                                    <EyeOff className="w-4 h-4" />
                                )}
                                <div className="text-left">
                                    <div className="font-semibold">{floor.floor_name}</div>
                                    <div className="text-xs opacity-75">
                                        FL: {floorLevelM}m / 階高: {floorHeightM}m
                                    </div>
                                </div>
                            </div>
                            <div className={`text-xs px-2 py-1 rounded ${isVisible ? 'bg-blue-700' : 'bg-slate-600'
                                }`}>
                                {isVisible ? '表示中' : '非表示'}
                            </div>
                        </button>
                    );
                })}
            </div>

            {/* フッター */}
            <div className="px-4 py-2 border-t border-slate-700 text-xs text-slate-400">
                {selectedFloors.size} / {floors.length} 階を表示中
            </div>
        </div>
    );
}
