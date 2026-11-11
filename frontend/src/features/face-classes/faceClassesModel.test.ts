/**
 * 型枠の区分と範囲の、編集中の内容と保存する内容（2026-11-11）
 *
 * 固定する仕様:
 *   - 保存する内容は、足した区分だけ（最初からある 2 つは送らない）と、決まりの全部。空の条件はキーごと落とす
 *   - 区分を足す（よく使う区分・自由な名前。コードは CUSTOM_ ＋ 乱数の 8 文字で、消した後も使い回されない）
 *   - 使われている区分（部材の指定・決まり・外した部材）と、最初からある区分は消せない
 *   - 決まりは足す・消す・並べ替える（上から順に、最初に当てはまったものが効く）
 *   - 案件にもう無い階は決まりから外す。階が 1 つも残らない決まりは「すべての階」に広げず、保存を止める
 *   - 保存してある決まりの効き方（部材の数）は、変えていない決まりにだけ出す
 *   - 候補の採用は、区分（無ければ）と決まりを足す
 *   - 決まりの 1 行の説明
 * 期待値はすべて手書き（サーバーの契約 backend/tests/test_face_classes_api.py と同じ形）。
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { FaceClassDefinition, FaceClassRule, FaceClassSuggestion, FaceClassesResponse } from '@/services/api';
import {
    CLASS_CODE_PATTERN,
    addCustomClass, addPreset, addRule, adoptSuggestion, availablePresets, buildPayload, classUsage,
    draftFromResponse, floorsLost, hasUnsavedChanges, memberClassChoices, moveRule, orderedMemberTypes, parseNames,
    removalBlockedReason, removeClass, removeRule, ruleEffectNote, ruleSummary, rulesWithSavedEffect,
    saveBlockedReason, suggestionSummary, toggleListValue,
    updateClass, updateRule, usageText, visibleSuggestions, withGridEnd,
    type FaceClassesDraft, type RuleDraft,
} from './faceClassesModel';

const builtin = (code: string, name: string) => ({
    code, name, total: 'conventional' as const, builtin: true, members: { side: 0, bottom: 0, trashed: 0 }, rules: 0,
});
const DECORATIVE: FaceClassDefinition = { code: 'DECORATIVE', name: '化粧打放型枠', total: 'conventional' };
const FLAT_DECK: FaceClassDefinition = { code: 'FLAT_DECK', name: 'フラットデッキ', total: 'separate' };
const FERRO_DECK: FaceClassDefinition = { code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate' };
const INSULATION: FaceClassDefinition = { code: 'INSULATION_FORM', name: '断熱兼用型枠', total: 'separate' };
const PRESETS = [DECORATIVE, FLAT_DECK, FERRO_DECK, INSULATION];
const PRESET_BY_CODE: Record<string, FaceClassDefinition> = Object.fromEntries([
    { code: 'NORMAL', name: '普通型枠', total: 'conventional' as const },
    { code: 'EXPOSED', name: '打放型枠', total: 'conventional' as const },
    ...PRESETS,
].map(item => [item.code, item]));

const FLOORS = [{ id: 'f1', name: '1F' }, { id: 'f2', name: '2F' }];

const SAVED_RULE: FaceClassRule = {
    id: 'r1', face: 'bottom', class: 'FERRO_DECK', floors: ['f2'], types: ['SLB'],
    names: ['S15', 'S15A'], grid: { x: ['X1', 'X5'] }, note: '範囲図 A-12',
};

function response(overrides: Partial<FaceClassesResponse> = {}): Pick<FaceClassesResponse, 'classes' | 'rules'> {
    return {
        classes: [builtin('NORMAL', '普通型枠'), builtin('EXPOSED', '打放型枠')],
        rules: [],
        ...overrides,
    };
}

/** 足した区分と決まりを 1 つずつ持つ、保存済みの案件 */
function savedDraft(): FaceClassesDraft {
    return draftFromResponse(response({
        classes: [
            builtin('NORMAL', '普通型枠'), builtin('EXPOSED', '打放型枠'),
            { ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 2, trashed: 0 }, rules: 1 },
        ],
        rules: [SAVED_RULE],
    }));
}

/** 足した区分のコードの形（CUSTOM_ ＋ 数字と英大文字 8 文字） */
const CUSTOM_CODE = /^CUSTOM_[0-9A-Z]{8}$/;
const customCodes = (draft: FaceClassesDraft) => draft.classes.filter(item => !item.builtin).map(item => item.code);
/** 乱数が返すバイト列を順に決める（同じ値が出た時の引き直しを確かめるため） */
function randomBytes(...fills: number[]) {
    const spy = vi.spyOn(globalThis.crypto, 'getRandomValues');
    for (const fill of fills) {
        spy.mockImplementationOnce(<T extends ArrayBufferView | null>(array: T): T => {
            if (array instanceof Uint8Array) array.fill(fill);
            return array;
        });
    }
    return spy;
}

afterEach(() => { vi.restoreAllMocks(); });

const rule = (overrides: Partial<RuleDraft> = {}): RuleDraft => ({
    id: 'r1', face: 'bottom', classCode: 'FERRO_DECK', floors: [], types: [], namesText: '',
    gridX: null, gridY: null, ...overrides,
});

