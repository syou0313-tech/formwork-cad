'use client';

import React from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { SnapshotModal } from './SnapshotModal';

export const HistoryControl = () => {
    const canUndo = useProjectStore(s => s.historyPast.length > 0);
    const canRedo = useProjectStore(s => s.historyFuture.length > 0);
    const busy = useProjectStore(s => s.historyBusy);
    const undo = useProjectStore(s => s.undoMemberEdit);
    const redo = useProjectStore(s => s.redoMemberEdit);
    const [isSnapshotOpen, setIsSnapshotOpen] = React.useState(false);

    return (
        <div className="flex items-center gap-2 mr-4 bg-secondary/50 rounded-lg p-1 border border-border">
            <button
                onClick={() => void undo()}
                disabled={!canUndo || busy}
                aria-label="元に戻す"
                className="p-1.5 hover:bg-accent/20 rounded disabled:opacity-30 disabled:hover:bg-transparent transition-colors"
                title="元に戻す (Ctrl+Z)"
            >
                ↩️
            </button>
            <button
                onClick={() => void redo()}
                disabled={!canRedo || busy}
                aria-label="やり直す"
                className="p-1.5 hover:bg-accent/20 rounded disabled:opacity-30 disabled:hover:bg-transparent transition-colors"
                title="やり直し (Ctrl+Shift+Z)"
            >
                ↪️
            </button>

            <div className="w-px h-4 bg-gray-600 mx-1"></div>

            {/* 編集は自動で保存される。これは今の状態に名前を付けて控える機能なので、
                「保存」とだけ書くと押さないと保存されないと読める */}
            <button
                onClick={() => setIsSnapshotOpen(true)}
                className="p-1.5 hover:bg-accent/20 rounded transition-colors flex items-center gap-1 text-xs font-medium text-gray-300 hover:text-white"
                title="今の状態を名前を付けて控える（スナップショット）。編集そのものは自動で保存されます"
            >
                <span>💾</span>
                <span className="hidden xl:inline">スナップショット</span>
            </button>

            <SnapshotModal isOpen={isSnapshotOpen} onClose={() => setIsSnapshotOpen(false)} />
        </div>
    );
};
