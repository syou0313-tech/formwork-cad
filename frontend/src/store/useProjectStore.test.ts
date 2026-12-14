import { beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    projectGet: vi.fn(),
    calculationGet: vi.fn(),
    toastError: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: {
        error: mocks.toastError,
        success: vi.fn(),
        warning: vi.fn(),
    },
}));

vi.mock('@/services/api', () => ({
    projectsApi: { get: mocks.projectGet },
    calculationApi: { get: mocks.calculationGet },
    membersApi: {},
}));

import {
    CalculationResult,
    Project,
    useProjectStore,
} from './useProjectStore';

function project(id: string): Project {
    return { id, name: id, floors: [] };
}

function calculation(projectId: string, total: number): CalculationResult {
    return {
        project_id: projectId,
        total_formwork_area: total,
        total_concrete_volume: 0,
        by_floor: {},
        by_type: {},
        details: [],
    };
}

function deferred<T>() {
    let resolve!: (value: T) => void;
    const promise = new Promise<T>((resolvePromise) => {
        resolve = resolvePromise;
    });
    return { promise, resolve };
}

describe('useProjectStoreの保存後の状態再取得', () => {
    beforeEach(() => {
        vi.resetAllMocks();
        useProjectStore.setState({ currentProject: project('project-a') });
    });

    function hardwareProject(quantity: number): Project {
        return {
            ...project('project-a'),
            settings: { embedded_hardware: [{ type: 'タラップ', quantity, unit: '箇所' }] },
            calculation_stale_at: quantity === 0 ? null : '2026-12-15T00:00:00Z',
            calculation_stale_reason: quantity === 0 ? null : '打込み金物',
        };
    }

    it('保存後の読み直しがあれば、進行中の古い設定と印を途中でも反映しない', async () => {
        const oldResponse = deferred<{ data: Project }>();
        const freshResponse = deferred<{ data: Project }>();
        mocks.projectGet.mockReturnValueOnce(oldResponse.promise).mockReturnValueOnce(freshResponse.promise);
        useProjectStore.setState({ currentProject: hardwareProject(0) });
        const refresh = useProjectStore.getState().refreshProjectStatus();

        const saved = hardwareProject(3);
        useProjectStore.setState({ currentProject: saved });
        await useProjectStore.getState().refreshProjectStatus();
        oldResponse.resolve({ data: hardwareProject(0) });
        await Promise.resolve();
        const whileFreshIsPending = useProjectStore.getState().currentProject;
        freshResponse.resolve({ data: saved });
        await refresh;

        expect(mocks.projectGet).toHaveBeenCalledTimes(2);
        expect(whileFreshIsPending?.settings).toEqual(saved.settings);
        expect(whileFreshIsPending?.calculation_stale_at).toBe(saved.calculation_stale_at);
        expect(whileFreshIsPending?.calculation_stale_reason).toBe(saved.calculation_stale_reason);
        expect(useProjectStore.getState().currentProject?.settings).toEqual(saved.settings);
    });

    it('待機中の複数回の要求をまとめ、後続GET中の保存後にも最後の値だけを反映する', async () => {
        const first = deferred<{ data: Project }>();
        const second = deferred<{ data: Project }>();
        const third = deferred<{ data: Project }>();
        mocks.projectGet.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
            .mockReturnValueOnce(third.promise);
        useProjectStore.setState({ currentProject: hardwareProject(0) });
        const refresh = useProjectStore.getState().refreshProjectStatus();
        useProjectStore.setState({ currentProject: hardwareProject(3) });
        await useProjectStore.getState().refreshProjectStatus();
        await useProjectStore.getState().refreshProjectStatus();
        const callsWhileFirstIsPending = mocks.projectGet.mock.calls.length;

        first.resolve({ data: hardwareProject(0) });
        await Promise.resolve();
        const afterFirst = useProjectStore.getState().currentProject?.settings;
        useProjectStore.setState({ currentProject: hardwareProject(5) });
        await useProjectStore.getState().refreshProjectStatus();
        await useProjectStore.getState().refreshProjectStatus();
        const callsWhileSecondIsPending = mocks.projectGet.mock.calls.length;
        second.resolve({ data: hardwareProject(3) });
        await Promise.resolve();
        const afterSecond = useProjectStore.getState().currentProject?.settings;
        third.resolve({ data: hardwareProject(5) });
        await refresh;

        expect(callsWhileFirstIsPending).toBe(1);
        expect(callsWhileSecondIsPending).toBe(2);
        expect(mocks.projectGet).toHaveBeenCalledTimes(3);
        expect(afterFirst).toEqual(hardwareProject(3).settings);
        expect(afterSecond).toEqual(hardwareProject(5).settings);
        expect(useProjectStore.getState().currentProject?.settings).toEqual(hardwareProject(5).settings);
    });

    it('後続要求がなければ、設定と印を取得して部材を保持する', async () => {
        const current = project('project-a');
        const fresh = hardwareProject(3);
        useProjectStore.setState({ currentProject: current });
        mocks.projectGet.mockResolvedValueOnce({ data: fresh });

        await useProjectStore.getState().refreshProjectStatus();

        const updated = useProjectStore.getState().currentProject;
        expect(mocks.projectGet).toHaveBeenCalledTimes(1);
        expect(updated?.settings).toEqual(fresh.settings);
        expect(updated?.calculation_stale_at).toBe(fresh.calculation_stale_at);
        expect(updated?.calculation_stale_reason).toBe(fresh.calculation_stale_reason);
        expect(updated?.floors).toBe(current.floors);
    });

    it('待機中に案件が切り替わったら、新しい案件を読み直す', async () => {
        const oldResponse = deferred<{ data: Project }>();
        const newResponse = deferred<{ data: Project }>();
        mocks.projectGet.mockReturnValueOnce(oldResponse.promise).mockReturnValueOnce(newResponse.promise);
        const refresh = useProjectStore.getState().refreshProjectStatus();
        const current = { ...project('project-b'), settings: { safety_factor: 1.2 } };
        useProjectStore.setState({ currentProject: current });
        await useProjectStore.getState().refreshProjectStatus();
        oldResponse.resolve({ data: hardwareProject(3) });
        await Promise.resolve();
        const whileNewIsPending = useProjectStore.getState().currentProject;
        newResponse.resolve({ data: current });
        await refresh;

        expect(mocks.projectGet.mock.calls.map(([id]) => id)).toEqual(['project-a', 'project-b']);
        expect(whileNewIsPending).toBe(current);
        expect(useProjectStore.getState().currentProject?.id).toBe('project-b');
        expect(useProjectStore.getState().currentProject?.settings).toEqual(current.settings);
    });
});

