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

it('通り芯に使う線だけ名前を要求し、保存拒否後は入力を残す', async () => {
    const use = '使う（名前を入力する）';
    const skip = '使わない';
    const onSave = vi.fn().mockResolvedValueOnce('図面にある通り芯の名前を入力してください').mockResolvedValue(null);
    render(<QuestionDetails question={{ ...question, 段: 'S2', 問いの文: 'この線を通り芯に使いますか', 入力の型: 'I3',
        候補: [use, skip], 答える欄: { 種類: '通り芯', 使う: use, 使わない: skip } }} busy={false} onSave={onSave} />);

    const save = screen.getByRole('button', { name: '回答を保存' });
    expect(save).toBeDisabled();
    await userEvent.click(screen.getByRole('button', { name: use }));
    const input = screen.getByRole('textbox', { name: '通り芯の名前' });
    expect(save).toBeDisabled();
    await userEvent.type(input, '見本');
    await userEvent.click(save);
    expect(await screen.findByRole('alert')).toHaveTextContent('通り芯の名前を入力');
    expect(input).toHaveValue('見本');
    await userEvent.clear(input);
    await userEvent.type(input, ' X1 ');
    await userEvent.click(save);
    expect(onSave).toHaveBeenLastCalledWith({ fields: { 選んだ: use, 文字: 'X1' } });
    await userEvent.click(screen.getByRole('button', { name: skip }));
    expect(input).not.toBeInTheDocument();
    await userEvent.click(save);
    expect(onSave).toHaveBeenLastCalledWith({ fields: { 選んだ: skip } });
});

it('第5段は読取に渡せる候補だけ表示し、選んだ種類を保存する', async () => {
    const onSave = vi.fn().mockResolvedValue(null);
    const choices = ['独立基礎', '杭'];
    render(<QuestionDetails question={{ ...question, 段: 'S5', 問いの文: 'この四角は何ですか', 入力の型: 'I3',
        候補: [...choices, '手拾いにする', 'どれでもない'],
        答える欄: { 種類: '候補から選ぶ', 候補: choices, 案内: '数量を出すには、断面寸法や高さの確認が続く場合があります。' },
    }} busy={false} onSave={onSave} />);

    const save = screen.getByRole('button', { name: '回答を保存' });
    expect(save).toBeDisabled();
    expect(screen.queryByRole('button', { name: '手拾いにする' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'どれでもない' })).toBeNull();
    expect(screen.getByText(/断面寸法や高さの確認/)).toBeVisible();
    await userEvent.click(screen.getByRole('button', { name: '独立基礎' }));
    await userEvent.click(save);
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ fields: { 選んだ: '独立基礎' } });
});

it('第6段で数量につながる材料がないときは原図での確認を示す', () => {
    render(<QuestionDetails question={{ ...question, 段: 'S6', 問いの文: 'この外形の種類を確かめてください', 入力の型: 'I3',
        候補: ['庇', 'パラペット'], 答える欄: { 種類: '未接続', 理由: '原図と詳細図で断面寸法と長さを照合してください。' },
    }} busy={false} onSave={vi.fn()} />);

    expect(screen.getByText(/断面寸法と長さを照合/)).toBeVisible();
    expect(screen.queryByRole('button', { name: '庇' })).toBeNull();
    expect(screen.queryByRole('button', { name: '回答を保存' })).toBeNull();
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

it('数値の問いは単位を示し、入力した数を一欄で送る', async () => {
    const onSave = vi.fn().mockResolvedValue(null);
    render(<QuestionDetails question={{ ...question, 入力の型: 'I1',
        答える欄: { 種類: '高さ', 単位: 'mm', 対象: 'GL', 決まり: '下がる時は − を付けた整数' } }}
        busy={false} onSave={onSave} />);
    expect(screen.getByText(/mm/)).toBeVisible();
    expect(screen.getByText('下がる時は − を付けた整数')).toBeVisible();
    const save = screen.getByRole('button', { name: '回答を保存' });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByRole('textbox', { name: /GLの高さ/ }), ' -100 ');
    await userEvent.click(save);
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ answer: '-100' });
});

it('縮尺は分母の欄で送る', async () => {
    const onSave = vi.fn().mockResolvedValue('縮尺の分母を正の整数で入力してください');
    render(<QuestionDetails question={{ ...question, 入力の型: 'I1',
        答える欄: { 種類: '縮尺', 単位: '分母', 決まり: '分母を正の整数で' } }} busy={false} onSave={onSave} />);
    const input = screen.getByRole('textbox', { name: /縮尺の分母 1\// });
    await userEvent.type(input, '0');
    await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ answer: '0' });
    expect(await screen.findByRole('alert')).toHaveTextContent('正の整数');
    expect(input).toHaveValue('0');
});

