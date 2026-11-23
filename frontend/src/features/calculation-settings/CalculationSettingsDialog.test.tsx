/**
 * 積算の設定の画面（2026-11-11）
 *
 * 固定する仕様:
 *   - 6 つの設定を選択肢で出し、既定（基準どおり）の選択肢に印を付ける。今の値はサーバーの値
 *   - 保存は今の値と違うキーだけを送る。「既定に戻す」は null を送る
 *   - 保存できたら要再計算の印を読み直し（ストアの refreshProjectStatus）、積算準備も取り直す
 *   - 承認済み（409）は理由をそのまま見せ、編集を止める
 * ストアは実物を使い、API だけをモックする（保存→印の読み直しまでを通しで確かめる）。
 */
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({
    update: vi.fn(),
    projectGet: vi.fn(),
    readiness: vi.fn(),
    calculationGet: vi.fn(),
    toastSuccess: vi.fn(),
    toastError: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: { success: mocks.toastSuccess, error: mocks.toastError, warning: vi.fn(), info: vi.fn() },
}));
vi.mock('@/services/api', () => ({
    projectsApi: { update: mocks.update, get: mocks.projectGet },
    readinessApi: { get: mocks.readiness },
    calculationApi: { get: mocks.calculationGet },
    membersApi: {},
}));

import { useProjectStore } from '@/store/useProjectStore';
import { CalculationSettingsDialog, RESET_MESSAGE, SAVED_MESSAGE } from './CalculationSettingsDialog';

const DEFAULTS: Record<string, unknown> = {
    structure_type: 'rahmen',
    same_type_order: 'ew_first',
    foundation_beam_column: 'column_through',
    cross_floor_contacts: true,
    lowest_column_bottom: 'standard',
    slab_beam_contact: 'deduct',
};

function readiness(values: Record<string, unknown> = {}) {
    return {
        items: [{
            key: 'calculation_settings', level: 'ok', label_ja: '積算の設定', count: null, hint_ja: null,
            settings: Object.fromEntries(Object.entries(DEFAULTS).map(([key, fallback]) => [
                key, { value: key in values ? values[key] : fallback, default: fallback },
            ])),
        }],
        summary: { errors: 0, warnings: 0, ok: 1, can_calculate: true },
    };
}

function openFor(settings: Record<string, unknown> = {}) {
    useProjectStore.setState({
        currentProject: { id: 'p1', name: '案件1', floors: [], settings, calculation_stale_at: null, calculation_stale_reason: null },
        calculationSettingsOpen: true,
        readinessRevision: 0,
    });
}

function group(name: string) {
    return screen.getByRole('radiogroup', { name });
}

const STALE_AT = '2026-11-11T03:00:00Z';

beforeEach(() => {
    vi.clearAllMocks();
    mocks.update.mockResolvedValue({ data: {} });
    mocks.calculationGet.mockResolvedValue({ data: null });
    mocks.readiness.mockResolvedValue(readiness());
    mocks.projectGet.mockResolvedValue({
        data: { settings: {}, calculation_stale_at: STALE_AT, calculation_stale_reason: '積算の設定' },
    });
});

afterEach(() => {
    useProjectStore.setState({ currentProject: null, calculationSettingsOpen: false });
});

