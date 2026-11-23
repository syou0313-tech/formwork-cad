/**
 * 壁の質問の画面の決め（C4・2026-11-21）。画面から切り離して試験する
 *
 * - 推奨の答え（軸組図の下書き）は読取の候補で、人が「推奨を受ける」と押すまで答えにも計算にも入れない
 * - 高さはサーバーと同じ範囲（0 より大きく 20,000mm 以下）・種類ごとに要る高さだけを送る（要らない高さを送ると 422）
 * - 1 回に送れる答えは 200 件まで（まとめて受ける時は分けて送る）
 */
import {
    WALL_ANSWERS_PER_REQUEST, type WallAnswerItem, type WallAnswerKind, type WallAnswerShape, type WallKoshiFrom,
    type WallQuestionRow, type WallQuestionState,
} from '@/services/api';

export const KIND_LABELS: Record<WallAnswerKind, string> = {
    full: '全高の壁', koshi: '腰壁', tare: '垂壁', koshi_tare: '腰壁と垂壁',
};
export const KIND_ORDER: WallAnswerKind[] = ['full', 'koshi', 'tare', 'koshi_tare'];
export const KOSHI_FROM_LABELS: Record<WallKoshiFrom, string> = { floor: 'その階の床（FL）から', bottom: '壁の下端から' };

export const STATE_LABELS: Record<WallQuestionState, string> = {
    unanswered: '未回答',
    will_build: '次の計算で壁を作る',
    built: '答えから壁を作った',
    ask: '答えから作れない',
    covered: '既にある壁が覆う',
    unmatched: '今の図面にこの区間が無い',
    stale: '図面の読み直し待ち',
    held: '作った壁を人が直した',
};
/** 人の目が要る状態（未回答・作れない・図面に無い・読み直し待ち） */
export const NEEDS_LOOK: ReadonlySet<WallQuestionState> = new Set(['unanswered', 'ask', 'unmatched', 'stale']);

export const SOURCE_LABELS: Record<WallQuestionRow['sources'][number], string> = {
    band: '伏図', elevation: '軸組図', answer: '答え',
};

/** サーバーの範囲（wall_answers.MAX_HEIGHT_MM・MAX_THICKNESS_MM・MAX_REASON） */
export const MAX_HEIGHT_MM = 20000;
export const MAX_THICKNESS_MM = 3000;
export const MAX_REASON = 500;
/** 一部だけの壁の長さ・端からの空きの上限（wall_answers.MAX_LENGTH_MM） */
export const MAX_LENGTH_MM = 100000;
export const PART_WITHOUT_LENGTH = 'どちらの端から・端からの空きは、壁の長さと一緒に入れてください';
/** 種類ごとに要る高さ（サーバーの wall_answers.NEEDS） */
export const NEEDS: Record<WallAnswerKind, Array<'koshi_mm' | 'tare_mm'>> = {
    full: [], koshi: ['koshi_mm'], tare: ['tare_mm'], koshi_tare: ['koshi_mm', 'tare_mm'],
};

export const SAVED_STALE = (count: number) =>
    `${count} 区間の答えを保存しました。要再計算です（再計算すると壁の数量に効きます）`;
export const REMOVED_STALE = '答えを外しました。要再計算です（再計算すると、答えから作った壁が消えます）';
export const NOTHING_CHANGED = '答えは前と同じでした（何も変えていません）';

function mm(value: number | null | undefined): string {
    return value === null || value === undefined ? '?' : `${Math.round(value).toLocaleString('ja-JP')}mm`;
}

/** 答え（推奨・人の答え）を 1 行の言葉にする。例「腰壁 650mm（その階の床（FL）から）」 */
export function shapeText(shape: WallAnswerShape | null | undefined): string {
    if (!shape) return '';
    const label = KIND_LABELS[shape.kind] ?? shape.kind;
    const koshi = NEEDS[shape.kind]?.includes('koshi_mm')
        ? `腰壁 ${mm(shape.koshi_mm)}（${KOSHI_FROM_LABELS[shape.koshi_from ?? 'floor']}）` : '';
    const tare = NEEDS[shape.kind]?.includes('tare_mm') ? `垂壁 ${mm(shape.tare_mm)}` : '';
    const thickness = shape.thickness_mm ? `厚さ ${mm(shape.thickness_mm)}` : '';
    const heights = [koshi, tare, thickness, partText(shape)].filter(Boolean).join('・');
    return heights ? `${label}（${heights}）` : label;
}

/** 区間の名前。例「2F Y1 通り X1〜X2」 */
export function sectionText(row: Pick<WallQuestionRow, 'floor_name' | 'line' | 'start' | 'end'>): string {
    return `${row.floor_name ?? '階不明'} ${row.line} 通り ${row.start}〜${row.end}`;
}

