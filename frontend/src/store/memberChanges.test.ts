import { describe, expect, it } from 'vitest';
import { applyChanges, expectedFor, historyValues, isZeroAreaOutline, memberDiff, sameValue, sendableChanges } from './memberChanges';

describe('変更の差分', () => {
    const member = { id: 'm', width: 0.6, name: 'C1', geometry: 'POLYGON((0 0,1 0,1 1,0 1,0 0))', isDirty: true, formwork_area: 3, is_anchor: true,
        properties: { riser: 200, input_confirmation: { x: 1 }, human_modified: true, input_review: { note: 'a', dimensions_checked: true } } };

    it('許可一覧にない項目と undefined は落とす（isDirty・面積・is_anchor・id・input_status）', () => {
        expect(memberDiff(member, { isDirty: false, formwork_area: 9, is_anchor: false, id: 'x', input_status: {}, geometry: undefined, width: 0.7 }))
            .toEqual({ width: 0.7 });
    });
    it('今の値と同じ項目は送らない。0 と未入力は別', () => {
        expect(memberDiff(member, { width: 0.6, name: 'C1' })).toEqual({});
        expect(memberDiff({ width: null }, { width: 0 })).toEqual({ width: 0 });
    });
    it('properties はキー単位。消えたキーは null、サーバー管理のキーは送らない', () => {
        expect(memberDiff(member, { properties: { tread: 280, input_review: { dimensions_checked: true, note: 'a' } } }))
            .toEqual({ properties: { riser: null, tread: 280 } });
    });
    it('確認済みにする道は入力確認だけ', () => {
        expect(memberDiff({ is_confirmed: false }, { is_confirmed: true })).toEqual({});
        expect(memberDiff({ is_confirmed: true }, { is_confirmed: false })).toEqual({ is_confirmed: false });
    });
    it('面ごとの型枠の区分は送る。指定なしへ戻す null も変更として送り、同じ値は送らない', () => {
        expect(memberDiff({ side_class: null, bottom_class: 'FERRO_DECK' }, { side_class: 'EXPOSED', bottom_class: null }))
            .toEqual({ side_class: 'EXPOSED', bottom_class: null });
        // 読み込んだ部材に項目が無い（未設定）時と null は同じ「指定なし」
        expect(memberDiff({}, { side_class: null, bottom_class: null })).toEqual({});
        expect(memberDiff({ bottom_class: 'FERRO_DECK' }, { bottom_class: 'FERRO_DECK' })).toEqual({});
        expect(expectedFor({ bottom_class: 'FERRO_DECK' }, { side_class: 'EXPOSED', bottom_class: null }))
            .toEqual({ side_class: null, bottom_class: 'FERRO_DECK' });
    });
    it('partial は渡したキーだけ見る', () => {
        expect(memberDiff(member, { properties: { tread: 280 } }, { partialProperties: true })).toEqual({ properties: { tread: 280 } });
    });
    it('見ていた値は全項目を返し、無かったキーは null', () => {
        expect(expectedFor(member, { width: 1, depth: 2, properties: { riser: null, tread: 1 } }))
            .toEqual({ width: 0.6, depth: null, properties: { riser: 200, tread: null } });
    });
    it('重ねる時、properties の null はキーの削除', () => {
        expect(applyChanges({ width: 1, properties: { a: 1, b: 2 } }, { width: 2, properties: { a: null, c: 3 } }))
            .toEqual({ width: 2, properties: { b: 2, c: 3 } });
    });
    it('値の比較: null と未定義は同じ、配列とオブジェクトは中身で比べる', () => {
        expect(sameValue(undefined, null)).toBe(true);
        expect(sameValue(0, null)).toBe(false);
        expect(sameValue([0, 1], [0, 1])).toBe(true);
        expect(sameValue({ a: 1, b: 2 }, { b: 2, a: 1 })).toBe(true);
    });
});

describe('輪郭', () => {
    it('面積 0 と空を見分ける。読めない形は判断しない', () => {
        expect(isZeroAreaOutline('POLYGON((0 0,0 0,0 0,0 0,0 0))')).toBe(true);
        expect(isZeroAreaOutline('POLYGON((0 0,5 0,5 0,0 0,0 0))')).toBe(true);
        expect(isZeroAreaOutline('POLYGON EMPTY')).toBe(true);
        expect(isZeroAreaOutline('POLYGON((0 0,2 0,2 2,0 2,0 0))')).toBe(false);
        expect(isZeroAreaOutline('MULTIPOLYGON(((0 0,2 0,2 2,0 0)))')).toBe(false);
        expect(isZeroAreaOutline(null)).toBe(false);
    });
    it('面積 0 の輪郭を送らず、作り直しの null にする', () => {
        expect(sendableChanges({ geometry: 'POLYGON((0 0,0 0,0 0,0 0,0 0))', width: 1 })).toEqual({ geometry: null, width: 1 });
        const keep = { geometry: 'POLYGON((0 0,2 0,2 2,0 2,0 0))' };
        expect(sendableChanges(keep)).toBe(keep);
    });
});

describe('取り消しの値', () => {
    it('before は送った見ていた値、after は応答の値（null が 0 に正規化された値）', () => {
        expect(historyValues({ width: null }, { changes: { width: null }, expected: { width: 0.6 } }, { width: 0 }))
            .toEqual({ before: { width: 0.6 }, after: { width: 0 } });
    });
    it('後の編集に上書きされて送られなかった項目は含めない', () => {
        expect(historyValues({ width: 2, depth: 1 }, { changes: { width: 3, depth: 1 }, expected: { width: 1, depth: 0.5 } }, { width: 3, depth: 1 }))
            .toEqual({ before: { depth: 0.5 }, after: { depth: 1 } });
    });
    it('元はキーが無かった properties は before が null', () => {
        expect(historyValues({ properties: { riser: 200 } }, { changes: { properties: { riser: 200 } }, expected: { properties: { riser: null } } }, { properties: { riser: 200 } }))
            .toEqual({ before: { properties: { riser: null } }, after: { properties: { riser: 200 } } });
    });
    it('値が変わらなければ何も積まない', () => {
        expect(historyValues({ width: 1 }, { changes: { width: 1 }, expected: { width: 1 } }, { width: 1 })).toBeNull();
    });
});
