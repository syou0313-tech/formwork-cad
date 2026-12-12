/**
 * 読取確認の「部材になっていない符号」（2026-11-11）の、表示のまとめ方と、送る内容の作り方。
 * 画面にも通信にも依存しない純関数だけを置く。
 *
 * サーバー（GET /api/floors/{id}/reading-review）は、図面の頁の文字にある符号のうち、近くに同じ符号の部材が
 * 無いものを 1 か所ずつ返す（missing_symbols・理由つき）。人が対象外にしたものは dismissed_symbols に入る。
 * 画面では 3 つの表示に分ける:
 *   決めるもの        符号表にあるのに部材が無い符号（NOT_READ）と、符号表に無い符号（NOT_IN_SCHEDULE）
 *   鉄骨              符号表で鉄骨の部材になっている符号（STEEL。型枠の対象外として、部材にしていない）
 *   対象外にしたもの  人が理由を付けて対象外にした符号（戻せる）
 * 行は符号ごとにまとめる（同じ符号・同じ理由を 1 行）。対象外にしたものは、対象外にした 1 回ごとに 1 行
 * （「戻す」が 1 回分をまとめて戻すため）。
 *
 * 件数は、応答の missing_summary ではなく、この一覧から数える（帯の件数と、出している行を必ず一致させる）。
 * missing_summary から使うのは「調べられたか」（checked）だけ。調べられなかった時の 0 件を「無い」と見せない。
 */
import type {
    DismissSymbolBody, DismissedSymbol, MissingSymbol, MissingSymbolReason, ReadingReviewData,
} from '@/services/api';
import type { Member } from '@/store/useProjectStore';
import { displayNumber } from './readingReviewModel';

export type UnplacedView = 'decide' | 'steel' | 'dismissed';
export const UNPLACED_VIEWS: UnplacedView[] = ['decide', 'steel', 'dismissed'];
export const UNPLACED_VIEW_LABELS: Record<UnplacedView, string> = {
    decide: '決めるもの',
    steel: '鉄骨',
    dismissed: '対象外にしたもの',
};

const STEEL: MissingSymbolReason = 'STEEL';
// 「決めるもの」の並び。符号表にあるのに部材が無い符号（読み落としの見込みが高い）を先に出す
const REASON_ORDER: Record<string, number> = { NOT_READ: 0, NOT_IN_SCHEDULE: 1 };

export interface UnplacedLists {
    decide: MissingSymbol[];
    steel: MissingSymbol[];
    dismissed: DismissedSymbol[];
}

/**
 * 読取確認の結果を 3 つの表示に分ける。
 * 鉄骨でないものは、すべて「決めるもの」に入れる（知らない理由が届いても、隠さずに人へ見せる）
 */
export function unplacedLists(
    data: Pick<ReadingReviewData, 'missing_symbols' | 'dismissed_symbols'> | null | undefined,
): UnplacedLists {
    const open = data?.missing_symbols ?? [];
    return {
        decide: open.filter(item => item.reason !== STEEL),
        steel: open.filter(item => item.reason === STEEL),
        dismissed: data?.dismissed_symbols ?? [],
    };
}

/** 表示ごとの数（か所） */
export function unplacedCounts(lists: UnplacedLists): Record<UnplacedView, number> {
    return { decide: lists.decide.length, steel: lists.steel.length, dismissed: lists.dismissed.length };
}

/**
 * 部材になっていない符号を調べられなかった時の、理由の文。調べられた時は null。
 * サーバーは、頁の文字が無い・図面と部材の位置を対応付けられない時に missing_summary.checked を false にする。
 * その時の 0 件は「無い」ではなく「調べられなかった」なので、帯を消さずにそう言う。
 * checked が応答に無い時（古い応答）は、調べられたものとして扱う
 */
export function uncheckedNote(
    data: Pick<ReadingReviewData, 'missing_summary' | 'drawing' | 'overlay' | 'check_note'> | null | undefined,
): string | null {
    if (data?.check_note) return data.check_note;
    if (!data || data.missing_summary?.checked !== false) return null;
    if (!data.drawing) return 'この階の部材に原図の記録が無いので、調べていません';
    if (!data.overlay) return '図面と部材の位置を対応付けられないので、調べられませんでした';
    return '図面から文字を取り出せないので、調べられませんでした（文字の情報が無い図面です）';
}

/**
 * サーバーが「同じ符号」とみなす形（backend の services/face_classes.py の symbol_key と同じ:
 * 全角を半角に・空白とハイフンの類を除く。大文字と小文字は区別する＝大梁 B1 と小梁 b1 は別の符号）。
 * 「この階の同じ符号すべて」を対象外にする時、サーバーはこの形で符号を比べる（unplaced_labels.new_dismissal）。
 * 行のまとめ方をそれに合わせて、行に出す数（×n）と、まとめて対象外になる数を一致させる
 */