describe('積算の設定の画面', () => {
    it('閉じている間は何も出さない', () => {
        openFor();
        useProjectStore.setState({ calculationSettingsOpen: false });
        render(<CalculationSettingsDialog />);
        expect(screen.queryByRole('dialog')).toBeNull();
        expect(mocks.readiness).not.toHaveBeenCalled();
    });

    it('6 つの設定を、今の値を選んだ状態で出し、既定の選択肢に印を付ける', async () => {
        mocks.readiness.mockResolvedValue(readiness({ structure_type: 'wall' }));
        openFor({ structure_type: 'wall' });
        render(<CalculationSettingsDialog />);

        expect(screen.getByRole('dialog', { name: '積算の設定' })).toBeInTheDocument();
        await screen.findByText(/既定と違う扱い 1 件で計算します/);

        const structure = group('構造の種類');
        expect(within(structure).getByRole('radio', { name: /壁式構造（壁で支える）/ })).toBeChecked();
        expect(within(structure).getByRole('radio', { name: /ラーメン構造（柱・梁で支える）既定（基準どおり）/ })).not.toBeChecked();
        expect(within(group('同じ種類の部材が交わる所')).getByRole('radio', { name: /東西方向の部材を先に計る既定（基準どおり）/ })).toBeChecked();
        expect(within(group('基礎梁と柱の取り合い')).getByRole('radio', { name: /柱を通す（基礎梁は柱の面から面まで）既定（基準どおり）/ })).toBeChecked();
        expect(within(group('別の階に登録した部材との重なり・接続')).getByRole('radio', { name: /判定する既定（基準どおり）/ })).toBeChecked();
        expect(within(group('最下階の柱と基礎柱')).getByRole('radio', { name: /基準どおり（最下階の柱は基礎梁上面から・基礎柱も数える）既定（基準どおり）/ })).toBeChecked();
        // 土間が接する基礎梁の側面（2026-11-24・問 C-008）。既定は基準どおり引く
        expect(within(group('土間が接する基礎梁の側面')).getByRole('radio', { name: /引く（土間は基礎梁と同時か先に打つ）既定（基準どおり）/ })).toBeChecked();
        expect(within(group('土間が接する基礎梁の側面')).getByRole('radio', { name: /引かない（土間は基礎梁の後に打つ・後打ち）/ })).not.toBeChecked();
        // 既定の印は既定の選択肢にだけ付く（6 つ）
        expect(screen.getAllByText('既定（基準どおり）')).toHaveLength(6);

        // 説明は 1 行で、基準の箇所を添える
        expect(screen.getByText(/壁式構造では、壁を先に計り/)).toHaveTextContent(
            '壁式構造では、壁を先に計り、梁と床板は壁の面までを計ります。壁と床板の接続部は面積によらず差し引きます（基準 第4編第1章第2節・通則(2)2)）');
        expect(screen.getByText(/壁・床板・梁が交わる部分は/)).toHaveTextContent(
            '壁・床板・梁が交わる部分は、先に計る部材に含めます（基準 第4編第2章第2節 4)）');
        expect(screen.getByText(/基準は基礎梁を/)).toHaveTextContent(
            '基準は基礎梁を『柱間の内法』、基礎柱を『基礎梁上面まで』と定めています（第4編第1章第2節）');
        expect(screen.getByText(/高さの違う階の部材どうしの/)).toHaveTextContent(
            '高さの違う階の部材どうしの重なりと接続を差し引きます。高さが同じ階どうしは判定しません');
        expect(screen.getByText('既定と違う扱いで計算しています')).toBeInTheDocument();
        // 変えていない間は保存できない
        expect(screen.getByRole('button', { name: '保存する' })).toBeDisabled();
    });

    it('変えたキーだけを送り、保存できたら要再計算の印と積算準備を取り直す', async () => {
        openFor();
        render(<CalculationSettingsDialog />);
        await screen.findByText('すべて既定（基準どおり）です');

        fireEvent.click(within(group('同じ種類の部材が交わる所')).getByRole('radio', { name: /南北方向の部材を先に計る/ }));
        fireEvent.click(within(group('別の階に登録した部材との重なり・接続')).getByRole('radio', { name: /判定しない（階ごとに独立）/ }));
        // 一度変えて戻したキーは送らない
        fireEvent.click(within(group('構造の種類')).getByRole('radio', { name: /壁式構造/ }));
        fireEvent.click(within(group('構造の種類')).getByRole('radio', { name: /ラーメン構造/ }));
        expect(screen.getByRole('status')).toHaveTextContent('変更 2 件はまだ保存していません');

        mocks.readiness.mockResolvedValue(readiness({ same_type_order: 'ns_first', cross_floor_contacts: false }));
        mocks.projectGet.mockResolvedValue({
            data: {
                settings: { same_type_order: 'ns_first', cross_floor_contacts: false },
                calculation_stale_at: STALE_AT, calculation_stale_reason: '同じ種類の部材が交わる所の順序',
            },
        });
        fireEvent.click(screen.getByRole('button', { name: '保存する' }));

        await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(SAVED_MESSAGE));
        expect(SAVED_MESSAGE).toContain('次の積算から反映されます');
        expect(mocks.update).toHaveBeenCalledTimes(1);
        expect(mocks.update).toHaveBeenCalledWith('p1', {
            settings: { same_type_order: 'ns_first', cross_floor_contacts: false },
        });
        // 保存の後に案件の状態を読み直す＝要再計算の印がすぐ出る
        expect(mocks.update.mock.invocationCallOrder[0]).toBeLessThan(mocks.projectGet.mock.invocationCallOrder[0]);
        const project = useProjectStore.getState().currentProject;
        expect(project?.calculation_stale_at).toBe(STALE_AT);
        expect(project?.settings).toEqual({ same_type_order: 'ns_first', cross_floor_contacts: false });
        expect(useProjectStore.getState().readinessRevision).toBe(1);
        expect(mocks.toastSuccess).toHaveBeenCalledWith(SAVED_MESSAGE);
        // 保存した値が今の値になる
        expect(within(group('同じ種類の部材が交わる所')).getByRole('radio', { name: /南北方向の部材を先に計る/ })).toBeChecked();
        expect(screen.getByRole('button', { name: '保存する' })).toBeDisabled();
    });

    it('「既定に戻す」は、既定と違うキーと settings に書かれたキーに null を送る', async () => {
        mocks.readiness.mockResolvedValue(readiness({ structure_type: 'wall' }));
        openFor({ structure_type: 'wall', same_type_order: 'ew_first', safety_factor: 1.1 });
        render(<CalculationSettingsDialog />);
        await screen.findByText(/既定と違う扱い 1 件で計算します/);

        mocks.readiness.mockResolvedValue(readiness());
        fireEvent.click(screen.getByRole('button', { name: '既定に戻す' }));

        await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(RESET_MESSAGE));
        expect(mocks.update).toHaveBeenCalledWith('p1', { settings: { structure_type: null, same_type_order: null } });
        expect(useProjectStore.getState().currentProject?.calculation_stale_at).toBe(STALE_AT);
        expect(within(group('構造の種類')).getByRole('radio', { name: /ラーメン構造/ })).toBeChecked();
        // 戻した後は戻すものが無い
        expect(screen.getByRole('button', { name: '既定に戻す' })).toBeDisabled();
    });

    it('すべて既定の時は「既定に戻す」を押せない', async () => {
        openFor();
        render(<CalculationSettingsDialog />);
        await screen.findByText('すべて既定（基準どおり）です');
        expect(screen.getByRole('button', { name: '既定に戻す' })).toBeDisabled();
    });

    it('承認済み（409）は理由をそのまま見せ、編集を止める。印も積算準備も取り直さない', async () => {
        openFor();
        render(<CalculationSettingsDialog />);
        await screen.findByText('すべて既定（基準どおり）です');

        const reason = 'このプロジェクトは承認（確定）済みのため変更できません。変更するには先に承認を取り消してください（提出済みの数量が黙って動くことを防ぐための制限です）';
        mocks.update.mockRejectedValue({ response: { status: 409, data: { detail: reason } } });
        mocks.projectGet.mockResolvedValue({ data: { settings: { status: 'approved' }, calculation_stale_at: null } });
        fireEvent.click(within(group('構造の種類')).getByRole('radio', { name: /壁式構造/ }));
        fireEvent.click(screen.getByRole('button', { name: '保存する' }));

        expect(await screen.findByRole('alert')).toHaveTextContent(reason);
        for (const radio of screen.getAllByRole('radio')) expect(radio).toBeDisabled();
        expect(screen.getByRole('button', { name: '保存する' })).toBeDisabled();
        expect(screen.getByRole('button', { name: '既定に戻す' })).toBeDisabled();
        // 選びかけの値は捨て、保存されている値を見せる
        expect(within(group('構造の種類')).getByRole('radio', { name: /ラーメン構造/ })).toBeChecked();
        await waitFor(() => expect(screen.getByRole('note')).toHaveTextContent('承認（確定）済みのため、積算の設定は変えられません'));
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(useProjectStore.getState().readinessRevision).toBe(0);
    });

    it('409 以外の失敗は理由を見せ、選んだ値を残してやり直せる', async () => {
        openFor();
        render(<CalculationSettingsDialog />);
        await screen.findByText('すべて既定（基準どおり）です');

        mocks.update.mockRejectedValueOnce({ response: { status: 422, data: { detail: 'same_type_order に指定できるのは ew_first, ns_first のみです' } } });
        fireEvent.click(within(group('同じ種類の部材が交わる所')).getByRole('radio', { name: /南北方向/ }));
        fireEvent.click(screen.getByRole('button', { name: '保存する' }));

        expect(await screen.findByRole('alert')).toHaveTextContent('same_type_order に指定できるのは');
        expect(within(group('同じ種類の部材が交わる所')).getByRole('radio', { name: /南北方向/ })).toBeChecked();
        expect(within(group('同じ種類の部材が交わる所')).getByRole('radio', { name: /南北方向/ })).toBeEnabled();
        expect(screen.getByRole('button', { name: '保存する' })).toBeEnabled();
        expect(mocks.projectGet).not.toHaveBeenCalled();

        fireEvent.click(screen.getByRole('button', { name: '保存する' }));
        await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(SAVED_MESSAGE));
        expect(mocks.update).toHaveBeenLastCalledWith('p1', { settings: { same_type_order: 'ns_first' } });
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('承認済みの案件は最初から変えられない', async () => {
        openFor({ status: 'approved' });
        render(<CalculationSettingsDialog />);
        expect(screen.getByRole('note')).toHaveTextContent('承認（確定）済みのため、積算の設定は変えられません');
        await screen.findByText('すべて既定（基準どおり）です');
        for (const radio of screen.getAllByRole('radio')) expect(radio).toBeDisabled();
        expect(screen.getByRole('button', { name: '保存する' })).toBeDisabled();
    });

    it('積算準備を読めない時は、案件の settings と既定で今の値を出す', async () => {
        mocks.readiness.mockRejectedValue(new Error('offline'));
        openFor({ cross_floor_contacts: false });
        render(<CalculationSettingsDialog />);
        const crossFloor = group('別の階に登録した部材との重なり・接続');
        await waitFor(() => expect(within(crossFloor).getByRole('radio', { name: /判定しない/ })).toBeEnabled());
        expect(within(crossFloor).getByRole('radio', { name: /判定しない（階ごとに独立）/ })).toBeChecked();
        expect(within(group('構造の種類')).getByRole('radio', { name: /ラーメン構造/ })).toBeChecked();
    });

    it('Esc と「閉じる」で閉じる', async () => {
        openFor();
        const ui = render(<CalculationSettingsDialog />);
        await screen.findByText('すべて既定（基準どおり）です');
        fireEvent.keyDown(window, { key: 'Escape' });
        expect(useProjectStore.getState().calculationSettingsOpen).toBe(false);
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());

        act(() => useProjectStore.setState({ calculationSettingsOpen: true }));
        ui.rerender(<CalculationSettingsDialog />);
        await screen.findByText('すべて既定（基準どおり）です');
        fireEvent.click(screen.getByRole('button', { name: '閉じる' }));
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        expect(mocks.update).not.toHaveBeenCalled();
    });

    it('別の案件へ移ったら閉じる（前の案件の設定の画面を持ち越さない）', async () => {
        openFor();
        render(<CalculationSettingsDialog />);
        await screen.findByText('すべて既定（基準どおり）です');
        act(() => useProjectStore.getState().setProject({ id: 'p2', name: '案件2', floors: [] }));
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        expect(useProjectStore.getState().calculationSettingsOpen).toBe(false);
    });
});
