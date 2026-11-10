import React from 'react';
const member = { id: 'm1', name: 'C1', type: 'COL', width: 1, depth: 1, height: 3, pos_x: 1, pos_y: 1, pos_z: 2, properties: {} };
export let user = { id: 'u1', organization_id: 'o1' };
export const calls: string[] = [];
export const mutations: string[] = [];
export const previews: any[] = [];
export const trialCalls: string[] = [];
let trialMode = 'disabled';
let preparation: any = null;
let trialNumber = 0;
export const controlTrial = (mode: string) => { trialMode = mode; };
const reading = (text: string, uncertain = false) => ({ classification: 'foundation', observations: [{ text, uncertain, bbox_px: [0, 0, 20, 10] }], warnings: uncertain ? ['文字が薄い'] : [] });
const trialResult = () => ({ quantity_adoption: false, regions: preparation.images.map((item: any) => ({ index: item.index, extract: reading('F1 600', true), independent_reread: reading('F1 800'), classify: reading('F1'), comparison: { mismatch: true, uncertain: true, requires_review: true } })) });
let previewMode = 'success';
let resolvePreview: (() => void) | null = null;
export const controlPreview = (mode: string) => { if (mode === 'resolve') { resolvePreview?.(); resolvePreview = null; } else previewMode = mode; };
const deny = (name: string) => () => { mutations.push(name); throw new Error('Mutation forbidden: ' + name); };
export const state: any = { currentProject: { id: 'p1', name: '合成確認案件', floors: [{ id: 'f1', name: '合成階', members: [member] }] }, currentFloorId: 'f1', setCurrentFloor: deny('floor'), setFloorMembers: deny('members'), updateMembersBatch: deny('update'), confirmReadings: deny('confirm'), softDeleteMember: deny('delete') };
export const useProjectStore = (s: any) => s(state);
export const useAuthStore = (s: any) => s({ user });
export const useProjectLoading = () => ({ isProjectReady: true });
export const useUndoRedo = () => {};
export const useCalculation = () => ({ isCalculating: false, handleCalculate: deny('calculate') });
export const notifyApiError = () => {};
export const MemberConflictDialog = () => null;
export const EditableCell = ({value}: any) => <span>{value}</span>;
export default function Link({href,children,...props}: any) { return <a href={href} {...props}>{children}</a>; }
export let drawing = { id: 'drawing-a', page: 1, hash: 'a'.repeat(64), failed: false };
let inputGeneration = 0;
export function change(field: string, value: string) {
  if (field === 'project') state.currentProject = { ...state.currentProject, id: value };
  if (field === 'organization') user = { ...user, organization_id: value };
  if (field === 'actor') user = { ...user, id: value };
  if (field === 'floor') { state.currentFloorId = value; state.currentProject = { ...state.currentProject, floors: [{ ...state.currentProject.floors[0], id: value }] }; }
  if (field === 'drawing') drawing = { ...drawing, id: value };
  if (field === 'page') drawing = { ...drawing, page: Number(value) };
  if (field === 'hash') drawing = { ...drawing, hash: value.repeat(64) };
  if (field === 'failed') drawing = { ...drawing, failed: value === 'true' };
  if (['input','drawing','page','hash','failed'].includes(field)) {
    inputGeneration++;
    state.currentProject = { ...state.currentProject, floors: [{ ...state.currentProject.floors[0], members: [{ ...member, properties: { synthetic_generation: inputGeneration } }] }] };
  }
}
export const calculationApi = { get: async () => { calls.push('quantity'); return {data: {details:[]}}; }, listActiveTasks: deny('tasks') };
export const membersApi = { create: deny('create'), list: deny('list') };
export const readingReviewApi = {
prepareTrial: async (floorId: string, request: any) => {
  trialCalls.push('prepare');
  const id = 'trial-' + (++trialNumber);
  preparation = { ...structuredClone(request), id, project_id: state.currentProject.id, floor_id: floorId,
    status: 'prepared', generation: 1, contract_digest: 'c'.repeat(64), expires_at: new Date(Date.now() + 1800000).toISOString(),
    images: request.regions.map((_r: any, index: number) => ({ index, width: 500, height: 400, sha256: 'd'.repeat(64), image_url: `/api/floors/${floorId}/local-trial-preparations/${id}/images/${index}` })),
    planned_call_count: request.regions.length * 3, api_subtotal_upper_bound_usd: (22.83968 * request.regions.length).toString(),
    destination: 'https://api.anthropic.com/v1/messages', models: ['claude-fable-5-1', 'claude-sonnet-5-5'], live_enabled: trialMode !== 'disabled', approval_status: 'missing', result: null };
  return structuredClone(preparation);
},
approveTrial: async () => { trialCalls.push('approve'); preparation = { ...preparation, status: 'approved', approval_status: 'approved' }; return structuredClone(preparation); },
executeTrial: async () => { trialCalls.push('execute'); preparation = { ...preparation, status: 'running' }; return structuredClone(preparation); },
getTrialPreparation: async () => { trialCalls.push('get'); if (preparation.status === 'running') preparation = { ...preparation, status: trialMode === 'unknown' ? 'unknown' : 'review_ready', approval_status: trialMode === 'unknown' ? 'revoked' : 'approved', result: trialMode === 'unknown' ? null : trialResult() }; return structuredClone(preparation); },
revokeTrial: async (_floor: string, id: string) => { trialCalls.push('revoke'); if (preparation?.id === id) preparation = { ...preparation, status: 'revoked', generation: preparation.generation + 1, approval_status: preparation.approval_status === 'missing' ? 'missing' : 'revoked' }; return structuredClone(preparation); },
previewTrial: (floorId: string, request: any) => {
  calls.push('preview'); previews.push(structuredClone(request));
  const response = { ...structuredClone(request), project_id: state.currentProject.id, floor_id: floorId, profile: 'local_trial_preview_only', planned_call_count: request.regions.length * 3, preview_digest: 'a'.repeat(64), cost_status: 'unconfirmed', live_attempts_authorized: 0, approval_status: 'missing', snapshot_retained: false, render_geometry_verified: false };
  if (previewMode === 'invalid') response.live_attempts_authorized = 1;
  if (previewMode === 'slow') return new Promise(resolve => { resolvePreview = () => resolve(response); });
  return Promise.resolve(response);
}, get: async () => {
  calls.push('review');
  return { drawing: { id: drawing.id, page: drawing.page, image_url: `/api/projects/${state.currentProject.id}/drawings/${drawing.id}/pages/${drawing.page}/image?source_sha256=${drawing.hash}${drawing.failed ? '&fixture_failed=1' : ''}` }, overlay: null, flags: {}, missing_symbols: [], page_member_ids: [] };
} };
