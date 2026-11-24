
import { beforeEach, describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ patch: vi.fn(), get: vi.fn(), projectGet: vi.fn(), calculationGet: vi.fn() }));
vi.mock('@/services/api', () => ({ membersApi: mocks, projectsApi: { get: mocks.projectGet }, calculationApi: { get: mocks.calculationGet } }));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), warning: vi.fn(), success: vi.fn() } }));
import { useProjectStore, type Member, type Project } from './useProjectStore';
import type { MemberEvidenceResolution } from '@/types/inputReview';

const issue = { id: 'depth', code: 'unresolved_field', message: 'Y寸法との対応', resolved: false, state: 'pending' as const };
const resolution: MemberEvidenceResolution = { issue_id: 'depth', note: 'F2のY寸法線1600を採用。750はC1柱。', source_drawing_id: 'd1', source_page: 2 };
const member = (id = 'm1'): Member => ({ id, name: 'F2', type: 'FND', width: .8, depth: 1.6, height: .45,
    pos_x: 0, pos_y: 0, pos_z: 0, source_drawing_id: 'd1', source_page: 2, input_status: {
        required_fields: ['width', 'depth', 'height'], missing_fields: [], issues: [], can_confirm: false,
        confirmation_required: true, is_confirmed: false, input_fingerprint: 'saved-context',
        evidence_review: { context_fingerprint: 'saved-context', issues: [issue], pending_count: 1, quantity_blocking: true },
    } });
const registered = (): Member => { const m = member(); return { ...m, input_status: { ...m.input_status!,
    evidence_review: { context_fingerprint: 'saved-context', pending_count: 0, quantity_blocking: false,
        issues: [{ ...issue, resolved: true, state: 'resolved', resolution: {
            note: resolution.note, source_drawing_id: 'd1', source_page: 2, user_id: 'u1', registered_at: '2026-11-09',
        } }] },
} }; };
const project = (id: string, members = [member()]): Project => ({ id, name: id,
    floors: [{ id: 'f1', name: '1F', elevation: 0, grids: [], members }] });
function deferred<T>() {
    let resolve!: (value: T) => void;
    const promise = new Promise<T>(accept => { resolve = accept; });
    return { promise, resolve };
}
beforeEach(() => {
    vi.clearAllMocks();
    useProjectStore.setState({ currentProject: project('p1'), currentFloorId: 'f1', memberConflicts: [], historyPast: [], historyFuture: [], lastSaveError: null });
    mocks.projectGet.mockResolvedValue({ data: { settings: {} } });
    mocks.calculationGet.mockResolvedValue({ data: null });
});