it('手拾いは要る欄がそろうまで保存せず、数量・単位・図番・計算式と足りない場所を欄で送る', async () => {
    const onSave = vi.fn().mockResolvedValue(null);
    render(<QuestionDetails question={{ ...question, 段: 'S11', 入力の型: 'I7',
        答える欄: { 種類: '手拾い', 単位: ['㎡', 'm³'], 図番: 'S-3', 要る欄: ['数量', '単位', '図番', '計算式', '切り出し'],
            決まり: '計算式の値が数量と合うこと' } }} busy={false} onSave={onSave} />);
    expect(screen.getByRole('textbox', { name: '図番' })).toHaveValue('S-3');
    expect(screen.queryByRole('textbox', { name: /通り/ })).toBeNull();
    expect(screen.getByRole('option', { name: 'm³（コンクリート）' })).toBeInTheDocument();
    const save = screen.getByRole('button', { name: '回答を保存' });
    await userEvent.type(screen.getByRole('textbox', { name: /数量/ }), '1.234');
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '単位' }), 'm³');
    await userEvent.type(screen.getByRole('textbox', { name: /計算式/ }), '1.234×1');
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByRole('textbox', { name: /切り出し/ }), 'S-3 右下');
    await userEvent.click(save);
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ fields: {
        数量: '1.234', 単位: 'm³', 図番: 'S-3', 計算式: '1.234×1', 切り出し: 'S-3 右下' } });
});

it('線の対の行き先は照合済みの部材を選ぶか、対象外の理由を文字で送る', async () => {
    const onSave = vi.fn().mockResolvedValue(null);
    render(<QuestionDetails question={{ ...question, 段: 'S8', 入力の型: 'I3', 候補: ['部材', '部材でない（理由を入力）', 'どれでもない'],
        答える欄: { 種類: '線の行き先', 部材: '部材', 対象外: '部材でない（理由を入力）',
            部材の候補: [{ 番号: 'S6-G1', 符号: 'G1', 区分: '大梁', 階: '1FL' }] } }} busy={false} onSave={onSave} />);
    expect(screen.queryByRole('button', { name: 'どれでもない' })).toBeNull();
    const save = screen.getByRole('button', { name: '回答を保存' });
    await userEvent.click(screen.getByRole('button', { name: '部材' }));
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByRole('combobox', { name: /行き先の部材/ }), 'S6-G1');
    expect(screen.getByRole('option', { name: 'S6-G1 ・ G1 ・ 大梁 ・ 1FL' })).toBeInTheDocument();
    await userEvent.click(save);
    expect(onSave).toHaveBeenLastCalledWith({ fields: { 選んだ: '部材', 部材の番号: 'S6-G1' } });
    await userEvent.click(screen.getByRole('button', { name: '部材でない（理由を入力）' }));
    await userEvent.type(screen.getByRole('textbox', { name: /対象外にする理由/ }), '仮設の線');
    await userEvent.click(save);
    expect(onSave).toHaveBeenLastCalledWith({ fields: { 選んだ: '部材でない（理由を入力）', 文字: '仮設の線' } });
});

it('部材の候補が無い線の対は、部材を選ばせずに理由を示す', async () => {
    render(<QuestionDetails question={{ ...question, 段: 'S8', 入力の型: 'I3',
        答える欄: { 種類: '線の行き先', 部材: '部材', 対象外: '部材でない（理由を入力）', 部材の候補: null } }}
        busy={false} onSave={vi.fn()} />);
    await userEvent.click(screen.getByRole('button', { name: '部材' }));
    expect(screen.getByRole('status')).toHaveTextContent('部材の候補がありません');
    expect(screen.getByRole('button', { name: '回答を保存' })).toBeDisabled();
});

it('欄を出せない問いは API が返した理由を示し、保存の欄を出さない', () => {
    render(<QuestionDetails question={{ ...question, 入力の型: 'I1',
        答える欄: { 種類: '未接続', 理由: '階ごとに高さを入力する欄が必要です' } }} busy={false} onSave={vi.fn()} />);
    expect(screen.getByText(/階ごとに高さを入力する欄が必要です/)).toBeVisible();
    expect(screen.queryByRole('button', { name: /保存/ })).toBeNull();
});

