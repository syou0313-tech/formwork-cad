/**
 * 案件の型枠の区分の一覧を 1 回だけ読んで共有する（2026-11-11）
 *
 * 固定する仕様:
 *   - 同じ案件の一覧は 1 回だけ読む（部材の編集の画面がいくつあっても）。案件が変わったら読み直す
 *   - 「型枠の区分と範囲」の画面が保存した一覧（shareFaceClasses）がすぐ見える
 *   - 先に始めた読み込みの応答で、後から届いた保存の結果を戻さない
 *   - 読めなかった時は失敗と分かり、やり直せる
 */
import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));
vi.mock('@/services/api', () => ({ faceClassesApi: { get: mocks.get } }));

import { shareFaceClasses, useFaceClasses, useFaceClassesStore } from './useFaceClasses';

const entry = (code: string, name: string, builtin = false) => ({
    code, name, total: 'conventional' as const, builtin, members: { side: 0, bottom: 0, trashed: 0 }, rules: 0,
});
const BUILTIN = [entry('NORMAL', '普通型枠', true), entry('EXPOSED', '打放型枠', true)];
const WITH_DECK = [...BUILTIN, entry('FERRO_DECK', 'フェローデッキ')];
const codes = (classes: Array<{ code: string }>) => classes.map(item => item.code);

beforeEach(() => {
    vi.clearAllMocks();
    useFaceClassesStore.setState({ projectId: null, status: 'idle', classes: [] });
    mocks.get.mockResolvedValue({ classes: BUILTIN });
});

describe('useFaceClasses', () => {
    it('案件が分からない間は何も読まない', () => {
        const { result } = renderHook(() => useFaceClasses(undefined));
        expect(result.current).toMatchObject({ classes: [], status: 'idle' });
        expect(mocks.get).not.toHaveBeenCalled();
    });

    it('同じ案件の一覧は 1 回だけ読み、使う画面どうしで共有する', async () => {
        const first = renderHook(() => useFaceClasses('p1'));
        const second = renderHook(() => useFaceClasses('p1'));
        expect(first.result.current.status).toBe('loading');
        await waitFor(() => expect(first.result.current.status).toBe('ready'));
        expect(codes(second.result.current.classes)).toEqual(['NORMAL', 'EXPOSED']);

        const third = renderHook(() => useFaceClasses('p1'));
        expect(third.result.current.status).toBe('ready');
        expect(mocks.get).toHaveBeenCalledTimes(1);
        expect(mocks.get).toHaveBeenCalledWith('p1');
    });

    it('案件が変わったら読み直す。前の案件の一覧は見せない', async () => {
        const { result, rerender } = renderHook(({ id }) => useFaceClasses(id), { initialProps: { id: 'p1' } });
        await waitFor(() => expect(result.current.status).toBe('ready'));

        mocks.get.mockResolvedValue({ classes: WITH_DECK });
        rerender({ id: 'p2' });
        expect(result.current.classes).toEqual([]);
        await waitFor(() => expect(result.current.status).toBe('ready'));
        expect(codes(result.current.classes)).toEqual(['NORMAL', 'EXPOSED', 'FERRO_DECK']);
        expect(mocks.get).toHaveBeenLastCalledWith('p2');
    });

    it('画面が保存した一覧は、読み直さなくてもすぐ見える', async () => {
        const { result } = renderHook(() => useFaceClasses('p1'));
        await waitFor(() => expect(result.current.status).toBe('ready'));
        act(() => shareFaceClasses('p1', { classes: WITH_DECK }));
        expect(codes(result.current.classes)).toEqual(['NORMAL', 'EXPOSED', 'FERRO_DECK']);
        expect(mocks.get).toHaveBeenCalledTimes(1);
    });

    it('先に始めた読み込みの応答で、後から届いた保存の結果を戻さない', async () => {
        let resolve: (value: unknown) => void = () => undefined;
        mocks.get.mockReturnValue(new Promise(done => { resolve = done; }));
        const { result } = renderHook(() => useFaceClasses('p1'));
        expect(result.current.status).toBe('loading');

        act(() => shareFaceClasses('p1', { classes: WITH_DECK }));
        await act(async () => { resolve({ classes: BUILTIN }); });
        expect(result.current.status).toBe('ready');
        expect(codes(result.current.classes)).toEqual(['NORMAL', 'EXPOSED', 'FERRO_DECK']);
    });

    it('別の案件の一覧を見ている最中に遅れて届いた結果は捨てる', async () => {
        const { result } = renderHook(() => useFaceClasses('p2'));
        await waitFor(() => expect(result.current.status).toBe('ready'));
        act(() => shareFaceClasses('p1', { classes: WITH_DECK }));
        expect(useFaceClassesStore.getState().projectId).toBe('p2');
        expect(codes(result.current.classes)).toEqual(['NORMAL', 'EXPOSED']);
    });

    it('読めなかった時は失敗と分かり、やり直せる。使う画面を開き直した時にももう一度読む', async () => {
        mocks.get.mockRejectedValueOnce(new Error('offline'));
        const { result, unmount } = renderHook(() => useFaceClasses('p1'));
        await waitFor(() => expect(result.current.status).toBe('failed'));
        expect(result.current.classes).toEqual([]);

        mocks.get.mockRejectedValueOnce(new Error('offline'));
        act(() => result.current.reload());
        await waitFor(() => expect(mocks.get).toHaveBeenCalledTimes(2));
        await waitFor(() => expect(result.current.status).toBe('failed'));

        unmount();
        const reopened = renderHook(() => useFaceClasses('p1'));
        await waitFor(() => expect(reopened.result.current.status).toBe('ready'));
        expect(mocks.get).toHaveBeenCalledTimes(3);
    });
});
