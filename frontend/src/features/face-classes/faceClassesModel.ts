/**
 * 型枠の区分と範囲（2026-11-11）の、編集中の内容の持ち方と、保存する内容の作り方。
 * 画面にも通信にも依存しない純関数だけを置く。
 *
 * 区分は面積を変えない。採用済みの面積を、内訳のどの行へ入れるかだけを決める。
 * 効く順（サーバーの services/face_classes.py と同じ）:
 *   側面: 部材ごとの指定（仕上げの「打放」も部材ごとの指定として扱う）＞ 決まり ＞ 普通型枠
 *   底面: 部材ごとの指定 ＞ 決まり ＞ 側面と同じ
 * 決まりは上から順に見て、最初に当てはまったものを使う＝並び順に意味がある。
 *
 * 検査の正はサーバー（PUT /api/projects/{id}/face-classes が 422 と日本語の理由を返す）。
 * ここが受け持つのは、送る形を崩さないこと（空の条件は送らない・通り芯の範囲は 2 本そろえる・
 * 最初からある区分は送らない）と、使われている区分を画面で消させないこと、
 * 削除された階だけを指していた決まりを、黙って「すべての階」に広げないこと。
 */
import { MEMBER_TYPE_LABELS, memberTypeLabel } from '@/constants/memberTypes';
import type {
    FaceClassDefinition, FaceClassFace, FaceClassRule, FaceClassRuleEffect, FaceClassSuggestion, FaceClassesBody,
    FaceClassesResponse, TotalKind,
} from '@/services/api';

export const TOTAL_KIND_LABELS: Record<TotalKind, string> = {
    conventional: '在来型枠の合計に入れる',
    separate: '別の行にする',
};
export const TOTAL_KINDS: TotalKind[] = ['conventional', 'separate'];

export const FACE_LABELS: Record<FaceClassFace, string> = { side: '側面', bottom: '底面' };
export const FACES: FaceClassFace[] = ['side', 'bottom'];

/** 部材ごとの指定の、最初の選択肢（指定を外す） */
export const NO_MEMBER_CLASS_LABEL = '指定なし（決まり・既定に従う）';

const EXPOSED_CLASS = 'EXPOSED';
/** 区分のコードの形（サーバーの検査と同じ。単価のキーの一部になる） */
export const CLASS_CODE_PATTERN = /^[A-Z][A-Z0-9_]{1,31}$/;
const CUSTOM_PREFIX = 'CUSTOM_';
// 足した区分のコードに使う 32 文字（数字と英大文字。読み違えやすい I・L・O・U は使わない）。
// 乱数 1 バイトの下 5 ビットで 1 文字を選ぶので、どの文字も同じ確からしさで出る
const CUSTOM_CODE_ALPHABET = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';
const CUSTOM_CODE_LENGTH = 8;
// 重ならないコードが出るまで引き直す回数（8 文字は約 1 兆通り。引き直しはまず起きない）
const CUSTOM_CODE_ATTEMPTS = 20;
const CUSTOM_NAME = '新しい区分';
const RULE_ID = /^r(\d{1,9})$/;
/** 1 行の説明に並べる符号の数。これを超えた分は「ほか N 件」にまとめる（数は帳票の前書きと同じ 8 個） */
const SUMMARY_NAME_LIMIT = 8;

/** 編集中の区分。使われ方の数は保存済みの値（足したばかりの区分は 0） */
export interface ClassDraft extends FaceClassDefinition {
    builtin: boolean;
    /** 側面の区分・底面の区分でこの区分を選んでいる部材の数（サーバーが数えた値）。
     *  trashed は、外した（復元できる）部材が選んでいる数（side・bottom には入っていない） */
    members: { side: number; bottom: number; trashed: number };
}

