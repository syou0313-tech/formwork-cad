/**
 * 読取確認の「部材になっていない符号」の、表示のまとめ方と送る内容（2026-11-11）
 *
 * 固定する仕様:
 *   - 3 つの表示に分ける（決めるもの＝NOT_READ・NOT_IN_SCHEDULE／鉄骨＝STEEL／対象外にしたもの）
 *   - 行は符号ごとにまとめる（同じ符号・同じ理由を 1 行）。「同じ符号」はサーバーと同じ形で比べる
 *     （全角と半角・空白・ハイフンの違いは同じ符号、大文字と小文字は別の符号）
 *   - 調べられなかった時（missing_summary.checked が false）の 0 件を「無い」と見せない
 *   - 足す時に送る内容は、名前＝符号・位置＝符号のある所・寸法＝同じ符号の部材から。区分の「指定なし」は送らない。
 *     その行の位置すべてを、位置の順に 1 つの並びで送る（まとめて作る入口へ 1 回）
 *   - 対象外にする時に送る内容は、まとめて（all_same_symbol）か、1 か所（その項目の page_x・page_y）。
 *     選んでいた位置がその行に無い時は、1 か所だけの行でも送らない（残っている別の位置を対象外にしない）
 * 期待値はすべて手書き（サーバーの契約 backend/src/services/unplaced_labels.py・api/reading_review.py と同じ形）。
 */
import { describe, expect, it } from 'vitest';
import type { DismissedSymbol, MissingSymbol } from '@/services/api';
import type { Member } from '@/store/useProjectStore';
import {
    ALL_SAME_SYMBOL, CLOSED_UNPLACED_UI, dismissBody, groupDismissed, groupSymbols, newMemberBodies, newMemberBody,
    placeText, positionKey, positionText, scopeListed, shownView, symbolKey, typeSourceNote, uncheckedNote,
    unplacedCounts, unplacedLists,
} from './unplacedSymbols';

const NOT_READ_TEXT = '近くに同じ符号の部材がありません';
const NOT_IN_SCHEDULE_TEXT = '符号表（断面リスト）に無い符号です';
const STEEL_TEXT = '符号表では鉄骨の部材です（型枠の対象外）';

function label(symbol: string, over: Partial<MissingSymbol> = {}): MissingSymbol {
    return {
        symbol, type: 'GIR', type_source: 'schedule', x: 1.5, y: 2.25,
        bbox_2d: [0.1, 0.2, 0.12, 0.21], page_x: 0.11, page_y: 0.205, sample_member_id: null,
        reason: 'NOT_READ', reason_text: NOT_READ_TEXT, schedule_types: ['GIR'], ...over,
    };
}
function dismissed(symbol: string, over: Partial<DismissedSymbol> = {}): DismissedSymbol {
    return {
        ...label(symbol), dismissed_id: 'd1', dismissed_scope: 'symbol', dismissed_reason: 'この位置には部材を作らない',
        dismissed_at: '2026-11-11T10:00:00+00:00', ...over,
    };
}
const at = (page_x: number, page_y: number, x = 1.5, y = 2.25) => ({ page_x, page_y, x, y });