describe('保存する内容', () => {
    it('最初からある 2 つは送らず、足した区分と決まりを保存済みの形のまま送り返す', () => {
        const payload = buildPayload(savedDraft());
        expect(payload).toStrictEqual({
            classes: [{ code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate' }],
            rules: [SAVED_RULE],
        });
        expect(hasUnsavedChanges(savedDraft(), savedDraft())).toBe(false);
    });

    it('足した区分も決まりも無い案件は、空の一覧を送る', () => {
        expect(buildPayload(draftFromResponse(response()))).toStrictEqual({ classes: [], rules: [] });
    });

    it('指定しなかった条件（空）は、キーごと送らない（サーバーは空の一覧を受けない）', () => {
        const draft: FaceClassesDraft = {
            classes: [], rules: [rule({ namesText: ' ,  、 ', floors: [], types: [], gridX: null, gridY: null })],
        };
        expect(buildPayload(draft).rules).toStrictEqual([{ id: 'r1', face: 'bottom', class: 'FERRO_DECK' }]);
    });

    it('通り芯の範囲は、指定した方向だけを送る', () => {
        const draft: FaceClassesDraft = { classes: [], rules: [rule({ gridY: ['Y1', 'Y3'] })] };
        expect(buildPayload(draft).rules[0]).toStrictEqual({
            id: 'r1', face: 'bottom', class: 'FERRO_DECK', grid: { y: ['Y1', 'Y3'] },
        });
    });

    it('符号はカンマ・読点・改行で区切り、前後の空白と重なりを落とす', () => {
        expect(parseNames('S15， S15A、S15,\n S16 ,')).toEqual(['S15', 'S15A', 'S16']);
        expect(parseNames('  ')).toEqual([]);
        // 符号の中の空白は残す（勝手に 2 つに分けない）
        expect(parseNames('CS 1, CS 2')).toEqual(['CS 1', 'CS 2']);
    });

    it('区分の名前は前後の空白を落として送る', () => {
        const draft = updateClass(savedDraft(), 'FERRO_DECK', { name: '  ニューフェローデッキ ' });
        expect(buildPayload(draft).classes[0].name).toBe('ニューフェローデッキ');
    });

    it('名前・合計の扱い・決まりの条件・並び順のどれを変えても、保存していない変更になる', () => {
        const saved = savedDraft();
        expect(hasUnsavedChanges(saved, updateClass(saved, 'FERRO_DECK', { name: 'デッキ' }))).toBe(true);
        expect(hasUnsavedChanges(saved, updateClass(saved, 'FERRO_DECK', { total: 'conventional' }))).toBe(true);
        expect(hasUnsavedChanges(saved, updateRule(saved, 'r1', { face: 'side' }))).toBe(true);
        expect(hasUnsavedChanges(saved, updateRule(saved, 'r1', { namesText: 'S15' }))).toBe(true);
        // 打っている途中の区切りや空白だけの違いは、変更に数えない
        expect(hasUnsavedChanges(saved, updateRule(saved, 'r1', { namesText: 'S15,S15A, ' }))).toBe(false);
        const two = addRule(saved);
        expect(hasUnsavedChanges(two, moveRule(two, 'r2', -1))).toBe(true);
    });
});

describe('区分の一覧', () => {
    it('よく使う区分を足す。足した区分は候補から消え、同じ区分は二度入らない', () => {
        const start = draftFromResponse(response());
        const draft = addPreset(start, FERRO_DECK);
        expect(draft.classes.map(item => item.code)).toEqual(['NORMAL', 'EXPOSED', 'FERRO_DECK']);
        expect(draft.classes[2]).toEqual({ ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 0, trashed: 0 } });
        expect(availablePresets(PRESETS, draft).map(item => item.code)).toEqual(['DECORATIVE', 'FLAT_DECK', 'INSULATION_FORM']);
        expect(addPreset(draft, FERRO_DECK)).toBe(draft);
        expect(buildPayload(draft).classes).toEqual([FERRO_DECK]);
    });

    it('自由な名前の区分は、CUSTOM_ ＋ 数字と英大文字 8 文字のコードと、重ならない名前で足す（合計の扱いは在来型枠の合計に入れる）', () => {
        const one = addCustomClass(draftFromResponse(response()));
        const two = addCustomClass(one);
        expect(buildPayload(two).classes).toEqual([
            { code: expect.stringMatching(CUSTOM_CODE), name: '新しい区分 1', total: 'conventional' },
            { code: expect.stringMatching(CUSTOM_CODE), name: '新しい区分 2', total: 'conventional' },
        ]);
        // サーバーが受けるコードの形（英大文字で始まる英大文字・数字・下線の 2〜32 文字）
        expect(CLASS_CODE_PATTERN.source).toBe('^[A-Z][A-Z0-9_]{1,31}$');
        for (const code of customCodes(two)) expect(code).toMatch(CLASS_CODE_PATTERN);
        expect(new Set(customCodes(two)).size).toBe(2);
    });

    it('コードは乱数（crypto.getRandomValues）から作り、たくさん足しても編集中の一覧の中で重ならない', () => {
        const random = vi.spyOn(globalThis.crypto, 'getRandomValues');
        let draft = draftFromResponse(response());
        for (let count = 0; count < 30; count += 1) draft = addCustomClass(draft);
        expect(random).toHaveBeenCalledTimes(30);
        const codes = customCodes(draft);
        expect(codes).toHaveLength(30);
        expect(new Set(codes).size).toBe(30);
        for (const code of codes) {
            expect(code).toMatch(CUSTOM_CODE);
            expect(code).toMatch(CLASS_CODE_PATTERN);
        }
        // 連番ではない（消して保存した後に、同じコードがまた出ない）
        expect(codes).not.toContain('CUSTOM_1');
        expect(new Set(draft.classes.map(item => item.name)).size).toBe(draft.classes.length);
    });

    it('乱数が今ある区分と同じコードを返した時は、重ならないコードが出るまで引き直す', () => {
        // 1 回目: 全部 0 → CUSTOM_00000000。2 回目も同じ値が出た後、3 回目に違う値（全部 1 → CUSTOM_11111111）が出る
        const random = randomBytes(0, 0, 1);
        const one = addCustomClass(draftFromResponse(response()));
        expect(customCodes(one)).toEqual(['CUSTOM_00000000']);
        const two = addCustomClass(one);
        expect(customCodes(two)).toEqual(['CUSTOM_00000000', 'CUSTOM_11111111']);
        expect(random).toHaveBeenCalledTimes(3);
    });

    it('消した区分のコードを使い回さない（前の区分の単価が、新しい区分へ当たらないように）', () => {
        // 保存済みで、この編集の中で消した区分のコード（CUSTOM_00000000）と同じ値が出たら、引き直す
        randomBytes(0, 2);
        const empty = draftFromResponse(response());
        expect(customCodes(addCustomClass(empty, ['CUSTOM_00000000']))).toEqual(['CUSTOM_22222222']);
        // 昔の連番のコード（CUSTOM_1 など）が残っている案件でも、足す区分は乱数のコードになる
        vi.restoreAllMocks();
        const legacy = draftFromResponse(response({
            classes: [...response().classes, { code: 'CUSTOM_1', name: 'メッシュ型枠', total: 'separate', builtin: false, members: { side: 0, bottom: 0, trashed: 0 }, rules: 0 }],
        }));
        const next = addCustomClass(removeClass(legacy, 'CUSTOM_1'), ['CUSTOM_1']);
        expect(customCodes(next)).toHaveLength(1);
        expect(customCodes(next)[0]).toMatch(CUSTOM_CODE);
    });

    it('乱数が同じ値を返し続ける時は、重なるコードの区分を作らない', () => {
        vi.spyOn(globalThis.crypto, 'getRandomValues').mockImplementation(<T extends ArrayBufferView | null>(array: T): T => {
            if (array instanceof Uint8Array) array.fill(0);
            return array;
        });
        const one = addCustomClass(draftFromResponse(response()));
        expect(customCodes(one)).toEqual(['CUSTOM_00000000']);
        expect(addCustomClass(one)).toBe(one);
    });

    it('自動で付ける名前は、今ある名前と重ならない', () => {
        const first = addCustomClass(draftFromResponse(response()));
        const start = updateClass(first, customCodes(first)[0], { name: '新しい区分 2' });
        const next = addCustomClass(start);
        expect(next.classes.map(item => item.name)).toEqual(['普通型枠', '打放型枠', '新しい区分 2', '新しい区分 3']);
        // よく使う区分を足していても、名前の番号は自由な名前の区分だけで数える
        const withPreset = addCustomClass(addPreset(draftFromResponse(response()), FERRO_DECK));
        expect(withPreset.classes.map(item => item.name)).toEqual(['普通型枠', '打放型枠', 'フェローデッキ', '新しい区分 1']);
    });

    it('足した区分の名前と合計の扱いは変えられる。最初からある区分は変えない', () => {
        const draft = updateClass(savedDraft(), 'FERRO_DECK', { name: 'デッキ', total: 'conventional' });
        expect(draft.classes[2]).toMatchObject({ name: 'デッキ', total: 'conventional' });
        expect(updateClass(draft, 'NORMAL', { name: '別の普通', total: 'separate' }).classes[0])
            .toMatchObject({ name: '普通型枠', total: 'conventional' });
    });

    it('最初からある区分は消せない', () => {
        const draft = savedDraft();
        expect(removalBlockedReason(draft, 'NORMAL')).toBe('最初からある区分は消せません');
        expect(removeClass(draft, 'EXPOSED')).toBe(draft);
    });

    it('部材の指定か決まりが使っている区分は消せない。使われなくなれば消せる', () => {
        const draft = savedDraft();
        expect(classUsage(draft, 'FERRO_DECK')).toEqual({ side: 0, bottom: 2, trashed: 0, rules: 1 });
        expect(usageText(classUsage(draft, 'FERRO_DECK'))).toBe('部材の指定: 側面 0 件・底面 2 件／決まり: 1 件');
        expect(removalBlockedReason(draft, 'FERRO_DECK')).toContain('使われている間は消せません');
        expect(removeClass(draft, 'FERRO_DECK')).toBe(draft);

        // 決まりを外しても、部材の指定が残っていれば消せない
        const noRule = removeRule(draft, 'r1');
        expect(classUsage(noRule, 'FERRO_DECK')).toEqual({ side: 0, bottom: 2, trashed: 0, rules: 0 });
        expect(removeClass(noRule, 'FERRO_DECK')).toBe(noRule);

        // 足したばかりの区分は、編集中の決まりが指している間だけ消せない
        const fresh = addRule(addPreset(draftFromResponse(response()), FLAT_DECK));
        expect(classUsage(fresh, 'FLAT_DECK')).toEqual({ side: 0, bottom: 0, trashed: 0, rules: 1 });
        expect(removeClass(fresh, 'FLAT_DECK')).toBe(fresh);
        const freed = removeRule(fresh, 'r1');
        expect(removalBlockedReason(freed, 'FLAT_DECK')).toBeNull();
        expect(usageText(classUsage(freed, 'FLAT_DECK'))).toBe('まだ使われていません');
        expect(removeClass(freed, 'FLAT_DECK').classes.map(item => item.code)).toEqual(['NORMAL', 'EXPOSED']);
    });

    it('外した（復元できる）部材が使っている区分も消せない。使われ方に数を出す', () => {
        const trashedOnly = draftFromResponse(response({
            classes: [...response().classes, { ...FLAT_DECK, builtin: false, members: { side: 0, bottom: 0, trashed: 3 }, rules: 0 }],
        }));
        expect(classUsage(trashedOnly, 'FLAT_DECK')).toEqual({ side: 0, bottom: 0, trashed: 3, rules: 0 });
        expect(usageText(classUsage(trashedOnly, 'FLAT_DECK'))).toBe('部材の指定: 側面 0 件・底面 0 件／決まり: 0 件／外した部材 3 件');
        expect(removalBlockedReason(trashedOnly, 'FLAT_DECK'))
            .toBe('外した部材（復元できる部材）3 件が使っています。部材を復元して区分の指定を外すと消せます');
        expect(removeClass(trashedOnly, 'FLAT_DECK')).toBe(trashedOnly);

        // 部材の指定・決まりも使っている時は、両方の理由を出す
        const both = draftFromResponse(response({
            classes: [...response().classes, { ...FERRO_DECK, builtin: false, members: { side: 1, bottom: 2, trashed: 4 }, rules: 1 }],
            rules: [SAVED_RULE],
        }));
        expect(usageText(classUsage(both, 'FERRO_DECK'))).toBe('部材の指定: 側面 1 件・底面 2 件／決まり: 1 件／外した部材 4 件');
        expect(removalBlockedReason(both, 'FERRO_DECK')).toBe(
            '使われている間は消せません。先に、この区分を指す部材の指定と決まりを外してください。'
            + '外した部材（復元できる部材）4 件が使っています。部材を復元して区分の指定を外すと消せます');
        // 外した部材の数が応答に無い時（古い応答）は 0 として扱う
        const old = draftFromResponse({
            classes: [{ ...FLAT_DECK, builtin: false, members: { side: 0, bottom: 0 }, rules: 0 }], rules: [],
        } as unknown as Pick<FaceClassesResponse, 'classes' | 'rules'>);
        expect(removalBlockedReason(old, 'FLAT_DECK')).toBeNull();
    });
});

describe('まとめて指定する決まり', () => {
    it('足した区分があれば「底面 → いちばん新しく足した区分」を先に入れて、末尾に足す', () => {
        const draft = addRule(addPreset(savedDraft(), INSULATION));
        expect(draft.rules.map(item => item.id)).toEqual(['r1', 'r2']);
        expect(draft.rules[1]).toEqual({
            id: 'r2', face: 'bottom', classCode: 'INSULATION_FORM', floors: [], types: [], namesText: '',
            gridX: null, gridY: null,
        });
    });

    it('足した区分が無ければ「側面 → 打放型枠」を先に入れる', () => {
        const draft = addRule(draftFromResponse(response()));
        expect(buildPayload(draft).rules).toStrictEqual([{ id: 'r1', face: 'side', class: 'EXPOSED' }]);
    });

    it('決まりの番号は重ならない（消した後に足しても、残っている番号と重ならない）', () => {
        let draft = addRule(addRule(addRule(draftFromResponse(response()))));
        expect(draft.rules.map(item => item.id)).toEqual(['r1', 'r2', 'r3']);
        draft = addRule(removeRule(draft, 'r2'));
        expect(draft.rules.map(item => item.id)).toEqual(['r1', 'r3', 'r4']);
        expect(new Set(draft.rules.map(item => item.id)).size).toBe(3);
        // 手で付けた番号（サーバーが受ける形ならよい）が混じっていても重ならない
        const mixed = addRule({ classes: [], rules: [rule({ id: 'deck-2f' }), rule({ id: 'r7' })] });
        expect(mixed.rules.map(item => item.id)).toEqual(['deck-2f', 'r7', 'r8']);
        for (const item of mixed.rules) expect(item.id).toMatch(/^[A-Za-z0-9_-]{1,40}$/);
    });

    it('並べ替えは 1 つずつ。端では動かない（上のものほど先に見る）', () => {
        const draft = addRule(addRule(addRule(draftFromResponse(response()))));
        const order = (value: FaceClassesDraft) => buildPayload(value).rules.map(item => item.id);
        expect(order(moveRule(draft, 'r3', -1))).toEqual(['r1', 'r3', 'r2']);
        expect(order(moveRule(draft, 'r1', 1))).toEqual(['r2', 'r1', 'r3']);
        expect(moveRule(draft, 'r1', -1)).toBe(draft);
        expect(moveRule(draft, 'r3', 1)).toBe(draft);
        expect(moveRule(draft, 'none', 1)).toBe(draft);
    });

    it('条件を変えると、その決まりだけが変わる', () => {
        const draft = addRule(savedDraft());
        const next = updateRule(draft, 'r2', { face: 'side', classCode: 'EXPOSED', floors: ['f1'], namesText: 'G1' });
        expect(next.rules[0]).toBe(draft.rules[0]);
        expect(buildPayload(next).rules[1]).toStrictEqual({
            id: 'r2', face: 'side', class: 'EXPOSED', floors: ['f1'], names: ['G1'],
        });
    });

    it('階・部材の種類は、選ぶたびに入れ外しする', () => {
        expect(toggleListValue([], 'f2')).toEqual(['f2']);
        expect(toggleListValue(['f1', 'f2'], 'f1')).toEqual(['f2']);
    });

    it('通り芯の範囲は片方だけの状態を作らない（初めて選ぶと両方に入り、指定なしで方向ごと外れる）', () => {
        expect(withGridEnd(null, 0, 'X1')).toEqual(['X1', 'X1']);
        expect(withGridEnd(null, 1, 'X5')).toEqual(['X5', 'X5']);
        expect(withGridEnd(['X1', 'X1'], 1, 'X5')).toEqual(['X1', 'X5']);
        expect(withGridEnd(['X1', 'X5'], 0, 'X2')).toEqual(['X2', 'X5']);
        expect(withGridEnd(['X1', 'X5'], 0, '')).toBeNull();
        expect(withGridEnd(['X1', 'X5'], 1, '')).toBeNull();
    });

    it('部材の種類は、プロパティ欄の選択肢と同じ順に並べる（知らない種類は後ろ）', () => {
        expect(orderedMemberTypes(['BEM', 'COL', 'XYZ', 'SLB', 'WAL', 'GIR', 'SLB']))
            .toEqual(['COL', 'GIR', 'BEM', 'WAL', 'SLB', 'XYZ']);
    });
});

describe('案件にもう無い階を指す決まり（階を消した後）', () => {
    const FLOOR_LIST = [{ id: 'f1', name: '1F', elevation: 0 }, { id: 'f2', name: '2F', elevation: 3.5 }];
    const context = { classes: savedDraft().classes, floors: FLOORS };
    /** 階の一覧つきの応答から、編集を始める内容を作る（画面の読み込みと同じ） */
    const loaded = (rules: FaceClassRule[]) => draftFromResponse({
        classes: [
            builtin('NORMAL', '普通型枠'), builtin('EXPOSED', '打放型枠'),
            { ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 0, trashed: 0 }, rules: rules.length },
        ],
        rules,
        floors: FLOOR_LIST,
    });

    it('読み込みの時に、無い階の ID を外す。残った階があれば、その階だけの決まりのまま', () => {
        const draft = loaded([{ ...SAVED_RULE, floors: ['f2', 'gone'] }]);
        expect(draft.rules[0].floors).toEqual(['f2']);
        expect(floorsLost(draft.rules[0])).toBe(false);
        expect(draft.rules[0]).not.toHaveProperty('lostFloors');
        // 送る時も、無い階の ID は入らない（残したまま送るとサーバーに断られる）
        expect(buildPayload(draft).rules[0].floors).toEqual(['f2']);
        expect(saveBlockedReason(draft)).toBeNull();
        expect(ruleSummary(draft.rules[0], context)).toBe('2F・通り芯 X1〜X5・スラブ・S15, S15A の底面 → フェローデッキ');
    });

    it('階を指定していない決まり・階がすべて残っている決まりは、そのまま', () => {
        const draft = loaded([{ id: 'r1', face: 'side', class: 'EXPOSED' }, { ...SAVED_RULE, id: 'r2', floors: ['f1', 'f2'] }]);
        expect(draft.rules.map(item => item.floors)).toEqual([[], ['f1', 'f2']]);
        expect(draft.rules.some(floorsLost)).toBe(false);
        expect(saveBlockedReason(draft)).toBeNull();
    });

    it('階の一覧を渡さない時は、階の ID を外さない', () => {
        const draft = draftFromResponse(response({ rules: [{ ...SAVED_RULE, floors: ['gone'] }] }));
        expect(draft.rules[0].floors).toEqual(['gone']);
        expect(floorsLost(draft.rules[0])).toBe(false);
    });

    it('階が 1 つも残らない決まりは「すべての階」に広げない。階を選ぶか「すべて」を選ぶまで保存を止める', () => {
        const draft = loaded([
            { id: 'r1', face: 'side', class: 'EXPOSED' },
            { ...SAVED_RULE, id: 'r2', floors: ['gone', 'gone2'] },
        ]);
        const lost = draft.rules[1];
        expect(lost.floors).toEqual([]);
        expect(floorsLost(lost)).toBe(true);
        expect(floorsLost(draft.rules[0])).toBe(false);
        // 説明でも「すべての階」の決まりに見せない
        expect(ruleSummary(lost, context)).toBe('（削除された階）・通り芯 X1〜X5・スラブ・S15, S15A の底面 → フェローデッキ');
        expect(saveBlockedReason(draft)).toBe('決まり 2 の階は削除されています。階を選ぶか「すべて」を選んでから保存してください');
        // 送る形でも階の条件を落とさない（元の ID のまま＝すべての階の決まりとしては届かない）
        expect(buildPayload(draft).rules[1].floors).toEqual(['gone', 'gone2']);
        // 読み込んだままなら、変更は無い
        expect(hasUnsavedChanges(draft, draft)).toBe(false);

        // 「すべて」を選ぶと、すべての階の決まりになる（変更として数える）
        const all = updateRule(draft, 'r2', { floors: [] });
        expect(floorsLost(all.rules[1])).toBe(false);
        expect(saveBlockedReason(all)).toBeNull();
        expect(buildPayload(all).rules[1]).not.toHaveProperty('floors');
        expect(hasUnsavedChanges(draft, all)).toBe(true);
        expect(ruleSummary(all.rules[1], context)).toBe('通り芯 X1〜X5・スラブ・S15, S15A の底面 → フェローデッキ');

        // 階を選ぶと、その階の決まりになる
        const chosen = updateRule(draft, 'r2', { floors: ['f1'] });
        expect(saveBlockedReason(chosen)).toBeNull();
        expect(buildPayload(chosen).rules[1].floors).toEqual(['f1']);
        expect(hasUnsavedChanges(draft, chosen)).toBe(true);

        // 階のほかの条件を変えただけでは、止めたまま
        const other = updateRule(draft, 'r2', { namesText: 'S16', face: 'side' });
        expect(floorsLost(other.rules[1])).toBe(true);
        expect(saveBlockedReason(other)).toContain('決まり 2');
        // 消せば止まらない
        expect(saveBlockedReason(removeRule(draft, 'r2'))).toBeNull();
    });

    it('止める決まりが複数ある時は番号を並べる。番号は今の並び（画面の「決まり n」）で言う', () => {
        const draft = loaded([
            { ...SAVED_RULE, id: 'r1', floors: ['gone'] },
            { id: 'r2', face: 'side', class: 'EXPOSED' },
            { ...SAVED_RULE, id: 'r3', floors: ['gone'] },
        ]);
        expect(saveBlockedReason(draft)).toBe('決まり 1・決まり 3 の階は削除されています。階を選ぶか「すべて」を選んでから保存してください');
        const moved = moveRule(updateRule(draft, 'r1', { floors: ['f1'] }), 'r3', -1);
        expect(saveBlockedReason(moved)).toBe('決まり 2 の階は削除されています。階を選ぶか「すべて」を選んでから保存してください');
    });
});

