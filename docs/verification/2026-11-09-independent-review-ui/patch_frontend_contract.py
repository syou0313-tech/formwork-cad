from pathlib import Path
root=Path(__file__).resolve().parents[3]
base=root/'frontend/src/features/independent-review'
def replace(name, before, after):
 p=base/name
 text=p.read_text()
 assert before in text, (name,before)
 p.write_text(text.replace(before,after))
replace('independentReviewTypes.ts','observation_id: string | null;', 'observation_id: string | null;\n    observation_ids?: string[];')
replace('independentReviewTypes.ts','export interface IndependentReviewPayload {', """export interface IndependentReviewPayload {
    schema_version: 'independent-reading-review-v1';
    status: 'unresolved';
    authority: 'proposal_only';
    confirmation: 'unconfirmed';
    adoption_permitted: false;
    requires_review: true;
    independent_rereading_verified: false;
    provenance_status: IndependentReviewEnvelope['provenance_status'];
    limitations: string[];""")
replace('independentReviewModel.ts','|| !nullableText(value.text) || !nullableText(value.observation_id) || !origin(value.origin))', """|| !nullableText(value.text) || !nullableText(value.observation_id) || !origin(value.origin)
        || (value.observation_ids !== undefined && !strings(value.observation_ids)))""")
replace('independentReviewModel.ts', 'if (!record(value) || !Array.isArray(value.issues)', """if (!record(value) || value.schema_version !== 'independent-reading-review-v1' || value.status !== 'unresolved'
        || value.authority !== 'proposal_only' || value.confirmation !== 'unconfirmed' || value.adoption_permitted !== false
        || value.requires_review !== true || value.independent_rereading_verified !== false || !strings(value.limitations)
        || !Array.isArray(value.issues)""")
replace('independentReviewModel.ts', 'const envelope = input.envelope;', """const envelope = input.envelope;
    if (input.syntheticOnly && (envelope.provenance_status !== 'synthetic_assertions'
        || envelope.source_check !== 'synthetic_fixture_not_source_checked'))
        return withheld('unavailable', '合成デモに実データの照合結果は表示できません。');
    if (envelope.preview && envelope.preview.provenance_status !== envelope.provenance_status)
        return withheld('unavailable', '比較観測の来歴が一致しません。');""")
replace('IndependentReviewPreview.tsx', "props.currentIdentity.sessionId, props.currentIdentity.sessionVersion,\n        props.currentIdentity.viewRevision", "props.currentIdentity?.sessionId, props.currentIdentity?.sessionVersion,\n        props.currentIdentity?.viewRevision")
replace('IndependentReviewPreview.tsx', "{evidence.observation_id ?? '未記録（範囲の根拠）'}", "{evidence.observation_ids?.length ? evidence.observation_ids.join(', ') : evidence.observation_id ?? '未記録（範囲の根拠）'}")
replace('independentReviewFixture.ts', 'preview: { issues, evidence:', """preview: { schema_version: 'independent-reading-review-v1', status: 'unresolved', authority: 'proposal_only',
            confirmation: 'unconfirmed', adoption_permitted: false, requires_review: true, independent_rereading_verified: false,
            provenance_status: 'synthetic_assertions', limitations: ['合成観測のみ'], issues, evidence:""")
print('updated runtime contract checks')
