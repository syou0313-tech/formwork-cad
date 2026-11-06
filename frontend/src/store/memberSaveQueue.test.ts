import { describe, expect, it, vi } from 'vitest';
import { createMemberSaveQueue, type SaveResult, type SentPayload } from './memberSaveQueue';

interface M { id: string; width?: number; depth?: number; height?: number; properties?: Record<string, unknown> }

/** 応答を手で返せる送信の模擬。到着の順を試験が決める */
function harness() {
    const calls: Array<{ id: string; payload: SentPayload; resolve: (m: M) => void; reject: (e: unknown) => void }> = [];
    const settled: Array<SaveResult<M>> = [];
    const pendingLog: boolean[] = [];
    const queue = createMemberSaveQueue<M>({
        send: (id, payload) => new Promise<M>((resolve, reject) => {
            calls.push({ id, payload, resolve, reject });
        }),
        settle: (_id, result) => { settled.push(result); },
        onPendingChange: pending => pendingLog.push(pending),
    });
    return { queue, calls, settled, pendingLog };
}
const tick = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };

describe('部材ごとの保存の順番待ち', () => {
    it('同じ部材は同時に 1 本。応答待ちの間の 5 回の入力は 2 回目の送信にまとまり、最新の値が残る', async () => {
        const { queue, calls } = harness();
        const base = { id: 'a', width: 1 };
        queue.enqueue('a', { width: 2 }, base);
        for (const width of [3, 4, 5, 6, 7]) queue.enqueue('a', { width }, base);
        expect(calls).toHaveLength(1);
        calls[0].resolve({ id: 'a', width: 2 });
        await tick();
        expect(calls).toHaveLength(2);
        expect(calls[1].payload.changes).toEqual({ width: 7 });
        calls[1].resolve({ id: 'a', width: 7 });
        await tick();
        expect(calls).toHaveLength(2);
        expect(queue.hasPending()).toBe(false);
    });

    it('見ていた値は基準から作り、前の応答で進む', async () => {
        const { queue, calls } = harness();
        queue.enqueue('a', { width: 2 }, { id: 'a', width: 1 });
        queue.enqueue('a', { width: 3 }, { id: 'a', width: 999 });
        expect(calls[0].payload.expected).toEqual({ width: 1 });
        calls[0].resolve({ id: 'a', width: 2 });
        await tick();
        expect(calls[1].payload.expected).toEqual({ width: 2 });
    });

    it('別の部材は並行して送る', () => {
        const { queue, calls } = harness();
        queue.enqueue('a', { width: 2 }, { id: 'a', width: 1 });
        queue.enqueue('b', { width: 2 }, { id: 'b', width: 1 });
        expect(calls.map(c => c.id)).toEqual(['a', 'b']);
    });

    it('未送信の別の項目は 1 回の送信に重ね、properties はキー単位で重ねる', async () => {
        const { queue, calls } = harness();
        const base = { id: 'a', width: 1, depth: 1, properties: { riser: 200 } };
        queue.enqueue('a', { width: 2 }, base);
        queue.enqueue('a', { depth: 3 }, base);
        queue.enqueue('a', { properties: { riser: null } }, base);
        queue.enqueue('a', { properties: { tread: 300 } }, base);
        calls[0].resolve({ ...base, width: 2 });
        await tick();
        expect(calls[1].payload.changes).toEqual({ depth: 3, properties: { riser: null, tread: 300 } });
        expect(calls[1].payload.expected).toEqual({ depth: 1, properties: { riser: 200, tread: null } });
    });

    it('応答の順が前後しても最後の入力が残る（同じ部材は順に送るので前後しない）', async () => {
        const { queue, calls } = harness();
        const base = { id: 'a', width: 1 };
        const first = queue.enqueue('a', { width: 2 }, base);
        const second = queue.enqueue('a', { width: 3 }, base);
        calls[0].resolve({ id: 'a', width: 2 });
        await first;
        await tick();
        calls[1].resolve({ id: 'a', width: 3 });
        const result = await second;
        expect(result.member?.width).toBe(3);
    });

    it('応答の反映で未送信の値が消えない（overlay は基準の上に未完了を重ねる）', () => {
        const { queue, calls } = harness();
        const base = { id: 'a', width: 1, depth: 1, height: 1 };
        queue.enqueue('a', { width: 2 }, base);
        queue.enqueue('a', { depth: 3 }, base);
        expect(queue.overlay('a', { ...base, height: 9 })).toEqual({ id: 'a', width: 2, depth: 3, height: 9 });
        expect(calls).toHaveLength(1);
    });

    it('未完了が無い部材の overlay は値をそのまま返す', () => {
        const { queue } = harness();
        const member = { id: 'x', width: 1 };
        expect(queue.overlay('x', member)).toBe(member);
    });

    it('失敗しても続きの編集は送り、失敗した分は続きの結果を待たずに解決する', async () => {
        const { queue, calls } = harness();
        const base = { id: 'a', width: 1, depth: 1 };
        const first = queue.enqueue('a', { width: 2 }, base);
        const second = queue.enqueue('a', { depth: 3 }, base);
        calls[0].reject(new Error('拒否'));
        const result = await first;
        expect(result.ok).toBe(false);
        await tick();
        // 基準は進まない
        expect(calls[1].payload.expected).toEqual({ depth: 1 });
        calls[1].resolve({ ...base, depth: 3 });
        expect((await second).ok).toBe(true);
    });

    it('同じ項目の競合の後は、続きの編集も古い基準のまま送る（他の人の値を黙って上書きしない）', async () => {
        const { queue, calls } = harness();
        const base = { id: 'a', width: 1 };
        queue.enqueue('a', { width: 2 }, base);
        queue.enqueue('a', { width: 3 }, base);
        calls[0].reject({ response: { status: 409 } });
        await tick();
        expect(calls[1].payload.expected).toEqual({ width: 1 });
    });

    it('同じ項目を重ねた操作は、送った値で解決する', async () => {
        const { queue, calls } = harness();
        const base = { id: 'a', width: 1 };
        queue.enqueue('a', { depth: 1 }, base);
        const superseded = queue.enqueue('a', { width: 2 }, base);
        const latest = queue.enqueue('a', { width: 3 }, base);
        calls[0].resolve({ ...base, depth: 1 });
        await tick();
        calls[1].resolve({ ...base, width: 3 });
        const [a, b] = await Promise.all([superseded, latest]);
        expect(a.sent.changes).toEqual({ width: 3 });
        expect(b.sent.changes).toEqual({ width: 3 });
    });

    it('一括は対象の部材の順番を待ち、終わるまで個別の送信を止める', async () => {
        const { queue, calls } = harness();
        const a = { id: 'a', width: 1 };
        const b = { id: 'b', width: 1 };
        queue.enqueue('a', { width: 2 }, a);
        const run = vi.fn(async (baselines: Map<string, M>) => ({
            value: baselines.get('a')?.width,
            members: [{ id: 'a', width: 5 }, { id: 'b', width: 5 }],
        }));
        const exclusive = queue.runExclusive(
            [{ id: 'a', changes: { width: 5 }, baseline: a }, { id: 'b', changes: { width: 5 }, baseline: b }],
            run,
        );
        queue.enqueue('b', { depth: 2 }, b);
        // a の応答まで一括は始まらず、b の個別も一括の後へ回る
        expect(run).not.toHaveBeenCalled();
        expect(calls.map(c => c.id)).toEqual(['a']);
        calls[0].resolve({ id: 'a', width: 2 });
        expect(await exclusive).toBe(2);   // 基準は前の応答まで進んでいる
        await tick();
        expect(calls.map(c => c.id)).toEqual(['a', 'b']);
        expect(calls[1].payload.expected).toEqual({ depth: null });
    });

    it('一括の表示は overlay に載り、終われば消える', async () => {
        const { queue } = harness();
        const a = { id: 'a', width: 1 };
        let finish: () => void = () => undefined;
        const exclusive = queue.runExclusive(
            [{ id: 'a', changes: { width: 5 }, baseline: a }],
            () => new Promise<{ value: number }>(done => { finish = () => done({ value: 1 }); }),
        );
        expect(queue.overlay('a', a).width).toBe(5);
        finish();
        await exclusive;
        await tick();
        expect(queue.hasPending()).toBe(false);
    });

    it('whenIdle は全部の完了を待ち、状態の変化を 1 回ずつ知らせる', async () => {
        const { queue, calls, pendingLog } = harness();
        queue.enqueue('a', { width: 2 }, { id: 'a', width: 1 });
        queue.enqueue('b', { width: 2 }, { id: 'b', width: 1 });
        let idle = false;
        void queue.whenIdle().then(() => { idle = true; });
        calls[0].resolve({ id: 'a', width: 2 });
        await tick();
        expect(idle).toBe(false);
        calls[1].resolve({ id: 'b', width: 2 });
        await tick();
        expect(idle).toBe(true);
        expect(pendingLog).toEqual([true, false]);
    });

    it('保存の結果の反映が例外でも次へ進む', async () => {
        const consoleError = vi.spyOn(console, 'error').mockImplementation(() => undefined);
        const calls: Array<(m: M) => void> = [];
        const queue = createMemberSaveQueue<M>({
            send: () => new Promise<M>(resolve => { calls.push(resolve); }),
            settle: () => { throw new Error('反映の失敗'); },
        });
        const base = { id: 'a', width: 1 };
        queue.enqueue('a', { width: 2 }, base);
        const second = queue.enqueue('a', { width: 3 }, base);
        calls[0]({ id: 'a', width: 2 });
        await tick();
        calls[1]({ id: 'a', width: 3 });
        await second;
        expect(queue.hasPending()).toBe(false);
        consoleError.mockRestore();
    });
});
