/**
 * AI の費用の上限で止めた取込の続き（2026-11-25・W2-b）
 *
 * 上限を 1 回分増やして、止めた頁だけを読み取る。押せるのは会社の管理者だけ（権限の判定はサーバ。ここは案内）。
 * 部材 0 件の案内・サイドバーの「次にすること」・部材がある案件の目印の 3 か所で同じ物を使う。
 */
'use client';

import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { notifyApiError } from '@/constants/errorMessages';
import { batchImportApi } from '@/services/api';
import { importTaskWatcher } from '@/services/importTaskWatcher';
import { useAuthStore } from '@/store/useAuthStore';
import { useProjectStore } from '@/store/useProjectStore';

const ADMIN_ROLES = new Set(['owner', 'admin']);

export const ContinueStoppedImport: React.FC<{
    projectId: string; taskId: string; label: string; primary?: boolean; testId?: string;
    /** 続けずに頁を選び直す時に開く図面 */
    drawingId?: string;
}> = ({ projectId, taskId, label, primary = false, testId, drawingId }) => {
    const role = useAuthStore(s => s.user?.role);
    const checkAuth = useAuthStore(s => s.checkAuth);
    // 案件の画面を開き直した時は、役割がまだ読まれていない。読めるまでは押せる形にする（断るのはサーバ）
    useEffect(() => { if (!role) void checkAuth(); }, [role, checkAuth]);
    const openImportWizard = useProjectStore(s => s.openImportWizard);
    const currentFloorId = useProjectStore(s => s.currentFloorId);
    const running = useProjectStore(s => !!s.activeImportTask
        && s.activeImportTask.status !== 'COMPLETED' && s.activeImportTask.status !== 'FAILED');
    const [starting, setStarting] = useState(false);
    const allowed = !role || ADMIN_ROLES.has(role);

    const start = async () => {
        if (starting || running) return;
        setStarting(true);
        const toastId = toast.loading('止めた頁の読み取りを始めています…');
        try {
            const res = await batchImportApi.continueStopped(projectId, taskId);
            importTaskWatcher.start({ taskId: res.task_id, projectId, floorId: currentFloorId, toastId });
        } catch (e) {
            notifyApiError(e, { id: toastId });
        } finally {
            setStarting(false);
            useProjectStore.getState().bumpReadiness();
        }
    };

    return (
        <>
            <button type="button" data-testid={testId} onClick={start} disabled={!allowed || starting || running}
                className={primary
                    ? 'mt-2 w-full rounded bg-blue-600 px-4 py-2.5 text-left text-sm font-bold text-white hover:bg-blue-500 disabled:cursor-not-allowed disabled:opacity-50'
                    : 'mt-1 w-full rounded border border-amber-600 px-3 py-1.5 text-left text-xs text-amber-100 hover:bg-amber-900/40 disabled:cursor-not-allowed disabled:opacity-50'}>
                {label} ▶
            </button>
            {!allowed && (
                <p className="mt-1 text-xs leading-snug text-amber-200">会社の管理者に、この案件を開いて続けるよう頼んでください。</p>
            )}
            {drawingId && (
                <button type="button" onClick={() => openImportWizard(drawingId)}
                    className="mt-1 block text-xs text-blue-200 underline decoration-dotted hover:text-blue-100">
                    読み取る頁を選び直す
                </button>
            )}
        </>
    );
};
