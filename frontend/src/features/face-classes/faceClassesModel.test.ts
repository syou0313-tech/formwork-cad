/**
 * 型枠の区分と範囲の、編集中の内容と保存する内容（2026-11-11）
 *
 * 固定する仕様:
 *   - 保存する内容は、足した区分だけ（最初からある 2 つは送らない）と、決まりの全部。空の条件はキーごと落とす
 *   - 区分を足す（よく使う区分・自由な名前。コードは CUSTOM_1・CUSTOM_2…で重ならない）
 *   - 使われている区分（部材の指定・決まり）と、最初からある区分は消せない
 *   - 決まりは足す・消す・並べ替える（上から順に、最初に当てはまったものが効く）
 *   - 候補の採用は、区分（無ければ）と決まりを足す
 *   - 決まりの 1 行の説明
 * 期待値はすべて手書き（サーバーの契約 backend/tests/test_face_classes_api.py と同じ形）。
 */
import { describe, expect, it } from 'vitest';
import type { FaceClassDefinition, FaceClassRule, FaceClassSuggestion, FaceClassesResponse } from '@/services/api';
import {
    addCustomClass, addPreset, addRule, adoptSuggestion, availablePresets, buildPayload, classUsage,
    draftFromResponse, hasUnsavedChanges, memberClassChoices, moveRule, orderedMemberTypes, parseNames,
    removalBlockedReason, removeClass, removeRule, ruleSummary, suggestionSummary, toggleListValue,
    updateClass, updateRule, usageText, visibleSuggestions, withGridEnd,
    type FaceClassesDraft, type RuleDraft,
} from './faceClassesModel';

const builtin = (code: string, name: string) => ({
    code, name, total: 'conventional' as const, builtin: true, members: { side: 0, bottom: 0 }, rules: 0,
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
            { ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 2 }, rules: 1 },
        ],
        rules: [SAVED_RULE],
    }));
}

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
        expect(draft.classes[2]).toEqual({ ...FERRO_DECK, builtin: false, members: { side: 0, bottom: 0 } });
        expect(availablePresets(PRESETS, draft).map(item => item.code)).toEqual(['DECORATIVE', 'FLAT_DECK', 'INSULATION_FORM']);
        expect(addPreset(draft, FERRO_DECK)).toBe(draft);
        expect(buildPayload(draft).classes).toEqual([FERRO_DECK]);
    });

    it('自由な名前の区分は CUSTOM_1・CUSTOM_2…と重ならないコードと名前で足す（合計の扱いは在来型枠の合計に入れる）', () => {
        const one = addCustomClass(draftFromResponse(response()));
        const two = addCustomClass(one);
        expect(buildPayload(two).classes).toEqual([
            { code: 'CUSTOM_1', name: '新しい区分 1', total: 'conventional' },
            { code: 'CUSTOM_2', name: '新しい区分 2', total: 'conventional' },
        ]);
        // サーバーが受けるコードの形
        for (const item of buildPayload(two).classes) expect(item.code).toMatch(/^[A-Z][A-Z0-9_]{1,31}$/);
    });

    it('消した番号を詰めて使わない（前の区分の単価が、新しい区分へ当たらないように）', () => {
        const two = addCustomClass(addCustomClass(draftFromResponse(response())));
        const removed = removeClass(two, 'CUSTOM_1');
        expect(addCustomClass(removed).classes.map(item => item.code)).toEqual(['NORMAL', 'EXPOSED', 'CUSTOM_2', 'CUSTOM_3']);
        // 保存済みで、この編集の中で消した区分のコードも使い回さない
        const empty = removeClass(removed, 'CUSTOM_2');
        expect(addCustomClass(empty, ['CUSTOM_1', 'CUSTOM_2']).classes[2].code).toBe('CUSTOM_3');
    });

    it('自動で付ける名前は、今ある名前と重ならない', () => {
        const start = updateClass(addCustomClass(draftFromResponse(response())), 'CUSTOM_1', { name: '新しい区分 2' });
        const next = addCustomClass(start);
        expect(next.classes.map(item => item.name)).toEqual(['普通型枠', '打放型枠', '新しい区分 2', '新しい区分 3']);
        expect(next.classes[3].code).toBe('CUSTOM_3');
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
        expect(classUsage(draft, 'FERRO_DECK')).toEqual({ side: 0, bottom: 2, rules: 1 });
        expect(usageText(classUsage(draft, 'FERRO_DECK'))).toBe('部材の指定: 側面 0 件・底面 2 件／決まり: 1 件');
        expect(removalBlockedReason(draft, 'FERRO_DECK')).toContain('使われている間は消せません');
        expect(removeClass(draft, 'FERRO_DECK')).toBe(draft);

        // 決まりを外しても、部材の指定が残っていれば消せない
        const noRule = removeRule(draft, 'r1');
        expect(classUsage(noRule, 'FERRO_DECK')).toEqual({ side: 0, bottom: 2, rules: 0 });
        expect(removeClass(noRule, 'FERRO_DECK')).toBe(noRule);

        // 足したばかりの区分は、編集中の決まりが指している間だけ消せない
        const fresh = addRule(addPreset(draftFromResponse(response()), FLAT_DECK));
        expect(classUsage(fresh, 'FLAT_DECK')).toEqual({ side: 0, bottom: 0, rules: 1 });
        expect(removeClass(fresh, 'FLAT_DECK')).toBe(fresh);
        const freed = removeRule(fresh, 'r1');
        expect(removalBlockedReason(freed, 'FLAT_DECK')).toBeNull();
        expect(usageText(classUsage(freed, 'FLAT_DECK'))).toBe('まだ使われていません');
        expect(removeClass(freed, 'FLAT_DECK').classes.map(item => item.code)).toEqual(['NORMAL', 'EXPOSED']);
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
