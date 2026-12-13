import { StrictMode } from 'react';
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useProjectStore } from '@/store/useProjectStore';
import { useAuthStore } from '@/store/useAuthStore';
import { QuestionListDialog } from '@/features/question-list/QuestionListDialog';
import { WatchDialog } from './WatchDialog';

const requests = vi.hoisted(() => ({
    questions: vi.fn(), watch: vi.fn(), fix: vi.fn(), answer: vi.fn(),
}));
vi.mock('@/services/api', () => ({
    questionListApi: { get: requests.questions },
    watchApi: { get: requests.watch, fix: requests.fix, answer: requests.answer },
    projectsApi: { get: async () => ({ data: { settings: {}, calculation_stale_at: '2026-12-13' } }) },
    membersApi: { list: async () => ({ data: { members: [] } }) },
    faceClassesApi: { get: async () => ({ classes: [] }) },
    calculationApi: { get: async () => ({ data: null }) },
}));
vi.mock('next/link', () => ({
    default: ({ href, onNavigate, children }: {
        href: string; onNavigate: (event: { preventDefault: () => void }) => void; children: React.ReactNode;
    }) => <a href={href} onClick={event => { event.preventDefault(); onNavigate(event); }}>{children}</a>,
}));

const page = { drawing: '基礎.pdf', drawing_id: 'd', page: 1, source_sha256: 'a'.repeat(64), section_warnings: [] };
const addition = {
    key: 'plan_sections:d:1', kind: 'plan_sections', title: '壁が未登録', fingerprint: 'aa',
    question: '基礎に腰壁はありますか', evidence: '原図に基礎の断面図があります。', details: ['断面 A-A'],
    location: page, low_m2: null, high_m2: null, options: [], resolved: false, state: 'unanswered',
    fix: { walls: true, floors: ['f1'] }, convention: 49,
};
const wall = { member_id: 'w1', floor_id: 'f1', name: '腰壁', from_question: true };
const other = { ...wall, member_id: 'w2' };
const review = {
    ...addition, kind: 'section_reconciliation', key: 'section_reconciliation:d:1', fingerprint: 'bb',
    title: '壁を照合してください', question: '未登録や重複はありますか', fix: null,
    location: { ...page, section_walls: [wall, other] },
};
const questions = ({ key, title }: typeof addition | typeof review) => ({
    questions: [
        { id: 'other', stage: 5, state: 'open', target: 'calculation_settings', title: '別の設定' },
        { id: 'watch:' + key, stage: 5, state: 'open', target: 'watch', target_key: key, title },
    ],
    stages: [{ stage: 5, title: '伏図', open: 2 }], summary: { total: 2, open: 2 },
});

function mount() {
    return render(<StrictMode><WatchDialog /><QuestionListDialog /></StrictMode>);
}

