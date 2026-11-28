/**
 * 図面一括取込の「頁の計画」の決まり（2026-11-11）。画面から切り離して試験できるようにしてある。
 *
 * - 頁の役割と階は、頁の判定（図枠の図名・AI）の結果を最初から入れておく。人は違う所だけ直す
 * - 伏図の階は、図面の階の表記（「2階」「R階」「2F」）に合う案件の階へ自動で割り当てる。
 *   合う階が無い時は「未選択」にする（今見ている階へ黙って入れない。別の階の部材が重なって入る）
 * - 案件にまだ無い階は一覧にして、階の高さの候補（伏図の注記「2FL=1FL+5,000」から）と一緒に示す
 */

export type Role = 'FLOOR_PLAN' | 'SCHEDULE' | 'COLUMN_KEY' | 'SECTION' | 'DETAIL' | 'SKIP';

/** 図ごとに読む頁の役割（断面図・軸組図・矩計／詳細図。部材は作らず、腰壁・立上り・壁の候補と質問を残す・2026-11-28） */
export const FIGURE_ROLES: readonly Role[] = ['SECTION', 'DETAIL'];

export interface FloorRef {
    id: string;
    name: string;
}

export interface PlanPage {
    page: number;
    role: Role;
    floorLabel: string | null;
    floorId: string | null;
    floorElevation: number | null;
    floorElevationNote: string | null;
}

export interface MissingFloor {
    /** 作る階の名前（表記の揺れを寄せたもの。"2F"・"RF"・"基礎"） */
    name: string;
    /** 1FL を 0 とした高さの候補（m）。図面の注記からたどれない階は null（推測で入れない） */
    elevation: number | null;
    /** 候補の根拠にした注記（"2FL=1FL+5,000"） */
    note: string | null;
    pages: number[];
}

/** 頁の判定の答え → 一括取込の役割。伏図・断面リスト・柱の符号の図・断面図・詳細図のほか（表紙・特記・その他）は対象外 */
export function toRole(aiRole: string | null | undefined): Role {
    if (aiRole === 'FLOOR_PLAN' || aiRole === 'SCHEDULE' || aiRole === 'COLUMN_KEY'
        || aiRole === 'SECTION' || aiRole === 'DETAIL') return aiRole;
    return 'SKIP';
}

/** 階の表記の揺れを寄せる（"2階"・"２Ｆ"・"2FL"・"2" → "2F"、"R"・"R階"・"屋上" → "RF"、"基礎階" → "基礎"） */
export function normalizeFloorLabel(label: string | null | undefined): string | null {
    if (label == null) return null;
    const text = label.normalize('NFKC').replace(/\s+/g, '').toUpperCase();
    if (!text) return null;
    if (/^基礎(階|伏)?$/.test(text)) return '基礎';
    if (/^ピット(階)?$/.test(text)) return 'ピット';
    if (/^(R|RF|RFL|R階|屋上|屋上階|屋根|屋根階)$/.test(text)) return 'RF';
    const numbered = text.match(/^(B|M|PH)?(\d{1,2})(F|FL|階)?$/);
    if (numbered) return `${numbered[1] ?? ''}${Number(numbered[2])}F`;
    const penthouse = text.match(/^PH(R)?(F|FL|階)?$/);
    if (penthouse) return penthouse[1] ? 'PHRF' : 'PHF';
    return text.replace(/階$/, 'F');
}

/** 図面の階の表記に合う案件の階。無ければ null */
export function matchFloor<T extends FloorRef>(label: string | null | undefined, floors: readonly T[]): T | null {
    const wanted = normalizeFloorLabel(label);
    if (!wanted) return null;
    return floors.find(floor => normalizeFloorLabel(floor.name) === wanted) ?? null;
}

/** 伏図の頁の階の表記のうち、案件にまだ無い階（頁の順） */
export function missingFloors(pages: readonly PlanPage[], floors: readonly FloorRef[]): MissingFloor[] {
    const found = new Map<string, MissingFloor>();
    for (const page of pages) {
        if (page.role !== 'FLOOR_PLAN' || page.floorId) continue;
        const name = normalizeFloorLabel(page.floorLabel);
        if (!name || matchFloor(name, floors)) continue;
        const entry = found.get(name) ?? { name, elevation: null, note: null, pages: [] };
        if (entry.elevation == null && page.floorElevation != null) {
            entry.elevation = page.floorElevation;
            entry.note = page.floorElevationNote;
        }
        entry.pages.push(page.page);
        found.set(name, entry);
    }
    return [...found.values()];
}

/** 階が決まっていない伏図の頁（実行の前に必ず決める。未選択のまま送ると、今見ている階へ入ってしまう） */
export function unassignedPlanPages(pages: readonly PlanPage[]): number[] {
    return pages.filter(page => page.role === 'FLOOR_PLAN' && !page.floorId).map(page => page.page);
}

/** 入力欄の文字 → 階の高さ（m）。空・数でない・範囲外は null（API の範囲 -100〜500 と同じ） */
export function parseElevation(value: string): number | null {
    const text = value.normalize('NFKC').trim();
    if (!/^[+-]?\d+(\.\d+)?$/.test(text)) return null;
    const parsed = Number(text);
    return Number.isFinite(parsed) && parsed >= -100 && parsed <= 500 ? parsed : null;
}
