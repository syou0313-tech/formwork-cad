/**
 * 部材の部分更新で送る値を作る（API と画面に依存しない純関数）
 *
 * 画面が部材全体を送り返すと、古い画面の別の項目が他の人の変更を黙って戻す。
 * 変えた項目だけと、その項目について「画面が見ていた値」を送る。
 * 契約は PATCH /api/members/{id}（backend/src/services/member_change_rules.py）。
 */
export type MemberChanges = Record<string, unknown>;

/** サーバーが受ける項目。面積・input_status・isDirty など画面の Member だけが持つ項目は落とす */
export const PATCHABLE_MEMBER_FIELDS = [
    'type', 'name', 'width', 'height', 'depth',
    'grid_id_x', 'grid_id_y', 'offset_x', 'offset_y', 'offset_z',
    'pos_x', 'pos_y', 'pos_z', 'geometry',
    'is_confirmed', 'is_locked', 'is_deleted',
    'formwork_type', 'location_type', 'properties',
    'needs_review', 'review_reason', 'bottom_face_policy',
    // 面ごとの型枠の区分。null は「指定なし」へ戻す
    'side_class', 'bottom_class',
    'source_drawing_id', 'source_page', 'source_bbox',
] as const;

// 確認印と人の編集の印はサーバーが管理する（送っても無視され、競合にもならない）
const SERVER_PROPERTY_KEYS = new Set(['input_confirmation', 'human_modified']);

/** 再計算の要否と面積の表示に関わる項目（ロックや要確認の印は含めない） */
export const GEOMETRY_FIELDS = new Set([
    'pos_x', 'pos_y', 'pos_z', 'width', 'height', 'depth', 'geometry',
    'offset_x', 'offset_y', 'offset_z', 'grid_id_x', 'grid_id_y', 'properties',
]);

type Loose = Record<string, unknown>;
const asLoose = (value: unknown): Loose => (value ?? {}) as Loose;

/** null と未定義は同じ「値なし」。0 と null は別 */
export function sameValue(a: unknown, b: unknown): boolean {
    const left = a ?? null;
    const right = b ?? null;
    if (left === right) return true;
    if (left === null || right === null) return false;
    if (typeof left !== 'object' || typeof right !== 'object') return false;
    return stableStringify(left) === stableStringify(right);
}

function stableStringify(value: unknown): string {
    if (Array.isArray(value)) return `[${value.map(stableStringify).join(',')}]`;
    if (value && typeof value === 'object') {
        const record = value as Loose;
        return `{${Object.keys(record).sort().map(k => `${JSON.stringify(k)}:${stableStringify(record[k])}`).join(',')}}`;
    }
    return JSON.stringify(value ?? null);
}

/**
 * 表示中の部材と更新の差分を取る。
 * properties は呼び出し側が全キーを渡す前提で、消えたキーは null（サーバーでキーを削除）にする。
 * partialProperties は渡したキーだけを見る（競合の再送のように、もともと差分を持っている時）。
 */
export function memberDiff(
    member: object,
    updates: object,
    options: { partialProperties?: boolean } = {},
): MemberChanges {
    const current = member as Loose;
    const next = updates as Loose;
    const changes: MemberChanges = {};
    for (const field of PATCHABLE_MEMBER_FIELDS) {
        if (!(field in next) || next[field] === undefined) continue;
        if (field === 'properties') {
            const diff = propertiesDiff(asLoose(current.properties), asLoose(next.properties), !!options.partialProperties);
            if (Object.keys(diff).length > 0) changes.properties = diff;
            continue;
        }
        // 確認済みにする道は confirm_input だけ
        if (field === 'is_confirmed' && next[field] !== false) continue;
        if (!sameValue(current[field], next[field])) changes[field] = next[field];
    }
    return changes;
}

function propertiesDiff(current: Loose, target: Loose, partial: boolean): MemberChanges {
    const diff: MemberChanges = {};
    const keys = partial ? Object.keys(target) : Array.from(new Set([...Object.keys(current), ...Object.keys(target)]));
    for (const key of keys) {
        if (SERVER_PROPERTY_KEYS.has(key)) continue;
        const value = target[key] === undefined ? null : target[key];
        if (!sameValue(current[key], value)) diff[key] = value;
    }
    return diff;
}

