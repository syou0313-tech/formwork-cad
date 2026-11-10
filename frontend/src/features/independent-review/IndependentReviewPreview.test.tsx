import { describe, expect, it } from 'vitest';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { IndependentReviewPreview } from './IndependentReviewPreview';
import { IndependentReviewDemo } from './IndependentReviewDemo';
import { makeSyntheticReviewFixture, syntheticIdentity } from './independentReviewFixture';
const props = () => ({ envelope: makeSyntheticReviewFixture(), currentIdentity: { ...syntheticIdentity }, loadedIdentity: { ...syntheticIdentity }, phase: 'loaded' as const, syntheticOnly: true });
describe('read-only independent preview', () => {
    it('shows missing/duplicate/dimension/orientation findings and nullable quantity', () => {
        render(<IndependentReviewPreview {...props()} />);
        for (const label of ['欠落・未対応', '重複', '寸法', '向き・軸']) expect(screen.getByText(label)).toBeInTheDocument();
        expect(screen.getByText('未確定・合計未表示')).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: /確認済み|採用|保存|再計算/ })).toBeNull();
    });
    it('navigates by origin and evidence id without colliding same ids', () => {
        render(<IndependentReviewPreview {...props()} />);
        const issue = screen.getByRole('article', { name: '検査項目 3' });
        fireEvent.click(within(issue).getByRole('button', { name: /比較観測側/ }));
        expect(within(screen.getByRole('region', { name: '選択した出典' })).getByText(/合成・独立比較伏図/)).toBeInTheDocument();
    });
    it('removes all evidence immediately after input revision changes', () => {
        const initial = props(); const { rerender } = render(<IndependentReviewPreview {...initial} />);
        rerender(<IndependentReviewPreview {...initial} currentIdentity={{ ...syntheticIdentity, viewRevision: 'changed' }} />);
        expect(screen.getByText('この照合結果は失効しています')).toBeInTheDocument();
        expect(screen.queryByRole('region', { name: '選択した出典' })).toBeNull();
        expect(screen.queryByText('dimension_mismatch')).toBeNull();
    });
    it('repeated synthetic edits stay invalidated until explicit synthetic reload', () => {
        render(<IndependentReviewDemo />);
        fireEvent.click(screen.getByRole('button', { name: '入力変更を模擬' }));
        fireEvent.click(screen.getByRole('button', { name: '入力変更を模擬' }));
        expect(screen.getByText('この照合結果は失効しています')).toBeInTheDocument();
        fireEvent.click(screen.getByRole('button', { name: '合成結果を再表示' }));
        expect(screen.getByText('dimension_mismatch')).toBeInTheDocument();
    });
});
