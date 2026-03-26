/**
 * キーボードショートカットフック
 * 1-9: 階切替, Space: 2D/3D切替, M: 計測, Esc: 選択解除
 */
'use client';

import { useEffect, useCallback } from 'react';
import { useProjectStore } from '@/store/useProjectStore';

interface ShortcutHandlers {
    onFloorChange?: (floor: number) => void;
    onMeasureToggle?: () => void;
    onSave?: () => void;
    onFocus?: () => void;
}

export function useKeyboardShortcuts(handlers: ShortcutHandlers = {}): void {
    const { toggleViewMode, clearSelection } = useProjectStore();

    const handleKeyDown = useCallback((e: KeyboardEvent) => {
        // 入力フィールドでは無効化
        if (
            e.target instanceof HTMLInputElement ||
            e.target instanceof HTMLTextAreaElement
        ) {
            return;
        }

        // 修飾キーの確認
        const hasCtrl = e.ctrlKey || e.metaKey;

        switch (e.key) {
            // 1-9: 階切替
            case '1':
            case '2':
            case '3':
            case '4':
            case '5':
            case '6':
            case '7':
            case '8':
            case '9':
                if (!hasCtrl) {
                    e.preventDefault();
                    handlers.onFloorChange?.(parseInt(e.key));
                }
                break;

            // Space: 2D/3D切替
            case ' ':
                e.preventDefault();
                toggleViewMode();
                break;

            // Escape: 選択解除
            case 'Escape':
                clearSelection();
                break;

            // M: 計測ツール
            case 'm':
            case 'M':
                if (!hasCtrl) {
                    e.preventDefault();
                    handlers.onMeasureToggle?.();
                }
                break;

            // F: フォーカス
            case 'f':
            case 'F':
                if (!hasCtrl) {
                    e.preventDefault();
                    handlers.onFocus?.();
                }
                break;

            // Ctrl+S: 保存
            case 's':
            case 'S':
                if (hasCtrl) {
                    e.preventDefault();
                    handlers.onSave?.();
                }
                break;
        }
    }, [toggleViewMode, clearSelection, handlers]);

    useEffect(() => {
        window.addEventListener('keydown', handleKeyDown);
        return () => {
            window.removeEventListener('keydown', handleKeyDown);
        };
    }, [handleKeyDown]);
}
