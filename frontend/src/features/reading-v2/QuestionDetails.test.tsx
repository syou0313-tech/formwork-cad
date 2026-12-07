import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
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

it('審査の問いは選択と理由がそろうまで保存しない', async () => {
    const onSave = vi.fn().mockResolvedValue(null);
    render(<QuestionDetails question={{ ...question, 入力の型: 'I6', 候補: ['直す', 'このままでよい'] }}
        busy={false} onSave={onSave} />);
    const save = screen.getByRole('button', { name: '回答を保存' });
    await userEvent.type(screen.getByRole('textbox', { name: /理由/ }), '記録と図が合う');
    expect(save).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: 'このままでよい' }));
    await userEvent.click(save);
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ fields: { 選んだ: 'このままでよい', 理由: '記録と図が合う' } });
});

it('自由記入は図面の原文を欄で送り、受けない理由を出して入力を残す', async () => {
    const onSave = vi.fn().mockResolvedValue('断面の寸法を、図面にある幅×せいまたは厚さの文字で入力してください');
    render(<QuestionDetails question={{ ...question, 入力の型: 'I3', 候補: ['G1', 'どれでもない（入力する）'] }}
        busy={false} onSave={onSave} />);
    expect(screen.queryByRole('textbox')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'どれでもない（入力する）' }));
    await userEvent.type(screen.getByRole('textbox', { name: /図面の原文/ }), '矩形');
    await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ fields: { 選んだ: 'どれでもない（入力する）', 文字: '矩形' } });
    expect(await screen.findByRole('alert')).toHaveTextContent('幅×せい');
    expect(screen.getByRole('textbox', { name: /図面の原文/ })).toHaveValue('矩形');
    await userEvent.click(screen.getByRole('button', { name: 'G1' }));
    await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
    expect(onSave).toHaveBeenLastCalledWith({ answer: 'G1' });
});

it('審査の候補が「直す／このままでよい」以外なら回答欄を出さない', () => {
    render(<QuestionDetails question={{ ...question, 入力の型: 'I6', 候補: ['直す', '保留'] }} busy={false} onSave={vi.fn()} />);
    expect(screen.getByText(/この入力の型は未接続です（I6）/)).toBeVisible();
    expect(screen.queryByRole('button', { name: /保存/ })).toBeNull();
});

it('管理者宛ての問いには答えの欄を出さず、管理者の確認待ちと示す', () => {
    render(<QuestionDetails question={{ ...question, 入力の型: 'I6', 候補: ['直す', 'このままでよい'], 宛て: '管理' }}
        busy={false} onSave={vi.fn()} />);
    expect(screen.getByRole('status')).toHaveTextContent('管理者の確認待ち');
    expect(screen.queryByRole('button', { name: /保存/ })).toBeNull();
    expect(screen.queryByRole('textbox')).toBeNull();
    expect(screen.queryByRole('button', { name: '直す' })).toBeNull();
});
