/**
 * 壁の質問の画面の決め（C4・2026-11-21）
 *
 * 固定する仕様:
 *   - 推奨を受ける答えは推奨の形のまま、種類に要る高さだけを送る（要らない高さを送るとサーバーが 422 で断る）
 *   - 直して答える入力は、サーバーと同じ範囲（0 より大きく 20,000mm 以下）で確かめる
 *   - まとめて受けるのは未回答で推奨のある区間だけ。1 回に送るのは 200 件まで
 *   - 「目が要る区間」は未回答・作れない・図面に無い・読み直し待ちと、推奨と違う答え
 */
import { describe, expect, it } from 'vitest';
import type { WallQuestionRow } from '@/services/api';
import {
    acceptItem, acceptable, chunks, draftItem, filtered, floorsOf, initialDraft, removeItem, sectionText, shapeText,
} from './wallQuestionsModel';

function row(extra: Partial<WallQuestionRow> = {}): WallQuestionRow {
    return {
        key: 'f2|Y1|X1|X2', floor_id: 'f2', floor_name: '2F', line: 'Y1', start: 'X1', end: 'X2',
        sources: ['band', 'elevation'], answer: null,
        recommended: { kind: 'koshi', koshi_mm: 650, koshi_from: 'floor' },
        recommended_from: { drawing_id: 'd1', pages: [3] }, recommended_ask: null, differs: false,
        state: 'unanswered', state_code: null, state_reason: null, ...extra,
    };
}

