/**
 * 積算準備の新しい項目（2026-11-11）の表示と操作
 *
 *   base_slab_candidates   … 階・符号・理由の一覧。1 件ずつ／まとめて「底面型枠：計上しない」（階ごとに一括変更）
 *   floors_share_elevation … 同じ高さの階を名指しする
 *   calculation_settings   … 今の扱い（既定と違うものを目立たせる）と、積算の設定の画面の入口
 * ヘッダーのチップと、サイドバーの「次にすること」の両方で確かめる。ストアは実物、API だけモック。
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    readiness: vi.fn(),
    bulkUpdate: vi.fn(),
    list: vi.fn(),
    projectGet: vi.fn(),
    calculationGet: vi.fn(),
    toastSuccess: vi.fn(),
    toastWarning: vi.fn(),
    toastError: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: {
        success: mocks.toastSuccess, warning: mocks.toastWarning, error: mocks.toastError, info: vi.fn(), dismiss: vi.fn(),
    },
}));
vi.mock('@/services/api', () => ({
    readinessApi: { get: mocks.readiness },
    membersApi: { bulkUpdate: mocks.bulkUpdate, list: mocks.list },
    projectsApi: { get: mocks.projectGet },
    calculationApi: { get: mocks.calculationGet },
}));

import { useProjectStore, type Project } from '@/store/useProjectStore';
import { ReadinessChips } from './ReadinessChips';
import { NextActionGuide } from './NextActionGuide';

const CANDIDATES = [
    { id: 'fs1', floor_id: 'f1', floor_name: '1F', name: 'FS1', reasons: ['案件の床板で最も低い位置にあります（下端 -0.200m）', '名前に「FS」を含みます'] },
    { id: 'fs2', floor_id: 'f1', floor_name: '1F', name: 'FS2', reasons: ['上に壁が立っています（W1・W2）'] },
    { id: 'fs3', floor_id: 'f0', floor_name: '基礎', name: 'FS3', reasons: ['取込で地盤上の床と判定されています'] },
];

function setting(value: unknown, fallback: unknown) {
    return { value, default: fallback };
}

function readiness(options: { candidates?: typeof CANDIDATES; nextTarget?: string; structureType?: string } = {}) {
    const candidates = options.candidates ?? CANDIDATES;
    const items = [
        {
            key: 'calculation_settings', level: 'ok', label_ja: '積算の設定', count: null, hint_ja: null,
            settings: {
                structure_type: setting(options.structureType ?? 'wall', 'rahmen'),
                same_type_order: setting('ew_first', 'ew_first'),
                foundation_beam_column: setting('column_through', 'column_through'),
                cross_floor_contacts: setting(true, true),
            },
        },
        ...(candidates.length > 0 ? [{
            key: 'base_slab_candidates', level: 'warning', label_ja: `底盤の可能性がある床板 ${candidates.length} 件`,
            count: candidates.length, hint_ja: '地面に直接打つ床板は底面の型枠が要りません', members: candidates,
        }] : []),
        {
            key: 'floors_share_elevation', level: 'warning', label_ja: '高さが同じ階があります', count: 4,
            hint_ja: '高さが同じ階どうしは、階をまたぐ判定から外しました',
            floors: [
                { id: 'f2', name: '2F', elevation: 3.5 }, { id: 'f1', name: '1F', elevation: 0 },
                { id: 'f1b', name: '1F（追加）', elevation: 0 }, { id: 'f2b', name: '2F床', elevation: 3.5 },
            ],
        },
    ];
    return {
        items,
        next_action: options.nextTarget
            ? { key: 'check_warnings', target: options.nextTarget, label_ja: '警告を確認する（2件）', hint_ja: null }
            : undefined,
        summary: { errors: 0, warnings: items.filter(i => i.level === 'warning').length, ok: 1, can_calculate: true },
    };
}

function project(settings: Record<string, unknown> = { structure_type: 'wall' }): Project {
    return {
        id: 'p1', name: '案件1', settings, calculation_stale_at: null,
        floors: [
            { id: 'f1', name: '1F', elevation: 0, members: [], grids: [] },
            { id: 'f0', name: '基礎', elevation: -1, members: [], grids: [] },
        ],
    };
}

beforeEach(() => {
    vi.clearAllMocks();
    try { localStorage.removeItem('formwork.nextActionGuide.collapsed'); } catch { /* なし */ }
    useProjectStore.setState({
        currentProject: project(), currentFloorId: 'f1', readinessRevision: 0,
        calculationSettingsOpen: false, activeImportTask: null,
    });
    mocks.readiness.mockResolvedValue(readiness());
    mocks.bulkUpdate.mockImplementation(async (_floorId: string, memberIds: string[]) => ({
        message: '', updated_count: memberIds.length, skipped_count: 0, updated_fields: ['bottom_face_policy'],
    }));
    mocks.list.mockResolvedValue({ data: { members: [] } });
    mocks.projectGet.mockResolvedValue({ data: { settings: { structure_type: 'wall' }, calculation_stale_at: '2026-11-11T05:00:00Z' } });
});

