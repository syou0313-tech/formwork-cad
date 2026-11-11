/**
 * 型枠の区分と範囲の画面（2026-11-11）
 *
 * 固定する仕様:
 *   - 区分の一覧（最初からある 2 つ＋足した区分）と、まとめて指定する決まりを並べて出す
 *   - 断面リストの備考からの候補は、理由（備考の文）つきで出し、「採用する」で一覧と決まりに入る
 *   - 何を変えても「保存」まで何も送らない。保存は、足した区分だけ（最初からある 2 つは送らない）と決まりの全部
 *   - サーバーが断った理由（422 の日本語の文）をそのまま見せ、編集の内容は残す
 *   - 承認済み（409）は編集を止める
 * API だけをモックする（保存した一覧を部材の編集の画面へ渡すところまでを通しで確かめる）。
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { FaceClassDefinition, FaceClassRule, FaceClassesResponse } from '@/services/api';

const mocks = vi.hoisted(() => ({
    get: vi.fn(),
    put: vi.fn(),
    toastSuccess: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: { success: mocks.toastSuccess, error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}));
vi.mock('@/services/api', () => ({
    faceClassesApi: { get: mocks.get, put: mocks.put },
}));

import { FaceClassesDialog, SAVED_MESSAGE } from './FaceClassesDialog';
import { useFaceClassesStore } from './useFaceClasses';

const builtin = (code: string, name: string) => ({
    code, name, total: 'conventional' as const, builtin: true, members: { side: 0, bottom: 0 }, rules: 0,
});
const DECORATIVE: FaceClassDefinition = { code: 'DECORATIVE', name: '化粧打放型枠', total: 'conventional' };
const FLAT_DECK: FaceClassDefinition = { code: 'FLAT_DECK', name: 'フラットデッキ', total: 'separate' };
const FERRO_DECK: FaceClassDefinition = { code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate' };
const INSULATION: FaceClassDefinition = { code: 'INSULATION_FORM', name: '断熱兼用型枠', total: 'separate' };
const PRESETS = [DECORATIVE, FLAT_DECK, FERRO_DECK, INSULATION];
const PRESET_BY_CODE = Object.fromEntries([
    { code: 'NORMAL', name: '普通型枠', total: 'conventional' as const },
    { code: 'EXPOSED', name: '打放型枠', total: 'conventional' as const },
    ...PRESETS,
].map(item => [item.code, item]));

const REMARK = 'スラブ厚150 ニューフェローデッキ同等品(S15)に読替可 ［スラブリスト］';
const SUGGESTION = { class: 'FERRO_DECK', face: 'bottom' as const, member_type: 'SLB', names: ['S15'], remarks: [REMARK] };
const DECK_RULE: FaceClassRule = {
    id: 'r1', face: 'bottom', class: 'FERRO_DECK', floors: ['f2'], types: ['SLB'], names: ['S15', 'S15A'],
    grid: { x: ['X1', 'X5'] },
};

function response(overrides: Partial<FaceClassesResponse> = {}): FaceClassesResponse {
    return {
        classes: [builtin('NORMAL', '普通型枠'), builtin('EXPOSED', '打放型枠')],
        presets: PRESETS,
        rules: [],
        floors: [{ id: 'f1', name: '1F', elevation: 0 }, { id: 'f2', name: '2F', elevation: 3.5 }],
        grid_labels: { X: ['X1', 'X2', 'X5'], Y: ['Y1', 'Y3'] },
        member_types: ['GIR', 'SLB'],
        suggestions: [],
        preset_by_code: PRESET_BY_CODE,
        ...overrides,
    };
}

/** フェローデッキを足して、決まりを 1 つ持つ案件（部材 2 件が底面に指定している） */
function deckProject(overrides: Partial<FaceClassesResponse> = {}): FaceClassesResponse {
    return response({
        classes: [
            builtin('NORMAL', '普通型枠'), builtin('EXPOSED', '打放型枠'),
            { ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 2 }, rules: 1 },
        ],
        presets: [DECORATIVE, FLAT_DECK, INSULATION],
        rules: [DECK_RULE],
        ...overrides,
    });
}

const onClose = vi.fn();
const onSaved = vi.fn();

async function open(props: { approved?: boolean } = {}) {
    render(<FaceClassesDialog projectId="p1" onClose={onClose} onSaved={onSaved} {...props} />);
    await waitFor(() => expect(screen.getByRole('status')).not.toHaveTextContent('読み込んでいます'));
}

