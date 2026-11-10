
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Member } from '@/store/useProjectStore';
import type { MemberEvidenceIssue } from '@/types/inputReview';

const mocks = vi.hoisted(() => ({
    submit: vi.fn(), resolve: vi.fn(), projectId: 'project-a',
}));
vi.mock('@/store/useProjectStore', () => ({
    useProjectStore: () => ({
        currentProject: { id: mocks.projectId, quantity_basis: 'design' },
        submitMemberReview: mocks.submit, resolveMemberEvidence: mocks.resolve,
    }),
}));
import { MemberInputReviewForm } from './MemberInputReviewForm';

const drawings = [{ id: 'drawing-a', filename: '基礎伏図.pdf', page_count: 3 }];
const note = 'X4/Y1のF2の寸法線はX方向800、Y方向1600。750は隣接するC1の寸法なので採らない。';
const issues: MemberEvidenceIssue[] = [
    { id: 'dimension-depth', code: 'unresolved_field', message: 'depth と平面Y寸法の対応が未解決', state: 'pending', resolved: false },
    { id: 'candidate-conflict', code: 'candidate_conflict', message: '同一区分の複数候補の採用理由が未解決', state: 'pending', resolved: false },
];
const member = (overrides: Partial<Member> = {}): Member => ({
    id: 'm1', name: 'F2', type: 'FND', width: .8, depth: 1.6, height: .45,
    pos_x: 1, pos_y: 2, pos_z: 0, offset_x: 0, offset_y: 0,
    source_drawing_id: 'drawing-a', source_page: 2,
    properties: { input_review: { basis: 'design', note: '伏図のF2を採用', level_reference: 'top',
        level_value_m: 0, level_datum: 'floor', dimensions_checked: false, position_checked: false } },
    input_status: { required_fields: ['width', 'depth', 'height'], missing_fields: [],
        issues: [], confirmation_required: true, can_confirm: false, is_confirmed: false,
        input_fingerprint: 'context-1', quantity_blocking: true,
        evidence_review: { context_fingerprint: 'context-1', pending_count: 2, quantity_blocking: true, issues } },
    ...overrides,
});
const resolved = (source = member(), ids = ['dimension-depth'], explanation = note): Member => {
    const review = source.input_status!.evidence_review!;
    const nextIssues = review.issues.map(issue => ids.includes(issue.id) ? {
        ...issue, resolved: true, state: 'resolved' as const,
        resolution: { note: explanation, source_drawing_id: source.source_drawing_id!, source_page: source.source_page!,
            user_id: 'user-1', registered_at: '2026-11-09T12:00:00Z' },
    } : issue);
    return { ...source, input_status: { ...source.input_status!, evidence_review: {
        ...review, issues: nextIssues, pending_count: nextIssues.filter(issue => !issue.resolved).length,
        quantity_blocking: nextIssues.some(issue => !issue.resolved),
    } } };
};
function deferred<T>() {
    let resolve!: (value: T) => void;
    let reject!: (reason: unknown) => void;
    const promise = new Promise<T>((accept, fail) => { resolve = accept; reject = fail; });
    return { promise, resolve, reject };
}
const change = (label: string, value: string) => fireEvent.change(screen.getByLabelText(label), { target: { value } });
const register = () => fireEvent.click(screen.getByRole('button', { name: '項目 1 の根拠を登録' }));
const confirm = () => screen.getByRole('button', { name: '照合して確認済みにする' });

beforeEach(() => {
    vi.resetAllMocks();
    mocks.projectId = 'project-a';
    mocks.resolve.mockResolvedValue(resolved());
    mocks.submit.mockResolvedValue(member());
});
afterEach(cleanup);

