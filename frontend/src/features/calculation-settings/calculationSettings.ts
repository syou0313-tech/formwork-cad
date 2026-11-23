/**
 * 積算の設定（2026-11-11）の選択肢・説明・保存する内容の唯一の置き場。
 *
 * 計算方法は公共建築数量積算基準で決める。ここで選べるのは、基準に定めの無い向き・
 * 建物の条件で変わる扱い・条文の読みが分かれる点だけで、既定は必ず基準どおり
 * （AGENTS.md「イレギュラーは選択肢としてソフトが選択出来る様に」2026-11-11 翔さん）。
 *
 * 今の値と既定はサーバー（積算準備の calculation_settings）が返す。積算と同じ関数で
 * 決めた値なので、画面で既定を推し量らない。サーバーが返さない時（古いサーバー・取得の失敗）
 * だけ、案件の settings と下の fallbackDefault で補う。
 */
import type {
    CalculationSettingKey, CalculationSettingValues, CalculationSettingsReport,
} from '@/services/api';

export type CalculationSettingValue = CalculationSettingValues[CalculationSettingKey];

export interface CalculationSettingChoice {
    value: CalculationSettingValue;
    /** 選ぶ時の文言 */
    label: string;
    /** 積算準備などに並べる短い文言 */
    short: string;
}

export interface CalculationSettingDefinition {
    key: CalculationSettingKey;
    title: string;
    /** 1 行の説明（何が変わるか） */
    explanation: string;
    /** 基準の箇所 */
    reference: string;
    choices: CalculationSettingChoice[];
    /** サーバーが既定を返さない時だけ使う。基準どおりの扱い */
    fallbackDefault: CalculationSettingValue;
}

export const CALCULATION_SETTINGS: CalculationSettingDefinition[] = [
    {
        key: 'structure_type',
        title: '構造の種類',
        explanation: '壁式構造では、壁を先に計り、梁と床板は壁の面までを計ります。壁と床板の接続部は面積によらず差し引きます',
        reference: '基準 第4編第1章第2節・通則(2)2)',
        choices: [
            { value: 'rahmen', label: 'ラーメン構造（柱・梁で支える）', short: 'ラーメン構造' },
            { value: 'wall', label: '壁式構造（壁で支える）', short: '壁式構造' },
        ],
        fallbackDefault: 'rahmen',
    },
    {
        key: 'same_type_order',
        title: '同じ種類の部材が交わる所',
        explanation: '壁・床板・梁が交わる部分は、先に計る部材に含めます',
        reference: '基準 第4編第2章第2節 4)',
        choices: [
            { value: 'ew_first', label: '東西方向の部材を先に計る', short: '東西方向が先' },
            { value: 'ns_first', label: '南北方向の部材を先に計る', short: '南北方向が先' },
        ],
        fallbackDefault: 'ew_first',
    },
    {
        key: 'foundation_beam_column',
        title: '基礎梁と柱の取り合い',
        explanation: '基準は基礎梁を『柱間の内法』、基礎柱を『基礎梁上面まで』と定めています',
        reference: '第4編第1章第2節',
        choices: [
            { value: 'column_through', label: '柱を通す（基礎梁は柱の面から面まで）', short: '柱を通す' },
            { value: 'beam_through', label: '基礎梁を通す（柱を基礎梁で切る）', short: '基礎梁を通す' },
        ],
        fallbackDefault: 'column_through',
    },
    {
        key: 'cross_floor_contacts',
        title: '別の階に登録した部材との重なり・接続',
        explanation: '高さの違う階の部材どうしの重なりと接続を差し引きます。高さが同じ階どうしは判定しません',
        reference: '基準に階で区切る定めはありません',
        choices: [
            { value: true, label: '判定する', short: '判定する' },
            { value: false, label: '判定しない（階ごとに独立）', short: '判定しない' },
        ],
        fallbackDefault: true,
    },
    {
        key: 'lowest_column_bottom',
        title: '最下階の柱と基礎柱',
        explanation: '最下階の柱（一番下の階の柱）は、階の床からでなく基礎梁の上面から数えます。'
            + '基礎柱（基礎梁の高さの中の柱）は、独立基礎の上面（無ければ基礎梁の下端）まで数えます',
        reference: '基準 第4編第1章第2節(2)',
        choices: [
            { value: 'standard', label: '基準どおり（最下階の柱は基礎梁上面から・基礎柱も数える）', short: '基準どおり' },
            { value: 'beam_top', label: '最下階の柱は基礎梁上面から・基礎柱は数えない', short: '基礎柱は数えない' },
            { value: 'floor', label: '柱は階の床から（基礎梁上面から延ばさない）', short: '階の床から' },
        ],
        fallbackDefault: 'standard',
    },
    {
        key: 'slab_beam_contact',
        title: '土間が接する基礎梁の側面',
        explanation: '土間を基礎梁と同時か先に打つなら、土間が接する基礎梁の側面は接続部なので型枠を数えません。'
            + '土間を基礎梁の後に打つ（後打ち）なら、その面にも型枠が要るので数えます',
        reference: '基準 第4編第2章第2節 1(2)2)（梁と床板の接続部）',
        choices: [
            { value: 'deduct', label: '引く（土間は基礎梁と同時か先に打つ）', short: '引く' },
            { value: 'keep', label: '引かない（土間は基礎梁の後に打つ・後打ち）', short: '引かない（後打ち）' },
        ],
        fallbackDefault: 'deduct',
    },
];

