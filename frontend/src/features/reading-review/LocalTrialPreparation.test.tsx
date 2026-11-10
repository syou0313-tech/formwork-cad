import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import type { ReadingReviewData } from '@/services/api';
import type { ReadingImageState } from './ReadingDrawing';
import { LocalTrialPreparation } from './LocalTrialPreparation';
import { localDrawingReference } from './localTrialPreparation';

const hash = 'a'.repeat(64);
const data = (patch: Partial<NonNullable<ReadingReviewData['drawing']>> = {}): ReadingReviewData => ({
    drawing: { id: 'd1', page: 2, image_url: `/api/projects/p1/drawings/d1/pages/2/image?source_sha256=${hash}`, ...patch },
    flags: {}, overlay: null, quantity_basis: 'design', page_member_ids: [], missing_symbols: [],
});
afterEach(cleanup);

describe('local-only drawing reference', () => {
    it('returns only the current metadata, with no readiness or approval field', () => {
        expect(localDrawingReference('p1', data())).toEqual({ state: 'reference_only', drawingId: 'd1', page: 2, sourceSha256: hash });
    });
    it.each([
        ['missing hash', '/api/projects/p1/drawings/d1/pages/2/image'],
        ['old drawing', `/api/projects/p1/drawings/old/pages/2/image?source_sha256=${hash}`],
        ['old page', `/api/projects/p1/drawings/d1/pages/1/image?source_sha256=${hash}`],
        ['old project', `/api/projects/old/drawings/d1/pages/2/image?source_sha256=${hash}`],
        ['remote origin', `https://example.com/api/projects/p1/drawings/d1/pages/2/image?source_sha256=${hash}`],
        ['scheme relative', `//example.com/api/projects/p1/drawings/d1/pages/2/image?source_sha256=${hash}`],
        ['duplicate hash', `/api/projects/p1/drawings/d1/pages/2/image?source_sha256=${hash}&source_sha256=${hash}`],
        ['bad hash', '/api/projects/p1/drawings/d1/pages/2/image?source_sha256=unknown'],
        ['fragment', `/api/projects/p1/drawings/d1/pages/2/image?source_sha256=${hash}#old`],
    ])('refuses %s', (_, image_url) => {
        expect(localDrawingReference('p1', data({ image_url }))).toEqual({ state: 'unversioned' });
    });
    it.each([0, -1, 1.5, Number.NaN])('refuses invalid page %s', page => {
        expect(localDrawingReference('p1', data({ page }))).toEqual({ state: 'unversioned' });
    });
    it('does not retain a previous source when current data is absent', () => {
        localDrawingReference('p1', data());
        expect(localDrawingReference('p1', null)).toEqual({ state: 'unavailable' });
    });
});

describe('local trial preparation panel', () => {
    it('always identifies missing proof and never offers a send action or a price', () => {
        render(<LocalTrialPreparation scopeKey="o1/u1/p1/f1/input1" projectId="p1" data={data()} imageState="loaded" />);
        const panel = screen.getByLabelText('AI局所試験の準備情報');
        expect(panel).toHaveTextContent('実送信不可・実承認未取得・費用上限未検証');
        expect(panel).toHaveTextContent('実行状況を照会していません');
        expect(panel).toHaveTextContent('既存のAI取込機能を停止するものではありません');
        expect(panel).toHaveTextContent('部材の「確認」と外部送信・課金の承認は別');
        expect(panel).toHaveTextContent('画像を保存した後に、範囲・モデル・最大回数・費用・期限を確認できます');
        expect(panel).toHaveTextContent('画像の読込成功・原本の最新性・正式版・送信対象への採用を保証する情報ではありません');
        expect(panel.querySelectorAll('button, a, form')).toHaveLength(0);
        expect(panel).not.toHaveTextContent(/USD|準備完了|承認済み/);
    });
    it.each<ReadingImageState>(['loading', 'failed', 'unavailable'])('hides all old metadata while image is %s', imageState => {
        const ui = render(<LocalTrialPreparation scopeKey="o1/u1/p1/f1/input1" projectId="p1" data={data()} imageState="loaded" />);
        expect(screen.getByText(new RegExp(hash))).toBeInTheDocument();
        ui.rerender(<LocalTrialPreparation scopeKey="o1/u1/p1/f1/input1" projectId="p1" data={data()} imageState={imageState} />);
        expect(screen.queryByLabelText('現在の図面参照')).toBeNull();
        expect(screen.queryByText(new RegExp(hash))).toBeNull();
        expect(screen.getByRole('status', { hidden: true })).toHaveTextContent('以前の図面参照や契約情報は利用できません');
    });
    it('removes metadata after response invalidation and after a project change', () => {
        const ui = render(<LocalTrialPreparation scopeKey="o1/u1/p1/f1/input1" projectId="p1" data={data()} imageState="loaded" />);
        ui.rerender(<LocalTrialPreparation scopeKey="o1/u1/p1/f1/input1" projectId="p1" data={null} imageState="loaded" />);
        expect(screen.queryByText(new RegExp(hash))).toBeNull();
        ui.rerender(<LocalTrialPreparation scopeKey="o1/u1/p2/f1/input1" projectId="p2" data={data()} imageState="loaded" />);
        expect(screen.queryByText(new RegExp(hash))).toBeNull();
    });
    it('does not equate a versioned image reference with a verified transmission contract', () => {
        render(<LocalTrialPreparation scopeKey="o1/u1/p1/f1/input1" projectId="p1" data={data()} imageState="loaded" />);
        expect(within(screen.getByLabelText('現在の図面参照')).getByText(/図面ID：d1 ／ 2頁/)).toBeInTheDocument();
        expect(screen.getByText(/画像を保存した後に、範囲・モデル・最大回数・費用・期限を確認できます/)).toBeInTheDocument();
        expect(screen.getByText(/合成試験の成功は実行許可ではありません/)).toBeInTheDocument();
    });
});

