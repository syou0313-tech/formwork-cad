/**
 * 型枠の区分と範囲の画面（2026-11-11）
 *
 * 固定する仕様:
 *   - 区分の一覧（最初からある 2 つ＋足した区分）と、まとめて指定する決まりを並べて出す
 *   - 断面リストの備考からの候補は、理由（備考の文）つきで出し、「採用する」で一覧と決まりに入る
 *   - 何を変えても「保存」まで何も送らない。保存は、足した区分だけ（最初からある 2 つは送らない）と決まりの全部と、
 *     読んだ時点の版（expected_revision）
 *   - サーバーが断った理由（422 の日本語の文）をそのまま見せ、編集の内容は残す
 *   - ほかの画面が先に保存していた時（409・FACE_CLASSES_CHANGED）は、編集の内容を残したまま知らせ、「読み直す」で読み直す
 *   - それ以外の 409（承認済み・別の操作と重なった。どちらも CONFLICT）は、一律には編集を止めない。理由を見せて
 *     案件の状態を読み直し（ストアの refreshProjectStatus）、承認済みと分かった時だけ編集を止める
 *   - 外した（復元できる）部材が使っている区分は消せない
 *   - 足した区分のコードは CUSTOM_ ＋ 数字と英大文字 8 文字
 *   - 階がすべて削除された決まりは「すべての階」に広げず、選び直すまで保存させない
 *   - 決まりの行に、保存してある決まりで区分が決まる部材の数を出す
 * API だけをモックする（保存した一覧を部材の編集の画面へ渡すところまでを通しで確かめる）。
 * ストアは実物を使う（409 の後に案件の状態を読み直して、承認済みかどうかが画面へ届くところまでを通す）。
 */
import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { FaceClassDefinition, FaceClassRule, FaceClassesResponse } from '@/services/api';

const mocks = vi.hoisted(() => ({
    get: vi.fn(),
    put: vi.fn(),
    projectGet: vi.fn(),
    toastSuccess: vi.fn(),
}));

vi.mock('sonner', () => ({
    toast: { success: mocks.toastSuccess, error: vi.fn(), warning: vi.fn(), info: vi.fn() },
}));
vi.mock('@/services/api', () => ({
    faceClassesApi: { get: mocks.get, put: mocks.put },
    // ストア（実物）が案件の状態を読み直す時に使う
    projectsApi: { get: mocks.projectGet },
    membersApi: {},
    calculationApi: {},
}));

import { useProjectStore } from '@/store/useProjectStore';
import {
    CHANGED_ELSEWHERE_MESSAGE, FLOORS_LOST_MESSAGE, FaceClassesDialog, NO_EFFECT_MESSAGE, SAVED_MESSAGE,
} from './FaceClassesDialog';
import { useFaceClassesStore } from './useFaceClasses';

const builtin = (code: string, name: string) => ({
    code, name, total: 'conventional' as const, builtin: true, members: { side: 0, bottom: 0, trashed: 0 }, rules: 0,
});
/** 読んだ時点の版。保存の本文に expected_revision として入る */
const REVISION = 'rev-1';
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
        revision: REVISION,
        classes: [builtin('NORMAL', '普通型枠'), builtin('EXPOSED', '打放型枠')],
        presets: PRESETS,
        rules: [],
        rule_effects: {},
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
            { ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 2, trashed: 0 }, rules: 1 },
        ],
        presets: [DECORATIVE, FLAT_DECK, INSULATION],
        rules: [DECK_RULE],
        ...overrides,
    });
}
/** 足した区分 1 つ（一覧の 1 行の形） */
const added = (definition: FaceClassDefinition, members = { side: 0, bottom: 0, trashed: 0 }, rules = 0) => ({
    ...definition, builtin: false, members, rules,
});
/** ほかの画面が先に保存していた時の断り方（承認済みの 409 とは code が違う） */
const CHANGED_ELSEWHERE = {
    response: {
        status: 409,
        data: { error: {
            code: 'FACE_CLASSES_CHANGED',
            message: 'ほかの画面で、この案件の型枠の区分・決まりが変更されています。読み直してから、もう一度変更してください',
            details: { revision: 'rev-2' },
        } },
    },
};

