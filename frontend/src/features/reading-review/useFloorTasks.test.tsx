/**
 * 階ごとの「処理中」（2026-11-11）
 *
 * 固定する仕様:
 *   - 処理が走っている間は、その階が処理中になり、終わると外れる（失敗で終わっても外れる）
 *   - 同じ階で前の処理が走っている間は、次の処理を始めない（描き直しを待たずに二度呼ばれても、1 回しか走らせない）
 *   - 階が違えば、互いに止めない
 */
import { act, renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useFloorTasks } from './useFloorTasks';

function deferred() {
    let resolve!: () => void;
    let reject!: (error: unknown) => void;
    const promise = new Promise<void>((yes, no) => { resolve = yes; reject = no; });
    return { promise, resolve, reject };
}

describe('階ごとの処理中', () => {
    it('処理が走っている間は、その階が処理中になり、終わると外れる', async () => {
        const { result } = renderHook(() => useFloorTasks());
        expect(result.current.busyFloors.size).toBe(0);
        const work = deferred();
        let done!: Promise<boolean>;
        act(() => { done = result.current.run('f1', () => work.promise); });
        expect(result.current.busyFloors.has('f1')).toBe(true);
        expect(result.current.busyFloors.has('f2')).toBe(false);

        await act(async () => { work.resolve(); await done; });
        expect(result.current.busyFloors.size).toBe(0);
        await expect(done).resolves.toBe(true);
    });

    it('同じ階で前の処理が走っている間は、次の処理を始めない（描き直しを待たずに二度呼ばれても）', async () => {
        const { result } = renderHook(() => useFloorTasks());
        const first = deferred();
        const second = vi.fn(async () => undefined);
        // 同じ描画で受け取った run を、続けて 2 回呼ぶ（処理中の表示に変わる前の二度押し）
        const run = result.current.run;
        let started!: Promise<boolean>;
        let refused!: Promise<boolean>;
        act(() => {
            started = run('f1', () => first.promise);
            refused = run('f1', second);
        });
        await expect(refused).resolves.toBe(false);
        expect(second).not.toHaveBeenCalled();
        expect(result.current.busyFloors.has('f1')).toBe(true);

        // 断った呼び出しが、走っている処理の印を外さない
        await act(async () => { await refused; });
        expect(result.current.busyFloors.has('f1')).toBe(true);
        let third!: Promise<boolean>;
        act(() => { third = result.current.run('f1', second); });
        await expect(third).resolves.toBe(false);
        expect(second).not.toHaveBeenCalled();

        // 前の処理が終わった後は、また走らせられる
        await act(async () => { first.resolve(); await started; });
        expect(result.current.busyFloors.size).toBe(0);
        await act(async () => { await result.current.run('f1', second); });
        expect(second).toHaveBeenCalledTimes(1);
    });

    it('階が違えば、互いに止めない（階ごとに持つ）', async () => {
        const { result } = renderHook(() => useFloorTasks());
        const first = deferred();
        const second = deferred();
        let onFirst!: Promise<boolean>;
        let onSecond!: Promise<boolean>;
        act(() => {
            onFirst = result.current.run('f1', () => first.promise);
            onSecond = result.current.run('f2', () => second.promise);
        });
        expect(Array.from(result.current.busyFloors).sort()).toEqual(['f1', 'f2']);

        // 片方が終わっても、もう片方は処理中のまま
        await act(async () => { second.resolve(); await onSecond; });
        expect(Array.from(result.current.busyFloors)).toEqual(['f1']);
        await act(async () => { first.resolve(); await onFirst; });
        expect(result.current.busyFloors.size).toBe(0);
    });

    it('処理が失敗で終わっても、処理中は外れる（次の処理を始められる）', async () => {
        const { result } = renderHook(() => useFloorTasks());
        const work = deferred();
        let failed!: Promise<boolean>;
        act(() => { failed = result.current.run('f1', () => work.promise); });
        expect(result.current.busyFloors.has('f1')).toBe(true);

        await act(async () => {
            work.reject(new Error('失敗'));
            await failed.catch(() => undefined);
        });
        await expect(failed).rejects.toThrow('失敗');
        expect(result.current.busyFloors.size).toBe(0);

        const next = vi.fn(async () => undefined);
        await act(async () => { await result.current.run('f1', next); });
        expect(next).toHaveBeenCalledTimes(1);
    });

    it('画面が作り直されない限り、run は同じもの（帯へ渡しても、帯を描き直させない）', () => {
        const { result, rerender } = renderHook(() => useFloorTasks());
        const run = result.current.run;
        rerender();
        expect(result.current.run).toBe(run);
    });
});
