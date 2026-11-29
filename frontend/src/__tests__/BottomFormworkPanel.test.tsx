import React from 'react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { BottomFormworkPanel } from '@/components/spreadsheet/BottomFormworkPanel';
import type { BottomFormworkResponse, BottomFormworkRow } from '@/services/api';

const mocks = vi.hoisted(() => ({ get: vi.fn(), select: vi.fn(), floor: vi.fn(),
    state: { currentProject: { id: 'p1', calculation_stale_at: null as string | null },
        calculationResult: null, selectedMemberIds: [] as string[] } }));
vi.mock('@/services/api', () => ({ bottomFormworkApi: { get: mocks.get } }));
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({ ...mocks.state,
    setSelection: mocks.select, setCurrentFloor: mocks.floor }) }));

const row = (id: string, floor: string, value: number | null): BottomFormworkRow => ({
    member_id: id, member_name: id, member_type: 'GIR', floor_id: floor, floor_name: floor,
    bottom_formwork: { version: 1, source: 'geometry_b', basis: 'physical_before_safety_factor',
        gross_area_m2: value ?? 0, contact_deduction_m2: 0, opening_deduction_m2: 0,
        excluded_area_m2: 0, net_area_m2: value, status: value === null ? 'unavailable' : 'complete',
        reason_codes: value === null ? ['BOTTOM_BREAKDOWN_MISSING'] : [], calculation_run: '' },
});

const response = (): BottomFormworkResponse => ({
    project_id: 'p1', rows: [row('B1', '1F', 1.2), row('B2', '2F', 0), row('B3', '2F', null)],
    summary: { known_area_m2: 1.2, total_area_m2: null, unavailable_count: 1, member_count: 3 },
    by_floor: [
        { floor_id: '1F', floor_name: '1F', known_area_m2: 1.2, total_area_m2: 1.2, unavailable_count: 0, member_count: 1 },
        { floor_id: '2F', floor_name: '2F', known_area_m2: 0, total_area_m2: null, unavailable_count: 1, member_count: 2 },
    ], stale_warning: null,
});

