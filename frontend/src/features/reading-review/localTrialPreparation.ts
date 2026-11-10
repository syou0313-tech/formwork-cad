import type { ReadingReviewData } from '@/services/api';

/** Display metadata only. No approval, cost proof, snapshot or dispatch capability. */
export type LocalDrawingReference =
    | { state: 'unavailable' | 'unversioned' }
    | { state: 'reference_only'; drawingId: string; page: number; sourceSha256: string };

export function localDrawingReference(projectId: string, data: ReadingReviewData | null): LocalDrawingReference {
    const drawing = data?.drawing;
    if (!drawing) return { state: 'unavailable' };
    if (typeof drawing.id !== 'string' || !drawing.id || !Number.isSafeInteger(drawing.page) || drawing.page < 1
        || typeof drawing.image_url !== 'string' || !drawing.image_url.startsWith('/')
        || drawing.image_url.startsWith('//')) return { state: 'unversioned' };
    try {
        const url = new URL(drawing.image_url, 'https://local.invalid');
        const hashes = url.searchParams.getAll('source_sha256');
        if (url.origin !== 'https://local.invalid' || url.hash
            || url.pathname !== `/api/projects/${projectId}/drawings/${drawing.id}/pages/${drawing.page}/image`
            || hashes.length !== 1 || !/^[a-f0-9]{64}$/.test(hashes[0])) return { state: 'unversioned' };
        return { state: 'reference_only', drawingId: drawing.id, page: drawing.page, sourceSha256: hashes[0] };
    } catch {
        return { state: 'unversioned' };
    }
}

/** Provisional display choices, never selected ROI IDs or an executable contract. */
export const LOCAL_TRIAL_SIZES = [
    { id: 'small', label: '小', description: '少しだけ試す', maxRegions: 1, maxCalls: 3 },
    { id: 'medium', label: '中', description: '範囲を増やして試す', maxRegions: 2, maxCalls: 6 },
    { id: 'large', label: '大', description: '今回の局所試験を広く試す', maxRegions: 4, maxCalls: 12 },
] as const;
export type LocalTrialSize = typeof LOCAL_TRIAL_SIZES[number]['id'];
