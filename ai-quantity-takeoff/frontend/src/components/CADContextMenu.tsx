/**
 * CAD右クリックメニュー
 * 
 * 2Dキャンバス上での右クリック時に表示されるコンテキストメニュー
 */

'use client';

import React, { useEffect, useRef } from 'react';

export interface ContextMenuItem {
    id: string;
    label: string;
    icon?: string;
    shortcut?: string;
    disabled?: boolean;
    divider?: boolean;
    onClick?: () => void;
}

interface CADContextMenuProps {
    x: number;
    y: number;
    items: ContextMenuItem[];
    onClose: () => void;
    visible: boolean;
}

export default function CADContextMenu({
    x,
    y,
    items,
    onClose,
    visible
}: CADContextMenuProps) {
    const menuRef = useRef<HTMLDivElement>(null);

    // 外側クリックで閉じる
    useEffect(() => {
        if (!visible) return;

        const handleClickOutside = (e: MouseEvent) => {
            if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
                onClose();
            }
        };

        const handleEscape = (e: KeyboardEvent) => {
            if (e.key === 'Escape') {
                onClose();
            }
        };

        document.addEventListener('mousedown', handleClickOutside);
        document.addEventListener('keydown', handleEscape);

        return () => {
            document.removeEventListener('mousedown', handleClickOutside);
            document.removeEventListener('keydown', handleEscape);
        };
    }, [visible, onClose]);

    // メニュー位置を画面内に収める
    useEffect(() => {
        if (!visible || !menuRef.current) return;

        const menu = menuRef.current;
        const rect = menu.getBoundingClientRect();
        const viewportWidth = window.innerWidth;
        const viewportHeight = window.innerHeight;

        // 右端からはみ出る場合
        if (rect.right > viewportWidth) {
            menu.style.left = `${x - rect.width}px`;
        }

        // 下端からはみ出る場合
        if (rect.bottom > viewportHeight) {
            menu.style.top = `${y - rect.height}px`;
        }
    }, [visible, x, y]);

    if (!visible) return null;

    return (
        <div
            ref={menuRef}
            className="fixed z-50 bg-gray-800 border border-gray-600 rounded-lg shadow-xl py-1 min-w-[180px]"
            style={{ left: x, top: y }}
        >
            {items.map((item, index) => {
                if (item.divider) {
                    return (
                        <div
                            key={`divider-${index}`}
                            className="border-t border-gray-600 my-1"
                        />
                    );
                }

                return (
                    <button
                        key={item.id}
                        onClick={() => {
                            if (!item.disabled) {
                                item.onClick?.();
                                onClose();
                            }
                        }}
                        disabled={item.disabled}
                        className={`w-full px-3 py-2 text-left flex items-center justify-between ${item.disabled
                                ? 'text-gray-500 cursor-not-allowed'
                                : 'text-white hover:bg-gray-700'
                            }`}
                    >
                        <span className="flex items-center gap-2">
                            {item.icon && <span>{item.icon}</span>}
                            <span className="text-sm">{item.label}</span>
                        </span>
                        {item.shortcut && (
                            <span className="text-xs text-gray-400 ml-4">
                                {item.shortcut}
                            </span>
                        )}
                    </button>
                );
            })}
        </div>
    );
}

/**
 * デフォルトのCADコンテキストメニュー項目を生成
 */
export function getDefaultCADMenuItems(handlers: {
    onCopy?: () => void;
    onPaste?: () => void;
    onDelete?: () => void;
    onSetAsGrid?: () => void;
    onEditDimensions?: () => void;
    onChangeLayer?: () => void;
    onAddToMaster?: () => void;
    onAddToEstimation?: () => void;
    hasSelection?: boolean;
    hasClipboard?: boolean;
}): ContextMenuItem[] {
    return [
        {
            id: 'copy',
            label: 'コピー',
            icon: '📋',
            shortcut: 'Ctrl+C',
            disabled: !handlers.hasSelection,
            onClick: handlers.onCopy
        },
        {
            id: 'paste',
            label: 'ペースト',
            icon: '📋',
            shortcut: 'Ctrl+V',
            disabled: !handlers.hasClipboard,
            onClick: handlers.onPaste
        },
        {
            id: 'delete',
            label: '削除',
            icon: '🗑️',
            shortcut: 'Delete',
            disabled: !handlers.hasSelection,
            onClick: handlers.onDelete
        },
        { id: 'divider1', label: '', divider: true },
        {
            id: 'setAsGrid',
            label: '通り芯に設定',
            icon: '📏',
            disabled: !handlers.hasSelection,
            onClick: handlers.onSetAsGrid
        },
        {
            id: 'editDimensions',
            label: '寸法を手動入力',
            icon: '📐',
            disabled: !handlers.hasSelection,
            onClick: handlers.onEditDimensions
        },
        {
            id: 'changeLayer',
            label: 'レイヤー変更',
            icon: '🔄',
            disabled: !handlers.hasSelection,
            onClick: handlers.onChangeLayer
        },
        { id: 'divider2', label: '', divider: true },
        {
            id: 'addToMaster',
            label: '部材マスタに登録',
            icon: '➕',
            disabled: !handlers.hasSelection,
            onClick: handlers.onAddToMaster
        },
        {
            id: 'addToEstimation',
            label: '積算に追加',
            icon: '📊',
            disabled: !handlers.hasSelection,
            onClick: handlers.onAddToEstimation
        }
    ];
}
