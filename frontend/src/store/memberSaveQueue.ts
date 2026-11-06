/**
 * 部材ごとの保存の順番待ち（API と画面に依存しない部品）
 *
 * - 同じ部材へ同時に送るのは 1 本だけ。未送信の変更は項目単位で重ね、応答の後に最新の値を送る
 * - 見ていた値（expected）は常に基準（サーバーの確定値）から作る。表示値からは作らない
 * - 一括や入力確認は runExclusive で対象の部材の順番を待ち、終わるまで個別の送信を止める
 * - 別の部材は並行して送る（サーバーが案件ごとに順番に処理する）
 *
 * 基準は、未完了の間は「最後に確定したサーバーの値」。項目の競合の後に続きの編集が残っている時は、
 * 基準を現在値へ進めない。進めると、続きの編集が他の人の値を見たことになり、黙って上書きするため。
 * 続きの送信の応答（成功でも競合でも）で最新になる。
 */
import { applyChanges, expectedFor, mergeChanges, type MemberChanges } from './memberChanges';

export interface SentPayload {
    changes: MemberChanges;
    expected: MemberChanges;
}

export interface SaveResult<M> {
    ok: boolean;
    member?: M;
    error?: unknown;
    sent: SentPayload;
}

export interface MemberSaveQueueOptions<M> {
    send: (memberId: string, payload: SentPayload) => Promise<M>;
    /** 1 回の送信の結果を画面へ反映する。これが終わるまで同じ部材の次の送信は待つ */
    settle: (memberId: string, result: SaveResult<M>, hint: SaveHint | undefined) => void | Promise<void>;
    onPendingChange?: (pending: boolean) => void;
}

/** 失敗の文言など、送信を始めた操作の補足 */
export interface SaveHint {
    fallback?: string;
    label?: string;
}

interface SaveOp<M> {
    resolve: (result: SaveResult<M>) => void;
    /** 未完了の待ち（whenIdle）が解ける前に同期で呼ぶ。取り消しの履歴はここで積む */
    onResult?: (result: SaveResult<M>) => void;
}

interface SaveTask<M> {
    kind: 'save';
    changes: MemberChanges;
    started: boolean;
    ops: SaveOp<M>[];
    hint?: SaveHint;
}

interface ExclusiveGroup {
    ids: string[];
    arrived: Set<string>;
    started: boolean;
    run: () => void;
}

interface ExclusiveTask {
    kind: 'exclusive';
    changes: MemberChanges;
    group: ExclusiveGroup;
}

type Task<M> = SaveTask<M> | ExclusiveTask;

interface Entry<M> {
    baseline: M;
    tasks: Task<M>[];
    busy: boolean;
}

export interface ExclusivePart<M> {
    id: string;
    changes: MemberChanges;
    /** 未完了のものが無い時の基準。ある時は無視する */
    baseline: M;
}

export interface MemberSaveQueue<M> {
    enqueue: (
        id: string,
        changes: MemberChanges,
        baseline: M,
        hint?: SaveHint,
        onResult?: (result: SaveResult<M>) => void,
    ) => Promise<SaveResult<M>>;
    runExclusive: <T>(
        parts: ExclusivePart<M>[],
        run: (baselines: Map<string, M>) => Promise<{ value: T; members?: M[] }>,
        settle?: (value: T) => void | Promise<void>,
    ) => Promise<T>;
    overlay: (id: string, member: M) => M;
    baselineOf: (id: string) => M | undefined;
    isPending: (id: string) => boolean;
    /** この部材に、今の送信の後の作業が残っているか */
    hasQueuedWork: (id: string) => boolean;
    hasPending: () => boolean;
    whenIdle: () => Promise<void>;
}

