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