afterEach(() => {
    useProjectStore.setState({ currentProject: null, calculationSettingsOpen: false });
});

async function openChips() {
    render(<ReadinessChips />);
    fireEvent.click(await screen.findByTitle('積算準備の状態（クリックで詳細）'));
    return screen.findByTestId('base-slab-candidates');
}

describe('積算準備のチップ', () => {
    it('底盤の候補を階・符号・理由で出し、高さが同じ階と積算の設定も出す', async () => {
        const list = await openChips();
        const fs1 = within(list).getByText('FS1').closest('li')!;
        expect(fs1).toHaveTextContent('1F');
        // 理由はサーバーの文のまま、1 つずつ行を分けて出す
        expect(Array.from(fs1.querySelectorAll('p')).map(p => p.textContent)).toEqual([
            '案件の床板で最も低い位置にあります（下端 -0.200m）', '名前に「FS」を含みます',
        ]);
        expect(within(list).getByText('FS3').closest('li')).toHaveTextContent('基礎');

        const floors = screen.getByTestId('shared-elevation-floors');
        expect(within(floors).getAllByRole('listitem').map(li => li.textContent)).toEqual([
            '高さ 0 m：1F・1F（追加）', '高さ 3.5 m：2F・2F床',
        ]);

        const summary = screen.getByTestId('calculation-settings-summary');
        expect(summary).toHaveTextContent('構造の種類：壁式構造（既定と違う）');
        expect(summary).toHaveTextContent('同じ種類の部材が交わる所：東西方向が先');
        expect(summary).not.toHaveTextContent('東西方向が先（既定と違う）');
    });

    it('1 件ずつ底盤として扱える（その部材の階へ base を送り、積算準備を取り直す）', async () => {
        const list = await openChips();
        expect(mocks.readiness).toHaveBeenCalledTimes(2);  // 読み込み時と、開いた時
        fireEvent.click(within(list).getByRole('button', { name: '基礎 の FS3 を底盤として扱う（基礎として先に計る・底面型枠を計上しない）' }));

        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(
            '1 件を底盤として扱います（基礎として先に計り、底面型枠を計上しません）。次の積算から反映されます'));
        expect(mocks.bulkUpdate).toHaveBeenCalledTimes(1);
        expect(mocks.bulkUpdate).toHaveBeenCalledWith('f0', ['fs3'], { bottom_face_policy: 'base' });
        // 部材を読み直し、要再計算の印を読み直し、積算準備を取り直す
        expect(mocks.list).toHaveBeenCalledWith('f0');
        expect(useProjectStore.getState().currentProject?.calculation_stale_at).toBe('2026-11-11T05:00:00Z');
        await waitFor(() => expect(mocks.readiness).toHaveBeenCalledTimes(3));
    });

    it('まとめて底盤として扱うと、階ごとに 1 回ずつ送る', async () => {
        const list = await openChips();
        fireEvent.click(within(list.parentElement!).getByRole('button', { name: '3 件とも底盤として扱う（基礎として先に計る・底面型枠を計上しない）' }));

        await waitFor(() => expect(mocks.bulkUpdate).toHaveBeenCalledTimes(2));
        expect(mocks.bulkUpdate).toHaveBeenNthCalledWith(1, 'f1', ['fs1', 'fs2'], { bottom_face_policy: 'base' });
        expect(mocks.bulkUpdate).toHaveBeenNthCalledWith(2, 'f0', ['fs3'], { bottom_face_policy: 'base' });
        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(
            '3 件を底盤として扱います（基礎として先に計り、底面型枠を計上しません）。次の積算から反映されます'));
    });

    it('まとめて床板として扱うと、階ごとに include を送る', async () => {
        const list = await openChips();
        fireEvent.click(within(list.parentElement!).getByRole('button', { name: '3 件とも床板として扱う（底面型枠を計上する）' }));

        await waitFor(() => expect(mocks.bulkUpdate).toHaveBeenCalledTimes(2));
        expect(mocks.bulkUpdate).toHaveBeenNthCalledWith(1, 'f1', ['fs1', 'fs2'], { bottom_face_policy: 'include' });
        expect(mocks.bulkUpdate).toHaveBeenNthCalledWith(2, 'f0', ['fs3'], { bottom_face_policy: 'include' });
    });

    it('ロック中で飛ばされた部材があれば、その件数を知らせる', async () => {
        mocks.bulkUpdate.mockResolvedValue({ message: '', updated_count: 1, skipped_count: 1, updated_fields: [] });
        const list = await openChips();
        fireEvent.click(within(list).getByRole('button', { name: '1F の FS1 を底盤として扱う（基礎として先に計る・底面型枠を計上しない）' }));
        await waitFor(() => expect(mocks.toastWarning).toHaveBeenCalledWith('1 件はロック中などのため変更していません'));
    });

    it('候補が 1 件の時は「まとめて」のボタンを出さない（その部材の 3 つの選択だけ）', async () => {
        mocks.readiness.mockResolvedValue(readiness({ candidates: [CANDIDATES[0]] }));
        const list = await openChips();
        expect(within(list).getAllByRole('button').map(button => button.textContent)).toEqual([
            '底盤として扱う（基礎として先に計る・底面型枠を計上しない）', '床板として扱う（底面型枠を計上する）',
            '土間として扱う（底面型枠を計上しない）',
        ]);
        expect(within(list.parentElement!).queryByRole('button', { name: /件とも/ })).toBeNull();
    });

    it('土間と確かめた部材は「土間として扱う」で exclude を送る（底盤ではないので順序は床板のまま・2026-11-12）', async () => {
        const list = await openChips();
        fireEvent.click(within(list).getByRole('button', { name: '基礎 の FS3 を土間として扱う（底面型枠を計上しない）' }));

        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(
            '1 件を土間として扱います（底面型枠を計上しません）。次の積算から反映されます'));
        expect(mocks.bulkUpdate).toHaveBeenCalledWith('f0', ['fs3'], { bottom_face_policy: 'exclude' });
        fireEvent.click(within(list.parentElement!).getByRole('button', { name: '3 件とも土間として扱う（底面型枠を計上しない）' }));
        await waitFor(() => expect(mocks.bulkUpdate).toHaveBeenCalledTimes(3));
        expect(mocks.bulkUpdate).toHaveBeenNthCalledWith(2, 'f1', ['fs1', 'fs2'], { bottom_face_policy: 'exclude' });
    });

    it('床板と確かめた部材は「床板として扱う」で include を送り、候補から外す（数量は自動と同じ）', async () => {
        const list = await openChips();
        fireEvent.click(within(list).getByRole('button', { name: '基礎 の FS3 を床板として扱う（底面型枠を計上する）' }));

        await waitFor(() => expect(mocks.toastSuccess).toHaveBeenCalledWith(
            '1 件を床板として扱います（底面型枠を計上します）。底盤の候補から外しました'));
        expect(mocks.bulkUpdate).toHaveBeenCalledTimes(1);
        expect(mocks.bulkUpdate).toHaveBeenCalledWith('f0', ['fs3'], { bottom_face_policy: 'include' });
        await waitFor(() => expect(mocks.readiness).toHaveBeenCalledTimes(3));
    });

    it('承認済みの案件では押せない', async () => {
        useProjectStore.setState({ currentProject: project({ status: 'approved' }) });
        const list = await openChips();
        for (const button of within(list).getAllByRole('button')) expect(button).toBeDisabled();
    });

    it('「積算の設定を開く」で設定の画面を開き、チップの詳細は閉じる', async () => {
        await openChips();
        fireEvent.click(screen.getByRole('button', { name: '積算の設定を開く' }));
        expect(useProjectStore.getState().calculationSettingsOpen).toBe(true);
        expect(screen.queryByTestId('base-slab-candidates')).toBeNull();
    });

    it('取り直しの合図（readinessRevision）で取り直す', async () => {
        render(<ReadinessChips />);
        await waitFor(() => expect(mocks.readiness).toHaveBeenCalledTimes(1));
        act(() => useProjectStore.getState().bumpReadiness());
        await waitFor(() => expect(mocks.readiness).toHaveBeenCalledTimes(2));
    });
});