/** changes の全項目について、基準の値を見ていた値として返す。無かったキーは null */
export function expectedFor(baseline: object, changes: MemberChanges): MemberChanges {
    const base = baseline as Loose;
    const expected: MemberChanges = {};
    for (const [field, value] of Object.entries(changes)) {
        if (field === 'properties') {
            const props = asLoose(base.properties);
            expected.properties = Object.fromEntries(
                Object.keys(asLoose(value)).map(key => [key, props[key] ?? null]),
            );
        } else {
            expected[field] = base[field] ?? null;
        }
    }
    return expected;
}

/** 表示値へ変更を重ねる。properties はキー単位で、null はキーの削除 */
export function applyChanges<M extends object>(member: M, changes: MemberChanges): M {
    const next = { ...member } as Loose;
    for (const [field, value] of Object.entries(changes)) {
        if (field === 'properties') {
            const props = { ...asLoose(next.properties) };
            for (const [key, propValue] of Object.entries(asLoose(value))) {
                if (propValue === null || propValue === undefined) delete props[key];
                else props[key] = propValue;
            }
            next.properties = props;
        } else {
            next[field] = value;
        }
    }
    return next as M;
}

/** 後の変更を前の変更へ項目単位で重ねる（未送信の古い値はここで捨てる） */
export function mergeChanges(earlier: MemberChanges, later: MemberChanges): MemberChanges {
    const merged = { ...earlier, ...later };
    if (earlier.properties && later.properties) {
        merged.properties = { ...asLoose(earlier.properties), ...asLoose(later.properties) };
    }
    return merged;
}

/** 面積 0 や空の輪郭か。読めない形（複数の面など）は判断せず false */
export function isZeroAreaOutline(wkt: unknown): boolean {
    if (typeof wkt !== 'string') return false;
    if (/EMPTY/i.test(wkt)) return true;
    const match = /^\s*POLYGON\s*\(\s*\(([^()]*)\)/i.exec(wkt);
    if (!match) return false;
    const points = match[1].split(',').map(pair => pair.trim().split(/\s+/).map(Number));
    if (points.some(p => p.length < 2 || !Number.isFinite(p[0]) || !Number.isFinite(p[1]))) return false;
    let area = 0;
    for (let i = 0; i < points.length; i++) {
        const [x1, y1] = points[i];
        const [x2, y2] = points[(i + 1) % points.length];
        area += x1 * y2 - x2 * y1;
    }
    return Math.abs(area) / 2 < 1e-9;
}

/**
 * 送信用に整える。面積 0 の輪郭はサーバーが拒否するので、「寸法から作り直す」の null にする
 * （寸法なしの部材の輪郭が面積 0。取り消しでこの値へ戻す時に起きる）
 */
export function sendableChanges(changes: MemberChanges): MemberChanges {
    return isZeroAreaOutline(changes.geometry) ? { ...changes, geometry: null } : changes;
}

/**
 * 1 つの編集の取り消し用の値を作る。
 * 取り消しの before は実際に送った見ていた値、after は応答の値（サーバーが null を 0 にする等の正規化を反映）。
 * 後の編集に上書きされて送られなかった項目と、値が変わらなかった項目は含めない。
 */
export function historyValues(
    requested: MemberChanges,
    sent: { changes: MemberChanges; expected: MemberChanges },
    server: object,
): { before: MemberChanges; after: MemberChanges } | null {
    const saved = server as Loose;
    const before: MemberChanges = {};
    const after: MemberChanges = {};
    for (const [field, value] of Object.entries(requested)) {
        if (field === 'properties') {
            const sentProps = asLoose(sent.changes.properties);
            const expectedProps = asLoose(sent.expected.properties);
            const savedProps = asLoose(saved.properties);
            const beforeProps: MemberChanges = {};
            const afterProps: MemberChanges = {};
            for (const [key, propValue] of Object.entries(asLoose(value))) {
                if (!sameValue(sentProps[key], propValue)) continue;
                if (sameValue(expectedProps[key], savedProps[key])) continue;
                beforeProps[key] = expectedProps[key] ?? null;
                afterProps[key] = savedProps[key] ?? null;
            }
            if (Object.keys(beforeProps).length > 0) {
                before.properties = beforeProps;
                after.properties = afterProps;
            }
            continue;
        }
        if (!sameValue(sent.changes[field], value)) continue;
        if (sameValue(sent.expected[field], saved[field])) continue;
        before[field] = sent.expected[field] ?? null;
        after[field] = saved[field] ?? null;
    }
    return Object.keys(before).length > 0 ? { before, after } : null;
}