describe('腰壁の質問と読取確認の往復', () => {
    beforeEach(() => {
        vi.clearAllMocks();
        useAuthStore.setState({ user: { role: 'member' } as never, isLoading: false });
        useProjectStore.setState({
            currentProject: { id: 'p1', name: '案件1', settings: {}, floors: [{ id: 'f1', name: '1階' }] },
        } as never);
        requests.questions.mockResolvedValue(questions(addition));
        requests.watch.mockResolvedValue({ suspicions: [addition] });
    });
    afterEach(() => {
        act(() => useProjectStore.getState().setProject(null));
    });

    it('質問を隠さず根拠だけを閉じ、注意、面積不明と書きかけの寸法を保つ', async () => {
        requests.watch.mockResolvedValue({ suspicions: [{
            ...addition, location: { ...page, section_warnings: ['旧記録です。現行の原図と照合してください。'] },
        }] });
        useProjectStore.getState().setWatchOpen(true, addition.key);
        mount();
        expect(await screen.findByRole('heading', { name: addition.question })).toBeVisible();
        expect(screen.getByText('量は不明')).toBeVisible();
        expect(screen.getByText(/旧記録です/)).toBeVisible();
        expect(screen.getByTestId('watch-evidence')).not.toBeVisible();
        fireEvent.change(screen.getByLabelText('1 行目の長さ（mm）'), { target: { value: '9,500' } });
        fireEvent.click(screen.getByText('根拠・補足を開く'));
        expect(screen.getByTestId('watch-evidence')).toBeVisible();
        expect(screen.getByText('断面 A-A')).toBeVisible();
        fireEvent.click(screen.getByText('根拠・補足を閉じる'));
        expect(screen.getByTestId('watch-details')).not.toBeVisible();
        expect(screen.getByDisplayValue('9,500')).toBeVisible();
        expect(requests.fix).not.toHaveBeenCalled();
        expect(requests.answer).not.toHaveBeenCalled();
    });

    it('仮配置後の照合行と選択した壁へ戻り、閉じると質問を読み直し元の絞り込みに1画面ずつ戻る', async () => {
        useProjectStore.getState().setQuestionListOpen(true);
        const first = mount();
        await screen.findByText(addition.title);
        fireEvent.click(screen.getByRole('button', { name: 'すべて' }));
        fireEvent.click(screen.getByRole('button', { name: '見落としの疑いを開く' }));
        await screen.findByRole('region', { name: '照合中の原図' });
        expect(screen.getAllByRole('dialog')).toHaveLength(1);
        for (const [label, value] of [['長さ', '10,000'], ['高さ', '300'], ['厚さ', '120']]) {
            fireEvent.change(screen.getByLabelText(`1 行目の${label}（mm）`), { target: { value } });
        }
        requests.fix.mockResolvedValue({ suspicions: [review], fixed: { count: 2, floor_ids: ['f1'] } });
        fireEvent.click(screen.getByTestId('watch-walls-create'));
        await screen.findByRole('link');
        expect(useProjectStore.getState().watchTargetKey).toBe(review.key);
        fireEvent.change(screen.getByLabelText('確認する壁'), { target: { value: 'w2' } });
        fireEvent.click(screen.getByRole('link'));
        first.unmount();

        requests.questions.mockResolvedValue(questions(review));
        requests.watch.mockResolvedValue({ suspicions: [{ ...review, fingerprint: '寸法修正後' }] });
        mount();
        await screen.findByRole('region', { name: '照合中の原図' });
        expect(screen.getAllByRole('dialog')).toHaveLength(1);
        expect(screen.getByLabelText('確認する壁')).toHaveValue('w2');
        expect(screen.getByRole('link')).toHaveAttribute('href', expect.stringContaining('member=w2'));
        expect(screen.queryByText(/指定された質問を確認できません/)).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: '閉じる' }));

        const row = await screen.findByTestId('question-watch:' + review.key);
        expect(screen.getAllByRole('dialog')).toHaveLength(1);
        expect(row).toHaveAttribute('aria-current', 'step');
        expect(within(row).getByRole('button')).toHaveFocus();
        expect(screen.getByRole('button', { name: 'すべて' })).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(screen.getByRole('button', { name: '質問の一覧を閉じる' }));
        expect(useProjectStore.getState()).toMatchObject({ questionVisit: null, watchTargetKey: null, watchReview: null });
        expect(requests.fix).toHaveBeenCalledOnce();
        expect(requests.answer).not.toHaveBeenCalled();
    });

    it('見張りから直接移動した時は絞り込みを復元し、消えた壁を別の壁で代用しない', async () => {
        requests.watch.mockResolvedValue({ suspicions: [review] });
        useProjectStore.getState().setWatchOpen(true);
        const first = mount();
        fireEvent.click(await screen.findByRole('button', { name: /未解決・面積不明/ }));
        fireEvent.change(screen.getByLabelText('確認する壁'), { target: { value: 'w2' } });
        fireEvent.click(screen.getByRole('link'));
        first.unmount();
        requests.watch.mockResolvedValue({ suspicions: [{ ...review, location: { ...page, section_walls: [wall] } }] });
        mount();
        expect(await screen.findByText(/前に選んだ壁は現在の照合対象にありません/)).toBeVisible();
        expect(screen.queryByRole('link')).toBeNull();
        expect(screen.getByLabelText('確認する壁')).toHaveValue('');
        fireEvent.change(screen.getByLabelText('確認する壁'), { target: { value: 'w1' } });
        expect(screen.getByRole('link')).toHaveAttribute('href', expect.stringContaining('member=w1'));
        fireEvent.click(screen.getByRole('button', { name: /原図を閉じる/ }));
        expect(screen.getByRole('button', { name: /未解決・面積不明/ })).toHaveAttribute('aria-pressed', 'true');
        fireEvent.click(screen.getByRole('button', { name: '閉じる' }));
        expect(screen.queryByRole('dialog')).toBeNull();
        expect(requests.questions).not.toHaveBeenCalled();
    });

    it('照合先の版が変わったら自動で開かず、案件を切り替えたら照合先を消す', async () => {
        useProjectStore.getState().setWatchOpen(true, review.key);
        requests.watch.mockResolvedValue({ suspicions: [review] });
        const first = mount();
        fireEvent.click(await screen.findByRole('link'));
        first.unmount();
        requests.watch.mockResolvedValue({ suspicions: [{
            ...review, location: { ...review.location, source_sha256: 'b'.repeat(64) },
        }] });
        mount();
        await screen.findByText(/指定された質問を確認できません/);
        expect(screen.queryByRole('img')).toBeNull();
        act(() => useProjectStore.getState().setProject({ id: 'p2', floors: [] } as never));
        await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
        expect(useProjectStore.getState()).toMatchObject({
            watchOpen: false, watchTargetKey: null, watchReview: null, questionVisit: null, questionListOpen: false,
        });
    });
});
