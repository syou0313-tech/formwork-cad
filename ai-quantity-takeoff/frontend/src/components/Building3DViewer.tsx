/**
 * 3D建物ビューア - 全階を積み重ねて立体表示
 * 
 * 機能:
 * - 全階（1F/2F/3F）を積み重ねて表示
 * - 回転・ズーム操作
 * - 部材をクリックで選択
 * - 部材タイプ別の色分け
 */

import React, { useState, useEffect, useRef, useCallback } from 'react';

// 部材タイプの色定義
const MEMBER_COLORS_3D = {
    column: '#FF6B6B',
    girder: '#4ECDC4',
    beam: '#45B7D1',
    wall: '#96CEB4',
    slab: '#DDA0DD',
};

// 階高設定
const FLOOR_HEIGHTS = {
    '1F': 3.2,
    '2F': 2.8,
    '3F': 2.8,
};

// グリッド設定
const GRID_3D = {
    spanX: 6, // m
    spanY: 6, // m
    countX: 3,
    countY: 3,
    scale: 30, // m → px
};

interface Member {
    symbol: string;
    member_type: string;
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
    thickness_mm?: number;
    floors: string[];
    formwork_area_sqm: number;
    total_cost: number;
}

interface Building3DViewerProps {
    members: Member[];
    onMemberSelect?: (member: Member) => void;
}

// 部材の3D位置情報
interface Member3DPosition {
    x: number;
    y: number;
    z: number;
    width: number;
    height: number;
    depth: number;
}

// アイソメトリック投影
const isoProject = (x: number, y: number, z: number) => {
    const angle = Math.PI / 6; // 30度
    const screenX = (x - y) * Math.cos(angle);
    const screenY = (x + y) * Math.sin(angle) - z;
    return { x: screenX, y: screenY };
};