export function symbolKey(symbol: string): string {
    return String(symbol ?? '').normalize('NFKC').replace(/[\s\-‐－_・]/g, '');
}

/** 図面の頁の上の 1 か所を指す鍵（符号と、頁の上の位置）。原図の印と、1 か所だけの操作で使う */
export function positionKey(item: Pick<MissingSymbol, 'symbol' | 'page_x' | 'page_y'>): string {
    return `${symbolKey(item.symbol)}@${item.page_x},${item.page_y}`;
}

/** 位置の文。部材の表の「東西・南北」（基準の柱からの位置）と同じ数字 */
export function positionText(item: Pick<MissingSymbol, 'x' | 'y'>): string {
    return `東西 ${displayNumber(item.x)} m・南北 ${displayNumber(item.y)} m`;
}

/** 表の 1 行（同じ符号・同じ理由をまとめたもの） */
export interface SymbolGroup<T extends MissingSymbol = MissingSymbol> {
    /** 同じ表示の中で重ならない */
    key: string;
    /** 行の見出し。図面どおりの書き方（全角と半角・ハイフンだけが違う書き方が混じる時は「・」で並べる） */
    label: string;
    /** 理由の文（決めるもの・鉄骨はサーバーの文、対象外にしたものは人が入れた理由） */
    reasonText: string;
    /** 位置ごとの項目（1 か所に 1 つ） */
    items: T[];
}

function labelOf(items: MissingSymbol[]): string {
    return Array.from(new Set(items.map(item => item.symbol))).join('・');
}

/** 行の「位置」の欄。1 か所なら位置、複数なら数 */
export function placeText(group: SymbolGroup): string {
    return group.items.length === 1 ? positionText(group.items[0]) : `${group.items.length} か所`;
}

/**
 * まだ決めていない符号（決めるもの・鉄骨）を、符号ごとの行にまとめる。
 * 並びは、理由（符号表にあるのに部材が無い → 符号表に無い）、その中はサーバーの順（符号の順）
 */
export function groupSymbols(items: MissingSymbol[]): SymbolGroup[] {
    const groups = new Map<string, MissingSymbol[]>();
    for (const item of items) {
        const key = `${item.reason}:${symbolKey(item.symbol)}`;
        const group = groups.get(key);
        if (group) group.push(item);
        else groups.set(key, [item]);
    }
    const rank = (group: SymbolGroup) => REASON_ORDER[group.items[0].reason] ?? 2;
    return Array.from(groups, ([key, grouped]) => ({
        key, label: labelOf(grouped), reasonText: grouped[0].reason_text ?? '', items: grouped,
    })).sort((a, b) => rank(a) - rank(b));
}

/** 対象外にした 1 回分（同じ印が当たっている位置をまとめた行） */
export interface DismissedGroup extends SymbolGroup<DismissedSymbol> {
    dismissedId: string;
    /** symbol＝この階の同じ符号をまとめて（対象外にした時に一覧にあった位置）／label＝その 1 か所だけ */
    scope: 'label' | 'symbol';
}

/** 対象外にした符号を、対象外にした 1 回ごとの行にまとめる（「戻す」は 1 回分をまとめて戻す） */
export function groupDismissed(items: DismissedSymbol[]): DismissedGroup[] {
    const groups = new Map<string, DismissedSymbol[]>();
    for (const item of items) {
        const group = groups.get(item.dismissed_id);
        if (group) group.push(item);
        else groups.set(item.dismissed_id, [item]);
    }
    return Array.from(groups, ([dismissedId, grouped]) => ({
        key: `dismissed:${dismissedId}`,
        dismissedId,
        scope: grouped[0].dismissed_scope === 'symbol' ? 'symbol' : 'label',
        label: labelOf(grouped),
        reasonText: grouped[0].dismissed_reason ?? '',
        items: grouped,
    }));
}

/** 帯の見た目の状態（開閉・選んでいる表示・原図で目立たせる位置）。原図の印を決めるので、帯の外（画面）が持つ */
export interface UnplacedUi {
    open: boolean;
    view: UnplacedView;
    /** 表で選んだ符号の位置（positionKey）。原図でその印を目立たせて、そこへ寄せる */
    focus: string[];
}

/** 既定は閉じた状態（1 行）。開いた時の表示は「決めるもの」 */
export const CLOSED_UNPLACED_UI: UnplacedUi = { open: false, view: 'decide', focus: [] };

