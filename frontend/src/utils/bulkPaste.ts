/**
 * Excel/表からの貼り付けテキストのパーサ（S8・2026-08-06）
 *
 * 通り芯・符号表の一括投入で使う。UIから切り離した純関数（vitest対象）。
 * 方針: 解釈できない行は黙って捨てず、行番号つきで理由を返す
 * （「全部入った」と誤認したまま提出まで進ませない＝SpreadsheetPanel と同じ流儀）。
 */

export interface ParseResult<T> {
    rows: T[];
    errors: string[];
}

export interface ParsedGridRow {
    label: string;
    coordinate: number;  // m
}

export interface ParsedScheduleRow {
    symbol: string;
    member_type: string;
    width_mm?: number;
    depth_mm?: number;
    height_mm?: number;
    remarks?: string;
}

// 全角数字・記号を半角へ（Excel やCADからのコピーは全角が混ざる）
const FW_NUM = '０１２３４５６７８９．，－';
const HW_NUM = '0123456789.,-';
function normalizeNumberText(s: string): string {
    let out = '';
    for (const ch of s) {
        const i = FW_NUM.indexOf(ch);
        out += i >= 0 ? HW_NUM[i] : ch;
    }
    return out.replace(/,/g, '').trim();
}

function splitLine(line: string): string[] {
    // タブ（Excel標準）優先。タブが無ければカンマ・読点・連続空白で区切る
    if (line.includes('\t')) return line.split('\t').map(s => s.trim());
    return line.split(/[,、]|\s+/).map(s => s.trim()).filter(s => s !== '');
}

function parseNumber(raw: string): number | null {
    const t = normalizeNumberText(raw);
    if (t === '') return null;
    const v = Number(t);
    return Number.isFinite(v) ? v : null;
}

/**
 * 通り芯の貼り付け: 1行 = 「ラベル 座標」の2列。
 * unit='mm' なら座標を m へ変換（図面の寸法表記は mm が普通）。
 */
export function parseGridPaste(
    text: string, unit: 'mm' | 'm',
): ParseResult<ParsedGridRow> {
    const rows: ParsedGridRow[] = [];
    const errors: string[] = [];
    const lines = text.split(/\r?\n/);
    lines.forEach((line, idx) => {
        if (line.trim() === '') return;
        const no = idx + 1;
        const cols = splitLine(line);
        if (cols.length < 2) {
            errors.push(`${no}行目: 「ラベル 座標」の2列で貼り付けてください`);
            return;
        }
        if (cols.length > 2) {
            errors.push(`${no}行目: 列が多すぎます（ラベルと座標の2列だけにしてください）`);
            return;
        }
        const label = cols[0];
        const value = parseNumber(cols[1]);
        if (!label) {
            errors.push(`${no}行目: ラベルが空です`);
            return;
        }
        if (value === null) {
            errors.push(`${no}行目: 座標「${cols[1]}」を数値として読めません`);
            return;
        }
        rows.push({ label, coordinate: unit === 'mm' ? value / 1000 : value });
    });
    return { rows, errors };
}

// 種別: コードそのまま or 日本語名（符号表APIが受ける種類のみ）。STL＝鉄骨の部材（型枠の対象外）
const SCHEDULE_TYPE_BY_NAME: Record<string, string> = {
    COL: 'COL', GIR: 'GIR', BEM: 'BEM', WAL: 'WAL',
    SLB: 'SLB', FGB: 'FGB', FND: 'FND', OTH: 'OTH', STL: 'STL', 鉄骨: 'STL',
    柱: 'COL', 大梁: 'GIR', 小梁: 'BEM', 梁: 'GIR',
    壁: 'WAL', スラブ: 'SLB', 床: 'SLB',
    地中梁: 'FGB', 基礎梁: 'FGB', 基礎: 'FND', その他: 'OTH',
};

/**
 * 符号表の貼り付け: 1行 = 「符号 種別 [幅mm] [せいmm] [高さmm]」。
 * 幅・せい・高さは省略可（符号と種別だけでも登録できる）。
 */
