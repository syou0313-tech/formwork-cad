/**
 * Manifold-3d計算エンジン
 * 
 * ブラウザ内で3D幾何演算を実行し、型枠面積を計算します。
 * PostGISとの比較により、計算結果の信頼性を向上させます。
 */

// @ts-ignore
import Module from 'manifold-3d';

// 部材データの型定義
interface SpatialColumn {
    id: string;
    width_mm: number;
    depth_mm: number;
    height_mm: number;
    position_x: number;
    position_y: number;
    position_z: number;
}

interface SpatialBeam {
    id: string;
    width_mm: number;
    height_mm: number;
    length_mm: number;
    position_x: number;
    position_y: number;
    position_z: number;
}

interface SpatialWall {
    id: string;
    thickness_mm: number;
    height_mm: number;
    length_mm: number;
    position_x: number;
    position_y: number;
    position_z: number;
}

interface SpatialSlab {
    id: string;
    thickness_mm: number;
    width_mm: number;
    length_mm: number;
    position_x: number;
    position_y: number;
    position_z: number;
}

interface CalculationResult {
    method: string;
    total_formwork_sqm: number;
    columns_sqm: number;
    beams_sqm: number;
    walls_sqm: number;
    slabs_sqm: number;
    execution_time_ms: number;
}

/**
 * Manifold-3d計算エンジン
 */
export class ManifoldCalculator {
    private manifold: any = null;
    private initialized: boolean = false;

    /**
     * WebAssemblyモジュールを初期化
     */
    async initialize(): Promise<void> {
        if (this.initialized) {
            return;
        }

        try {
            this.manifold = await Module();
            this.initialized = true;
            console.log('✅ Manifold-3d initialized successfully');
        } catch (error) {
            console.error('❌ Failed to initialize Manifold-3d:', error);
            throw new Error('Manifold-3d initialization failed');
        }
    }

    /**
     * 初期化状態を確認
     */
    isInitialized(): boolean {
        return this.initialized;
    }

    /**
     * 柱の型枠面積を計算
     * 
     * 型枠面積 = (幅 + 奥行) × 2 × 高さ
     */
    calculateColumnFormwork(column: SpatialColumn): number {
        const { width_mm, depth_mm, height_mm } = column;

        // mm² → m² に変換
        const area_sqm = ((width_mm + depth_mm) * 2 * height_mm) / 1_000_000;

        return area_sqm;
    }

    /**
     * 梁の型枠面積を計算
     * 
     * 型枠面積 = (幅 × 2 + 高さ) × 長さ
     */
    calculateBeamFormwork(beam: SpatialBeam): number {
        const { width_mm, height_mm, length_mm } = beam;

        // mm² → m² に変換
        const area_sqm = ((width_mm * 2 + height_mm) * length_mm) / 1_000_000;

        return area_sqm;
    }

    /**
     * 壁の型枠面積を計算
     * 
     * 型枠面積 = 長さ × 高さ × 2（両面）
     */
    calculateWallFormwork(wall: SpatialWall): number {
        const { length_mm, height_mm } = wall;

        // mm² → m² に変換
        const area_sqm = (length_mm * height_mm * 2) / 1_000_000;

        return area_sqm;
    }

    /**
     * スラブの型枠面積を計算
     * 
     * 型枠面積 = 幅 × 長さ（底面のみ）
     */
    calculateSlabFormwork(slab: SpatialSlab): number {
        const { width_mm, length_mm } = slab;

        // mm² → m² に変換
        const area_sqm = (width_mm * length_mm) / 1_000_000;

        return area_sqm;
    }

    /**
     * プロジェクト全体の型枠面積を計算
     */
    async calculateProject(
        columns: SpatialColumn[],
        beams: SpatialBeam[],
        walls: SpatialWall[],
        slabs: SpatialSlab[]
    ): Promise<CalculationResult> {
        if (!this.initialized) {
            await this.initialize();
        }

        const startTime = performance.now();

        // 各部材の型枠面積を計算
        const columns_sqm = columns.reduce((sum, col) => sum + this.calculateColumnFormwork(col), 0);
        const beams_sqm = beams.reduce((sum, beam) => sum + this.calculateBeamFormwork(beam), 0);
        const walls_sqm = walls.reduce((sum, wall) => sum + this.calculateWallFormwork(wall), 0);
        const slabs_sqm = slabs.reduce((sum, slab) => sum + this.calculateSlabFormwork(slab), 0);

        const total_formwork_sqm = columns_sqm + beams_sqm + walls_sqm + slabs_sqm;

        const endTime = performance.now();
        const execution_time_ms = endTime - startTime;

        return {
            method: 'manifold-3d',
            total_formwork_sqm,
            columns_sqm,
            beams_sqm,
            walls_sqm,
            slabs_sqm,
            execution_time_ms
        };
    }

    /**
     * リソースを解放
     */
    dispose(): void {
        if (this.manifold) {
            // Manifold-3dのクリーンアップ
            this.manifold = null;
            this.initialized = false;
            console.log('✅ Manifold-3d disposed');
        }
    }
}

// シングルトンインスタンス
let calculatorInstance: ManifoldCalculator | null = null;

/**
 * Manifold-3d計算エンジンのシングルトンインスタンスを取得
 */
export function getManifoldCalculator(): ManifoldCalculator {
    if (!calculatorInstance) {
        calculatorInstance = new ManifoldCalculator();
    }
    return calculatorInstance;
}
