/**
 * RadialMenu - JW_CAD風クロックメニュー
 * 
 * 右クリックドラッグで12方向のコマンドを選択
 * 方向は時計の1時〜12時に対応
 */

'use client';

import React, { useState, useCallback, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';

// コマンド定義
export interface ClockCommand {
    /** 表示名 */
    label: string;
    /** アイコン（絵文字 or SVG） */
    icon: string;
    /** コマンドID */
    id: string;
    /** 有効/無効 */
    enabled?: boolean;
}

// 12時方向に対応するコマンド配置
export interface ClockMenuConfig {
    /** 1時方向 */
    h1?: ClockCommand;
    /** 2時方向 */
    h2?: ClockCommand;
    /** 3時方向 */
    h3?: ClockCommand;
    /** 4時方向 */
    h4?: ClockCommand;
    /** 5時方向 */
    h5?: ClockCommand;
    /** 6時方向 */
    h6?: ClockCommand;
    /** 7時方向 */
    h7?: ClockCommand;
    /** 8時方向 */
    h8?: ClockCommand;
    /** 9時方向 */
    h9?: ClockCommand;
    /** 10時方向 */
    h10?: ClockCommand;
    /** 11時方向 */
    h11?: ClockCommand;
    /** 12時方向 */
    h12?: ClockCommand;
}

// デフォルトのCADコマンド配置
export const DEFAULT_CLOCK_COMMANDS: ClockMenuConfig = {
    h12: { id: 'delete', label: '削除', icon: '🗑️', enabled: true },
    h1: { id: 'copy', label: '複写', icon: '📋', enabled: true },
    h2: { id: 'move', label: '移動', icon: '↗️', enabled: true },
    h3: { id: 'zoom_in', label: '拡大', icon: '🔍', enabled: true },
    h4: { id: 'rotate', label: '回転', icon: '🔄', enabled: true },
    h5: { id: 'mirror', label: '鏡像', icon: '🪞', enabled: true },
    h6: { id: 'properties', label: 'プロパティ', icon: '⚙️', enabled: true },
    h7: { id: 'measure', label: '計測', icon: '📏', enabled: true },
    h8: { id: 'offset', label: 'オフセット', icon: '↔️', enabled: true },
    h9: { id: 'zoom_out', label: '縮小', icon: '🔎', enabled: true },
    h10: { id: 'cancel', label: 'キャンセル', icon: '❌', enabled: true },
    h11: { id: 'undo', label: '元に戻す', icon: '↩️', enabled: true },
};

interface RadialMenuProps {
    /** メニュー設定 */
    config?: ClockMenuConfig;
    /** コマンド選択時のコールバック */
    onCommand: (commandId: string) => void;
    /** メニュー表示の最小ドラッグ距離 */
    minDistance?: number;
    /** メニュー半径 */
    radius?: number;
    /** 有効/無効 */
    enabled?: boolean;
}

// 角度から時計方向への変換
function angleToHour(angle: number): keyof ClockMenuConfig {
    // 角度を0-360に正規化（0度 = 右、反時計回り）
    let normalized = ((angle % 360) + 360) % 360;

    // 時計方向に変換（0度 = 3時、時計回り）
    // 各セクターは30度
    // 3時 = 0度, 12時 = 90度, 9時 = 180度, 6時 = 270度
    const sectors: (keyof ClockMenuConfig)[] = [
        'h3', 'h2', 'h1', 'h12', 'h11', 'h10', 'h9', 'h8', 'h7', 'h6', 'h5', 'h4'
    ];

    // 15度オフセットでセクターの中心に合わせる
    const sectorIndex = Math.floor(((normalized + 15) % 360) / 30);
    return sectors[sectorIndex];
}

export function RadialMenu({
    config = DEFAULT_CLOCK_COMMANDS,
    onCommand,
    minDistance = 30,
    radius = 100,
    enabled = true,
}: RadialMenuProps) {
    const [isVisible, setIsVisible] = useState(false);
    const [center, setCenter] = useState({ x: 0, y: 0 });
    const [currentPos, setCurrentPos] = useState({ x: 0, y: 0 });
    const [selectedHour, setSelectedHour] = useState<keyof ClockMenuConfig | null>(null);
    const portalRef = useRef<HTMLDivElement | null>(null);

    // ポータル用のコンテナを作成
    useEffect(() => {
        const portal = document.createElement('div');
        portal.id = 'radial-menu-portal';
        portal.style.cssText = 'position: fixed; top: 0; left: 0; width: 100%; height: 100%; pointer-events: none; z-index: 10000;';
        document.body.appendChild(portal);
        portalRef.current = portal;

        return () => {
            if (portal && portal.parentNode) {
                portal.parentNode.removeChild(portal);
            }
        };
    }, []);

    // 右クリックドラッグの処理
    const handleContextMenu = useCallback((e: MouseEvent) => {
        if (!enabled) return;
        e.preventDefault();
    }, [enabled]);

    const handleMouseDown = useCallback((e: MouseEvent) => {
        if (!enabled || e.button !== 2) return; // 右クリックのみ

        setCenter({ x: e.clientX, y: e.clientY });
        setCurrentPos({ x: e.clientX, y: e.clientY });
        setIsVisible(true);
        setSelectedHour(null);
    }, [enabled]);

    const handleMouseMove = useCallback((e: MouseEvent) => {
        if (!isVisible) return;

        const pos = { x: e.clientX, y: e.clientY };
        setCurrentPos(pos);

        // 距離と角度を計算
        const dx = pos.x - center.x;
        const dy = pos.y - center.y;
        const distance = Math.sqrt(dx * dx + dy * dy);

        if (distance >= minDistance) {
            const angle = Math.atan2(-dy, dx) * (180 / Math.PI); // Y軸反転
            const hour = angleToHour(angle);
            setSelectedHour(hour);
        } else {
            setSelectedHour(null);
        }
    }, [isVisible, center, minDistance]);

    const handleMouseUp = useCallback((e: MouseEvent) => {
        if (!isVisible) return;

        if (selectedHour && config[selectedHour]?.enabled !== false) {
            const command = config[selectedHour];
            if (command) {
                onCommand(command.id);
            }
        }

        setIsVisible(false);
        setSelectedHour(null);
    }, [isVisible, selectedHour, config, onCommand]);

    // イベントリスナーの登録
    useEffect(() => {
        if (!enabled) return;

        document.addEventListener('contextmenu', handleContextMenu, { capture: true });
        document.addEventListener('mousedown', handleMouseDown, { capture: true });
        document.addEventListener('mousemove', handleMouseMove, { capture: true });
        document.addEventListener('mouseup', handleMouseUp, { capture: true });

        return () => {
            document.removeEventListener('contextmenu', handleContextMenu, { capture: true });
            document.removeEventListener('mousedown', handleMouseDown, { capture: true });
            document.removeEventListener('mousemove', handleMouseMove, { capture: true });
            document.removeEventListener('mouseup', handleMouseUp, { capture: true });
        };
    }, [enabled, handleContextMenu, handleMouseDown, handleMouseMove, handleMouseUp]);

    if (!isVisible || !portalRef.current) return null;

    // 時計の各位置の座標を計算
    const hours: (keyof ClockMenuConfig)[] = [
        'h12', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'h7', 'h8', 'h9', 'h10', 'h11'
    ];

    return createPortal(
        <div
            style={{
                position: 'fixed',
                top: 0,
                left: 0,
                width: '100%',
                height: '100%',
                pointerEvents: 'none',
            }}
        >
            {/* 中心点からのライン */}
            <svg
                style={{
                    position: 'absolute',
                    top: 0,
                    left: 0,
                    width: '100%',
                    height: '100%',
                    pointerEvents: 'none',
                }}
            >
                {/* ドラッグライン */}
                <line
                    x1={center.x}
                    y1={center.y}
                    x2={currentPos.x}
                    y2={currentPos.y}
                    stroke="#3b82f6"
                    strokeWidth={2}
                    strokeDasharray="5,5"
                />
                {/* 中心の円 */}
                <circle
                    cx={center.x}
                    cy={center.y}
                    r={8}
                    fill="#3b82f6"
                />
            </svg>

            {/* メニュー円 */}
            <div
                style={{
                    position: 'absolute',
                    left: center.x - radius,
                    top: center.y - radius,
                    width: radius * 2,
                    height: radius * 2,
                    borderRadius: '50%',
                    border: '2px solid rgba(59, 130, 246, 0.5)',
                    backgroundColor: 'rgba(30, 41, 59, 0.9)',
                    pointerEvents: 'none',
                }}
            />

            {/* 各時間のコマンドボタン */}
            {hours.map((hour, index) => {
                const command = config[hour];
                if (!command) return null;

                // 12時を上（-90度）として30度ずつ
                const angle = ((index * 30) - 90) * (Math.PI / 180);
                const x = center.x + Math.cos(angle) * radius;
                const y = center.y + Math.sin(angle) * radius;
                const isSelected = selectedHour === hour;
                const isEnabled = command.enabled !== false;

                return (
                    <div
                        key={hour}
                        style={{
                            position: 'absolute',
                            left: x - 24,
                            top: y - 24,
                            width: 48,
                            height: 48,
                            borderRadius: '50%',
                            display: 'flex',
                            flexDirection: 'column',
                            alignItems: 'center',
                            justifyContent: 'center',
                            backgroundColor: isSelected
                                ? isEnabled ? '#3b82f6' : '#6b7280'
                                : 'rgba(51, 65, 85, 0.95)',
                            border: `2px solid ${isSelected ? '#60a5fa' : '#475569'}`,
                            color: isEnabled ? '#fff' : '#9ca3af',
                            fontSize: '20px',
                            pointerEvents: 'none',
                            transform: isSelected ? 'scale(1.2)' : 'scale(1)',
                            transition: 'transform 0.1s, background-color 0.1s',
                            boxShadow: isSelected ? '0 0 20px rgba(59, 130, 246, 0.5)' : 'none',
                        }}
                    >
                        <span>{command.icon}</span>
                    </div>
                );
            })}

            {/* 選択中のコマンド名表示 */}
            {selectedHour && config[selectedHour] && (
                <div
                    style={{
                        position: 'absolute',
                        left: center.x,
                        top: center.y + radius + 40,
                        transform: 'translateX(-50%)',
                        backgroundColor: 'rgba(30, 41, 59, 0.95)',
                        color: '#fff',
                        padding: '8px 16px',
                        borderRadius: '8px',
                        fontSize: '14px',
                        fontWeight: 'bold',
                        pointerEvents: 'none',
                        whiteSpace: 'nowrap',
                    }}
                >
                    {config[selectedHour]!.icon} {config[selectedHour]!.label}
                </div>
            )}
        </div>,
        portalRef.current
    );
}

export default RadialMenu;