describe('決まりの効き方（保存してある決まりで区分が決まる部材の数）', () => {
    const rules: FaceClassRule[] = [
        { id: 'r1', face: 'bottom', class: 'FERRO_DECK', names: ['S15'] },
        { id: 'r2', face: 'side', class: 'EXPOSED', types: ['WAL'] },
        { id: 'r3', face: 'bottom', class: 'FERRO_DECK', floors: ['f2'] },
    ];
    const saved = () => draftFromResponse(response({
        classes: [
            builtin('NORMAL', '普通型枠'), builtin('EXPOSED', '打放型枠'),
            { ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 0, trashed: 0 }, rules: 2 },
        ],
        rules,
    }));
    const effects = {
        r1: { decides: 405, undecided: 0 }, r2: { decides: 12, undecided: 3 }, r3: { decides: 0, undecided: 0 },
    };
    const shownIds = (draft: FaceClassesDraft) => Array.from(rulesWithSavedEffect(saved(), draft)).sort();

    it('変えていない決まりには、保存してある数を出す。1 件も当てはまらない決まりは別の知らせにする', () => {
        const shown = rulesWithSavedEffect(saved(), saved());
        expect(Array.from(shown).sort()).toEqual(['r1', 'r2', 'r3']);
        expect(ruleEffectNote('r1', shown, effects)).toEqual({ kind: 'counts', decides: 405, undecided: 0 });
        expect(ruleEffectNote('r2', shown, effects)).toEqual({ kind: 'counts', decides: 12, undecided: 3 });
        expect(ruleEffectNote('r3', shown, effects)).toEqual({ kind: 'none' });
        // 通り芯の範囲を判定できない部材だけがある決まりは、数を出す（当てはまる部材が無いとは言わない）
        expect(ruleEffectNote('r3', shown, { ...effects, r3: { decides: 0, undecided: 7 } }))
            .toEqual({ kind: 'counts', decides: 0, undecided: 7 });
    });

    it('読み込んでから変えた決まり・足した決まりは、保存すると数が出る', () => {
        const draft = addRule(updateRule(saved(), 'r2', { types: ['WAL', 'COL'] }));
        const shown = rulesWithSavedEffect(saved(), draft);
        expect(ruleEffectNote('r2', shown, effects)).toEqual({ kind: 'unsaved' });
        expect(ruleEffectNote('r4', shown, effects)).toEqual({ kind: 'unsaved' });
        // 面が違う決まり（底面の r1・r3）の数は、そのまま出せる
        expect(ruleEffectNote('r1', shown, effects)).toEqual({ kind: 'counts', decides: 405, undecided: 0 });
        expect(ruleEffectNote('r3', shown, effects)).toEqual({ kind: 'none' });
        // 元に戻せば、また出せる
        expect(shownIds(updateRule(draft, 'r2', { types: ['WAL'] }))).toEqual(['r1', 'r2', 'r3']);
    });

    it('上にある同じ面の決まりを変える・消す・並べ替えると、下の決まりの数も出さない（最初に当てはまった決まりを使うため）', () => {
        // 底面の r1 の符号を変える → 同じ面で下にある r3 も変わり得る。側面の r2 はそのまま
        expect(shownIds(updateRule(saved(), 'r1', { namesText: 'S15, S16' }))).toEqual(['r2']);
        expect(shownIds(removeRule(saved(), 'r1'))).toEqual(['r2']);
        // 底面の 2 つを入れ替える（r3 を r1 の上へ）
        const swapped = moveRule(moveRule(saved(), 'r3', -1), 'r3', -1);
        expect(buildPayload(swapped).rules.map(item => item.id)).toEqual(['r3', 'r1', 'r2']);
        expect(shownIds(swapped)).toEqual(['r2']);
        // 面の違う決まりをまたいで動かしただけなら、どの数も変わらない
        const crossed = moveRule(saved(), 'r2', -1);
        expect(buildPayload(crossed).rules.map(item => item.id)).toEqual(['r2', 'r1', 'r3']);
        expect(shownIds(crossed)).toEqual(['r1', 'r2', 'r3']);
        // 下の決まりを変えても、上の決まりの数は変わらない
        expect(shownIds(updateRule(saved(), 'r3', { floors: ['f1'] }))).toEqual(['r1', 'r2']);
    });

    it('区分だけを変えた決まりは、その決まりの数だけを出さない（当てはまる部材は変わらないので、下の決まりの数は出す）', () => {
        expect(shownIds(updateRule(saved(), 'r1', { classCode: 'EXPOSED' }))).toEqual(['r2', 'r3']);
    });

    it('数が届いていない決まり（古い応答）には、何も出さない', () => {
        const shown = rulesWithSavedEffect(saved(), saved());
        expect(ruleEffectNote('r1', shown, undefined)).toBeNull();
        expect(ruleEffectNote('r1', shown, {})).toBeNull();
    });
});

