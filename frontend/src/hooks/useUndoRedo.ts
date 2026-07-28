/**
 * Undo/Redo キーボードショートカットフック
 * Ctrl+Z: Undo, Ctrl+Y / Ctrl+Shift+Z: Redo
 *
 * 2026-07-28 フェーズ2-3: DB 同期を実装。
 * 旧実装は画面の状態だけ戻り、サーバ（＝内訳書Excel・積算）は元のままだった。
 * 取り消し/やり直しで変わった部材フィールドを差分検出して保存に反映する。
 * 部材の追加・削除を含む履歴はサーバへ安全に再現できないため、
 * サーバの現状を再読込して画面と保存のズレを残さない（誤同期より整合を優先）。
 */
'use client';

import { useEffect, useCallback } from 'react';
import { useProjectStore } from '@/store/useProjectStore';
import { toast } from 'sonner';

// 同期対象のフィールド（サーバの PUT /members が受ける業務フィールド）
const SYNC_FIELDS = [
    'name', 'type', 'width', 'height', 'depth',
    'pos_x', 'pos_y', 'pos_z',
    'formwork_type', 'location_type',
] as const;

type AnyMember = Record<string, unknown> & { id: string };

function collectMembers(project: { floors?: Array<{ members?: AnyMember[] }> } | null | undefined): Map<string, AnyMember> {
    const map = new Map<string, AnyMember>();
    for (const f of project?.floors ?? []) {
        for (const m of f.members ?? []) map.set(m.id, m);
    }
    return map;
}

/** undo/redo を実行し、生じた差分をサーバへ同期する（HistoryControl と共用） */
export async function applyHistoryAndSync(apply: () => void, label: string) {
    const store = useProjectStore.getState();
    const projectId = store.currentProject?.id;
    const before = collectMembers(store.currentProject);

    apply();

    const afterState = useProjectStore.getState();
    const after = collectMembers(afterState.currentProject);
    toast.info(label, { duration: 1500 });

    if (!projectId) return;

    // 部材の追加・削除を含む履歴 → サーバ再現不能。サーバ状態へ再読込して整合を守る
    const structural =
        before.size !== after.size ||
        [...after.keys()].some(id => !before.has(id)) ||
        [...before.keys()].some(id => !after.has(id));
    if (structural) {
        toast.warning('部材の追加・削除を含む操作は取り消しを保存に反映できません。保存済みの状態を再読込しました', { duration: 6000 });
        await afterState.fetchProject(projectId);
        return;
    }

    // フィールド差分の収集
    const changed: Array<[string, Record<string, unknown>]> = [];
    for (const [id, am] of after) {
        const bm = before.get(id);
        if (!bm) continue;
        const diff: Record<string, unknown> = {};
        for (const f of SYNC_FIELDS) {
            if (am[f] !== bm[f]) diff[f] = am[f];
        }
        if (Object.keys(diff).length > 0) changed.push([id, diff]);
    }
    if (changed.length === 0) return;

    const { membersApi } = await import('@/services/api');
    const results = await Promise.all(
        changed.map(([id, diff]) => membersApi.update(id, diff).then(() => true).catch(() => false))
    );
    const ok = results.filter(Boolean).length;
    const failed = results.length - ok;
    if (failed > 0) {
        toast.error(`${failed} 件の保存に失敗しました（ロック中の部材の可能性）。再読込します`, { duration: 6000 });
        await afterState.fetchProject(projectId);
    } else {
        toast.success(`${ok} 件の変更を保存に反映しました`, { duration: 2000 });
    }
}

export function useUndoRedo() {
    // zundoのtemporal storeからundo/redo関数を取得
    const { undo, redo, pastStates, futureStates } = useProjectStore.temporal.getState();

    const canUndo = pastStates.length > 0;
    const canRedo = futureStates.length > 0;

    const handleUndo = useCallback(() => {
        if (canUndo) void applyHistoryAndSync(undo, '元に戻しました');
    }, [undo, canUndo]);

    const handleRedo = useCallback(() => {
        if (canRedo) void applyHistoryAndSync(redo, 'やり直しました');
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