export function parseSchedulePaste(text: string): ParseResult<ParsedScheduleRow> {
    const rows: ParsedScheduleRow[] = [];
    const errors: string[] = [];
    const lines = text.split(/\r?\n/);
    lines.forEach((line, idx) => {
        if (line.trim() === '') return;
        const no = idx + 1;
        const cols = splitLine(line);
        if (cols.length < 2) {
            errors.push(`${no}行目: 最低「符号 種別」の2列が必要です`);
            return;
        }
        const [symbol, typeRaw, ...nums] = cols;
        const member_type = SCHEDULE_TYPE_BY_NAME[typeRaw.toUpperCase()]
            ?? SCHEDULE_TYPE_BY_NAME[typeRaw];
        if (!symbol) {
            errors.push(`${no}行目: 符号が空です`);
            return;
        }
        if (!member_type) {
            errors.push(
                `${no}行目: 種別「${typeRaw}」を解釈できません`
                + `（柱/大梁/小梁/壁/スラブ/地中梁/基礎/その他 か COL 等のコード）`);
            return;
        }
        const dims: (number | undefined)[] = [];
        let bad = false;
        for (const n of nums.slice(0, 3)) {
            if (n === '') { dims.push(undefined); continue; }
            const v = parseNumber(n);
            if (v === null) {
                errors.push(`${no}行目: 寸法「${n}」を数値として読めません`);
                bad = true;
                break;
            }
            dims.push(v);
        }
        if (bad) return;
        rows.push({
            symbol, member_type,
            width_mm: dims[0], depth_mm: dims[1], height_mm: dims[2],
        });
    });
    return { rows, errors };
}

export interface ParsedMemberRow {
    /** 貼り付けた内容の何行目か（確認表と理由に出す） */
    lineNo: number;
    name: string;
    width?: number;
    depth?: number;
    height?: number;
    pos_x?: number;
    pos_y?: number;
    pos_z?: number;
}

const MEMBER_HEADER_PATTERNS: Record<string, RegExp> = {
    name: /名称|符号|名前|部材/,
    width: /幅/,
    depth: /奥/,
    height: /高|せい|厚/,
    pos_x: /^x/i,
    pos_y: /^y/i,
    pos_z: /^z/i,
};
const POSITIVE_DIMENSIONS = new Set(['width', 'depth', 'height']);

/** 列の位置を保って分ける。空欄を詰めると寸法が隣の列へずれて数量を誤る */
function splitMemberLine(line: string): string[] {
    if (line.includes('\t')) return line.split('\t').map(s => s.trim());
    if (/[,、]/.test(line)) return line.split(/[,、]/).map(s => s.trim());
    return line.trim().split(/\s+/);
}

/**
 * 空の階へ貼り付ける部材の表。1 行 = 名称 幅 奥行 高さ X Y Z（X 以降は省略可、単位は m）。
 * 空欄の寸法は未入力のまま返す。0 は未入力と区別できないので拒否し、空欄にしてもらう。
 * 値の検査は表のセルと同じ coerce に任せる。
 */
export function parseMemberPaste(
    text: string,
    columns: readonly string[],
    coerce: (columnId: string, raw: unknown) => { ok: boolean; value?: unknown; reason?: string },
): ParseResult<ParsedMemberRow> {
    const rows: ParsedMemberRow[] = [];
    const errors: string[] = [];
    let seenFirstLine = false;
    text.split(/\r?\n/).forEach((line, idx) => {
        if (line.trim() === '') return;
        const no = idx + 1;
        const cells = splitMemberLine(line);
        const isFirst = !seenFirstLine;
        seenFirstLine = true;
        if (isFirst && /名称|符号|名前|部材/.test(cells[0] ?? '')) {
            // 見出しの行。並びが説明と違えば、数字を別の列へ入れないよう止める
            cells.forEach((label, i) => {
                const columnId = columns[i];
                if (label === '') return;
                if (!columnId || !MEMBER_HEADER_PATTERNS[columnId].test(label)) {
                    errors.push(`${no}行目: 見出し「${label}」が ${i + 1} 列目の想定と違います。列の順を説明のとおりに並べてください`);
                }
            });
            return;
        }
        if (cells.length > columns.length) {
            errors.push(`${no}行目: 列が多すぎます（${columns.length} 列までです）`);
            return;
        }
        const row: Record<string, unknown> = { lineNo: no };
        let bad = false;
        cells.forEach((cell, i) => {
            const columnId = columns[i];
            if (cell === '') return;  // 空欄は未入力のまま
            const coerced = coerce(columnId, cell);
            if (!coerced.ok) {
                errors.push(`${no}行目: ${coerced.reason}`);
                bad = true;
                return;
            }
            if (POSITIVE_DIMENSIONS.has(columnId) && coerced.value === 0) {
                errors.push(`${no}行目: ${i + 1} 列目の寸法が 0 です。未入力なら空欄にしてください`);
                bad = true;
                return;
            }
            row[columnId] = coerced.value;
        });
        if (String(row.name ?? '').trim() === '') {
            if (!bad) errors.push(`${no}行目: 名称が空です`);
            return;
        }
        if (!bad) rows.push(row as unknown as ParsedMemberRow);
    });
    return { rows, errors };
}
