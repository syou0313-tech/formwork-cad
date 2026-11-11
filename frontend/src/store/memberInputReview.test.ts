import { beforeEach, describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ patch: vi.fn(), batchPatch: vi.fn(), get: vi.fn(), projectGet: vi.fn() }));
vi.mock('@/services/api', () => ({ membersApi: mocks, projectsApi: { get: mocks.projectGet }, calculationApi: { get: vi.fn() } }));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), warning: vi.fn(), success: vi.fn() } }));
import { useProjectStore, type Member } from './useProjectStore';
import { isInputConfirmed, needsInputReview } from '@/utils/memberInputStatus';
const status = { required_fields: ['width', 'height', 'depth'], missing_fields: [], issues: [], confirmation_required: true, can_confirm: true, is_confirmed: false, input_fingerprint: 'fp-before' };
const member = (id: string, extra: Partial<Member> = {}): Member => ({ id, name: id, type: 'FGB', width: .6, height: 2.4, depth: 4,
    pos_x: 1, pos_y: 2, pos_z: 0, input_status: { ...status }, ...extra });
const setMembers = (members: Member[]) => useProjectStore.setState({ currentFloorId: 'f1', currentProject: { id: 'p1', name: 'test', floors: [{ id: 'f1', name: '1F', elevation: 0, members, grids: [] }] } });
beforeEach(() => { vi.clearAllMocks(); mocks.projectGet.mockResolvedValue({ data: { settings: {} } }); });

