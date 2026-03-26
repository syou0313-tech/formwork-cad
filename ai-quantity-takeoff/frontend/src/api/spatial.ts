
import axios from 'axios';

// プロキシを使用せず直接APIを叩く (Windows環境での接続問題回避のため)
const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8085/api';

export interface SpatialColumnResponse {
    id: string;
    project_id: string;
    geometry: string; // WKT
    width_mm: number;
    depth_mm: number;
    height_mm: number;
    column_type_name: string;
}

export interface SpatialBeamResponse {
    id: string;
    project_id: string;
    geometry: string;
    width_mm: number;
    height_mm: number;
    length_mm: number;
    beam_type_name: string;
}

export interface SpatialWallResponse {
    id: string;
    project_id: string;
    geometry: string;
    thickness_mm: number;
    height_mm: number;
    wall_type_name: string;
}

export interface SpatialSlabResponse {
    id: string;
    project_id: string;
    geometry: string;
    thickness_mm: number;
    slab_type_name: string;
}

export interface SpatialStairResponse {
    id: number;
    symbol: string;
    stair_type: string;
    description: string;
    dimensions: {
        width_mm: number;
        tread_mm: number;
        riser_mm: number;
        landing_thickness_mm: number;
        step_count: number;
    };
    floor: string;
    layer: string;
    status: string;
    member_name: string;
    formwork: {
        landing_sqm: number;
        flight_sqm: number;
        stringer_sqm: number;
        total_sqm: number;
    };
    grid: {
        x_from: string;
        x_to: string;
        y_from: string;
        y_to: string;
    };
    geometry: string; // GeoJSON string
}

export interface StairsResponse {
    project_id: string;
    stairs: SpatialStairResponse[];
    summary: {
        total_count: number;
        total_formwork_sqm: number;
    };
}

export interface DeductionResult {
    id: string;
    type: string;
    source_member: string;
    deducted_by: string;
    geometry: string; // GeoJSON string
    area_sqm: number;
}

export interface DeductionSummary {
    total_count: number;
    total_area_sqm: number;
    by_type: Record<string, number>;
}

export interface DeductionResponse {
    project_id: string;
    deductions: DeductionResult[];
    summary: DeductionSummary;
}

export interface QuantitySummary {
    total_count: number;
    total_formwork_sqm: number;
    total_volume_m3: number;
    total_deduction_sqm?: number;
}

export interface CalculationResponse {
    project_id: string;
    total_formwork_area_sqm: number;
    columns: QuantitySummary;
    beams: QuantitySummary;
    walls: QuantitySummary;
    slabs: QuantitySummary;
    message: string;
}

export const spatialApi = {
    getColumns: async (projectId: string) => {
        const response = await axios.get<SpatialColumnResponse[]>(`${API_URL}/spatial/columns/${projectId}`);
        return response.data;
    },

    getBeams: async (projectId: string) => {
        const response = await axios.get<SpatialBeamResponse[]>(`${API_URL}/spatial/beams/${projectId}`);
        return response.data;
    },

    getWalls: async (projectId: string) => {
        const response = await axios.get<SpatialWallResponse[]>(`${API_URL}/spatial/walls/${projectId}`);
        return response.data;
    },

    getSlabs: async (projectId: string) => {
        const response = await axios.get<SpatialSlabResponse[]>(`${API_URL}/spatial/slabs/${projectId}`);
        return response.data;
    },

    getStairs: async (projectId: string, floor?: string) => {
        const url = floor
            ? `${API_URL}/spatial/stairs/${projectId}?floor=${floor}`
            : `${API_URL}/spatial/stairs/${projectId}`;
        const response = await axios.get<StairsResponse>(url);
        return response.data;
    },

    calculateQuantities: async (projectId: string) => {
        const response = await axios.post<CalculationResponse>(`${API_URL}/spatial/calculate/${projectId}`);
        return response.data;
    },

    getDeductions: async (projectId: string) => {
        const response = await axios.get<DeductionResponse>(`${API_URL}/spatial/deductions/${projectId}`);
        return response.data;
    }
};
