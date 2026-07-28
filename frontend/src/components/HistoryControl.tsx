'use client';

import React from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { applyHistoryAndSync } from '@/hooks/useUndoRedo';
import { SnapshotModal } from './SnapshotModal';

export const HistoryControl = () => {
    // Subscribe to temporal state changes if needed, or just rely on re-renders if parent causes it.
    // Zundo's temporal.getState() is non-reactive by default outside of specific hooks.
    // To make it reactive, we can use useStore(useProjectStore.temporal).
    // But for simple buttons, let's just use the store subscription or simplified approach.

    // Actually, zundo provides a hook: useTemporalStore (if configured) or just:
    const temporal = useProjectStore.temporal;
    // We need to subscribe to know enabled state
    const [canUndo, setCanUndo] = React.useState(false);
    const [canRedo, setCanRedo] = React.useState(false);
    const [isSnapshotOpen, setIsSnapshotOpen] = React.useState(false);

    React.useEffect(() => {
        const unsub = temporal.subscribe((state) => {
            setCanUndo(state.pastStates.length > 0);
            setCanRedo(state.futureStates.length > 0);
        });
        return unsub;
    }, [temporal]);

    return (
        <div className="flex items-center gap-2 mr-4 bg-secondary/50 rounded-lg p-1 border border-border">
            <button
                onClick={() => void applyHistoryAndSync(() => temporal.getState().undo(), '元に戻しました')}
                disabled={!canUndo}
                className="p-1.5 hover:bg-accent/20 rounded disabled:opacity-30 disabled:hover:bg-transparent transition-colors"
                title="元に戻す (Ctrl+Z)"
            >
                ↩️
            </button>
            <button
                onClick={() => void applyHistoryAndSync(() => temporal.getState().redo(), 'やり直しました')}
                disabled={!canRedo}
                className="p-1.5 hover:bg-accent/20 rounded disabled:opacity-30 disabled:hover:bg-transparent transition-colors"
                title="やり直し (Ctrl+Shift+Z)"
            >
                ↪️
            </button>

            <div className="w-px h-4 bg-gray-600 mx-1"></div>

            <button
                onClick={() => setIsSnapshotOpen(true)}
                className="p-1.5 hover:bg-accent/20 rounded transition-colors flex items-center gap-1 text-xs font-medium text-gray-300 hover:text-white"
                title="スナップショット管理"
            >
                <span>💾</span>
                <span className="hidden xl:inline">保存</span>
            </button>

            <SnapshotModal isOpen={isSnapshotOpen} onClose={() => setIsSnapshotOpen(false)} />
        </div>
    );
};
