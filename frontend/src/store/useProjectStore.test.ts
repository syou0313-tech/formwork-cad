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
});