/** 推奨を受ける答え（推奨の形をそのまま・理由は「軸組図の下書きを受けた」） */
export function acceptItem(row: WallQuestionRow): WallAnswerItem | null {
    if (!row.recommended) return null;
    return { ...base(row), ...shapeFields(row.recommended), reason: '軸組図の下書き（推奨の答え）を受けた' };
}

/** 答えを外す */
export function removeItem(row: WallQuestionRow): WallAnswerItem {
    return { ...base(row), kind: null };
}

/** 一部だけの壁の範囲の言葉。例「一部だけ 長さ 3,701mm〈X2 の端から〉」 */
function partText(shape: WallAnswerShape): string {
    if (shape.length_mm === null || shape.length_mm === undefined) return '';
    const offset = shape.offset_mm ? ` ${mm(shape.offset_mm)} 空けて` : '';
    const from = shape.range_from ? `〈${shape.range_from} の端から${offset}〉` : '';
    return `一部だけ 長さ ${mm(shape.length_mm)}${from}`;
}

/** 一部だけの壁の範囲の欄（あれば送る・落とすと区間いっぱいの壁になる・2026-11-23 第 83 回） */
type WallPart = Pick<WallAnswerItem, 'length_mm' | 'range_from' | 'offset_mm'>;

function partFields(shape: WallAnswerShape | null | undefined): WallPart {
    if (!shape || shape.length_mm === null || shape.length_mm === undefined) return {};
    return {
        length_mm: shape.length_mm,
        ...(shape.range_from ? { range_from: shape.range_from } : {}),
        ...(shape.offset_mm !== null && shape.offset_mm !== undefined ? { offset_mm: shape.offset_mm } : {}),
    };
}

function base(row: WallQuestionRow) {
    return { floor_id: row.floor_id, line: row.line, start: row.start, end: row.end };
}

function shapeFields(shape: WallAnswerShape): Pick<WallAnswerItem, 'kind' | 'koshi_mm' | 'tare_mm' | 'koshi_from'> & WallPart {
    const needs = NEEDS[shape.kind];
    return {
        kind: shape.kind,
        ...(needs.includes('koshi_mm') ? { koshi_mm: shape.koshi_mm ?? null, koshi_from: shape.koshi_from ?? 'floor' } : {}),
        ...(needs.includes('tare_mm') ? { tare_mm: shape.tare_mm ?? null } : {}),
        ...partFields(shape),
    };
}

/** 直して答える時の入力（文字のまま持つ） */
export interface WallAnswerDraft {
    kind: WallAnswerKind;
    koshiMm: string;
    tareMm: string;
    koshiFrom: WallKoshiFrom;
    /** 壁の厚さ（任意・空なら答えない） */
    thicknessMm: string;
    reason: string;
    /** 一部だけの壁の長さ（空なら区間いっぱい）・測る端（空なら柱の面のある端）・端からの空き（空なら 0）。
     *  初期値は答え → 推奨から引き継ぐ（落とすと区間いっぱいの壁になる・2026-11-23 第 83〜84 回） */
    lengthMm: string;
    rangeFrom: string;
    offsetMm: string;
}

/** 入力の初期値: 人の答え → 推奨 → 全高の順 */
export function initialDraft(row: WallQuestionRow): WallAnswerDraft {
    const shape = row.answer ?? row.recommended;
    const text = (value: number | null | undefined) => (value === null || value === undefined ? '' : String(value));
    return {
        kind: shape?.kind ?? 'full',
        koshiMm: text(shape?.koshi_mm),
        tareMm: text(shape?.tare_mm),
        koshiFrom: shape?.koshi_from ?? 'floor',
        thicknessMm: text(row.answer?.thickness_mm),
        reason: row.answer?.reason ?? '',
        lengthMm: text(shape?.length_mm),
        rangeFrom: shape?.length_mm === null || shape?.length_mm === undefined ? '' : shape?.range_from ?? '',
        offsetMm: shape?.length_mm === null || shape?.length_mm === undefined ? '' : text(shape?.offset_mm),
    };
}

