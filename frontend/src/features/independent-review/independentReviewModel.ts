import type { IndependentReviewEnvelope, IndependentReviewPayload, ReviewEvidence, ReviewIssue, ReviewLoadPhase, ReviewViewIdentity } from './independentReviewTypes';

const record = (value: unknown): value is Record<string, unknown> =>
    value !== null && typeof value === 'object' && !Array.isArray(value);
const text = (value: unknown): value is string => typeof value === 'string' && value.trim().length > 0 && value.length <= 4096;
const nullableText = (value: unknown) => value === null || text(value);
const strings = (value: unknown): value is string[] => Array.isArray(value) && value.every(text);
const count = (value: unknown) => Number.isSafeInteger(value) && Number(value) >= 0;
const objectOrNull = (value: unknown) => value === null || record(value);
const origin = (value: unknown) => value === 'candidate' || value === 'review';
export const evidenceKey = (value: { origin: string; evidence_id: string }) => JSON.stringify([value.origin, value.evidence_id]);

function evidenceValid(value: unknown): value is ReviewEvidence {
    if (!record(value) || !text(value.evidence_id) || !text(value.drawing_id)
        || typeof value.source_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(value.source_sha256)
        || !Number.isSafeInteger(value.page) || Number(value.page) < 1
        || !nullableText(value.text) || !nullableText(value.observation_id) || !origin(value.origin)
        || (value.observation_ids !== undefined && !strings(value.observation_ids))) return false;
    const box = value.bbox;
    if (box !== null && (!Array.isArray(box) || box.length !== 4
        || !box.every(n => typeof n === 'number' && Number.isFinite(n) && n >= 0 && n <= 1)
        || box[0] >= box[2] || box[1] >= box[3])) return false;
    return box !== null || value.text !== null;
}
function issueValid(value: unknown): value is ReviewIssue {
    return record(value) && text(value.code) && value.severity === 'blocker'
        && ['instance', 'type', 'review'].includes(String(value.role))
        && nullableText(value.entity_id) && nullableText(value.field)
        && strings(value.candidate_observation_ids) && strings(value.review_observation_ids)
        && 'candidate_value' in value && 'review_value' in value && strings(value.evidence_ids)
        && Array.isArray(value.evidence_refs) && value.evidence_refs.every(ref =>
            record(ref) && origin(ref.origin) && text(ref.evidence_id));
}
function payloadValid(value: unknown): value is IndependentReviewPayload {
    if (!record(value) || value.schema_version !== 'independent-reading-comparison-v1' || value.status !== 'unresolved'
        || value.authority !== 'proposal_only' || value.confirmation !== 'unconfirmed' || value.adoption_permitted !== false
        || value.requires_review !== true || value.independent_rereading_verified !== false || !strings(value.limitations)
        || !Array.isArray(value.issues) || !value.issues.every(issueValid)
        || !Array.isArray(value.evidence) || !value.evidence.every(evidenceValid)
        || !record(value.summary) || !record(value.correspondence)
        || !objectOrNull(value.independent_review) || !objectOrNull(value.quantity_preview)) return false;
    const summary = value.summary;
    if (!count(summary.candidate_instances) || !(summary.review_instances === null || count(summary.review_instances))
        || summary.issue_count !== value.issues.length
        || !['matched', 'issues', 'not_compared'].includes(String(summary.comparison_status))
        || summary.independent_rereading_verified !== false) return false;
    const keys = value.evidence.map(evidenceKey);
    return new Set(keys).size === keys.length;
}
export function isIndependentReviewEnvelope(value: unknown): value is IndependentReviewEnvelope {
    if (!record(value)) return false;
    return value.schema_version === 'independent-reading-review-preview-v1'
        && text(value.session_id) && Number.isSafeInteger(value.session_version) && Number(value.session_version) > 0
        && ['unresolved', 'stale'].includes(String(value.status))
        && value.authority === 'proposal_only' && value.confirmation === 'unconfirmed'
        && value.adoption_permitted === false && value.requires_review === true
        && value.independent_rereading_verified === false
        && ['synthetic_assertions', 'unverified_original_source_observations', 'candidate_replay', 'absent'].includes(String(value.provenance_status))
        && nullableText(value.source_check) && nullableText(value.checkpoint_status)
        && strings(value.unresolved_reasons) && strings(value.limitations)
        && (value.preview === null || payloadValid(value.preview));
}
function identityValid(value: ReviewViewIdentity | null): value is ReviewViewIdentity {
    return !!value && text(value.sessionId) && Number.isSafeInteger(value.sessionVersion)
        && value.sessionVersion > 0 && text(value.viewRevision) && typeof value.paused === 'boolean';
}
export interface ReviewDisplay {
    state: 'waiting' | 'loading' | 'error' | 'stale' | 'unavailable' | 'visible';
    reason: string;
    preview: IndependentReviewPayload | null;
    envelope: IndependentReviewEnvelope | null;
}
export function reviewDisplay(input: {
    envelope: unknown;
    currentIdentity: ReviewViewIdentity;
    loadedIdentity: ReviewViewIdentity | null;
    phase: ReviewLoadPhase;
    syntheticOnly?: boolean;
}): ReviewDisplay {
    const withheld = (state: ReviewDisplay['state'], reason: string): ReviewDisplay =>
        ({ state, reason, preview: null, envelope: null });
    if (input.phase === 'idle') return withheld('waiting', '照合結果をまだ取得していません。');
    if (input.phase === 'loading') return withheld('loading', '再取得中です。前の結果は表示しません。');
    if (input.phase === 'error') return withheld('error', '取得できませんでした。前の結果は使用できません。');
    if (input.phase !== 'loaded') return withheld('unavailable', '取得状態が不明です。');
    const current = input.currentIdentity, loaded = input.loadedIdentity;
    if (!identityValid(current) || !identityValid(loaded)) return withheld('unavailable', '表示対象の版が確認できません。');
    if (current.paused || loaded.paused) return withheld('stale', '工程が停止中です。再開後に再取得してください。');
    if (current.sessionId !== loaded.sessionId || current.sessionVersion !== loaded.sessionVersion
        || current.viewRevision !== loaded.viewRevision) return withheld('stale', '原図・入力・工程の版が変わりました。以前の照合結果は使用できません。');
    if (!isIndependentReviewEnvelope(input.envelope)) return withheld('unavailable', '照合結果の形式または安全状態を確認できません。');
    const envelope = input.envelope;
    if (input.syntheticOnly && (envelope.provenance_status !== 'synthetic_assertions'
        || envelope.source_check !== 'synthetic_fixture_not_source_checked'))
        return withheld('unavailable', '合成デモに実データの照合結果は表示できません。');
    if (envelope.preview && envelope.preview.provenance_status !== envelope.provenance_status)
        return withheld('unavailable', '比較観測の来歴が一致しません。');
    if (envelope.session_id !== current.sessionId || envelope.session_version !== current.sessionVersion)
        return withheld('stale', '別の取込または古い版の結果です。');
    if (envelope.status === 'stale' || envelope.checkpoint_status === 'INVALIDATED')
        return withheld('stale', '原図または工程が失効しました。結果を再取得してください。');
    if (!envelope.preview) return withheld('unavailable', '照合結果は保留中です。原図・根拠・工程の状態を再確認してください。');
    if (envelope.checkpoint_status !== 'UNCONFIRMED')
        return withheld('unavailable', '未承認の検査工程であることを確認できません。');
    const sourceChecked = envelope.source_check === 'verified_before_and_after_preview';
    const synthetic = input.syntheticOnly === true && envelope.provenance_status === 'synthetic_assertions'
        && envelope.source_check === 'synthetic_fixture_not_source_checked';
    if (!sourceChecked && !synthetic) return withheld('unavailable', 'この結果の原図チェック状態を確認できません。');
    if (sourceChecked) {
        const binding = envelope.binding;
        if (!record(binding) || binding.session_id !== envelope.session_id || binding.version !== envelope.session_version
            || !Number.isSafeInteger(binding.generation) || binding.generation < 1 || binding.status !== 'PENDING'
            || binding.checkpoint_status !== 'UNCONFIRMED'
            || typeof binding.request_digest !== 'string' || typeof binding.payload_digest !== 'string'
            || !/^[a-f0-9]{64}$/.test(binding.request_digest) || !/^[a-f0-9]{64}$/.test(binding.payload_digest))
            return withheld('unavailable', '原図・入力・工程への結び付きを確認できません。');
    }
    return { state: 'visible', reason: '未承認の照合候補です。', preview: envelope.preview, envelope };
}
export function findingLabel(code: string): string {
    if (/missing|omitted|unmatched/.test(code)) return '欠落・未対応';
    if (/duplicate/.test(code)) return '重複';
    if (/orientation|axis|axes|direction/.test(code)) return '向き・軸';
    if (/dimension|section|width|depth|height/.test(code)) return '寸法';
    if (/independen|provenance|synthetic/.test(code)) return '独立性未検証';
    if (/unknown|unresolved|conflict/.test(code)) return '不明・矛盾';
    return '要照合';
}
export function displayReviewValue(value: unknown): string {
    if (value === null || value === undefined) return '不明・未読（値なし）';
    if (typeof value === 'number' && !Number.isFinite(value)) return '不明（無効な数値）';
    if (typeof value === 'string') return value;
    try { return JSON.stringify(value, null, 2) ?? '不明（形式未対応）'; }
    catch { return '不明（形式未対応）'; }
}

export function reviewFieldLabel(field: string | null): string {
    if (!field) return '';
    const labels: Record<string, string> = {
        'cross_section.width_mm': '断面幅（mm）', 'cross_section.depth_mm': '断面せい（mm）',
        'cross_section.height_mm': '断面高さ（mm）', 'cross_section.width': '断面幅（単位は観測値参照）',
        'cross_section.depth': '断面せい（単位は観測値参照）', 'cross_section.height': '断面高さ（単位は観測値参照）',
        orientation_degrees: '向き（度）', section_axes: '断面の軸', floor: '階', revision: '改訂セット',
        scope: '適用範囲', mark: '符号', grid_reference: '通り芯参照', member_kind: '部材種別',
    };
    return labels[field] ?? field;
}