/** 編集中の決まり。条件は「空＝すべて」で持ち、送る時に空の条件を落とす */
export interface RuleDraft {
    id: string;
    face: FaceClassFace;
    classCode: string;
    /** 階の ID。空＝すべての階（lostFloors がある間は「まだ選び直していない」） */
    floors: string[];
    /**
     * 読み込んだ時に、選んでいた階がすべて案件から無くなっていた決まりの、元の階の ID。
     * これがある間は、階を選ぶか「すべて」を選ぶまで保存させない（黙って「すべての階」に広げない）。
     * 階を選び直すと消える
     */
    lostFloors?: string[];
    /** 部材の種類のコード。空＝すべての種類 */
    types: string[];
    /** 符号。打っている途中の文字をそのまま持つ（区切りはカンマ・読点）。空＝すべての符号 */
    namesText: string;
    /** 通り芯の範囲（ここから・ここまで）。null＝指定なし */
    gridX: [string, string] | null;
    gridY: [string, string] | null;
    /** 画面では変えない。保存済みの値をそのまま送り返す */
    note?: string;
}

export interface FaceClassesDraft {
    classes: ClassDraft[];
    rules: RuleDraft[];
}

export const EMPTY_DRAFT: FaceClassesDraft = { classes: [], rules: [] };

function gridPair(value: unknown): [string, string] | null {
    if (!Array.isArray(value) || value.length !== 2) return null;
    const [from, to] = value;
    return typeof from === 'string' && typeof to === 'string' && from && to ? [from, to] : null;
}

/** knownFloors があれば、案件にもう無い階の ID を外す（階を消した後も、決まりには ID が残っている） */
function ruleToDraft(rule: FaceClassRule, knownFloors: Set<string> | null): RuleDraft {
    const savedFloors = [...(rule.floors ?? [])];
    const floors = knownFloors ? savedFloors.filter(id => knownFloors.has(id)) : savedFloors;
    return {
        id: rule.id,
        face: rule.face,
        classCode: rule.class,
        floors,
        ...(savedFloors.length > 0 && floors.length === 0 ? { lostFloors: savedFloors } : {}),
        types: [...(rule.types ?? [])],
        namesText: (rule.names ?? []).join(', '),
        gridX: gridPair(rule.grid?.x),
        gridY: gridPair(rule.grid?.y),
        ...(rule.note ? { note: rule.note } : {}),
    };
}

/**
 * サーバーの応答から、編集を始める内容を作る。
 * 応答に階の一覧（floors）があれば、決まりの階から、案件にもう無い階の ID を外す
 * （残したまま保存するとサーバーに断られる）。外した結果、階が 1 つも残らない決まりには lostFloors を付ける
 */
export function draftFromResponse(
    data: Pick<FaceClassesResponse, 'classes' | 'rules'> & Partial<Pick<FaceClassesResponse, 'floors'>>,
): FaceClassesDraft {
    const knownFloors = Array.isArray(data.floors) ? new Set(data.floors.map(floor => floor.id)) : null;
    return {
        classes: (data.classes ?? []).map(item => ({
            code: item.code,
            name: item.name,
            total: item.total,
            builtin: item.builtin,
            members: {
                side: item.members?.side ?? 0, bottom: item.members?.bottom ?? 0, trashed: item.members?.trashed ?? 0,
            },
        })),
        rules: (data.rules ?? []).map(rule => ruleToDraft(rule, knownFloors)),
    };
}

/** 選んでいた階がすべて削除されていて、まだ選び直していない決まりか */
export function floorsLost(rule: RuleDraft): boolean {
    return rule.floors.length === 0 && (rule.lostFloors?.length ?? 0) > 0;
}

/** 符号の欄の文字を、符号の一覧にする（カンマ・読点・改行で区切る。前後の空白と重なりは落とす） */
export function parseNames(text: string): string[] {
    const names: string[] = [];
    for (const part of text.split(/[,，、\n]/)) {
        const name = part.trim();
        if (name && !names.includes(name)) names.push(name);
    }
    return names;
}

/**
 * 送る形の決まり。指定しなかった条件（空）はキーごと落とす（サーバーは空の一覧を受けない）。
 * 階を選び直していない決まり（lostFloors）は、元の階の ID のまま出す: 階の条件を落とすと「すべての階」に
 * 広がってしまう。元の ID のままならサーバーが断る（画面も saveBlockedReason で先に止める）
 */
