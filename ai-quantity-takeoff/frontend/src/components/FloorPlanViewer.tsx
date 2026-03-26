/**
 * 2D平面図ビューア - 各階の構造部材を表示
 * 
 * 機能:
 * - 階切り替え（1F/2F/3F）
 * - 柱・梁・壁・スラブを色分け描画
 * - クリックで部材情報を表示
 * - AI検出結果を可視化
 */

import React, { useState, useEffect, useCallback, useRef } from 'react';

// 部材タイプの色定義
const MEMBER_COLORS = {
    column: '#FF6B6B',  // 柱: 赤
    girder: '#4ECDC4',  // 大梁: 青緑
    beam: '#45B7D1',    // 小梁: 水色
    wall: '#96CEB4',    // 壁: 緑
    slab: '#DDA0DD',    // スラブ: ピンク
};

// グリッド設定
const GRID_CONFIG = {
    spanX: 6000,  // mm
    spanY: 6000,  // mm
    countX: 3,
    countY: 3,
    scale: 0.05, // mm → px
};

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

interface FloorPlanViewerProps {
    members: Member[];
    selectedFloor: string;
    onFloorChange: (floor: string) => void;
    onMemberClick?: (member: Member) => void;
}

// 部材の位置情報（グリッド座標）
interface MemberPosition {
    gridX: number;
    gridY: number;
    symbol: string;
}

// モックの部材配置データ（新栄構造図ベース）
const MEMBER_POSITIONS: Record<string, MemberPosition[]> = {
    'C1': [{ gridX: 0, gridY: 0, symbol: 'C1' }, { gridX: 0, gridY: 2, symbol: 'C1' }],
    'C2': [{ gridX: 2, gridY: 0, symbol: 'C2' }, { gridX: 2, gridY: 2, symbol: 'C2' }],
    'C3': [{ gridX: 1, gridY: 1, symbol: 'C3' }],
    'C4': [{ gridX: 2, gridY: 1, symbol: 'C4' }],
    'G1': [{ gridX: 0, gridY: 0, symbol: 'G1' }],  // X1-Y1
    'G2': [{ gridX: 1, gridY: 0, symbol: 'G2' }],  // X2-Y1
    'G3': [{ gridX: 0, gridY: 0, symbol: 'G3' }],  // Y1-X1
    'W1': [{ gridX: 0, gridY: 0, symbol: 'W1' }],
    'W2': [{ gridX: 2, gridY: 0, symbol: 'W2' }],
};