it('候補の無い審査は「直す／このままでよい」と理由で答える', async () => {
    const onSave = vi.fn().mockResolvedValue(null);
    render(<QuestionDetails question={{ ...question, 入力の型: 'I6', 候補: [],
        答える欄: { 種類: '審査', 候補: ['このままでよい'] } }} busy={false} onSave={onSave} />);
    expect(screen.queryByRole('button', { name: '直す' })).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: 'このままでよい' }));
    const save = screen.getByRole('button', { name: '回答を保存' });
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByRole('textbox', { name: /理由/ }), 'リストは別冊');
    await userEvent.click(save);
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ fields: { 選んだ: 'このままでよい', 理由: 'リストは別冊' } });
});

it('複数階の高さは階ごとの欄がそろうまで保存せず、決まっている階も示す', async () => {
    const onSave = vi.fn().mockResolvedValue('上の階の床の高さは下の階より大きくしてください');
    render(<QuestionDetails question={{ ...question, 段: 'S2', 入力の型: 'I1',
        答える欄: { 種類: '階ごとの高さ', 単位: 'mm', 階: ['1FL', '2FL'], ほかの階: { '3FL': 8000 }, 決まり: '上の階ほど高く' } }}
        busy={false} onSave={onSave} />);
    expect(screen.getByText('決まっている階: 3FL 8000 mm')).toBeVisible();
    const save = screen.getByRole('button', { name: '回答を保存' });
    await userEvent.type(screen.getByRole('textbox', { name: /1FL の高さ/ }), '0');
    expect(save).toBeDisabled();
    await userEvent.type(screen.getByRole('textbox', { name: /2FL の高さ/ }), '9000');
    await userEvent.click(save);
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ fields: { 階ごと: { '1FL': '0', '2FL': '9000' } } });
    expect(await screen.findByRole('alert')).toHaveTextContent('下の階より大きく');
    expect(screen.getByRole('textbox', { name: /2FL の高さ/ })).toHaveValue('9000');
});

it('小口の辺は辺と接する物を選び、部材に接する時は候補の部材を選ぶ', async () => {
    const onSave = vi.fn().mockResolvedValue(null);
    render(<QuestionDetails question={{ ...question, 段: 'S9', 入力の型: 'I3', 候補: ['小口', '部材に接する', '地盤に接する', 'どれでもない'],
        答える欄: { 種類: '小口の辺', 候補: ['小口', '部材に接する', '地盤に接する'], 辺: [
            { 番号: '1', 辺: [[0, 0], [1000, 0]], 接する物: '不明', 接する部材の候補: ['S6-m2'] },
            { 番号: '2', 辺: [[0, 0], [0, 500]], 接する物: '小口', 接する部材の候補: [] }] } }}
        busy={false} onSave={onSave} />);
    expect(screen.queryByRole('button', { name: 'どれでもない' })).toBeNull();
    const save = screen.getByRole('button', { name: '回答を保存' });
    await userEvent.click(screen.getByRole('button', { name: '部材に接する' }));
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '確かめる辺' }), '1');
    expect(save).toBeDisabled();
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '接する部材' }), 'S6-m2');
    await userEvent.click(save);
    expect(onSave).toHaveBeenLastCalledWith({ fields: { 選んだ: '部材に接する', 辺: '1', 接する部材: 'S6-m2' } });
    await userEvent.selectOptions(screen.getByRole('combobox', { name: '確かめる辺' }), '2');
    expect(screen.getByRole('status')).toHaveTextContent('接する部材の候補がありません');
    await userEvent.click(screen.getByRole('button', { name: '小口' }));
    await userEvent.click(save);
    expect(onSave).toHaveBeenLastCalledWith({ fields: { 選んだ: '小口', 辺: '2' } });
});

it('読み直した値は記録された候補を項目つきで見せ、候補の番号で送る（自由記入の欄は出さない）', async () => {
    const onSave = vi.fn().mockResolvedValue(null);
    render(<QuestionDetails question={{ ...question, 段: 'S9', 入力の型: 'I3', 候補: [{ 幅: 400, せい: 650 }, 'どれでもない'],
        答える欄: { 種類: '読み直しの値', 候補: [{ 番号: '1', 値: { 幅: 400, せい: 650 } }] } }}
        busy={false} onSave={onSave} />);
    expect(screen.getByText('幅: 400')).toBeVisible();
    expect(screen.queryByRole('textbox')).toBeNull();
    await userEvent.click(screen.getByRole('button', { name: '候補 1' }));
    await userEvent.click(screen.getByRole('button', { name: '回答を保存' }));
    expect(onSave).toHaveBeenCalledExactlyOnceWith({ fields: { 候補の番号: '1' } });
});
