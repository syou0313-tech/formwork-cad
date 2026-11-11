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
 * 最初からある区分は送らない）と、使われている区分を画面で消させないことだけ。
 */
import { MEMBER_TYPE_LABELS, memberTypeLabel } from '@/constants/memberTypes';
import type {
    FaceClassDefinition, FaceClassFace, FaceClassRule, FaceClassSuggestion, FaceClassesBody,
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
const CUSTOM_CODE = /^CUSTOM_(\d{1,9})$/;
const CUSTOM_NAME = '新しい区分';
const RULE_ID = /^r(\d{1,9})$/;
/** 1 行の説明に並べる符号の数。これを超えた分は「ほか N 件」にまとめる（数は帳票の前書きと同じ 8 個） */
const SUMMARY_NAME_LIMIT = 8;

/** 編集中の区分。使われ方の数は保存済みの値（足したばかりの区分は 0） */
export interface ClassDraft extends FaceClassDefinition {
    builtin: boolean;
    /** 側面の区分・底面の区分でこの区分を選んでいる部材の数（サーバーが数えた値） */
    members: { side: number; bottom: number };
}

/** 編集中の決まり。条件は「空＝すべて」で持ち、送る時に空の条件を落とす */
export interface RuleDraft {
    id: string;
    face: FaceClassFace;
    classCode: string;
    /** 階の ID。空＝すべての階 */
    floors: string[];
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

function ruleToDraft(rule: FaceClassRule): RuleDraft {
    return {
        id: rule.id,
        face: rule.face,
        classCode: rule.class,
        floors: [...(rule.floors ?? [])],
        types: [...(rule.types ?? [])],
        namesText: (rule.names ?? []).join(', '),
        gridX: gridPair(rule.grid?.x),
        gridY: gridPair(rule.grid?.y),
        ...(rule.note ? { note: rule.note } : {}),
    };
}

/** サーバーの応答から、編集を始める内容を作る */
export function draftFromResponse(data: Pick<FaceClassesResponse, 'classes' | 'rules'>): FaceClassesDraft {
    return {
        classes: (data.classes ?? []).map(item => ({
            code: item.code,
            name: item.name,
            total: item.total,
            builtin: item.builtin,
            members: { side: item.members?.side ?? 0, bottom: item.members?.bottom ?? 0 },
        })),
        rules: (data.rules ?? []).map(ruleToDraft),
    };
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

/** 送る形の決まり。指定しなかった条件（空）はキーごと落とす（サーバーは空の一覧を受けない） */
export function ruleFromDraft(rule: RuleDraft): FaceClassRule {
    const names = parseNames(rule.namesText);
    const grid = {
        ...(rule.gridX ? { x: rule.gridX } : {}),
        ...(rule.gridY ? { y: rule.gridY } : {}),
    };
    return {
        id: rule.id,
        face: rule.face,
        class: rule.classCode,
        ...(rule.floors.length > 0 ? { floors: [...rule.floors] } : {}),
        ...(rule.types.length > 0 ? { types: [...rule.types] } : {}),
        ...(names.length > 0 ? { names } : {}),
        ...(rule.gridX || rule.gridY ? { grid } : {}),
        ...(rule.note ? { note: rule.note } : {}),
    };
}

/** 保存する内容。最初からある 2 つ（普通型枠・打放型枠）は送らない */
export function buildPayload(draft: FaceClassesDraft): FaceClassesBody {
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

// ============================================================
// 区分の一覧
// ============================================================

function newClass(definition: FaceClassDefinition): ClassDraft {
    return {
        code: definition.code, name: definition.name, total: definition.total,
        builtin: false, members: { side: 0, bottom: 0 },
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

/**
 * 自由な名前の区分を足す。コードは CUSTOM_1・CUSTOM_2…と自動で振る。
 * 番号は今ある中の最大の次（消した番号を詰めて使わない）。単価のキーに区分のコードが入るので、
 * 消した区分のコードを別の区分がすぐ引き継ぐと、前の区分の単価がそのまま当たってしまう。
 * reservedCodes は、保存済みでこの編集の中で消した区分のコード（同じ編集の中では使い回さない）
 */
export function addCustomClass(draft: FaceClassesDraft, reservedCodes: Iterable<string> = []): FaceClassesDraft {
    const codes = new Set<string>([...draft.classes.map(item => item.code), ...reservedCodes]);
    const names = new Set(draft.classes.map(item => item.name.trim()));
    let number = 1;
    codes.forEach(code => {
        const match = CUSTOM_CODE.exec(code);
        if (match) number = Math.max(number, Number(match[1]) + 1);
    });
    while (codes.has(`CUSTOM_${number}`) || names.has(`${CUSTOM_NAME} ${number}`)) number += 1;
    return {
        ...draft,
        classes: [...draft.classes, newClass({
            code: `CUSTOM_${number}`, name: `${CUSTOM_NAME} ${number}`, total: 'conventional',
        })],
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
    /** 編集中の決まりのうち、この区分を指すものの数 */
    rules: number;
}

/** 区分の使われ方。部材の指定は保存済みの数、決まりは編集中の数 */
export function classUsage(draft: FaceClassesDraft, code: string): ClassUsage {
    const item = draft.classes.find(candidate => candidate.code === code);
    return {
        side: item?.members.side ?? 0,
        bottom: item?.members.bottom ?? 0,
        rules: draft.rules.filter(rule => rule.classCode === code).length,
    };
}

export function usageText(usage: ClassUsage): string {
    if (usage.side + usage.bottom + usage.rules === 0) return 'まだ使われていません';
    return `部材の指定: 側面 ${usage.side} 件・底面 ${usage.bottom} 件／決まり: ${usage.rules} 件`;
}

/** 消せない理由。消せる時は null */
export function removalBlockedReason(draft: FaceClassesDraft, code: string): string | null {
    const item = draft.classes.find(candidate => candidate.code === code);
    if (!item) return null;
    if (item.builtin) return '最初からある区分は消せません';
    const usage = classUsage(draft, code);
    return usage.side + usage.bottom + usage.rules > 0
        ? '使われている間は消せません。先に、この区分を指す部材の指定と決まりを外してください'
        : null;
}

/** 区分を一覧から消す。最初からある区分と、使われている区分は消さない（そのまま返す） */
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

export function updateRule(
    draft: FaceClassesDraft, id: string, patch: Partial<Omit<RuleDraft, 'id'>>,
): FaceClassesDraft {
    return { ...draft, rules: draft.rules.map(rule => (rule.id === id ? { ...rule, ...patch } : rule)) };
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
