import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ success: vi.fn(), updateMember: vi.fn() }));
vi.mock('sonner', () => ({ toast: { success: mocks.success } }));
vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: { getState: () => ({ updateMember: mocks.updateMember }) },
}));

import { persistMemberPosition } from './persistMemberPosition';

describe('persistMemberPosition', () => {
    beforeEach(() => vi.clearAllMocks());

    it('保存できた時だけ成功を伝える', async () => {
        mocks.updateMember.mockResolvedValueOnce(true);
        await expect(persistMemberPosition('m1', { pos_x: 1 })).resolves.toBe(true);
        expect(mocks.updateMember).toHaveBeenCalledWith('m1', { pos_x: 1 });
        expect(mocks.success).toHaveBeenCalledWith('位置を保存しました');
    });

    it('保存できなかった時は「位置を保存しました」を出さない', async () => {
        mocks.updateMember.mockResolvedValueOnce(false);
        await expect(persistMemberPosition('m1', { pos_x: 1 })).resolves.toBe(false);
        expect(mocks.success).not.toHaveBeenCalled();
    });
});
