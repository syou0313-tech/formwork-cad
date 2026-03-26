// Estimation API - Backend経由
// Supabase依存を削除し、全てバックエンドAPI経由で実行

const API_BASE = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085';

// Error handling utilities
function getErrorMessage(error: any): string {
    if (error.message === 'Failed to fetch') {
        return 'ネットワークエラー: サーバーに接続できません。ネットワーク接続を確認してください。';
    }
    if (error.message.includes('timeout')) {
        return 'タイムアウト: リクエストが時間内に完了しませんでした。もう一度お試しください。';
    }
    return error.message || '不明なエラーが発生しました';
}

async function fetchWithRetry(url: string, options: RequestInit = {}, retries = 2): Promise<Response> {
    for (let i = 0; i <= retries; i++) {
        try {
            const response = await fetch(url, options);
            return response;
        } catch (error) {
            if (i === retries) throw error;
            // Wait before retry (exponential backoff)
            await new Promise(resolve => setTimeout(resolve, Math.pow(2, i) * 1000));
        }
    }
    throw new Error('Max retries reached');
}

// Type definitions
export interface EstimationItem {
    id: string;
    project_id: string;
    parent_id?: string | null;
    code?: string | null;
    name: string;
    unit: string;
    quantity: number;
    unit_price: number;
    material_cost: number;
    labor_cost: number;
    expense_cost: number;
    is_compound: boolean;
    source_id?: string | null;
    is_locked: boolean;
    shape_type?: string | null;
    shape_data?: any | null;
    created_at: string;
    updated_at: string;
}

export interface EstimationItemCreate {
    project_id: string;
    parent_id?: string | null;
    code?: string | null;
    name: string;
    unit: string;
    quantity: number;
    unit_price?: number;
    material_cost?: number;
    labor_cost?: number;
    expense_cost?: number;
    is_compound?: boolean;
    shape_type?: string | null;
    shape_data?: any | null;
}

export interface EstimationItemUpdate {
    code?: string | null;
    name?: string;
    unit?: string;
    quantity?: number;
    unit_price?: number;
    material_cost?: number;
    labor_cost?: number;
    expense_cost?: number;
    is_compound?: boolean;
    source_id?: string | null;
    is_locked?: boolean;
}

// Recalculation Types
export interface ScaleInfo {
    raw_text: string;
    pixels_per_meter: number;
}

export interface RoomDefinition {
    id: string;
    name: string;
    category: string;
    polygon_vertices: { x: number; y: number }[];
    detected_materials: string[];
    ceiling_height?: number | null;
}

export interface FeatureDefinition {
    id: string;
    type: string; // "column", "opening", "beam"
    name: string;
    polygon_vertices: { x: number; y: number }[];
    confidence: number;
}

export interface MLITComplianceSettings {
    enabled: boolean;
    small_opening_threshold_sqm?: number;
    opening_threshold_sqm?: number;
    rounding_rule?: string;
    rounding_precision?: number;
    haunch_calculation_method?: string;
}

export interface FormworkSettings {
    reuse_count?: number;
    ceiling_height_override?: number | null;
    formwork_type?: string;
    finish_type?: 'standard' | 'exposed' | 'coated'; // 仕上げ区分
    loss_rate?: number;
}

export interface RecalculationRequest {
    scale_info: ScaleInfo;
    rooms: RoomDefinition[];
    features: FeatureDefinition[];
    mlit_settings?: MLITComplianceSettings;
    formwork_settings?: FormworkSettings;
}

export interface TakeoffResult {
    scale_info: ScaleInfo;
    rooms: RoomDefinition[];
    features: FeatureDefinition[];
    drawing_type?: string;
    mlit_compliance?: any;
    formwork_cost?: any;
    metadata?: any;
}

// API functions
export async function recalculateEstimation(request: RecalculationRequest): Promise<TakeoffResult> {
    try {
        const response = await fetchWithRetry(`${API_BASE}/api/estimation/recalculate`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(request)
        });
        if (!response.ok) {
            const errorText = await response.text();
            throw new Error(`積算の再計算に失敗しました: ${errorText}`);
        }
        return response.json();
    } catch (error) {
        throw new Error(getErrorMessage(error));
    }
}

export async function fetchEstimationItems(projectId: string): Promise<EstimationItem[]> {
    try {
        const response = await fetchWithRetry(`${API_BASE}/api/estimation/?project_id=${projectId}`);
        if (!response.ok) {
            throw new Error('積算項目の取得に失敗しました');
        }
        return response.json();
    } catch (error) {
        throw new Error(getErrorMessage(error));
    }
}

