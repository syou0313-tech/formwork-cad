/**
 * 型定義
 */
import type { MemberInputStatus, CalculationCompletion } from './inputReview';

// 部材タイプ
export type MemberType =
    | 'COL'  // 柱
    | 'GIR'  // 大梁
    | 'BEM'  // 小梁
    | 'WAL'  // 壁
    | 'SLB'  // スラブ
    | 'STR'  // 階段
    | 'FND'  // 基礎
    | 'FGB'  // 地中梁
    | 'RWL'  // 擁壁
    | 'PAR'  // パラペット
    | 'PIT'  // ピット
    | 'OTH'  // その他
    | 'OPN'  // 開口部
    | 'DOM'  // 土間
    | 'EVE'  // 庇
    | 'HRW'; // 腰壁

// 仕上げタイプ
export type FinishType = 'standard' | 'exposed' | 'tile';

// データソース
export type SourceType = 'ai' | 'manual' | 'imported';

// 部材
export interface Member {
    id: string;
    type: MemberType;
    name: string;
    floor_id: string;

    // 寸法（メートル）
    width?: number;
    height?: number;
    depth?: number;
    length?: number;
    thickness?: number;

    // 位置（メートル）
    pos_x: number;
    pos_y: number;
    pos_z: number;
    rotation?: number;
    geometry?: string; // WKT Polygon string (e.g. "POLYGON((...))")

    // Anchor System: アンカーベース座標系
    is_anchor?: boolean;
    relative_x?: number;  // アンカーからのX方向距離（m）
    relative_y?: number;  // アンカーからのY方向距離（m）
    pickup_order?: number; // AI拾い順序（1始まり、アンカー柱=1）

    // 仕上げ（バックエンドモデルには存在しない。フロントエンド表示用）
    finish?: FinishType;

    // 計算結果
    formwork_area?: number;
    concrete_volume?: number;
    effective_area?: number;

    // 履歴管理（バックエンドモデルには source/version なし）
    source?: SourceType;
    version?: number;
    is_confirmed?: boolean;
    input_status?: MemberInputStatus;
    confidence?: number;

    // Integrity (Phase 2.6) — バックエンド IntegrityStatus: VALID | WARNING | INVALID
    integrity_status?: 'VALID' | 'WARNING' | 'INVALID';
    integrity_message?: string;
    needs_review?: boolean;
    review_reason?: string;

    // Sho Theory Task 3 - Rebar Visualization
    rebar_size?: string; // e.g. "D10", "D13"

    // タイムスタンプ
    created_at?: string;
    updated_at?: string;
}

// 階
export interface Floor {
    id: string;
    project_id: string;
    name: string;           // '1F', '2F', 'RF'
    elevation: number;      // GL+高さ
    // 階高（m）＝支保工が受け持つ高さ。2026-08-03 段階3-2 で floors.story_height として実装。
    // 未入力は null（内訳書で「階高未設定」として警告される）。
    // 旧 floor_height はバックエンドに存在しない幽霊フィールドだったため名前ごと差し替えた
    // （参照 0 件を grep 実測して確認済み）
    story_height?: number | null;
    display_order?: number; // 表示順（バックエンドモデルには存在しない）
}

// プロジェクト
export interface Project {
    id: string;
    name: string;
    description?: string;
    created_at: string;
    updated_at: string;
}

// 開口部
export interface Opening {
    id: string;
    member_id: string;
    name?: string;
    width: number;
    height: number;
    area: number;
    is_deductible: boolean;  // 0.5㎡超かどうか
    offset_x: number;
    offset_y: number;
}

// 積算結果
export interface CalculationResult {
    completion?: CalculationCompletion;
    project_id: string;
    total_formwork_area: number;
    total_concrete_volume: number;
    by_floor: Record<string, { formwork: number; concrete: number }>;
    by_type: Record<string, { formwork: number; concrete: number }>;
    details: CalculationDetail[];
    modeComparison?: { netArea: number; difference: number };
    diff?: {
        formwork_area: number;
        concrete_volume: number;
    };
}

export interface CalculationDetail {
    id: string;
    name: string;
    type: MemberType;
    floor_name: string;
    formwork_area: number;
    concrete_volume: number;
    effective_area: number;
    calculation_status?: 'calculated' | 'excluded';
}

export interface FinishSummary {
    finish: FinishType;
    formwork_area: number;
}

// 差分チェック
export interface DiffItem {
    member_id: string;
    member_name: string;
    field: string;
    old_value: number | string;
    new_value: number | string;
    change_percent?: number;
    severity: 'normal' | 'warning' | 'error';
}