describe('底受けの保存値表示', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        mocks.state.currentProject = { id: 'p1', calculation_stale_at: null };
        mocks.get.mockResolvedValue(response());
    });

    it('既知分の小計と未確定件数、計算済み0と未計算を区別する', async () => {
        render(<BottomFormworkPanel />);
        const beam = await screen.findByRole('button', { name: 'B2' });
        expect(within(beam.closest('tr')!).getByText('0.00')).toBeInTheDocument();
        const unknown = screen.getByRole('button', { name: 'B3' });
        expect(within(unknown.closest('tr')!).getByText('—')).toBeInTheDocument();
        expect(screen.getByText(/案件全体の既知分小計/)).toHaveTextContent('未確定 1件');
    });

    it('対応根拠が未解決の下面は0にせず、同じ階の控除への影響も説明する', async () => {
        const data = response();
        data.rows[2].bottom_formwork.reason_codes = ['INPUT_EVIDENCE_UNRESOLVED'];
        mocks.get.mockResolvedValue(data);
        render(<BottomFormworkPanel />);
        const beam = await screen.findByRole('button', { name: 'B3' });
        const cells = within(beam.closest('tr')!);
        expect(cells.getByText('—')).toBeVisible();
        expect(cells.getByText('原図との対応根拠が未解決（同じ階の控除影響を含む）')).toBeVisible();
        expect(cells.queryByRole('cell', { name: '0.00' })).toBeNull();
    });

    it('階の絞込だけで対象合計が変わり、案件小計は変わらない', async () => {
        render(<BottomFormworkPanel />);
        await screen.findByRole('button', { name: 'B1' });
        fireEvent.change(screen.getByLabelText('底受けの階で絞込'), { target: { value: '1F' } });
        expect(screen.queryByRole('button', { name: 'B3' })).toBeNull();
        expect(screen.getByText(/絞込合計/)).toHaveTextContent('1.20 ㎡');
        expect(screen.getByText(/案件全体の既知分小計/)).toHaveTextContent('未確定 1件');
    });

    it('拾う工区を選んだ案件は範囲を示し、境をまたぐ部材は拾う側の面積で絞込合計に入れる', async () => {
        const data = response();
        data.rows[0] = { ...data.rows[0], work_zone: 'straddle', zone_net_area_m2: 0.3 };
        data.work_zone = { selected: 'B', selected_label: 'B 工区（境 X2 より X3 側）', answered: false, outside_count: 2 };
        mocks.get.mockResolvedValue(data);
        render(<BottomFormworkPanel />);
        const beam = await screen.findByRole('button', { name: 'B1' });
        expect(within(beam.closest('tr')!).getByText('境をまたぐ（部材全体 1.20）')).toBeVisible();
        expect(screen.getByLabelText('底受けの拾う範囲')).toHaveTextContent(
            '拾う範囲：B 工区（境 X2 より X3 側）。範囲外の部材 2件は載せていません。');
        expect(screen.getByLabelText('底受けの拾う範囲')).toHaveTextContent('（確かめ待ち・仮の範囲）');
        fireEvent.change(screen.getByLabelText('底受けの階で絞込'), { target: { value: '1F' } });
        expect(screen.getByText(/絞込合計/)).toHaveTextContent('0.30 ㎡');
    });

    it('工区の決めごとが読めない案件は、両工区のままだと示す', async () => {
        mocks.get.mockResolvedValue({ ...response(), work_zone: { selected: null, errors: ['境の通り芯がありません'] } });
        render(<BottomFormworkPanel />);
        await screen.findByRole('button', { name: 'B1' });
        expect(screen.getByLabelText('底受けの拾う範囲')).toHaveTextContent('工区の決めごとが読めません');
    });

    it('工区の決めごとが無い案件は範囲を出さない', async () => {
        render(<BottomFormworkPanel />);
        await screen.findByRole('button', { name: 'B1' });
        expect(screen.queryByLabelText('底受けの拾う範囲')).toBeNull();
    });

    it('部材ボタンで階を切り替えて図面の部材を選択する', async () => {
        render(<BottomFormworkPanel />);
        fireEvent.click(await screen.findByRole('button', { name: 'B2' }));
        expect(mocks.floor).toHaveBeenCalledWith('2F');
        expect(mocks.select).toHaveBeenCalledWith(['B2']);
    });

    it('要再計算なら途中更新の可能性を示し、保存値をすべて旧値と断定しない', async () => {
        mocks.state.currentProject = { id: 'p1', calculation_stale_at: '2026-10-01' };
        render(<BottomFormworkPanel />);
        const warning = await screen.findByRole('alert');
        expect(warning).toHaveTextContent('現在の入力・設定での計算が完了していません');
        expect(warning).toHaveTextContent('途中まで更新された値が含まれる場合があります');
        expect(warning).not.toHaveTextContent('旧計算の参考値');
        expect(screen.getAllByText('要再計算')).toHaveLength(2);
        expect(screen.getByText('要確認・未計算')).toBeInTheDocument();
    });

    it.each([
        [1.205, '1.21'], [1.215, '1.22'], [1.0049, '1.00'],
        [1.005, '1.01'], [0.005, '0.01'],
    ])('表示丸めを既存数量の四捨五入に合わせる: %s → %s', async (value, display) => {
        const data = response();
        data.rows[0] = row('B1', '1F', value);
        data.summary.known_area_m2 = value;
        mocks.get.mockResolvedValue(data);
        render(<BottomFormworkPanel />);
        const beam = await screen.findByRole('button', { name: 'B1' });
        expect(within(beam.closest('tr')!).getByRole('cell', { name: display })).toBeInTheDocument();
        expect(screen.getByText(/案件全体の既知分小計/)).toHaveTextContent(`${display} ㎡`);
        expect(screen.getByText(/絞込の既知分小計/)).toHaveTextContent(`${display} ㎡`);
        const unknown = screen.getByRole('button', { name: 'B3' });
        expect(within(unknown.closest('tr')!).getByText('下面の計算根拠が未保存です。')).toBeInTheDocument();
        expect(within(unknown.closest('tr')!).queryByText(/控除前下面/)).toBeNull();
    });

    it('失敗した読取を再試行できる', async () => {
        mocks.get.mockRejectedValueOnce(new Error('connection failed'));
        render(<BottomFormworkPanel />);
        await screen.findByRole('alert');
        fireEvent.click(screen.getByRole('button', { name: '再読み込み' }));
        expect(await screen.findByRole('button', { name: 'B1' })).toBeInTheDocument();
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('案件切替後に旧案件の遅い応答を表示しない', async () => {
        let resolveOld: (data: BottomFormworkResponse) => void = () => {};
        mocks.get.mockReturnValueOnce(new Promise<BottomFormworkResponse>(resolve => { resolveOld = resolve; }));
        const view = render(<BottomFormworkPanel />);
        mocks.state.currentProject = { id: 'p2', calculation_stale_at: null };
        mocks.get.mockResolvedValue({ ...response(), project_id: 'p2', rows: [row('NEW', '1F', 2)] });
        view.rerender(<BottomFormworkPanel />);
        await screen.findByRole('button', { name: 'NEW' });
        resolveOld(response());
        await waitFor(() => expect(screen.queryByRole('button', { name: 'B1' })).toBeNull());
    });

    it('空案件は部材登録の案内を表示する', async () => {
        mocks.get.mockResolvedValue({ ...response(), rows: [], by_floor: [],
            summary: { known_area_m2: 0, total_area_m2: 0, unavailable_count: 0, member_count: 0 } });
        render(<BottomFormworkPanel />);
        expect(await screen.findByText(/部材がありません/)).toBeInTheDocument();
    });
    it('図面未照合では部材が全件計算済みでも案件・階別・絞込を既知分小計とする', async () => {
        const data: BottomFormworkResponse = {
            ...response(), rows: [row('B1', '1F', 1.2), row('B2', '2F', 0)],
            summary: { known_area_m2: 1.2, total_area_m2: null, unavailable_count: 0, member_count: 2 },
            by_floor: [
                { floor_id: '1F', floor_name: '1F', known_area_m2: 1.2, total_area_m2: null, unavailable_count: 0, member_count: 1 },
                { floor_id: '2F', floor_name: '2F', known_area_m2: 0, total_area_m2: null, unavailable_count: 0, member_count: 1 },
            ],
            drawing_coverage: { status: 'partial', review_state: 'stale', total_page_count: 3,
                reviewed_page_count: 0, excluded_page_count: 0, pending_page_count: 2, failed_page_count: 1,
                unresolved_page_count: 3, issues: ['図面が変更されたため再照合してください'] },
        };
        mocks.get.mockResolvedValue(data);
        render(<BottomFormworkPanel />);
        expect(await screen.findByLabelText('底受けの図面照合未完了')).toHaveTextContent('図面未確認 2頁・確認不能 1頁');
        expect(screen.getByText('図面が変更されたため再照合してください')).toBeInTheDocument();
        expect(screen.getByText(/案件全体の既知分小計/)).toHaveTextContent('1.20 ㎡');
        expect(screen.getByText(/絞込の既知分小計/)).toHaveTextContent('1.20 ㎡');
        expect(screen.getByText(/1F 既知分小計/)).toHaveTextContent('1.20 ㎡');
        fireEvent.change(screen.getByLabelText('底受けの階で絞込'), { target: { value: '2F' } });
        expect(screen.getByText(/絞込の既知分小計/)).toHaveTextContent('0.00 ㎡');
        expect(screen.queryByText(/絞込合計/)).toBeNull();
        expect(screen.getByLabelText('底受けの図面照合未完了')).toBeInTheDocument();
    });

    it('図面照合完了時は真のゼロと既存の合計表示を維持する', async () => {
        mocks.get.mockResolvedValue({ ...response(), rows: [row('B0', '1F', 0)],
            summary: { known_area_m2: 0, total_area_m2: 0, unavailable_count: 0, member_count: 1 },
            by_floor: [{ floor_id: '1F', floor_name: '1F', known_area_m2: 0, total_area_m2: 0, unavailable_count: 0, member_count: 1 }],
            drawing_coverage: { status: 'complete', review_state: 'current', total_page_count: 1,
                reviewed_page_count: 1, excluded_page_count: 0, pending_page_count: 0, failed_page_count: 0,
                unresolved_page_count: 0, issues: [] },
        });
        render(<BottomFormworkPanel />);
        await screen.findByRole('button', { name: 'B0' });
        expect(screen.queryByLabelText('底受けの図面照合未完了')).toBeNull();
        expect(screen.getByText(/案件全体合計/)).toHaveTextContent('0.00 ㎡');
        expect(screen.getByText(/絞込合計/)).toHaveTextContent('0.00 ㎡');
        expect(screen.getByText(/1F 合計/)).toHaveTextContent('0.00 ㎡');
    });

});
