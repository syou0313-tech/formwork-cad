/** 部材の項目の日本語名と値の見せ方のうち、面ごとの型枠の区分（2026-11-11）。 */
import { describe, expect, it } from 'vitest';
import { memberFieldLabel, memberFieldValueText } from './memberFieldLabels';

describe('面ごとの型枠の区分の見せ方', () => {
    it('項目名は「側面の区分」「底面の区分」', () => {
        expect(memberFieldLabel('side_class')).toBe('側面の区分');
        expect(memberFieldLabel('bottom_class')).toBe('底面の区分');
    });

    it('空は「未入力」でなく「指定なし」（決まり・既定に従うという選択）', () => {
        expect(memberFieldValueText('side_class', null, null)).toBe('指定なし');
        expect(memberFieldValueText('bottom_class', null, undefined)).toBe('指定なし');
        // ほかの項目の空の見せ方は変えない
        expect(memberFieldValueText('bottom_face_policy', null, null)).toBe('自動');
        expect(memberFieldValueText('width', null, null)).toBe('未入力');
    });

    it('最初からある区分は名前で見せる。案件で足した区分はコードのまま（名前は案件の一覧にしか無い）', () => {
        expect(memberFieldValueText('side_class', null, 'EXPOSED')).toBe('打放型枠');
        expect(memberFieldValueText('bottom_class', null, 'NORMAL')).toBe('普通型枠');
        expect(memberFieldValueText('bottom_class', null, 'FERRO_DECK')).toBe('FERRO_DECK');
    });
});