export interface CalculationSettingState {
    /** 今の扱い。選択肢に無い値がサーバーから来た時もそのまま持つ（勝手に既定へ読み替えない） */
    value: CalculationSettingValue;
    default: CalculationSettingValue;
}

export type CalculationSettingsState = Record<CalculationSettingKey, CalculationSettingState>;

/** 選択肢のどれかか */
export function isChoice(definition: CalculationSettingDefinition, value: unknown): value is CalculationSettingValue {
    return definition.choices.some(choice => choice.value === value);
}

/**
 * 画面に出す今の扱いと既定。サーバーの値を優先し、無い時だけ案件の settings を読む。
 * settings の読み方はサーバーの resolve_* と同じ（未設定・選択肢に無い値は既定）
 */
export function resolveCalculationSettings(
    report: CalculationSettingsReport | undefined,
    raw: Record<string, unknown> | undefined,
): CalculationSettingsState {
    const state = {} as CalculationSettingsState;
    for (const definition of CALCULATION_SETTINGS) {
        const fromServer = report?.[definition.key] as { value?: unknown; default?: unknown } | undefined;
        const serverDefault = fromServer?.default;
        const fallback: CalculationSettingValue = isChoice(definition, serverDefault)
            ? serverDefault : definition.fallbackDefault;
        const serverValue = fromServer?.value;
        let value: CalculationSettingValue;
        if (serverValue !== undefined && serverValue !== null) {
            value = serverValue as CalculationSettingValue;
        } else {
            const stored = raw?.[definition.key];
            value = isChoice(definition, stored) ? stored : fallback;
        }
        state[definition.key] = { value, default: fallback };
    }
    return state;
}

export type CalculationSettingsDraft = Partial<Record<CalculationSettingKey, CalculationSettingValue>>;

/** 保存する内容。今の値と違うキーだけ送る（浅い上書きなので、他のキーには触れない） */
export function changedSettings(
    state: CalculationSettingsState, draft: CalculationSettingsDraft,
): CalculationSettingsDraft {
    const payload: CalculationSettingsDraft = {};
    for (const definition of CALCULATION_SETTINGS) {
        const next = draft[definition.key];
        if (next !== undefined && next !== state[definition.key].value) {
            (payload as Record<string, CalculationSettingValue>)[definition.key] = next;
        }
    }
    return payload;
}

/**
 * 「既定に戻す」で送る内容。null を送ったキーはサーバーが既定に戻す。
 * 既定と違う扱いのキーと、settings に値が書かれているキー（既定と同じ値でも）を戻す
 * ＝戻した後は既定に従う（基準の既定が変わればそれに付いていく）
 */
export function resetSettings(
    state: CalculationSettingsState, raw: Record<string, unknown> | undefined,
): Partial<Record<CalculationSettingKey, null>> {
    const payload: Partial<Record<CalculationSettingKey, null>> = {};
    for (const definition of CALCULATION_SETTINGS) {
        const stored = raw?.[definition.key];
        const { value, default: fallback } = state[definition.key];
        if (value !== fallback || (stored !== undefined && stored !== null)) payload[definition.key] = null;
    }
    return payload;
}

/** 選択肢の文言。選択肢に無い値は値そのものを見せる（隠さない） */
export function choiceText(definition: CalculationSettingDefinition, value: unknown, kind: 'label' | 'short' = 'label'): string {
    const choice = definition.choices.find(candidate => candidate.value === value);
    if (choice) return choice[kind];
    return `この画面に無い値（${String(value)}）`;
}

/** 既定（基準どおり）と違う扱いで計算する設定 */
export function settingsDifferentFromDefault(state: CalculationSettingsState): CalculationSettingDefinition[] {
    return CALCULATION_SETTINGS.filter(definition => state[definition.key].value !== state[definition.key].default);
}
