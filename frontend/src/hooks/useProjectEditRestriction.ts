import { useState } from 'react';
import { useAuthStore } from '@/store/useAuthStore';

/** 編集の最終判定はサーバー。既存の認証情報が届くまでは変更を受け付けない。 */
export function projectEditRestriction(role: string | undefined, loading: boolean): string | null {
    if (loading) return '編集権限を確認中です。';
    switch (role?.toLowerCase()) {
        case 'owner':
        case 'admin':
        case 'member':
            return null;
        case 'viewer':
            return '閲覧者のため変更できません。入力や保存は編集権限のある方に依頼してください。';
        default:
            return '編集権限を確認できません。画面を再読み込みしてください。';
    }
}

export function useProjectEditRestriction() {
    const roleReason = useAuthStore(state => projectEditRestriction(state.user?.role, state.isLoading));
    // 開いた後で権限が変わり403になった場合も、書きかけを残して再送を防ぐ。
    const [denied, setDenied] = useState(false);
    const restriction = denied ? '編集が許可されませんでした。権限を確認してから画面を開き直してください。' : roleReason;
    return { restriction, denyEdit: () => setDenied(true) };
}
