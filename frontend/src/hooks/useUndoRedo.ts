/**
 * Undo/Redo キーボードショートカットフック
 * Ctrl+Z: Undo, Ctrl+Y / Ctrl+Shift+Z: Redo
 */
'use client';

import { useEffect, useCallback } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { toast } from 'sonner';

export function useUndoRedo() {
    // zundoのtemporal storeからundo/redo関数を取得
    const { undo, redo, pastStates, futureStates } = useProjectStore.temporal.getState();

    const canUndo = pastStates.length > 0;
    const canRedo = futureStates.length > 0;

    const handleUndo = useCallback(() => {
        if (canUndo) {
            undo();
            toast.info('元に戻しました', { duration: 1500 });
        }
    }, [undo, canUndo]);

    const handleRedo = useCallback(() => {
        if (canRedo) {
            redo();
            toast.info('やり直しました', { duration: 1500 });
        }
    }, [redo, canRedo]);

    useEffect(() => {
        const handleKeyDown = (e: KeyboardEvent) => {
            // Ctrl+Z (Undo)
            if (e.ctrlKey && !e.shiftKey && e.key === 'z') {
                e.preventDefault();
                handleUndo();
            }
            // Ctrl+Y or Ctrl+Shift+Z (Redo)
            if ((e.ctrlKey && e.key === 'y') || (e.ctrlKey && e.shiftKey && e.key === 'z')) {
                e.preventDefault();
                handleRedo();
            }
        };

        window.addEventListener('keydown', handleKeyDown);
        return () => window.removeEventListener('keydown', handleKeyDown);
    }, [handleUndo, handleRedo]);

    return { handleUndo, handleRedo, canUndo, canRedo };
}
