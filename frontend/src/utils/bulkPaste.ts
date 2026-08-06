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

// 種別: コードそのまま or 日本語名（符号表APIが受ける8種のみ）
const SCHEDULE_TYPE_BY_NAME: Record<string, string> = {
    COL: 'COL', GIR: 'GIR', BEM: 'BEM', WAL: 'WAL',
    SLB: 'SLB', FGB: 'FGB', FND: 'FND', OTH: 'OTH',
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
