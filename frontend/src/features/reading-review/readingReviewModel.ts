/**
 * 読取確認の画面の計算。部材の width/depth を、現場の言葉（幅、長さ、せい、天端）へ読み替える。
 * 梁は東西方向なら width が長さ、南北方向なら depth が長さになる。読み替えはここだけで行う。
 */
import type { Member } from '@/store/useProjectStore';

export type ReviewField = 'a' | 'b' | 'h' | 'top' | 'x' | 'y';
export type ReviewShape = 'line' | 'plan';

export interface ReviewFlag {
    code: string;
    severity: 'error' | 'warn' | 'info';
    message: string;
    field: string | null;
}

export interface ReviewValues {
    a: number | null;
    b: number | null;
    h: number | null;
    top: number | null;
    x: number | null;
    y: number | null;
}

export interface ReviewRow {
    id: string;
    members: Member[];
    isGroup: boolean;
    type: string;
    name: string;
    shape: ReviewShape;
    values: ReviewValues;
    mixed: Record<ReviewField, boolean>;
    flags: ReviewFlag[];
    severity: 0 | 1 | 2 | 3;
    confirmed: boolean;
    sourceText: string;
    area: number | null;
    volume: number | null;
}

const LINE_TYPES = new Set(['GIR', 'BEM', 'FGB', 'WAL', 'HRW']);
const TYPE_ORDER = ['FND', 'FGB', 'COL', 'GIR', 'BEM', 'SLB', 'WAL', 'PIT', 'STR'];

type Dict = Record<string, unknown>;
const asDict = (value: unknown): Dict => (value && typeof value === 'object' ? value as Dict : {});

export function evidenceOf(member: Member): Dict {
    return asDict(asDict((member as unknown as Dict).ai_extracted).input_evidence);
}

function reviewOf(member: Member): Dict {
    return asDict(asDict((member as unknown as Dict).properties).input_review);
}

function positive(value: unknown): number | null {
    return typeof value === 'number' && Number.isFinite(value) && value > 0 ? value : null;
}

export function shapeOf(type: string): ReviewShape {
    return LINE_TYPES.has(type) ? 'line' : 'plan';
}

/** 線の部材が東西方向か。形で決まる時は形で、長さが無い時だけ読取の方向で決める */
function runsEastWest(member: Member): boolean {
    const width = member.width ?? 0;
    const depth = member.depth ?? 0;
    if (width > 0 && depth > 0) return width >= depth;
    return asDict(evidenceOf(member).placement).direction !== 'Y';
}

export function topOf(member: Member): number | null {
    const review = reviewOf(member);
    const reviewed = review.level_value_m;
    if (typeof reviewed === 'number' && Number.isFinite(reviewed)) {
        // 記録した高さの基準に合わせて天端へ直す（プロパティ欄では下端・中心でも記録できる。2026-11-12 のレビュー）。
        // 天端として読むと、読取確認の確認が下端・中心の値を天端として記録し直し、中心の高さがずれる
        if (review.level_datum !== undefined && review.level_datum !== 'floor') return null;
        const reference = review.level_reference;
        if (reference === undefined || reference === 'top') return reviewed;
        const height = positive(member.height);
        if (height === null) return null;
        if (reference === 'bottom') return Number((reviewed + height).toFixed(6));
        if (reference === 'center') return Number((reviewed + height / 2).toFixed(6));
        return null;
    }
    const source = asDict((member as unknown as Dict).ai_extracted).level_source;
    if (source === 'unresolved') return null;
    // 読取の記録が無い部材（人が追加した直後）の中心 0 は、まだ決めていないという意味
    if (source === undefined && !member.pos_z) return null;
    const height = positive(member.height);
    return height === null ? null : Number((member.pos_z + height / 2).toFixed(6));
}