describe('3 つの表示に分ける', () => {
    const data = {
        missing_symbols: [
            label('CS20', { reason: 'NOT_IN_SCHEDULE', reason_text: NOT_IN_SCHEDULE_TEXT }),
            label('G1A'),
            label('SG1', { reason: 'STEEL', reason_text: STEEL_TEXT }),
            label('G1A', at(0.5, 0.5)),
        ],
        dismissed_symbols: [dismissed('B5')],
    };

    it('決めるもの（NOT_READ・NOT_IN_SCHEDULE）・鉄骨（STEEL）・対象外にしたものに分け、数を数える', () => {
        const lists = unplacedLists(data);
        expect(lists.decide.map(item => item.symbol)).toEqual(['CS20', 'G1A', 'G1A']);
        expect(lists.steel.map(item => item.symbol)).toEqual(['SG1']);
        expect(lists.dismissed.map(item => item.symbol)).toEqual(['B5']);
        expect(unplacedCounts(lists)).toEqual({ decide: 3, steel: 1, dismissed: 1 });
    });

    it('知らない理由の項目は隠さず、「決めるもの」に入れる', () => {
        const lists = unplacedLists({ missing_symbols: [label('X1', { reason: 'SOMETHING_NEW' as MissingSymbol['reason'] })] });
        expect(lists.decide).toHaveLength(1);
        expect(lists.steel).toHaveLength(0);
    });

    it('結果が無い時・対象外の一覧が応答に無い時（古い応答）は、空として扱う', () => {
        expect(unplacedCounts(unplacedLists(null))).toEqual({ decide: 0, steel: 0, dismissed: 0 });
        expect(unplacedCounts(unplacedLists({ missing_symbols: [label('G1A')] }))).toEqual({ decide: 1, steel: 0, dismissed: 0 });
    });

    it('調べられなかった時（頁の文字が無い・位置を対応付けられない）は、0 件を「無い」と見せず、理由を言う', () => {
        const drawing = { id: 'd', page: 1, image_url: 'img' };
        const overlay = { x_scale: 1, x_offset: 0, y_scale: 1, y_offset: 0, source: 'members' as const };
        const summary = (checked?: boolean) => ({
            by_reason: { NOT_READ: 0, NOT_IN_SCHEDULE: 0, STEEL: 0 }, needs_decision: 0, dismissed: 0,
            ...(checked === undefined ? {} : { checked }),
        });
        // 調べられた・分からない（古い応答）時は、何も言わない
        expect(uncheckedNote({ drawing, overlay, missing_summary: summary(true) })).toBeNull();
        expect(uncheckedNote({ drawing, overlay, missing_summary: summary() })).toBeNull();
        expect(uncheckedNote({ drawing, overlay })).toBeNull();
        expect(uncheckedNote(null)).toBeNull();
        // 調べられなかった時は、分かる範囲で理由を言う
        expect(uncheckedNote({ drawing, overlay, missing_summary: summary(false) }))
            .toBe('図面から文字を取り出せないので、調べられませんでした（文字の情報が無い図面です）');
        expect(uncheckedNote({ drawing, overlay: null, missing_summary: summary(false) }))
            .toBe('図面と部材の位置を対応付けられないので、調べられませんでした');
        expect(uncheckedNote({ drawing: null, overlay: null, missing_summary: summary(false) }))
            .toBe('この階の部材に原図の記録が無いので、調べていません');
    });

    it('原図の印は、開いている間は選んでいる表示、閉じている間は「決めるもの」', () => {
        expect(shownView(CLOSED_UNPLACED_UI)).toBe('decide');
        expect(shownView({ open: false, view: 'steel' })).toBe('decide');
        expect(shownView({ open: true, view: 'steel' })).toBe('steel');
        expect(shownView({ open: true, view: 'dismissed' })).toBe('dismissed');
    });
});

