/**
 * 底盤の提案の 1 クリック（2026-11-11）
 *
 * 底盤・土間など地面に直接打つ床板は底面の型枠が要らない。どれが底盤かは部材のデータだけでは
 * 決まらないので、積算準備が候補を出し、人が図面で確かめて選ぶ（自動では変えない）。
 * 選んだ部材には「底盤」（bottom_face_policy='base'）を付ける。底面の型枠を計上せず、区分の順序で基礎として
 * 先に計る（2026-11-12。基準 第4編第1章第2節(1)4) 底盤は基礎・壁式構造の壁は「基礎上面から」）。
 * 「計上しない」（'exclude'）は底面を外すだけで順序は床板のまま（土間など）なので、底盤には使わない。
 * 床板と確かめた部材は「計上する」（'include'）を付けて候補から外せる（数量は自動と同じ）。
 * 書き込みは階ごとの一括変更（ストアの applyBottomFacePolicy）。積算準備のチップ・次の一手・
 * 読取確認の画面が同じこのフックを使い、知らせの文言を揃える。
 */
'use client';

import { useCallback, useRef, useState } from 'react';
import { toast } from 'sonner';
import { useProjectStore, type BottomFacePolicyResult, type BottomFacePolicyTarget } from '@/store/useProjectStore';

export const BASE_SLAB_ACTION_LABEL = '底盤として扱う（基礎として先に計る・底面型枠を計上しない）';
export const SLAB_ACTION_LABEL = '床板として扱う（底面型枠を計上する）';
/** 土間など地面に打つ床（底盤ではない）。底面の型枠を計上せず、順序は床板のまま（壁式構造の壁が貫く）・2026-11-12 */
export const GROUND_SLAB_ACTION_LABEL = '土間として扱う（底面型枠を計上しない）';

export function useBaseSlabActions() {
    const applyBottomFacePolicy = useProjectStore(s => s.applyBottomFacePolicy);
    const approved = useProjectStore(s => s.currentProject?.settings?.status === 'approved');
    const [busy, setBusy] = useState(false);
    const running = useRef(false);

    const apply = useCallback(async (
        targets: BottomFacePolicyTarget[], policy: 'base' | 'include' | 'exclude',
    ): Promise<BottomFacePolicyResult | null> => {
        if (running.current || targets.length === 0) return null;
        running.current = true;
        setBusy(true);
        try {
            const result = await applyBottomFacePolicy(targets, policy);
            if (result.updated > 0) {
                toast.success(policy === 'base'
                    ? `${result.updated} 件を底盤として扱います（基礎として先に計り、底面型枠を計上しません）。次の積算から反映されます`
                    : policy === 'exclude'
                        ? `${result.updated} 件を土間として扱います（底面型枠を計上しません）。次の積算から反映されます`
                        : `${result.updated} 件を床板として扱います（底面型枠を計上します）。底盤の候補から外しました`);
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

    const markAsBaseSlab = useCallback(
        (targets: BottomFacePolicyTarget[]) => apply(targets, 'base'), [apply]);
    /** 床板と確かめた部材に「計上する」を付ける（底盤の候補から外す。数量は自動と同じ） */
    const markAsSlab = useCallback(
        (targets: BottomFacePolicyTarget[]) => apply(targets, 'include'), [apply]);
    /** 土間など地面に打つ床に「計上しない」を付ける（底盤ではないので順序は床板のまま） */
    const markAsGroundSlab = useCallback(
        (targets: BottomFacePolicyTarget[]) => apply(targets, 'exclude'), [apply]);

    return { markAsBaseSlab, markAsSlab, markAsGroundSlab, busy, approved };
}
