import type { DrawingCoverageCompletion } from '@/services/api';

export interface MemberEvidenceResolution {
    issue_id: string;
    note: string;
    source_drawing_id: string;
    source_page: number;
}

export interface MemberEvidenceIssue {
    id: string;
    code: string;
    message: string;
    resolved: boolean;
    state: 'pending' | 'resolved' | 'stale';
    /** 旧応答の省略時は原図根拠を必要とする側に倒す。 */
    resolution_kind?: 'typed_input' | 'drawing_evidence';
    resolution?: Omit<MemberEvidenceResolution, 'issue_id'> & {
        user_id: string;
        registered_at: string;
    };
}

export interface MemberEvidenceReview {
    context_fingerprint: string;
    issues: MemberEvidenceIssue[];
    pending_count: number;
    quantity_blocking: boolean;
}

export interface MemberInputStatus {
    required_fields: string[];
    missing_fields: string[];
    issues: string[];
    confirmation_required: boolean;
    can_confirm: boolean;
    is_confirmed: boolean;
    /** 入力確認の前提。この値のまま確認する時だけサーバーが確認済みにする */
    input_fingerprint?: string;
    evidence_review?: MemberEvidenceReview;
    quantity_blocking?: boolean;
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
    /** 仮の数量で小計に入れた部材（calculated_count の内数） */
    provisional_count?: number;
    drawing_coverage?: DrawingCoverageCompletion;
}
