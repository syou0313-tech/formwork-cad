import { toast } from 'sonner';
import { Member, useProjectStore } from '@/store/useProjectStore';

/**
 * 図面上で動かした部材の位置を保存する。
 * false はストアが理由の通知と画面の巻き戻しを済ませているので、成功の通知だけを判定する。
 */
export async function persistMemberPosition(memberId: string, updates: Partial<Member>): Promise<boolean> {
    const saved = await useProjectStore.getState().updateMember(memberId, updates);
    if (saved) toast.success('位置を保存しました');
    return saved;
}