describe('断面リストの備考からの候補', () => {
    const suggestion: FaceClassSuggestion = {
        class: 'FERRO_DECK', face: 'bottom', member_type: 'SLB', names: ['S15', 'S15A'],
        remarks: ['スラブ厚150 ニューフェローデッキ同等品(S15)に読替可 ［スラブリスト］'],
    };

    it('採用すると、区分（まだ無ければ）と、面・区分・符号・部材の種類の決まりが入る', () => {
        const draft = adoptSuggestion(draftFromResponse(response()), suggestion, PRESET_BY_CODE);
        expect(buildPayload(draft)).toStrictEqual({
            classes: [{ code: 'FERRO_DECK', name: 'フェローデッキ', total: 'separate' }],
            rules: [{ id: 'r1', face: 'bottom', class: 'FERRO_DECK', types: ['SLB'], names: ['S15', 'S15A'] }],
        });
    });

    it('区分が既にあれば足さない（名前や合計の扱いを変えていても、そのまま使う）。決まりは末尾に足す', () => {
        const renamed = updateClass(savedDraft(), 'FERRO_DECK', { name: 'デッキ' });
        const draft = adoptSuggestion(renamed, { ...suggestion, names: ['S18'] }, PRESET_BY_CODE);
        expect(draft.classes.map(item => item.name)).toEqual(['普通型枠', '打放型枠', 'デッキ']);
        expect(buildPayload(draft).rules.map(item => item.id)).toEqual(['r1', 'r2']);
        expect(buildPayload(draft).rules[1]).toStrictEqual({
            id: 'r2', face: 'bottom', class: 'FERRO_DECK', types: ['SLB'], names: ['S18'],
        });
    });

    it('最初からある区分（打放型枠）への候補は、区分を足さずに決まりだけを足す', () => {
        const draft = adoptSuggestion(draftFromResponse(response()),
            { class: 'EXPOSED', face: 'side', member_type: 'WAL', names: ['W18'], remarks: ['打放'] }, PRESET_BY_CODE);
        expect(buildPayload(draft)).toStrictEqual({
            classes: [],
            rules: [{ id: 'r1', face: 'side', class: 'EXPOSED', types: ['WAL'], names: ['W18'] }],
        });
    });

    it('足せる区分が分からない候補は採用しない（区分の無い決まりを作らない）', () => {
        const start = draftFromResponse(response());
        expect(adoptSuggestion(start, { ...suggestion, class: 'UNKNOWN_DECK' }, PRESET_BY_CODE)).toBe(start);
    });

    it('編集中の決まりが同じ面・同じ符号を持っていれば、その符号は候補に出さない', () => {
        const other: FaceClassSuggestion = { class: 'DECORATIVE', face: 'side', member_type: 'WAL', names: ['S15'], remarks: ['化粧打放'] };
        const start = draftFromResponse(response());
        expect(visibleSuggestions([suggestion, other], start.rules)).toEqual([suggestion, other]);

        // 採用した候補は消える。同じ符号でも面が違う候補は残る
        const adopted = adoptSuggestion(start, suggestion, PRESET_BY_CODE);
        expect(visibleSuggestions([suggestion, other], adopted.rules)).toEqual([other]);
        // 決まりを消せば戻る
        expect(visibleSuggestions([suggestion, other], removeRule(adopted, 'r1').rules)).toEqual([suggestion, other]);
        // 一部の符号だけ決まりがあれば、残りの符号だけを候補に出す
        const partial = updateRule(adopted, 'r1', { namesText: 'S15A' });
        expect(visibleSuggestions([suggestion], partial.rules)).toEqual([{ ...suggestion, names: ['S15'] }]);
    });

    it('候補の 1 行の説明は、部材の種類・符号・面・区分の名前', () => {
        expect(suggestionSummary(suggestion, draftFromResponse(response()).classes, PRESET_BY_CODE))
            .toBe('スラブ・S15, S15A の底面 → フェローデッキ');
        // 名前を変えた区分は、変えた後の名前で出す
        const renamed = updateClass(savedDraft(), 'FERRO_DECK', { name: 'デッキ' });
        expect(suggestionSummary(suggestion, renamed.classes, PRESET_BY_CODE)).toBe('スラブ・S15, S15A の底面 → デッキ');
    });
});

