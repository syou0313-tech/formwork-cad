/** Read-only proposal contract. This does not grant confirmation or adoption. */
export interface ReviewEvidence {
    evidence_id: string;
    drawing_id: string;
    source_sha256: string;
    page: number;
    bbox: [number, number, number, number] | null;
    text: string | null;
    observation_id: string | null;
    observation_ids?: string[];
    origin: 'candidate' | 'review';
}
export interface EvidenceReference {
    origin: 'candidate' | 'review';
    evidence_id: string;
}
export interface ReviewIssue {
    code: string;
    severity: 'blocker';
    role: 'instance' | 'type' | 'review';
    entity_id: string | null;
    field: string | null;
    candidate_observation_ids: string[];
    review_observation_ids: string[];
    candidate_value: unknown;
    review_value: unknown;
    evidence_ids: string[];
    evidence_refs: EvidenceReference[];
}
export interface IndependentReviewPayload {
    schema_version: 'independent-reading-comparison-v1';
    status: 'unresolved';
    authority: 'proposal_only';
    confirmation: 'unconfirmed';
    adoption_permitted: false;
    requires_review: true;
    independent_rereading_verified: false;
    provenance_status: IndependentReviewEnvelope['provenance_status'];
    limitations: string[];
    issues: ReviewIssue[];
    evidence: ReviewEvidence[];
    summary: {
        candidate_instances: number;
        review_instances: number | null;
        issue_count: number;
        comparison_status: 'matched' | 'issues' | 'not_compared';
        independent_rereading_verified: false;
    };
    correspondence: Record<string, unknown>;
    independent_review: Record<string, unknown> | null;
    quantity_preview: Record<string, unknown> | null;
}
export interface IndependentReviewEnvelope {
    schema_version: 'independent-reading-review-preview-v1';
    session_id: string;
    session_version: number;
    status: 'unresolved' | 'stale';
    authority: 'proposal_only';
    confirmation: 'unconfirmed';
    adoption_permitted: false;
    requires_review: true;
    independent_rereading_verified: false;
    provenance_status: 'synthetic_assertions' | 'unverified_original_source_observations' | 'candidate_replay' | 'absent';
    source_check: string | null;
    checkpoint_status: string | null;
    unresolved_reasons: string[];
    preview: IndependentReviewPayload | null;
    binding?: { session_id: string; version: number; generation: number; status: string; checkpoint_status: string; request_digest: string; payload_digest: string };
    limitations: string[];
}
/** viewRevision must change on source/input/geometry changes, including undo.
 * It is an invalidation token, not proof that the original was independently read.
 */
export interface ReviewViewIdentity {
    sessionId: string;
    sessionVersion: number;
    viewRevision: string;
    paused: boolean;
}
export type ReviewLoadPhase = 'idle' | 'loading' | 'loaded' | 'error';
