export interface SlabStep {
    id: number;
    project_id: string;
    parent_slab_id: number;
    geometry: {
        type: string;
        coordinates: number[][][]; // Polygon coordinates
    };
    step_type: 'depression' | 'raise';
    vertical_offset_mm: number;

    perimeter_length_mm?: number;
    contact_length_mm?: number;
    effective_perimeter_length_mm?: number;
    side_formwork_area_sqm?: number;

    description?: string;
    created_at?: string;
    updated_at?: string;
}
