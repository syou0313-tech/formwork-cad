'use client';

import { notifyApiError } from '@/constants/errorMessages';
import React, { useState, useEffect, useRef } from 'react';
import { useProjectStore, Project } from '@/store/useProjectStore';
import { projectsApi } from '@/services/api';
import { CommitField } from './CommitField';

const HARDWARE_TYPES = [
    { type: 'タラップ', label: 'タラップ' },
    { type: 'マンホール', label: 'マンホール' },
    { type: '床下点検口', label: '床下点検口' },
    { type: '人通口上部手掛け', label: '人通口上部手掛け' },
];

interface HardwareItem {
    type: string;
    quantity: number;
    unit: string;
}

function hardwareItems(settings: Project['settings']): HardwareItem[] {
    const saved = (settings?.embedded_hardware as HardwareItem[] | undefined) || [];
    return HARDWARE_TYPES.map(h =>
        saved.find(s => s.type === h.type) || { type: h.type, quantity: 0, unit: '箇所' }
    );
}

interface HardwareSaveQueue {
    draft: HardwareItem[];
    saved: HardwareItem[];
    expected: HardwareItem[] | null;
    pending: number;
    hasSaved: boolean;
    tail: Promise<void>;
}

// A → B → A と案件を切り替えても、同じ案件の保存を追い越さない。
// 完了したキューと、外れた画面の購読は取り除く。
const saveQueues = new Map<string, HardwareSaveQueue>();
const saveListeners = new Map<string, Set<(queue: HardwareSaveQueue) => void>>();
const publishSave = (projectId: string, queue: HardwareSaveQueue) => {
    saveListeners.get(projectId)?.forEach(listener => listener(queue));
};

export const EmbeddedHardwareSection = () => {
    const { currentProject } = useProjectStore();
    // 案件を切り替えたら下書きも切り替える。前の案件の保存はその案件へだけ送る。
    return <EmbeddedHardwareEditor key={currentProject?.id ?? 'none'} project={currentProject} />;
};

function EmbeddedHardwareEditor({ project }: { project: Project | null }) {
    const projectId = project?.id ?? '';
    const [items, setItems] = useState<HardwareItem[]>(() =>
        saveQueues.get(projectId)?.draft ?? hardwareItems(project?.settings)
    );
    const [saving, setSaving] = useState(() => saveQueues.has(projectId));
    const draftItems = useRef(items);
    const savedItems = useRef(saveQueues.get(projectId)?.saved ?? items);
    const mounted = useRef(true);

    useEffect(() => {
        mounted.current = true;
        if (!projectId) return () => { mounted.current = false; };
        const onSave = (queue: HardwareSaveQueue) => {
            if (!mounted.current) return;
            const busy = queue.pending > 0;
            const next = busy ? queue.draft : queue.saved;
            draftItems.current = next;
            savedItems.current = queue.saved;
            setItems(next);
            setSaving(busy);
            const state = useProjectStore.getState();
            const activeProject = state.currentProject;
            // 古い画面の応答で、移動後の案件や再マウント後の下書きを置き換えない。
            if (!busy && queue.hasSaved && activeProject?.id === projectId) {
                state.setProject({
                    ...activeProject,
                    settings: { ...activeProject.settings, embedded_hardware: queue.saved },
                });
                // 印はサーバーが立てる。最後の保存の後に読み直す。
                void state.refreshProjectStatus();
            }
        };
        const listeners = saveListeners.get(projectId) ?? new Set();
        listeners.add(onSave);
        saveListeners.set(projectId, listeners);
        const activeQueue = saveQueues.get(projectId);
        if (activeQueue) onSave(activeQueue);
        return () => {
            mounted.current = false;
            listeners.delete(onSave);
            if (listeners.size === 0) saveListeners.delete(projectId);
        };
    }, [projectId]);

    useEffect(() => {
        // 保存中に状態の再取得が届いても、後続の入力を古い保存値で消さない。
        if (saveQueues.has(projectId)) return;
        const next = hardwareItems(project?.settings);
        draftItems.current = next;
        savedItems.current = next;
        setItems(next);
    }, [projectId, project?.settings]);

    const handleChange = (index: number, value: number) => {
        if (!projectId) return;

        const queue = saveQueues.get(projectId) ?? {
            draft: draftItems.current,
            saved: savedItems.current,
            // 表示用のゼロ補完前の配列を比較する。別タブの保存はこのキューからは見えない。
            expected: (project?.settings?.embedded_hardware as HardwareItem[] | undefined) ?? null,
            pending: 0,
            hasSaved: false,
            tail: Promise.resolve(),
        };
        const updated = queue.draft.map((item, i) =>
            i === index ? { ...item, quantity: value } : item
        );
        queue.draft = updated;
        queue.pending += 1;
        saveQueues.set(projectId, queue);
        publishSave(projectId, queue);

        // 設定の配列を保存するので、前の保存が後から新しい数量を上書きしないよう順番を守る。
        queue.tail = queue.tail.then(async () => {
            try {
                // API は settings のキーごとにマージする。別の設定の古い写しを送らない。
                await projectsApi.update(projectId, {
                    settings: { embedded_hardware: updated },
                    expected_embedded_hardware: queue.expected,
                });
                queue.expected = updated;
                queue.saved = updated;
                queue.hasSaved = true;
            } catch (e) {
                notifyApiError(e, { fallback: '金物手間の保存に失敗しました' });
            } finally {
                queue.pending -= 1;
                if (queue.pending === 0) {
                    // 失敗した入力を保存済みの数量として表示しない。
                    saveQueues.delete(projectId);
                    publishSave(projectId, queue);
                }
            }
        });
    };

    return (
        <div className="p-4 border-b border-border">
            <h4 className="text-xs text-gray-400 uppercase tracking-wider mb-3">
                打込み金物手間
            </h4>
            <div className="space-y-2">
                {items.map((item, i) => (
                    <div key={item.type} className="flex items-center justify-between gap-2">
                        <span className="text-sm text-gray-300 flex-1">{item.type}</span>
                        <CommitField
                            kind="integer"
                            emptyAs="revert"
                            min={0}
                            label={item.type}
                            aria-label={`${item.type}の数量`}
                            value={item.quantity}
                            disabled={!project}
                            onCommit={(value) => handleChange(i, value as number)}
                            className="w-20 px-2 py-1 text-right text-sm bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                        />
                        <span className="text-xs text-gray-500 w-8">箇所</span>
                    </div>
                ))}
            </div>
            {saving && <p role="status" className="mt-2 text-xs text-gray-400">保存中…</p>}
        </div>
    );
}