describe('行のまとめ方（符号ごと）', () => {
    it('「同じ符号」は、サーバーと同じ形（全角を半角に・空白とハイフンの類を除く）で比べる。大文字と小文字は区別する', () => {
        expect(symbolKey('G1A')).toBe('G1A');
        expect(symbolKey('Ｇ１Ａ')).toBe('G1A');
        expect(symbolKey('G-1A')).toBe('G1A');
        expect(symbolKey('C 1')).toBe('C1');
        expect(symbolKey('FG_1')).toBe('FG1');
        expect(symbolKey('CS・20')).toBe('CS20');
        expect(symbolKey('Ｃ－１')).toBe('C1');
        expect(symbolKey('C‐1')).toBe('C1');
        // 大梁 B1 と小梁 b1 は別の符号（サーバーの対象外の印も、図面どおりの大文字・小文字で当てる）
        expect(symbolKey('b1')).toBe('b1');
        expect(symbolKey('b1')).not.toBe(symbolKey('B1'));
    });

    it('同じ符号・同じ理由を 1 行にまとめ、数を出す。理由は、符号表にあるのに部材が無い符号を先に並べる', () => {
        const groups = groupSymbols([
            label('CS20', { reason: 'NOT_IN_SCHEDULE', reason_text: NOT_IN_SCHEDULE_TEXT, ...at(0.3, 0.3, 4, 5) }),
            label('B2', at(0.2, 0.2)),
            label('G1A', at(0.11, 0.205)),
            label('G1A', at(0.5, 0.5)),
            label('G1A', at(0.7, 0.5)),
        ]);
        expect(groups.map(group => [group.label, group.items.length, group.reasonText])).toEqual([
            ['B2', 1, NOT_READ_TEXT],
            ['G1A', 3, NOT_READ_TEXT],
            ['CS20', 1, NOT_IN_SCHEDULE_TEXT],
        ]);
        expect(new Set(groups.map(group => group.key)).size).toBe(3);
        // 位置の欄: 1 か所なら位置、複数なら数
        expect(groups.map(placeText)).toEqual(['東西 1.5 m・南北 2.25 m', '3 か所', '東西 4 m・南北 5 m']);
    });

    it('全角・ハイフンだけが違う書き方は同じ行にまとめ、見出しに図面どおりの書き方を並べる。大文字と小文字は別の行', () => {
        const groups = groupSymbols([
            label('B1', at(0.1, 0.1)), label('b1', at(0.2, 0.2)), label('B-1', at(0.3, 0.3)),
            label('Ｂ１', at(0.4, 0.4)), label('b1', at(0.5, 0.5)),
        ]);
        expect(groups.map(group => [group.label, group.items.length])).toEqual([['B1・B-1・Ｂ１', 3], ['b1', 2]]);
        // まとめて対象外にする時に送る符号は、その行の符号（サーバーは同じ形で比べるので、行の全部に当たる）
        expect(dismissBody(groups[0], ALL_SAME_SYMBOL, '注記')).toStrictEqual({ symbol: 'B1', reason: '注記', all_same_symbol: true });
        expect(dismissBody(groups[1], ALL_SAME_SYMBOL, '注記')).toStrictEqual({ symbol: 'b1', reason: '注記', all_same_symbol: true });
    });

    it('位置の文は、部材の表と同じ数字（小数 3 桁まで・余分な 0 は出さない）', () => {
        expect(positionText({ x: 12.3, y: 4.5 })).toBe('東西 12.3 m・南北 4.5 m');
        expect(positionText({ x: -3.14159, y: 0 })).toBe('東西 -3.142 m・南北 0 m');
        expect(positionText({ x: 10, y: 2.5 })).toBe('東西 10 m・南北 2.5 m');
    });

    it('位置の鍵は、符号と頁の上の位置で決まる（同じ符号でも位置が違えば別）', () => {
        expect(positionKey(label('G1A'))).toBe('G1A@0.11,0.205');
        expect(positionKey(label('G-1A'))).toBe('G1A@0.11,0.205');
        expect(positionKey(label('g1a'))).toBe('g1a@0.11,0.205');
        expect(positionKey(label('G1A', at(0.5, 0.5)))).not.toBe(positionKey(label('G1A')));
        expect(positionKey(label('G1A'))).not.toBe(ALL_SAME_SYMBOL);
    });

    it('対象外にしたものは、対象外にした 1 回ごと（同じ印）に 1 行。理由は人が入れた文', () => {
        const groups = groupDismissed([
            dismissed('B5', { dismissed_id: 'd1', dismissed_reason: '部材の符号ではない（注記・凡例）', ...at(0.1, 0.1) }),
            dismissed('C9', { dismissed_id: 'd2', dismissed_scope: 'label', dismissed_reason: 'この位置には部材を作らない', ...at(0.6, 0.6, 7, 8) }),
            dismissed('B5', { dismissed_id: 'd1', dismissed_reason: '部材の符号ではない（注記・凡例）', ...at(0.2, 0.2) }),
            dismissed('C9', { dismissed_id: 'd3', dismissed_scope: 'label', dismissed_reason: '凡例', ...at(0.8, 0.8, 9, 8) }),
        ]);
        expect(groups.map(group => [group.label, group.items.length, group.reasonText, group.dismissedId, group.scope])).toEqual([
            ['B5', 2, '部材の符号ではない（注記・凡例）', 'd1', 'symbol'],
            ['C9', 1, 'この位置には部材を作らない', 'd2', 'label'],
            ['C9', 1, '凡例', 'd3', 'label'],
        ]);
        expect(new Set(groups.map(group => group.key)).size).toBe(3);
        expect(groups.map(placeText)).toEqual(['2 か所', '東西 7 m・南北 8 m', '東西 9 m・南北 8 m']);
    });
});