describe('壁の質問の決め', () => {
    it('答えの形を言葉にする', () => {
        expect(shapeText({ kind: 'full' })).toBe('全高の壁');
        expect(shapeText({ kind: 'koshi', koshi_mm: 650, koshi_from: 'floor' })).toBe('腰壁（腰壁 650mm（その階の床（FL）から））');
        expect(shapeText({ kind: 'koshi_tare', koshi_mm: 900, tare_mm: 1200, koshi_from: 'bottom' }))
            .toBe('腰壁と垂壁（腰壁 900mm（壁の下端から）・垂壁 1,200mm）');
        expect(sectionText(row())).toBe('2F Y1 通り X1〜X2');
    });

    it('推奨を受ける答えは、種類に要る高さだけを送る', () => {
        expect(acceptItem(row())).toEqual({
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'koshi', koshi_mm: 650, koshi_from: 'floor',
            reason: '軸組図の下書き（推奨の答え）を受けた',
        });
        // 全高の推奨に高さの欄（null）があっても送らない
        const full = acceptItem(row({ recommended: { kind: 'full', koshi_mm: null, tare_mm: null, koshi_from: null } }));
        expect(full).toEqual({ floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'full',
            reason: '軸組図の下書き（推奨の答え）を受けた' });
        expect(acceptItem(row({ recommended: null }))).toBeNull();
        expect(removeItem(row())).toEqual({ floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: null });
    });

    it('入力の初期値は人の答え → 推奨 → 全高の順', () => {
        expect(initialDraft(row()).kind).toBe('koshi');
        expect(initialDraft(row()).koshiMm).toBe('650');
        const answered = row({ answer: { kind: 'tare', tare_mm: 400, reason: '現地確認' } });
        expect(initialDraft(answered)).toMatchObject({ kind: 'tare', tareMm: '400', reason: '現地確認' });
        expect(initialDraft(row({ recommended: null })).kind).toBe('full');
    });

    it('直して答える入力を、サーバーと同じ範囲で確かめる', () => {
        const draft = { kind: 'koshi_tare' as const, koshiMm: '1150', tareMm: '', koshiFrom: 'floor' as const, thicknessMm: '',
            reason: ' 図面 ', lengthMm: '', rangeFrom: '', offsetMm: '' };
        expect(draftItem(row(), draft)).toEqual({ error: '垂壁の高さは 0 より大きく 20,000mm 以下で入れてください' });
        expect(draftItem(row(), { ...draft, tareMm: '0' })).toHaveProperty('error');
        expect(draftItem(row(), { ...draft, tareMm: '20001' })).toHaveProperty('error');
        expect(draftItem(row(), { ...draft, koshiMm: 'abc', tareMm: '300' })).toEqual(
            { error: '腰壁の高さは 0 より大きく 20,000mm 以下で入れてください' });
        expect(draftItem(row(), { ...draft, tareMm: '300' })).toEqual({ item: {
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'koshi_tare', koshi_mm: 1150, koshi_from: 'floor',
            tare_mm: 300, reason: '図面',
        } });
        // 全高は高さを送らない（入力欄に値が残っていても）
        expect(draftItem(row(), { ...draft, kind: 'full', tareMm: '300' })).toEqual({ item: {
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'full', reason: '図面' } });
        expect(draftItem(row(), { ...draft, kind: 'full', reason: 'あ'.repeat(501) })).toHaveProperty('error');
    });

    it('壁の厚さは任意で、入れた時だけサーバーと同じ範囲で確かめて送る（伏図に帯が無い区間・2026-11-22）', () => {
        const draft = { kind: 'tare' as const, koshiMm: '', tareMm: '490', koshiFrom: 'floor' as const, thicknessMm: '180',
            reason: '', lengthMm: '', rangeFrom: '', offsetMm: '' };
        expect(draftItem(row(), draft)).toEqual({ item: {
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'tare', tare_mm: 490, thickness_mm: 180, reason: '' } });
        expect(draftItem(row(), { ...draft, thicknessMm: '0' })).toEqual(
            { error: '壁の厚さは 0 より大きく 3,000mm 以下で入れてください' });
        expect(draftItem(row(), { ...draft, thicknessMm: '3001' })).toHaveProperty('error');
        expect(draftItem(row(), { ...draft, thicknessMm: ' ' })).toEqual({ item: {
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'tare', tare_mm: 490, reason: '' } });
        const answered = row({ answer: { kind: 'tare', tare_mm: 490, thickness_mm: 180 } });
        expect(initialDraft(answered).thicknessMm).toBe('180');
        expect(initialDraft(row()).thicknessMm).toBe('');
        expect(shapeText({ kind: 'tare', tare_mm: 490, thickness_mm: 180 })).toBe('垂壁（垂壁 490mm・厚さ 180mm）');
    });

    it('一部だけの壁の範囲（長さ・どちらの端から・空き）を言葉にし、推奨を受ける時も直す時も落とさない', () => {
        // 2026-11-23 第 83 回: 軸組図の下書きが一部だけの網掛けから範囲を推奨する。落とすと区間いっぱいの壁になる
        const part = { kind: 'koshi' as const, koshi_mm: 650, koshi_from: 'floor' as const,
            length_mm: 3701, range_from: 'X2', offset_mm: 0 };
        expect(shapeText(part)).toBe('腰壁（腰壁 650mm（その階の床（FL）から）・一部だけ 長さ 3,701mm〈X2 の端から〉）');
        expect(shapeText({ kind: 'full', length_mm: 2000, range_from: 'X1', offset_mm: 2000 }))
            .toBe('全高の壁（一部だけ 長さ 2,000mm〈X1 の端から 2,000mm 空けて〉）');
        expect(shapeText({ kind: 'full', length_mm: 2000 })).toBe('全高の壁（一部だけ 長さ 2,000mm）');
        expect(acceptItem(row({ recommended: part }))).toEqual({
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'koshi', koshi_mm: 650, koshi_from: 'floor',
            length_mm: 3701, range_from: 'X2', offset_mm: 0, reason: '軸組図の下書き（推奨の答え）を受けた',
        });
        const answered = row({ answer: { ...part, reason: '人' } });
        const draft = initialDraft(answered);
        expect(draftItem(answered, { ...draft, koshiMm: '700' })).toEqual({ item: {
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'koshi', koshi_mm: 700, koshi_from: 'floor',
            length_mm: 3701, range_from: 'X2', offset_mm: 0, reason: '人' } });
        expect(draft).toMatchObject({ lengthMm: '3701', rangeFrom: 'X2', offsetMm: '0' });
        // 範囲の無い答えには足さない
        expect(draftItem(row({ recommended: null }), initialDraft(row({ recommended: null })))).toEqual({ item: {
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'full', reason: '' } });
    });

    it('一部だけの壁の長さ・測る端・空きを入力から送り、サーバーと同じ範囲で確かめる', () => {
        // 2026-11-23 第 84 回: 入力の欄を足した。長さを空にすると区間いっぱいの壁（端と空きは送らない）
        const r = row({ recommended: null });
        const draft = initialDraft(r);
        expect(draft).toMatchObject({ lengthMm: '', rangeFrom: '', offsetMm: '' });
        expect(draftItem(r, { ...draft, lengthMm: '2400', rangeFrom: 'X2', offsetMm: '500' })).toEqual({ item: {
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'full',
            length_mm: 2400, range_from: 'X2', offset_mm: 500, reason: '' } });
        // 端を選ばなければ送らない（柱の面のある端が 1 つだけならサーバーがその端から測る）・空きの空欄は送らない
        expect(draftItem(r, { ...draft, lengthMm: '2400' })).toEqual({ item: {
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'full', length_mm: 2400, reason: '' } });
        expect(draftItem(r, { ...draft, offsetMm: '500' }))
            .toEqual({ error: 'どちらの端から・端からの空きは、壁の長さと一緒に入れてください' });
        expect(draftItem(r, { ...draft, rangeFrom: 'X1' }))
            .toEqual({ error: 'どちらの端から・端からの空きは、壁の長さと一緒に入れてください' });
        expect(draftItem(r, { ...draft, lengthMm: '0' }))
            .toEqual({ error: '壁の長さは 0 より大きく 100,000mm 以下で入れてください' });
        expect(draftItem(r, { ...draft, lengthMm: '100001' }))
            .toEqual({ error: '壁の長さは 0 より大きく 100,000mm 以下で入れてください' });
        expect(draftItem(r, { ...draft, lengthMm: '2400', offsetMm: '-1' }))
            .toEqual({ error: '端からの空きは 0 以上 100,000mm 以下で入れてください' });
        expect(draftItem(r, { ...draft, lengthMm: '2400', rangeFrom: 'X9' }))
            .toEqual({ error: 'どちらの端からは、区間の端の通り（X1 か X2）で選んでください' });
        // 答えの範囲を消すと区間いっぱいに戻る
        const answered = row({ answer: { kind: 'full', length_mm: 3701, range_from: 'X2', offset_mm: 0 } });
        expect(draftItem(answered, { ...initialDraft(answered), lengthMm: '', rangeFrom: '', offsetMm: '' })).toEqual({ item: {
            floor_id: 'f2', line: 'Y1', start: 'X1', end: 'X2', kind: 'full', reason: '' } });
    });

    it('まとめて受けるのは未回答で推奨のある区間だけ・200 件ごとに分ける', () => {
        const rows = [row(), row({ key: 'b', answer: { kind: 'full' } }), row({ key: 'c', recommended: null })];
        expect(acceptable(rows).map(r => r.key)).toEqual(['f2|Y1|X1|X2']);
        expect(chunks(Array.from({ length: 401 }, (_, i) => i)).map(c => c.length)).toEqual([200, 200, 1]);
    });

    it('目が要る区間・推奨のある未回答・答えた区間で絞り、階でも絞る', () => {
        const rows = [
            row(),
            row({ key: 'built', answer: { kind: 'full' }, state: 'built' }),
            row({ key: 'differs', answer: { kind: 'full' }, state: 'built', differs: true }),
            row({ key: 'ask', answer: { kind: 'koshi', koshi_mm: 99 }, state: 'ask', floor_id: 'f3', floor_name: '3F' }),
        ];
        expect(filtered(rows, 'look', null).map(r => r.key)).toEqual(['f2|Y1|X1|X2', 'differs', 'ask']);
        expect(filtered(rows, 'recommended', null).map(r => r.key)).toEqual(['f2|Y1|X1|X2']);
        expect(filtered(rows, 'answered', 'f2').map(r => r.key)).toEqual(['built', 'differs']);
        expect(filtered(rows, 'all', 'f3').map(r => r.key)).toEqual(['ask']);
        expect(floorsOf(rows)).toEqual([{ id: 'f2', name: '2F', count: 3 }, { id: 'f3', name: '3F', count: 1 }]);
    });
});
