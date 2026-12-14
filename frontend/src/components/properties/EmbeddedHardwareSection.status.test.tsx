/** 実ストアの遅延した状態取得が、打込み金物の次の保存を巻き戻さない。 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    projectGet: vi.fn(),
    projectUpdate: vi.fn(),
    calculationGet: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: { error: vi.fn(), success: vi.fn(), warning: vi.fn() },
}));
vi.mock('@/services/api', () => ({
    projectsApi: { get: mocks.projectGet, update: mocks.projectUpdate },
    calculationApi: { get: mocks.calculationGet },
    membersApi: {},
}));

import { Project, useProjectStore } from '@/store/useProjectStore';
import { EmbeddedHardwareSection } from './EmbeddedHardwareSection';

type HardwareItem = { type: string; quantity: number; unit: string };

function project(items: HardwareItem[]): Project {
    return {
        id: 'status-race-project', name: '状態取得の競合', floors: [],
        settings: { embedded_hardware: items.map(item => ({ ...item })) },
    };
}

function deferred<T>() {
    let resolve!: (value: T) => void;
    const promise = new Promise<T>(yes => { resolve = yes; });
    return { promise, resolve };
}

function commit(input: HTMLElement, value: string) {
    fireEvent.change(input, { target: { value } });
    fireEvent.blur(input);
}

beforeEach(() => {
    vi.clearAllMocks();
    useProjectStore.setState({
        currentProject: null, calculationMode: 'standard',
        calculationResult: null, isLoading: false, error: null,
    });
    mocks.calculationGet.mockResolvedValue({ data: {
        project_id: 'status-race-project', total_formwork_area: 0,
        total_concrete_volume: 0, by_floor: {}, by_type: {}, details: [],
    } });
});
afterEach(cleanup);

it('保存前のGETが遅れて返っても、次の金物保存は既に保存した別種類の数量を消さない', async () => {
    const oldRead = deferred<{ data: Project }>();
    const followingRead = deferred<{ data: Project }>();
    let persisted: HardwareItem[] = [
        { type: 'タラップ', quantity: 0, unit: '箇所' },
        { type: 'マンホール', quantity: 0, unit: '箇所' },
    ];
    const beforeSave = project(persisted);
    mocks.projectGet.mockReturnValueOnce(oldRead.promise)
        .mockReturnValueOnce(followingRead.promise)
        .mockImplementation(async () => ({ data: project(persisted) }));
    mocks.projectUpdate.mockImplementation(async (_id, body) => {
        persisted = body.settings.embedded_hardware.map((item: HardwareItem) => ({ ...item }));
        return { data: project(persisted) };
    });
    useProjectStore.setState({ currentProject: beforeSave });
    render(<EmbeddedHardwareSection />);

    // 保存前のGETを保留し、その後にタラップを保存する。
    let refresh!: Promise<void>;
    act(() => { refresh = useProjectStore.getState().refreshProjectStatus(); });
    commit(screen.getByLabelText('タラップの数量'), '3');
    await waitFor(() => expect(mocks.projectUpdate).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument());
    const afterFirstSave = project(persisted);

    // 古いGETが返ると再取得が始まる。その再取得の待ち時間に別種類を保存する。
    await act(async () => { oldRead.resolve({ data: beforeSave }); });
    await waitFor(() => expect(mocks.projectGet).toHaveBeenCalledTimes(2));
    commit(screen.getByLabelText('マンホールの数量'), '2');
    await waitFor(() => expect(mocks.projectUpdate).toHaveBeenCalledTimes(2));
    await waitFor(() => expect(screen.queryByRole('status')).not.toBeInTheDocument());
    const secondWrite = persisted.map(item => ({ ...item }));

    // 残る読取も終えて、実ストアの取得中フラグを片付ける。
    await act(async () => {
        followingRead.resolve({ data: afterFirstSave });
        await refresh;
    });
    expect(secondWrite).toEqual(expect.arrayContaining([
        expect.objectContaining({ type: 'タラップ', quantity: 3 }),
        expect.objectContaining({ type: 'マンホール', quantity: 2 }),
    ]));
});