/** 入力を確かめて送る形にする。誤りがあれば { error } */
export function draftItem(row: WallQuestionRow, draft: WallAnswerDraft): { item: WallAnswerItem } | { error: string } {
    const needs = NEEDS[draft.kind];
    const parse = (text: string, label: string, upper = MAX_HEIGHT_MM): number | string => {
        const value = text.trim() === '' ? NaN : Number(text);
        if (!Number.isFinite(value) || value <= 0 || value > upper) {
            return `${label}は 0 より大きく ${upper.toLocaleString('ja-JP')}mm 以下で入れてください`;
        }
        return value;
    };
    const item: WallAnswerItem = { ...base(row), kind: draft.kind };
    if (needs.includes('koshi_mm')) {
        const value = parse(draft.koshiMm, '腰壁の高さ');
        if (typeof value === 'string') return { error: value };
        item.koshi_mm = value;
        item.koshi_from = draft.koshiFrom;
    }
    if (needs.includes('tare_mm')) {
        const value = parse(draft.tareMm, '垂壁の高さ');
        if (typeof value === 'string') return { error: value };
        item.tare_mm = value;
    }
    if (draft.thicknessMm.trim() !== '') {
        const value = parse(draft.thicknessMm, '壁の厚さ', MAX_THICKNESS_MM);
        if (typeof value === 'string') return { error: value };
        item.thickness_mm = value;
    }
    const part = partItem(row, draft);
    if ('error' in part) return part;
    Object.assign(item, part.part);
    const reason = draft.reason.trim();
    if (reason.length > MAX_REASON) return { error: `理由は ${MAX_REASON} 文字までにしてください` };
    item.reason = reason;
    return { item };
}

/** 一部だけの壁の入力を確かめる（サーバーの wall_answers._part_wall と同じ範囲） */
function partItem(row: WallQuestionRow, draft: WallAnswerDraft): { part: WallPart } | { error: string } {
    const lengthText = draft.lengthMm.trim();
    const offsetText = draft.offsetMm.trim();
    const from = draft.rangeFrom.trim();
    if (lengthText === '') {
        return offsetText !== '' || from !== '' ? { error: PART_WITHOUT_LENGTH } : { part: {} };
    }
    const length = Number(lengthText);
    if (!Number.isFinite(length) || length <= 0 || length > MAX_LENGTH_MM) {
        return { error: `壁の長さは 0 より大きく ${MAX_LENGTH_MM.toLocaleString('ja-JP')}mm 以下で入れてください` };
    }
    const part: WallPart = { length_mm: length };
    if (from !== '') {
        if (from !== row.start && from !== row.end) {
            return { error: `どちらの端からは、区間の端の通り（${row.start} か ${row.end}）で選んでください` };
        }
        part.range_from = from;
    }
    if (offsetText !== '') {
        const offset = Number(offsetText);
        if (!Number.isFinite(offset) || offset < 0 || offset > MAX_LENGTH_MM) {
            return { error: `端からの空きは 0 以上 ${MAX_LENGTH_MM.toLocaleString('ja-JP')}mm 以下で入れてください` };
        }
        part.offset_mm = offset;
    }
    return { part };
}

/** まとめて受けられる行: 未回答で推奨がある */
export function acceptable(rows: WallQuestionRow[]): WallQuestionRow[] {
    return rows.filter(row => row.answer === null && row.recommended !== null);
}

/** 1 回に送れる数に分ける */
export function chunks<T>(items: T[], size = WALL_ANSWERS_PER_REQUEST): T[][] {
    const out: T[][] = [];
    for (let i = 0; i < items.length; i += size) out.push(items.slice(i, i + size));
    return out;
}

export type WallFilter = 'look' | 'recommended' | 'answered' | 'all';
export const FILTER_LABELS: Record<WallFilter, string> = {
    look: '目が要る区間', recommended: '推奨のある未回答', answered: '答えた区間', all: '全部',
};

/** 絞り込み（階 id が null なら全部の階） */
export function filtered(rows: WallQuestionRow[], filter: WallFilter, floorId: string | null): WallQuestionRow[] {
    return rows.filter(row => {
        if (floorId && row.floor_id !== floorId) return false;
        switch (filter) {
            case 'look': return NEEDS_LOOK.has(row.state) || row.differs;
            case 'recommended': return row.answer === null && row.recommended !== null;
            case 'answered': return row.answer !== null;
            default: return true;
        }
    });
}

/** 階の一覧（行に出てくる順＝サーバーの並び＝高さの順） */
export function floorsOf(rows: WallQuestionRow[]): Array<{ id: string; name: string; count: number }> {
    const out = new Map<string, { id: string; name: string; count: number }>();
    for (const row of rows) {
        const entry = out.get(row.floor_id) ?? { id: row.floor_id, name: row.floor_name ?? '階不明', count: 0 };
        entry.count += 1;
        out.set(row.floor_id, entry);
    }
    return [...out.values()];
}

/** 軸組図の階が案件の階に当たらない理由 */
export function unmappedText(why: string): string {
    if (why === 'no_floor') return '案件に同じ名前の階が無い';
    if (why === 'many_floors') return '案件に同じ名前に当たる階が 2 つ以上ある';
    return why;
}