describe('決まりの 1 行の説明', () => {
    const context = { classes: savedDraft().classes, floors: FLOORS };

    it('階・通り芯の範囲・部材の種類・符号の順に並べ、面と区分の名前で終える', () => {
        expect(ruleSummary(savedDraft().rules[0], context))
            .toBe('2F・通り芯 X1〜X5・スラブ・S15, S15A の底面 → フェローデッキ');
    });

    it('条件が無い決まりは「すべての部材」と言う', () => {
        expect(ruleSummary(rule({ face: 'side', classCode: 'EXPOSED' }), context)).toBe('すべての部材の側面 → 打放型枠');
    });

    it('通り芯の名前に方向の文字が無ければ、どちらの方向かを添える', () => {
        expect(ruleSummary(rule({ gridX: ['1', '5'], gridY: ['A', 'C'] }), context))
            .toBe('通り芯 X 方向 1〜5・通り芯 Y 方向 A〜C の底面 → フェローデッキ');
        expect(ruleSummary(rule({ gridX: ['X1', 'X5'], gridY: ['Y1', 'Y3'] }), context))
            .toBe('通り芯 X1〜X5・通り芯 Y1〜Y3 の底面 → フェローデッキ');
    });

    it('階と部材の種類が複数の時はカンマで並べる。プロパティ欄で選べない種類の名前も日本語で出す', () => {
        expect(ruleSummary(rule({ floors: ['f1', 'f2'], types: ['GIR', 'BEM', 'SLA'] }), context))
            .toBe('1F, 2F・大梁, 小梁, スラブ（旧表記） の底面 → フェローデッキ');
        // 断面リストの鉄骨（候補の採用で入り得る）
        expect(ruleSummary(rule({ types: ['STL'] }), context)).toBe('鉄骨 の底面 → フェローデッキ');
    });

    it('符号が多い時は 8 個までを出し、残りは数にまとめる', () => {
        const names = Array.from({ length: 10 }, (_, index) => `S${index + 1}`).join(', ');
        expect(ruleSummary(rule({ namesText: names }), context))
            .toBe('S1, S2, S3, S4, S5, S6, S7, S8 ほか 2 件 の底面 → フェローデッキ');
    });

    it('なくなった階・一覧に無い区分・知らない種類は、別のものに読み替えずに見せる', () => {
        expect(ruleSummary(rule({ floors: ['gone'], types: ['XYZ'], classCode: 'REMOVED' }), context))
            .toBe('（無い階）・XYZ の底面 → REMOVED');
    });
});

describe('部材ごとの指定の選択肢', () => {
    const classes = savedDraft().classes;

    it('案件の区分を一覧の順に並べる', () => {
        expect(memberClassChoices(classes, null)).toEqual([
            { code: 'NORMAL', label: '普通型枠' }, { code: 'EXPOSED', label: '打放型枠' },
            { code: 'FERRO_DECK', label: 'フェローデッキ' },
        ]);
        expect(memberClassChoices(classes, 'FERRO_DECK')).toHaveLength(3);
    });

    it('今の値が一覧に無い時は、指定なしに見せずに、その値のまま選択肢に出す', () => {
        expect(memberClassChoices(classes, 'FLAT_DECK').at(-1)).toEqual({ code: 'FLAT_DECK', label: '一覧に無い区分（FLAT_DECK）' });
        expect(memberClassChoices([], 'FERRO_DECK', 'loading')).toEqual([{ code: 'FERRO_DECK', label: '区分の名前を読み込んでいます…' }]);
        expect(memberClassChoices([], 'FERRO_DECK', 'failed')).toEqual([{ code: 'FERRO_DECK', label: '区分の名前を読み込めませんでした' }]);
        expect(memberClassChoices([], null, 'loading')).toEqual([]);
    });
});