describe('次にすること（サイドバー）', () => {
    const renderGuide = () => render(
        <NextActionGuide onRunCalculation={vi.fn()} onOpenImportWizard={vi.fn()} isCalculating={false} />);

    it('警告の一覧に底盤の候補と高さが同じ階を出し、そこから底盤として扱える', async () => {
        mocks.readiness.mockResolvedValue(readiness({ nextTarget: 'warnings' }));
        renderGuide();
        fireEvent.click(await screen.findByRole('button', { name: '警告を確認する（2件）' }));
        const warnings = screen.getByTestId('next-action-warnings');
        expect(within(warnings).getByTestId('shared-elevation-floors')).toHaveTextContent('高さ 0 m：1F・1F（追加）');
        fireEvent.click(within(warnings).getByRole('button', { name: '1F の FS2 を底盤として扱う（基礎として先に計る・底面型枠を計上しない）' }));
        await waitFor(() => expect(mocks.bulkUpdate).toHaveBeenCalledWith('f1', ['fs2'], { bottom_face_policy: 'base' }));
    });

    it('既定と違う積算の設定を名指しし、押すと設定の画面を開く', async () => {
        mocks.readiness.mockResolvedValue(readiness({ nextTarget: 'warnings' }));
        renderGuide();
        const line = await screen.findByTestId('next-action-settings-differ');
        expect(line).toHaveTextContent('既定と違う積算の設定：構造の種類（壁式構造）');
        fireEvent.click(line);
        expect(useProjectStore.getState().calculationSettingsOpen).toBe(true);
    });

    it('すべて既定なら名指しせず、見出しの「積算の設定」から開ける', async () => {
        mocks.readiness.mockResolvedValue(readiness({ nextTarget: 'warnings', structureType: 'rahmen' }));
        useProjectStore.setState({ currentProject: project({}) });
        renderGuide();
        await screen.findByRole('button', { name: '警告を確認する（2件）' });
        expect(screen.queryByTestId('next-action-settings-differ')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: '積算の設定' }));
        expect(useProjectStore.getState().calculationSettingsOpen).toBe(true);
    });
});