describe('local trial size choices', () => {
    it('starts with three plain choices and no target or default authorization', () => {
        render(<LocalTrialPreparation scopeKey="o1/u1/p1/f1/input1" projectId="p1" data={data()} imageState="loaded" />);
        const choices = screen.getAllByRole('radio');
        expect(choices).toHaveLength(3);
        choices.forEach(choice => expect(choice).not.toBeChecked());
        expect(screen.getByRole('group', { name: '局所試験の大きさ' })).toBeVisible();
        expect(screen.getByLabelText('選択内容の確認')).toHaveTextContent('選択：未選択');
    });
    it.each([
        ['小', 1, 3], ['中', 2, 6], ['大', 4, 12],
    ] as const)('shows the same safe workflow for %s with only the capacity changed', (label, regions, calls) => {
        render(<LocalTrialPreparation scopeKey="o1/u1/p1/f1/input1" projectId="p1" data={data()} imageState="loaded" />);
        const choice = screen.getByRole('radio', { name: new RegExp('^' + label + ' ') });
        fireEvent.click(choice);
        fireEvent.click(choice);
        expect(choice).toBeChecked();
        const summary = screen.getByLabelText('選択内容の確認');
        expect(summary).toHaveTextContent(`選択：${label} ／ 対象範囲の目安：最大${regions}箇所`);
        expect(summary).toHaveTextContent(`最大呼び出し：${calls}回（${regions}箇所 × 3工程）`);
        expect(summary).toHaveTextContent('実際の対象：未指定');
        expect(summary).toHaveTextContent('抽出 → 候補を見せずに独立して再読 → 分類');
        expect(summary).toHaveTextContent('自動再試行・追加呼び出しなし');
        expect(summary).toHaveTextContent('実契約の上限は未取得');
        expect(summary).toHaveTextContent('費用：未確定');
        expect(summary).toHaveTextContent('送信：不可');
        expect(summary).toHaveTextContent('画質は全サイズで維持する方針');
        expect(summary).toHaveTextContent('精度の保証ではありません');
        expect(summary).toHaveTextContent('大も全図面の完了ではありません');
        expect(summary).toHaveTextContent('承認にはなりません');
        expect(screen.queryAllByRole('button')).toHaveLength(0);
        expect(summary).not.toHaveTextContent(/USD|承認済み|準備完了/);
    });
    it('ignores legacy approval/contract fields instead of adopting them as the selected scope', () => {
        const response = {
            ...data(), trial_contract: { approved: true, mode: 'large', max_calls: 12, roi_ids: ['old-roi'] },
            approved: true, cost_cap_usd: 6,
        } as ReadingReviewData;
        render(<LocalTrialPreparation scopeKey="o1/u1/p1/f1/input1" projectId="p1" data={response} imageState="loaded" />);
        fireEvent.click(screen.getByRole('radio', { name: /^小 / }));
        const panel = screen.getByLabelText('AI局所試験の準備情報');
        expect(panel).toHaveTextContent('実承認未取得');
        expect(panel).toHaveTextContent('実際の対象：未指定');
        expect(panel).not.toHaveTextContent(/old-roi|USD|承認済み/);
        expect(screen.getByLabelText('選択内容の確認')).toHaveTextContent('最大呼び出し：3回');
    });
});