export async function createEstimationItem(item: EstimationItemCreate): Promise<EstimationItem> {
    const response = await fetch(`${API_BASE}/api/estimation/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(item)
    });
    if (!response.ok) throw new Error('Failed to create estimation item');
    return response.json();
}

export async function batchCreateEstimationItems(items: EstimationItemCreate[]): Promise<EstimationItem[]> {
    const response = await fetch(`${API_BASE}/api/estimation/batch`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(items)
    });
    if (!response.ok) throw new Error('Failed to batch create estimation items');
    return response.json();
}

export async function updateEstimationItem(itemId: string, updates: EstimationItemUpdate): Promise<EstimationItem> {
    const response = await fetch(`${API_BASE}/api/estimation/${itemId}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(updates)
    });
    if (!response.ok) throw new Error('Failed to update estimation item');
    return response.json();
}

export async function deleteEstimationItem(itemId: string): Promise<void> {
    const response = await fetch(`${API_BASE}/api/estimation/${itemId}`, {
        method: 'DELETE'
    });
    if (!response.ok) throw new Error('Failed to delete estimation item');
}

export async function syncEstimationItems(projectId: string, items: EstimationItemCreate[]): Promise<EstimationItem[]> {
    const response = await fetch(`${API_BASE}/api/estimation/sync/${projectId}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(items)
    });
    if (!response.ok) throw new Error('Failed to sync estimation items');
    return response.json();
}

// Formwork Quantities Types
export interface MemberMasterSummary {
    member_code: string;
    member_type: string;
    instance_count?: number | null;
    floor_name?: string | null;
    width_mm?: number | null;
    depth_mm?: number | null;
    height_mm?: number | null;
    thickness_mm?: number | null;
    rebar_spec?: any | null;
}

export interface FormworkColumn {
    id: string;
    type: 'column';
    position: [number, number, number];
    width_m: number;
    depth_m: number;
    height_m: number;
    formwork_area_sqm: number;
    formwork_cost: {
        total_cost: number;
        final_unit_cost: number;
        support_type: string;
        reuse_count: number;
    };
    confidence: number;
    created_by: string;
    column_type_name: string;
    member_master?: MemberMasterSummary;
}

export interface FormworkBeam {
    id: string;
    type: 'beam';
    start: [number, number, number];
    end: [number, number, number];
    width_m: number;
    height_m: number;
    length_m: number;
    formwork_area_sqm: number;
    formwork_cost: {
        total_cost: number;
        final_unit_cost: number;
        support_type: string;
        reuse_count: number;
    };
    confidence: number;
    created_by: string;
    beam_type_name: string;
    member_master?: MemberMasterSummary;
}

export interface FormworkWall {
    id: string;
    type: 'wall';
    vertices: [number, number, number][];
    thickness_m: number;
    height_m: number;
    length_m: number;
    gross_formwork_area_sqm: number;
    deduction_area_sqm: number;
    net_formwork_area_sqm: number;
    formwork_cost: {
        total_cost: number;
        final_unit_cost: number;
        support_type: string;
        reuse_count: number;
    };
    confidence: number;
    created_by: string;
    wall_type_name: string;
    member_master?: MemberMasterSummary;
}

export interface FormworkSlab {
    id: string;
    type: 'slab';
    vertices: [number, number, number][];
    thickness_m: number;
    gross_formwork_area_sqm: number;
    deduction_area_sqm: number;
    net_formwork_area_sqm: number;
    formwork_cost: {
        total_cost: number;
        final_unit_cost: number;
        support_type: string;
        reuse_count: number;
    };
    confidence: number;
    created_by: string;
    slab_type_name: string;
    member_master?: MemberMasterSummary;
}

export interface FormworkQuantitiesResponse {
    columns: FormworkColumn[];
    beams: FormworkBeam[];
    walls: FormworkWall[];
    slabs: FormworkSlab[];
    total_formwork_area_sqm: number;
    count: number;
    phase: string;
}

// Formwork Quantities API
export async function fetchFormworkQuantities(projectId: string): Promise<FormworkQuantitiesResponse> {
    try {
        const response = await fetchWithRetry(`${API_BASE}/api/projects/${projectId}/formwork-quantities`);
        if (!response.ok) {
            throw new Error('型枠数量の取得に失敗しました');
        }
        return response.json();
    } catch (error) {
        throw new Error(getErrorMessage(error));
    }
}