export function ruleFromDraft(rule: RuleDraft): FaceClassRule {
    const names = parseNames(rule.namesText);
    const grid = {
        ...(rule.gridX ? { x: rule.gridX } : {}),
        ...(rule.gridY ? { y: rule.gridY } : {}),
    };
    const floors = floorsLost(rule) ? rule.lostFloors ?? [] : rule.floors;
    return {
        id: rule.id,
        face: rule.face,
        class: rule.classCode,
        ...(floors.length > 0 ? { floors: [...floors] } : {}),
        ...(rule.types.length > 0 ? { types: [...rule.types] } : {}),
        ...(names.length > 0 ? { names } : {}),
        ...(rule.gridX || rule.gridY ? { grid } : {}),
        ...(rule.note ? { note: rule.note } : {}),
    };
}

/** 保存する内容（一覧と決まり）。最初からある 2 つ（普通型枠・打放型枠）は送らない。
 *  送る時は、これに読んだ時点の版（expected_revision）を添える */
export function buildPayload(draft: FaceClassesDraft): Pick<FaceClassesBody, 'classes' | 'rules'> {
    return {
        classes: draft.classes
            .filter(item => !item.builtin)
            .map(item => ({ code: item.code, name: item.name.trim(), total: item.total })),
        rules: draft.rules.map(ruleFromDraft),
    };
}

/** 保存済みの内容と、送る内容が違うか（並び順の違いも変更に数える） */
export function hasUnsavedChanges(saved: FaceClassesDraft, draft: FaceClassesDraft): boolean {
    return JSON.stringify(buildPayload(saved)) !== JSON.stringify(buildPayload(draft));
}

/**
 * 保存を止める理由。止めなくてよければ null。
 * 選んでいた階がすべて削除された決まりは、階を選ぶか「すべて」を選ぶまで保存させない
 */
export function saveBlockedReason(draft: FaceClassesDraft): string | null {
    const lost = draft.rules
        .map((rule, index) => (floorsLost(rule) ? `決まり ${index + 1}` : null))
        .filter((label): label is string => label !== null);
    if (lost.length === 0) return null;
    return `${lost.join('・')} の階は削除されています。階を選ぶか「すべて」を選んでから保存してください`;
}

// ============================================================
// 区分の一覧
// ============================================================

function newClass(definition: FaceClassDefinition): ClassDraft {
    return {
        code: definition.code, name: definition.name, total: definition.total,
        builtin: false, members: { side: 0, bottom: 0, trashed: 0 },
    };
}

/** よく使う区分のうち、編集中の一覧にまだ無いもの */
export function availablePresets(presets: FaceClassDefinition[], draft: FaceClassesDraft): FaceClassDefinition[] {
    return presets.filter(preset => !draft.classes.some(item => item.code === preset.code));
}

/** よく使う区分を足す。同じコードが既にあれば何もしない */
export function addPreset(draft: FaceClassesDraft, preset: FaceClassDefinition): FaceClassesDraft {
    if (draft.classes.some(item => item.code === preset.code)) return draft;
    return { ...draft, classes: [...draft.classes, newClass(preset)] };
}

/** 足した区分のコード（CUSTOM_ ＋ 数字と英大文字 8 文字）を 1 つ作る。例: CUSTOM_3F9A1C2B */
function randomCustomCode(): string {
    const bytes = crypto.getRandomValues(new Uint8Array(CUSTOM_CODE_LENGTH));
    return CUSTOM_PREFIX + Array.from(bytes, byte => CUSTOM_CODE_ALPHABET[byte & 31]).join('');
}

/**
 * 自由な名前の区分を足す。コードは CUSTOM_ ＋ 乱数の 8 文字（数字と英大文字）で、今ある区分と重ならない。
 * 連番（CUSTOM_1・CUSTOM_2…）にしない: 単価のキーに区分のコードが入るので、消した区分のコードを後から足した
 * 別の区分が引き継ぐと、前の区分の単価がそのまま当たってしまう。連番は、消して保存した後に同じ番号がまた出る。
 * reservedCodes は、保存済みでこの編集の中で消した区分のコード（同じ編集の中でも使い回さない）。
 * 名前は「新しい区分 1」「新しい区分 2」…と、今ある名前と重ならない番号で付ける
 */
