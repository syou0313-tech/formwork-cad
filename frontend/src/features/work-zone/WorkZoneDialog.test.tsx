/**
 * 拾う工区（施工の範囲）の画面（板 T-K0 の (3)・決定 24・2026-11-29）
 *
 * 固定する仕様:
 *   - 工区の決めごとがある現場では、サーバーの問いの文（A 工区・B 工区・境）と、拾う工区・境をまたぐ部材の扱いの選択肢、
 *     工区ごとの小計を出す。人が答えるまでは「答えが要ります」
 *   - 選んで「この範囲で拾う」を押すと、選んだ範囲と境の決めごとを送り、答え済みになる
 *   - 工区の決めごとが無い現場では問いを出さない（境を入れたい人だけが入れる）。足りない入力は送らずに理由を出す
 *   - 確定済みの案件は選べない
 * ストアは実物を使い、API だけをモックする。
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));
vi.mock('@/services/api', () => ({
    workZonesApi: { get: mocks.get, put: mocks.put },
    projectsApi: {}, readinessApi: {}, calculationApi: {}, membersApi: {},
}));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { useProjectStore } from '@/store/useProjectStore';
import type { WorkZoneReport, WorkZoneSide } from '@/services/api';
import { WorkZoneDialog } from './WorkZoneDialog';
import { draftErrors, draftFromReport, EMPTY_DRAFT, selectOptions } from './workZoneModel';

const SPEC = {
    axis: 'X' as const, grid: 'XA7', zones: [{ name: 'A', toward: 'XA8' }, { name: 'B', toward: 'XA6' }] as [WorkZoneSide, WorkZoneSide],
    selected: 'both', straddle: 'prorate_length',
};

function report(extra: Partial<WorkZoneReport> = {}): WorkZoneReport {
    return {
        configured: true, spec: SPEC, errors: [], answered: false,
        texts: {
            question: 'この現場は A 工区・B 工区に分かれています（境は XA7・A 工区は XA7 より XA8 側・B 工区は XA7 より XA6 側）。拾うのはどちらですか（A・B・両方）。境の線の上の部材はどう扱いますか',
            selected: '両方（A 工区・B 工区）', straddle: '境で切って、境に直交する長さで分ける（境の線の上の柱・梁は半分ずつ）',
        },
        split: {
            both: { area_m2: 26.5, volume_m3: 3, members: 3 },
            zones: [
                { name: 'A', area_m2: 13.5, volume_m3: 1.25, members: 2, inside_members: 1, share_area_m2: 1, provisional_area_m2: 0 },
                { name: 'B', area_m2: 13, volume_m3: 1.75, members: 2, inside_members: 1, share_area_m2: 3, provisional_area_m2: 0 },
            ],
            straddle: { members: 1, area_m2: 4, volume_m3: 1 },
            unplaced: { members: 0, area_m2: 0, volume_m3: 0, reasons: {} },
            sum_minus_both_m2: 0, selected: 'both', selected_area_m2: 26.5, selected_settled: true,
        },
        ...extra,
    };
}

const fetchCalculation = vi.fn(async () => {});

async function openDialog(settings: Record<string, unknown> = {}) {
    useProjectStore.setState({
        currentProject: { id: 'p1', name: '案件', settings } as never, workZoneOpen: true, fetchCalculation,
    });
    await act(async () => { render(<WorkZoneDialog />); });
}

beforeEach(() => { mocks.get.mockReset(); mocks.put.mockReset(); fetchCalculation.mockClear(); });
afterEach(() => { useProjectStore.setState({ workZoneOpen: false }); });

describe('拾う工区の画面', () => {
    it('AI が工区の図から読んだ仮の境は、出どころの文を問いの下に出す（人が答えるまで）', async () => {
        const source = 'AI が 工区わけ説明.pdf の 1 頁の図から読んだ仮の境です（見た所: 赤線が XA7 の上）';
        mocks.get.mockResolvedValue(report({ source, spec: { ...SPEC, source: { by: 'ai', page: 1 } } }));
        await openDialog();
        expect(screen.getByTestId('work-zone-source').textContent).toBe(source);
        expect(screen.getByTestId('work-zone-status').textContent).toContain('答えが要ります');
    });

    it('出どころが無い時は出どころの文を出さない', async () => {
        mocks.get.mockResolvedValue(report());
        await openDialog();
        expect(screen.queryByTestId('work-zone-source')).toBeNull();
    });

    it('問いの文・選択肢・小計を出し、選んだ範囲を送ると答え済みになる', async () => {
        mocks.get.mockResolvedValue(report());
        mocks.put.mockResolvedValue(report({ answered: true, spec: { ...SPEC, selected: 'A' } }));
        await openDialog();
        expect(screen.getByTestId('work-zone-question').textContent).toContain('境は XA7');
        expect(screen.getByTestId('work-zone-status').textContent).toContain('答えが要ります');
        expect(screen.getByLabelText('A 工区だけ（XA7 より XA8 側）')).toBeTruthy();
        expect((screen.getByLabelText('両方（A 工区・B 工区）') as HTMLInputElement).checked).toBe(true);
        expect(screen.getByText(/境で切って、境に直交する長さで分ける/)).toBeTruthy();
        expect(screen.getByTestId('work-zone-subtotals').textContent).toContain('13.50㎡');
        fireEvent.click(screen.getByLabelText('A 工区だけ（XA7 より XA8 側）'));
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'この範囲で拾う' })); });
        expect(mocks.put).toHaveBeenCalledWith('p1', expect.objectContaining({
            axis: 'X', grid: 'XA7', selected: 'A', straddle: 'prorate_length',
            zones: [{ name: 'A', toward: 'XA8' }, { name: 'B', toward: 'XA6' }],
        }));
        expect(screen.getByTestId('work-zone-status').textContent).toBe('答え済み');
        expect(screen.getByTestId('work-zone-notice')).toBeTruthy();
        // 画面の合計を読み直す
        expect(fetchCalculation).toHaveBeenCalledWith('p1');
    });

    it('工区の決めごとが無い現場では問いを出さず、足りない入力は送らない', async () => {
        mocks.get.mockResolvedValue({ configured: false, spec: null, errors: [], split: null, answered: false, texts: null });
        await openDialog();
        expect(screen.queryByTestId('work-zone-question')).toBeNull();
        expect(screen.getByTestId('work-zone-none')).toBeTruthy();
        await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'この範囲で拾う' })); });
        expect(mocks.put).not.toHaveBeenCalled();
        expect(screen.getByTestId('work-zone-errors').textContent).toContain('境の通り芯の名前を入れてください');
    });

    it('読めない時は保存させない（今の決めごとを見ないまま上書きしない）', async () => {
        mocks.get.mockRejectedValue(new Error('500'));
        await openDialog();
        expect((screen.getByRole('button', { name: 'この範囲で拾う' }) as HTMLButtonElement).disabled).toBe(true);
        expect(mocks.put).not.toHaveBeenCalled();
    });

    it('崩れた決めごとの値でも画面を落とさない', async () => {
        mocks.get.mockResolvedValue(report({ spec: { ...SPEC, zones: [{ name: 1, toward: null }, { name: 'B', toward: 'XA6' }] } as never }));
        await openDialog();
        expect(screen.getByTestId('work-zone-dialog')).toBeTruthy();
    });

    it('確定済みの案件は選べない', async () => {
        mocks.get.mockResolvedValue(report());
        await openDialog({ status: 'approved' });
        expect((screen.getByRole('button', { name: 'この範囲で拾う' }) as HTMLButtonElement).disabled).toBe(true);
        expect(screen.getByLabelText('A 工区だけ（XA7 より XA8 側）').matches(':disabled')).toBe(true);
    });
});

describe('工区の下書きの検査（サーバーの parse_spec と同じ決まり）', () => {
    it('境と同じ通り芯・重なる名前・どちらでもない選択を断る', () => {
        const ok = draftFromReport(report());
        expect(draftErrors(ok)).toEqual([]);
        expect(draftErrors({ ...ok, firstToward: 'XA7' })).toContain('工区の側の通り芯は、境と違う 2 本にします');
        expect(draftErrors({ ...ok, secondName: 'A' })).toContain('工区の名前が重なっています');
        expect(draftErrors({ ...ok, selected: 'C' })).toContain('拾う工区を選んでください');
        expect(draftErrors({ ...ok, grid: 'X A7' })).toContain('境の通り芯の名前を入れてください');
        expect(selectOptions(EMPTY_DRAFT).map(o => o.value)).toEqual(['A', 'B', 'both']);
    });
});
