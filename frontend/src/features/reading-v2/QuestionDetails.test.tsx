import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { QuestionDetails } from './QuestionDetails';
import type { Question } from './readingV2ViewApi';

const question: Question = {
    番号: '試験の問い', 段: 'S1', 問いの文: '図の範囲を教えてください', 理由: '区分の確認',
    入力の型: 'I2', 候補: [], 答えると決まる行: [], 状態: '開いている', 答え: null, 見せる図: null,
};

afterEach(cleanup);

it('閉じた問いには回答の項目と指した場所の数を読みやすい行で示す', () => {
    const recorded = {
        文字: '見本の図', 指した: [[10, 20, 30, 40], [4, 5]], 選んだ: '分かれている', 入力の型: 'I2',
        補足: { 備考: '確認済み', 印の数: 0 }, 後で決める: null,
    };
    render(<QuestionDetails question={{ ...question, 状態: '閉じた', 答え: recorded }} busy={false} onSave={vi.fn()} />);

    for (const line of ['選んだ: 分かれている', '入力した文字: 見本の図', '図で指した範囲: 2 か所',
        '入力の型: I2', '補足 / 備考: 確認済み', '補足 / 印の数: 0', '後で決める: 未記録']) {
        expect(screen.getByText(line)).toBeVisible();
    }
    expect(document.body).not.toHaveTextContent(/[{}\[\]]/);
    expect(screen.queryByRole('button', { name: /保存/ })).toBeNull();
});

it.each(['I2', 'I3'])('未接続の候補を項目名・値とともに残す（%s）', form => {
    render(<QuestionDetails question={{ ...question, 入力の型: form,
        候補: [{ 番号: 'A', 枝: [{ 印: '丸' }] }, '自由記入'] }} busy={false} onSave={vi.fn()} />);

    expect(screen.getByText(/未接続/)).toBeVisible();
    expect(screen.getAllByRole('term').map(term => term.textContent)).toEqual(['候補 1', '候補 2']);
    expect(screen.getByText('番号: A')).toBeVisible();
    expect(screen.getByText('枝 / 1 / 印: 丸')).toBeVisible();
    expect(screen.getByText('自由記入')).toBeVisible();
    expect(document.body).not.toHaveTextContent(/[{}\[\]]/);
    expect(screen.queryByRole('button', { name: /保存/ })).toBeNull();
});
