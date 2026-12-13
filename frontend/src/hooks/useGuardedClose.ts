import { useCallback, useEffect } from 'react';
import { useEscapeToClose } from './useEscapeToClose';

/** ボタンと Escape で同じ未保存チェックを行う。保存成功時は呼出元が直接閉じる。 */
export function useGuardedClose(onClose: () => void, { dirty, busy }: { dirty: boolean; busy: boolean }) {
    const close = useCallback(() => {
        if (busy || (dirty && !window.confirm('保存していない入力があります。破棄して閉じますか？'))) return;
        onClose();
    }, [busy, dirty, onClose]);
    useEscapeToClose(close, !busy);
    useEffect(() => {
        if (!dirty && !busy) return;
        const warn = (event: BeforeUnloadEvent) => {
            event.preventDefault();
            event.returnValue = '';
        };
        window.addEventListener('beforeunload', warn);
        return () => window.removeEventListener('beforeunload', warn);
    }, [dirty, busy]);
    return close;
}