describe('部材として足す時に送る内容', () => {
    const sample = { id: 'm2', name: 'G1A', type: 'GIR', width: 6, depth: 0.4, height: 0.7, pos_x: 3, pos_y: 0, pos_z: 2.65 } as Member;
    const item = label('G1A', { x: 12.345, y: -4.5, sample_member_id: 'm2' });

    it('名前は符号、位置は符号のある所、寸法は同じ符号の部材から。選んだ種類を付ける', () => {
        expect(newMemberBody(item, sample, { type: 'BEM', sideClass: '', bottomClass: '' })).toStrictEqual({
            type: 'BEM', name: 'G1A', width: 6, depth: 0.4, height: 0.7, pos_x: 12.345, pos_y: -4.5, pos_z: 2.65,
        });
    });

    it('同じ符号の部材が無ければ、寸法は空のまま（推測で入れない）', () => {
        expect(newMemberBody(item, undefined, { type: 'GIR', sideClass: '', bottomClass: '' })).toStrictEqual({
            type: 'GIR', name: 'G1A', width: null, depth: null, height: null, pos_x: 12.345, pos_y: -4.5, pos_z: 0,
        });
    });

    it('選んだ区分だけを付ける（指定なしは送らない）', () => {
        expect(newMemberBody(item, sample, { type: 'SLB', sideClass: 'EXPOSED', bottomClass: 'FERRO_DECK' }))
            .toMatchObject({ type: 'SLB', side_class: 'EXPOSED', bottom_class: 'FERRO_DECK' });
        const bottomOnly = newMemberBody(item, sample, { type: 'SLB', sideClass: '', bottomClass: 'FERRO_DECK' });
        expect(bottomOnly).toMatchObject({ bottom_class: 'FERRO_DECK' });
        expect(bottomOnly).not.toHaveProperty('side_class');
        const sideOnly = newMemberBody(item, sample, { type: 'SLB', sideClass: 'EXPOSED', bottomClass: '' });
        expect(sideOnly).toMatchObject({ side_class: 'EXPOSED' });
        expect(sideOnly).not.toHaveProperty('bottom_class');
    });

    it('名前は図面どおりの書き方のまま（まとめた行の見出しではなく、その位置の符号）', () => {
        expect(newMemberBody(label('b1'), undefined, { type: 'BEM', sideClass: '', bottomClass: '' }).name).toBe('b1');
    });

    it('その行の位置すべての内容を、位置の順に並べて作る（1 回の通信でまとめて送る分）', () => {
        const group = groupSymbols([
            label('G1A', { x: 1, y: 2, page_x: 0.11, sample_member_id: 'm2' }),
            label('G-1A', { x: 7, y: 2, page_x: 0.31, sample_member_id: 'm2' }),
            label('G1A', { x: 13, y: 2, page_x: 0.51, sample_member_id: 'gone' }),
        ])[0];
        const choice = { type: 'BEM', sideClass: '', bottomClass: 'FERRO_DECK' };
        expect(newMemberBodies(group, [sample], choice)).toStrictEqual([
            { type: 'BEM', name: 'G1A', width: 6, depth: 0.4, height: 0.7, pos_x: 1, pos_y: 2, pos_z: 2.65, bottom_class: 'FERRO_DECK' },
            { type: 'BEM', name: 'G-1A', width: 6, depth: 0.4, height: 0.7, pos_x: 7, pos_y: 2, pos_z: 2.65, bottom_class: 'FERRO_DECK' },
            // 見本の部材が見つからない位置は、寸法を空のままにする
            { type: 'BEM', name: 'G1A', width: null, depth: null, height: null, pos_x: 13, pos_y: 2, pos_z: 0, bottom_class: 'FERRO_DECK' },
        ]);
    });

    it('種類の候補の出どころを言う。決められなかった時は、選び直しを求める', () => {
        expect(typeSourceNote(label('G1A', { type_source: 'schedule' }))).toEqual({ text: '種類は符号表から入れています', caution: false });
        expect(typeSourceNote(label('G1A', { type_source: 'sample' }))).toEqual({ text: '種類は同じ符号の部材に合わせています', caution: false });
        expect(typeSourceNote(label('G1A', { type_source: 'prefix' }))).toEqual({ text: '種類は符号の頭文字から入れています。確かめてください', caution: false });
        expect(typeSourceNote(label('G1A', { type_source: null }))).toEqual({ text: '種類を決められませんでした。選び直してください', caution: true });
    });
});

