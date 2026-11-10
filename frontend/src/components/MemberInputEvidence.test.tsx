import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import type { Member } from '@/store/useProjectStore';
import { MemberInputEvidence } from './MemberInputEvidence';
afterEach(cleanup);
const baseMember: Member = { id: 'm1', type: 'FGB', name: 'FG1', pos_x: 0, pos_y: 0, pos_z: 0 };

describe('原読取の候補を採用入力と分けて表示する', () => {
    it('構造/施工/不明、天端と起点、可変高、別候補、PDF文字の証拠を保持して表示する', () => {
        const evidence = { source_text: 'FG1 (600) 800 / H2400 / h-350',
            dimension_candidates: [
                { basis: 'design', width: .6, depth: .8, height: null, source_text: '(600)x800' },
                { basis: 'shop', width: .8, depth: 1, height: 2.4, source_text: '800x1000 H2400' },
                { basis: 'unknown', width: null, depth: null, height: null, source_text: '凡例未読' },
            ], level: { reference: 'top', value_m: -.35, datum: 'global' },
            placement: { grid_x: 'X1', grid_y: 'Y2', offset_x_m: .41, offset_y_m: null, source_text: '410偏心' },
            variable_height: { source_text: 'H2400～2100', min_m: 2.1, max_m: 2.4,
                segments: [{ start_m: 0, end_m: 4, start_height_m: 2.4, end_height_m: 2.1 }] },
            unresolved_fields: ['height', 'level.floor_conversion', 'tile.input_evidence'],
        };
        const original = { input_evidence: evidence,
            input_evidence_alternatives: [{ source_text: '別タイルで中心と読取', level: { reference: 'center', value_m: 0, datum: 'floor' } }],
            pdf_text_candidates: [{ text: '(600)', bbox_2d: [.1, .2, .3, .4] }],
        };
        const before = structuredClone(original);
        render(<MemberInputEvidence member={{ ...baseMember, ai_extracted: original }} />);
        expect(screen.getByText('原文: FG1 (600) 800 / H2400 / h-350')).toBeVisible();
        expect(screen.getByText('寸法候補 1: 構造寸法（設計）')).toBeVisible();
        expect(screen.getByText('寸法候補 2: 施工・増打寸法')).toBeVisible();
        expect(screen.getByText('寸法候補 3: 基準不明')).toBeVisible();
        expect(screen.getByText(/標高候補: 天端 \/ -0.35 m \/ 絶対標高/)).toBeVisible();
        expect(screen.getAllByText(/読取高さ \(height\): 未読 m/)).toHaveLength(2);
        expect(screen.getByText(/区間 1: 位置 0 ～ 4 m/)).toBeVisible();
        expect(screen.getByText(/分割画像間で読取候補が不一致/)).toBeVisible();
        expect(screen.getByText(/梁の depth は断面せい/)).toBeVisible();
        expect(screen.getByText(/m 単位の寸法・座標ではありません/)).toBeVisible();
        expect(screen.getByText('原文: 別タイルで中心と読取')).toBeInTheDocument();
        expect(screen.getByText('標高候補: 中心 / 0 m / 当該階の基準から')).toBeInTheDocument();
        expect(screen.getByText('(600)')).toBeInTheDocument();
        expect(screen.queryByRole('button')).not.toBeInTheDocument();
        expect(original).toEqual(before);
    });
    it('壊れた旧候補や未記録を数値0に置き換えない', () => {
        render(<MemberInputEvidence member={{ ...baseMember, ai_extracted: { input_evidence: { source_text: null,
            dimension_candidates: [null], level: { value_m: null }, unresolved_fields: ['level.reference'] } } }} />);
        expect(screen.getByText('標高候補: 基準位置不明 / 未読 m / 標高の起点不明')).toBeVisible();
        expect(screen.getByText('未解決: 天端／下端／中心')).toBeVisible();
    });
});

describe('原読取記録を欠落させない', () => {
    it('33件目以降と不正形式の未解決情報を表示し、断面表や伏図の生記録も残す', () => {
        const original = { input_evidence: { unresolved_fields: [...Array.from({ length: 40 }, (_, index) => '未解決' + index), { raw: '部材が不明' }] },
            schedule_evidence: { source_text: '断面表の別候補' }, plan_read: { source_text: '伏図の別候補' } };
        const { container } = render(<MemberInputEvidence member={{ ...baseMember, ai_extracted: original }} />);
        expect(screen.getByText(/未解決39.*形式不明/)).toBeVisible();
        expect(container.querySelector('pre')?.textContent).toContain('断面表の別候補');
        expect(container.querySelector('pre')?.textContent).toContain('伏図の別候補');
        expect(container.querySelector('pre')?.textContent).toContain('部材が不明');
    });
    it('文字列形式の未解決情報と主証拠なしの断面表を捨てない', () => {
        const { rerender, container } = render(<MemberInputEvidence member={{ ...baseMember, ai_extracted: {
            input_evidence: { unresolved_fields: '対象の寸法線が不明' },
        } }} />);
        expect(screen.getByText('未解決: 対象の寸法線が不明')).toBeVisible();
        rerender(<MemberInputEvidence member={{ ...baseMember, ai_extracted: { schedule_evidence: { raw: '断面表だけ' } } }} />);
        expect(container.querySelector('pre')?.textContent).toContain('断面表だけ');
    });
});
