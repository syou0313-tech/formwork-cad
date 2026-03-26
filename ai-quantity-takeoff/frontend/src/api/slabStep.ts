import { SlabStep } from '../types/slabStep';

const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000/api';

export async function fetchSlabSteps(projectId: string): Promise<SlabStep[]> {
    const res = await fetch(`${API_BASE_URL}/slab-steps/${projectId}`);
    if (!res.ok) {
        throw new Error('Failed to fetch slab steps');
    }
    return res.json();
}

export async function detectSlabSteps(projectId: string): Promise<SlabStep[]> {
    const res = await fetch(`${API_BASE_URL}/slab-steps/detect?project_id=${projectId}`, {
        method: 'POST'
    });
    if (!res.ok) {
        throw new Error('Failed to detect slab steps');
    }
    return res.json();
}