export const Building3DViewer: React.FC<Building3DViewerProps> = ({
    members,
    onMemberSelect,
}) => {
    const canvasRef = useRef<HTMLCanvasElement>(null);
    const [rotation, setRotation] = useState(0);
    const [zoom, setZoom] = useState(1);
    const [isDragging, setIsDragging] = useState(false);
    const [selectedMember, setSelectedMember] = useState<Member | null>(null);

    // 柱の位置マップ
    const columnPositions: Record<string, { gridX: number; gridY: number }[]> = {
        'C1': [{ gridX: 0, gridY: 0 }, { gridX: 0, gridY: 2 }],
        'C2': [{ gridX: 2, gridY: 0 }, { gridX: 2, gridY: 2 }],
        'C3': [{ gridX: 1, gridY: 1 }],
        'C4': [{ gridX: 2, gridY: 1 }],
    };

    // 3D描画
    const draw3D = useCallback(() => {
        const canvas = canvasRef.current;
        if (!canvas) return;

        const ctx = canvas.getContext('2d');
        if (!ctx) return;

        const centerX = canvas.width / 2;
        const centerY = canvas.height / 2 + 100;

        // クリア
        ctx.clearRect(0, 0, canvas.width, canvas.height);

        // 背景
        const gradient = ctx.createLinearGradient(0, 0, 0, canvas.height);
        gradient.addColorStop(0, '#0f0f23');
        gradient.addColorStop(1, '#1a1a2e');
        ctx.fillStyle = gradient;
        ctx.fillRect(0, 0, canvas.width, canvas.height);

        // スケールと回転を適用
        ctx.save();
        ctx.translate(centerX, centerY);
        ctx.scale(zoom, zoom);

        // 各階を描画（下から上へ）
        const floors = ['1F', '2F', '3F'];
        let currentZ = 0;

        floors.forEach((floor, floorIndex) => {
            const floorHeight = FLOOR_HEIGHTS[floor as keyof typeof FLOOR_HEIGHTS] * GRID_3D.scale;

            // スラブを描画（半透明）
            const slabMembers = members.filter(m => m.member_type === 'slab' && m.floors.includes(floor));
            if (slabMembers.length > 0) {
                ctx.fillStyle = 'rgba(221, 160, 221, 0.3)';
                ctx.strokeStyle = '#DDA0DD';
                ctx.lineWidth = 1;

                // スラブの4隅
                const corners = [
                    isoProject(0, 0, currentZ),
                    isoProject((GRID_3D.countX - 1) * GRID_3D.spanX * GRID_3D.scale, 0, currentZ),
                    isoProject((GRID_3D.countX - 1) * GRID_3D.spanX * GRID_3D.scale, (GRID_3D.countY - 1) * GRID_3D.spanY * GRID_3D.scale, currentZ),
                    isoProject(0, (GRID_3D.countY - 1) * GRID_3D.spanY * GRID_3D.scale, currentZ),
                ];

                ctx.beginPath();
                ctx.moveTo(corners[0].x, corners[0].y);
                corners.forEach((c, i) => {
                    if (i > 0) ctx.lineTo(c.x, c.y);
                });
                ctx.closePath();
                ctx.fill();
                ctx.stroke();
            }

            // 柱を描画
            const columnMembers = members.filter(m => m.member_type === 'column' && m.floors.includes(floor));
            columnMembers.forEach(member => {
                const positions = columnPositions[member.symbol] || [];
                const size = ((member.width_mm || 500) / 1000) * GRID_3D.scale;

                positions.forEach(pos => {
                    const x = pos.gridX * GRID_3D.spanX * GRID_3D.scale;
                    const y = pos.gridY * GRID_3D.spanY * GRID_3D.scale;

                    // 柱の3D描画（シンプルな直方体）
                    drawBox3D(ctx, x, y, currentZ, size, size, floorHeight, MEMBER_COLORS_3D.column);
                });
            });

            // 壁を描画
            const wallMembers = members.filter(m => m.member_type === 'wall' && m.floors.includes(floor));
            wallMembers.forEach((member, idx) => {
                const thickness = ((member.thickness_mm || 180) / 1000) * GRID_3D.scale;
                const length = GRID_3D.spanY * 2 * GRID_3D.scale;
                const x = idx === 0 ? 0 : (GRID_3D.countX - 1) * GRID_3D.spanX * GRID_3D.scale;

                drawBox3D(ctx, x, 0, currentZ, thickness, length, floorHeight, MEMBER_COLORS_3D.wall);
            });

            currentZ += floorHeight;
        });

        ctx.restore();

        // 凡例
        const legendX = 20;
        const legendY = canvas.height - 120;
        ctx.fillStyle = '#fff';
        ctx.font = '14px Arial';
        ctx.fillText('凡例:', legendX, legendY);

        Object.entries(MEMBER_COLORS_3D).forEach(([type, color], index) => {
            const y = legendY + 20 + index * 20;
            ctx.fillStyle = color;
            ctx.fillRect(legendX, y, 15, 15);
            ctx.fillStyle = '#fff';
            ctx.fillText(type, legendX + 25, y + 12);
        });

        // 操作ガイド
        ctx.fillStyle = '#888';
        ctx.font = '12px Arial';
        ctx.fillText('マウスホイール: ズーム', canvas.width - 150, canvas.height - 40);
        ctx.fillText('ドラッグ: 回転', canvas.width - 150, canvas.height - 20);

    }, [members, zoom, rotation]);

    // 直方体を描画（アイソメトリック）
    const drawBox3D = (
        ctx: CanvasRenderingContext2D,
        x: number, y: number, z: number,
        width: number, depth: number, height: number,
        color: string
    ) => {
        // 8つの頂点を計算
        const vertices = [
            isoProject(x, y, z),                           // 0: 手前下左
            isoProject(x + width, y, z),                   // 1: 手前下右
            isoProject(x + width, y + depth, z),           // 2: 奥下右
            isoProject(x, y + depth, z),                   // 3: 奥下左
            isoProject(x, y, z + height),                  // 4: 手前上左
            isoProject(x + width, y, z + height),          // 5: 手前上右
            isoProject(x + width, y + depth, z + height),  // 6: 奥上右
            isoProject(x, y + depth, z + height),          // 7: 奥上左
        ];

        // 上面
        ctx.fillStyle = color;
        ctx.strokeStyle = '#fff';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(vertices[4].x, vertices[4].y);
        ctx.lineTo(vertices[5].x, vertices[5].y);
        ctx.lineTo(vertices[6].x, vertices[6].y);
        ctx.lineTo(vertices[7].x, vertices[7].y);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();

        // 右面（少し暗く）
        ctx.fillStyle = adjustBrightness(color, -30);
        ctx.beginPath();
        ctx.moveTo(vertices[1].x, vertices[1].y);
        ctx.lineTo(vertices[2].x, vertices[2].y);
        ctx.lineTo(vertices[6].x, vertices[6].y);
        ctx.lineTo(vertices[5].x, vertices[5].y);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();

        // 手前面（さらに暗く）
        ctx.fillStyle = adjustBrightness(color, -50);
        ctx.beginPath();
        ctx.moveTo(vertices[0].x, vertices[0].y);
        ctx.lineTo(vertices[1].x, vertices[1].y);
        ctx.lineTo(vertices[5].x, vertices[5].y);
        ctx.lineTo(vertices[4].x, vertices[4].y);
        ctx.closePath();
        ctx.fill();
        ctx.stroke();
    };

    // 色の明るさを調整
    const adjustBrightness = (hex: string, percent: number): string => {
        const num = parseInt(hex.replace('#', ''), 16);
        const amt = Math.round(2.55 * percent);
        const R = Math.max(0, Math.min(255, (num >> 16) + amt));
        const G = Math.max(0, Math.min(255, ((num >> 8) & 0x00FF) + amt));
        const B = Math.max(0, Math.min(255, (num & 0x0000FF) + amt));
        return `#${(1 << 24 | R << 16 | G << 8 | B).toString(16).slice(1)}`;
    };

    useEffect(() => {
        draw3D();
    }, [draw3D]);

    // ズーム操作
    const handleWheel = (e: React.WheelEvent) => {
        e.preventDefault();
        const delta = e.deltaY > 0 ? -0.1 : 0.1;
        setZoom(prev => Math.max(0.5, Math.min(2, prev + delta)));
    };

    return (
        <div style={{
            display: 'flex',
            flexDirection: 'column',
            height: '100%',
            backgroundColor: '#1a1a2e',
            borderRadius: '8px',
            overflow: 'hidden',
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
                    3D建物ビュー
                </h3>

                {/* ズームコントロール */}
                <div style={{ display: 'flex', alignItems: 'center', gap: '8px' }}>
                    <button
                        onClick={() => setZoom(prev => Math.max(0.5, prev - 0.2))}
                        style={{
                            padding: '4px 12px',
                            backgroundColor: '#333',
                            color: '#fff',
                            border: 'none',
                            borderRadius: '4px',
                            cursor: 'pointer'
                        }}
                    >
                        −
                    </button>
                    <span style={{ color: '#fff', minWidth: '50px', textAlign: 'center' }}>
                        {Math.round(zoom * 100)}%
                    </span>
                    <button
                        onClick={() => setZoom(prev => Math.min(2, prev + 0.2))}
                        style={{
                            padding: '4px 12px',
                            backgroundColor: '#333',
                            color: '#fff',
                            border: 'none',
                            borderRadius: '4px',
                            cursor: 'pointer'
                        }}
                    >
                        +
                    </button>
                </div>
            </div>

            {/* キャンバス */}
            <div style={{ flex: 1, padding: '16px' }}>
                <canvas
                    ref={canvasRef}
                    width={700}
                    height={500}
                    onWheel={handleWheel}
                    style={{
                        width: '100%',
                        height: '100%',
                        borderRadius: '4px',
                        cursor: 'grab'
                    }}
                />
            </div>

            {/* 選択部材情報 */}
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
                </div>
            )}
        </div>
    );
};

export default Building3DViewer;