export function addCustomClass(draft: FaceClassesDraft, reservedCodes: Iterable<string> = []): FaceClassesDraft {
    const codes = new Set<string>([...draft.classes.map(item => item.code), ...reservedCodes]);
    let code: string | null = null;
    for (let attempt = 0; attempt < CUSTOM_CODE_ATTEMPTS && code === null; attempt += 1) {
        const candidate = randomCustomCode();
        if (!codes.has(candidate)) code = candidate;
    }
    // 引き直しても重なる時（乱数が同じ値を返し続ける時だけ）は、重なるコードの区分を作らない
    if (code === null) return draft;
    const names = new Set(draft.classes.map(item => item.name.trim()));
    let number = draft.classes.filter(item => item.code.startsWith(CUSTOM_PREFIX)).length + 1;
    while (names.has(`${CUSTOM_NAME} ${number}`)) number += 1;
    return {
        ...draft,
        classes: [...draft.classes, newClass({ code, name: `${CUSTOM_NAME} ${number}`, total: 'conventional' })],
    };
}

/** 足した区分の名前・合計の扱いを変える。最初からある区分は変えない */
export function updateClass(
    draft: FaceClassesDraft, code: string, patch: Partial<Pick<ClassDraft, 'name' | 'total'>>,
): FaceClassesDraft {
    return {
        ...draft,
        classes: draft.classes.map(item => (item.code === code && !item.builtin ? { ...item, ...patch } : item)),
    };
}

export interface ClassUsage {
    side: number;
    bottom: number;
    /** 外した（復元できる）部材が、側面の区分・底面の区分で選んでいる数 */
    trashed: number;
    /** 編集中の決まりのうち、この区分を指すものの数 */
    rules: number;
}

/** 区分の使われ方。部材の指定は保存済みの数、決まりは編集中の数 */
export function classUsage(draft: FaceClassesDraft, code: string): ClassUsage {
    const item = draft.classes.find(candidate => candidate.code === code);
    return {
        side: item?.members.side ?? 0,
        bottom: item?.members.bottom ?? 0,
        trashed: item?.members.trashed ?? 0,
        rules: draft.rules.filter(rule => rule.classCode === code).length,
    };
}

export function usageText(usage: ClassUsage): string {
    if (usage.side + usage.bottom + usage.rules + usage.trashed === 0) return 'まだ使われていません';
    const trashed = usage.trashed > 0 ? `／外した部材 ${usage.trashed} 件` : '';
    return `部材の指定: 側面 ${usage.side} 件・底面 ${usage.bottom} 件／決まり: ${usage.rules} 件${trashed}`;
}

/** 消せない理由。消せる時は null */
export function removalBlockedReason(draft: FaceClassesDraft, code: string): string | null {
    const item = draft.classes.find(candidate => candidate.code === code);
    if (!item) return null;
    if (item.builtin) return '最初からある区分は消せません';
    const usage = classUsage(draft, code);
    // 外した部材は復元できる。使っている区分を消すと、復元した時に一覧に無い区分を指す部材ができる
    const trashed = usage.trashed > 0
        ? `外した部材（復元できる部材）${usage.trashed} 件が使っています。部材を復元して区分の指定を外すと消せます`
        : null;
    if (usage.side + usage.bottom + usage.rules > 0) {
        const inUse = '使われている間は消せません。先に、この区分を指す部材の指定と決まりを外してください';
        return trashed ? `${inUse}。${trashed}` : inUse;
    }
    return trashed;
}

/** 区分を一覧から消す。最初からある区分と、使われている区分（外した部材が使っている区分を含む）は消さない（そのまま返す） */
export function removeClass(draft: FaceClassesDraft, code: string): FaceClassesDraft {
    if (removalBlockedReason(draft, code) !== null) return draft;
    return { ...draft, classes: draft.classes.filter(item => item.code !== code) };
}

/** 区分の名前。一覧に無いコードはそのまま見せる（別の区分に読み替えない） */
export function classNameOf(classes: Array<{ code: string; name: string }>, code: string): string {
    return classes.find(item => item.code === code)?.name || code;
}

// ============================================================
// まとめて指定する決まり
// ============================================================

function nextRuleId(rules: Array<{ id: string }>): string {
    const ids = new Set(rules.map(rule => rule.id));
    let number = 1;
    ids.forEach(id => {
        const match = RULE_ID.exec(id);
        if (match) number = Math.max(number, Number(match[1]) + 1);
    });
    while (ids.has(`r${number}`)) number += 1;
    return `r${number}`;
}

