/**
 * AI積算デモページ - 2D/3D表示とAI対話を統合
 * 
 * 機能:
 * - 2D平面図（各階表示）
 * - 3D建物表示（全階一括）
 * - AI対話パネル
 * - 積算結果サマリー
 */

import React, { useState, useEffect } from 'react';
import { FloorPlanViewer } from './FloorPlanViewer';
import { AIAssistantPanel } from './AIAssistantPanel';

interface Member {
    symbol: string;
    member_type: string;
    count: number;
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
    thickness_mm?: number;
    floors: string[];
    formwork_area_sqm: number;
    unit_cost: number;
    total_cost: number;
}

interface AIEstimationDemoProps {
    projectId?: string;
}

type ViewMode = '2d';

export const AIEstimationDemo: React.FC<AIEstimationDemoProps> = ({
    projectId = '00000000-0000-0000-0000-000000000001',
}) => {
    const [members, setMembers] = useState<Member[]>([]);
    const [isLoading, setIsLoading] = useState(true);
    const [error, setError] = useState<string | null>(null);
    const [selectedFloor, setSelectedFloor] = useState('2F');
    const [viewMode, setViewMode] = useState<ViewMode>('2d');
    const [summary, setSummary] = useState<Record<string, number>>({});
    const [totalCost, setTotalCost] = useState(0);

    // データ取得
    useEffect(() => {
        const fetchData = async () => {
            try {
                setIsLoading(true);
                const response = await fetch(
                    `/api/ai-detection/pipeline/${projectId}`,
                    { method: 'POST' }
                );

                if (!response.ok) {
                    throw new Error('API呼び出しに失敗しました');
                }

                const data = await response.json();
                setMembers(data.formwork_estimation?.members || []);
                setSummary(data.formwork_estimation?.summary || {});
                setTotalCost(data.formwork_estimation?.total_cost || 0);
            } catch (err) {
                setError(err instanceof Error ? err.message : '不明なエラー');
                // モックデータを使用
                setMembers([
                    { symbol: 'C1', member_type: 'column', count: 6, width_mm: 500, depth_mm: 500, floors: ['1F', '2F', '3F'], formwork_area_sqm: 33.6, unit_cost: 3033, total_cost: 101920 },
                    { symbol: 'C2', member_type: 'column', count: 6, width_mm: 500, depth_mm: 500, floors: ['1F', '2F', '3F'], formwork_area_sqm: 33.6, unit_cost: 3033, total_cost: 101920 },
                    { symbol: 'G1', member_type: 'girder', count: 6, width_mm: 300, height_mm: 600, floors: ['1F', '2F', '3F'], formwork_area_sqm: 49.5, unit_cost: 3450, total_cost: 170775 },
                    { symbol: 'W1', member_type: 'wall', count: 3, thickness_mm: 180, floors: ['1F', '2F', '3F'], formwork_area_sqm: 201.6, unit_cost: 2583, total_cost: 520800 },
                    { symbol: 'S1', member_type: 'slab', count: 3, thickness_mm: 150, floors: ['1F', '2F', '3F'], formwork_area_sqm: 432.0, unit_cost: 2233, total_cost: 964800 },
                ]);
                setSummary({ column: 99.12, girder: 141.9, wall: 302.4, slab: 432.0 });
                setTotalCost(2536219);
            } finally {
                setIsLoading(false);
            }
        };

        fetchData();
    }, [projectId]);

    if (isLoading) {
        return (
            <div style={{
                display: 'flex',
                justifyContent: 'center',
                alignItems: 'center',
                height: '100vh',
                backgroundColor: '#0f0f23',
                color: '#fff'
            }}>
                <div style={{ textAlign: 'center' }}>
                    <div style={{ fontSize: '24px', marginBottom: '8px' }}>🔄</div>
                    <div>AI積算パイプライン実行中...</div>
                </div>
            </div>
        );
    }

    return (
        <div style={{
            display: 'flex',
            flexDirection: 'column',
            height: '100vh',
            backgroundColor: '#0f0f23',
            color: '#fff',
        }}>
            {/* ヘッダー */}
            <header style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                padding: '12px 24px',
                backgroundColor: '#16213e',
                borderBottom: '1px solid #333',
            }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: '12px' }}>
                    <span style={{ fontSize: '24px' }}>🏗️</span>
                    <h1 style={{ margin: 0, fontSize: '20px' }}>AI型枠積算システム</h1>
                </div>

                {/* ビューモード切替 - 2D固定 */}
                <div style={{ display: 'flex', gap: '8px' }}>
                    <div
                        style={{
                            padding: '8px 16px',
                            backgroundColor: '#4ECDC4',
                            color: '#000',
                            border: 'none',
                            borderRadius: '4px',
                            fontWeight: 'bold',
                        }}
                    >
                        2D平面図
                    </div>
                </div>

                {/* サマリー */}
                <div style={{ display: 'flex', gap: '24px', fontSize: '14px' }}>
                    <div>
                        <span style={{ color: '#888' }}>総面積: </span>
                        <strong>{Object.values(summary).reduce((a, b) => a + b, 0).toFixed(1)}㎡</strong>
                    </div>
                    <div>
                        <span style={{ color: '#888' }}>総コスト: </span>
                        <strong style={{ color: '#4ECDC4' }}>¥{totalCost.toLocaleString()}</strong>
                    </div>
                </div>
            </header>

            {/* メインコンテンツ */}
            <div style={{
                flex: 1,
                display: 'flex',
                overflow: 'hidden',
            }}>
                {/* 左パネル: 2D表示のみ */}
                <div style={{
                    flex: 2,
                    display: 'flex',
                    flexDirection: 'column',
                    gap: '16px',
                    padding: '16px',
                }}>
                    <div style={{ flex: 1 }}>
                        <FloorPlanViewer
                            members={members}
                            selectedFloor={selectedFloor}
                            onFloorChange={setSelectedFloor}
                        />
                    </div>
                </div>

                {/* 右パネル: AI対話 */}
                <div style={{
                    width: '400px',
                    borderLeft: '1px solid #333',
                }}>
                    <AIAssistantPanel
                        members={members}
                        projectId={projectId}
                    />
                </div>
            </div>

            {/* フッター: 部材サマリー */}
            <footer style={{
                display: 'flex',
                justifyContent: 'space-around',
                padding: '12px 24px',
                backgroundColor: '#16213e',
                borderTop: '1px solid #333',
            }}>
                {Object.entries(summary).map(([type, area]) => (
                    <div key={type} style={{ textAlign: 'center' }}>
                        <div style={{ color: '#888', fontSize: '12px' }}>{type}</div>
                        <div style={{ fontWeight: 'bold' }}>{area.toFixed(1)}㎡</div>
                    </div>
                ))}
            </footer>
        </div>
    );
};

export default AIEstimationDemo;