export const FloorPlanViewer: React.FC<FloorPlanViewerProps> = ({
    members,
    selectedFloor,
    onFloorChange,
    onMemberClick,
}) => {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const [hoveredMember, setHoveredMember] = useState<Member | null>(null);
    const [selectedMember, setSelectedMember] = useState<Member | null>(null);

    // グリッド座標をピクセル座標に変換
    const gridToPixel = (gridX: number, gridY: number) => ({
        x: 50 + gridX * GRID_CONFIG.spanX * GRID_CONFIG.scale,
        y: 50 + gridY * GRID_CONFIG.spanY * GRID_CONFIG.scale,
    });

    // キャンバス描画
    const drawFloorPlan = useCallback(() => {
        const canvas = canvasRef.current;
        if (!canvas) return;

        const ctx = canvas.getContext('2d');
        if (!ctx) return;

        // キャンバスクリア
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        // 背景
        ctx.fillStyle = '#1a1a2e';
        ctx.fillRect(0, 0, canvas.width, canvas.height);

        // グリッド線を描画
        ctx.strokeStyle = '#333';
        ctx.lineWidth = 1;

        for (let i = 0; i < GRID_CONFIG.countX; i++) {
            const x = 50 + i * GRID_CONFIG.spanX * GRID_CONFIG.scale;
            ctx.beginPath();
            ctx.moveTo(x, 0);
            ctx.lineTo(x, canvas.height);
            ctx.stroke();

            // グリッドラベル
            ctx.fillStyle = '#888';
            ctx.font = '12px Arial';
            ctx.fillText(`X${i + 1}`, x - 10, 20);
        }

        for (let i = 0; i < GRID_CONFIG.countY; i++) {
            const y = 50 + i * GRID_CONFIG.spanY * GRID_CONFIG.scale;
            ctx.beginPath();
            ctx.moveTo(0, y);
            ctx.lineTo(canvas.width, y);
            ctx.stroke();

            // グリッドラベル
            ctx.fillStyle = '#888';
            ctx.fillText(`Y${i + 1}`, 10, y + 5);
        }

        // 該当階の部材を描画
        const floorMembers = members.filter(m => m.floors.includes(selectedFloor));

        floorMembers.forEach(member => {
            const positions = MEMBER_POSITIONS[member.symbol] || [];
            const color = MEMBER_COLORS[member.member_type as keyof typeof MEMBER_COLORS] || '#666';

            positions.forEach(pos => {
                const { x, y } = gridToPixel(pos.gridX, pos.gridY);

                ctx.fillStyle = color;
                ctx.strokeStyle = '#fff';
                ctx.lineWidth = 2;

                if (member.member_type === 'column') {
                    // 柱: 正方形
                    const size = (member.width_mm || 500) * GRID_CONFIG.scale;
                    ctx.fillRect(x - size / 2, y - size / 2, size, size);
                    ctx.strokeRect(x - size / 2, y - size / 2, size, size);

                    // 符号ラベル
                    ctx.fillStyle = '#fff';
                    ctx.font = 'bold 12px Arial';
                    ctx.textAlign = 'center';
                    ctx.fillText(member.symbol, x, y + 4);
                } else if (member.member_type === 'girder' || member.member_type === 'beam') {
                    // 梁: 線
                    const nextX = x + GRID_CONFIG.spanX * GRID_CONFIG.scale;
                    const beamHeight = (member.height_mm || 600) * GRID_CONFIG.scale / 2;

                    ctx.fillStyle = color;
                    ctx.fillRect(x, y - beamHeight / 2, GRID_CONFIG.spanX * GRID_CONFIG.scale, beamHeight);
                    ctx.strokeRect(x, y - beamHeight / 2, GRID_CONFIG.spanX * GRID_CONFIG.scale, beamHeight);

                    // 符号ラベル
                    ctx.fillStyle = '#fff';
                    ctx.font = 'bold 10px Arial';
                    ctx.textAlign = 'center';
                    ctx.fillText(member.symbol, x + GRID_CONFIG.spanX * GRID_CONFIG.scale / 2, y + 4);
                } else if (member.member_type === 'wall') {
                    // 壁: 太い線
                    const wallThickness = (member.thickness_mm || 180) * GRID_CONFIG.scale;
                    const wallLength = GRID_CONFIG.spanY * 2 * GRID_CONFIG.scale;

                    ctx.fillStyle = color;
                    ctx.fillRect(x - wallThickness / 2, y, wallThickness, wallLength);
                    ctx.strokeRect(x - wallThickness / 2, y, wallThickness, wallLength);

                    // 符号ラベル
                    ctx.fillStyle = '#000';
                    ctx.font = 'bold 10px Arial';
                    ctx.textAlign = 'center';
                    ctx.fillText(member.symbol, x, y + wallLength / 2);
                }
            });
        });

        // スラブ（半透明で全体を塗る）
        const slabMembers = floorMembers.filter(m => m.member_type === 'slab');
        if (slabMembers.length > 0) {
            ctx.fillStyle = 'rgba(221, 160, 221, 0.2)';
            const { x: startX, y: startY } = gridToPixel(0, 0);
            const width = (GRID_CONFIG.countX - 1) * GRID_CONFIG.spanX * GRID_CONFIG.scale;
            const height = (GRID_CONFIG.countY - 1) * GRID_CONFIG.spanY * GRID_CONFIG.scale;
            ctx.fillRect(startX, startY, width, height);
        }

        // 凡例
        const legendY = canvas.height - 100;
        ctx.fillStyle = '#fff';
        ctx.font = '12px Arial';
        ctx.fillText('凡例:', 20, legendY);

        Object.entries(MEMBER_COLORS).forEach(([type, color], index) => {
            const x = 20 + index * 80;
            ctx.fillStyle = color;
            ctx.fillRect(x, legendY + 10, 20, 20);
            ctx.fillStyle = '#fff';
            ctx.fillText(type, x + 25, legendY + 25);
        });

    }, [members, selectedFloor]);

    useEffect(() => {
        drawFloorPlan();
    }, [drawFloorPlan]);

    // 階切り替えボタン
    const floors = ['1F', '2F', '3F'];

    return (
        <div style={{
            display: 'flex',
            flexDirection: 'column',
            height: '100%',
            backgroundColor: '#1a1a2e',
            borderRadius: '8px',
            overflow: 'hidden'
        }}>
            {/* ヘッダー */}
            <div style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                padding: '12px 16px',
                backgroundColor: '#16213e',
                borderBottom: '1px solid #333'
            }}>
                <h3 style={{ margin: 0, color: '#fff', fontSize: '16px' }}>
                    2D平面図 - {selectedFloor}
                </h3>

                {/* 階切り替えボタン */}
                <div style={{ display: 'flex', gap: '8px' }}>
                    {floors.map(floor => (
                        <button
                            key={floor}
                            onClick={() => onFloorChange(floor)}
                            style={{
                                padding: '6px 16px',
                                backgroundColor: selectedFloor === floor ? '#4ECDC4' : '#333',
                                color: '#fff',
                                border: 'none',
                                borderRadius: '4px',
                                cursor: 'pointer',
                                fontWeight: selectedFloor === floor ? 'bold' : 'normal',
                                transition: 'all 0.2s'
                            }}
                        >
                            {floor}
                        </button>
                    ))}
                </div>
            </div>

            {/* キャンバス */}
            <div style={{ flex: 1, padding: '16px' }}>
                <canvas
                    ref={canvasRef}
                    width={700}
                    height={500}
                    style={{
                        width: '100%',
                        height: '100%',
                        borderRadius: '4px'
                    }}
                />
            </div>

            {/* 部材情報パネル */}
            {selectedMember && (
                <div style={{
                    padding: '12px 16px',
                    backgroundColor: '#16213e',
                    borderTop: '1px solid #333',
                    color: '#fff'
                }}>
                    <strong>{selectedMember.symbol}</strong>
                    <span style={{ marginLeft: '12px', color: '#888' }}>
                        {selectedMember.member_type}
                    </span>
                    <span style={{ marginLeft: '12px' }}>
                        面積: {selectedMember.formwork_area_sqm}㎡
                    </span>
                    <span style={{ marginLeft: '12px' }}>
                        コスト: ¥{selectedMember.total_cost.toLocaleString()}
                    </span>
                </div>
            )}
        </div>
    );
};

export default FloorPlanViewer;