describe('見落としの疑い（2026-11-12）', () => {
    it('見込みの合計を出し、押すと疑いの画面を開く', async () => {
        const { ReadinessItemDetails } = await import('./ReadinessItemDetails');
        useProjectStore.setState({ watchOpen: false } as never);
        render(<ReadinessItemDetails item={{
            key: 'watch_suspicions', level: 'warning', label_ja: '見落としの疑い 2 件', count: 2, hint_ja: null,
            totals: { count: 2, unresolved: 2, unknown: 0, flagged_low_m2: 2419.4, flagged_high_m2: 3847.3,
                      unresolved_low_m2: 2419.4, unresolved_high_m2: 3847.3, unresolved_unknown: 0 },
        }} />);
        expect(screen.getByTestId('watch-suspicions-summary')).toHaveTextContent('約 2,419〜3,847㎡（2 件）');
        fireEvent.click(screen.getByRole('button', { name: '見落としの疑いを開く' }));
        expect(useProjectStore.getState().watchOpen).toBe(true);
    });

    it('次の一手（積算の設定を開く呼び出しを持つ置き場）から開いても、積算の設定の画面は開かない', async () => {
        const { ReadinessItemDetails } = await import('./ReadinessItemDetails');
        useProjectStore.setState({ watchOpen: false, calculationSettingsOpen: false } as never);
        const openSettings = vi.fn(() => useProjectStore.getState().setCalculationSettingsOpen(true));
        render(<ReadinessItemDetails onOpenSettings={openSettings} item={{
            key: 'watch_suspicions', level: 'warning', label_ja: '見落としの疑い 1 件', count: 1, hint_ja: null,
            totals: { count: 1, unresolved: 1, unknown: 0, flagged_low_m2: 10, flagged_high_m2: 20,
                      unresolved_low_m2: 10, unresolved_high_m2: 20, unresolved_unknown: 0 },
        }} />);
        fireEvent.click(screen.getByRole('button', { name: '見落としの疑いを開く' }));
        expect(useProjectStore.getState().watchOpen).toBe(true);
        expect(openSettings).not.toHaveBeenCalled();
        expect(useProjectStore.getState().calculationSettingsOpen).toBe(false);
    });

    it('疑いが無ければ何も出さない', async () => {
        const { ReadinessItemDetails } = await import('./ReadinessItemDetails');
        const { container } = render(<ReadinessItemDetails item={{
            key: 'watch_suspicions', level: 'ok', label_ja: '見落としの疑いなし', count: 0, hint_ja: null,
            totals: { count: 0, unresolved: 0, unknown: 0, flagged_low_m2: 0, flagged_high_m2: 0,
                      unresolved_low_m2: 0, unresolved_high_m2: 0, unresolved_unknown: 0 },
        }} />);
        expect(container).toBeEmptyDOMElement();
    });
});
