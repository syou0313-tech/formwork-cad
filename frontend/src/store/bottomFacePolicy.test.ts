/**
 * 底盤の提案の 1 クリック（ストアの applyBottomFacePolicy・2026-11-11）
 *
 * - 階ごとに 1 回の一括変更（PATCH /api/floors/{floor_id}/members/bulk-update）へ分ける
 * - 書けた階の部材を読み直し、要再計算の印と積算準備を取り直す
 * - 1 つの階の失敗で他の階を止めない。失敗は理由を通知し、書けなかった件数として返す
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Member, Project } from './useProjectStore';

const mocks = vi.hoisted(() => ({
    bulkUpdate: vi.fn(),
    list: vi.fn(),
    projectGet: vi.fn(),
    calculationGet: vi.fn(),
    toastError: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: { error: mocks.toastError, success: vi.fn(), warning: vi.fn(), info: vi.fn(), dismiss: vi.fn() },
}));
vi.mock('@/services/api', () => ({
    projectsApi: { get: mocks.projectGet },
    calculationApi: { get: mocks.calculationGet },
    membersApi: { bulkUpdate: mocks.bulkUpdate, list: mocks.list },
}));

import { useProjectStore } from './useProjectStore';

const slab = (id: string, floorId: string, policy: Member['bottom_face_policy'] = null) => ({
    id, name: id.toUpperCase(), type: 'SLB', pos_x: 0, pos_y: 0, pos_z: 0, bottom_face_policy: policy, floor_id: floorId,
}) as unknown as Member;

function project(): Project {
    return {
        id: 'p1', name: '案件1', settings: {}, calculation_stale_at: null,
        floors: [
            { id: 'f1', name: '1F', elevation: 0, members: [slab('fs1', 'f1'), slab('fs2', 'f1')], grids: [] },
            { id: 'f0', name: '基礎', elevation: -1, members: [slab('fs3', 'f0')], grids: [] },
        ],
    };
}

const STALE_AT = '2026-11-11T04:00:00Z';

beforeEach(() => {
    vi.clearAllMocks();
    useProjectStore.setState({ currentProject: project(), currentFloorId: 'f1', readinessRevision: 0 });
    mocks.bulkUpdate.mockImplementation(async (_floorId: string, memberIds: string[]) => ({
        message: '', updated_count: memberIds.length, skipped_count: 0, updated_fields: ['bottom_face_policy'],
    }));
    mocks.list.mockImplementation(async (floorId: string) => ({
        data: { members: project().floors.find(f => f.id === floorId)!.members.map(m => ({ ...m, bottom_face_policy: 'exclude' })) },
    }));
    mocks.projectGet.mockResolvedValue({ data: { settings: {}, calculation_stale_at: STALE_AT, calculation_stale_reason: '部材' } });
});

describe('applyBottomFacePolicy', () => {
    it('階ごとに 1 回ずつ送り、同じ部材を二度送らない', async () => {
        const result = await useProjectStore.getState().applyBottomFacePolicy([
            { floorId: 'f1', memberId: 'fs1' },
            { floorId: 'f0', memberId: 'fs3' },
            { floorId: 'f1', memberId: 'fs2' },
            { floorId: 'f1', memberId: 'fs1' },
        ], 'exclude');

        expect(mocks.bulkUpdate).toHaveBeenCalledTimes(2);
        expect(mocks.bulkUpdate).toHaveBeenNthCalledWith(1, 'f1', ['fs1', 'fs2'], { bottom_face_policy: 'exclude' });
        expect(mocks.bulkUpdate).toHaveBeenNthCalledWith(2, 'f0', ['fs3'], { bottom_face_policy: 'exclude' });
        expect(result).toEqual({ updated: 3, skipped: 0, failed: 0 });
    });

    it('書けた階の部材を読み直し、要再計算の印と積算準備を取り直す', async () => {
        await useProjectStore.getState().applyBottomFacePolicy([
            { floorId: 'f1', memberId: 'fs1' }, { floorId: 'f0', memberId: 'fs3' },
        ], 'exclude');

        expect(mocks.list).toHaveBeenCalledWith('f1');
        expect(mocks.list).toHaveBeenCalledWith('f0');
        const state = useProjectStore.getState();
        const policies = state.currentProject!.floors.flatMap(f => f.members.map(m => [m.id, m.bottom_face_policy]));
        expect(policies).toEqual([['fs1', 'exclude'], ['fs2', 'exclude'], ['fs3', 'exclude']]);
        expect(mocks.projectGet).toHaveBeenCalledWith('p1');
        expect(state.currentProject!.calculation_stale_at).toBe(STALE_AT);
        expect(state.readinessRevision).toBe(1);
        // 読み直しは書いた後
        expect(mocks.bulkUpdate.mock.invocationCallOrder[1]).toBeLessThan(mocks.list.mock.invocationCallOrder[0]);
    });

    it('1 つの階が失敗しても他の階は書き、失敗の理由を通知して件数で返す', async () => {
        mocks.bulkUpdate.mockImplementation(async (floorId: string, memberIds: string[]) => {
            if (floorId === 'f1') {
                throw { response: { status: 409, data: { detail: 'このプロジェクトは承認（確定）済みのため変更できません。' } } };
            }
            return { message: '', updated_count: memberIds.length, skipped_count: 0, updated_fields: [] };
        });
        const result = await useProjectStore.getState().applyBottomFacePolicy([
            { floorId: 'f1', memberId: 'fs1' }, { floorId: 'f1', memberId: 'fs2' }, { floorId: 'f0', memberId: 'fs3' },
        ], 'exclude');

        expect(result).toEqual({ updated: 1, skipped: 0, failed: 2 });
        expect(mocks.toastError).toHaveBeenCalledWith(
            'このプロジェクトは承認（確定）済みのため変更できません。', expect.anything());
        // 書けなかった階は読み直さない
        expect(mocks.list).toHaveBeenCalledTimes(1);
        expect(mocks.list).toHaveBeenCalledWith('f0');
        expect(useProjectStore.getState().readinessRevision).toBe(1);
    });

    it('ロック中で飛ばされた件数を返す。何も書けなければ部材も印も読み直さない', async () => {
        mocks.bulkUpdate.mockResolvedValue({ message: '', updated_count: 0, skipped_count: 1, updated_fields: [] });
        const result = await useProjectStore.getState().applyBottomFacePolicy([{ floorId: 'f1', memberId: 'fs1' }], 'exclude');

        expect(result).toEqual({ updated: 0, skipped: 1, failed: 0 });
        expect(mocks.list).not.toHaveBeenCalled();
        expect(mocks.projectGet).not.toHaveBeenCalled();
        // 積算準備は取り直す（画面の候補をサーバーの今に揃える）
        expect(useProjectStore.getState().readinessRevision).toBe(1);
    });

    it('案件を開いていなければ何もしない', async () => {
        useProjectStore.setState({ currentProject: null });
        const result = await useProjectStore.getState().applyBottomFacePolicy([{ floorId: 'f1', memberId: 'fs1' }], 'exclude');
        expect(result).toEqual({ updated: 0, skipped: 0, failed: 0 });
        expect(mocks.bulkUpdate).not.toHaveBeenCalled();
    });
});
