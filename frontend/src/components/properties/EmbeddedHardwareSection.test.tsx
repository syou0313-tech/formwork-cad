/** 打込み金物の入力確定・保存順序・案件切替（2026-12-15）。 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

type ProjectFixture = { id: string; settings: Record<string, unknown>; description?: string };
type HardwareItem = { type: string; quantity: number; unit: string };

const mocks = vi.hoisted(() => ({
    update: vi.fn(),
    setProject: vi.fn(),
    refreshProjectStatus: vi.fn(),
    project: null as ProjectFixture | null,
    state: null as unknown,
    listeners: new Set<() => void>(),
    notifyApiError: vi.fn(),
}));

vi.mock('sonner', () => ({ toast: { error: vi.fn() } }));
vi.mock('@/constants/errorMessages', () => ({ notifyApiError: mocks.notifyApiError }));
vi.mock('@/services/api', () => ({ projectsApi: { update: mocks.update } }));
vi.mock('@/store/useProjectStore', async () => {
    const { useSyncExternalStore } = await import('react');
    return {
        useProjectStore: Object.assign(() => useSyncExternalStore(
            (listener) => {
                mocks.listeners.add(listener);
                return () => { mocks.listeners.delete(listener); };
            },
            () => mocks.state,
        ), { getState: () => mocks.state }),
    };
});

import { EmbeddedHardwareSection } from './EmbeddedHardwareSection';

function setCurrentProject(project: ProjectFixture | null) {
    mocks.project = project;
    mocks.state = {
        currentProject: project,
        setProject: mocks.setProject,
        refreshProjectStatus: mocks.refreshProjectStatus,
    };
    mocks.listeners.forEach(listener => listener());
}

function deferred() {
    let resolve!: (value: unknown) => void;
    let reject!: (reason: unknown) => void;
    const promise = new Promise<unknown>((yes, no) => { resolve = yes; reject = no; });
    return { promise, resolve, reject };
}

function fields(container: HTMLElement) {
    return Array.from(container.querySelectorAll('input'));
}

function commit(input: HTMLInputElement, value: string) {
    fireEvent.change(input, { target: { value } });
    fireEvent.blur(input);
}

describe('打込み金物手間の保存', () => {
    beforeEach(() => {
        mocks.update.mockReset().mockResolvedValue({ data: {} });
        mocks.setProject.mockReset().mockImplementation(setCurrentProject);
        mocks.refreshProjectStatus.mockReset().mockResolvedValue(undefined);
        mocks.notifyApiError.mockReset();
        setCurrentProject({ id: 'p1', settings: { safety_factor: 1.0 } });
    });

    afterEach(cleanup);

    it('保存できたら要再計算の印を読み直し、打込み金物だけを送る', async () => {
        const { container } = render(<EmbeddedHardwareSection />);
        commit(fields(container)[0], '3');

        await waitFor(() => expect(mocks.refreshProjectStatus).toHaveBeenCalledTimes(1));
        const [projectId, body] = mocks.update.mock.calls[0] as [string, { settings: Record<string, unknown> }];
        expect(projectId).toBe('p1');
        expect(body.settings.embedded_hardware).toEqual(expect.arrayContaining([
            expect.objectContaining({ type: 'タラップ', quantity: 3 }),
        ]));
        // settings は API がマージする。無関係な設定の古い写しで上書きしない。
        expect(Object.keys(body.settings)).toEqual(['embedded_hardware']);
        expect(mocks.project?.settings.safety_factor).toBe(1.0);
    });

    it('保存に失敗したら読み直さず、画面を最後に保存できた数量へ戻す', async () => {
        mocks.update.mockRejectedValueOnce(new Error('offline'));
        const { container } = render(<EmbeddedHardwareSection />);
        commit(fields(container)[1], '2');

        await waitFor(() => expect(mocks.notifyApiError).toHaveBeenCalledTimes(1));
        expect(mocks.refreshProjectStatus).not.toHaveBeenCalled();
        expect(mocks.setProject).not.toHaveBeenCalled();
        expect(fields(container)[1].value).toBe('0');
    });

    it('先の保存が遅れても、連続入力した両方の数量を保存する', async () => {
        const first = deferred();
        let persisted: HardwareItem[] = [];
        mocks.update.mockImplementationOnce(async (_id, body) => {
            await first.promise;
            persisted = body.settings.embedded_hardware;
            return { data: {} };
        }).mockImplementation(async (_id, body) => {
            persisted = body.settings.embedded_hardware;
            return { data: {} };
        });
        const { container } = render(<EmbeddedHardwareSection />);
        commit(fields(container)[0], '3');
        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(1));
        commit(fields(container)[1], '2');

        await act(async () => { first.resolve({}); });
        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(2));
        await waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument());
        expect(mocks.update.mock.calls[0][1].expected_embedded_hardware).toBeNull();
        expect(mocks.update.mock.calls[1][1].expected_embedded_hardware)
            .toEqual(mocks.update.mock.calls[0][1].settings.embedded_hardware);
        expect(persisted).toEqual(expect.arrayContaining([
            expect.objectContaining({ type: 'タラップ', quantity: 3 }),
            expect.objectContaining({ type: 'マンホール', quantity: 2 }),
        ]));
        expect(fields(container).slice(0, 2).map(input => input.value)).toEqual(['3', '2']);
    });

    it('保存中に別の案件へ移っても、遅れた応答で前の案件へ戻さない', async () => {
        const first = deferred();
        mocks.update.mockReturnValueOnce(first.promise);
        const { container } = render(<EmbeddedHardwareSection />);
        commit(fields(container)[0], '3');
        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(1));
        act(() => setCurrentProject({
            id: 'p2',
            settings: { embedded_hardware: [{ type: 'タラップ', quantity: 7, unit: '箇所' }] },
        }));

        await act(async () => { first.resolve({ data: {} }); });
        expect(mocks.project?.id).toBe('p2');
        expect(fields(container)[0].value).toBe('7');
        expect(mocks.setProject).not.toHaveBeenCalled();
        expect(mocks.refreshProjectStatus).not.toHaveBeenCalled();
    });

    it('A → B → A と戻って追加入力しても、旧画面の保存が新しい入力を消さない', async () => {
        const first = deferred();
        const second = deferred();
        let persisted: HardwareItem[] = [];
        mocks.update.mockImplementationOnce(async (_id, body) => {
            await first.promise;
            persisted = body.settings.embedded_hardware;
            return { data: {} };
        }).mockImplementationOnce(async (_id, body) => {
            await second.promise;
            persisted = body.settings.embedded_hardware;
            return { data: {} };
        });
        const { container } = render(<EmbeddedHardwareSection />);
        commit(fields(container)[0], '3');
        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(1));
        act(() => setCurrentProject({ id: 'p2', settings: {} }));
        act(() => setCurrentProject({ id: 'p1', description: '戻った後の案件', settings: {} }));
        const quantityAfterReturning = fields(container)[0].value;
        commit(fields(container)[1], '2');

        await act(async () => { first.resolve({}); });
        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(2));
        const quantitiesBeforeLastSave = fields(container).slice(0, 2).map(input => input.value);
        const storeWritesBeforeLastSave = mocks.setProject.mock.calls.length;
        await act(async () => { second.resolve({}); });

        expect(quantityAfterReturning).toBe('3');
        expect(quantitiesBeforeLastSave).toEqual(['3', '2']);
        expect(storeWritesBeforeLastSave).toBe(0);
        expect(persisted).toEqual(expect.arrayContaining([
            expect.objectContaining({ type: 'タラップ', quantity: 3 }),
            expect.objectContaining({ type: 'マンホール', quantity: 2 }),
        ]));
        expect(mocks.project?.description).toBe('戻った後の案件');
        expect(mocks.refreshProjectStatus).toHaveBeenCalledTimes(1);
    });

    it('保存中の案件へ戻った画面は、追加入力がなくても保存完了へ追従する', async () => {
        const first = deferred();
        mocks.update.mockReturnValueOnce(first.promise);
        const { container } = render(<EmbeddedHardwareSection />);
        commit(fields(container)[0], '3');
        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(1));
        act(() => setCurrentProject({ id: 'p2', settings: {} }));
        act(() => setCurrentProject({ id: 'p1', description: '戻った後の案件', settings: {} }));

        await act(async () => { first.resolve({ data: {} }); });
        expect(fields(container)[0].value).toBe('3');
        expect(mocks.project?.description).toBe('戻った後の案件');
        expect(screen.queryByRole('status')).not.toBeInTheDocument();
        expect(mocks.refreshProjectStatus).toHaveBeenCalledTimes(1);
    });

    it('保存中の状態再取得で入力を消さず、別の設定と案件情報も保つ', async () => {
        const first = deferred();
        mocks.update.mockReturnValueOnce(first.promise);
        const { container } = render(<EmbeddedHardwareSection />);
        commit(fields(container)[0], '3');
        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(1));
        act(() => setCurrentProject({
            id: 'p1', description: '更新した案件説明', settings: { safety_factor: 1.2 },
        }));
        const quantityWhileSaving = fields(container)[0].value;

        await act(async () => { first.resolve({ data: {} }); });
        expect(quantityWhileSaving).toBe('3');
        expect(mocks.project?.settings.safety_factor).toBe(1.2);
        expect(mocks.project?.description).toBe('更新した案件説明');
        expect(fields(container)[0].value).toBe('3');
    });

    it('後続の保存に失敗したら、先に保存できた数量へ戻して状態を読み直す', async () => {
        const first = deferred();
        mocks.update.mockReturnValueOnce(first.promise).mockRejectedValueOnce(new Error('offline'));
        const { container } = render(<EmbeddedHardwareSection />);
        commit(fields(container)[0], '3');
        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(1));
        commit(fields(container)[1], '2');

        await act(async () => { first.resolve({ data: {} }); });
        await waitFor(() => expect(mocks.notifyApiError).toHaveBeenCalledTimes(1));
        expect(fields(container).slice(0, 2).map(input => input.value)).toEqual(['3', '0']);
        expect(mocks.project?.settings.embedded_hardware).toEqual(expect.arrayContaining([
            expect.objectContaining({ type: 'タラップ', quantity: 3 }),
            expect.objectContaining({ type: 'マンホール', quantity: 0 }),
        ]));
        expect(mocks.refreshProjectStatus).toHaveBeenCalledTimes(1);
    });

    it.each(['1.5', '-1', ''])('数量「%s」を勝手に整数やゼロへ変換して保存しない', async (value) => {
        setCurrentProject({
            id: 'p1',
            settings: { embedded_hardware: [{ type: 'タラップ', quantity: 5, unit: '箇所' }] },
        });
        const { container } = render(<EmbeddedHardwareSection />);
        commit(fields(container)[0], value);

        await act(async () => { await Promise.resolve(); });
        expect(mocks.update).not.toHaveBeenCalled();
        expect(fields(container)[0].value).toBe('5');
    });

    it('ゼロを明示して確定したときは保存する', async () => {
        setCurrentProject({
            id: 'p1',
            settings: { embedded_hardware: [{ type: 'タラップ', quantity: 5, unit: '箇所' }] },
        });
        const { container } = render(<EmbeddedHardwareSection />);
        commit(fields(container)[0], '0');

        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(1));
        expect(mocks.update.mock.calls[0][1].settings.embedded_hardware[0].quantity).toBe(0);
    });

    it('入力中は保存せず、Enter と blur が続いても一度だけ保存する', async () => {
        const { container } = render(<EmbeddedHardwareSection />);
        const input = fields(container)[0];
        fireEvent.change(input, { target: { value: '12' } });
        const callsBeforeCommit = mocks.update.mock.calls.length;
        fireEvent.keyDown(input, { key: 'Enter' });
        fireEvent.blur(input);

        await waitFor(() => expect(mocks.update).toHaveBeenCalledTimes(1));
        expect(callsBeforeCommit).toBe(0);
        expect(mocks.update.mock.calls[0][1].settings.embedded_hardware[0].quantity).toBe(12);
    });
});
