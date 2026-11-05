import { cleanup, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Member } from '@/store/useProjectStore';
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({ currentProject: null }) }));
vi.mock('@/services/api', () => ({ drawingsApi: { list: vi.fn() } }));
import { DrawingTraceModal } from './DrawingTraceModal';

const member = (extra: Partial<Member> = {}): Member => ({
    id: 'm1', floor_id: 'f1', type: 'GIR', name: 'G1', width: 5, height: .6, depth: .3,
    pos_x: 0, pos_y: 0, pos_z: 0, formwork_area: 7.5, formwork_area_sfcgal: 6,
    is_locked: false, is_confirmed: false, is_deleted: false,
    ai_extracted: { width: .3, height: .6, depth: .6, name: 'G1', type: 'GIR',
        derived: { width: 5, height: .6, depth: .3 },
        plan_read: { width: .2504, height: .5, depth: .5, name: 'G1', type: 'GIR' },
        schedule_evidence: { symbol: 'G1', floor_scope: '2F', source_page: 12, confidence: .2,
            dimensions_m: { width: .3, depth: .6, height: null } },
    }, ...extra,
} as Member);
afterEach(cleanup);

describe('Drawing number provenance', () => {
    it('伏図の原読取と表の適用値を取り違えず、小数を隠さない', () => {
        render(<DrawingTraceModal member={member()} onClose={vi.fn()} />);
        const row = screen.getAllByText('幅 (m)').find(element => element.closest('tr'))!.closest('tr')!;
        expect(within(row).getByText('0.2504')).toBeVisible();
        expect(within(row).queryByText('0.3')).not.toBeInTheDocument();
        const evidence = screen.getByLabelText('適用した断面表');
        expect(evidence).toHaveTextContent('G1 / 2F / 12頁');
        expect(evidence).toHaveTextContent('幅 0.3 / せい 0.6');
        expect(evidence).toHaveTextContent('20%');
    });

    it.each([
        [{ is_locked: true }, '7.50 m²'],
        [{ type: 'STR' }, '7.50 m²'],
        [{ type: 'GIR' }, '6.00 m²'],
    ])('帳票と同じ採用系統を表示する %s', (extra, expected) => {
        render(<DrawingTraceModal member={member(extra)} onClose={vi.fn()} />);
        expect(screen.getByText(expected)).toBeVisible();
    });

    it('旧記録の未保存原読取を原図の値と断定しない', () => {
        render(<DrawingTraceModal member={member({ ai_extracted: { width: .3 } })} onClose={vi.fn()} />);
        expect(screen.getByRole('columnheader', { name: '取込時記録' })).toBeVisible();
        expect(screen.queryByRole('columnheader', { name: '伏図の読取' })).not.toBeInTheDocument();
    });
});