export function valuesOf(member: Member): ReviewValues {
    const top = topOf(member);
    const h = positive(member.height);
    const width = positive(member.width);
    const depth = positive(member.depth);
    const place = { x: member.pos_x, y: member.pos_y };
    if (shapeOf(member.type) === 'plan') return { a: width, b: depth, h, top, ...place };
    if (!width || !depth) return { a: width ?? depth, b: null, h, top, ...place };
    return runsEastWest(member) ? { a: depth, b: width, h, top, ...place } : { a: width, b: depth, h, top, ...place };
}

/**
 * 保存は properties の全キーを見るので、他のキー（階段の段数など）も一緒に渡す。
 * 照合の印（寸法・配置）は送らない: 値を直したら、もう一度原図と照合して確認する（印は確認の時に付く）。
 * 画面が持っている古い印を送ると、ほかの操作で外れた印が書き戻される（2026-11-12 のレビュー）
 */
function withLevelReview(member: Member, top: number): Dict {
    const { dimensions_checked: _checked, position_checked: _placed, ...review } = reviewOf(member);
    void _checked; void _placed;
    return {
        ...asDict((member as unknown as Dict).properties),
        input_review: { ...review, level_reference: 'top', level_value_m: top, level_datum: 'floor' },
    };
}

/** 1 つの欄の変更を、部材の保存項目へ直す。高さを変えても天端は動かさない */
export function changesFor(member: Member, field: ReviewField, value: number): Dict {
    const current = valuesOf(member);
    const updates: Dict = {};
    if (field === 'x' || field === 'y') {
        updates[field === 'x' ? 'pos_x' : 'pos_y'] = value;
        return updates;
    }
    if (field === 'top') {
        updates.properties = withLevelReview(member, value);
        return updates;
    }
    if (field === 'h') {
        updates.height = value;
        if (current.top !== null) updates.properties = withLevelReview(member, current.top);
        return updates;
    }
    if (shapeOf(member.type) === 'plan') {
        updates[field === 'a' ? 'width' : 'depth'] = value;
        return updates;
    }
    const section = field === 'a' ? value : current.a;
    const length = field === 'b' ? value : current.b;
    if (runsEastWest(member)) {
        if (length !== null) { updates.width = length; updates.depth = section; } else updates.width = section;
    } else {
        updates.width = section;
        if (length !== null) updates.depth = length;
    }
    return updates;
}

/** 同じ部材の複数の欄をまとめて変える。貼り付けで幅と長さを同時に入れても互いに消さない */
export function changesForAll(member: Member, edits: Array<[ReviewField, number]>): Dict {
    let working = member;
    const merged: Dict = {};
    for (const [field, value] of edits) {
        const changes = changesFor(working, field, value);
        Object.assign(merged, changes);
        working = { ...working, ...changes } as Member;
    }
    return merged;
}

function common(members: Member[], field: ReviewField): { value: number | null; mixed: boolean } {
    const seen = new Set(members.map(member => {
        const value = valuesOf(member)[field];
        return value === null ? 'null' : value.toFixed(4);
    }));
    if (seen.size > 1) return { value: null, mixed: true };
    return { value: valuesOf(members[0])[field], mixed: false };
}

/** 積算で採用された数量。計算していない部材は持たない（0 に見せない） */
export type ReviewQuantities = Record<string, { area: number; volume: number }>;

function sum(members: Member[], quantities: ReviewQuantities, key: 'area' | 'volume'): number | null {
    // 一部未計算の符号に、計算できた部材だけの小計を出さない。
    const values = members.map(member => quantities[member.id]?.[key]);
    return values.length > 0 && values.every(Number.isFinite) ? values.reduce((total, value) => total + value, 0) : null;
}

const SEVERITY_RANK = { error: 0, warn: 1, info: 2 } as const;

