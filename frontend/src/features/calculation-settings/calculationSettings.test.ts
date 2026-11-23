/** 積算の設定の、今の値の決め方と保存する内容（2026-11-11）。 */
import { describe, expect, it } from 'vitest';
import {
    CALCULATION_SETTINGS, changedSettings, choiceText, resetSettings, resolveCalculationSettings,
    settingsDifferentFromDefault,
} from './calculationSettings';

const DEFAULTS = {
    structure_type: 'rahmen',
    same_type_order: 'ew_first',
    foundation_beam_column: 'column_through',
    cross_floor_contacts: true,
    lowest_column_bottom: 'standard',
    slab_beam_contact: 'deduct',
};

describe('積算の設定の定義', () => {
    it('6 つの設定を、基準どおりの既定と説明・基準の箇所つきで持つ', () => {
        expect(CALCULATION_SETTINGS.map(d => d.key)).toEqual(Object.keys(DEFAULTS));
        for (const definition of CALCULATION_SETTINGS) {
            expect(definition.fallbackDefault).toBe(DEFAULTS[definition.key]);
            // 最下階の柱と基礎柱だけ 3 択（基準どおり・基礎柱は数えない・階の床から）
            expect(definition.choices).toHaveLength(definition.key === 'lowest_column_bottom' ? 3 : 2);
            expect(definition.explanation.length).toBeGreaterThan(0);
            expect(definition.reference.length).toBeGreaterThan(0);
        }
    });
});

describe('resolveCalculationSettings', () => {
    it('サーバーの値と既定を優先する（案件の settings より）', () => {
        const state = resolveCalculationSettings(
            { structure_type: { value: 'wall', default: 'rahmen' }, cross_floor_contacts: { value: false, default: true } },
            { structure_type: 'rahmen', cross_floor_contacts: true },
        );
        expect(state.structure_type).toEqual({ value: 'wall', default: 'rahmen' });
        expect(state.cross_floor_contacts).toEqual({ value: false, default: true });
        // サーバーが返さないキーは settings、それも無ければ既定
        expect(state.same_type_order).toEqual({ value: 'ew_first', default: 'ew_first' });
    });

    it('サーバーが返さない時は settings を読む。選択肢に無い値と未設定は既定（サーバーの resolve_* と同じ）', () => {
        const state = resolveCalculationSettings(undefined, {
            same_type_order: 'ns_first', cross_floor_contacts: 'false', foundation_beam_column: 'sideways',
        });
        expect(state.same_type_order.value).toBe('ns_first');
        // 文字列の 'false' は真偽値の偽ではない＝既定（判定する）
        expect(state.cross_floor_contacts.value).toBe(true);
        expect(state.foundation_beam_column.value).toBe('column_through');
        expect(state.structure_type.value).toBe('rahmen');
    });

    it('サーバーの値が選択肢に無くても、既定へ読み替えずにそのまま持つ', () => {
        const state = resolveCalculationSettings({ structure_type: { value: 'mixed' as never, default: 'rahmen' } }, {});
        expect(state.structure_type.value).toBe('mixed');
        expect(choiceText(CALCULATION_SETTINGS[0], 'mixed')).toBe('この画面に無い値（mixed）');
    });
});

describe('changedSettings', () => {
    it('今の値と違うキーだけを送る', () => {
        const state = resolveCalculationSettings(undefined, { structure_type: 'wall' });
        expect(changedSettings(state, {
            structure_type: 'wall', same_type_order: 'ns_first', cross_floor_contacts: true,
        })).toEqual({ same_type_order: 'ns_first' });
        expect(changedSettings(state, {})).toEqual({});
    });

    it('真偽値の偽も変更として送る', () => {
        const state = resolveCalculationSettings(undefined, {});
        expect(changedSettings(state, { cross_floor_contacts: false })).toEqual({ cross_floor_contacts: false });
    });
});

describe('resetSettings', () => {
    it('既定と違うキーと、settings に書かれたキーに null を送る', () => {
        const raw = { structure_type: 'wall', same_type_order: 'ew_first', safety_factor: 1.1 };
        const state = resolveCalculationSettings(undefined, raw);
        expect(resetSettings(state, raw)).toEqual({ structure_type: null, same_type_order: null });
    });

    it('すべて既定で何も書かれていなければ、送るものは無い', () => {
        const state = resolveCalculationSettings(undefined, {});
        expect(resetSettings(state, {})).toEqual({});
        expect(settingsDifferentFromDefault(state)).toEqual([]);
    });

    it('サーバーだけが既定と違うと言うキーも戻す', () => {
        const state = resolveCalculationSettings({ cross_floor_contacts: { value: false, default: true } }, undefined);
        expect(resetSettings(state, undefined)).toEqual({ cross_floor_contacts: null });
        expect(settingsDifferentFromDefault(state).map(d => d.key)).toEqual(['cross_floor_contacts']);
    });
});