describe('入力確認のサーバー状態', () => {
    it('高い確信度も確認対象に含み、旧is_confirmedより現在入力の判定を優先する', () => {
        const current = member('m1', { confidence_score: .99, is_confirmed: true });
        expect(isInputConfirmed(current)).toBe(false); expect(needsInputReview(current)).toBe(true);
    });
    it('通常保存は明示確認を送らず、サーバーの未確認結果を反映する', async () => {
        const before = member('m1', { is_confirmed: true }); setMembers([before]);
        mocks.patch.mockResolvedValue({ data: { ...before, name: 'changed', is_confirmed: false } });
        expect(await useProjectStore.getState().updateMember('m1', { name: 'changed' })).toBe(true);
        expect(mocks.patch.mock.calls[0][1]).toEqual({ changes: { name: 'changed' }, expected: { name: 'm1' } });
        expect(useProjectStore.getState().currentProject?.floors[0].members[0].is_confirmed).toBe(false);
    });
    it('明示確認は1要求のみでサーバーの換算中心と確認状態を反映する', async () => {
        const before = member('m1'); setMembers([before]);
        mocks.patch.mockResolvedValue({ data: { ...before, pos_z: -1.55, is_confirmed: true, input_status: { ...status, is_confirmed: true } } });
        expect(await useProjectStore.getState().confirmMemberInput('m1')).toBe(true);
        expect(mocks.patch).toHaveBeenCalledOnce();
        expect(mocks.patch.mock.calls[0][1]).toEqual({ changes: {}, expected: {}, confirm_input: true, expected_input_fingerprint: 'fp-before' });
        expect(useProjectStore.getState().currentProject?.floors[0].members[0].pos_z).toBe(-1.55);
    });
    it('一括確認の成功・失敗・未入力対象外を分離し、失敗部材を確認済みにしない', async () => {
        const m1 = member('m1'), m2 = member('m2'), m3 = member('m3', { input_status: { ...status, can_confirm: false, missing_fields: ['height'] } });
        setMembers([m1, m2, m3]);
        mocks.patch.mockResolvedValueOnce({ data: { ...m1, input_status: { ...status, is_confirmed: true } } }).mockRejectedValueOnce(new Error('offline'));
        expect(await useProjectStore.getState().bulkConfirmMembers(['m1', 'm2', 'm3'])).toEqual({ confirmed: 1, failed: 1, skipped: 1 });
        const members = useProjectStore.getState().currentProject!.floors[0].members;
        expect(members.map(isInputConfirmed)).toEqual([true, false, false]);
        expect(mocks.patch).toHaveBeenCalledTimes(2);
    });
    it('読取確認のまとめての確認は、1 件ずつ根拠の登録が要る部材を外して数を返す（全部か無かの要求を断らせない）', async () => {
        // 確認で解決する項目（typed_input）だけの部材は送る。根拠の登録が要る項目（drawing_evidence）が未解決の部材は送らない
        const typed = { id: 'e1', code: 'depth', message: '奥行', resolved: false, state: 'pending', resolution_kind: 'typed_input' };
        const record = { id: 'e2', code: 'tile.input_evidence', message: '記録', resolved: false, state: 'pending', resolution_kind: 'drawing_evidence' };
        const review = (issues: unknown[]) => ({ context_fingerprint: 'c', issues, pending_count: issues.length, quantity_blocking: issues.length > 0 });
        const ok = member('m1', { pos_z: 1.2, input_status: { ...status, evidence_review: review([typed]) } } as Partial<Member>);
        const needs = member('m2', { pos_z: 1.2, input_status: { ...status, evidence_review: review([typed, record]) } } as Partial<Member>);
        const noTop = member('m3', { pos_z: 0 });
        setMembers([ok, needs, noTop]);
        mocks.batchPatch.mockResolvedValue({ data: { members: [{ ...ok, is_confirmed: true, input_status: { ...status, is_confirmed: true } }] } });
        expect(await useProjectStore.getState().confirmReadings(['m1', 'm2', 'm3'])).toEqual({ confirmed: 1, skipped: 1, needsEvidence: 1 });
        expect(mocks.batchPatch).toHaveBeenCalledOnce();
        expect(mocks.batchPatch.mock.calls[0][1].map((item: { member_id: string }) => item.member_id)).toEqual(['m1']);
        expect(mocks.batchPatch.mock.calls[0][1][0]).toMatchObject({ confirm_input: true, expected_input_fingerprint: 'fp-before' });

        // 送れる部材が 1 つも無ければ、要求を送らない
        vi.clearAllMocks();
        setMembers([needs]);
        expect(await useProjectStore.getState().confirmReadings(['m2'])).toEqual({ confirmed: 0, skipped: 0, needsEvidence: 1 });
        expect(mocks.batchPatch).not.toHaveBeenCalled();
    });
    it('遅れて到着した別案件の確認応答で移動先を上書きしない', async () => {
        setMembers([member('m1')]); let resolve!: (value: unknown) => void;
        mocks.patch.mockReturnValue(new Promise(done => { resolve = done; }));
        const pending = useProjectStore.getState().confirmMemberInput('m1');
        useProjectStore.setState({ currentProject: { id: 'p2', name: 'next', floors: [] } });
        resolve({ data: member('m1', { input_status: { ...status, is_confirmed: true } }) }); await pending;
        expect(useProjectStore.getState().currentProject?.id).toBe('p2');
        expect(useProjectStore.getState().currentProject?.floors).toEqual([]);
    });
    it('見ていた入力が他の人に変えられていたら確認済みにせず、確認画面に積み、上書きの道を出さない', async () => {
        setMembers([member('m1')]);
        mocks.patch.mockRejectedValue({ response: { status: 409, data: { error: { code: 'MEMBER_CHANGE_CONFLICT', message: '重なり', details: {
            conflicts: [{ member_id: 'm1', member_name: 'm1', field: 'input_fingerprint', property_key: null, expected: 'fp-before', current: 'fp-after', requested: null }],
            members: [member('m1', { width: .7, input_status: { ...status, input_fingerprint: 'fp-after' } })],
        } } } } });
        expect(await useProjectStore.getState().confirmMemberInput('m1')).toBe(false);
        const state = useProjectStore.getState();
        expect(isInputConfirmed(state.currentProject!.floors[0].members[0])).toBe(false);
        expect(state.currentProject!.floors[0].members[0].width).toBe(.7);
        expect(state.memberConflicts[0].allowOverwrite).toBe(false);
        useProjectStore.setState({ memberConflicts: [] });
    });
    it('フォームの保存は見せていた値と指紋で照合する（ストアに届いた新しい値を見たことにしない）', async () => {
        const stored = member('m1', { depth: 8, input_status: { ...status, input_fingerprint: 'fp-store' } }); setMembers([stored]);
        mocks.patch.mockResolvedValue({ data: { ...stored, depth: 6.5 } });
        const saved = await useProjectStore.getState().submitMemberReview('m1', { depth: 6.5 }, {
            confirm: false, seen: { values: { depth: 4 }, properties: { input_review: null }, inputFingerprint: 'fp-form' },
        });
        expect(saved?.depth).toBe(6.5);
        expect(mocks.patch.mock.calls[0][1]).toEqual({ changes: { depth: 6.5 }, expected: { depth: 4 }, expected_input_fingerprint: 'fp-form' });
    });
    it('フォームの確認も見せていた指紋で送り、応答の部材を返す', async () => {
        const stored = member('m1', { input_status: { ...status, input_fingerprint: 'fp-store' } }); setMembers([stored]);
        const confirmed = { ...stored, input_status: { ...status, is_confirmed: true } };
        mocks.patch.mockResolvedValue({ data: confirmed });
        const saved = await useProjectStore.getState().submitMemberReview('m1', {}, { confirm: true, seen: { inputFingerprint: 'fp-form' } });
        expect(saved).toEqual(confirmed);
        expect(mocks.patch.mock.calls[0][1]).toEqual({ changes: {}, expected: {}, confirm_input: true, expected_input_fingerprint: 'fp-form' });
    });
    it('フォームの保存が重なったら確認画面に積み、上書きの道を出す。部材を返さない', async () => {
        setMembers([member('m1')]);
        mocks.patch.mockRejectedValue({ response: { status: 409, data: { error: { code: 'MEMBER_CHANGE_CONFLICT', message: '重なり', details: {
            conflicts: [{ member_id: 'm1', member_name: 'm1', field: 'depth', property_key: null, expected: 4, current: 8, requested: 6.5 }],
            members: [member('m1', { depth: 8, input_status: { ...status, input_fingerprint: 'fp-after' } })],
        } } } } });
        const saved = await useProjectStore.getState().submitMemberReview('m1', { depth: 6.5 }, { confirm: false, seen: { values: { depth: 4 }, inputFingerprint: 'fp-before' } });
        expect(saved).toBeNull();
        const state = useProjectStore.getState();
        expect(state.memberConflicts).toHaveLength(1);
        expect(state.memberConflicts[0].allowOverwrite).toBe(true);
        expect(state.currentProject!.floors[0].members[0].depth).toBe(8);
        expect(state.currentProject!.floors[0].members[0].input_status?.input_fingerprint).toBe('fp-after');
        await state.resolveMemberConflict(state.memberConflicts[0].id, 'discard');
    });
    it('変更のないフォームの保存は要求を送らない', async () => {
        const stored = member('m1'); setMembers([stored]);
        expect(await useProjectStore.getState().submitMemberReview('m1', { depth: 4 }, { confirm: false })).toEqual(stored);
        expect(mocks.patch).not.toHaveBeenCalled();
    });
});
