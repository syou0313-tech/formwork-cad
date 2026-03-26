/**
 * 3D CADオブジェクトの型定義
 * React Three Fiberで使用する構造要素の型
 */

// 仕上げ区分タイプ
export type FinishType = 'standard' | 'exposed' | 'coated';

// 3Dオブジェクトの基底型
export interface Object3DBase {
    id: string;
    position: [number, number, number]; // X, Y, Z (メートル単位)
    confidence: number; // AI認識の信頼度 (0.0-1.0)
    created_by: 'AI' | 'USER';
    layer?: 'L1_AI' | 'L2_CONFIRMED'; // レイヤー情報
    created_at?: string;
    updated_at?: string;
    floor?: string; // 階情報（1F, 2F, 3F...）
    name?: string;  // 部材名
    sourcePage?: number; // PDFのページ番号
    net_volume_m3?: number;
    formwork_area_sqm?: number;
    // ミリメートル単位の寸法（互換性のため追加）
    width_mm?: number;
    height_mm?: number;
    depth_mm?: number;
    member_master?: import('@/api/estimation').MemberMasterSummary;
}

// 柱の3Dオブジェクト
export interface Column3D extends Object3DBase {
    type: 'column';
    width: number;  // 幅 (メートル)
    height: number; // 高さ (メートル)
    depth: number;  // 奥行 (メートル)
    column_type_id?: string;
    column_type_name?: string;
    reinforcement?: string;
    unit_price?: number;
}

// 梁の3Dオブジェクト
export interface Beam3D extends Object3DBase {
    type: 'beam';
    start: [number, number, number]; // 始点 (X, Y, Z)
    end: [number, number, number];   // 終点 (X, Y, Z)
    width: number;  // 幅 (メートル)
    height: number; // 高さ (メートル)
    beam_type_id?: string;
    beam_type_name?: string;
    reinforcement?: string;
    unit_price?: number;
}

// 壁の3Dオブジェクト
export interface Wall3D extends Object3DBase {
    type: 'wall';
    vertices: [number, number, number][]; // 頂点配列 (X, Y, Z)
    holes?: [number, number, number][][]; // 穴（開口部）の頂点配列のリスト
    height: number;    // 高さ (メートル)
    thickness: number; // 厚さ (メートル)
    wall_type_id?: string;
    wall_type_name?: string;
    reinforcement?: string;
    unit_price?: number;
}

// スラブの3Dオブジェクト
export interface Slab3D extends Object3DBase {
    type: 'slab';
    vertices: [number, number, number][]; // 頂点配列 (X, Y, Z)
    thickness: number; // 厚さ (メートル)
    slab_type_id?: string;
    slab_type_name?: string;
    reinforcement?: string;
    unit_price?: number;
}

// 階段の3Dオブジェクト
export interface Stair3D extends Object3DBase {
    type: 'stair';
    vertices: [number, number, number][]; // 階段範囲の頂点
    symbol: string;                       // 階段符号（ST1等）
    stairType: string;                    // straight, l-shaped, u-shaped
    dimensions: {
        width_mm: number;
        tread_mm: number;
        riser_mm: number;
        landing_thickness_mm: number;
        step_count: number;
    };
    formwork: {
        landing_sqm: number;     // 踊り場型枠
        flight_sqm: number;      // 段板型枠
        stringer_sqm: number;    // ささら桁型枠
        total_sqm: number;       // 合計型枠
    };
}

// 開口部の3Dオブジェクト（窓・ドア・設備孔等）
export interface Opening3D extends Object3DBase {
    type: 'opening';
    openingType: 'window' | 'door' | 'stair' | 'elevator' | 'equipment' | 'other';
    symbol: string;         // 開口符号（W-1, D-1等）
    width: number;          // 幅 (メートル)
    height: number;         // 高さ (メートル)
    area_sqm: number;       // 開口面積 (㎡)
    parentType: 'wall' | 'slab'; // 親部材タイプ
    parentId: string;       // 親部材ID
    // 開口部の控除判定（0.5㎡ルール）
    isDeductible: boolean;  // true: 0.5㎡超で控除対象
    sillHeight?: number;    // 窓台高さ (メートル、窓の場合)
    note?: string;          // 備考
}

// その他の3Dオブジェクト (未知の部材、パラペットなど)
export interface Other3D extends Object3DBase {
    type: 'other';
    // 形状は不定形（verticesがあればPolygon、なければBox）
    vertices?: [number, number, number][]; // Polygonの場合
    width?: number;  // Boxの場合
    height?: number; // Box/Extrude高さ (メートル)
    depth?: number;  // Boxの場合
    inferred_type?: string; // 推論された部材種別（Parapet, etc.）
    reinforcement?: string;
    unit_price?: number;
}

// 3Dオブジェクトの統合型
export type Object3D = Column3D | Beam3D | Wall3D | Slab3D | Stair3D | Opening3D | Other3D;

// 2Dアノテーションの型（既存のFabric.jsデータ）
export interface Annotation2D {
    id: string;
    type: 'polygon' | 'line' | 'rect';
    points?: { x: number; y: number }[];
    x?: number;
    y?: number;
    width?: number;
    height?: number;
    layer?: string;
    confidence?: number;
    created_by?: 'AI' | 'USER';
}

// ビューモード（2D/3D切替対応）
export type ViewMode = '2d' | '3d';

// カメラ設定
export interface CameraSettings {
    position: [number, number, number];
    fov: number;
    near: number;
    far: number;
}

// グリッド設定
export interface GridSettings {
    size: number;
    divisions: number;
    cellSize: number;
    cellColor: string;
    sectionSize: number;
    sectionColor: string;
}
