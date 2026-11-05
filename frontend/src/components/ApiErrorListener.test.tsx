import React from 'react';
import { render } from '@testing-library/react';
import { AxiosError, CanceledError } from 'axios';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ error: vi.fn() }));
vi.mock('sonner', () => ({ toast: { error: mocks.error, dismiss: vi.fn() } }));

import { ApiErrorListener } from './ApiErrorListener';

function reject(reason: unknown) {
    const event = new Event('unhandledrejection') as Event & { reason?: unknown };
    event.reason = reason;
    window.dispatchEvent(event);
}

const axiosError = (status: number, data: unknown) => new AxiosError(
    `Request failed with status code ${status}`, 'ERR_BAD_REQUEST', undefined, undefined,
    { status, statusText: '', headers: {}, config: {} as never, data },
);

describe('ApiErrorListener', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        vi.spyOn(console, 'error').mockImplementation(() => {});
    });

    it('catch の無い axios エラーを日本語 1 件で伝える', () => {
        render(<ApiErrorListener />);
        reject(axiosError(409, { error: { message: '別の操作と重なりました' } }));
        expect(mocks.error).toHaveBeenCalledTimes(1);
        expect(mocks.error).toHaveBeenCalledWith('別の操作と重なりました', { id: '別の操作と重なりました' });
    });

    it('英語の本文は日本語へ置き換える', () => {
        render(<ApiErrorListener />);
        reject(axiosError(500, { detail: 'Internal Server Error' }));
        expect(mocks.error.mock.calls[0][0]).toContain('予期しないエラー');
    });

    it('401・中止・axios 以外は通知しない', () => {
        render(<ApiErrorListener />);
        reject(axiosError(401, { error: { message: '認証が必要です' } }));
        reject(new CanceledError('canceled'));
        reject(new Error('描画の失敗'));
        reject('文字列');
        expect(mocks.error).not.toHaveBeenCalled();
    });

    it('外すと購読をやめる', () => {
        const { unmount } = render(<ApiErrorListener />);
        unmount();
        reject(axiosError(409, { error: { message: '重なりました' } }));
        expect(mocks.error).not.toHaveBeenCalled();
    });
});
