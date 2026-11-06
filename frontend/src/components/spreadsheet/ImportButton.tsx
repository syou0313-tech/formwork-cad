'use client';

import React, { useRef, useState } from 'react';
import { toast } from 'sonner';
import { useProjectStore } from '@/store/useProjectStore';
import { projectsApi } from '@/services/api';
import { notifyApiError } from '@/constants/errorMessages';
import {
    DXF_FILE_ACCEPT,
    drawingFileKind,
    drawingFileValidationError,
    dxfEmptyImportMessage,
    dxfImportUnitWarning,
    dxfHeightMissingMessage,
    DXF_REFRESH_FAILED_MESSAGE,
} from '@/lib/drawing-file-formats';

type ImportStage = 'idle' | 'uploading' | 'parsing' | 'saving' | 'done';

const STAGE_LABELS: Record<ImportStage, string> = {
    idle: '',
    uploading: 'アップロード中...',
    parsing: '解析中...',
    saving: '保存中...',
    done: '完了',
};

const STAGE_PERCENT: Record<ImportStage, number> = {
    idle: 0,
    uploading: 20,
    parsing: 60,
    saving: 90,
    done: 100,
};

export const ImportButton = () => {
    const fileInputRef = useRef<HTMLInputElement>(null);
    const { currentProject, currentFloorId, fetchProject } = useProjectStore();
    const [stage, setStage] = useState<ImportStage>('idle');
    const [fileName, setFileName] = useState('');

    const isUploading = stage !== 'idle';

    const handleFileChange = async (event: React.ChangeEvent<HTMLInputElement>) => {
        const file = event.target.files?.[0];
        // 同じファイルを失敗後すぐ選び直せるよう、参照を退避してinputを空にする。
        event.currentTarget.value = '';
        if (!file) return;
        if (!currentProject || !currentFloorId) {
            toast.error('プロジェクトまたはDXFの取込先となる階を選択してください');
            return;
        }
        const validationError = drawingFileValidationError(file);
        if (validationError) {
            toast.error(validationError);
            return;
        }
        if (drawingFileKind(file.name) !== 'dxf') {
            toast.error('このボタンではDXFファイルを選択してください');
            return;
        }

        setFileName(file.name);
        setStage('uploading');

        try {
            setStage('parsing');
            const res = await projectsApi.importDxf(currentProject.id, currentFloorId, file);
            if (Number(res.count ?? 0) === 0) {
                toast.error(dxfEmptyImportMessage(res));
                return;
            }
            setStage('saving');
            const unitWarning = dxfImportUnitWarning(res);
            if (unitWarning) toast.warning(unitWarning, { duration: 12000 });
            const heightMissing = dxfHeightMissingMessage(res);
            if (heightMissing) toast.warning(heightMissing, { duration: 15000 });
            const refreshed = await fetchProject(
                currentProject.id,
                { onlyIfCurrent: true },
            );
            if (!refreshed) {
                toast.warning(DXF_REFRESH_FAILED_MESSAGE, { duration: 12000 });
                return;
            }
            setStage('done');
            toast.success(`インポート完了: ${res.count} 部材を追加しました`);
        } catch (error: unknown) {
            notifyApiError(error, { prefix: 'インポート失敗: ' });
        } finally {
            setTimeout(() => {
                setStage('idle');
                setFileName('');
            }, 1500);
            if (fileInputRef.current) fileInputRef.current.value = '';
        }
    };

    return (
        <div className="relative">
            <input
                id="dxf-import-input"
                type="file"
                ref={fileInputRef}
                onChange={handleFileChange}
                accept={DXF_FILE_ACCEPT}
                title="DXFファイルを選択"
                className="hidden"
            />
            <button
                onClick={() => fileInputRef.current?.click()}
                disabled={isUploading}
                aria-label="DXFファイルをインポート"
                className="bg-blue-900/50 hover:bg-blue-900 text-blue-200 px-2 py-1 rounded text-xs no-underline flex items-center gap-1 disabled:opacity-50"
                title="DXFインポート（JWWのAI読取は「図面ファイル取込」から選択）"
            >
                {isUploading ? (
                    <span className="flex items-center gap-1">
                        <span className="animate-spin inline-block w-3 h-3 border border-blue-300 border-t-transparent rounded-full" />
                        {STAGE_LABELS[stage]}
                    </span>
                ) : '📥 DXFインポート'}
            </button>
            {isUploading && (
                <div className="absolute left-0 right-0 -bottom-3">
                    <div className="h-1 bg-blue-900/30 rounded-full overflow-hidden">
                        <div
                            className="h-full bg-blue-400 rounded-full transition-all duration-300"
                            style={{ width: `${STAGE_PERCENT[stage]}%` }}
                        />
                    </div>
                    {fileName && (
                        <div className="text-[9px] text-blue-300/60 mt-0.5 truncate max-w-[120px]">
                            {fileName}
                        </div>
                    )}
                </div>
            )}
        </div>
    );
};
