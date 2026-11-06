'use client';

import { useProjectStore } from '@/store/useProjectStore';

/**
 * 保存の状態の表示。編集はセルとパネルごとに自動で保存されるので、押すボタンはない。
 * 失敗や確認待ちの間に緑のままにしない。
 */
export function SaveStatusIndicator() {
    const pending = useProjectStore(s => s.hasPendingSaves);
    const failure = useProjectStore(s => s.lastSaveError);
    const waiting = useProjectStore(s => s.memberConflicts.length > 0);

    let dot = 'bg-green-500';
    let text = '自動保存';
    let title = '編集内容は変更のたびに自動でサーバへ保存されます';
    if (pending) {
        dot = 'bg-amber-400 animate-pulse';
        text = '保存中…';
        title = 'まだ保存が終わっていません。この間にタブを閉じると入力が失われます';
    } else if (waiting) {
        dot = 'bg-amber-400';
        text = '確認待ち';
        title = '他の人の変更と重なった保存があります。確認画面で選んでください';
    } else if (failure) {
        dot = 'bg-red-500';
        text = '保存できませんでした';
        title = `直前の保存に失敗しました。画面は保存値へ戻しています。${failure}`;
    }
    return (
        <div
            className="px-2 py-1.5 text-xs text-muted-foreground flex items-center gap-1.5 whitespace-nowrap"
            title={title}
            role="status"
            data-save-status={pending ? 'pending' : waiting ? 'waiting' : failure ? 'failed' : 'saved'}
        >
            <span className={`w-2 h-2 rounded-full inline-block ${dot}`} aria-hidden="true" />
            {text}
        </div>
    );
}
