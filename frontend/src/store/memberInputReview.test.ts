import { beforeEach, describe, expect, it, vi } from 'vitest';
const mocks = vi.hoisted(() => ({ update: vi.fn(), confirmInput: vi.fn(), get: vi.fn(), projectGet: vi.fn() }));
vi.mock('@/services/api', () => ({ membersApi: mocks, projectsApi: { get: mocks.projectGet }, calculationApi: { get: vi.fn() } }));
vi.mock('sonner', () => ({ toast: { error: vi.fn(), warning: vi.fn(), success: vi.fn() } }));
import { useProjectStore, type Member } from './useProjectStore';
import { isInputConfirmed, needsInputReview } from '@/utils/memberInputStatus';
const status = { required_fields: ['width', 'height', 'depth'], missing_fields: [], issues: [], confirmation_required: true, can_confirm: true, is_confirmed: false };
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
        mocks.update.mockResolvedValue({ data: { ...before, name: 'changed', is_confirmed: false } });
        expect(await useProjectStore.getState().updateMember('m1', { name: 'changed' })).toBe(true);
        expect(mocks.update.mock.calls[0][1].confirm_input).toBe(false); expect(mocks.confirmInput).not.toHaveBeenCalled();
        expect(useProjectStore.getState().currentProject?.floors[0].members[0].is_confirmed).toBe(false);
    });
    it('明示確認は1要求のみでサーバーの換算中心と確認状態を反映する', async () => {
        const before = member('m1'); setMembers([before]);
        mocks.confirmInput.mockResolvedValue({ data: { ...before, pos_z: -1.55, is_confirmed: true, input_status: { ...status, is_confirmed: true } } });
        expect(await useProjectStore.getState().confirmMemberInput('m1')).toBe(true);
        expect(mocks.confirmInput).toHaveBeenCalledOnce(); expect(mocks.update).not.toHaveBeenCalled();
        expect(useProjectStore.getState().currentProject?.floors[0].members[0].pos_z).toBe(-1.55);
    });
    it('一括確認の成功・失敗・未入力対象外を分離し、失敗部材を確認済みにしない', async () => {
        const m1 = member('m1'), m2 = member('m2'), m3 = member('m3', { input_status: { ...status, can_confirm: false, missing_fields: ['height'] } });
        setMembers([m1, m2, m3]);
        mocks.confirmInput.mockResolvedValueOnce({ data: { ...m1, input_status: { ...status, is_confirmed: true } } }).mockRejectedValueOnce(new Error('offline'));
        expect(await useProjectStore.getState().bulkConfirmMembers(['m1', 'm2', 'm3'])).toEqual({ confirmed: 1, failed: 1, skipped: 1 });
        const members = useProjectStore.getState().currentProject!.floors[0].members;
        expect(members.map(isInputConfirmed)).toEqual([true, false, false]);
        expect(mocks.confirmInput).toHaveBeenCalledTimes(2);
    });
    it('遅れて到着した別案件の確認応答で移動先を上書きしない', async () => {
        setMembers([member('m1')]); let resolve!: (value: unknown) => void;
        mocks.confirmInput.mockReturnValue(new Promise(done => { resolve = done; }));
        const pending = useProjectStore.getState().confirmMemberInput('m1');
        useProjectStore.setState({ currentProject: { id: 'p2', name: 'next', floors: [] } });
        resolve({ data: member('m1', { input_status: { ...status, is_confirmed: true } }) }); await pending;
        expect(useProjectStore.getState().currentProject?.id).toBe('p2');
        expect(useProjectStore.getState().currentProject?.floors).toEqual([]);
    });
});
