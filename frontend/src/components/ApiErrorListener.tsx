'use client';

import { useEffect } from 'react';
import axios from 'axios';
import { notifyApiError } from '@/constants/errorMessages';

/**
 * catch の無い API 呼び出しの失敗を 1 件通知する。
 * 共通処理の全体通知をやめたので、ここが最後の受け皿になる。
 * 401 は共通処理が案内し、axios 以外の例外はここでは扱わない。
 */
export function ApiErrorListener() {
    useEffect(() => {
        const onRejection = (event: PromiseRejectionEvent) => {
            const { reason } = event;
            if (!axios.isAxiosError(reason) || axios.isCancel(reason)) return;
            if (reason.response?.status === 401) return;
            notifyApiError(reason);
        };
        window.addEventListener('unhandledrejection', onRejection);
        return () => window.removeEventListener('unhandledrejection', onRejection);
    }, []);
    return null;
}