/**
 * 決まりを足す（末尾＝いちばん弱い所）。面と区分は先に入れておく:
 * 足した区分があれば「底面 → いちばん新しく足した区分」、無ければ「側面 → 打放型枠」
 */
export function addRule(draft: FaceClassesDraft): FaceClassesDraft {
    const added = draft.classes.filter(item => !item.builtin);
    const target: Pick<RuleDraft, 'face' | 'classCode'> = added.length > 0
        ? { face: 'bottom', classCode: added[added.length - 1].code }
        : { face: 'side', classCode: EXPOSED_CLASS };
    return {
        ...draft,
        rules: [...draft.rules, {
            id: nextRuleId(draft.rules), ...target,
            floors: [], types: [], namesText: '', gridX: null, gridY: null,
        }],
    };
}

export function removeRule(draft: FaceClassesDraft, id: string): FaceClassesDraft {
    return { ...draft, rules: draft.rules.filter(rule => rule.id !== id) };
}

/** 決まりを 1 つ上（-1）・1 つ下（+1）へ動かす。端では何もしない */
export function moveRule(draft: FaceClassesDraft, id: string, direction: -1 | 1): FaceClassesDraft {
    const index = draft.rules.findIndex(rule => rule.id === id);
    const target = index + direction;
    if (index < 0 || target < 0 || target >= draft.rules.length) return draft;
    const rules = [...draft.rules];
    [rules[index], rules[target]] = [rules[target], rules[index]];
    return { ...draft, rules };
}

/** 画面から変えられる、決まりの項目 */
export type RulePatch = Partial<Omit<RuleDraft, 'id' | 'lostFloors'>>;

/** 決まりの条件を変える。階を選び直した時（「すべて」＝空を選んだ時を含む）は、削除された階の印（lostFloors）を外す */
export function updateRule(draft: FaceClassesDraft, id: string, patch: RulePatch): FaceClassesDraft {
    return {
        ...draft,
        rules: draft.rules.map(rule => {
            if (rule.id !== id) return rule;
            const next: RuleDraft = { ...rule, ...patch };
            if (patch.floors !== undefined) delete next.lostFloors;
            return next;
        }),
    };
}

/** 一覧の中の値を、入っていれば外し、無ければ足す（階・部材の種類の選択） */
export function toggleListValue(list: string[], value: string): string[] {
    return list.includes(value) ? list.filter(item => item !== value) : [...list, value];
}

/**
 * 通り芯の範囲の片方（0＝ここから・1＝ここまで）を選ぶ。
 * サーバーは 2 本そろった範囲だけを受けるので、片方だけの状態を作らない:
 * 初めて選んだ時はもう片方にも同じ通り芯を入れ、「指定なし」（空）を選んだ時はその方向の指定ごと外す
 */
export function withGridEnd(pair: [string, string] | null, end: 0 | 1, label: string): [string, string] | null {
    if (!label) return null;
    const next: [string, string] = pair ? [pair[0], pair[1]] : [label, label];
    next[end] = label;
    return next;
}

/** 部材の種類を、プロパティ欄の選択肢と同じ順に並べる（一覧に無い種類は後ろ） */
export function orderedMemberTypes(types: string[]): string[] {
    const order = Object.keys(MEMBER_TYPE_LABELS);
    const rank = (type: string) => {
        const index = order.indexOf(type);
        return index < 0 ? order.length : index;
    };
    return Array.from(new Set(types)).sort((a, b) => rank(a) - rank(b) || a.localeCompare(b));
}

// ============================================================
// 決まりの効き方（保存してある決まりについて、サーバーが数えた部材の数）
// ============================================================

/** 決まりの行に出す、効き方の知らせ */
export type RuleEffectNote =
    /** 保存してある決まりの数。undecided は、通り芯の範囲を判定できなかった部材の数 */
    | { kind: 'counts'; decides: number; undecided: number }
    /** この決まりで区分が決まる部材が 0 件（判定できなかった部材も 0 件）。条件に合う部材が無い時のほか、
     *  上の決まり・部材ごとの指定が先に当たっている時もこうなる（サーバーの数は「この決まりで決まる部材」の数） */
    | { kind: 'none' }
    /** 読み込んでから変えた・足した決まり。保存すると数が出る */
    | { kind: 'unsaved' };