describe('対象外にする時に送る内容', () => {
    const three = groupSymbols([label('G1A', at(0.11, 0.205)), label('G1A', at(0.5, 0.5)), label('G1A', at(0.7, 0.5))])[0];
    const single = groupSymbols([label('CS20', { reason: 'NOT_IN_SCHEDULE', ...at(0.33333, 0.44444) })])[0];

    it('複数ある符号をまとめて対象外にする時は、all_same_symbol を付け、位置は送らない', () => {
        expect(dismissBody(three, ALL_SAME_SYMBOL, ' この位置には部材を作らない ')).toStrictEqual({
            symbol: 'G1A', reason: 'この位置には部材を作らない', all_same_symbol: true,
        });
    });

    it('複数ある符号のうち 1 か所だけの時は、その項目の page_x・page_y を送る', () => {
        expect(dismissBody(three, positionKey(three.items[1]), '凡例の符号')).toStrictEqual({
            symbol: 'G1A', reason: '凡例の符号', all_same_symbol: false, page_x: 0.5, page_y: 0.5,
        });
    });

    it('1 か所だけの行は、範囲が「すべて」か、その 1 か所の時に、その 1 か所の位置を送る', () => {
        const expected = { symbol: 'CS20', reason: '注記', all_same_symbol: false, page_x: 0.33333, page_y: 0.44444 };
        expect(dismissBody(single, ALL_SAME_SYMBOL, '注記')).toStrictEqual(expected);
        expect(dismissBody(single, positionKey(single.items[0]), '注記')).toStrictEqual(expected);
    });

    it('一覧が変わって 1 か所だけになった行で、選んでいた位置が残った 1 か所と違う時は、送らない（位置の取り違え）', () => {
        // 「2 か所目だけ」を選んだ後に、その 2 か所目が一覧から無くなり、行が 1 か所目だけになった
        const [first, second] = three.items;
        const afterReload = groupSymbols([first])[0];
        expect(afterReload.key).toBe(three.key);
        expect(dismissBody(afterReload, positionKey(second), '凡例の符号')).toBeNull();
        expect(scopeListed(afterReload, positionKey(second))).toBe(false);
        // 残った 1 か所を選んでいた時・「すべて」を選んでいた時は、その 1 か所を送る
        const expected = { symbol: 'G1A', reason: '凡例の符号', all_same_symbol: false, page_x: 0.11, page_y: 0.205 };
        expect(dismissBody(afterReload, positionKey(first), '凡例の符号')).toStrictEqual(expected);
        expect(dismissBody(afterReload, ALL_SAME_SYMBOL, '凡例の符号')).toStrictEqual(expected);
    });

    it('選んでいる範囲が今の一覧にあるかを見分ける（「すべて」は行がある限りある。位置は、行に残っている時だけ）', () => {
        expect(scopeListed(three, ALL_SAME_SYMBOL)).toBe(true);
        expect(scopeListed(three, positionKey(three.items[2]))).toBe(true);
        expect(scopeListed(three, 'G1A@9,9')).toBe(false);
        expect(scopeListed(single, ALL_SAME_SYMBOL)).toBe(true);
        expect(scopeListed(single, positionKey(three.items[0]))).toBe(false);
        // 行そのものが一覧から無くなった時は、どの範囲も無い
        expect(scopeListed(undefined, ALL_SAME_SYMBOL)).toBe(false);
        expect(scopeListed(null, positionKey(three.items[0]))).toBe(false);
    });

    it('理由が空（空白だけ）の時・選んだ位置が一覧に無い時は、送らない', () => {
        expect(dismissBody(three, ALL_SAME_SYMBOL, '')).toBeNull();
        expect(dismissBody(three, ALL_SAME_SYMBOL, ' 　 ')).toBeNull();
        expect(dismissBody(single, ALL_SAME_SYMBOL, '')).toBeNull();
        expect(dismissBody(three, 'G1A@9,9', '理由')).toBeNull();
        expect(dismissBody(single, 'G1A@9,9', '理由')).toBeNull();
    });
});