/** 原図の上に印を出す表示。開いている間は選んでいる表示、閉じている間は「決めるもの」 */
export function shownView(ui: Pick<UnplacedUi, 'open' | 'view'>): UnplacedView {
    return ui.open ? ui.view : 'decide';
}

// ============================================================
// 部材として足す
// ============================================================

/** 「足す」で人が選ぶもの。区分の空文字は「指定なし」 */
export interface AddChoice {
    type: string;
    sideClass: string;
    bottomClass: string;
}

/**
 * 1 か所を部材として足す時に送る内容。
 * 名前は図面どおりの符号、位置は符号のある所、寸法は同じ符号の部材（sample）があればそこから。
 * 区分の「指定なし」は送らない（決まり・既定に従う）
 */
export function newMemberBody(item: MissingSymbol, sample: Member | undefined, choice: AddChoice): Record<string, unknown> {
    return {
        type: choice.type,
        name: item.symbol,
        width: sample?.width ?? null,
        depth: sample?.depth ?? null,
        height: sample?.height ?? null,
        pos_x: item.x,
        pos_y: item.y,
        pos_z: sample?.pos_z ?? 0,
        ...(choice.sideClass ? { side_class: choice.sideClass } : {}),
        ...(choice.bottomClass ? { bottom_class: choice.bottomClass } : {}),
    };
}

/**
 * その行の位置すべてを部材として足す時に送る内容（位置の順）。
 * 1 回の通信（まとめて作る入口）で送る: 全部できるか、1 つもできないか。位置ごとに分けて送ると、
 * 途中で止まった時に一部だけ足された状態が残り、もう一度押すと同じ位置に部材が二重にできる
 */
export function newMemberBodies(group: SymbolGroup, members: Member[], choice: AddChoice): Record<string, unknown>[] {
    return group.items.map(item => newMemberBody(
        item, members.find(member => member.id === item.sample_member_id), choice));
}

/** 種類の候補の出どころの文。決められなかった時（仮の種類が入っている時）は caution */
export function typeSourceNote(item: Pick<MissingSymbol, 'type_source'>): { text: string; caution: boolean } {
    switch (item.type_source) {
        case 'schedule': return { text: '種類は符号表から入れています', caution: false };
        case 'sample': return { text: '種類は同じ符号の部材に合わせています', caution: false };
        case 'prefix': return { text: '種類は符号の頭文字から入れています。確かめてください', caution: false };
        default: return { text: '種類を決められませんでした。選び直してください', caution: true };
    }
}

// ============================================================
// 対象外にする
// ============================================================

/** 範囲の選択の「この階の同じ符号すべて」。位置の鍵（positionKey）とは重ならない */
export const ALL_SAME_SYMBOL = 'all';

/**
 * 対象外の欄で選んでいる範囲（scope）が、今の一覧のその行にまだあるか。
 * 「この階の同じ符号すべて」は、行がある限りある。位置を選んでいる時は、その位置が行に残っている時だけ。
 * 欄を開いている間に一覧が読み直されて、選んでいた位置が無くなることがある（別の画面で対象外にした・
 * 近くに同じ符号の部材ができた）。その時に、残っている別の位置を対象外にしないために使う
 */
export function scopeListed(group: SymbolGroup | null | undefined, scope: string): boolean {
    if (!group || group.items.length === 0) return false;
    return scope === ALL_SAME_SYMBOL || group.items.some(item => positionKey(item) === scope);
}

/**
 * 「対象外にする」で送る内容。送れない時（理由が空・選んでいた位置が行に無い）は null。
 * scope が ALL_SAME_SYMBOL で複数ある符号なら、この階の同じ符号をまとめて対象外にする（位置は送らない）。
 * それ以外は、選んでいた 1 か所（1 か所だけの行で「すべて」の時は、その 1 か所）の頁の上の位置を送る。
 * 1 か所だけの行でも、選んでいた位置がその 1 か所と違えば送らない（一覧が変わった後に、別の位置を対象外にしない）
 */
export function dismissBody(group: SymbolGroup, scope: string, reason: string): DismissSymbolBody | null {
    const text = reason.trim();
    if (!text || !scopeListed(group, scope)) return null;
    if (scope === ALL_SAME_SYMBOL && group.items.length > 1) {
        return { symbol: group.items[0].symbol, reason: text, all_same_symbol: true };
    }
    const item = scope === ALL_SAME_SYMBOL
        ? group.items[0]
        : group.items.find(candidate => positionKey(candidate) === scope);
    if (!item) return null;
    return { symbol: item.symbol, reason: text, all_same_symbol: false, page_x: item.page_x, page_y: item.page_y };
}
