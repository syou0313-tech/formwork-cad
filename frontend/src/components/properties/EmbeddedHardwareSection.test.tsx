/** 打込み金物手間（案件の設定）の保存の後に、要再計算の印をすぐ読み直す（2026-11-11）。 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    update: vi.fn(),
    setProject: vi.fn(),
    refreshProjectStatus: vi.fn(),
    project: null as Record<string, unknown> | null,
}));

vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));
vi.mock('@/services/api', () => ({ projectsApi: { update: mocks.update } }));
vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: () => ({
        currentProject: mocks.project,
        setProject: mocks.setProject,
        refreshProjectStatus: mocks.refreshProjectStatus,
    }),
}));

import { EmbeddedHardwareSection } from './EmbeddedHardwareSection';

describe('打込み金物手間の保存', () => {
    beforeEach(() => {
        mocks.update.mockReset().mockResolvedValue({});
        mocks.setProject.mockReset();
        mocks.refreshProjectStatus.mockReset().mockResolvedValue(undefined);
        mocks.project = { id: 'p1', settings: { safety_factor: 1.0 } };
    });

    it('保存できたら要再計算の印を読み直す（印はサーバーが立てる）', async () => {
        render(<EmbeddedHardwareSection />);
        fireEvent.change(screen.getAllByRole('spinbutton')[0], { target: { value: '3' } });

        await waitFor(() => expect(mocks.refreshProjectStatus).toHaveBeenCalledTimes(1));
        const [projectId, body] = mocks.update.mock.calls[0] as [string, { settings: Record<string, unknown> }];
        expect(projectId).toBe('p1');
        expect(body.settings.embedded_hardware).toEqual(expect.arrayContaining([
            expect.objectContaining({ type: 'タラップ', quantity: 3 }),
        ]));
        // 他の設定は巻き添えで消さない
        expect(body.settings.safety_factor).toBe(1.0);
    });

    it('保存に失敗したら読み直さない', async () => {
        mocks.update.mockReset().mockRejectedValue(new Error('offline'));
        render(<EmbeddedHardwareSection />);
        fireEvent.change(screen.getAllByRole('spinbutton')[1], { target: { value: '2' } });

        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(1));
        await Promise.resolve();
        expect(mocks.refreshProjectStatus).not.toHaveBeenCalled();
        expect(mocks.setProject).not.toHaveBeenCalled();
    });
});