export function createMemberSaveQueue<M extends { id: string }>(
    options: MemberSaveQueueOptions<M>,
): MemberSaveQueue<M> {
    const entries = new Map<string, Entry<M>>();
    let idleWaiters: Array<() => void> = [];
    let lastPending = false;

    const notifyPending = () => {
        const pending = entries.size > 0;
        if (pending !== lastPending) {
            lastPending = pending;
            options.onPendingChange?.(pending);
        }
        if (!pending && idleWaiters.length > 0) {
            const waiters = idleWaiters;
            idleWaiters = [];
            waiters.forEach(done => done());
        }
    };

    const entryFor = (id: string, baseline: M): Entry<M> => {
        let entry = entries.get(id);
        if (!entry) {
            entry = { baseline, tasks: [], busy: false };
            entries.set(id, entry);
            notifyPending();
        }
        return entry;
    };

    const pump = (id: string) => {
        const entry = entries.get(id);
        if (!entry || entry.busy) return;
        const head = entry.tasks[0];
        if (!head) {
            entries.delete(id);
            notifyPending();
            return;
        }
        if (head.kind === 'save') {
            void runSave(id, entry, head);
            return;
        }
        head.group.arrived.add(id);
        if (!head.group.started && head.group.ids.every(member => head.group.arrived.has(member))) {
            head.group.started = true;
            head.group.run();
        }
    };

    const runSave = async (id: string, entry: Entry<M>, task: SaveTask<M>) => {
        entry.busy = true;
        task.started = true;
        const sent: SentPayload = {
            changes: task.changes,
            expected: expectedFor(entry.baseline, task.changes),
        };
        let result: SaveResult<M>;
        try {
            const member = await options.send(id, sent);
            entry.baseline = member;
            result = { ok: true, member, sent };
        } catch (error) {
            result = { ok: false, error, sent };
        }
        entry.tasks.shift();
        try {
            await options.settle(id, result, task.hint);
        } catch (e) {
            console.error(e);
        }
        task.ops.forEach(op => {
            try {
                op.onResult?.(result);
            } catch (e) {
                console.error(e);
            }
            op.resolve(result);
        });
        entry.busy = false;
        pump(id);
    };

    return {
        enqueue: (id, changes, baseline, hint, onResult) => new Promise<SaveResult<M>>(resolve => {
            const entry = entryFor(id, baseline);
            const tail = entry.tasks[entry.tasks.length - 1];
            if (tail && tail.kind === 'save' && !tail.started) {
                tail.changes = mergeChanges(tail.changes, changes);
                tail.ops.push({ resolve, onResult });
                return;
            }
            entry.tasks.push({ kind: 'save', changes, started: false, ops: [{ resolve, onResult }], hint });
            pump(id);
        }),

        runExclusive: <T>(
            parts: ExclusivePart<M>[],
            run: (baselines: Map<string, M>) => Promise<{ value: T; members?: M[] }>,
            settle?: (value: T) => void | Promise<void>,
        ) => new Promise<T>((resolve, reject) => {
            const ids = parts.map(part => part.id);
            const group: ExclusiveGroup = {
                ids,
                arrived: new Set(),
                started: false,
                run: async () => {
                    const held = ids.map(id => entries.get(id) as Entry<M>);
                    held.forEach(entry => { entry.busy = true; });
                    const baselines = new Map(ids.map((id, i) => [id, held[i].baseline]));
                    let outcome: { value: T; members?: M[] } | null = null;
                    let failure: unknown = null;
                    try {
                        outcome = await run(baselines);
                        for (const member of outcome.members ?? []) {
                            const entry = entries.get(member.id);
                            if (entry) entry.baseline = member;
                        }
                    } catch (e) {
                        failure = e;
                    }
                    held.forEach(entry => { entry.tasks.shift(); });
                    if (outcome) {
                        try {
                            await settle?.(outcome.value);
                        } catch (e) {
                            console.error(e);
                        }
                        resolve(outcome.value);
                    } else {
                        reject(failure);
                    }
                    held.forEach(entry => { entry.busy = false; });
                    ids.forEach(pump);
                },
            };
            // 登録は同期で全部材に対して行う。順番が全部材で揃うのでデッドロックしない
            parts.forEach(part => {
                entryFor(part.id, part.baseline).tasks.push({ kind: 'exclusive', changes: part.changes, group });
            });
            ids.forEach(pump);
        }),

        overlay: (id, member) => {
            const entry = entries.get(id);
            if (!entry) return member;
            return entry.tasks.reduce((value, task) => applyChanges(value, task.changes), member);
        },

        baselineOf: id => entries.get(id)?.baseline,
        isPending: id => entries.has(id),
        hasQueuedWork: id => (entries.get(id)?.tasks.length ?? 0) > 0,
        hasPending: () => entries.size > 0,
        whenIdle: () => entries.size === 0
            ? Promise.resolve()
            : new Promise<void>(done => { idleWaiters.push(done); }),
    };
}