describe('useProjectStoreの案件別再取得', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        useProjectStore.setState({
            currentProject: null,
            calculationMode: 'standard',
            calculationResult: null,
            isLoading: false,
            error: null,
        });
        mocks.calculationGet.mockResolvedValue({
            data: calculation('project-a', 10),
        });
    });

    it('案件Aの遅延レスポンスで、移動後の案件Bを上書きしない', async () => {
        const response = deferred<{ data: Project }>();
        mocks.projectGet.mockReturnValueOnce(response.promise);
        useProjectStore.setState({ currentProject: project('project-a') });

        const refresh = useProjectStore.getState().fetchProject(
            'project-a',
            { onlyIfCurrent: true },
        );
        useProjectStore.setState({
            currentProject: project('project-b'),
            isLoading: false,
        });
        response.resolve({ data: project('project-a') });

        await expect(refresh).resolves.toBe(false);
        expect(useProjectStore.getState().currentProject?.id).toBe('project-b');
        expect(mocks.calculationGet).not.toHaveBeenCalled();
    });

    it('案件取得に成功したら以前のエラーを消し、同じ案件の積算を再取得する', async () => {
        mocks.projectGet.mockResolvedValueOnce({ data: project('project-a') });
        useProjectStore.setState({
            currentProject: project('project-a'),
            error: '以前の読込エラー',
        });

        await expect(useProjectStore.getState().fetchProject(
            'project-a',
            { onlyIfCurrent: true },
        )).resolves.toBe(true);
        await Promise.resolve();

        expect(useProjectStore.getState().error).toBeNull();
        expect(mocks.calculationGet).toHaveBeenCalledWith('project-a', 'standard');
    });

    it('案件Aの積算レスポンスで、移動後の案件Bの積算を上書きしない', async () => {
        const response = deferred<{ data: CalculationResult }>();
        mocks.calculationGet.mockReturnValueOnce(response.promise);
        const projectBCalculation = calculation('project-b', 25);
        useProjectStore.setState({
            currentProject: project('project-a'),
            calculationResult: calculation('project-a', 10),
        });

        const refresh = useProjectStore.getState().fetchCalculation('project-a');
        useProjectStore.setState({
            currentProject: project('project-b'),
            calculationResult: projectBCalculation,
            isLoading: false,
        });
        response.resolve({ data: calculation('project-a', 99) });
        await refresh;

        expect(useProjectStore.getState().currentProject?.id).toBe('project-b');
        expect(useProjectStore.getState().calculationResult).toBe(projectBCalculation);
    });
    it('数量を失効すると入力を保ったまま旧結果を消し、独立パネルの再取得を発火できる', () => {
        const current = project('project-a');
        useProjectStore.setState({ currentProject: current, calculationResult: calculation('project-a', 10) });
        expect(useProjectStore.getState().invalidateCalculation('project-a')).toBe(true);
        const state = useProjectStore.getState();
        expect(state.calculationResult).toBeNull();
        expect(state.currentProject).not.toBe(current);
        expect(state.currentProject).toEqual(current);
        expect(state.currentProject?.floors).toBe(current.floors);
    });

    it('失効前の同一案件の遅いcomplete応答は、失効後の読取中表示や結果を戻さない', async () => {
        const oldResponse = deferred<{ data: CalculationResult }>();
        const newResponse = deferred<{ data: CalculationResult }>();
        mocks.calculationGet.mockReturnValueOnce(oldResponse.promise).mockReturnValueOnce(newResponse.promise);
        useProjectStore.setState({ currentProject: project('project-a'), calculationResult: calculation('project-a', 10) });
        const oldRead = useProjectStore.getState().fetchCalculation('project-a');
        useProjectStore.getState().invalidateCalculation('project-a');
        const newRead = useProjectStore.getState().fetchCalculation('project-a');
        oldResponse.resolve({ data: calculation('project-a', 99) });
        await oldRead;
        expect(useProjectStore.getState().calculationResult).toBeNull();
        expect(useProjectStore.getState().isLoading).toBe(true);
        const partial = { ...calculation('project-a', 10), completion: {
            status: 'partial' as const, calculated_count: 1, excluded_count: 0, unconfirmed_count: 0,
        } };
        newResponse.resolve({ data: partial }); await newRead;
        expect(useProjectStore.getState().calculationResult).toEqual(partial);
        expect(useProjectStore.getState().isLoading).toBe(false);
    });

    it('数量失効後に案件の再取得が失敗しても旧completeを表示へ戻さない', async () => {
        useProjectStore.setState({ currentProject: project('project-a'), calculationResult: calculation('project-a', 10) });
        useProjectStore.getState().invalidateCalculation('project-a');
        mocks.projectGet.mockRejectedValueOnce(new Error('offline'));
        await expect(useProjectStore.getState().fetchProject('project-a', { onlyIfCurrent: true })).resolves.toBe(false);
        expect(useProjectStore.getState().calculationResult).toBeNull();
        expect(useProjectStore.getState().error).toContain('再読み込みに失敗');
    });

    it('案件取得後の数量読取が失敗しても失効済みの旧結果を表示しない', async () => {
        useProjectStore.setState({ currentProject: project('project-a'), calculationResult: calculation('project-a', 10) });
        useProjectStore.getState().invalidateCalculation('project-a');
        mocks.projectGet.mockResolvedValueOnce({ data: project('project-a') });
        mocks.calculationGet.mockRejectedValueOnce(new Error('offline'));
        await useProjectStore.getState().fetchProject('project-a', { onlyIfCurrent: true });
        await Promise.resolve();
        expect(useProjectStore.getState().calculationResult).toBeNull();
        expect(mocks.toastError).toHaveBeenCalled();
    });

    it('別案件へ移動後の失効要求は現在の案件・数量・読取中状態を変えない', () => {
        const current = project('project-b'); const result = calculation('project-b', 25);
        useProjectStore.setState({ currentProject: current, calculationResult: result, isLoading: true });
        expect(useProjectStore.getState().invalidateCalculation('project-a')).toBe(false);
        expect(useProjectStore.getState().currentProject).toBe(current);
        expect(useProjectStore.getState().calculationResult).toBe(result);
        expect(useProjectStore.getState().isLoading).toBe(true);
    });

});
