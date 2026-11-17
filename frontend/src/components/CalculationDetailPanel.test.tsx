/**
 * 計算詳細の計算根拠（2026-11-14 壁打ち: 最下階の柱の根拠を区分ごとの行と量で）
 *   - 根拠の文は行に分かれる（理由・最下階の柱・基礎柱の行）。画面は行を分けたまま出す
 *   - 最下階の柱の決めの行に、同じ柱の formwork_b の根拠（column_zones）から区分ごとの型枠を添える
 */
import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ reasons: vi.fn() }));
vi.mock('@/services/api', () => ({ calculationDetailApi: { reasons: mocks.reasons, processOpenings: vi.fn() } }));
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }));

import { useProjectStore } from '@/store/useProjectStore';
import {
    CalculationDetailPanel, ZONES_NOT_LOADED, formworkByMember, groupConsecutiveReasons, reasonTypeLabel, zoneFormworkLine,
} from './CalculationDetailPanel';

const LOWEST = {
    id: 'r1', member_id: 'c1', calculation_type: 'lowest_column', type_label: '最下階の柱・基礎柱',
    rule_applied: '基準 第4編第1章第2節(2)', output_value: 2.15,
    reasoning: '基礎梁上面から（基準 第4編第1章第2節(2)）\n最下階の柱: 下端 +0.000m → -0.400m（0.400m 延ばした・コンクリート 0.400m³）\n'
        + '基礎柱: -0.400m → -2.150m（1.750m・基礎が入力に無いので、柱に接する基礎梁の一番低い下端まで・コンクリート 1.750m³）',
    created_at: '2026-11-14T12:00:00+00:00',
};
const FORMWORK = {
    id: 'r2', member_id: 'c1', calculation_type: 'formwork_b', type_label: '型枠（形の計算）',
    rule_applied: '3D幾何接触', output_value: 24.6,
    reasoning: '型枠面積 24.6 m²', created_at: '2026-11-14T12:00:01+00:00',
    input_values: { column_zones: { lowest_column_extension: { area_m2: 1.6 }, foundation_column: { area_m2: 7 } } },
};

describe('計算詳細の最下階の柱の根拠', () => {
    it('同じ柱の formwork_b の column_zones から区分ごとの型枠を添える（無ければ添えない・打ち切りなら黙らない）', () => {
        const both = formworkByMember([LOWEST, FORMWORK]);
        expect(zoneFormworkLine(LOWEST, both))
            .toBe('型枠（柱の側面・控除の後・形の計算）: 最下階の柱の延びた分 1.60㎡・基礎柱 7.00㎡');
        expect(zoneFormworkLine(LOWEST, formworkByMember([LOWEST]))).toBeNull();
        expect(zoneFormworkLine(LOWEST, formworkByMember([LOWEST]), true)).toBe(ZONES_NOT_LOADED);
        expect(zoneFormworkLine(FORMWORK, both)).toBeNull();
    });

    it('根拠の文の行を分けたまま出し、区分の型枠の行を添える', async () => {
        mocks.reasons.mockResolvedValue({ reasons: [FORMWORK, LOWEST], total: 2, truncated: false });
        useProjectStore.setState({ currentProject: { id: 'p1', name: '案件1', floors: [], settings: {} } } as never);
        render(<CalculationDetailPanel onClose={() => undefined} />);
        expect(await screen.findByText('最下階の柱・基礎柱')).toBeTruthy();
        const texts = screen.getAllByTestId('calculation-reason-text');
        const lowest = texts.find(node => node.textContent?.startsWith('基礎梁上面から'))!;
        expect(lowest.className).toContain('whitespace-pre-line');
        expect(lowest.textContent?.split('\n')).toHaveLength(3);
        expect(screen.getByTestId('calculation-reason-zones').textContent)
            .toBe('型枠（柱の側面・控除の後・形の計算）: 最下階の柱の延びた分 1.60㎡・基礎柱 7.00㎡');
    });

    it('種類の名前はサーバーの名前（無い時は種類の名前のまま）で、同じ種類が続く行は件数つきの 1 つにまとめる（2026-11-15）', async () => {
        expect(reasonTypeLabel(FORMWORK)).toBe('型枠（形の計算）');
        expect(reasonTypeLabel({ ...FORMWORK, type_label: null })).toBe('formwork_b');
        const rows = [
            { ...FORMWORK, id: 'a', member_id: 'm1' }, { ...FORMWORK, id: 'b', member_id: 'm2' },
            { ...FORMWORK, id: 'c', member_id: 'm3' }, LOWEST, { ...FORMWORK, id: 'd', member_id: 'm4' },
        ];
        expect(groupConsecutiveReasons(rows).map(g => [g.label, g.rows.length]))
            .toEqual([['型枠（形の計算）', 3], ['最下階の柱・基礎柱', 1], ['型枠（形の計算）', 1]]);
        mocks.reasons.mockResolvedValue({ reasons: rows, total: 5, truncated: false });
        useProjectStore.setState({ currentProject: { id: 'p1', name: '案件1', floors: [], settings: {} } } as never);
        render(<CalculationDetailPanel onClose={() => undefined} />);
        const group = await screen.findByTestId('calculation-reason-group');
        expect(group.querySelector('summary')?.textContent).toBe('型枠（形の計算） 3 件');
        expect(group.querySelectorAll('[data-testid="calculation-reason"]')).toHaveLength(3);
        expect(screen.getAllByTestId('calculation-reason')).toHaveLength(5);
        expect(screen.queryByText('formwork_b')).toBeNull();
        expect((group as HTMLDetailsElement).open).toBe(false);   // 毎回の計算の明細は閉じて件数だけ
    });

    it('計算の誤りの行のまとまりは最初から開いて、文が読める（2026-11-15 レビュー）', async () => {
        const failure = { ...FORMWORK, calculation_type: 'formwork_b_error', type_label: '計算の誤り（形の計算）',
            reasoning: '立体差分を計算できません。旧数量は採用しない' };
        const rows = [{ ...failure, id: 'e1', member_id: 'm1' }, { ...failure, id: 'e2', member_id: 'm2' }];
        expect(groupConsecutiveReasons(rows).map(g => [g.label, g.open])).toEqual([['計算の誤り（形の計算）', true]]);
        mocks.reasons.mockResolvedValue({ reasons: rows, total: 2, truncated: false });
        useProjectStore.setState({ currentProject: { id: 'p1', name: '案件1', floors: [], settings: {} } } as never);
        render(<CalculationDetailPanel onClose={() => undefined} />);
        const group = await screen.findByTestId('calculation-reason-group');
        expect((group as HTMLDetailsElement).open).toBe(true);
        expect(group.querySelector('summary')?.textContent).toBe('計算の誤り（形の計算） 2 件');
    });
});