function rowOf(id: string, members: Member[], isGroup: boolean, flags: Record<string, ReviewFlag[]>,
    quantities: ReviewQuantities): ReviewRow {
    const fields: ReviewField[] = ['a', 'b', 'h', 'top', 'x', 'y'];
    const values = {} as ReviewValues;
    const mixed = {} as Record<ReviewField, boolean>;
    for (const field of fields) {
        const result = common(members, field);
        values[field] = result.value;
        mixed[field] = result.mixed;
    }
    const seen = new Set<string>();
    const rowFlags = members.flatMap(member => [...(flags[member.id] ?? []), ...evidenceFlags(member)])
        .filter(flag => { const key = flag.code + flag.message; if (seen.has(key)) return false; seen.add(key); return true; })
        .sort((x, y) => SEVERITY_RANK[x.severity] - SEVERITY_RANK[y.severity]);
    const confirmed = members.every(member => member.input_status?.is_confirmed);
    const blocking = rowFlags.some(flag => flag.severity === 'error');
    const warned = rowFlags.some(flag => flag.severity === 'warn');
    const sourceText = String(evidenceOf(members[0]).source_text ?? '');
    return {
        id, members, isGroup, type: members[0].type, name: members[0].name, shape: shapeOf(members[0].type),
        values, mixed, flags: rowFlags, confirmed, sourceText,
        severity: confirmed ? 3 : blocking ? 0 : warned ? 1 : 2,
        area: sum(members, quantities, 'area'), volume: sum(members, quantities, 'volume'),
    };
}

/** 同じ符号を 1 行にまとめ、直すものを上に出す */
export function buildRows(members: Member[], flags: Record<string, ReviewFlag[]>,
    quantities: ReviewQuantities = {}): ReviewRow[] {
    const groups = new Map<string, Member[]>();
    for (const member of members) {
        if (member.is_deleted) continue;
        const key = `${member.type}|${member.name}`;
        const group = groups.get(key);
        if (group) group.push(member);
        else groups.set(key, [member]);
    }
    const rows = [...groups.entries()].map(([key, grouped]) => rowOf(`g:${key}`, grouped, grouped.length > 1, flags, quantities));
    const typeRank = (type: string) => { const rank = TYPE_ORDER.indexOf(type); return rank < 0 ? 99 : rank; };
    return rows.sort((x, y) => x.severity - y.severity || typeRank(x.type) - typeRank(y.type)
        || x.name.localeCompare(y.name, 'ja'));
}

export function memberRows(row: ReviewRow, flags: Record<string, ReviewFlag[]>,
    quantities: ReviewQuantities = {}): ReviewRow[] {
    return row.members.map(member => rowOf(`m:${member.id}`, [member], false, flags, quantities));
}

/**
 * 原図の根拠を 1 件ずつ登録する項目（記録の食い違い・入りきらなかった記録など）がある部材。登録が済んでいても入る。
 * 読取確認の「確認」は入力（採用根拠の文・高さ）を書き換えるので、サーバーはその項目のある部材の確認を断る
 * （書き換えると登録した根拠が失効するため）。まとめての確認は全部か無かなので、先に外す。こうした部材は、
 * プロパティ欄で根拠を登録し、そこで確認する。AI が読めなかった項目（寸法・高さ・符号・AI の申し送り）は、
 * ここには入らない（確認で解決する＝typed_input）
 */
export function needsEvidenceRegistration(member: Member): boolean {
    return (member.input_status?.evidence_review?.issues ?? [])
        .some(issue => issue.resolution_kind !== 'typed_input');
}

/** 読取確認の行で「今の値で確かめた」を押すと根拠として登録できる項目（backend の SETTLED_IN_REVIEW と同じ） */
const SETTLED_IN_REVIEW = new Set(['dimensions.same_basis_conflict']);

/** 1 件ずつ根拠の登録が要る項目のうち、まだ片付いていない物 */
export function pendingEvidence(member: Member) {
    return (member.input_status?.evidence_review?.issues ?? [])
        .filter(issue => issue.resolution_kind !== 'typed_input' && !(issue.resolved && issue.state === 'resolved'));
}

