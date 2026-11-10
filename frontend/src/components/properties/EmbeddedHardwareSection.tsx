'use client';

import { notifyApiError } from '@/constants/errorMessages';
import React, { useState, useEffect } from 'react';
import { useProjectStore, Project } from '@/store/useProjectStore';
import { projectsApi } from '@/services/api';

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

export const EmbeddedHardwareSection = () => {
    const { currentProject, setProject, refreshProjectStatus } = useProjectStore();
    const [items, setItems] = useState<HardwareItem[]>([]);

    useEffect(() => {
        if (!currentProject?.settings) {
            setItems(HARDWARE_TYPES.map(h => ({ type: h.type, quantity: 0, unit: '箇所' })));
            return;
        }
        const saved = (currentProject.settings.embedded_hardware as HardwareItem[] | undefined) || [];
        const merged = HARDWARE_TYPES.map(h => {
            const found = saved.find(s => s.type === h.type);
            return found || { type: h.type, quantity: 0, unit: '箇所' };
        });
        setItems(merged);
    }, [currentProject?.id, currentProject?.settings]);

    const handleChange = async (index: number, value: number) => {
        if (!currentProject) return;

        const updated = items.map((item, i) =>
            i === index ? { ...item, quantity: value } : item
        );
        setItems(updated);

        const newSettings = {
            ...(currentProject.settings || {}),
            embedded_hardware: updated,
        };

        try {
            await projectsApi.update(currentProject.id, { settings: newSettings });
            setProject({
                ...currentProject,
                settings: newSettings,
            } as Project);
            // 打込み金物は数量の入力（要再計算の対象）。印はサーバーが立てるので読み直してすぐ出す
            void refreshProjectStatus();
        } catch (e) {
            notifyApiError(e, { fallback: '金物手間の保存に失敗しました' });
        }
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
                        <input
                            type="number"
                            min="0"
                            value={item.quantity}
                            onChange={(e) => handleChange(i, parseInt(e.target.value) || 0)}
                            className="w-20 px-2 py-1 text-right text-sm bg-zinc-800 border border-zinc-600 rounded focus:border-blue-500 focus:outline-none"
                        />
                        <span className="text-xs text-gray-500 w-8">箇所</span>
                    </div>
                ))}
            </div>
        </div>
    );
};
