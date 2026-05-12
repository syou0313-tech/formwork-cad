'use client';

import React, { useRef } from 'react';
import { toast } from 'sonner';
import { useProjectStore } from '@/store/useProjectStore';
import { projectsApi } from '@/services/api';

export const ImportButton = () => {
    const fileInputRef = useRef<HTMLInputElement>(null);
    const { currentProject, currentFloorId, fetchProject } = useProjectStore();
    const [isUploading, setIsUploading] = React.useState(false);

    const handleFileChange = async (event: React.ChangeEvent<HTMLInputElement>) => {
        const file = event.target.files?.[0];
        if (!file || !currentProject || !currentFloorId) return;

        setIsUploading(true);

        const promise = (async () => {
            const res = await projectsApi.importDxf(currentProject.id, currentFloorId, file);
            await fetchProject(currentProject.id);
            return res;
        })();

        toast.promise(promise, {
            loading: 'DXFファイルを解析・インポート中...',
            success: (res) => `インポート完了: ${res.count} 部材を追加しました`,
            error: (err) => `インポート失敗: ${err.message || '不明なエラー'}`,
        });

        try {
            await promise;
        } catch (error) {
            console.error('Import failed:', error);
        } finally {
            setIsUploading(false);
            if (fileInputRef.current) fileInputRef.current.value = '';
        }
    };

    return (
        <>
            <input
                id="dxf-import-input"
                type="file"
                ref={fileInputRef}
                onChange={handleFileChange}
                accept=".dxf"
                title="DXFファイルを選択"
                className="hidden"
            />
            <button
                onClick={() => fileInputRef.current?.click()}
                disabled={isUploading}
                aria-label="DXFファイルをインポート"
                className="bg-blue-900/50 hover:bg-blue-900 text-blue-200 px-2 py-1 rounded text-xs no-underline flex items-center gap-1 disabled:opacity-50"
                title="JWW/DXFインポート"
            >
                {isUploading ? '⏳ インポート中...' : '📥 DXFインポート'}
            </button>
        </>
    );
};
