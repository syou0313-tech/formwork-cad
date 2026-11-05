'use client';

import { notifyApiError } from '@/constants/errorMessages';
import React, { useState, useEffect, useCallback } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { snapshotsApi } from '@/services/api';
import { useEscapeToClose } from '@/hooks/useEscapeToClose';

interface Snapshot {
    id: string;
    name: string;
    description?: string;
    created_at: string;
}

interface SnapshotModalProps {
    isOpen: boolean;
    onClose: () => void;
}

export const SnapshotModal: React.FC<SnapshotModalProps> = ({ isOpen, onClose }) => {
    // Esc で閉じる（2026-08-11 UX検査: 11モーダル中1つしか対応していなかった）
    useEscapeToClose(onClose, isOpen);

    const { currentProject } = useProjectStore();
    const [snapshots, setSnapshots] = useState<Snapshot[]>([]);
    const [isLoading, setIsLoading] = useState(false);
    const [newName, setNewName] = useState('');
    const [newDesc, setNewDesc] = useState('');

    const loadSnapshots = useCallback(async () => {
        if (!currentProject) return;
        try {
            setIsLoading(true);
            const res = await snapshotsApi.list(currentProject.id);
            setSnapshots(res.data);
        } catch (error) {
            notifyApiError(error, { fallback: 'スナップショットの一覧を取得できませんでした' });
        } finally {
            setIsLoading(false);
        }
    }, [currentProject]);

    useEffect(() => {
        if (isOpen && currentProject) {
            loadSnapshots();
        }
    }, [isOpen, currentProject, loadSnapshots]);

    const handleCreate = async () => {
        if (!currentProject || !newName.trim()) return;
        try {
            setIsLoading(true);
            await snapshotsApi.create(currentProject.id, {
                name: newName,
                description: newDesc,
                data: currentProject // Save current project state
            });
            setNewName('');
            setNewDesc('');
            loadSnapshots();
        } catch (error) {
            notifyApiError(error, { fallback: 'スナップショットの作成に失敗しました' });
        } finally {
            setIsLoading(false);
        }
    };

    const handleRestore = async (snapshotId: string) => {
        if (!confirm('現在の作業内容がスナップショットの状態に上書きされます。よろしいですか？')) return;
        try {
            setIsLoading(true);
            await snapshotsApi.restore(snapshotId);
            // Reload project to reflect changes
            // Since restore happened on backend, we need to re-fetch the project
            // Assuming there is a generic reload method or we re-fetch project
            // For now, let's just reload the page or fetch project again
            alert('復元が完了しました。ページをリロードします。');
            window.location.reload();
        } catch (error) {
            notifyApiError(error, { fallback: '復元に失敗しました' });
        } finally {
            setIsLoading(false);
        }
    };

    if (!isOpen) return null;

    return (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm">
            <div className="bg-card w-full max-w-2xl rounded-lg shadow-2xl border border-border p-6 max-h-[90vh] flex flex-col">
                <div className="flex justify-between items-center mb-6">
                    <h2 className="text-xl font-bold flex items-center gap-2">
                        <span>📸</span> スナップショット管理
                    </h2>
                    <button onClick={onClose} className="text-gray-400 hover:text-white">✕</button>
                </div>

                {/* Create New */}
                <div className="bg-secondary p-4 rounded-lg mb-6 border border-border">
                    <h3 className="text-sm font-semibold mb-3 text-gray-300">新規作成</h3>
                    <div className="flex gap-2 mb-2">
                        <input
                            type="text"
                            placeholder="スナップショット名 (例: 1階完了時点)"
                            value={newName}
                            onChange={(e) => setNewName(e.target.value)}
                            className="flex-1 bg-background border border-gray-600 rounded px-3 py-2 text-sm"
                        />
                        <button
                            onClick={handleCreate}
                            disabled={!newName.trim() || isLoading}
                            className="bg-primary hover:bg-primary/90 text-white px-4 py-2 rounded text-sm disabled:opacity-50"
                        >
                            保存
                        </button>
                    </div>
                    <input
                        type="text"
                        placeholder="説明 (任意)"
                        value={newDesc}
                        onChange={(e) => setNewDesc(e.target.value)}
                        className="w-full bg-background border border-border rounded px-3 py-2 text-sm text-gray-400"
                    />
                </div>

                {/* List */}
                <div className="flex-1 overflow-y-auto min-h-[300px]">
                    <h3 className="text-sm font-semibold mb-3 text-gray-300">保存済みスナップショット</h3>
                    {isLoading && snapshots.length === 0 ? (
                        <div className="text-center py-10 text-gray-500">読み込み中...</div>
                    ) : snapshots.length === 0 ? (
                        <div className="text-center py-10 text-gray-500">スナップショットはありません</div>
                    ) : (
                        <div className="space-y-3">
                            {snapshots.map((snap) => (
                                <div key={snap.id} className="flex items-center justify-between p-4 bg-secondary/50 rounded border border-border hover:border-accent/50 transition-colors">
                                    <div>
                                        <div className="font-medium text-white">{snap.name}</div>
                                        <div className="text-xs text-gray-400 mt-1">
                                            {new Date(snap.created_at).toLocaleString()}
                                            {snap.description && ` • ${snap.description}`}
                                        </div>
                                    </div>
                                    <button
                                        onClick={() => handleRestore(snap.id)}
                                        className="px-3 py-1.5 bg-accent/20 text-accent border border-accent/50 rounded text-sm hover:bg-accent/30 transition-colors"
                                    >
                                        復元
                                    </button>
                                </div>
                            ))}
                        </div>
                    )}
                </div>
            </div>
        </div>
    );
};
