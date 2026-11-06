/**
 * 保存方式と取り消し（実物のストア。API はモック。期待値はすべて手書き）
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    patch: vi.fn(), batchPatch: vi.fn(), get: vi.fn(), projectGet: vi.fn(), calcGet: vi.fn(),
}));
const toasts = vi.hoisted(() => ({ success: vi.fn(), error: vi.fn(), warning: vi.fn(), info: vi.fn() }));
vi.mock('@/services/api', () => ({
    membersApi: { patch: mocks.patch, batchPatch: mocks.batchPatch, get: mocks.get },
    projectsApi: { get: mocks.projectGet },
    calculationApi: { get: mocks.calcGet },
}));
vi.mock('sonner', () => ({ toast: toasts }));

import { useProjectStore, type Member } from './useProjectStore';

const member = (id: string, extra: Partial<Member> = {}): Member => ({
    id, name: id.toUpperCase(), type: 'COL', width: 0.6, depth: 0.6, height: 3, pos_x: 0, pos_y: 0, pos_z: 1.5,
    is_locked: false, is_deleted: false, ...extra,
});
const store = () => useProjectStore.getState();
const shown = (id: string) => store().currentProject!.floors[0].members.find(m => m.id === id)!;
const setMembers = (members: Member[], projectId = 'p1') => useProjectStore.setState({
    currentFloorId: 'f1',
    currentProject: { id: projectId, name: 'P', floors: [{ id: 'f1', name: '1F', elevation: 0, members, grids: [] }] },
    selectedMemberIds: [], historyPast: [], historyFuture: [], memberConflicts: [], lastSaveError: null,
});
const serverEcho = (id: string, changes: Record<string, unknown>) => {
    const next = { ...shown(id), ...changes } as Member & Record<string, unknown>;
    if (changes.properties) {
        const props = { ...shown(id).properties } as Record<string, unknown>;
        for (const [k, v] of Object.entries(changes.properties)) {
            if (v === null) delete props[k]; else props[k] = v;
        }
        next.properties = props;
    }
    return next;
};
const conflictError = (conflicts: Array<Record<string, unknown>>, members: Member[]) => ({
    response: { status: 409, data: { error: { code: 'MEMBER_CHANGE_CONFLICT', message: '他の変更と重なったため保存していません。値を確認してください', details: { conflicts, members } } } },
});

beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
    mocks.patch.mockImplementation(async (id: string, body: { changes: Record<string, unknown> }) => ({ data: serverEcho(id, body.changes) }));
    mocks.batchPatch.mockImplementation(async (_f: string, items: Array<{ member_id: string; changes: Record<string, unknown> }>) => ({
        data: { members: items.map(item => serverEcho(item.member_id, item.changes)), updated_count: items.length, no_change_count: 0 },
    }));
    mocks.get.mockImplementation(async (id: string) => ({ data: shown(id) }));
    mocks.projectGet.mockImplementation(async () => ({ data: { ...store().currentProject, calculation_stale_at: 'T', settings: {} } }));
    mocks.calcGet.mockResolvedValue({ data: {} });
});
afterEach(() => { vi.useRealTimers(); });

describe('保存の要求', () => {
    it('変更項目と見ていた値だけを送り、輪郭を含めない', async () => {
        setMembers([member('a', { geometry: 'POLYGON((0 0,1 0,1 1,0 1,0 0))', formwork_area: 5 })]);
        await store().updateMember('a', { width: 0.8, geometry: undefined, isDirty: true, formwork_area: 9 });
        expect(mocks.patch).toHaveBeenCalledTimes(1);
        expect(mocks.patch.mock.calls[0]).toEqual(['a', { changes: { width: 0.8 }, expected: { width: 0.6 } }]);
    });

    it('今の値と同じなら送らず、履歴も増やさない', async () => {
        setMembers([member('a')]);
        expect(await store().updateMember('a', { width: 0.6 })).toBe(true);
        expect(mocks.patch).not.toHaveBeenCalled();
        expect(store().historyPast).toEqual([]);
    });

    it('応答の値を反映する（サーバーが換算した pos_z）', async () => {
        setMembers([member('a')]);
        mocks.patch.mockResolvedValueOnce({ data: member('a', { height: 3.6, pos_z: -1.8 }) });
        await store().updateMember('a', { height: 3.6 });
        expect(shown('a').pos_z).toBe(-1.8);
    });

    it('要再計算の印を保存の応答と同じ時点で取り直す（面積の「変更前の値」が読む）', async () => {
        setMembers([member('a')]);
        await store().updateMember('a', { width: 0.8 });
        await vi.advanceTimersByTimeAsync(0);
        expect(store().currentProject?.calculation_stale_at).toBe('T');
    });

    it('2.5 秒の再取得は 1 部材 1 本で、未送信があれば待ち、入力中の値を戻さない', async () => {
        setMembers([member('a')]);
        await store().updateMember('a', { width: 0.8 });
        await vi.advanceTimersByTimeAsync(1000);
        await store().updateMember('a', { width: 0.9 });
        await vi.advanceTimersByTimeAsync(1000);
        expect(mocks.get).not.toHaveBeenCalled();
        // 次の保存の応答待ちの間に時間が来ても読まない
        let release: (v: unknown) => void = () => undefined;
        mocks.patch.mockImplementationOnce(() => new Promise(done => { release = done; }));
        const pending = store().updateMember('a', { width: 1.0 });
        await vi.advanceTimersByTimeAsync(2600);
        expect(mocks.get).not.toHaveBeenCalled();
        expect(shown('a').width).toBe(1.0);
        release({ data: member('a', { width: 1.0 }) });
        await pending;
        await vi.advanceTimersByTimeAsync(2500);
        expect(mocks.get).toHaveBeenCalledTimes(1);
    });

    it('再取得の応答待ちの間に保存が確定したら、古い応答で戻さない', async () => {
        setMembers([member('a')]);
        await store().updateMember('a', { width: 0.8 });
        let answer: (v: unknown) => void = () => undefined;
        mocks.get.mockImplementationOnce(() => new Promise(done => { answer = done; }));
        await vi.advanceTimersByTimeAsync(2500);
        await store().updateMember('a', { width: 0.9 });
        answer({ data: member('a', { width: 0.8 }) });
        await vi.advanceTimersByTimeAsync(0);
        expect(shown('a').width).toBe(0.9);
    });

    it('全体の再取得で入力中の値が消えず、取得の後に確定した保存も古い値へ戻らない', async () => {
        setMembers([member('a'), member('b')]);
        let answer: (v: unknown) => void = () => undefined;
        mocks.projectGet.mockImplementationOnce(() => new Promise(done => { answer = done; }));
        const fetching = store().fetchProject('p1');
        await store().updateMember('a', { width: 0.8 });
        let release: (v: unknown) => void = () => undefined;
        mocks.patch.mockImplementationOnce(() => new Promise(done => { release = done; }));
        const pending = store().updateMember('b', { depth: 0.9 });
        answer({ data: { id: 'p1', name: 'P', floors: [{ id: 'f1', members: [member('a', { width: 0.6 }), member('b', { height: 5 })] }] } });
        await fetching;
        expect(shown('a').width).toBe(0.8);       // 取得の後に確定した
        expect(shown('b').depth).toBe(0.9);       // まだ送信中
        expect(shown('b').height).toBe(5);        // 他の項目は取得値
        release({ data: member('b', { depth: 0.9, height: 5 }) });
        await pending;
    });

    it('ロック中の変更は送らず通知する。解除はできる', async () => {
        setMembers([member('a', { is_locked: true })]);
        expect(await store().updateMember('a', { width: 0.8 })).toBe(false);
        expect(toasts.warning).toHaveBeenCalled();
        expect(mocks.patch).not.toHaveBeenCalled();
        await store().toggleLock('a');
        expect(mocks.patch.mock.calls[0]).toEqual(['a', { changes: { is_locked: false }, expected: { is_locked: true } }]);
        expect(shown('a').is_locked).toBe(false);
        expect(store().historyPast).toEqual([]);   // ロックは履歴に積まない
    });

    it('拒否されたら理由を出し、表示を戻し、状態を失敗にする。成功で消える', async () => {
        setMembers([member('a')]);
        mocks.patch.mockRejectedValueOnce({ response: { status: 400, data: { error: { code: 'BAD_REQUEST', message: '幅が上限を超えています' } } } });
        mocks.projectGet.mockRejectedValueOnce(new Error('offline'));
        expect(await store().updateMember('a', { width: 49 })).toBe(false);
        expect(shown('a').width).toBe(0.6);
        expect(toasts.error).toHaveBeenCalledWith('幅が上限を超えています', expect.anything());
        expect(store().lastSaveError).toBe('幅が上限を超えています');
        expect(store().historyPast).toEqual([]);
        useProjectStore.setState({ error: null });
        await store().updateMember('a', { width: 0.7 });
        expect(store().lastSaveError).toBeNull();
    });

    it('保存中の間は未完了の印が立ち、終わると消える', async () => {
        setMembers([member('a')]);
        let release: (v: unknown) => void = () => undefined;
        mocks.patch.mockImplementationOnce(() => new Promise(done => { release = done; }));
        const pending = store().updateMember('a', { width: 0.8 });
        expect(store().hasPendingSaves).toBe(true);
        release({ data: member('a', { width: 0.8 }) });
        await pending;
        expect(store().hasPendingSaves).toBe(false);
    });
});

describe('一括の保存', () => {
    it('1 回の要求に全部入れ、変わらない部材とロック・削除済みを外し、除いた数を伝える', async () => {
        setMembers([member('a'), member('b', { width: 0.8 }), member('c', { is_locked: true }), member('d', { is_deleted: true })]);
        const result = await store().updateMembersBatch(['a', 'b', 'c', 'd'].map(memberId => ({ memberId, updates: { width: 0.8 } })), { label: '貼り付け' });
        expect(result).toMatchObject({ ok: true, updated: 1, skipped: 2 });
        expect(mocks.batchPatch).toHaveBeenCalledTimes(1);
        expect(mocks.patch).not.toHaveBeenCalled();
        expect(mocks.batchPatch.mock.calls[0]).toEqual(['f1', [{ member_id: 'a', changes: { width: 0.8 }, expected: { width: 0.6 } }]]);
        expect(toasts.warning).toHaveBeenCalledWith('2 件はロック中／削除済みのため変更していません');
    });

    it('updateMembersBy は同名の部材を 1 回で保存する', async () => {
        setMembers([member('a', { name: 'S' }), member('b', { name: 'S' }), member('c', { name: 'T' })]);
        expect(await store().updateMembersBy({ type: 'COL', name: 'S' }, { width: 0.45 })).toBe(true);
        expect(mocks.batchPatch).toHaveBeenCalledTimes(1);
        expect(mocks.batchPatch.mock.calls[0][1].map((i: { member_id: string }) => i.member_id)).toEqual(['a', 'b']);
        expect(shown('c').width).toBe(0.6);
    });

    it('1000 件を超えたら送らず理由を出す（全部か無かにできない）', async () => {
        const many = Array.from({ length: 1001 }, (_, i) => member(`m${i}`));
        setMembers(many);
        const result = await store().updateMembersBatch(many.map(m => ({ memberId: m.id, updates: { width: 0.9 } })));
        expect(result.ok).toBe(false);
        expect(mocks.batchPatch).not.toHaveBeenCalled();
        expect(toasts.error).toHaveBeenCalled();
    });

    it('失敗は全件を基準へ戻す', async () => {
        setMembers([member('a'), member('b')]);
        mocks.batchPatch.mockRejectedValueOnce({ response: { status: 400, data: { error: { code: 'BAD_REQUEST', message: '2 件目の部材: 上限超え' } } } });
        const result = await store().updateMembersBatch(['a', 'b'].map(memberId => ({ memberId, updates: { width: 0.9 } })));
        expect(result.ok).toBe(false);
        expect([shown('a').width, shown('b').width]).toEqual([0.6, 0.6]);
        expect(store().historyPast).toEqual([]);
    });

    it('1 行でも重なると全部止まり、確認画面に全部の入力を残す', async () => {
        setMembers([member('a'), member('b'), member('c')]);
        mocks.batchPatch.mockRejectedValueOnce(conflictError(
            [{ member_id: 'b', member_name: 'B', field: 'width', property_key: null, expected: 0.6, current: 0.7, requested: 0.9 }],
            [member('b', { width: 0.7 })],
        ));
        const result = await store().updateMembersBatch(['a', 'b', 'c'].map(memberId => ({ memberId, updates: { width: 0.9 } })), { label: '貼り付け' });
        expect(result).toMatchObject({ ok: false, conflict: true });
        // 何も保存していないので、重ならなかった行も保存値へ戻す
        expect([shown('a').width, shown('b').width, shown('c').width]).toEqual([0.6, 0.7, 0.6]);
        expect(store().memberConflicts[0].items).toHaveLength(3);
        expect(store().memberConflicts[0].conflicts[0]).toMatchObject({ memberName: 'B', field: 'width', expected: 0.6, current: 0.7, requested: 0.9 });
        expect(store().historyPast).toEqual([]);
    });
});

describe('確認画面の選択', () => {
    const conflictOnB = async () => {
        setMembers([member('a'), member('b')]);
        mocks.batchPatch.mockRejectedValueOnce(conflictError(
            [{ member_id: 'b', member_name: 'B', field: 'width', property_key: null, expected: 0.6, current: 0.7, requested: 0.9 }],
            [member('b', { width: 0.7 })],
        ));
        await store().updateMembersBatch(['a', 'b'].map(memberId => ({ memberId, updates: { width: 0.9, height: 4 } })));
        mocks.batchPatch.mockClear();
        return store().memberConflicts[0].id;
    };

    it('上書き: 全部を送り直し、見ていた値は現在の保存値になる', async () => {
        const id = await conflictOnB();
        await store().resolveMemberConflict(id, 'overwrite');
        expect(mocks.batchPatch.mock.calls[0][1]).toEqual([
            { member_id: 'a', changes: { width: 0.9, height: 4 }, expected: { width: 0.6, height: 3 } },
            { member_id: 'b', changes: { width: 0.9, height: 4 }, expected: { width: 0.7, height: 3 } },
        ]);
        expect(store().memberConflicts).toEqual([]);
        expect(store().historyPast).toHaveLength(1);
    });

    it('残りを保存: 重なった項目は送らず、他の人の値が残る', async () => {
        const id = await conflictOnB();
        await store().resolveMemberConflict(id, 'keep-others');
        expect(mocks.batchPatch.mock.calls[0][1]).toEqual([
            { member_id: 'a', changes: { width: 0.9, height: 4 }, expected: { width: 0.6, height: 3 } },
            { member_id: 'b', changes: { height: 4 }, expected: { height: 3 } },
        ]);
        expect(shown('b').width).toBe(0.7);
    });

    it('保存しない: 何も送らない', async () => {
        const id = await conflictOnB();
        await store().resolveMemberConflict(id, 'discard');
        expect(mocks.batchPatch).not.toHaveBeenCalled();
        expect(store().memberConflicts).toEqual([]);
    });

    it('単体の競合も積み、再送の見ていた値は現在値', async () => {
        setMembers([member('a')]);
        mocks.patch.mockRejectedValueOnce(conflictError(
            [{ member_id: 'a', member_name: 'A', field: 'width', property_key: null, expected: 0.6, current: 0.7, requested: 0.8 }],
            [member('a', { width: 0.7 })],
        ));
        expect(await store().updateMember('a', { width: 0.8 })).toBe(false);
        expect(shown('a').width).toBe(0.7);
        expect(toasts.error).not.toHaveBeenCalled();   // 項目の競合は通知でなく確認画面
        await store().resolveMemberConflict(store().memberConflicts[0].id, 'overwrite');
        expect(mocks.batchPatch.mock.calls[0][1]).toEqual([{ member_id: 'a', changes: { width: 0.8 }, expected: { width: 0.7 } }]);
    });
});

describe('取り消し', () => {
    it('選択の変更・応答の反映・再取得では履歴を増やさない', async () => {
        setMembers([member('a')]);
        store().setSelection(['a']);
        store().clearSelection();
        await store().fetchProject('p1');
        store().setFloorMembers('f1', [member('a')]);
        expect(store().historyPast).toEqual([]);
    });

    it('1 操作 1 段。別の項目を続けて編集しても段は分かれ、Ctrl+Z 1 回で 1 項目だけ戻す', async () => {
        setMembers([member('a')]);
        await Promise.all([
            store().updateMember('a', { width: 0.8 }),
            store().updateMember('a', { depth: 0.9 }),
            store().updateMember('a', { height: 4 }),
        ]);
        expect(store().historyPast).toHaveLength(3);
        await store().undoMemberEdit();
        expect(mocks.batchPatch.mock.calls[0]).toEqual(['f1', [{ member_id: 'a', changes: { height: 3 }, expected: { height: 4 } }]]);
        expect([shown('a').width, shown('a').depth, shown('a').height]).toEqual([0.8, 0.9, 3]);
        expect(toasts.success).toHaveBeenCalledWith('A の高さを元に戻しました');
    });

    it('一括は 1 段で、1 回の要求で全部戻す', async () => {
        const list = Array.from({ length: 50 }, (_, i) => member(`m${i}`));
        setMembers(list);
        await store().updateMembersBatch(list.map(m => ({ memberId: m.id, updates: { width: 1.5 } })), { label: '貼り付け' });
        expect(store().historyPast).toHaveLength(1);
        mocks.batchPatch.mockClear();
        await store().undoMemberEdit();
        expect(mocks.batchPatch).toHaveBeenCalledTimes(1);
        expect(mocks.batchPatch.mock.calls[0][1]).toHaveLength(50);
        expect(mocks.batchPatch.mock.calls[0][1][7]).toEqual({ member_id: 'm7', changes: { width: 0.6 }, expected: { width: 1.5 } });
        expect(shown('m49').width).toBe(0.6);
        expect(toasts.success).toHaveBeenCalledWith('50 件を元に戻しました');
        expect(store().historyPast).toEqual([]);
        expect(store().historyFuture).toHaveLength(1);
    });

    it('やり直しは逆向き。新しい編集でやり直しの段は消える', async () => {
        setMembers([member('a')]);
        await store().updateMember('a', { width: 0.8 });
        await store().undoMemberEdit();
        mocks.batchPatch.mockClear();
        await store().redoMemberEdit();
        expect(mocks.batchPatch.mock.calls[0][1]).toEqual([{ member_id: 'a', changes: { width: 0.8 }, expected: { width: 0.6 } }]);
        expect(shown('a').width).toBe(0.8);
        await store().undoMemberEdit();
        await store().updateMember('a', { depth: 1 });
        expect(store().historyFuture).toEqual([]);
    });

    it('履歴が空なら送らず、そう伝える', async () => {
        setMembers([member('a')]);
        await store().undoMemberEdit();
        expect(mocks.batchPatch).not.toHaveBeenCalled();
        expect(toasts.info).toHaveBeenCalledWith('戻せる変更がありません');
    });

    it('未送信の完了を待ってから戻す（入力欄を離れた直後に押した時）', async () => {
        setMembers([member('a')]);
        let release: (v: unknown) => void = () => undefined;
        mocks.patch.mockImplementationOnce(() => new Promise(done => { release = done; }));
        const pending = store().updateMember('a', { width: 0.8 });
        const undo = store().undoMemberEdit();
        await vi.advanceTimersByTimeAsync(0);
        expect(mocks.batchPatch).not.toHaveBeenCalled();
        release({ data: member('a', { width: 0.8 }) });
        await pending;
        await undo;
        expect(mocks.batchPatch.mock.calls[0][1]).toEqual([{ member_id: 'a', changes: { width: 0.6 }, expected: { width: 0.8 } }]);
    });

    it('ゴミ箱へ移した部材を戻せる。失敗した時に「元に戻しました」を出さない', async () => {
        setMembers([member('a')]);
        await store().softDeleteMember('a');
        expect(mocks.patch.mock.calls[0]).toEqual(['a', { changes: { is_deleted: true }, expected: { is_deleted: false } }]);
        mocks.batchPatch.mockRejectedValueOnce({ response: { status: 403, data: { error: { code: 'FORBIDDEN', message: 'この部材はロック中です' } } } });
        await store().undoMemberEdit();
        expect(toasts.success).not.toHaveBeenCalledWith(expect.stringContaining('元に戻しました'));
        expect(toasts.error).toHaveBeenCalledWith('この部材はロック中です', expect.anything());
        expect(shown('a').is_deleted).toBe(true);
        expect(store().historyPast).toEqual([]);   // 押し直しても通らないので捨てる
    });

    it('他の人が変えた後は戻さず、確認画面に出し、その段を捨てる', async () => {
        setMembers([member('a')]);
        await store().updateMember('a', { width: 0.8 });
        mocks.batchPatch.mockRejectedValueOnce(conflictError(
            [{ member_id: 'a', member_name: 'A', field: 'width', property_key: null, expected: 0.8, current: 0.95, requested: 0.6 }],
            [member('a', { width: 0.95 })],
        ));
        await store().undoMemberEdit();
        expect(shown('a').width).toBe(0.95);
        expect(toasts.error).toHaveBeenCalledWith('他の変更があるため戻せません');
        expect(toasts.success).not.toHaveBeenCalled();
        expect(store().memberConflicts).toHaveLength(1);
        expect(store().historyPast).toEqual([]);
    });

    it('通信の失敗ではその段を残し、押し直せる', async () => {
        setMembers([member('a')]);
        await store().updateMember('a', { width: 0.8 });
        mocks.batchPatch.mockRejectedValueOnce(new Error('Network Error'));
        await store().undoMemberEdit();
        expect(shown('a').width).toBe(0.8);
        expect(store().historyPast).toHaveLength(1);
        expect(toasts.success).not.toHaveBeenCalled();
        useProjectStore.setState({ error: null });
    });

    it('物理削除した部材は履歴から外す', async () => {
        setMembers([member('a'), member('b')]);
        await store().updateMembersBatch(['a', 'b'].map(memberId => ({ memberId, updates: { width: 1 } })));
        await store().updateMember('a', { depth: 1 });
        store().dropMemberHistory(['a']);
        expect(store().historyPast).toHaveLength(1);
        expect(store().historyPast[0].items.map(i => i.memberId)).toEqual(['b']);
    });

    it('案件が変わると履歴を消す', async () => {
        setMembers([member('a')]);
        await store().updateMember('a', { width: 0.8 });
        store().setProject({ id: 'p2', name: 'Q', floors: [] });
        expect(store().historyPast).toEqual([]);
    });

    it('取り消しで入力確認は戻らず、やり直しを促す', async () => {
        const confirmed = { required_fields: [], missing_fields: [], issues: [], confirmation_required: false, can_confirm: true, is_confirmed: true };
        setMembers([member('a', { input_status: confirmed })]);
        mocks.patch.mockResolvedValueOnce({ data: member('a', { width: 0.8, input_status: confirmed }) });
        await store().updateMember('a', { width: 0.8 });
        mocks.batchPatch.mockResolvedValueOnce({ data: { members: [member('a', { input_status: { ...confirmed, is_confirmed: false } })] } });
        await store().undoMemberEdit();
        expect(toasts.success).toHaveBeenCalledWith('A の幅を元に戻しました。入力確認はやり直してください');
    });

    it('面積 0 の輪郭へ戻す時は null で送り、見ていた値には元の値を使う', async () => {
        const zero = 'POLYGON((0 0,0 0,0 0,0 0,0 0))';
        const rect = 'POLYGON((0 0,1 0,1 1,0 1,0 0))';
        setMembers([member('a', { geometry: zero })]);
        await store().updateMember('a', { geometry: rect });
        await store().undoMemberEdit();
        expect(mocks.batchPatch.mock.calls[0][1]).toEqual([{ member_id: 'a', changes: { geometry: null }, expected: { geometry: rect } }]);
    });

    it('階段の空欄はキーの削除で送り、戻すと元の値（無かったキーは null）', async () => {
        setMembers([member('a', { type: 'STR', properties: { riser: 200, human_modified: true } })]);
        await store().updateMember('a', { properties: { riser: null, tread: 280, human_modified: true } });
        expect(mocks.patch.mock.calls[0]).toEqual(['a', {
            changes: { properties: { riser: null, tread: 280 } },
            expected: { properties: { riser: 200, tread: null } },
        }]);
        expect(shown('a').properties).toEqual({ human_modified: true, tread: 280 });
        await store().undoMemberEdit();
        expect(mocks.batchPatch.mock.calls[0][1]).toEqual([{
            member_id: 'a',
            changes: { properties: { riser: 200, tread: null } },
            expected: { properties: { riser: null, tread: 280 } },
        }]);
    });
});
