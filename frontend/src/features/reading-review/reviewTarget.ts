import type { DimensionTarget } from './MissingDimensionsBand';

/** 手入力・仮配置の部材と、質問に付いていた「参照用」の原図は別に扱う。 */
export type ReviewTarget = DimensionTarget & {
    reference?: { drawingId: string; page: number; digest: string | null };
    invalidReference?: boolean;
};

export function reviewTarget(params: URLSearchParams): ReviewTarget | null {
    const floorId = params.get('floor');
    const memberId = params.get('member');
    if (!floorId || !memberId) return null;
    const target = { floorId, memberId };
    const drawingId = params.get('drawing');
    const rawPage = params.get('page');
    const digest = params.get('source_sha256');
    if (drawingId === null && rawPage === null && digest === null) return target;
    if (!drawingId || !/^[a-zA-Z0-9_-]+$/.test(drawingId)
        || !rawPage || !/^[1-9][0-9]*$/.test(rawPage) || !Number.isSafeInteger(Number(rawPage))
        || (digest !== null && !/^[a-f0-9]{64}$/.test(digest))) {
        return { ...target, invalidReference: true };
    }
    return { ...target, reference: { drawingId, page: Number(rawPage), digest } };
}

export function referenceImage(projectId: string, { drawingId, page, digest }: ReviewTarget['reference']) {
    return `/api/projects/${encodeURIComponent(projectId)}/drawings/${drawingId}/pages/${page}/image`
        + (digest ? `?source_sha256=${digest}` : '');
}
