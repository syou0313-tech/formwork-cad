-- 座標スケール修正スクリプト
-- 問題: 座標がピクセル単位のまま保存されている
-- 解決: pixel_per_meter = 118 で割ってメートル単位に変換
-- 現在のスケール確認
SELECT 'Before Fix' as status,
    COUNT(*) as count,
    AVG(ST_Area(geometry)) as avg_area_m2,
    AVG(formwork_area_sqm) as avg_formwork_sqm
FROM spatial_columns;
-- 座標スケール修正（柱）
UPDATE spatial_columns
SET geometry = ST_Scale(
        geometry,
        1.0 / 118.0,
        -- pixel_per_meter で割る
        1.0 / 118.0,
        1.0
    );
-- 座標スケール修正（梁）
UPDATE spatial_beams
SET geometry = ST_Scale(
        geometry,
        1.0 / 118.0,
        1.0 / 118.0,
        1.0
    );
-- 座標スケール修正（壁）
UPDATE spatial_walls
SET geometry = ST_Scale(
        geometry,
        1.0 / 118.0,
        1.0 / 118.0,
        1.0
    );
-- 座標スケール修正（スラブ）
UPDATE spatial_slabs
SET geometry = ST_Scale(
        geometry,
        1.0 / 118.0,
        1.0 / 118.0,
        1.0
    );
-- 修正後のスケール確認
SELECT 'After Fix' as status,
    COUNT(*) as count,
    AVG(ST_Area(geometry)) as avg_area_m2,
    AVG(formwork_area_sqm) as avg_formwork_sqm
FROM spatial_columns;
-- 期待値確認（500mm × 500mm = 0.25 m²）
SELECT 'Expected' as status,
    '500mm × 500mm = 0.25 m²' as description,
    0.25 as expected_area_m2;