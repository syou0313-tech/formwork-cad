import { API_BASE_URL } from '@/config';

export interface ProjectSettings {
    formwork?: {
        reuse_count?: number;
        finish_type?: 'standard' | 'exposed' | 'coated';
        [key: string]: any;
    };
    [key: string]: any;
}

export interface Project {
    id: string;
    name: string;
    description?: string;
    status: string;
    settings?: ProjectSettings;
    created_at: string;
    updated_at: string;
}

// Get Project Details
export const getProject = async (id: string): Promise<Project> => {
    const res = await fetch(`${API_BASE_URL}/api/projects/${id}`);
    if (!res.ok) throw new Error('Failed to fetch project');
    return res.json();
};

// Update Project (Settings etc)
export const updateProject = async (id: string, data: Partial<Project>): Promise<Project> => {
    const res = await fetch(`${API_BASE_URL}/api/projects/${id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(data)
    });
    if (!res.ok) throw new Error('Failed to update project');
    return res.json();
};