describe('項目別根拠の独立した保存要求', () => {
    it('保存文脈と説明・出典だけを送り、入力変更や確認要求を混ぜない', async () => {
        mocks.patch.mockResolvedValue({ data: registered() });
        await expect(useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context')).resolves.toEqual(registered());
        expect(mocks.patch).toHaveBeenCalledWith('m1', {
            changes: {}, expected: {}, expected_input_fingerprint: 'saved-context', evidence_resolutions: [resolution],
        });
        expect(useProjectStore.getState().currentProject!.floors[0].members[0].input_status!.evidence_review!.pending_count).toBe(0);
        expect(useProjectStore.getState().historyPast).toEqual([]);
        expect(mocks.calculationGet).toHaveBeenCalled();
    });

    it('同じ部材の連打は1要求だけにする', async () => {
        const response = deferred<{ data: Member }>();
        mocks.patch.mockReturnValue(response.promise);
        const first = useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context');
        await expect(useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context')).resolves.toBeNull();
        expect(mocks.patch).toHaveBeenCalledOnce();
        response.resolve({ data: registered() });
        await expect(first).resolves.toEqual(registered());
    });

    it('先行する寸法保存が終わるまで待ち、見ていた旧文脈を新しく見たことにせず送る', async () => {
        const firstResponse = deferred<{ data: Member }>();
        mocks.patch.mockReturnValueOnce(firstResponse.promise).mockResolvedValueOnce({ data: member() });
        const save = useProjectStore.getState().updateMember('m1', { name: 'F2A' });
        const review = useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context');
        expect(mocks.patch).toHaveBeenCalledOnce();
        firstResponse.resolve({ data: { ...member(), name: 'F2A', input_status: { ...member().input_status!, input_fingerprint: 'new-context' } } });
        await save; await review;
        expect(mocks.patch.mock.calls[1][1]).toEqual({ changes: {}, expected: {},
            expected_input_fingerprint: 'saved-context', evidence_resolutions: [resolution] });
    });

    it('409は上書きできない競合にし、最新の未解決状態を反映する', async () => {
        const changed = { ...member(), width: 1, input_status: { ...member().input_status!, input_fingerprint: 'new-context' } };
        mocks.patch.mockRejectedValue({ response: { status: 409, data: { error: {
            code: 'MEMBER_CHANGE_CONFLICT', message: 'changed', details: {
                conflicts: [{ member_id: 'm1', field: 'input_fingerprint', expected: 'saved-context', current: 'new-context' }],
                members: [changed],
            },
        } } } });
        await expect(useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context')).resolves.toBeNull();
        expect(useProjectStore.getState().memberConflicts[0].allowOverwrite).toBe(false);
        expect(useProjectStore.getState().currentProject!.floors[0].members[0].width).toBe(1);
        expect(mocks.projectGet).not.toHaveBeenCalled();
    });

    it('通信失敗後の再取得を成功扱いせず未解決を維持する', async () => {
        mocks.patch.mockRejectedValue(new Error('offline'));
        mocks.projectGet.mockRejectedValue(new Error('refetch unavailable'));
        await expect(useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context')).resolves.toBeNull();
        expect(useProjectStore.getState().currentProject!.floors[0].members[0].input_status!.evidence_review!.pending_count).toBe(1);
        expect(mocks.projectGet).not.toHaveBeenCalled();
        expect(useProjectStore.getState().lastSaveError).toBeTruthy();
    });

    it('成功応答でも項目の保存・文脈・出典が一致しなければ完了を返さない', async () => {
        mocks.patch.mockResolvedValue({ data: member() });
        await expect(useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context')).resolves.toBeNull();
        const bad = registered();
        bad.input_status!.evidence_review!.issues[0].resolution!.source_page = 3;
        mocks.patch.mockResolvedValue({ data: bad });
        await expect(useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context')).resolves.toBeNull();
    });

    it.each([false, true])('別案件への移動後（戻り=%s）は応答も履歴も混ぜない', async returnToSame => {
        const response = deferred<{ data: Member }>();
        mocks.patch.mockReturnValue(response.promise);
        const save = useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context');
        useProjectStore.setState({ currentProject: project('p2') });
        if (returnToSame) useProjectStore.setState({ currentProject: project('p1') });
        response.resolve({ data: registered() });
        await expect(save).resolves.toBeNull();
        expect(useProjectStore.getState().currentProject!.floors[0].members[0].input_status!.evidence_review!.pending_count).toBe(1);
        expect(mocks.projectGet).not.toHaveBeenCalled();
        expect(mocks.calculationGet).not.toHaveBeenCalled();
    });

    it('承認済み・ロック済み・文脈なしは要求を送らない', async () => {
        useProjectStore.setState({ currentProject: { ...project('p1'), settings: { status: 'approved' } } });
        await expect(useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context')).resolves.toBeNull();
        useProjectStore.setState({ currentProject: project('p1', [{ ...member(), is_locked: true }]) });
        await expect(useProjectStore.getState().resolveMemberEvidence('m1', [resolution], 'saved-context')).resolves.toBeNull();
        useProjectStore.setState({ currentProject: project('p1') });
        await expect(useProjectStore.getState().resolveMemberEvidence('m1', [resolution], '')).resolves.toBeNull();
        expect(mocks.patch).not.toHaveBeenCalled();
    });
});

describe('読取確認の「今の値で確かめた」（2026-11-24 W1-e）', () => {
    const conflict = { id: 'c1', code: 'dimensions.same_basis_conflict', message: '候補が 2 つ', resolved: false,
        state: 'pending' as const, resolution_kind: 'drawing_evidence' as const };
    const status = (context: string, patch: Record<string, unknown> = {}, issueOf: object = conflict) => ({
        ...member().input_status!, input_fingerprint: context,
        evidence_review: { context_fingerprint: context, issues: [issueOf], pending_count: 1, quantity_blocking: true }, ...patch });
    const read = { ...member(), pos_z: -0.675, input_status: status('before') } as unknown as Member;
    const saved = { ...read, input_status: status('after') } as unknown as Member;
    const withProof = (note: string, patch: Record<string, unknown> = {}) => ({ ...saved, input_status: status('after', patch, {
        ...conflict, resolved: true, state: 'resolved',
        resolution: { note, source_drawing_id: 'd1', source_page: 2, user_id: 'u1', registered_at: 'x' } }) });

    it('採用の記録 → 項目ごとの根拠 → 確認 を別々の要求で送る', async () => {
        useProjectStore.setState({ currentProject: project('p1', [read]) });
        mocks.patch.mockResolvedValueOnce({ data: saved })
            .mockImplementationOnce(async (_id, body) => ({ data: withProof(body.evidence_resolutions[0].note) }))
            .mockImplementationOnce(async () => ({ data: withProof('n', { is_confirmed: true }) }));
        await expect(useProjectStore.getState().settleReading('m1')).resolves.toBe(true);
        const [record, proof, confirm] = mocks.patch.mock.calls.map(call => call[1]);
        expect(record.changes.properties.input_review).toMatchObject({ dimensions_checked: true, position_checked: true, level_value_m: -0.45 });
        expect([record.confirm_input, record.evidence_resolutions, record.expected_input_fingerprint]).toEqual([undefined, undefined, 'before']);
        expect(proof.evidence_resolutions[0]).toMatchObject({ issue_id: 'c1', source_drawing_id: 'd1', source_page: 2 });
        expect(proof.evidence_resolutions[0].note).toContain('候補が 2 つ');
        expect(proof.expected_input_fingerprint).toBe('after');
        expect(confirm).toEqual({ changes: {}, expected: {}, confirm_input: true, expected_input_fingerprint: 'after' });
    });
    it('根拠を登録できなければ、確認まで進めない', async () => {
        useProjectStore.setState({ currentProject: project('p1', [read]) });
        mocks.patch.mockResolvedValueOnce({ data: saved }).mockRejectedValueOnce(new Error('offline'));
        await expect(useProjectStore.getState().settleReading('m1')).resolves.toBe(false);
        expect(mocks.patch).toHaveBeenCalledTimes(2);
    });
    it('ほかの記録の問題がある・寸法が足りない部材は、何も送らない', async () => {
        const tile = { ...read, input_status: status('before', {}, { ...conflict, code: 'tile.width' }) } as unknown as Member;
        useProjectStore.setState({ currentProject: project('p1', [tile]) });
        await expect(useProjectStore.getState().settleReading('m1')).resolves.toBe(false);
        const short = { ...read, input_status: status('before', { missing_fields: ['height'] }) } as unknown as Member;
        useProjectStore.setState({ currentProject: project('p1', [short]) });
        await expect(useProjectStore.getState().settleReading('m1')).resolves.toBe(false);
        expect(mocks.patch).not.toHaveBeenCalled();
    });
});
