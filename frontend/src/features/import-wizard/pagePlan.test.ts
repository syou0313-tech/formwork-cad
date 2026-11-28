import { describe, expect, it } from 'vitest';
import {
    type PlanPage, matchFloor, missingFloors, normalizeFloorLabel, parseElevation, toRole, unassignedPlanPages,
} from './pagePlan';

const page = (patch: Partial<PlanPage> & { page: number }): PlanPage => ({
    role: 'FLOOR_PLAN', floorLabel: null, floorId: null, floorElevation: null, floorElevationNote: null, ...patch,
});

describe('頁の計画の決まり', () => {
    it('頁の判定の答えを一括取込の役割へ寄せる（伏図・断面リスト・柱の符号の図・断面図・詳細図のほかは対象外）', () => {
        expect(['FLOOR_PLAN', 'SCHEDULE', 'COLUMN_KEY', 'SECTION', 'DETAIL', 'COVER_OR_NOTES', 'OTHER', null, undefined]
            .map(toRole)).toEqual(['FLOOR_PLAN', 'SCHEDULE', 'COLUMN_KEY', 'SECTION', 'DETAIL', 'SKIP', 'SKIP', 'SKIP', 'SKIP']);
    });

    it.each([
        ['2階', '2F'], ['２Ｆ', '2F'], ['2FL', '2F'], ['2', '2F'], [' 2 F ', '2F'], ['02F', '2F'], ['10階', '10F'],
        ['R', 'RF'], ['R階', 'RF'], ['RF', 'RF'], ['屋上階', 'RF'], ['屋根', 'RF'],
        ['B1', 'B1F'], ['b1階', 'B1F'], ['PH1F', 'PH1F'], ['PH階', 'PHF'], ['PHR階', 'PHRF'], ['M2階', 'M2F'],
        ['基礎', '基礎'], ['基礎階', '基礎'], ['ピット階', 'ピット'], ['A棟2階', 'A棟2F'],
    ])('階の表記 %s を %s に寄せる', (label, expected) => {
        expect(normalizeFloorLabel(label)).toBe(expected);
    });

    it('階の表記が無い時は null', () => {
        expect([null, undefined, '', '   '].map(normalizeFloorLabel)).toEqual([null, null, null, null]);
    });

    it('図面の階の表記に合う案件の階を選ぶ。合う階が無ければ null（別の階へ入れない）', () => {
        const floors = [{ id: 'f1', name: '1F' }, { id: 'f2', name: '2階' }, { id: 'fr', name: 'R階' }, { id: 'fk', name: '基礎' }];
        expect(matchFloor('2F', floors)?.id).toBe('f2');
        expect(matchFloor('R', floors)?.id).toBe('fr');
        expect(matchFloor('基礎', floors)?.id).toBe('fk');
        expect(matchFloor('3F', floors)).toBeNull();
        expect(matchFloor(null, floors)).toBeNull();
    });

    it('案件に無い階を、高さの候補と根拠つきで頁の順に並べる', () => {
        const floors = [{ id: 'f1', name: '1F' }];
        const pages = [
            page({ page: 37, floorLabel: '基礎' }),
            page({ page: 38, floorLabel: '1F', floorId: 'f1', floorElevation: 0 }),
            page({ page: 39, floorLabel: '2F', floorElevation: 5, floorElevationNote: '2FL=1FL+5,000' }),
            page({ page: 40, floorLabel: '3F', floorElevation: 9.5, floorElevationNote: '3FL=2FL+4,500' }),
            page({ page: 68, floorLabel: '3階' }),                       // 同じ階の 2 枚目（表記が違っても 1 つにまとめる）
            page({ page: 50, role: 'SCHEDULE', floorLabel: '4F' }),      // 伏図でない頁は数えない
            page({ page: 60, floorLabel: null }),                        // 階の表記が無い頁は作る階にしない
        ];
        expect(missingFloors(pages, floors)).toEqual([
            { name: '基礎', elevation: null, note: null, pages: [37] },
            { name: '2F', elevation: 5, note: '2FL=1FL+5,000', pages: [39] },
            { name: '3F', elevation: 9.5, note: '3FL=2FL+4,500', pages: [40, 68] },
        ]);
    });

    it('人が階を選んだ頁と、もう作ってある階は、作る階に入れない', () => {
        const floors = [{ id: 'f1', name: '1F' }, { id: 'f2', name: '2F' }];
        expect(missingFloors([
            page({ page: 39, floorLabel: '2F' }),                 // 階は未選択でも、合う階が案件にある
            page({ page: 40, floorLabel: '3F', floorId: 'f1' }),  // 人が 1F を選んだ
        ], floors)).toEqual([]);
    });

    it('階が決まっていない伏図の頁を挙げる', () => {
        expect(unassignedPlanPages([
            page({ page: 1, floorId: 'f1' }), page({ page: 2 }), page({ page: 3, role: 'SKIP' }),
            page({ page: 4, role: 'COLUMN_KEY' }), page({ page: 5, floorLabel: '3F' }),
        ])).toEqual([2, 5]);
    });

    it.each([
        ['5', 5], ['5.0', 5], ['-4.5', -4.5], ['+18.5', 18.5], ['１４', 14], [' 9.5 ', 9.5], ['0', 0],
        ['', null], ['5,000', null], ['5m', null], ['abc', null], ['501', null], ['-101', null], ['1e3', null],
    ])('高さの入力 %s は %s', (text, expected) => {
        expect(parseElevation(text)).toBe(expected);
    });
});
