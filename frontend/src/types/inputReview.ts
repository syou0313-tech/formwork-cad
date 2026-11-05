export interface MemberInputStatus {
    required_fields: string[];
    missing_fields: string[];
    issues: string[];
    confirmation_required: boolean;
    can_confirm: boolean;
    is_confirmed: boolean;
}

export interface MemberInputReview {
    basis: 'design' | 'shop' | 'custom';
    note: string;
    level_reference: 'top' | 'bottom' | 'center';
    level_value_m: number;
    level_datum: 'floor';
    dimensions_checked: boolean;
    position_checked: boolean;
    shape_note?: string;
}

export interface CalculationCompletion {
    status: 'complete' | 'partial';
    calculated_count: number;
    excluded_count: number;
    unconfirmed_count: number;
}