/** 根拠の登録が要る項目が、全部この画面で片付けられる部材（候補の食い違いだけ・原図の頁が保存済み） */
export function canSettleInReview(member: Member): boolean {
    const issues = (member.input_status?.evidence_review?.issues ?? []).filter(issue => issue.resolution_kind !== 'typed_input');
    return !member.is_locked && !member.is_deleted && issues.length > 0 && issues.every(issue => SETTLED_IN_REVIEW.has(issue.code))
        && !!member.source_drawing_id && Number.isInteger(member.source_page) && Number(member.source_page) > 0;
}

/** 根拠の登録が要る部材の行に出す知らせ（確認済みの部材には出さない） */
function evidenceFlags(member: Member): ReviewFlag[] {
    if (member.input_status?.is_confirmed || !needsEvidenceRegistration(member)) return [];
    const pending = pendingEvidence(member);
    const how = canSettleInReview(member) ? '図面と見比べて、今の値でよければ「今の値で確かめた」を押してください（違えば直してから）'
        : '案件の画面でこの部材を選び、右のプロパティ欄で根拠を登録して確認してください';
    const what = [...new Set(pending.map(issue => issue.message))].join('、') || '原図の根拠を登録した部材です';
    return [{ code: 'EVIDENCE', severity: 'warn', message: `${what}。${how}`, field: null }];
}

/** 行の中に、ここで確認できる部材（根拠の登録の要らない、まだ確認していない部材）があるか */
export function hasConfirmable(row: ReviewRow): boolean {
    return row.members.some(member => !member.input_status?.is_confirmed && !needsEvidenceRegistration(member));
}

/** 「今の値で確かめた」の採用の記録。人がプロパティ欄で書いた根拠・基準・高さがあれば、書き換えない（登録済みの根拠を失効させない） */
export function settleReview(member: Member, basis: string): Dict | null {
    const base = confirmationReview(member, basis);
    if (!base) return null;
    const current = reviewOf(member);
    const kept: Dict = {};
    if (typeof current.note === 'string' && current.note.trim()) {
        for (const key of ['basis', 'note']) if (current[key]) kept[key] = current[key];
    }
    if (current.level_reference && typeof current.level_value_m === 'number') {
        for (const key of ['level_reference', 'level_value_m', 'level_datum']) if (current[key] !== undefined) kept[key] = current[key];
    }
    return { ...base, ...kept };
}

/** 「今の値で確かめた」の根拠の文。食い違いの中身と、採った値を残す */
export function settleNote(member: Member, message: string): string {
    const values = valuesOf(member);
    const shown = ([['幅', values.a], ['長さ', values.b], ['高さ', values.h], ['天端', values.top]] as const)
        .map(([label, value]) => `${label} ${value === null ? '未入力' : displayNumber(value, 'dimension')}`).join('・');
    return `読取確認で図面と見比べ、今の値（${shown}）を採用。${message}`.slice(0, 4000);
}

/** 人の確認の記録。AI の原文を根拠にする。値を変えていれば保存の履歴に別に残る */
export function confirmationReview(member: Member, basis: string): Dict | null {
    const top = topOf(member);
    if (top === null) return null;
    const evidence = evidenceOf(member);
    const note = `読取確認: ${String(evidence.source_text ?? '図面と照合') || '図面と照合'}`;
    const review: Dict = {
        ...reviewOf(member), basis, note, dimensions_checked: true, position_checked: true,
        level_reference: 'top', level_value_m: top, level_datum: 'floor',
    };
    if (evidence.variable_height && !review.shape_note) review.shape_note = '読取確認で採用の高さを確認';
    return review;
}

export function displayNumber(value: number | null, kind: 'position' | 'dimension' = 'position'): string {
    // 質問の寸法と天端は0.1mmまで。東西・南北は未配置符号の座標と同じ1mm単位。
    return value === null ? '' : String(Number(value.toFixed(kind === 'dimension' ? 4 : 3)));
}
