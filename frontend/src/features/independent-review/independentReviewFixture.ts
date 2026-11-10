import type { IndependentReviewEnvelope, ReviewEvidence, ReviewIssue, ReviewViewIdentity } from './independentReviewTypes';

/** Hand-authored synthetic screen fixture. Never an independently inspected drawing. */
export const syntheticIdentity: ReviewViewIdentity = {
    sessionId: 'synthetic-review-session', sessionVersion: 3, viewRevision: 'synthetic-input-1', paused: false,
};
const evidence: ReviewEvidence[] = [
    { evidence_id: 'e-plan', drawing_id: '合成・基礎伏図', source_sha256: 'a'.repeat(64), page: 2,
        bbox: [0.18, 0.24, 0.58, 0.55], text: '合成 F2 / X1–X2 / 断面参照 S-03。これは顧客図面の原文ではありません。',
        observation_id: 'candidate-f2-01', origin: 'candidate' },
    { evidence_id: 'e-section', drawing_id: '合成・基礎断面表', source_sha256: 'b'.repeat(64), page: 3,
        bbox: [0.34, 0.18, 0.83, 0.62], text: '合成 F2 / B=1800 mm / D=2100 mm。向きは未読。実値ではありません。',
        observation_id: 'review-f2-01', origin: 'review' },
    { evidence_id: 'e-plan', drawing_id: '合成・独立比較伏図', source_sha256: 'c'.repeat(64), page: 2,
        bbox: [0.62, 0.63, 0.86, 0.84], text: '合成 F3。候補一覧には観測なし。',
        observation_id: 'review-f3-01', origin: 'review' },
];
const base: Omit<ReviewIssue, 'code' | 'entity_id' | 'field' | 'candidate_value' | 'review_value'> = {
    severity: 'blocker', role: 'instance', candidate_observation_ids: ['candidate-f2-01'], review_observation_ids: ['review-f2-01'],
    evidence_ids: ['e-plan', 'e-section'], evidence_refs: [{ origin: 'candidate', evidence_id: 'e-plan' }, { origin: 'review', evidence_id: 'e-section' }],
};
export function makeSyntheticReviewFixture(matched = false): IndependentReviewEnvelope {
    const issues: ReviewIssue[] = matched ? [] : [
        { ...base, code: 'dimension_mismatch', entity_id: '合成 F2-01', field: 'cross_section.width',
            candidate_value: { state: 'observed', value: 1.6, unit: 'm', axis: 'section_width' },
            review_value: { state: 'conflict', value: null, alternatives: [{ value: 1.8, unit: 'm' }, { value: 2.1, unit: 'm' }] } },
        { ...base, code: 'orientation_unknown', entity_id: '合成 F2-01', field: 'orientation_degrees',
            candidate_value: 90, review_value: null },
        { ...base, code: 'candidate_instance_missing', entity_id: '合成 F3-01', field: null,
            candidate_observation_ids: [], review_observation_ids: ['review-f3-01'],
            candidate_value: null, review_value: { mark: 'F3', floor: '1F' },
            evidence_ids: ['e-plan'], evidence_refs: [{ origin: 'review', evidence_id: 'e-plan' }] },
        { ...base, code: 'duplicate_candidate_instance', entity_id: '合成 F2-01', field: null,
            candidate_observation_ids: ['candidate-f2-01', 'candidate-f2-02'],
            candidate_value: ['candidate-f2-01', 'candidate-f2-02'], review_value: ['review-f2-01'] },
    ];
    issues.push({ ...base, code: 'synthetic_assertions_not_independent_rereading', role: 'review', entity_id: null, field: null,
        candidate_observation_ids: [], review_observation_ids: [], candidate_value: null, review_value: null, evidence_ids: [], evidence_refs: [] });
    return {
        schema_version: 'independent-reading-review-preview-v1', session_id: syntheticIdentity.sessionId,
        session_version: syntheticIdentity.sessionVersion, status: 'unresolved', authority: 'proposal_only',
        confirmation: 'unconfirmed', adoption_permitted: false, requires_review: true, independent_rereading_verified: false,
        provenance_status: 'synthetic_assertions', source_check: 'synthetic_fixture_not_source_checked',
        checkpoint_status: 'UNCONFIRMED', unresolved_reasons: ['合成観測の照合のみ。原図の独立再読は未検証。'],
        preview: { schema_version: 'independent-reading-comparison-v1', status: 'unresolved', authority: 'proposal_only',
            confirmation: 'unconfirmed', adoption_permitted: false, requires_review: true, independent_rereading_verified: false,
            provenance_status: 'synthetic_assertions', limitations: ['合成観測のみ'], issues, evidence: evidence.map(row => ({ ...row })), summary: {
            candidate_instances: matched ? 2 : 3, review_instances: 2, issue_count: issues.length,
            comparison_status: matched ? 'matched' : 'issues', independent_rereading_verified: false,
        }, correspondence: {}, independent_review: {}, quantity_preview: null },
        limitations: ['API / Celery / 実案件の画面とは未接続。', '外部AI呼出し・保存・確認・採用・再計算を行わない。'],
    };
}
