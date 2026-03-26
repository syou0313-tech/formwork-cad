-- キャリブレーション機能のためのprojectsテーブル拡張
-- Phase 1-A: 簡易キャリブレーション機能

-- projectsテーブルにキャリブレーション関連カラムを追加
ALTER TABLE projects
ADD COLUMN IF NOT EXISTS scale FLOAT DEFAULT 1.0,
ADD COLUMN IF NOT EXISTS calibration_point1_x FLOAT,
ADD COLUMN IF NOT EXISTS calibration_point1_y FLOAT,
ADD COLUMN IF NOT EXISTS calibration_point2_x FLOAT,
ADD COLUMN IF NOT EXISTS calibration_point2_y FLOAT,
ADD COLUMN IF NOT EXISTS calibration_distance FLOAT;

-- カラムの説明を追加
COMMENT ON COLUMN projects.scale IS 'スケール（mm/pixel）: 1ピクセルが何mmに相当するか';
COMMENT ON COLUMN projects.calibration_point1_x IS 'キャリブレーション始点のX座標（ピクセル）';
COMMENT ON COLUMN projects.calibration_point1_y IS 'キャリブレーション始点のY座標（ピクセル）';
COMMENT ON COLUMN projects.calibration_point2_x IS 'キャリブレーション終点のX座標（ピクセル）';
COMMENT ON COLUMN projects.calibration_point2_y IS 'キャリブレーション終点のY座標（ピクセル）';
COMMENT ON COLUMN projects.calibration_distance IS '既知の距離（mm）: 2点間の実寸距離';

-- 既存のプロジェクトにデフォルト値を設定
UPDATE projects
SET scale = 1.0
WHERE scale IS NULL;