/** 部材への当てはめ方を決める部分（面・階・部材の種類・符号・通り芯の範囲）。区分とメモは当てはめ方に関わらない */
function matchingPart(rule: RuleDraft): string {
    const { face, floors, types, names, grid } = ruleFromDraft(rule);
    return JSON.stringify([face, floors ?? null, types ?? null, names ?? null, grid ?? null]);
}

/**
 * 保存してある数（rule_effects）を、今もそのまま出せる決まりの id。
 * 出せるのは、その決まりが保存済みのままで、同じ面の上にある決まりの並びと条件も保存済みのままの時だけ。
 * 決まりは上から順に見て最初に当てはまったものを使うので、上の決まりを変える・足す・消す・並べ替えると、
 * 下の決まりで区分が決まる部材の数も変わり得る（面が違う決まりどうしは影響しない）
 */
export function rulesWithSavedEffect(saved: FaceClassesDraft, draft: FaceClassesDraft): Set<string> {
    const shown = new Set<string>();
    for (const face of FACES) {
        const before = saved.rules.filter(rule => rule.face === face);
        const now = draft.rules.filter(rule => rule.face === face);
        for (let index = 0; index < Math.min(before.length, now.length); index += 1) {
            if (now[index].id !== before[index].id || matchingPart(now[index]) !== matchingPart(before[index])) break;
            // 区分だけを変えた決まりは、その決まりの数だけを出さない（下の決まりの数は変わらない）
            if (JSON.stringify(ruleFromDraft(now[index])) === JSON.stringify(ruleFromDraft(before[index]))) {
                shown.add(now[index].id);
            }
        }
    }
    return shown;
}

/**
 * 決まり 1 つの効き方の知らせ。withSavedEffect は rulesWithSavedEffect の結果。
 * 保存済みのままなのに数が届いていない決まり（古い応答）には、何も出さない（null）
 */
export function ruleEffectNote(
    ruleId: string,
    withSavedEffect: Set<string>,
    effects: Record<string, FaceClassRuleEffect> | null | undefined,
): RuleEffectNote | null {
    if (!withSavedEffect.has(ruleId)) return { kind: 'unsaved' };
    const effect = effects?.[ruleId];
    if (!effect) return null;
    const decides = effect.decides ?? 0;
    const undecided = effect.undecided ?? 0;
    return decides === 0 && undecided === 0 ? { kind: 'none' } : { kind: 'counts', decides, undecided };
}

// ============================================================
// 断面リストの備考からの候補
// ============================================================

/**
 * 画面に出す候補。編集中の決まりが同じ面・同じ符号を持っていれば、その符号は候補から外す
 * （サーバーが保存済みの決まりに対してしているのと同じ扱い。採用した候補は消え、決まりを消せば戻る）
 */
export function visibleSuggestions(suggestions: FaceClassSuggestion[], rules: RuleDraft[]): FaceClassSuggestion[] {
    const covered = new Set<string>();
    for (const rule of rules) {
        for (const name of parseNames(rule.namesText)) covered.add(`${rule.face}:${name}`);
    }
    return suggestions
        .map(item => ({ ...item, names: item.names.filter(name => !covered.has(`${item.face}:${name}`)) }))
        .filter(item => item.names.length > 0);
}

/**
 * 候補を採用する。区分が一覧に無ければ足し、決まり（面・区分・符号・部材の種類）を末尾に足す。
 * 足せる区分が分からない候補は採用しない（区分の無い決まりだけを作らない）
 */
export function adoptSuggestion(
    draft: FaceClassesDraft,
    suggestion: FaceClassSuggestion,
    presetByCode: Record<string, FaceClassDefinition>,
): FaceClassesDraft {
    let classes = draft.classes;
    if (!classes.some(item => item.code === suggestion.class)) {
        const preset = presetByCode[suggestion.class];
        if (!preset) return draft;
        classes = [...classes, newClass(preset)];
    }
    return {
        ...draft,
        classes,
        rules: [...draft.rules, {
            id: nextRuleId(draft.rules),
            face: suggestion.face,
            classCode: suggestion.class,
            floors: [],
            types: suggestion.member_type ? [suggestion.member_type] : [],
            namesText: suggestion.names.join(', '),
            gridX: null,
            gridY: null,
        }],
    };
}