describe('保存済み入力に結び付く項目別根拠', () => {
    it('具体的な未解決項目・保存寸法・出典を表示し、2チェックだけでは確認できない', () => {
        render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        expect(screen.getByText('保存済みの出典: 基礎伏図.pdf / 2 頁')).toBeVisible();
        expect(screen.getByText('保存済みの寸法: X 0.8 / Y 1.6 / Z 0.45 m')).toBeVisible();
        expect(screen.getByText(/depth と平面Y寸法/)).toBeVisible();
        expect(screen.getByText(/同一区分の複数候補/)).toBeVisible();
        screen.getAllByRole('checkbox').forEach(box => fireEvent.click(box));
        expect(confirm()).toBeDisabled();
        fireEvent.click(confirm());
        expect(mocks.submit).not.toHaveBeenCalled();
    });

    it('入力を先に保存し、新しい保存文脈の項目別根拠だけを別要求に送る', async () => {
        const changed = member({ width: .9, input_status: { ...member().input_status!,
            input_fingerprint: 'context-2', evidence_review: { ...member().input_status!.evidence_review!, context_fingerprint: 'context-2' } } });
        mocks.submit.mockResolvedValue(changed);
        mocks.resolve.mockResolvedValue(resolved(changed));
        render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('幅（X寸法） (m)', '.9');
        expect(screen.getByText(/未保存の入力があります/)).toBeVisible();
        expect(screen.getByLabelText('項目 1 の根拠')).toBeDisabled();
        expect(confirm()).toBeDisabled();
        fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
        await screen.findByText('入力を保存しました。確認済みにはしていません。');
        expect(mocks.resolve).not.toHaveBeenCalled();
        expect(mocks.submit.mock.calls[0][2].confirm).toBe(false);
        expect(screen.getByLabelText('項目 1 の根拠')).toBeEnabled();
        change('項目 1 の根拠', note);
        register();
        await screen.findByText('この項目の根拠を登録しました。残りの項目と照合チェックを確認してください。');
        expect(mocks.resolve).toHaveBeenCalledWith('m1', [{ issue_id: 'dimension-depth', note,
            source_drawing_id: 'drawing-a', source_page: 2 }], 'context-2');
        expect(mocks.submit).toHaveBeenCalledOnce();
        expect(confirm()).toBeDisabled();
    });

    it('部分解決では確認不可。全項目登録後に一般チェックを確認し、寸法を同送せず確認する', async () => {
        const first = resolved();
        const all = resolved(first, ['candidate-conflict'], '候補2の1600は当該部材のY寸法線、候補1の750はC1柱なので除外。');
        mocks.resolve.mockResolvedValueOnce(first).mockResolvedValueOnce(all);
        mocks.submit.mockResolvedValue({ ...all, input_status: { ...all.input_status!, is_confirmed: true } });
        render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('項目 1 の根拠', note); register();
        await screen.findByText(/前回登録の根拠: X4/);
        expect(confirm()).toBeDisabled();
        change('項目 2 の根拠', all.input_status!.evidence_review!.issues[1].resolution!.note);
        fireEvent.click(screen.getByRole('button', { name: '項目 2 の根拠を登録' }));
        await waitFor(() => expect(confirm()).toBeEnabled());
        screen.getAllByRole('checkbox').forEach(box => fireEvent.click(box));
        fireEvent.click(confirm());
        await screen.findByText(/原図との照合を確認済みとして保存しました/);
        const [, changes, options] = mocks.submit.mock.calls[0];
        expect(changes.width).toBeUndefined();
        expect(changes.depth).toBeUndefined();
        expect(options).toMatchObject({ confirm: true, seen: { inputFingerprint: 'context-1' } });
    });

    it('入力や出典を変更すると説明の下書きを消し、元に戻しても自動で再登録しない', () => {
        render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('項目 1 の根拠', note);
        change('図面の頁', '3');
        expect(screen.getByLabelText('項目 1 の根拠')).toHaveValue('');
        expect(screen.getByLabelText('項目 1 の根拠')).toBeDisabled();
        change('図面の頁', '2');
        expect(screen.getByLabelText('項目 1 の根拠')).toBeEnabled();
        expect(mocks.resolve).not.toHaveBeenCalled();
    });

    it('空の説明や図面未指定では登録要求を送らない', () => {
        const { rerender } = render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        register();
        expect(screen.getByText(/原図の寸法線・部材・軸との対応と採用理由/)).toBeVisible();
        expect(mocks.resolve).not.toHaveBeenCalled();
        rerender(<MemberInputReviewForm member={member({ id: 'm2', source_drawing_id: null, source_page: null })} drawings={drawings} />);
        expect(screen.getByRole('button', { name: '項目 1 の根拠を登録' })).toBeDisabled();
        expect(screen.getByText(/出典の図面と有効な頁を選び/)).toBeVisible();
    });

    it('二重クリックと同時保存を1要求に抑える', async () => {
        const response = deferred<Member>();
        mocks.resolve.mockReturnValue(response.promise);
        render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('項目 1 の根拠', note);
        register(); register();
        fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
        expect(mocks.resolve).toHaveBeenCalledOnce();
        expect(mocks.submit).not.toHaveBeenCalled();
        expect(screen.getByLabelText('幅（X寸法） (m)')).toBeDisabled();
        await act(async () => response.resolve(resolved()));
        expect(screen.getByText(/この項目の根拠を登録しました/)).toBeVisible();
    });

    it.each(['null', 'throw', 'unchanged'] as const)('登録%sは成功扱いせず説明を残し、手動再試行できる', async outcome => {
        if (outcome === 'throw') mocks.resolve.mockRejectedValueOnce(new Error('offline'));
        else mocks.resolve.mockResolvedValueOnce(outcome === 'null' ? null : member());
        render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('項目 1 の根拠', note); register();
        await screen.findByText(/根拠の登録を確認できませんでした/);
        expect(screen.getByLabelText('項目 1 の根拠')).toHaveValue(note);
        expect(confirm()).toBeDisabled();
        expect(screen.queryByText(/この項目の根拠を登録しました/)).not.toBeInTheDocument();
        register();
        await screen.findByText(/この項目の根拠を登録しました/);
        expect(mocks.resolve).toHaveBeenCalledTimes(2);
    });

    it('保存失敗や例外で項目別根拠の段階へ進まず入力を保持する', async () => {
        mocks.submit.mockRejectedValueOnce(new Error('offline'));
        render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('幅（X寸法） (m)', '.9');
        fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
        await screen.findByText(/保存を確認できませんでした/);
        expect(screen.getByLabelText('幅（X寸法） (m)')).toHaveValue(.9);
        expect(screen.getByLabelText('項目 1 の根拠')).toBeDisabled();
        expect(mocks.resolve).not.toHaveBeenCalled();
    });

    it('保存中や登録中の部材切替で前の応答・成功表示が新しい部材へ流れ込まない', async () => {
        const response = deferred<Member>();
        mocks.resolve.mockReturnValue(response.promise);
        const { rerender } = render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('項目 1 の根拠', note); register();
        rerender(<MemberInputReviewForm member={member({ id: 'm2', width: 2 })} drawings={drawings} />);
        await act(async () => response.resolve(resolved()));
        expect(screen.getByLabelText('幅（X寸法） (m)')).toHaveValue(2);
        expect(screen.getByLabelText('項目 1 の根拠')).toHaveValue('');
        expect(screen.queryByText(/この項目の根拠を登録しました/)).not.toBeInTheDocument();
    });

    it('Closeして再度開いたフォームは前の未完了要求で確認済みにならない', async () => {
        const response = deferred<Member>();
        mocks.resolve.mockReturnValue(response.promise);
        const view = render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('項目 1 の根拠', note); register();
        view.unmount();
        render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        await act(async () => response.resolve(resolved()));
        expect(confirm()).toBeDisabled();
        expect(screen.queryByText(/この項目の根拠を登録しました/)).not.toBeInTheDocument();
    });

    it('同じ部材でも別案件へ移動して戻ると古い根拠応答を受け付けない', async () => {
        const response = deferred<Member>();
        mocks.resolve.mockReturnValue(response.promise);
        const { rerender } = render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('項目 1 の根拠', note); register();
        mocks.projectId = 'project-b';
        rerender(<MemberInputReviewForm member={member()} drawings={drawings} />);
        mocks.projectId = 'project-a';
        rerender(<MemberInputReviewForm member={member()} drawings={drawings} />);
        await act(async () => response.resolve(resolved()));
        expect(screen.queryByText(/この項目の根拠を登録しました/)).not.toBeInTheDocument();
        expect(confirm()).toBeDisabled();
    });

    it('登録中に別の保存文脈が届くと、古い成功応答を無視して再照合させる', async () => {
        const response = deferred<Member>();
        mocks.resolve.mockReturnValue(response.promise);
        const { rerender } = render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('項目 1 の根拠', note); register();
        const changed = member({ width: .9, input_status: { ...member().input_status!,
            input_fingerprint: 'context-2', evidence_review: { ...member().input_status!.evidence_review!, context_fingerprint: 'context-2' } } });
        rerender(<MemberInputReviewForm member={changed} drawings={drawings} />);
        await act(async () => response.resolve(resolved()));
        expect(screen.getByLabelText('幅（X寸法） (m)')).toHaveValue(.9);
        expect(screen.getByLabelText('項目 1 の根拠')).toHaveValue('');
        expect(confirm()).toBeDisabled();
        expect(screen.queryByText(/この項目の根拠を登録しました/)).not.toBeInTheDocument();
    });


    it('入力保存の連打を抑え、保存中に部材を切り替えた後へ応答を混ぜない', async () => {
        const response = deferred<Member>();
        mocks.submit.mockReturnValue(response.promise);
        const { rerender } = render(<MemberInputReviewForm member={member()} drawings={drawings} />);
        change('幅（X寸法） (m)', '.9');
        fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
        fireEvent.click(screen.getByRole('button', { name: '入力を保存' }));
        expect(mocks.submit).toHaveBeenCalledOnce();
        rerender(<MemberInputReviewForm member={member({ id: 'm2', width: 2 })} drawings={drawings} />);
        await act(async () => response.resolve(member({ width: .9 })));
        expect(screen.getByLabelText('幅（X寸法） (m)')).toHaveValue(2);
        expect(screen.queryByText('入力を保存しました。確認済みにはしていません。')).not.toBeInTheDocument();
    });


    it.each(['level.reference', 'variable_height', 'dimensions.basis'])('専用入力で解決する%sだけなら従来の保存＋確認を維持する', async code => {
        const base = member();
        const typed = member({ source_drawing_id: null, source_page: null, input_status: {
            ...base.input_status!, evidence_review: { ...base.input_status!.evidence_review!,
                issues: [{ id: 'typed', code, message: '専用入力で確認する項目', resolved: false, state: 'pending', resolution_kind: 'typed_input' }],
                pending_count: 1,
            },
        } });
        mocks.submit.mockResolvedValue({ ...typed, input_status: { ...typed.input_status!, is_confirmed: true } });
        render(<MemberInputReviewForm member={typed} />);
        expect(screen.queryByLabelText('保存済み入力の項目別根拠')).not.toBeInTheDocument();
        change('階基準からの標高 (m)', '-.35');
        change('形状の補足', '原図の一定高さ区間を別部材とし、採用形状を専用入力に反映済み。');
        screen.getAllByRole('checkbox').forEach(box => fireEvent.click(box));
        expect(confirm()).toBeEnabled();
        fireEvent.click(confirm());
        await waitFor(() => expect(mocks.submit).toHaveBeenCalledOnce());
        expect(mocks.submit.mock.calls[0][2].confirm).toBe(true);
        expect(mocks.resolve).not.toHaveBeenCalled();
    });

    it('専用入力と原図根拠が混在しても、専用入力の項目に登録欄を出さない', () => {
        const base = member();
        const mixed = member({ input_status: { ...base.input_status!, evidence_review: {
            ...base.input_status!.evidence_review!, pending_count: 2,
            issues: [issues[0], { id: 'level', code: 'level.reference', message: '標高基準を専用欄で入力',
                resolved: false, state: 'pending', resolution_kind: 'typed_input' }],
        } } });
        render(<MemberInputReviewForm member={mixed} drawings={drawings} />);
        expect(screen.getByLabelText('項目 1 の根拠')).toBeVisible();
        expect(screen.queryByLabelText('項目 2 の根拠')).not.toBeInTheDocument();
        expect(confirm()).toBeDisabled();
        expect(screen.getByText(/標高・採用基準・形状の専用欄/)).toBeVisible();
    });


    it('以前の登録根拠が失効した場合は理由と前回根拠を残し、再確認を求める', () => {
        const old = resolved();
        old.input_status!.evidence_review!.issues[0] = {
            ...old.input_status!.evidence_review!.issues[0], resolved: false, state: 'stale',
        };
        old.input_status!.evidence_review!.pending_count = 2;
        render(<MemberInputReviewForm member={old} drawings={drawings} />);
        expect(screen.getByText(/入力変更により以前の根拠は失効/)).toBeVisible();
        expect(screen.getByText(/前回登録の根拠: X4/)).toBeVisible();
        expect(screen.getByLabelText('項目 1 の根拠')).toHaveValue('');
        expect(confirm()).toBeDisabled();
    });
});
