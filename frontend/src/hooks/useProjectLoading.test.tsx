import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
type ProjectData = { id: string; floors: { id: string }[] };
const mocks = vi.hoisted(() => ({
    state: { currentProject: null as ProjectData | null, currentFloorId: null as string | null,
        setProject: vi.fn(), setCurrentFloor: vi.fn(), setFloorMembers: vi.fn(), setError: vi.fn() },
    project: vi.fn(), members: vi.fn(),
}));
vi.mock('@/services/api', () => ({ projectsApi: { get: mocks.project }, membersApi: { list: mocks.members } }));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => mocks.state }));
import { useProjectLoading } from './useProjectLoading';
function deferred<T>() {
    let resolve!: (value: T) => void;
    let reject!: (error: Error) => void;
    const promise = new Promise<T>((yes, no) => { resolve = yes; reject = no; });
    return { promise, resolve, reject };
}
const project = (id = 'p1') => ({ data: { id, floors: [{ id: 'f1' }, { id: 'f2' }] } });
const members = (id: string) => ({ data: { members: [{ id }] } });
async function flush() { await act(async () => {}); }
beforeEach(() => {
    vi.resetAllMocks();
    mocks.state.currentProject = project().data;
    mocks.state.currentFloorId = 'f1';
    mocks.state.setProject.mockImplementation((value: ProjectData) => { mocks.state.currentProject = value; });
    mocks.state.setCurrentFloor.mockImplementation((value: string) => { mocks.state.currentFloorId = value; });
    mocks.project.mockResolvedValue(project());
    mocks.members.mockResolvedValue(members('current'));
});
afterEach(cleanup);

describe('useProjectLoading request lifetime', () => {
    it('does not use shared store members until current-scope project loading succeeds', async () => {
        const pending = deferred<ReturnType<typeof project>>();
        mocks.project.mockReturnValueOnce(pending.promise);
        const hook = renderHook(() => useProjectLoading({ projectId: 'p1', scopeKey: 'org-B' }));
        expect(hook.result.current.isProjectReady).toBe(false);
        expect(mocks.members).not.toHaveBeenCalled();
        await act(async () => pending.resolve(project()));
        expect(hook.result.current.isProjectReady).toBe(true);
        expect(mocks.members).toHaveBeenCalledWith('f1');
    });
    it.each(['success', 'failure'])('ignores old-identity project %s after a newer response', async outcome => {
        const pending = deferred<ReturnType<typeof project>>();
        mocks.project.mockReturnValueOnce(pending.promise);
        const hook = renderHook(({ scopeKey }) => useProjectLoading({ projectId: 'p1', scopeKey }), { initialProps: { scopeKey: 'org-A' } });
        hook.rerender({ scopeKey: 'org-B' }); await flush();
        await act(async () => {
            if (outcome === 'success') pending.resolve(project()); else pending.reject(new Error('old'));
        });
        expect(hook.result.current.isProjectReady).toBe(true);
        expect(mocks.state.setProject).toHaveBeenCalledTimes(1);
        expect(mocks.state.setError).not.toHaveBeenCalled();
    });
    it('ignores pending project success after unmount', async () => {
        const pending = deferred<ReturnType<typeof project>>();
        mocks.project.mockReturnValueOnce(pending.promise);
        const hook = renderHook(() => useProjectLoading({ projectId: 'p1' }));
        hook.unmount(); await act(async () => pending.resolve(project()));
        expect(mocks.state.setProject).not.toHaveBeenCalled();
        expect(mocks.state.setCurrentFloor).not.toHaveBeenCalled();
        expect(mocks.members).not.toHaveBeenCalled();
    });
    it('ignores a previous A response after A-B-A', async () => {
        const pending = deferred<ReturnType<typeof project>>();
        mocks.project.mockReturnValueOnce(pending.promise);
        const hook = renderHook(({ scopeKey }) => useProjectLoading({ projectId: 'p1', scopeKey }), { initialProps: { scopeKey: 'A' } });
        hook.rerender({ scopeKey: 'B' }); await flush(); hook.rerender({ scopeKey: 'A' }); await flush();
        expect(mocks.state.setProject).toHaveBeenCalledTimes(2);
        await act(async () => pending.resolve(project()));
        expect(mocks.state.setProject).toHaveBeenCalledTimes(2);
    });
    it.each(['success', 'failure'])('ignores earlier floor member %s', async outcome => {
        const pending = deferred<ReturnType<typeof members>>();
        mocks.members.mockReturnValueOnce(pending.promise);
        const hook = renderHook(() => useProjectLoading({ projectId: 'p1' })); await flush();
        mocks.state.currentFloorId = 'f2'; hook.rerender(); await flush();
        await act(async () => {
            if (outcome === 'success') pending.resolve(members('obsolete')); else pending.reject(new Error('old'));
        });
        expect(mocks.state.setFloorMembers).toHaveBeenCalledTimes(1);
        expect(mocks.state.setFloorMembers).toHaveBeenCalledWith('f2', [{ id: 'current' }]);
        expect(mocks.state.setError).not.toHaveBeenCalled();
    });
    it('does not persist members after unmount', async () => {
        const pending = deferred<ReturnType<typeof members>>();
        mocks.members.mockReturnValueOnce(pending.promise);
        const hook = renderHook(() => useProjectLoading({ projectId: 'p1' })); await flush(); hook.unmount();
        await act(async () => pending.resolve(members('obsolete')));
        expect(mocks.state.setFloorMembers).not.toHaveBeenCalled();
    });
    it('rejects a project response with a different ID', async () => {
        mocks.project.mockResolvedValueOnce(project('wrong'));
        const hook = renderHook(() => useProjectLoading({ projectId: 'p1' })); await flush();
        expect(hook.result.current.isProjectReady).toBe(false);
        expect(mocks.state.setProject).not.toHaveBeenCalled();
        expect(mocks.members).not.toHaveBeenCalled();
        expect(mocks.state.setError).toHaveBeenCalledTimes(1);
    });
});
