-- PostGIS拡張機能の初期化
-- アーキテクチャルGISシステムに必要な空間演算機能を有効化

-- 1. PostGIS本体（ジオメトリ型、空間インデックス、空間関数）
CREATE EXTENSION IF NOT EXISTS postgis;

-- 2. トポロジー拡張（自己交差や隙間の検出）
CREATE EXTENSION IF NOT EXISTS postgis_topology;

-- 3. ラスター拡張（将来的な航空写真対応）
CREATE EXTENSION IF NOT EXISTS postgis_raster;

-- 4. 文字列類似度検索（住所・建物名の正規化）
CREATE EXTENSION IF NOT EXISTS fuzzystrmatch;

-- 拡張機能の確認
SELECT 
    extname AS "拡張機能名",
    extversion AS "バージョン"
FROM pg_extension
WHERE extname IN ('postgis', 'postgis_topology', 'postgis_raster', 'fuzzystrmatch')
ORDER BY extname;
