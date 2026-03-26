-- テストデータ作成スクリプト (修正版)
-- 目的: 最小限の構造部材で型枠積算ロジックを検証
-- 1. プロジェクト作成
INSERT INTO projects (
        id,
        organization_id,
        name,
        description,
        created_at
    )
VALUES (
        'a0000000-0000-0000-0000-000000000001',
        'e487e7a7-dd7d-4f84-b016-17605e66e753',
        'ロジック検証テスト',
        '最小構成での型枠積算ロジック検証用',
        NOW()
    );
-- 2. フロア作成 (1FL, elevation=0)
INSERT INTO floors (id, project_id, name, elevation)
VALUES (
        'b0000000-0000-0000-0000-000000000001',
        'a0000000-0000-0000-0000-000000000001',
        '1F',
        0.0
    );
-- 3. メンバー作成
-- 3-1. 柱1 (C1): 500x500, h=3000, 位置(0,0)
-- 期待型枠面積 = 0.5 * 3.0 * 4面 = 6.0 m²
INSERT INTO members (
        id,
        floor_id,
        type,
        name,
        width,
        height,
        depth,
        pos_x,
        pos_y,
        pos_z,
        integrity_status,
        is_confirmed,
        is_locked,
        is_deleted
    )
VALUES (
        'c0000000-0000-0000-0000-000000000001',
        'b0000000-0000-0000-0000-000000000001',
        'COL',
        'C1',
        0.5,
        -- width (X方向) = 500mm
        3.0,
        -- height (Z方向) = 3000mm
        0.5,
        -- depth (Y方向) = 500mm
        0.0,
        -- pos_x
        0.0,
        -- pos_y
        0.0,
        -- pos_z
        'pending',
        false,
        false,
        false
    );
-- 3-2. 柱2 (C2): 500x500, h=3000, 位置(5,0)
-- 期待型枠面積 = 0.5 * 3.0 * 4面 = 6.0 m²
INSERT INTO members (
        id,
        floor_id,
        type,
        name,
        width,
        height,
        depth,
        pos_x,
        pos_y,
        pos_z,
        integrity_status,
        is_confirmed,
        is_locked,
        is_deleted
    )
VALUES (
        'c0000000-0000-0000-0000-000000000002',
        'b0000000-0000-0000-0000-000000000001',
        'COL',
        'C2',
        0.5,
        3.0,
        0.5,
        5.0,
        -- 5m離れた位置
        0.0,
        0.0,
        'pending',
        false,
        false,
        false
    );
-- 3-3. 梁1 (G1): 300x600, L=4000 (柱間を繋ぐ)
-- 期待型枠面積 = 側面(0.6*4.0*2) + 底面(0.3*4.0) = 4.8 + 1.2 = 6.0 m²
INSERT INTO members (
        id,
        floor_id,
        type,
        name,
        width,
        height,
        depth,
        pos_x,
        pos_y,
        pos_z,
        integrity_status,
        is_confirmed,
        is_locked,
        is_deleted
    )
VALUES (
        'c0000000-0000-0000-0000-000000000003',
        'b0000000-0000-0000-0000-000000000001',
        'GIR',
        'G1',
        4.0,
        -- width (X方向 = スパン長)
        0.6,
        -- height (Z方向 = 梁せい)
        0.3,
        -- depth (Y方向 = 梁幅)
        0.5,
        -- pos_x (C1の右端から開始)
        -0.15,
        -- pos_y (中心位置)
        2.4,
        -- pos_z (梁下端)
        'pending',
        false,
        false,
        false
    );
-- 3-4. 床1 (S1): 5500x1000, t=200
-- 期待型枠面積 = 底面のみ = 5.5 * 1.0 = 5.5 m²
INSERT INTO members (
        id,
        floor_id,
        type,
        name,
        width,
        height,
        depth,
        pos_x,
        pos_y,
        pos_z,
        integrity_status,
        is_confirmed,
        is_locked,
        is_deleted
    )
VALUES (
        'c0000000-0000-0000-0000-000000000004',
        'b0000000-0000-0000-0000-000000000001',
        'SLB',
        'S1',
        5.5,
        -- width (X方向)
        0.2,
        -- height (Z方向 = スラブ厚)
        1.0,
        -- depth (Y方向)
        -0.25,
        -- pos_x (柱を含む)
        -0.5,
        -- pos_y
        3.0,
        -- pos_z (柱上端)
        'pending',
        false,
        false,
        false
    );
-- 検証用: 作成したデータ確認
SELECT type,
    name,
    width,
    height,
    depth,
    pos_x,
    pos_y,
    pos_z
FROM members
ORDER BY name;