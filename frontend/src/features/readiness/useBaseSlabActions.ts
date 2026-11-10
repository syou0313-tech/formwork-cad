/**
 * 底盤の提案の 1 クリック（2026-11-11）
 *
 * 底盤・土間など地面に直接打つ床板は底面の型枠が要らない。どれが底盤かは部材のデータだけでは
 * 決まらないので、積算準備が候補を出し、人が図面で確かめて選ぶ（自動では変えない）。
 * 選んだ部材には既存の「底面型枠：計上しない」（bottom_face_policy='exclude'）を付ける。
 * 書き込みは階ごとの一括変更（ストアの applyBottomFacePolicy）。積算準備のチップ・次の一手・
 * 読取確認の画面が同じこのフックを使い、知らせの文言を揃える。
 */
'use client';

import { useCallback, useRef, useState } from 'react';
import { toast } from 'sonner';
import { useProjectStore, type BottomFacePolicyResult, type BottomFacePolicyTarget } from '@/store/useProjectStore';

export const BASE_SLAB_ACTION_LABEL = '底盤として扱う（底面型枠を計上しない）';

export function useBaseSlabActions() {
    const applyBottomFacePolicy = useProjectStore(s => s.applyBottomFacePolicy);
    const approved = useProjectStore(s => s.currentProject?.settings?.status === 'approved');
    const [busy, setBusy] = useState(false);
    const running = useRef(false);

    const markAsBaseSlab = useCallback(async (targets: BottomFacePolicyTarget[]): Promise<BottomFacePolicyResult | null> => {
        if (running.current || targets.length === 0) return null;
        running.current = true;
        setBusy(true);
        try {
            const result = await applyBottomFacePolicy(targets, 'exclude');
            if (result.updated > 0) {
                toast.success(`${result.updated} 件を底盤として扱います（底面型枠を計上しません）。次の積算から反映されます`);
            }
            if (result.skipped > 0) {
                toast.warning(`${result.skipped} 件はロック中などのため変更していません`);
            }
            return result;
        } finally {
            running.current = false;
            setBusy(false);
        }
    }, [applyBottomFacePolicy]);

    return { markAsBaseSlab, busy, approved };
}
