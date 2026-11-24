import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Member } from '@/store/useProjectStore';
vi.mock('@/store/useProjectStore', () => ({ useProjectStore: () => ({ currentProject: { id: 'p1', floors: [] } }) }));
vi.mock('@/services/api', () => ({ drawingsApi: { list: vi.fn(() => Promise.resolve({ drawings: [] })) } }));
import { DrawingTraceModal } from './DrawingTraceModal';

const member = (page: number | null = 1) => ({
    id: 'm1', floor_id: 'f1', type: 'GIR', name: 'G1', width: 5, height: .6, depth: .3, pos_x: 0, pos_y: 0, pos_z: 0,
    is_locked: false, is_confirmed: false, is_deleted: false, source_drawing_id: 'd1', source_page: page,
} as Member);
afterEach(cleanup);

describe('図面の画像の待ち', () => {
    it('読み込む間は待ちを出し、読み込めたら消す', () => {
        render(<DrawingTraceModal member={member()} onClose={vi.fn()} />);
        expect(screen.getByText('図面を読み込んでいます…')).toBeVisible();
        fireEvent.load(screen.getByAltText('G1 の読み取り元図面'));
        expect(screen.queryByText('図面を読み込んでいます…')).toBeNull();
    });

    it('読み込めなければそう出し、別の頁に変わったら待ちに戻る', () => {
        const ui = render(<DrawingTraceModal member={member()} onClose={vi.fn()} />);
        fireEvent.error(screen.getByAltText('G1 の読み取り元図面'));
        expect(screen.getByText('図面を読み込めませんでした')).toBeVisible();
        ui.rerender(<DrawingTraceModal member={member(2)} onClose={vi.fn()} />);
        expect(screen.queryByText('図面を読み込めませんでした')).toBeNull();
        expect(screen.getByText('図面を読み込んでいます…')).toBeVisible();
    });

    it('出所の図面が無い部材には待ちを出さない', () => {
        render(<DrawingTraceModal member={member(null)} onClose={vi.fn()} />);
        expect(screen.queryByText('図面を読み込んでいます…')).toBeNull();
    });
});