const classList = () => screen.getByRole('region', { name: '区分の一覧' });
const ruleList = () => screen.getByRole('region', { name: 'まとめて指定する決まり' });
const saveButton = () => screen.getByRole('button', { name: '保存' });
const sentBody = (call = 0) => mocks.put.mock.calls[call][1];
/** 保存を押し、保存できたという知らせが出るまで待つ */
async function saveAndWait() {
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent(SAVED_MESSAGE));
}

beforeEach(() => {
    vi.clearAllMocks();
    useFaceClassesStore.setState({ projectId: null, status: 'idle', classes: [] });
    mocks.get.mockResolvedValue(response());
    mocks.put.mockImplementation(async () => response());
});

describe('型枠の区分と範囲の画面', () => {
    it('説明と、区分の一覧・決まりを並べて出す', async () => {
        mocks.get.mockResolvedValue(deckProject());
        await open();

        const dialog = screen.getByRole('dialog', { name: '型枠の区分と範囲' });
        expect(mocks.get).toHaveBeenCalledWith('p1');
        expect(dialog).toHaveTextContent('区分は面積を変えません。内訳のどの行へ入れるかを決めます。');
        expect(dialog).toHaveTextContent('効く順: 部材ごとの指定（仕上げの「打放」を含む）＞ 決まり（上から順に、最初に当てはまったもの）＞ 既定');

        // 左: 区分の一覧。最初からある 2 つは変えられず、足した区分は名前と合計の扱いを変えられる
        const classes = within(classList());
        expect(classes.getAllByRole('listitem').map(item => item.getAttribute('aria-label')))
            .toEqual(['普通型枠', '打放型枠', 'フェローデッキ']);
        expect(classes.getAllByText('最初からある区分（変えられません）')).toHaveLength(2);
        expect(classes.getByRole('textbox', { name: 'フェローデッキ の名前' })).toHaveValue('フェローデッキ');
        const total = classes.getByRole('combobox', { name: 'フェローデッキ の合計の扱い' }) as HTMLSelectElement;
        expect(total).toHaveValue('separate');
        expect(Array.from(total.options).map(option => option.textContent)).toEqual(['在来型枠の合計に入れる', '別の行にする']);
        expect(classes.getByText('部材の指定: 側面 0 件・底面 2 件／決まり: 1 件')).toBeInTheDocument();
        expect(classes.queryByRole('textbox', { name: '普通型枠 の名前' })).toBeNull();
        // 件数と、消せない理由の注記は、一覧を送らなくても見える所（一覧の外）に出す
        expect(classes.getByText('3 件')).toBeInTheDocument();
        expect(classes.getByText(/使われている区分は、その指定（部材の指定・決まり）を外すまで消せません/)).toBeInTheDocument();
        expect(classes.getByText(/「別の行にする」区分（デッキなど）は、内訳で在来型枠の合計と分けて出ます/)).toBeInTheDocument();
        // まだ足していない、よく使う区分
        const presets = within(screen.getByRole('group', { name: 'よく使う区分から足す' }));
        expect(presets.getAllByRole('button').map(button => button.textContent))
            .toEqual(['化粧打放型枠 を足す', 'フラットデッキ を足す', '断熱兼用型枠 を足す']);

        // 右: 決まり。1 行の説明と、条件の入力
        const rules = within(ruleList());
        expect(rules.getByText('2F・通り芯 X1〜X5・スラブ・S15, S15A の底面 → フェローデッキ')).toBeInTheDocument();
        expect(rules.getByRole('combobox', { name: '決まり 1 の面' })).toHaveValue('bottom');
        expect(rules.getByRole('combobox', { name: '決まり 1 の区分' })).toHaveValue('FERRO_DECK');
        expect(rules.getByRole('combobox', { name: '決まり 1 の通り芯 X（ここから）' })).toHaveValue('X1');
        expect(rules.getByRole('combobox', { name: '決まり 1 の通り芯 X（ここまで）' })).toHaveValue('X5');
        expect(rules.getByRole('combobox', { name: '決まり 1 の通り芯 Y（ここから）' })).toHaveValue('');
        expect(rules.getByRole('checkbox', { name: '決まり 1 の階 2F' })).toBeChecked();
        expect(rules.getByRole('checkbox', { name: '決まり 1 の階 1F' })).not.toBeChecked();
        expect(rules.getByRole('checkbox', { name: '決まり 1 の部材の種類 スラブ' })).toBeChecked();
        expect(rules.getByRole('checkbox', { name: '決まり 1 の部材の種類 大梁' })).not.toBeChecked();
        expect(rules.getByRole('textbox', { name: '決まり 1 の符号' })).toHaveValue('S15, S15A');
        expect(rules.getByText('1 件')).toBeInTheDocument();
        expect(rules.getByText(/上から順に見て、最初に当てはまった決まりを使います/)).toBeInTheDocument();
        expect(rules.getByText(/通り芯の範囲は、部材の中心が 2 本の通り芯の間（両端を含む）にある部材に当てはまります/)).toBeInTheDocument();

        // 変えていない間は保存できない。候補が無ければ候補の帯も出さない
        expect(screen.getByRole('status')).toHaveTextContent('区分 3 件・決まり 1 件。変更はありません');
        expect(saveButton()).toBeDisabled();
        expect(screen.queryByRole('region', { name: '断面リストの備考からの候補' })).toBeNull();
        // 読んだ一覧は、部材の編集の画面（側面の区分・底面の区分）と共有する
        expect(useFaceClassesStore.getState()).toMatchObject({ projectId: 'p1', status: 'ready' });
        expect(useFaceClassesStore.getState().classes.map(item => item.code)).toEqual(['NORMAL', 'EXPOSED', 'FERRO_DECK']);
    });

    it('候補を理由つきで出し、採用すると区分と決まりが入る。保存は足した区分だけと決まりを送る', async () => {
        mocks.get.mockResolvedValue(response({ suggestions: [SUGGESTION] }));
        await open();

        const band = within(screen.getByRole('region', { name: '断面リストの備考からの候補' }));
        expect(band.getByText('1 件')).toBeInTheDocument();
        expect(band.getByText('スラブ・S15 の底面 → フェローデッキ')).toBeInTheDocument();
        expect(band.getByText(`備考: ${REMARK}`)).toBeInTheDocument();

        fireEvent.click(band.getByRole('button', { name: 'スラブ・S15 の底面 → フェローデッキ を採用する' }));

        // 画面には入るが、まだ何も送っていない
        expect(within(classList()).getByRole('textbox', { name: 'フェローデッキ の名前' })).toHaveValue('フェローデッキ');
        expect(within(ruleList()).getByText('スラブ・S15 の底面 → フェローデッキ')).toBeInTheDocument();
        expect(screen.queryByRole('region', { name: '断面リストの備考からの候補' })).toBeNull();
        expect(screen.getByRole('status')).toHaveTextContent('まだ保存していない変更があります。保存するまで、内訳の行は変わりません');
        expect(mocks.put).not.toHaveBeenCalled();

        const saved = response({
            classes: [...response().classes, { ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 0 }, rules: 1 }],
            presets: [DECORATIVE, FLAT_DECK, INSULATION],
            rules: [{ id: 'r1', face: 'bottom', class: 'FERRO_DECK', types: ['SLB'], names: ['S15'] }],
        });
        mocks.put.mockResolvedValue(saved);
        await saveAndWait();

        expect(mocks.put).toHaveBeenCalledTimes(1);
        expect(mocks.put.mock.calls[0][0]).toBe('p1');
        // 最初からある 2 つ（普通型枠・打放型枠）は送らない
        expect(sentBody()).toStrictEqual({
            classes: [{ code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate' }],
            rules: [{ id: 'r1', face: 'bottom', class: 'FERRO_DECK', types: ['SLB'], names: ['S15'] }],
        });
        // 保存できたら、内訳の行を読み直させ、部材の編集の画面の一覧も新しくする
        expect(onSaved).toHaveBeenCalledTimes(1);
        expect(mocks.toastSuccess).toHaveBeenCalledWith(SAVED_MESSAGE);
        expect(useFaceClassesStore.getState().classes.map(item => item.code)).toEqual(['NORMAL', 'EXPOSED', 'FERRO_DECK']);
        expect(saveButton()).toBeDisabled();
        expect(onClose).not.toHaveBeenCalled();
    });

    it('候補が多い時は、はじめは 3 件まで出し、押すと残りも出す', async () => {
        const many = ['S15', 'S16', 'S17', 'S18', 'S19'].map((name, index) => ({
            ...SUGGESTION, member_type: ['SLB', 'GIR', 'BEM', 'WAL', 'COL'][index], names: [name],
        }));
        mocks.get.mockResolvedValue(response({ suggestions: many }));
        await open();
        const band = within(screen.getByRole('region', { name: '断面リストの備考からの候補' }));
        expect(band.getByText('5 件')).toBeInTheDocument();
        expect(band.getAllByRole('button', { name: /を採用する$/ })).toHaveLength(3);

        fireEvent.click(band.getByRole('button', { name: 'ほかの候補 2 件も出す' }));
        expect(band.getAllByRole('button', { name: /を採用する$/ })).toHaveLength(5);
        expect(band.getByText('柱・S19 の底面 → フェローデッキ')).toBeInTheDocument();
        fireEvent.click(band.getByRole('button', { name: '候補をたたむ' }));
        expect(band.getAllByRole('button', { name: /を採用する$/ })).toHaveLength(3);

        // 採用して 3 件以下になれば、残りを出すボタンは要らない
        fireEvent.click(band.getByRole('button', { name: 'スラブ・S15 の底面 → フェローデッキ を採用する' }));
        fireEvent.click(band.getByRole('button', { name: '大梁・S16 の底面 → フェローデッキ を採用する' }));
        expect(band.getByText('3 件')).toBeInTheDocument();
        expect(band.queryByRole('button', { name: /も出す$/ })).toBeNull();
        expect(band.getAllByRole('button', { name: /を採用する$/ })).toHaveLength(3);
    });

    it('サーバーが断った理由（422）をそのまま見せ、編集の内容を残して保存し直せる', async () => {
        mocks.get.mockResolvedValue(deckProject());
        await open();

        mocks.get.mockClear();
        fireEvent.change(within(classList()).getByRole('textbox', { name: 'フェローデッキ の名前' }), { target: { value: '打放型枠' } });
        const reason = '区分の名前「打放型枠」が重なっています';
        mocks.put.mockRejectedValueOnce({ response: { status: 422, data: { detail: reason } } });
        fireEvent.click(saveButton());

        expect(await screen.findByRole('alert')).toHaveTextContent(reason);
        // 打った名前は残り、直してもう一度保存できる
        expect(within(classList()).getByRole('textbox', { name: '打放型枠 の名前' })).toHaveValue('打放型枠');
        expect(saveButton()).toBeEnabled();
        expect(onSaved).not.toHaveBeenCalled();
        expect(mocks.toastSuccess).not.toHaveBeenCalled();
        expect(mocks.get).not.toHaveBeenCalled();

        fireEvent.change(within(classList()).getByRole('textbox', { name: '打放型枠 の名前' }), { target: { value: 'デッキ' } });
        mocks.put.mockResolvedValue(deckProject({
            classes: [...response().classes, { ...FERRO_DECK, name: 'デッキ', builtin: false, members: { side: 0, bottom: 2 }, rules: 1 }],
        }));
        await saveAndWait();
        expect(sentBody(1).classes).toEqual([{ code: 'FERRO_DECK', name: 'デッキ', total: 'separate' }]);
        expect(sentBody(1).rules).toEqual([DECK_RULE]);
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('部材が使っている区分を消そうとして断られた時も、理由をそのまま見せる', async () => {
        mocks.get.mockResolvedValue(deckProject({
            classes: [...response().classes, { ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 0 }, rules: 1 }],
        }));
        await open();
        fireEvent.click(within(ruleList()).getByRole('button', { name: '決まり 1 を削除' }));
        fireEvent.click(within(classList()).getByRole('button', { name: 'フェローデッキ を削除' }));
        const reason = '部材が使っている区分は一覧から消せません（フェローデッキ）。先に、その区分を指定している部材の指定を外してください';
        mocks.put.mockRejectedValueOnce({ response: { status: 422, data: { detail: reason } } });
        fireEvent.click(saveButton());
        expect(await screen.findByRole('alert')).toHaveTextContent(reason);
        expect(sentBody()).toStrictEqual({ classes: [], rules: [] });
    });

    it('よく使う区分・自由な名前の区分を足し、名前と合計の扱いを変えられる', async () => {
        await open();
        fireEvent.click(screen.getByRole('button', { name: '断熱兼用型枠 を足す' }));
        fireEvent.click(screen.getByRole('button', { name: '区分を足す' }));
        fireEvent.click(screen.getByRole('button', { name: '区分を足す' }));

        const classes = within(classList());
        // 足した区分は、よく使う区分の候補から消える
        expect(screen.queryByRole('button', { name: '断熱兼用型枠 を足す' })).toBeNull();
        fireEvent.change(classes.getByRole('textbox', { name: '新しい区分 1 の名前' }), { target: { value: 'メッシュ型枠' } });
        fireEvent.change(classes.getByRole('combobox', { name: 'メッシュ型枠 の合計の扱い' }), { target: { value: 'separate' } });
        fireEvent.change(classes.getByRole('combobox', { name: '断熱兼用型枠 の合計の扱い' }), { target: { value: 'conventional' } });
        // 使っていない区分は消せる
        fireEvent.click(classes.getByRole('button', { name: '新しい区分 2 を削除' }));

        await saveAndWait();
        expect(sentBody()).toStrictEqual({
            classes: [
                { code: 'INSULATION_FORM', name: '断熱兼用型枠', total: 'conventional' },
                { code: 'CUSTOM_1', name: 'メッシュ型枠', total: 'separate' },
            ],
            rules: [],
        });
    });

    it('使われている区分は消せない（決まりを外すと消せるようになる）。最初からある区分に削除は出さない', async () => {
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'フラットデッキ を足す' }));
        fireEvent.click(screen.getByRole('button', { name: '決まりを足す' }));

        const classes = within(classList());
        const remove = classes.getByRole('button', { name: 'フラットデッキ を削除' });
        expect(remove).toBeDisabled();
        expect(remove).toHaveAttribute('title', expect.stringContaining('使われている間は消せません'));
        expect(classes.queryByRole('button', { name: '普通型枠 を削除' })).toBeNull();
        expect(classes.queryByRole('button', { name: '打放型枠 を削除' })).toBeNull();

        fireEvent.click(within(ruleList()).getByRole('button', { name: '決まり 1 を削除' }));
        expect(classes.getByRole('button', { name: 'フラットデッキ を削除' })).toBeEnabled();
    });

    it('決まりを足して、面・区分・階・通り芯の範囲・部材の種類・符号を指定できる', async () => {
        mocks.get.mockResolvedValue(deckProject({ rules: [] }));
        await open();
        fireEvent.click(screen.getByRole('button', { name: '決まりを足す' }));

        const rules = within(ruleList());
        // 足した区分がある案件では「底面 → 足した区分」が先に入っている。条件が無い間は、すべての部材に当たると言う
        expect(rules.getByText('すべての部材の底面 → フェローデッキ')).toBeInTheDocument();
        // 何も選んでいない条件は、先頭の「すべて」が選ばれた状態で見せる
        expect(rules.getByRole('checkbox', { name: '決まり 1 の階 すべて' })).toBeChecked();
        expect(rules.getByRole('checkbox', { name: '決まり 1 の部材の種類 すべて' })).toBeChecked();
        expect(within(rules.getByRole('group', { name: '決まり 1 の階' })).getAllByRole('checkbox').map(chip => chip.textContent))
            .toEqual(['すべて', '1F', '2F']);
        expect(within(rules.getByRole('group', { name: '決まり 1 の部材の種類' })).getAllByRole('checkbox').map(chip => chip.textContent))
            .toEqual(['すべて', '大梁', 'スラブ']);
        // 区分の選択肢は、最初からある 2 つ＋足した区分
        const classSelect = rules.getByRole('combobox', { name: '決まり 1 の区分' }) as HTMLSelectElement;
        expect(Array.from(classSelect.options).map(option => option.textContent)).toEqual(['普通型枠', '打放型枠', 'フェローデッキ']);

        fireEvent.click(rules.getByRole('checkbox', { name: '決まり 1 の階 2F' }));
        fireEvent.click(rules.getByRole('checkbox', { name: '決まり 1 の部材の種類 スラブ' }));
        fireEvent.change(rules.getByRole('textbox', { name: '決まり 1 の符号' }), { target: { value: 'S15、S15A' } });
        // 通り芯は片方を選ぶともう片方にも入り、もう片方を選び直して範囲にする
        fireEvent.change(rules.getByRole('combobox', { name: '決まり 1 の通り芯 X（ここから）' }), { target: { value: 'X1' } });
        expect(rules.getByRole('combobox', { name: '決まり 1 の通り芯 X（ここまで）' })).toHaveValue('X1');
        fireEvent.change(rules.getByRole('combobox', { name: '決まり 1 の通り芯 X（ここまで）' }), { target: { value: 'X5' } });
        fireEvent.change(rules.getByRole('combobox', { name: '決まり 1 の通り芯 Y（ここまで）' }), { target: { value: 'Y3' } });
        // Y は選んでから「指定なし」に戻す＝その方向の指定をやめる
        fireEvent.change(rules.getByRole('combobox', { name: '決まり 1 の通り芯 Y（ここから）' }), { target: { value: '' } });
        expect(rules.getByRole('combobox', { name: '決まり 1 の通り芯 Y（ここまで）' })).toHaveValue('');

        expect(rules.getByText('2F・通り芯 X1〜X5・スラブ・S15, S15A の底面 → フェローデッキ')).toBeInTheDocument();
        expect(rules.getByRole('checkbox', { name: '決まり 1 の階 すべて' })).not.toBeChecked();
        expect(rules.getByRole('checkbox', { name: '決まり 1 の部材の種類 すべて' })).not.toBeChecked();
        // 「すべて」を押すと、その条件の指定をまとめて外す（選び直せる）
        fireEvent.click(rules.getByRole('checkbox', { name: '決まり 1 の階 1F' }));
        fireEvent.click(rules.getByRole('checkbox', { name: '決まり 1 の階 すべて' }));
        expect(rules.getByRole('checkbox', { name: '決まり 1 の階 すべて' })).toBeChecked();
        expect(rules.getByRole('checkbox', { name: '決まり 1 の階 1F' })).not.toBeChecked();
        expect(rules.getByRole('checkbox', { name: '決まり 1 の階 2F' })).not.toBeChecked();
        expect(rules.getByText('通り芯 X1〜X5・スラブ・S15, S15A の底面 → フェローデッキ')).toBeInTheDocument();
        fireEvent.click(rules.getByRole('checkbox', { name: '決まり 1 の階 2F' }));

        await saveAndWait();
        expect(sentBody().rules).toStrictEqual([{
            id: 'r1', face: 'bottom', class: 'FERRO_DECK', floors: ['f2'], types: ['SLB'], names: ['S15', 'S15A'],
            grid: { x: ['X1', 'X5'] },
        }]);
    });

    it('決まりは上へ・下へで並べ替える（上のものほど先に見る）。端のボタンは押せない', async () => {
        mocks.get.mockResolvedValue(deckProject());
        await open();
        fireEvent.click(screen.getByRole('button', { name: '決まりを足す' }));
        const rules = within(ruleList());
        fireEvent.change(rules.getByRole('combobox', { name: '決まり 2 の面' }), { target: { value: 'side' } });
        fireEvent.change(rules.getByRole('combobox', { name: '決まり 2 の区分' }), { target: { value: 'EXPOSED' } });

        expect(rules.getByRole('button', { name: '決まり 1 を上へ' })).toBeDisabled();
        expect(rules.getByRole('button', { name: '決まり 2 を下へ' })).toBeDisabled();
        fireEvent.click(rules.getByRole('button', { name: '決まり 2 を上へ' }));

        expect(rules.getAllByRole('listitem').map(item => item.getAttribute('aria-label'))).toEqual(['決まり 1', '決まり 2']);
        expect(within(rules.getAllByRole('listitem')[0]).getByText('すべての部材の側面 → 打放型枠')).toBeInTheDocument();
        expect(rules.getByRole('combobox', { name: '決まり 1 の面' })).toHaveValue('side');

        // 下へ戻すと保存済みの並びに戻り、変更は足した決まりの分だけになる
        fireEvent.click(rules.getByRole('button', { name: '決まり 1 を下へ' }));
        expect(rules.getByRole('combobox', { name: '決まり 2 の面' })).toHaveValue('side');
        fireEvent.click(rules.getByRole('button', { name: '決まり 2 を上へ' }));

        await saveAndWait();
        expect(sentBody().rules).toStrictEqual([{ id: 'r2', face: 'side', class: 'EXPOSED' }, DECK_RULE]);
    });

    it('なくなった階・通り芯・種類を指す決まりは、そのまま見せて外せる', async () => {
        mocks.get.mockResolvedValue(deckProject({
            rules: [{ ...DECK_RULE, floors: ['gone'], types: ['PIT'], grid: { x: ['X0', 'X5'] } }],
        }));
        await open();
        const rules = within(ruleList());
        expect(rules.getByText('（無い階）・通り芯 X0〜X5・ピット・S15, S15A の底面 → フェローデッキ')).toBeInTheDocument();
        expect(rules.getByRole('combobox', { name: '決まり 1 の通り芯 X（ここから）' })).toHaveValue('X0');
        expect(rules.getByRole('checkbox', { name: '決まり 1 の部材の種類 ピット' })).toBeChecked();
        fireEvent.click(rules.getByRole('checkbox', { name: '決まり 1 の階 なくなった階' }));
        await saveAndWait();
        // 外した階は送らない。触っていない条件（今は無い通り芯・種類）は、保存済みのまま送り返す
        expect(sentBody().rules).toStrictEqual([{
            id: 'r1', face: 'bottom', class: 'FERRO_DECK', types: ['PIT'], names: ['S15', 'S15A'], grid: { x: ['X0', 'X5'] },
        }]);
    });

    it('承認済みの案件は最初から変えられない', async () => {
        mocks.get.mockResolvedValue(deckProject({ suggestions: [{ ...SUGGESTION, names: ['S18'] }] }));
        await open({ approved: true });
        expect(screen.getByRole('note')).toHaveTextContent('承認（確定）済みのため、型枠の区分と決まりは変えられません');
        const dialog = within(screen.getByRole('dialog'));
        for (const control of [...dialog.getAllByRole('combobox'), ...dialog.getAllByRole('textbox'), ...dialog.getAllByRole('checkbox')]) {
            expect(control).toBeDisabled();
        }
        for (const name of ['区分を足す', '決まりを足す', '化粧打放型枠 を足す', '決まり 1 を削除', 'フェローデッキ を削除', '保存']) {
            expect(dialog.getByRole('button', { name })).toBeDisabled();
        }
        expect(dialog.getByRole('button', { name: /を採用する$/ })).toBeDisabled();
        expect(dialog.getByRole('button', { name: '閉じる' })).toBeEnabled();
    });

    it('保存が 409（承認済みなど）で断られたら、理由を見せて編集を止める', async () => {
        await open();
        fireEvent.click(screen.getByRole('button', { name: '区分を足す' }));
        const reason = 'このプロジェクトは承認（確定）済みのため変更できません。変更するには先に承認を取り消してください';
        mocks.put.mockRejectedValueOnce({ response: { status: 409, data: { detail: reason } } });
        fireEvent.click(saveButton());

        expect(await screen.findByRole('alert')).toHaveTextContent(reason);
        expect(screen.getByRole('note')).toHaveTextContent('今は変えられません');
        expect(screen.getByRole('button', { name: '区分を足す' })).toBeDisabled();
        expect(saveButton()).toBeDisabled();
        expect(onSaved).not.toHaveBeenCalled();
    });

    it('読み込めなかった時は理由を見せ、変更も保存もさせない。読み込み直せる', async () => {
        mocks.get.mockRejectedValueOnce({ response: { status: 404, data: { detail: 'プロジェクトが見つかりません' } } });
        await open();
        expect(screen.getByRole('alert')).toHaveTextContent('プロジェクトが見つかりません');
        expect(screen.getByRole('status')).toHaveTextContent('読み込めていないため、変更できません');
        expect(screen.getByRole('button', { name: '区分を足す' })).toBeDisabled();
        expect(saveButton()).toBeDisabled();

        mocks.get.mockResolvedValue(deckProject());
        fireEvent.click(screen.getByRole('button', { name: '読み込み直す' }));
        expect(await within(classList()).findByRole('textbox', { name: 'フェローデッキ の名前' })).toBeInTheDocument();
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.getByRole('button', { name: '区分を足す' })).toBeEnabled();
    });

    it('Esc と「閉じる」で閉じる（何も送らない）', async () => {
        await open();
        fireEvent.keyDown(window, { key: 'Escape' });
        expect(onClose).toHaveBeenCalledTimes(1);
        fireEvent.click(screen.getByRole('button', { name: '閉じる' }));
        expect(onClose).toHaveBeenCalledTimes(2);
        fireEvent.click(screen.getByRole('button', { name: '型枠の区分と範囲を閉じる' }));
        expect(onClose).toHaveBeenCalledTimes(3);
        expect(mocks.put).not.toHaveBeenCalled();
    });
});