// ============================================================
// 1 行の説明
// ============================================================

export interface SummaryContext {
    classes: Array<{ code: string; name: string }>;
    floors: Array<{ id: string; name: string }>;
}

function namesText(names: string[]): string {
    const shown = names.slice(0, SUMMARY_NAME_LIMIT).join(', ');
    return names.length > SUMMARY_NAME_LIMIT ? `${shown} ほか ${names.length - SUMMARY_NAME_LIMIT} 件` : shown;
}

/** 通り芯の名前に方向の文字（X1・Y3 など）が入っていなければ、どちらの方向かを添える */
function gridText(axis: 'X' | 'Y', [from, to]: [string, string]): string {
    const named = [from, to].every(label => label.toUpperCase().startsWith(axis));
    return named ? `通り芯 ${from}〜${to}` : `通り芯 ${axis} 方向 ${from}〜${to}`;
}

/** 決まりの条件を、階 → 通り芯の範囲 → 部材の種類 → 符号 の順に並べる。条件が無ければ空 */
export function ruleConditions(rule: RuleDraft, floors: SummaryContext['floors']): string[] {
    const conditions: string[] = [];
    if (rule.floors.length > 0) {
        conditions.push(rule.floors
            .map(id => floors.find(floor => floor.id === id)?.name ?? '（無い階）').join(', '));
    } else if (floorsLost(rule)) {
        // 階を選び直すまでは「すべての階」と言わない
        conditions.push('（削除された階）');
    }
    if (rule.gridX) conditions.push(gridText('X', rule.gridX));
    if (rule.gridY) conditions.push(gridText('Y', rule.gridY));
    if (rule.types.length > 0) conditions.push(rule.types.map(memberTypeLabel).join(', '));
    const names = parseNames(rule.namesText);
    if (names.length > 0) conditions.push(namesText(names));
    return conditions;
}

/** 決まりの 1 行の説明。例: 「2F・通り芯 X1〜X5・スラブ・S15, S15A の底面 → フェローデッキ」 */
export function ruleSummary(rule: RuleDraft, context: SummaryContext): string {
    const conditions = ruleConditions(rule, context.floors);
    const target = conditions.length > 0 ? `${conditions.join('・')} の` : 'すべての部材の';
    return `${target}${FACE_LABELS[rule.face]} → ${classNameOf(context.classes, rule.classCode)}`;
}

/** 候補の 1 行の説明。区分の名前は、編集中の一覧 → よく使う区分 の順に引く */
export function suggestionSummary(
    suggestion: FaceClassSuggestion,
    classes: SummaryContext['classes'],
    presetByCode: Record<string, FaceClassDefinition> = {},
): string {
    const known = classes.some(item => item.code === suggestion.class);
    const className = known
        ? classNameOf(classes, suggestion.class)
        : presetByCode[suggestion.class]?.name ?? suggestion.class;
    const subject = [suggestion.member_type ? memberTypeLabel(suggestion.member_type) : '', namesText(suggestion.names)]
        .filter(Boolean).join('・');
    return `${subject} の${FACE_LABELS[suggestion.face]} → ${className}`;
}

// ============================================================
// 部材ごとの指定（プロパティ欄・一括編集）の選択肢
// ============================================================

export interface MemberClassChoice {
    code: string;
    label: string;
}

/**
 * 側面の区分・底面の区分の選択肢（「指定なし」の後ろに並べる分）。
 * 今の値が一覧に無い時（読み込みの途中・読み込みの失敗・消された区分）は、
 * 「指定なし」に見せずに、その値のまま選択肢に出す
 */
export function memberClassChoices(
    classes: Array<{ code: string; name: string }>,
    current: string | null | undefined,
    status: 'idle' | 'loading' | 'ready' | 'failed' = 'ready',
): MemberClassChoice[] {
    const choices = classes.map(item => ({ code: item.code, label: item.name }));
    if (current && !classes.some(item => item.code === current)) {
        const label = status === 'ready'
            ? `一覧に無い区分（${current}）`
            : status === 'failed' ? '区分の名前を読み込めませんでした' : '区分の名前を読み込んでいます…';
        choices.push({ code: current, label });
    }
    return choices;
}
