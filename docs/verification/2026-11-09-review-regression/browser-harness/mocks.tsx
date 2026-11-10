import React from 'react';
export const state = { currentProject: { id: 'p1', name: '合成確認案件', floors: [{ id: 'f1', name: '合成階', members: [{ id: 'm1', name: 'C1', type: 'COL', width: 1, depth: 1, height: 3, pos_x: 1, pos_y: 1, pos_z: 2 }] }] }, currentFloorId: 'f1' };
export const useProjectStore = (s: any) => s(state);
export const useProjectLoading = () => {}; export const useUndoRedo = () => {}; export const useCalculation = () => ({ isCalculating: false });
export const notifyApiError = () => {}; export const MemberConflictDialog = () => null; export const EditableCell = ({value}: any) => <span>{value}</span>;
export default function Link({href,children,...props}: any) { return <a href={href} {...props}>{children}</a>; }
let mode='unavailable'; let resolveOld: any;
export function setMode(value: string) { mode=value; if(value==='late') resolveOld?.({ drawing: {image_url:'/obsolete.png'}, overlay:null, flags:{}, missing_symbols:[], page_member_ids:[] }); }
export const calculationApi = { get: async () => ({data: {details:[]}}) };
export const membersApi = {};
export const readingReviewApi = { get: () => mode==='slow' ? new Promise(resolve => {resolveOld=resolve}) : Promise.resolve({ drawing: mode==='imageerror' ? {image_url:'data:image/png;base64,broken'} : null, overlay:null, flags:{}, missing_symbols:[], page_member_ids:[] }) };