const onClose = vi.fn();
const onSaved = vi.fn();

async function open(props: { approved?: boolean } = {}) {
    render(<FaceClassesDialog projectId="p1" onClose={onClose} onSaved={onSaved} {...props} />);
    await waitFor(() => expect(screen.getByRole('status')).not.toHaveTextContent('読み込んでいます'));
}

/** 呼び出し側（内訳のタブ・読取確認の画面）と同じ作り: 承認済みかどうかを、ストアの案件の状態から作って渡す */
function InProject() {
    const approved = useProjectStore(s => s.currentProject?.settings?.status === 'approved');
    return <FaceClassesDialog projectId="p1" approved={approved} onClose={onClose} onSaved={onSaved} />;
}
/** 案件を開いている状態で画面を出す。projectStatus は、案件の状態を読み直した時にサーバーが返す状態 */
async function openInProject(projectStatus: Record<string, unknown> = {}) {
    useProjectStore.setState({
        currentProject: { id: 'p1', name: '案件1', floors: [], settings: {}, calculation_stale_at: null, calculation_stale_reason: null },
    });
    mocks.projectGet.mockResolvedValue({
        data: { settings: projectStatus, calculation_stale_at: null, calculation_stale_reason: null },
    });
    render(<InProject />);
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
afterEach(() => {
    useProjectStore.setState({ currentProject: null });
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
        // 外した部材が使っている区分が無ければ、その話は出さない
        expect(classes.queryByText(/外した部材/)).toBeNull();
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
            classes: [...response().classes, added(FERRO_DECK, undefined, 1)],
            presets: [DECORATIVE, FLAT_DECK, INSULATION],
            rules: [{ id: 'r1', face: 'bottom', class: 'FERRO_DECK', types: ['SLB'], names: ['S15'] }],
        });
        mocks.put.mockResolvedValue(saved);
        await saveAndWait();

        expect(mocks.put).toHaveBeenCalledTimes(1);
        expect(mocks.put.mock.calls[0][0]).toBe('p1');
        // 最初からある 2 つ（普通型枠・打放型枠）は送らない。読んだ時点の版を添える
        expect(sentBody()).toStrictEqual({
            classes: [{ code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate' }],
            rules: [{ id: 'r1', face: 'bottom', class: 'FERRO_DECK', types: ['SLB'], names: ['S15'] }],
            expected_revision: REVISION,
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
            classes: [...response().classes, added({ ...FERRO_DECK, name: 'デッキ' }, { side: 0, bottom: 2, trashed: 0 }, 1)],
        }));
        await saveAndWait();
        expect(sentBody(1).classes).toEqual([{ code: 'FERRO_DECK', name: 'デッキ', total: 'separate' }]);
        expect(sentBody(1).rules).toEqual([DECK_RULE]);
        expect(screen.queryByRole('alert')).toBeNull();
    });

    it('部材が使っている区分を消そうとして断られた時も、理由をそのまま見せる', async () => {
        mocks.get.mockResolvedValue(deckProject({
            classes: [...response().classes, added(FERRO_DECK, undefined, 1)],
        }));
        await open();
        fireEvent.click(within(ruleList()).getByRole('button', { name: '決まり 1 を削除' }));
        fireEvent.click(within(classList()).getByRole('button', { name: 'フェローデッキ を削除' }));
        const reason = '部材が使っている区分は一覧から消せません（フェローデッキ）。先に、その区分を指定している部材の指定を外してください';
        mocks.put.mockRejectedValueOnce({ response: { status: 422, data: { detail: reason } } });
        fireEvent.click(saveButton());
        expect(await screen.findByRole('alert')).toHaveTextContent(reason);
        expect(sentBody()).toStrictEqual({ classes: [], rules: [], expected_revision: REVISION });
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
                // 足した区分のコードは CUSTOM_ ＋ 数字と英大文字 8 文字（消した後に同じコードが使い回されない）
                { code: expect.stringMatching(/^CUSTOM_[0-9A-Z]{8}$/), name: 'メッシュ型枠', total: 'separate' },
            ],
            rules: [],
            expected_revision: REVISION,
        });
        expect(sentBody().classes[1].code).toMatch(/^[A-Z][A-Z0-9_]{1,31}$/);
    });

    it('足した区分のコードは、編集中の一覧の中で重ならない（消して足し直しても、前のコードを使い回さない）', async () => {
        await open();
        for (let count = 0; count < 5; count += 1) fireEvent.click(screen.getByRole('button', { name: '区分を足す' }));
        const classes = within(classList());
        // 3 つ目を消して、もう 1 つ足す
        fireEvent.click(classes.getByRole('button', { name: '新しい区分 3 を削除' }));
        fireEvent.click(screen.getByRole('button', { name: '区分を足す' }));

        await saveAndWait();
        const codes: string[] = sentBody().classes.map((item: FaceClassDefinition) => item.code);
        expect(codes).toHaveLength(5);
        expect(new Set(codes).size).toBe(5);
        for (const code of codes) {
            expect(code).toMatch(/^CUSTOM_[0-9A-Z]{8}$/);
            expect(code).toMatch(/^[A-Z][A-Z0-9_]{1,31}$/);
        }
        // 名前も重ならない
        const names: string[] = sentBody().classes.map((item: FaceClassDefinition) => item.name);
        expect(new Set(names).size).toBe(5);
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

    it('なくなった通り芯・種類を指す決まりは、そのまま見せる。案件にもう無い階は、読み込みの時に外す', async () => {
        mocks.get.mockResolvedValue(deckProject({
            rules: [{ ...DECK_RULE, floors: ['f2', 'gone'], types: ['PIT'], grid: { x: ['X0', 'X5'] } }],
        }));
        await open();
        const rules = within(ruleList());
        expect(rules.getByText('2F・通り芯 X0〜X5・ピット・S15, S15A の底面 → フェローデッキ')).toBeInTheDocument();
        expect(rules.getByRole('combobox', { name: '決まり 1 の通り芯 X（ここから）' })).toHaveValue('X0');
        expect(rules.getByRole('checkbox', { name: '決まり 1 の部材の種類 ピット' })).toBeChecked();
        // 無い階の札は出さない。残った階（2F）だけが選ばれている
        expect(within(rules.getByRole('group', { name: '決まり 1 の階' })).getAllByRole('checkbox').map(chip => chip.textContent))
            .toEqual(['すべて', '1F', '2F']);
        expect(rules.getByRole('checkbox', { name: '決まり 1 の階 2F' })).toBeChecked();
        expect(rules.getByRole('checkbox', { name: '決まり 1 の階 すべて' })).not.toBeChecked();
        expect(screen.queryByRole('alert')).toBeNull();
        // 読み込んだだけでは、変更にしない
        expect(screen.getByRole('status')).toHaveTextContent('変更はありません');
        expect(saveButton()).toBeDisabled();

        fireEvent.change(rules.getByRole('textbox', { name: '決まり 1 の符号' }), { target: { value: 'S15' } });
        await saveAndWait();
        // 無い階の ID は送らない（送るとサーバーに断られる）。触っていない条件（今は無い通り芯・種類）は、保存済みのまま送り返す
        expect(sentBody().rules).toStrictEqual([{
            id: 'r1', face: 'bottom', class: 'FERRO_DECK', floors: ['f2'], types: ['PIT'], names: ['S15'], grid: { x: ['X0', 'X5'] },
        }]);
    });

    it('階がすべて削除された決まりは「すべての階」に広げない。階を選ぶまで保存できず、どの決まりかを言う', async () => {
        mocks.get.mockResolvedValue(deckProject({
            rules: [
                { id: 'r1', face: 'side', class: 'EXPOSED', types: ['GIR'] },
                { ...DECK_RULE, id: 'r2', floors: ['gone'] },
            ],
            rule_effects: { r1: { decides: 5, undecided: 0 }, r2: { decides: 0, undecided: 0 } },
        }));
        await open();
        const rules = within(ruleList());
        const lostRule = within(rules.getByRole('listitem', { name: '決まり 2' }));
        // その決まりに知らせを出し、どの階にも「すべて」にも印を付けない
        expect(lostRule.getByRole('alert')).toHaveTextContent('この決まりの階は削除されています。階を選び直してください');
        expect(lostRule.getByRole('alert')).toHaveTextContent(FLOORS_LOST_MESSAGE);
        expect(within(lostRule.getByRole('group', { name: '決まり 2 の階' })).getAllByRole('checkbox').map(chip => chip.textContent))
            .toEqual(['すべて', '1F', '2F']);
        for (const chip of within(lostRule.getByRole('group', { name: '決まり 2 の階' })).getAllByRole('checkbox')) {
            expect(chip).not.toBeChecked();
        }
        expect(lostRule.getByText('（削除された階）・通り芯 X1〜X5・スラブ・S15, S15A の底面 → フェローデッキ')).toBeInTheDocument();
        // 選び直すまでは、効き方の数ではなく、この知らせだけを出す
        expect(rules.getByRole('listitem', { name: '決まり 2' })).not.toHaveTextContent('この決まりで区分が決まる部材');
        // ほかの決まりには出さない
        const firstRule = within(rules.getByRole('listitem', { name: '決まり 1' }));
        expect(firstRule.queryByRole('alert')).toBeNull();
        expect(firstRule.getByText('この決まりで区分が決まる部材 5 件')).toBeInTheDocument();
        // 読み込んだだけでは変更にしない
        expect(screen.getByRole('status')).toHaveTextContent('区分 3 件・決まり 2 件。変更はありません');
        expect(saveButton()).toBeDisabled();

        // ほかの所を変えて保存を押しても送らない。どの決まりかを「決まり n」で言う
        fireEvent.click(screen.getByRole('button', { name: '化粧打放型枠 を足す' }));
        expect(saveButton()).toBeEnabled();
        fireEvent.click(saveButton());
        expect(screen.getAllByRole('alert').map(item => item.textContent))
            .toContain('決まり 2 の階は削除されています。階を選ぶか「すべて」を選んでから保存してください');
        expect(mocks.put).not.toHaveBeenCalled();
        expect(onSaved).not.toHaveBeenCalled();
        // 階のほかの条件を変えても、止めたまま
        fireEvent.change(lostRule.getByRole('textbox', { name: '決まり 2 の符号' }), { target: { value: 'S15' } });
        fireEvent.click(saveButton());
        expect(mocks.put).not.toHaveBeenCalled();
        expect(screen.getAllByRole('alert')).toHaveLength(2);

        // 階を選ぶと知らせが消え、その階の決まりとして保存できる
        fireEvent.click(lostRule.getByRole('checkbox', { name: '決まり 2 の階 1F' }));
        expect(screen.queryByRole('alert')).toBeNull();
        await saveAndWait();
        expect(mocks.put).toHaveBeenCalledTimes(1);
        expect(sentBody().rules).toStrictEqual([
            { id: 'r1', face: 'side', class: 'EXPOSED', types: ['GIR'] },
            { id: 'r2', face: 'bottom', class: 'FERRO_DECK', floors: ['f1'], types: ['SLB'], names: ['S15'], grid: { x: ['X1', 'X5'] } },
        ]);
    });

    it('階がすべて削除された決まりで「すべて」を選ぶと、すべての階の決まりとして保存できる（選んだことが変更になる）', async () => {
        mocks.get.mockResolvedValue(deckProject({ rules: [{ ...DECK_RULE, floors: ['gone', 'gone2'] }] }));
        await open();
        const rules = within(ruleList());
        expect(rules.getByRole('alert')).toHaveTextContent(FLOORS_LOST_MESSAGE);
        expect(saveButton()).toBeDisabled();

        fireEvent.click(rules.getByRole('checkbox', { name: '決まり 1 の階 すべて' }));
        expect(rules.getByRole('checkbox', { name: '決まり 1 の階 すべて' })).toBeChecked();
        expect(screen.queryByRole('alert')).toBeNull();
        expect(rules.getByText('通り芯 X1〜X5・スラブ・S15, S15A の底面 → フェローデッキ')).toBeInTheDocument();
        expect(screen.getByRole('status')).toHaveTextContent('まだ保存していない変更があります');
        await saveAndWait();
        expect(sentBody().rules).toStrictEqual([{
            id: 'r1', face: 'bottom', class: 'FERRO_DECK', types: ['SLB'], names: ['S15', 'S15A'], grid: { x: ['X1', 'X5'] },
        }]);
    });

    it('決まりの行に、保存してある決まりで区分が決まる部材の数を出す。変えた決まり・足した決まりは、保存すると出る', async () => {
        const rulesOf = (first: FaceClassRule): FaceClassRule[] => [
            first,
            { id: 'r2', face: 'side', class: 'EXPOSED', types: ['WAL'], grid: { y: ['Y1', 'Y3'] } },
            { id: 'r3', face: 'bottom', class: 'FERRO_DECK', names: ['S99'] },
        ];
        mocks.get.mockResolvedValue(deckProject({
            rules: rulesOf(DECK_RULE),
            rule_effects: { r1: { decides: 405, undecided: 0 }, r2: { decides: 12, undecided: 3 }, r3: { decides: 0, undecided: 0 } },
        }));
        await open();
        const rules = within(ruleList());
        const ruleItem = (number: number) => rules.getByRole('listitem', { name: `決まり ${number}` });
        const UNSAVED = '保存すると、当てはまる部材の数が出ます';

        expect(within(ruleItem(1)).getByText('この決まりで区分が決まる部材 405 件')).toBeInTheDocument();
        expect(ruleItem(1)).not.toHaveTextContent('通り芯の範囲を判定できない部材');
        expect(within(ruleItem(2)).getByText('この決まりで区分が決まる部材 12 件')).toBeInTheDocument();
        // 判定できない部材と、1 件も当てはまらない決まりは、注意の色
        expect(within(ruleItem(2)).getByText('・通り芯の範囲を判定できない部材 3 件')).toHaveClass('text-amber-300');
        // 0 件は、条件に合う部材が無い時のほか、上の決まり・部材ごとの指定が先に当たっている時にもなる（条件の誤りと言い切らない）
        expect(within(ruleItem(3)).getByText(
            'この決まりで区分が決まる部材は 0 件です（当てはまる部材が無いか、上の決まり・部材ごとの指定が先に当たっています）',
        )).toHaveClass('text-amber-300');
        expect(within(ruleItem(3)).getByText(NO_EFFECT_MESSAGE)).toBeInTheDocument();
        expect(rules.queryByText(/確かめてください/)).toBeNull();
        expect(rules.queryByText(UNSAVED)).toBeNull();

        // 側面の決まり（決まり 2）を変える → その決まりは、保存すると出る（灰色）。面の違う決まりの数はそのまま
        fireEvent.click(rules.getByRole('checkbox', { name: '決まり 2 の部材の種類 大梁' }));
        expect(within(ruleItem(2)).getByText(UNSAVED)).toHaveClass('text-gray-400');
        expect(ruleItem(2)).not.toHaveTextContent('この決まりで区分が決まる部材');
        expect(within(ruleItem(1)).getByText('この決まりで区分が決まる部材 405 件')).toBeInTheDocument();
        expect(within(ruleItem(3)).getByText(NO_EFFECT_MESSAGE)).toBeInTheDocument();

        // 足した決まりも、保存すると出る
        fireEvent.click(screen.getByRole('button', { name: '決まりを足す' }));
        expect(within(ruleItem(4)).getByText(UNSAVED)).toBeInTheDocument();
        expect(within(ruleItem(1)).getByText('この決まりで区分が決まる部材 405 件')).toBeInTheDocument();

        // 底面の上の決まり（決まり 1）を変えると、同じ面で下にある決まり 3 の数も変わり得るので、出さない
        fireEvent.change(rules.getByRole('textbox', { name: '決まり 1 の符号' }), { target: { value: 'S15' } });
        expect(within(ruleItem(1)).getByText(UNSAVED)).toBeInTheDocument();
        expect(within(ruleItem(3)).getByText(UNSAVED)).toBeInTheDocument();
        expect(rules.queryByText(/この決まりで区分が決まる部材/)).toBeNull();

        // 保存すると、保存した決まりの数が出る
        mocks.put.mockResolvedValue(deckProject({
            revision: 'rev-2',
            rules: rulesOf({ ...DECK_RULE, names: ['S15'] }),
            rule_effects: { r1: { decides: 200, undecided: 0 }, r2: { decides: 20, undecided: 0 }, r3: { decides: 1, undecided: 0 } },
        }));
        await saveAndWait();
        expect(within(ruleItem(1)).getByText('この決まりで区分が決まる部材 200 件')).toBeInTheDocument();
        expect(within(ruleItem(2)).getByText('この決まりで区分が決まる部材 20 件')).toBeInTheDocument();
        expect(within(ruleItem(3)).getByText('この決まりで区分が決まる部材 1 件')).toBeInTheDocument();
        expect(rules.queryByText(UNSAVED)).toBeNull();
    });

    it('外した（復元できる）部材が使っている区分は消せない。使われ方に数を出し、理由を言う', async () => {
        mocks.get.mockResolvedValue(response({
            classes: [...response().classes, added(FLAT_DECK, { side: 0, bottom: 0, trashed: 2 }), added(INSULATION)],
            presets: [DECORATIVE, FERRO_DECK],
        }));
        await open();
        const classes = within(classList());
        const remove = classes.getByRole('button', { name: 'フラットデッキ を削除' });
        expect(remove).toBeDisabled();
        expect(remove).toHaveAttribute('title', '外した部材（復元できる部材）2 件が使っています。部材を復元して区分の指定を外すと消せます');
        expect(within(classes.getByRole('listitem', { name: 'フラットデッキ' }))
            .getByText('部材の指定: 側面 0 件・底面 0 件／決まり: 0 件／外した部材 2 件')).toBeInTheDocument();
        // 理由は、一覧を送らなくても見える所にも出す
        expect(classes.getByText(/「外した部材」（復元できる部材）が使っている区分は、部材を復元して区分の指定を外すと消せます/)).toBeInTheDocument();
        // 使われていない区分は、今までどおり消せる
        expect(classes.getByRole('button', { name: '断熱兼用型枠 を削除' })).toBeEnabled();
        expect(within(classes.getByRole('listitem', { name: '断熱兼用型枠' })).getByText('まだ使われていません')).toBeInTheDocument();
        fireEvent.click(classes.getByRole('button', { name: '断熱兼用型枠 を削除' }));
        await saveAndWait();
        expect(sentBody().classes).toEqual([FLAT_DECK]);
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

    it.each([
        ['サーバーの誤りの形（code が CONFLICT）', (message: string) => ({ error: { code: 'CONFLICT', message, details: {} } })],
        ['理由の文だけの形', (message: string) => ({ detail: message })],
    ])('保存が 409 で断られても、承認済みでなければ編集を止めない（別の操作と重なっただけなら、もう一度保存できる）: %s', async (_label, body) => {
        await openInProject({});
        fireEvent.click(screen.getByRole('button', { name: '区分を足す' }));
        const reason = '別の操作と重なったため、この操作は完了しませんでした。画面を読み直してから再度お試しください';
        mocks.put.mockRejectedValueOnce({ response: { status: 409, data: body(reason) } });
        fireEvent.click(saveButton());

        // サーバーの理由を見せ、案件の状態を読み直す（承認済みかどうかを確かめる）
        expect(await screen.findByRole('alert')).toHaveTextContent(reason);
        await waitFor(() => expect(mocks.projectGet).toHaveBeenCalledTimes(1));
        expect(mocks.projectGet).toHaveBeenCalledWith('p1');
        // 承認済みではなかった。「変えられない案件」の扱いにしない: 編集の内容は残り、続けて直せる
        expect(screen.queryByRole('note')).toBeNull();
        expect(screen.getByRole('button', { name: '区分を足す' })).toBeEnabled();
        expect(within(classList()).getByRole('textbox', { name: '新しい区分 1 の名前' })).toBeEnabled();
        expect(screen.getByRole('status')).toHaveTextContent('まだ保存していない変更があります');
        expect(saveButton()).toBeEnabled();
        expect(onSaved).not.toHaveBeenCalled();
        // ほかの画面の変更の知らせ（読み直す）は出さない
        expect(screen.queryByRole('button', { name: '読み直す' })).toBeNull();
        expect(screen.queryByText(CHANGED_ELSEWHERE_MESSAGE)).toBeNull();

        // もう一度保存すると通る（同じ内容・同じ版で送り直す）
        await saveAndWait();
        expect(mocks.put).toHaveBeenCalledTimes(2);
        expect(sentBody(1)).toStrictEqual(sentBody(0));
        expect(screen.queryByRole('alert')).toBeNull();
        expect(onSaved).toHaveBeenCalledTimes(1);
    });

    it('保存が 409 で断られ、案件の状態を読み直して承認済みと分かった時は、今までどおり編集を止める', async () => {
        // 画面を開いた時は承認済みでなかった（別の画面で承認された）
        await openInProject({ status: 'approved' });
        expect(screen.queryByRole('note')).toBeNull();
        fireEvent.click(screen.getByRole('button', { name: '区分を足す' }));
        const reason = 'このプロジェクトは承認（確定）済みのため変更できません。変更するには先に承認を取り消してください';
        mocks.put.mockRejectedValueOnce({ response: { status: 409, data: { error: { code: 'CONFLICT', message: reason, details: {} } } } });
        fireEvent.click(saveButton());

        expect(await screen.findByRole('alert')).toHaveTextContent(reason);
        // 読み直した状態が承認済み → 承認済みの案件の表示になり、編集を止める
        expect(await screen.findByRole('note')).toHaveTextContent('承認（確定）済みのため、型枠の区分と決まりは変えられません');
        expect(mocks.projectGet).toHaveBeenCalledWith('p1');
        expect(useProjectStore.getState().currentProject?.settings?.status).toBe('approved');
        const dialog = within(screen.getByRole('dialog'));
        for (const control of [...dialog.getAllByRole('combobox'), ...dialog.getAllByRole('textbox')]) {
            expect(control).toBeDisabled();
        }
        expect(screen.getByRole('button', { name: '区分を足す' })).toBeDisabled();
        expect(saveButton()).toBeDisabled();
        expect(dialog.getByRole('button', { name: '閉じる' })).toBeEnabled();
        expect(mocks.put).toHaveBeenCalledTimes(1);
        expect(onSaved).not.toHaveBeenCalled();
    });

    it('409 のほかの断り方（422 など）では、案件の状態を読み直さない', async () => {
        await openInProject({});
        fireEvent.click(screen.getByRole('button', { name: '区分を足す' }));
        mocks.put.mockRejectedValueOnce({ response: { status: 422, data: { detail: '型枠の区分は 30 件までにしてください' } } });
        fireEvent.click(saveButton());
        expect(await screen.findByRole('alert')).toHaveTextContent('型枠の区分は 30 件までにしてください');
        expect(mocks.projectGet).not.toHaveBeenCalled();
        expect(saveButton()).toBeEnabled();
    });

    it('ほかの画面が先に保存していた時（409・FACE_CLASSES_CHANGED）は、編集の内容を残して知らせ、「読み直す」で読み直す', async () => {
        mocks.get.mockResolvedValue(deckProject());
        await open();
        mocks.get.mockClear();
        fireEvent.change(within(classList()).getByRole('textbox', { name: 'フェローデッキ の名前' }), { target: { value: 'デッキ' } });
        fireEvent.click(screen.getByRole('button', { name: '決まりを足す' }));
        mocks.put.mockRejectedValueOnce(CHANGED_ELSEWHERE);
        fireEvent.click(saveButton());

        expect(await screen.findByRole('alert')).toHaveTextContent(
            'ほかの画面で、この案件の型枠の区分・決まりが変更されています。読み直すと、この画面の未保存の変更は消えます');
        // 読んだ時点の版を添えて送っている
        expect(sentBody().expected_revision).toBe(REVISION);
        // 「変えられない案件」の扱いにしない: 編集の内容は残り、続けて見られる・直せる
        expect(screen.queryByRole('note')).toBeNull();
        expect(within(classList()).getByRole('textbox', { name: 'デッキ の名前' })).toHaveValue('デッキ');
        expect(within(classList()).getByRole('textbox', { name: 'デッキ の名前' })).toBeEnabled();
        expect(within(ruleList()).getAllByRole('listitem')).toHaveLength(2);
        expect(screen.getByRole('button', { name: '区分を足す' })).toBeEnabled();
        expect(screen.getByRole('status')).toHaveTextContent('まだ保存していない変更があります');
        // 読んだ時点の版が古いので、読み直すまで保存はできない。人が押すまで、勝手には読み直さない
        expect(saveButton()).toBeDisabled();
        expect(mocks.get).not.toHaveBeenCalled();
        expect(onSaved).not.toHaveBeenCalled();
        expect(mocks.toastSuccess).not.toHaveBeenCalled();

        // 「読み直す」でサーバーから読み直す（ほかの画面の変更が入り、この画面の未保存の変更は消える）
        mocks.get.mockResolvedValue(deckProject({
            revision: 'rev-2',
            classes: [...response().classes, added({ ...FERRO_DECK, name: 'ニューフェローデッキ' }, { side: 0, bottom: 2, trashed: 0 }, 1)],
        }));
        fireEvent.click(screen.getByRole('button', { name: '読み直す' }));
        expect(await within(classList()).findByRole('textbox', { name: 'ニューフェローデッキ の名前' })).toBeInTheDocument();
        expect(mocks.get).toHaveBeenCalledTimes(1);
        expect(mocks.get).toHaveBeenCalledWith('p1');
        expect(screen.queryByRole('alert')).toBeNull();
        expect(screen.queryByRole('button', { name: '読み直す' })).toBeNull();
        expect(within(ruleList()).getAllByRole('listitem')).toHaveLength(1);
        expect(screen.getByRole('status')).toHaveTextContent('区分 3 件・決まり 1 件。変更はありません');
        // 読み直した一覧は、部材の編集の画面とも共有する
        expect(useFaceClassesStore.getState().classes.map(item => item.name)).toEqual(['普通型枠', '打放型枠', 'ニューフェローデッキ']);

        // 読み直した後の保存は、読み直した時点の版を添える
        fireEvent.click(screen.getByRole('button', { name: '決まりを足す' }));
        mocks.put.mockResolvedValue(deckProject({ revision: 'rev-3' }));
        await saveAndWait();
        expect(mocks.put).toHaveBeenCalledTimes(2);
        expect(sentBody(1).expected_revision).toBe('rev-2');
    });

    it('ほかの画面の変更を読み直せなかった時は、理由を見せる（編集の内容は残る）', async () => {
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'フラットデッキ を足す' }));
        mocks.put.mockRejectedValueOnce(CHANGED_ELSEWHERE);
        fireEvent.click(saveButton());
        await screen.findByRole('button', { name: '読み直す' });

        mocks.get.mockRejectedValueOnce({ response: { status: 503, data: { error: { code: 'SERVICE_UNAVAILABLE', message: '混み合っています。少し待ってから再度お試しください', details: {} } } } });
        fireEvent.click(screen.getByRole('button', { name: '読み直す' }));
        expect(await screen.findByRole('alert')).toHaveTextContent('混み合っています。少し待ってから再度お試しください');
        expect(within(classList()).getByRole('textbox', { name: 'フラットデッキ の名前' })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: '読み込み直す' })).toBeEnabled();
    });

    it('保存できたら、応答の版を次の保存に使う', async () => {
        await open();
        fireEvent.click(screen.getByRole('button', { name: 'フラットデッキ を足す' }));
        mocks.put.mockResolvedValueOnce(response({
            revision: 'rev-2', classes: [...response().classes, added(FLAT_DECK)], presets: [DECORATIVE, FERRO_DECK, INSULATION],
        }));
        await saveAndWait();
        expect(sentBody(0).expected_revision).toBe(REVISION);

        fireEvent.click(screen.getByRole('button', { name: 'フェローデッキ を足す' }));
        await saveAndWait();
        expect(mocks.put).toHaveBeenCalledTimes(2);
        expect(sentBody(1).expected_revision).toBe('rev-2');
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
